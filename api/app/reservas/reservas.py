"""Reservas del puente: la máquina de estados y lo que sostiene la regla 2 (ocupar los bloques de una reserva).

Estados: retenida → confirmada | vencida | cancelada | conflicto; confirmada → cancelada | asistio | ausente.
- retener: crea la reserva. Si el servicio pide seña queda «retenida» RESERVAS_MINUTOS_RETENCION minutos (15); si no,
  «confirmada» directo. Ocupa sus bloques en la misma transacción.
- confirmar: la retenida pasa a confirmada (cuando llega el pago). Si llega tarde y el horario sigue libre, también.
- cancelar: suelta los bloques.
- vencer_retenidas: pasa a «vencida» las retenidas cuyo plazo ya pasó y suelta sus bloques. No hace falta que corra
  para que el horario se libere: el motor de horarios y ocupar_bloques ya no cuentan una retenida vencida.
- registrar_pago: lo llama el aviso de Mercado Pago (pagos/flujo.py) con un pago ya verificado. Confirma la reserva, o anota
  pago_sin_turno o pago_doble para que el negocio lo devuelva (la plata es suya: Aparecé no devuelve nada).
- Con una agenda externa (agendas/flujo.py), además: terminar_sin_sena, guardar_lugar_pagado y registrar_conflicto. Acá no
  se habla nunca con esa agenda: lo hace flujo.py entre una transacción y otra.

- tomar_oferta: la persona de la lista de espera (espera.py) toma el turno que se le guardó. Con seña no confirma
  nada (confirma el pago, como siempre); sin seña, la reserva se hace con retener y la oferta le deja el lugar.

Todas reciben «ahora» (el reloj se puede inyectar) y abren su propia transacción.
"""

import hashlib
import hmac
import logging
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, insert, or_, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolAgotado

from ..db import sesion
from . import accesos, avisos, catalogo, disponibilidad, limites, metricas, politica
from .ajustes import MINIMO_RETENCION, ajustes
from .clientes import (
    enmascarar_email, enmascarar_telefono, normalizar_telefono, validar_canal, validar_email, validar_nombre,
)
from .disponibilidad import (
    AVISO_DEMO, DIAS_SEMANA, DatoInvalido, ErrorDeConsulta, HorarioInvalido, HorarioPasado, NoExiste,
    RecursoDelHorario, ServicioDeLaConsulta, armar_horario_id, es_id, horarios_libres, leer_horario_id,
)
from .mensajes import pesos
from .modelos import (
    MINUTOS_BLOQUE, ZONA_HORARIA, Acceso, Bloque, Bloqueo, Espera, Excepcion, Negocio, Pago, Politica, Recurso, Reserva,
    Servicio,
)
from .politica import PoliticaAceptada
from .textos import limpiar

_BLOQUE = timedelta(minutes=MINUTOS_BLOQUE)
# Cuántas reservas esperando el pago de la seña puede tener a la vez un mismo teléfono, sumando todos los negocios
# (los de demostración se cuentan aparte de los reales).
TOPE_RETENIDAS = 3
# Cuántos turnos confirmados por delante puede tener una misma persona (teléfono y nombre) en un mismo negocio para
# sacar otro sin seña. Sin seña la reserva queda confirmada y no vence sola: sin este tope, llenaba una agenda entera.
TOPE_SIN_SENA = 5
# Con una agenda externa, cuánto se guarda el lugar de una reserva sin seña mientras se la anota allá. Es cosa de segundos.
PLAZO_PARA_ANOTAR = timedelta(minutes=3)
# Y con la seña ya pagada, cuánto más se guarda el lugar por cada intento de anotarla. La tarea reintenta cada 2 minutos.
PLAZO_PAGADA = timedelta(minutes=10)
# El link de pago deja de cobrar este tiempo antes de que venza la retención: así el aviso del pago llega antes de que
# otra persona pueda tomar el horario (decisiones.md, «Para el día de los pagos»).
MARGEN_DEL_LINK = timedelta(minutes=2)

_NO_LIBRE = "Ese horario ya no está libre: pedí los horarios de nuevo y elegí otro."
_NO_EXISTE = "No existe esa reserva."
# El mismo texto si la reserva no existe y si el teléfono (o el código) no coincide: así no se confirma que exista.
_NO_ENCONTRADA = "No encontramos una reserva con ese número y ese teléfono."
_NO_ENCONTRADA_CON_CODIGO = "No encontramos una reserva con ese número y ese código."
_CODIGO_VENCIDO = ("Ese código venció cuando terminó el turno: ya no sirve para ver ni cancelar la reserva. Si "
                   "necesitás algo de ese turno, comunicate con el negocio.")
_BASE_OCUPADA = "La base está ocupada en este momento: probá de nuevo en unos segundos."
_ERROR_INTERNO = "No pudimos completar el pedido por un error nuestro. Probá de nuevo en unos minutos."

registro = logging.getLogger(__name__)


# Hasta cuándo se puede deshacer una marca de «vino» o «faltó».
PLAZO_PARA_DESHACER = timedelta(hours=24)


def _ahora() -> datetime:
    """Un solo reloj para todo el módulo: el del motor de horarios (los tests lo reemplazan en un solo lugar)."""
    return disponibilidad._ahora()


class HorarioOcupado(ErrorDeConsulta):
    """Ese horario ya no está libre para ese recurso: alguno de sus bloques de 5 minutos es de otra reserva."""


class TransicionInvalida(ErrorDeConsulta):
    """La reserva está en un estado desde el que no se puede hacer eso (por ejemplo, cancelar una vencida)."""


class LimiteDeRetenidas(ErrorDeConsulta):
    """Ese teléfono ya tiene TOPE_RETENIDAS reservas esperando el pago de la seña."""


class LimiteSinSena(ErrorDeConsulta):
    """Ya hay TOPE_SIN_SENA turnos confirmados por delante a ese nombre y ese teléfono en ese negocio: no saca otro sin
    seña."""


class LimiteDelNegocio(LimiteSinSena):
    """El negocio ya recibió todas las reservas sin seña que toma en una hora o en un día (_frenar_si_llueven)."""


class PoliticaCambio(ErrorDeConsulta):
    """La política de cancelación que la persona tuvo delante ya no es la vigente: el negocio la cambió entre que la
    vio y que reservó. No se reserva: hay que mostrarle la nueva."""


class BaseOcupada(ErrorDeConsulta):
    """La base no pudo atender a tiempo (un bloqueo que tardó demasiado, «database is locked»): se puede reintentar."""


class ErrorInterno(ErrorDeConsulta):
    """Un error de la base que no es de espera. El detalle va al log sin los datos del cliente; afuera, solo esto."""


class CodigoVencido(NoExiste):
    """El código es de esa reserva, pero ya terminó el turno. Solo lo recibe quien tiene el código."""


def _falla_el_unique(error: IntegrityError, restriccion: str, columnas: str) -> bool:
    """¿Falló ese UNIQUE? Postgres dice el nombre de la restricción; SQLite, las columnas."""
    original = error.orig
    nombre = getattr(getattr(original, "diag", None), "constraint_name", None)
    if nombre:
        return nombre == restriccion
    return columnas in str(original)


def _es_choque_de_bloques(error: IntegrityError) -> bool:
    """¿Falló el UNIQUE de res_bloques?"""
    return _falla_el_unique(error, "uq_res_bloques_recurso_inicio", "res_bloques.recurso_id, res_bloques.inicio")


def ocupar_bloques(s, reserva: Reserva | Bloqueo, *, ahora: datetime | None = None) -> int:
    """Ocupa los bloques de 5 minutos de la reserva (turno + buffer) dentro de la transacción de «s». Devuelve cuántos.

    Un Bloqueo del negocio (bloqueos.py) los ocupa por acá mismo, con las mismas reglas: no hay otro camino.

    Decide la base y no un chequeo previo (regla 2): si algún bloque ya es de otra reserva, el UNIQUE de res_bloques
    rechaza la inserción entera, se deshace toda la transacción y se levanta HorarioOcupado. No hace commit: lo hace
    quien llama. Las retenidas ya vencidas que pisan el horario pasan a «vencida» y sueltan sus bloques acá mismo,
    así lo que disponibilidad muestra libre se puede ocupar. Si la reserva ya tenía bloques (un pago que llega tarde
    y nadie tomó su horario), los suelta y los vuelve a tomar: nunca choca consigo misma.

    Para quien la llama:
    - Si levanta HorarioOcupado (o cualquier otro error de la base), la transacción entera de «s» ya está deshecha:
      también lo que se había escrito antes en esa sesión. Es a propósito: así nunca queda una reserva viva sin
      bloques. Lo que no se puede perder (por ejemplo, el aviso de un pago que llegó) se guarda con su propio commit
      ANTES de llamar; lo que hay que anotar cuando no hay lugar, DESPUÉS del except.
    - No mira el horario de atención, las excepciones ni la anticipación: eso se valida antes, con horarios_libres.
    - Una sola llamada por transacción, y nunca hablar con Mercado Pago con la transacción abierta: hasta el commit,
      quien quiere ese mismo horario se queda esperando.
    """
    momento = ahora or _ahora()
    if reserva.inicio.tzinfo is None or reserva.fin.tzinfo is None or momento.tzinfo is None:
        raise ValueError("El inicio y el fin de una reserva, y la hora actual, llevan zona.")
    inicio = reserva.inicio.astimezone(timezone.utc)
    total = reserva.fin - reserva.inicio + timedelta(minutes=getattr(reserva, "buffer_minutos", 0) or 0)
    clase, columna = type(reserva), Bloque.reserva_id if isinstance(reserva, Reserva) else Bloque.bloqueo_id
    if inicio.minute % MINUTOS_BLOQUE or inicio.second or inicio.microsecond:
        raise ValueError("Una reserva empieza en un múltiplo de 5 minutos.")
    if total <= timedelta(0) or total % _BLOQUE:
        raise ValueError("El turno más el buffer tiene que durar un múltiplo de 5 minutos.")
    # Siempre de menor a mayor: en otro orden, dos reservas que se pisan a la vez se interbloquean en Postgres.
    instantes = [inicio + _BLOQUE * n for n in range(total // _BLOQUE)]

    try:
        s.add(reserva)
        s.flush()
        # Primero la fila de la reserva y después los bloques, igual que hace quien viene a pisarla si está vencida:
        # en el mismo orden, dos transacciones se esperan; en órdenes distintos, en Postgres se traban entre sí.
        s.scalar(select(clase.id).where(clase.id == reserva.id).with_for_update(key_share=True))
        # Después, las retenidas ya vencidas que pisan el horario, de a una y en orden de id: dos reservas que pisan a
        # las mismas las esperan en el mismo orden. Con un UPDATE solo, el orden lo elige Postgres y se pueden trabar.
        ya_vencio = (Reserva.estado == "retenida", Reserva.vence <= momento, Reserva.id != reserva.id)
        pisadas = s.scalars(
            select(Reserva.id)
            .where(*ya_vencio, Reserva.id.in_(select(Bloque.reserva_id).where(
                Bloque.recurso_id == reserva.recurso_id, Bloque.inicio >= inicio, Bloque.inicio < inicio + total)))
            .order_by(Reserva.id)
            .with_for_update(key_share=True)
        ).all()
        # El UPDATE vuelve a mirar el estado: en SQLite no hay bloqueo por fila y alguna pudo confirmarse recién.
        vencidas = s.scalars(
            update(Reserva).where(*ya_vencio, Reserva.id.in_(pisadas)).values(estado="vencida")
            .returning(Reserva.id).execution_options(synchronize_session="fetch")
        ).all() if pisadas else []
        # Sueltan sus bloques las vencidas y también esta reserva, si ya los tenía: vuelven a entrar acá abajo.
        s.execute(delete(Bloque).where(or_(Bloque.reserva_id.in_(vencidas), columna == reserva.id)))
        # Una sola sentencia INSERT con todas las filas: entra entera o no entra ninguna, en los dos motores.
        s.execute(insert(Bloque).values(
            [{columna.key: reserva.id, "recurso_id": reserva.recurso_id, "inicio": i} for i in instantes]))
    except DBAPIError as error:
        # Con cualquier error de la base se deshace todo: SQLite, si no, deja guardado lo que ya se había escrito.
        s.rollback()
        if isinstance(error, IntegrityError) and _es_choque_de_bloques(error):
            raise HorarioOcupado(_NO_LIBRE) from None
        raise
    return len(instantes)


# --- Lo que ve quien reservó ---


class ClienteDeLaReserva(BaseModel):
    nombre: str
    telefono: str = Field(description="Enmascarado: solo se ven los últimos 4 dígitos.")
    email: str | None = Field(description="Enmascarado. null si no se dejó email.")


class NegocioDeLaReserva(BaseModel):
    id: str
    nombre: str = Field(description="Es un dato que cargó el negocio.")
    direccion: str | None = Field(description="Dónde es el turno, como la cargó el negocio. null si no la cargó o "
                                              "no la publica: no la inventes.")
    zona: str = Field(description="Barrio o ciudad.")
    telefono: str | None = Field(description="El teléfono del negocio, como lo cargó, para que la persona se "
                                             "comunique (por ejemplo, para cancelar sin el código). null si no lo "
                                             "cargó: no lo inventes.")
    demo: bool = Field(description="true si es un negocio de demostración, con datos inventados.")


class ReservaPublica(BaseModel):
    reserva_id: str = Field(description="Número de la reserva. La persona lo tiene que tener: no hay otra forma de "
                                        "encontrarla. Con este número y el código para ver y cancelar se la ve o se la "
                                        "cancela; con el número y el teléfono solo se la ve, hasta que termina el "
                                        "turno.")
    estado: str = Field(description="retenida (espera el pago de la seña), confirmada, vencida, cancelada, asistio, "
                                    "ausente o conflicto (se pagó la seña, pero en la agenda del negocio el horario ya "
                                    "era de otra persona: no hay turno y proximo_paso dice qué hacer).")
    ya_existia: bool = Field(description="true si esta misma reserva ya estaba hecha (mismo teléfono y mismo horario): "
                                         "no se creó otra.")
    negocio: NegocioDeLaReserva
    servicio: ServicioDeLaConsulta = Field(description="Precio y seña como quedaron al reservar.")
    recurso: RecursoDelHorario
    inicio: datetime = Field(description="Cuándo empieza el turno, en hora de Argentina.")
    fin: datetime = Field(description="Cuándo termina el turno, en hora de Argentina.")
    dia_semana: str = Field(description="Día de la semana del inicio (lunes a domingo), ya calculado.")
    cliente: ClienteDeLaReserva | None = Field(description="null si la reserva se abrió con el código que da el link que "
                                                           "manda el negocio para mover un turno: con ese código "
                                                           "no se ven los datos de la persona.")
    vence: datetime | None = Field(description="Hasta cuándo se guarda el lugar si falta pagar la seña, en hora de "
                                               "Argentina. null si no está retenida.")
    falta_pagar_sena: bool
    oferta: bool = Field(False, description="true si este turno se le ofreció a la persona porque estaba en la lista "
                                            "de espera: está guardado para ella hasta «vence» y lo toma desde el link "
                                            "del mail que recibió (proximo_paso lo explica). No se toma desde acá.")
    oferta_tomada_en: str | None = Field(None, description="Si esa oferta ya se tomó sin seña, el número de la reserva "
                                                           "que quedó confirmada (se ve con el mismo código).")
    link_pago: str | None = Field(description="Link de Mercado Pago para pagar la seña, en la cuenta del negocio. Solo "
                                              "mientras la reserva está retenida; null si no hay que pagar o si no "
                                              "hay link (por ejemplo, en un negocio de demostración, si el negocio "
                                              "dejó de tomar señas, o si el link ya dejó de cobrar, pasado "
                                              "pago_hasta: proximo_paso lo dice). Pasalo tal cual: no inventes ni "
                                              "armes un link.")
    pago_hasta: datetime | None = Field(description="Hasta cuándo cobra el link, en hora de Argentina (un par de "
                                                    "minutos antes de «vence»). null si no hay link.")
    sena_pagada: bool = Field(description="true si la seña de este turno está paga y Mercado Pago lo confirmó. "
                                          "false si no se pagó, si se pagó cuando ya no había turno "
                                          "(proximo_paso lo explica) o si la seña se devolvió.")
    pago_sin_turno: bool = Field(description="true si se pagó una seña cuando el horario ya no estaba (venció la "
                                             "retención y otra persona lo tomó, o la reserva estaba cancelada): no hay "
                                             "turno y el negocio, ya avisado, se comunica para devolverla o acordar "
                                             "otro horario.")
    sin_cobro: bool = Field(description="true si la reserva espera la seña pero el negocio dejó de tomar señas: ya no "
                                        "se puede confirmar y no hay que pagar el link (proximo_paso lo explica).")
    recibe_codigo: bool = Field(description="true si a la persona le llega por mail el código para ver y cancelar "
                                            "(con un link) cuando el turno queda confirmado: dejó su email y los mails "
                                            "están andando. false: no le llega; puede ver la reserva con el número y "
                                            "su teléfono, y para cancelar se comunica con el negocio.")
    reemplaza_a: str | None = Field(None, description="Si este turno es otro que se pasó de horario, el número de la "
                                                      "reserva de antes (quedó cancelada; no es una cancelación).")
    reemplazada_por: str | None = Field(None, description="Si esta reserva se pasó a otro horario, el número de la "
                                                          "reserva nueva: el turno es ese (se ve con el mismo código).")
    cambio_hasta: datetime | None = Field(None, description="Hasta cuándo la persona puede pasar este turno a otro "
                                                            "horario por su cuenta (reprogramar_reserva), en hora de "
                                                            "Argentina. null: no puede (ya lo cambió una vez, pasó el "
                                                            "plazo de aviso del negocio o no es un turno confirmado).")
    proximo_paso: str = Field(description="Qué sigue, para decírselo a la persona.")
    politica: PoliticaAceptada | None = Field(
        description="La política de cancelación del negocio que la persona tuvo delante al reservar: la versión y el "
                    "texto exacto. Es lo que vale para esta reserva aunque el negocio la cambie después. null en las "
                    "reservas hechas antes de que esto se guardara: no la supongas.")
    avisos: list[str] = Field(description="Aclaraciones del sistema sobre esta respuesta.")


# Reprogramar (reprogramar.py): la persona cambia su turno una vez, hasta las horas de aviso de la política que aceptó.
CAMBIOS_DE_LA_PERSONA = 1
HORAS_SIN_POLITICA = 24
NO_ES_UN_TURNO_PARA_CAMBIAR = "Solo se cambia de horario un turno confirmado que todavía no empezó."
SIN_CAMBIO_POR_LA_AGENDA = ("Este negocio lleva sus turnos en otra agenda y por ahora no se puede cambiar el horario "
                            "desde acá: comunicate con el negocio.")
_YA_CAMBIO = ("Este turno ya se cambió una vez. Para cambiarlo de nuevo, comunicate con el negocio. Si no podés ir, "
              "todavía lo podés cancelar.")


def horas_de_aviso(s, reserva: Reserva) -> int:
    """Con cuántas horas de aviso se puede cambiar: las de la política que la persona aceptó. 24 si no hay política, o
    si dice 0 («la seña no se devuelve nunca» no es un plazo para cambiar)."""
    if reserva.politica_version:
        horas = s.scalar(select(Politica.horas_aviso).where(Politica.negocio_id == reserva.negocio_id,
                                                           Politica.version == reserva.politica_version))
        if horas:
            return horas
    return HORAS_SIN_POLITICA


def cambio_hasta(s, reserva: Reserva, momento: datetime) -> tuple[datetime | None, str]:
    """Hasta cuándo la persona puede cambiar este turno por su cuenta, o (None, por qué no)."""
    if _estado_visible(reserva, momento) != "confirmada" or reserva.inicio <= momento:
        return None, NO_ES_UN_TURNO_PARA_CAMBIAR
    if _agenda_externa(s.get(Negocio, reserva.negocio_id)):
        return None, SIN_CAMBIO_POR_LA_AGENDA
    if reserva.cambios >= CAMBIOS_DE_LA_PERSONA:
        return None, _YA_CAMBIO
    horas = horas_de_aviso(s, reserva)
    limite = reserva.inicio - timedelta(hours=horas)
    if limite <= momento:
        plazo = "1 hora" if horas == 1 else f"{horas} horas"
        return None, (f"Este turno se podía cambiar hasta {plazo} antes: ya pasó ese plazo. Si no podés ir, todavía lo "
                      "podés cancelar o comunicarte con el negocio.")
    return limite, ""


def _estado_visible(reserva: Reserva, momento: datetime) -> str:
    """Una retenida cuyo plazo ya pasó se muestra vencida aunque vencer_retenidas todavía no la haya tocado."""
    if reserva.estado == "retenida" and reserva.vence is not None and reserva.vence <= momento:
        return "vencida"
    return reserva.estado


# Qué se le dice a la persona sobre cómo ver y cancelar después, según le llegue o no el código por mail.
_CON_CODIGO_RETENIDA = (" Cuando el turno quede confirmado te llega un mail con el código para verlo o cancelarlo; "
                        "guardá también el número de reserva.")
_CON_CODIGO = " Te llega un mail con el código para ver o cancelar el turno; guardá también el número de reserva."
_SIN_CODIGO = (" Guardá el número de reserva: con ese número y tu teléfono se ve el turno hasta que termina. Para "
               "cancelarlo, comunicate con el negocio.")
# En el negocio de demostración no se manda a nadie a llamar a un negocio inventado: una prueba no se cancela.
_SIN_CODIGO_DEMO = (" Guardá el número de reserva: con ese número y tu teléfono se ve hasta que termina. No hace falta "
                    "cancelarla.")
# Reservó en la web: el navegador ya tiene su código (el link que le mostró la página).
_CON_CODIGO_WEB = (" Con el link que te dio la página web al reservar ves o cancelás el turno; guardá también el número de "
                   "reserva.")


def _como_seguir(estado: str, recibe_codigo: bool, codigo_web: bool = False, demo: bool = False) -> str:
    if codigo_web:
        return _CON_CODIGO_WEB
    if not recibe_codigo:
        return _SIN_CODIGO_DEMO if demo else _SIN_CODIGO
    return _CON_CODIGO_RETENIDA if estado == "retenida" else _CON_CODIGO


def _proximo_paso(reserva: Reserva, estado: str, vence: datetime | None, *, link: str | None,
                  pago_hasta: datetime | None, sena_pagada: bool, sin_turno: bool, demo: bool,
                  link_vivo: datetime | None = None, sin_cobro: bool = False, recibe_codigo: bool = False,
                  codigo_web: bool = False, link_vencido: datetime | None = None, oferta: bool = False,
                  tomada_en: str | None = None) -> str:
    como_seguir = _como_seguir(estado, recibe_codigo, codigo_web, demo)
    if estado == "conflicto":
        return ("Pagaste la seña, pero en la agenda del negocio ese horario ya lo había tomado otra persona, así que no hay "
                "turno. La plata está en la cuenta de Mercado Pago del negocio, que ya fue avisado para devolverla o "
                "acordar otro horario: comunicate con el negocio.")
    if reserva.sena_vista is not None and estado in ("retenida", "vencida") and not sin_turno:
        return ("La seña ya está paga: no la pagues de nuevo. Falta que la agenda del negocio conteste para confirmar el "
                "turno; suele tardar unos minutos. Volvé a mirar la reserva en un rato.")
    if estado == "retenida" and reserva.sena == 0 and not oferta:
        return ("Estamos anotando el turno en la agenda del negocio: todavía no está confirmado. Pedí la reserva de nuevo "
                "con los mismos datos en unos segundos para ver cómo quedó.")
    if reserva.reemplazada_por is not None:
        return (f"Este turno se pasó a otro horario: ahora es la reserva {reserva.reemplazada_por}, que se ve con el "
                "mismo código. No es una cancelación.")
    if oferta and tomada_en:
        return f"Ese turno ya se tomó: quedó confirmado con el número de reserva {tomada_en}."
    if oferta and estado == "vencida" and not sin_turno:
        return ("Ese turno se te había guardado por la lista de espera y ya pasó el plazo para tomarlo: ya no está "
                "guardado. Si sigue libre, se puede reservar como cualquier otro.")
    if oferta and estado == "retenida" and vence is not None and not link and link_vencido is None and not sin_cobro \
            and not (demo and reserva.sena > 0):
        guardado = (f"Este turno se liberó y está guardado para vos, por la lista de espera, hasta las {vence:%H:%M} "
                    f"(hora de Argentina) del {vence:%d/%m}.")
        if reserva.sena > 0:
            return (f"{guardado} Para quedártelo hay que pagar la seña de {pesos(reserva.sena)} antes de esa hora: el "
                    "link de pago se pide desde el link del mail que recibiste. Si no, pasa a la siguiente persona.")
        return (f"{guardado} Para quedártelo hay que tomarlo desde el link del mail que recibiste antes de esa hora; "
                "si no, pasa a la siguiente persona. No hay que pagar nada.")
    if estado == "retenida" and vence is not None:
        minutos = max(1, round((reserva.vence - reserva.creado) / timedelta(minutes=1)))
        retenido = (f"El turno queda retenido {minutos} minutos, hasta las {vence:%H:%M} (hora de Argentina) del "
                    f"{vence:%d/%m}.")
        if link and pago_hasta is not None:
            return (f"Para confirmar el turno hay que pagar la seña de {pesos(reserva.sena)} con el link de Mercado Pago "
                    f"(link_pago), que cobra en la cuenta del negocio. {retenido} El link cobra hasta las "
                    f"{pago_hasta:%H:%M}; si no se paga a tiempo, el horario se libera." + como_seguir)
        if link_vencido is not None:
            return (f"El link de la seña ya no cobra (cobraba hasta las {link_vencido:%H:%M}), así que esta reserva ya "
                    f"no se puede confirmar. Se libera sola a las {vence:%H:%M}: después de esa hora podés reservar de "
                    "nuevo. Si ya pagaste, la confirmación puede tardar un par de minutos.")
        if sin_cobro:
            return ("El negocio dejó de tomar señas con Mercado Pago, así que esta reserva ya no se puede confirmar: no "
                    f"pagues el link de la seña. {retenido} Después se libera sola. Si ya lo pagaste, comunicate con el "
                    "negocio: la plata está en su cuenta de Mercado Pago.")
        if demo:
            return (f"{SENA_SIMULADA}: no hay link de pago. {retenido} Después vence sola." + como_seguir)
        return (f"Falta pagar la seña y todavía no hay link de pago: pedí la reserva de nuevo con los mismos datos para "
                f"recibirlo. {retenido}" + como_seguir)
    if estado == "confirmada" and demo:  # no hay turno real: no se dice «Turno confirmado»
        return ("La reserva de prueba quedó registrada"
                + (": la seña está paga." if sena_pagada else ".") + como_seguir)
    if estado == "confirmada":
        return ("Turno confirmado: la seña está paga." if sena_pagada else "Turno confirmado.") + como_seguir
    if sin_turno:
        return ("La seña se pagó cuando el horario ya no estaba disponible, así que no hay turno. La plata está en la "
                "cuenta de Mercado Pago del negocio, que ya fue avisado para devolverla o acordar otro horario: "
                "comunicate con el negocio.")
    if estado == "cancelada" and link_vivo is not None:
        return (f"La reserva está cancelada y el horario quedó libre. No pagues el link de la seña: sigue cobrando "
                f"hasta las {link_vivo:%H:%M}, y si lo pagás la plata queda en la cuenta del negocio sin turno (el "
                f"negocio la tiene que devolver).")
    return {
        "vencida": "La reserva venció porque la seña no se pagó a tiempo, y el horario quedó libre. Para ese turno "
                   "hay que reservar de nuevo.",
        "cancelada": "La reserva está cancelada y el horario quedó libre.",
    }.get(estado, "El turno ya pasó.")


# Lo que recibe quien reserva con la versión de una política que el negocio ya cambió.
POLITICA_CAMBIO = ("El negocio cambió su política de cancelación desde que la viste. Volvé a pedir los servicios del "
                   "negocio, mostrale a la persona la política nueva y, si está de acuerdo, reservá de nuevo.")
_PRUEBA = "Reserva de prueba en un negocio inventado: no hay turno real. "
# Esto dice proximo_paso cuando el demo no cobra la seña. /turnos lo busca para titular «Seña simulada» (no alcanza con
# que falte link_pago: un demo que cobra de verdad y tiene el link vencido tampoco lo trae). test_web_pantallas lo controla.
SENA_SIMULADA = "Falta pagar la seña, pero en este negocio de demostración no se cobra"


AVISO_EMAIL_SIN_CAMBIAR = (
    "Esta reserva ya estaba hecha: no se hizo otra, y el email no se cambia en un pedido repetido (queda el del primer "
    "pedido). Si ese estaba mal escrito, el código para ver y cancelar no va a llegar por mail: para cancelar, hay que "
    "avisarle al negocio.")


def _publicar(s, reserva: Reserva, momento: datetime, *, ya_existia: bool,
              aclaraciones: tuple[str, ...] = ()) -> ReservaPublica:
    negocio = s.get(Negocio, reserva.negocio_id)
    servicio = s.get(Servicio, reserva.servicio_id)
    recurso = s.get(Recurso, reserva.recurso_id)
    estado = _estado_visible(reserva, momento)
    inicio = reserva.inicio.astimezone(ZONA_HORARIA)
    # Sin microsegundos: se muestra a quien reserva. Redondea para abajo, así nunca promete más tiempo del que hay.
    vence = reserva.vence.astimezone(ZONA_HORARIA).replace(microsecond=0) if estado == "retenida" else None
    pagos = s.scalars(select(Pago).where(Pago.reserva_id == reserva.id).order_by(Pago.creado, Pago.id)).all()
    sena_pagada = any(p.estado == "aprobado" for p in pagos)
    sin_turno = any(p.estado == "pago_sin_turno" for p in pagos)
    pendiente = next((p.link_pago for p in pagos if p.estado == "pendiente" and p.link_pago), None)
    con_link = pendiente is not None
    link = pendiente if vence else None
    hasta = (reserva.vence - MARGEN_DEL_LINK).astimezone(ZONA_HORARIA).replace(microsecond=0) if con_link else None
    # Pasada la hora límite del link (MARGEN_DEL_LINK antes de «vence») Mercado Pago ya no lo cobra: la reserva sigue
    # retenida un par de minutos, pero el link no se entrega ni se manda a pagarlo.
    link_vencido = link is not None and hasta <= momento
    if link_vencido:
        link = None
    # Si el negocio dejó de tomar señas de una forma que impide consultar el pago (se desconectó, perdió el permiso,
    # cambió la clave, o el permiso vence antes de que se pueda comprobar este pago y no hay con qué renovarlo), un
    # pago en ese link no confirmaría el turno: el link no se entrega y se avisa que no lo pague.
    sin_cobro = link is not None and not catalogo.puede_consultar_pagos(
        negocio, ahora=momento, hasta=reserva.vence + catalogo.MARGEN_PARA_CONSULTAR,
        proveedor=reserva.proveedor_del_cobro)
    if sin_cobro:
        link = None
    if reserva.sena_vista is not None:  # ya pagó y falta la agenda del negocio: que no pague otra vez
        link, link_vencido, sin_cobro = None, False, False
    pago_hasta = hasta if link else None
    # Cancelada con el link todavía cobrando (Mercado Pago no se entera de la cancelación): se avisa que no lo pague.
    link_vivo = hasta if estado == "cancelada" and hasta is not None and hasta > momento else None
    recibe_codigo = avisos.recibe_codigo(reserva, negocio)
    codigo_web = s.scalar(select(Acceso.id).where(Acceso.reserva_id == reserva.id,
                                                  Acceso.origen.in_(("web", accesos.SIN_LA_PERSONA))).limit(1)) is not None
    # De la lista de espera (espera.py): mientras no se confirma, es una oferta. Si se tomó sin seña, el turno quedó en
    # otra reserva (la que hizo retener): quien tiene el código de la oferta tiene también el de esa.
    es_oferta = reserva.espera_id is not None and reserva.confirmada_en is None
    tomada_en = s.scalar(select(Reserva.id).where(
        Reserva.espera_id == reserva.espera_id, Reserva.recurso_id == reserva.recurso_id,
        Reserva.inicio == reserva.inicio, Reserva.confirmada_en.is_not(None), Reserva.id != reserva.id)
        .order_by(Reserva.creado.desc()).limit(1)) if es_oferta else None
    return ReservaPublica(
        reserva_id=reserva.id, estado=estado, ya_existia=ya_existia,
        negocio=NegocioDeLaReserva(id=negocio.id, nombre=limpiar(negocio.nombre), zona=limpiar(negocio.zona),
                                   direccion=limpiar(negocio.direccion_visible, 200) or None,
                                   telefono=limpiar(negocio.telefono, 40) or None, demo=negocio.demo),
        servicio=ServicioDeLaConsulta(
            id=servicio.id, nombre=limpiar(reserva.nombre_del(servicio)), precio=reserva.precio, sena=reserva.sena,
            duracion_minutos=(reserva.fin - reserva.inicio) // timedelta(minutes=1)),
        recurso=RecursoDelHorario(id=recurso.id, nombre=limpiar(recurso.nombre)),
        inicio=inicio, fin=reserva.fin.astimezone(ZONA_HORARIA), dia_semana=DIAS_SEMANA[inicio.weekday()],
        cliente=None if accesos.sin_la_persona(s) else ClienteDeLaReserva(
            nombre=limpiar(reserva.cliente_nombre), email=enmascarar_email(reserva.cliente_email),
            telefono=enmascarar_telefono(reserva.cliente_telefono)),
        vence=vence, link_pago=link,
        falta_pagar_sena=estado == "retenida" and reserva.sena > 0 and reserva.sena_vista is None,
        pago_hasta=pago_hasta, oferta=es_oferta, oferta_tomada_en=tomada_en,
        reemplaza_a=reserva.reprograma_de, reemplazada_por=reserva.reemplazada_por,
        cambio_hasta=(limite.astimezone(ZONA_HORARIA) if (limite := cambio_hasta(s, reserva, momento)[0]) else None),
        sena_pagada=sena_pagada, pago_sin_turno=sin_turno, sin_cobro=sin_cobro, recibe_codigo=recibe_codigo,
        proximo_paso=(_PRUEBA if negocio.demo else "") + _proximo_paso(
            reserva, estado, vence, link=link, pago_hasta=pago_hasta, sena_pagada=sena_pagada, sin_turno=sin_turno,
            demo=negocio.demo, link_vivo=link_vivo, sin_cobro=sin_cobro, recibe_codigo=recibe_codigo,
            codigo_web=codigo_web, link_vencido=hasta if link_vencido else None, oferta=es_oferta,
            tomada_en=tomada_en),
        politica=(PoliticaAceptada(version=reserva.politica_version, texto=reserva.politica_texto)
                  if reserva.politica_version is not None and reserva.politica_texto is not None else None),
        avisos=([AVISO_DEMO] if negocio.demo else []) + _sujeta(reserva, negocio, estado) + list(aclaraciones),
    )


def _sujeta(reserva: Reserva, negocio: Negocio, estado: str) -> list[str]:
    """Antes de que pague: la agenda del negocio no aparta el horario, así que puede que al pagar ya no esté."""
    if estado != "retenida" or reserva.sena == 0 or reserva.sena_vista is not None:
        return []
    from .agendas import flujo as agendas  # acá adentro: importa este módulo

    return [disponibilidad.AVISO_SUJETO] if agendas.sujeto_a_confirmacion(negocio) else []


# --- Transacciones ---


def _clave_del_telefono(telefono: str) -> int:
    """Un número de 64 bits con signo (lo que pide pg_advisory_xact_lock) que sale del teléfono normalizado."""
    return int.from_bytes(hashlib.sha256(f"res_telefono:{telefono}".encode()).digest()[:8], "big", signed=True)


def _empezar_escritura(s, telefono: str | None) -> None:
    """Primera sentencia de toda transacción que cambia reservas.

    SQLite: BEGIN IMMEDIATE toma ya el permiso de escritura de toda la base. Los que escriben quedan en fila y todo lo
    que se lee después es lo último guardado.
    Postgres: ninguna espera de un bloqueo dura más de 10 segundos (sale BaseOcupada) y, con teléfono, las operaciones
    de un mismo teléfono van de a una (bloqueo consultivo hasta el fin de la transacción). Así el tope de retenidas y la
    idempotencia son exactos sin «chequear y después insertar» entre dos transacciones. Se toma antes que cualquier
    fila, así que no arma un ciclo con los bloqueos de filas.
    """
    if s.get_bind().dialect.name == "sqlite":
        if s.connection().connection.dbapi_connection.in_transaction:
            # Sería un error de programación (la sesión ya escribió algo): BEGIN IMMEDIATE fallaría con un error que se
            # confunde con «la base está ocupada».
            raise RuntimeError("La transacción de una reserva tiene que empezar en una sesión sin cambios.")
        s.execute(text("BEGIN IMMEDIATE"))
        return
    s.execute(text("SET LOCAL lock_timeout = '10s'"))
    if telefono:
        s.execute(select(func.pg_advisory_xact_lock(_clave_del_telefono(telefono))))


# Postgres: no consiguió un bloqueo a tiempo, se trabó con otra transacción (deadlock), conflicto de serialización,
# consulta cortada por tiempo, y el servidor que cortó la conexión o está arrancando (reinicio, mantenimiento o
# cambio de servidor en Render). Los 08xxx son caídas de la conexión.
_ESPERAS_POSTGRES = {"55P03", "40P01", "40001", "57014", "57P01", "57P02", "57P03"}


def _es_espera(error: DBAPIError) -> bool:
    """¿Es un error que se arregla reintentando (la base ocupada o caída un momento)? Lo demás es un error nuestro."""
    if error.connection_invalidated:  # SQLAlchemy ya sabe que se perdió la conexión: el reintento usa otra
        return True
    original = error.orig
    codigo_sqlite = getattr(original, "sqlite_errorcode", None)
    if codigo_sqlite is not None:
        return codigo_sqlite & 0xFF in (5, 6)  # SQLITE_BUSY, SQLITE_LOCKED (con su código extendido)
    estado = getattr(original, "sqlstate", None)
    if estado:
        return estado in _ESPERAS_POSTGRES or estado.startswith("08")
    return _sin_conexion(error)


def _sin_conexion(error: DBAPIError) -> bool:
    """¿No se pudo abrir la conexión (la base está arrancando, el puerto cerrado)? psycopg no le pone código, y SQLAlchemy
    no le pone consulta. Con consulta, un error sin código es otra cosa (libpq rechaza una consulta mal armada) y
    reintentar no la arregla. Puede ser también una clave mal puesta: por eso _traducido lo deja en el log."""
    return (isinstance(error, OperationalError) and error.statement is None and hasattr(error.orig, "sqlstate")
            and error.orig.sqlstate is None)


@contextmanager
def _transaccion(telefono: str | None = None, *, escribe: bool = True):
    """Una sesión nueva con su transacción. Ninguna función de este módulo recibe una sesión de afuera.

    Errores de la base: si se arreglan reintentando, BaseOcupada («probá de nuevo»); si no, ErrorInterno. En los dos
    casos sin el error original encadenado: su texto trae los parámetros de la consulta (nombre, teléfono, email) y
    terminaría en el log. Al log va solo el tipo de error.
    """
    with sesion() as s:
        try:
            if escribe:
                _empezar_escritura(s, telefono)
            yield s
        except (PoolAgotado, DBAPIError) as error:
            if isinstance(error, DBAPIError):
                try:
                    s.rollback()
                except DBAPIError:
                    pass
            raise _traducido(error) from None


def _traducido(error: PoolAgotado | DBAPIError) -> ErrorDeConsulta:
    """BaseOcupada si se arregla reintentando; si no, ErrorInterno. Al log va solo el tipo de error, nunca su texto."""
    if isinstance(error, PoolAgotado) or _es_espera(error):
        if not isinstance(error, PoolAgotado) and _sin_conexion(error):
            registro.warning("Reservas: no se pudo conectar a la base (%s); se pide probar de nuevo",
                             type(error.orig).__name__)
        return BaseOcupada(_BASE_OCUPADA)
    registro.warning("Reservas: error de la base %s (%s)", type(error.orig).__name__,
                     getattr(error.orig, "sqlstate", None) or getattr(error.orig, "sqlite_errorname", "?"))
    return ErrorInterno(_ERROR_INTERNO)


@contextmanager
def errores_de_la_base():
    """Para las consultas que no pasan por _transaccion (buscar negocios, ver servicios, ver horarios): los mismos
    errores que reservar, para que el agente y la web sepan si conviene reintentar. Lo usan mcp_server y rutas."""
    try:
        yield
    except (PoolAgotado, DBAPIError) as error:
        raise _traducido(error) from None


def _viva(momento: datetime):
    """Las reservas que ocupan su horario: confirmadas y retenidas que todavía no vencieron."""
    return or_(Reserva.estado == "confirmada", and_(Reserva.estado == "retenida", Reserva.vence > momento))


def _tomar(s, reserva_id: object) -> Reserva | None:
    """La reserva con su fila bloqueada hasta el fin de la transacción (en Postgres; SQLite ya escribe de a uno).

    Mismo bloqueo y mismo orden que ocupar_bloques: primero la fila de la reserva, después los bloques.
    """
    if not es_id(reserva_id):
        return None
    # populate_existing: si la reserva ya estaba cargada en la sesión, se leen los datos de ahora y no los de antes.
    return s.scalars(select(Reserva).where(Reserva.id == reserva_id).with_for_update(key_share=True)
                     .execution_options(populate_existing=True)).first()


def _compartir_negocio(s, negocio_id: str) -> bool:
    """Toma la fila del negocio de forma compartida: no estorba a otras reservas, solo espera a quien cierra días, lo
    edita o lo desactiva. Devuelve si está activo, leído con la fila ya tomada."""
    return s.scalar(select(Negocio.activo).where(Negocio.id == negocio_id).with_for_update(read=True, key_share=True))


def _cerraron_despues_de_vencer(s, reserva: Reserva) -> bool:
    """¿El negocio cerró ese horario cuando la retención ya había vencido? El lugar ya no estaba guardado: un pago que
    llega tarde no lo recupera. Si cerró con la retención viva, gana la retención, que ya estaba."""
    if reserva.vence is None:
        return False
    _compartir_negocio(s, reserva.negocio_id)
    return bool(disponibilidad.cierres_entre(s, reserva.negocio_id, reserva.inicio, reserva.fin, de=(
        Excepcion.creado >= reserva.vence,
        or_(Excepcion.recurso_id.is_(None), Excepcion.recurso_id == reserva.recurso_id))))


def _mismo_telefono(reserva: Reserva, telefono: str) -> bool:
    return hmac.compare_digest(reserva.cliente_telefono.encode(), telefono.encode())


def _de_quien_llama(reserva: Reserva | None, telefono: str) -> Reserva | None:
    """La reserva, si el teléfono es el suyo y no hubo demasiados teléfonos equivocados (5 en 24 horas).

    Si no, None, y quien llama recibe el mismo «no existe» que si no existiera. Lo usan ver_reserva con teléfono y
    reservar (el mismo pedido repetido). Cancelar ya no: pide el código para ver y cancelar.
    """
    if reserva is None:
        return None
    if limites.intentos_fallidos.bloqueada(reserva.id):
        return None
    if not _mismo_telefono(reserva, telefono):
        limites.intentos_fallidos.fallo(reserva.id)
        return None
    return reserva


def _por_que_no_esta_libre(inicio: datetime, momento: datetime) -> ErrorDeConsulta:
    """El error para un horario que no salió en horarios_libres, con el motivo cuando no es que otro lo tomó.

    El horario que se reserva lo eligió la persona minutos antes: si ya pasó o quedó dentro de la anticipación
    mínima, decir «ya no está libre» la haría creer que otra persona se lo ganó.
    """
    a = ajustes()
    if inicio <= momento:
        return HorarioPasado("Ese horario ya pasó: pedí los horarios de nuevo y elegí otro.")
    if inicio < momento + timedelta(minutes=a.anticipacion_minutos):
        return HorarioPasado(f"Ese horario ya quedó muy cerca: los turnos se reservan con al menos "
                             f"{a.anticipacion_minutos} minutos de anticipación. Pedí los horarios de nuevo y elegí otro.")
    if inicio.astimezone(ZONA_HORARIA).date() > momento.astimezone(ZONA_HORARIA).date() + timedelta(
            days=a.dias_adelante):
        return DatoInvalido(f"Ese día todavía no se puede reservar: se reserva hasta {a.dias_adelante} días adelante.")
    return HorarioOcupado(_NO_LIBRE)


# --- La máquina de estados ---


def retener(horario_id: object, nombre: object, telefono: object, email: object = None, *, canal: str,
            ahora: datetime | None = None, no_retener: Exception | None = None,
            codigo: object = None, via: object = None, politica_version: object = None,
            oferta: str | None = None, agenda=None) -> ReservaPublica:
    """Reserva un horario que devolvió ver_horarios. Con seña queda retenida; sin seña, confirmada.

    Si ese teléfono ya tiene una reserva viva en ese mismo horario, la devuelve (ya_existia = true) sin cambiar nada.
    Con no_retener (el negocio no puede cobrar la seña ahora), solo hace eso: si no hay una igual, levanta ese error y
    no reserva nada.
    codigo: el código para ver y cancelar que generó el navegador (la web). Se guarda su huella solo si esta llamada
    crea la reserva: el pedido repetido no suma códigos (si no, con el nombre, el teléfono y el horario de otra persona
    alguien se agregaría un código para cancelar su turno). Con el código que ya es de la reserva viva de ese horario,
    la devuelve aunque cambien el nombre o el teléfono o haya pasado el rato (es su dueña).
    via: de qué link vino (solo la web; metricas.via_para la lleva a la lista fija). Es una pista para contar, nunca un
    permiso: no cambia nada de lo que sigue.
    politica_version: la versión de la política de cancelación que la persona tuvo delante (la de ver_servicios o
    ver_negocio). Opcional: si viene y ya no es la vigente, PoliticaCambio y no se reserva. Venga o no, la reserva
    guarda la versión vigente y su texto exacto (lo aceptado), y eso no se edita más.
    oferta: solo desde tomar_oferta. El número de la retenida que guarda ese horario para alguien de la lista de espera,
    con su código (el del mail) en «codigo». Si el código es el de esa oferta, el servicio no pide seña y el horario es
    el suyo, la oferta deja el lugar en esta misma transacción y la reserva sigue el camino de siempre (queda
    confirmada, con sus avisos y su tope). Si algo falla, no cambió nada: la oferta sigue como estaba. La reserva guarda
    la política que tenía la oferta: es la que la persona tuvo delante en el mail.
    agenda: lo que dice la agenda del negocio (agendas.flujo.Mirada), leído antes de llamar. La app entra siempre por
    agendas.flujo.retener, que la trae. Con una externa, un horario que allá no está libre no se reserva, y sin seña
    queda «retenida» PLAZO_PARA_ANOTAR hasta que se anota allá (terminar_sin_sena).
    Errores: DatoInvalido (datos del cliente, horario_id, código o politica_version), NoExiste, HorarioOcupado,
    LimiteDeRetenidas, LimiteSinSena, PoliticaCambio, TransicionInvalida (una oferta que no se puede tomar),
    BaseOcupada.
    """
    validar_canal(canal)
    if politica_version is not None and (type(politica_version) is not int or not 0 <= politica_version <= 1_000_000):
        raise DatoInvalido("«politica_version» es el número de versión de la política que devuelve ver_servicios.")
    if oferta is not None:
        codigo = accesos.validar_formato(codigo)  # lo generó el sistema: no hace falta mirar si es adivinable
    elif codigo is not None:
        codigo = accesos.validar_para_registrar(codigo)
    try:
        servicio_id, recurso_id, inicio = leer_horario_id(horario_id)
    except HorarioInvalido as error:
        raise DatoInvalido(str(error)) from None
    nombre = validar_nombre(nombre)
    telefono = normalizar_telefono(telefono)
    email = validar_email(email)
    momento = ahora or _ahora()

    with _transaccion(telefono) as s:
        servicio = s.get(Servicio, servicio_id)
        recurso = s.get(Recurso, recurso_id)
        negocio = s.get(Negocio, servicio.negocio_id) if servicio else None
        if not (servicio and recurso and negocio and servicio.activo and recurso.activo and negocio.activo
                and recurso.negocio_id == negocio.id):
            raise NoExiste("Ese horario ya no existe: pedí los horarios de nuevo.")

        # Idempotencia, solo para un reintento de verdad: la misma reserva viva, hecha hace menos de los minutos de
        # retención, con el mismo teléfono, el mismo horario y el mismo nombre. Fuera de eso, quien llama recibe lo
        # mismo que cualquiera («ya no está libre»): si no, con el teléfono de otra persona y un horario ocupado se
        # sabría que esa persona tiene ese turno y se conseguiría su número de reserva, que con el teléfono alcanza
        # para ver el turno.
        # El teléfono se compara como en ver_reserva (_de_quien_llama): con el nombre y el horario de una reserva
        # ajena, probar teléfonos acá también cuenta para los 5 equivocados por día. Si no, el correcto devolvería la
        # reserva con su número.
        retencion = timedelta(minutes=ajustes().minutos_retencion)
        mismo_horario = (Reserva.negocio_id == negocio.id, Reserva.inicio == inicio, Reserva.servicio_id == servicio.id,
                         Reserva.recurso_id == recurso.id, Reserva.inicio > momento, _viva(momento))
        if codigo is not None:
            # Quien manda el código que ya es de la reserva viva de ese horario es su dueña (un código no se adivina):
            # recibe la suya aunque haya cambiado un dato o haya pasado el rato. La respuesta anterior se pudo perder
            # (corte de datos) y, si no, la página olvidaría el único código de un turno que sí se hizo. No dice nada
            # que el código no diga ya, y no registra otro código.
            for viva in s.scalars(select(Reserva).where(*mismo_horario)).all():
                if viva.id == oferta:
                    continue  # la oferta que se está tomando no es «la misma reserva»: es la que deja el lugar
                if accesos.verificar(s, viva, codigo, momento) == "ok":
                    # Con un código que no muestra a la persona, el aviso sale siempre que venga un email: si saliera
                    # solo cuando no coincide, serviría para probar direcciones.
                    otro_email = email is not None and (accesos.sin_la_persona(s) or email != viva.cliente_email)
                    return _publicar(s, viva, momento, ya_existia=True,
                                     aclaraciones=(AVISO_EMAIL_SIN_CAMBIAR,) if otro_email else ())
        recientes = s.scalars(select(Reserva).where(*mismo_horario, Reserva.creado > momento - retencion)
                              .order_by(Reserva.creado)).all()
        for previa in recientes:
            if previa.id == oferta:
                continue
            if catalogo._normal(previa.cliente_nombre) != catalogo._normal(nombre):
                # Otro nombre con otro teléfono es otra persona que eligió el mismo horario: no cuenta. Otro nombre con
                # el teléfono de la reserva es alguien que prueba nombres: cuenta como un teléfono equivocado.
                if _mismo_telefono(previa, telefono) and not limites.intentos_fallidos.bloqueada(previa.id):
                    limites.intentos_fallidos.fallo(previa.id)
                continue
            if _de_quien_llama(previa, telefono) is not None:
                # El email no se cambia: quien sabe el nombre, el teléfono y el horario se mandaría el código a sí
                # mismo. Pero se dice, así quien lo corrigió no lo da por corregido. Sale siempre que el pedido trae un
                # email, coincida o no: si saliera solo cuando no coincide, serviría para probar direcciones.
                return _publicar(s, previa, momento, ya_existia=True,
                                 aclaraciones=(AVISO_EMAIL_SIN_CAMBIAR,) if email is not None else ())
        if no_retener is not None:
            raise no_retener
        afuera = agenda is not None and agenda.externa
        if not afuera and _agenda_externa(negocio):
            raise _agenda_caida()  # le cargaron una agenda externa en este instante: que pida de nuevo
        # La oferta de la lista de espera que guardaba este horario le deja el lugar a esta reserva (ver «oferta»).
        de_la_oferta = _soltar_oferta(s, oferta, codigo, servicio, recurso, inicio, momento) if oferta is not None \
            else None

        # Cerrar días (bloqueos.cerrar) toma la fila del negocio: así la reserva entra antes, y el dueño la ve, o
        # espera y ya encuentra el día cerrado. Editarlo y desactivarlo, igual: lo que se leyó arriba pudo cambiar en
        # esa espera.
        if not _compartir_negocio(s, negocio.id) or \
                not s.scalar(select(Servicio.activo).where(Servicio.id == servicio.id)):
            raise NoExiste("Ese horario ya no existe: pedí los horarios de nuevo.")
        # La política se lee con la fila del negocio tomada: cambiarla (ficha.guardar) también la toma, así que la que
        # se guarda en la reserva es la que vale en este momento.
        vigente = politica.de(s, negocio.id)
        if politica_version is not None and politica_version != vigente.version:
            raise PoliticaCambio(POLITICA_CAMBIO)
        aceptada = (vigente.version, vigente.texto)
        if de_la_oferta is not None and de_la_oferta.politica_version is not None \
                and de_la_oferta.politica_texto is not None:
            aceptada = (de_la_oferta.politica_version, de_la_oferta.politica_texto)
        # Reglas, excepciones, anticipación y días hacia adelante. Quién se queda con el horario lo decide después el
        # UNIQUE de res_bloques (regla 2), no esta lectura.
        dia = inicio.astimezone(ZONA_HORARIA).date()
        libres = horarios_libres(s, servicio, dia, dia, ahora=momento)
        if not any(h.recurso_id == recurso.id and h.inicio == inicio for h in libres):
            raise _por_que_no_esta_libre(inicio, momento)
        if afuera and agenda.firme is None and not any(h.recurso_id == recurso.id and h.inicio == inicio
                                                       for h in agenda.filtrar(libres)):
            raise HorarioOcupado(_NO_LIBRE)

        retiene = servicio.sena > 0
        sin_anotar = afuera and not retiene and agenda.firme is None
        if retiene:
            # La retención nunca pasa del inicio del turno (un pago hecho con el turno empezado no confirma). Solo
            # se nota con RESERVAS_ANTICIPACION_MINUTOS menor que la retención; y si ya casi no queda tiempo para
            # pagar, no se entrega un link que vence enseguida.
            if inicio - momento < timedelta(minutes=MINIMO_RETENCION):
                raise HorarioPasado("Ese horario empieza muy pronto y ya no da el tiempo para pagar la seña. Pedí los "
                                    "horarios de nuevo y elegí otro.")
            # Las del negocio de demostración se cuentan aparte de las de los negocios reales: ahí la seña es simulada
            # y cualquiera puede hacer reservas de prueba con el teléfono de otra persona (no se verifica).
            esperando = s.scalar(select(func.count()).select_from(Reserva).join(
                Negocio, Negocio.id == Reserva.negocio_id).where(
                Reserva.cliente_telefono == telefono, Reserva.estado == "retenida", Reserva.vence > momento,
                Negocio.demo == negocio.demo))
            if esperando >= TOPE_RETENIDAS:
                # No manda solo a cancelar: quien no hizo esas reservas no tiene el código para cancelarlas.
                raise LimiteDeRetenidas(
                    f"Ese teléfono ya tiene {TOPE_RETENIDAS} reservas esperando el pago de la seña. Las que no se pagan "
                    f"se liberan solas en {ajustes().minutos_retencion} minutos como mucho: esperá y probá de nuevo. Si "
                    "las hiciste vos, también podés pagar o cancelar alguna.")
        else:
            # Se cuenta en esta misma transacción: _transaccion(telefono) pone en fila los pedidos de un mismo teléfono.
            # Cuentan solo los turnos de ese teléfono que están a este mismo nombre (comparado como en el pedido
            # repetido). El teléfono no se verifica: si contaran todos, quien solo sabe el número de otra persona
            # sabría cuántos turnos tiene ella en este negocio, por el error o por cuántas reservas le dejan hacer.
            # Así, con otro nombre siempre ve su cupo entero. El nombre se compara acá y no en la consulta: no hay
            # forma de sacar tildes igual en SQLite y en Postgres, y son las pocas filas de un teléfono en un negocio.
            a_nombre_de = s.scalars(select(Reserva.cliente_nombre).where(
                Reserva.cliente_telefono == telefono, Reserva.negocio_id == negocio.id,
                or_(Reserva.estado == "confirmada",
                    # Las que se están anotando en una agenda externa: también van a ser un turno.
                    and_(Reserva.estado == "retenida", Reserva.sena == 0, Reserva.espera_id.is_(None),
                         Reserva.vence > momento)),
                Reserva.inicio > momento)).all()
            quien_pide = catalogo._normal(nombre)
            por_delante = sum(1 for otro in a_nombre_de if catalogo._normal(otro) == quien_pide)
            if por_delante >= TOPE_SIN_SENA:
                if negocio.demo:  # no se manda a nadie a llamar a un negocio inventado
                    raise LimiteSinSena(
                        f"Ya hay {TOPE_SIN_SENA} reservas de prueba por delante a ese nombre y ese teléfono en este "
                        "negocio de demostración. Para hacer otra, cancelá alguna o esperá a que pasen.")
                raise LimiteSinSena(
                    f"Ya hay {TOPE_SIN_SENA} turnos por delante a ese nombre y ese teléfono en este negocio. Para "
                    "sacar otro, cancelá alguno o comunicate con el negocio.")
            if not negocio.demo and de_la_oferta is None:
                _frenar_si_llueven(s, negocio.id, momento)

        reserva = Reserva(
            id=uuid.uuid4().hex, creado=momento, negocio_id=negocio.id, servicio_id=servicio.id, recurso_id=recurso.id,
            inicio=inicio, fin=inicio + timedelta(minutes=servicio.duracion_minutos),
            buffer_minutos=servicio.buffer_minutos, estado="retenida" if retiene or sin_anotar else "confirmada",
            vence=(min(momento + retencion, inicio) if retiene
                   else min(momento + PLAZO_PARA_ANOTAR, inicio) if sin_anotar else None), origen=canal,
            via=metricas.via_para(canal, via), confirmada_en=None if retiene or sin_anotar else momento,
            cliente_nombre=nombre, cliente_telefono=telefono, cliente_email=email,
            servicio_nombre=servicio.nombre, precio=servicio.precio, sena=servicio.sena,
            politica_version=aceptada[0], politica_texto=aceptada[1],
            espera_id=de_la_oferta.espera_id if de_la_oferta is not None else None,
            id_externo_agenda=agenda.firme if afuera else None)
        if afuera and agenda.firme is not None and de_la_oferta is not None:
            de_la_oferta.id_externo_agenda = None  # el turno de allá es, desde ahora, el de esta reserva
        ocupar_bloques(s, reserva, ahora=momento)
        if codigo is not None:
            # El de una oferta llegó por mail; el otro lo generó el navegador.
            accesos.guardar(s, reserva, codigo, "mail" if de_la_oferta is not None else "web")
        solto_otra = False
        if not retiene and not sin_anotar:
            avisos.anotar_reserva(s, reserva, "reserva_confirmada", ahora=momento)
            solto_otra = _espera_cumplida(s, reserva, momento)
        publica = _publicar(s, reserva, momento, ya_existia=False)
        s.commit()
    if solto_otra:
        se_libero(publica.negocio.id, ahora=momento)
    return publica


def tope_sin_sena_por_hora() -> int:
    return ajustes().sin_sena_por_hora


def tope_sin_sena_por_dia() -> int:
    return ajustes().sin_sena_por_dia


def _frenar_si_llueven(s, negocio_id: str, momento: datetime) -> None:
    """El tope de reservas sin seña de un negocio real, por hora y por día (LimiteDelNegocio si ya llegó).

    Una reserva sin seña queda confirmada al instante, y ni el teléfono ni el nombre se verifican: los topes por
    teléfono y el límite por IP, solos, no alcanzan para cuidar la agenda de un negocio. Por eso este tope cuenta lo
    único que no se puede inventar: las reservas que ya están guardadas en ese negocio, lleguen por la web o por un
    agente, desde una conexión o desde muchas.

    Cuentan todas las que se crearon, también las que después se cancelaron: cancelar no devuelve el lugar (quien
    reserva tiene el código para cancelar). No cuentan las que toman una oferta de la lista de espera (esa persona
    tiene un código que le mandó el sistema) ni las del demo.

    Dos pedidos a la vez pueden pasar los dos con un lugar solo: es un freno, no una cuenta exacta (la fila del
    negocio se comparte, no se toma). El costo: mientras dura el tope, tampoco reserva sin seña quien sí quería un
    turno; se le dice que pruebe más tarde o se comunique con el negocio. Los servicios con seña no cambian."""
    hechas = s.scalars(select(Reserva.creado).where(
        Reserva.negocio_id == negocio_id, Reserva.sena == 0, Reserva.espera_id.is_(None),
        # Un turno que se pasó de horario es uno solo: la reserva de antes queda con «reemplazada_por» y no cuenta.
        Reserva.reemplazada_por.is_(None), Reserva.creado > momento - timedelta(days=1))).all()
    en_la_hora = sum(1 for creado in hechas if creado > momento - timedelta(hours=1))
    if en_la_hora >= tope_sin_sena_por_hora() or len(hechas) >= tope_sin_sena_por_dia():
        # Al log, solo el negocio: nada de quien pide.
        registro.warning("Reservas: el negocio %s llegó al tope de reservas sin seña (%s en la hora, %s en el día)",
                         negocio_id, en_la_hora, len(hechas))
        raise LimiteDelNegocio(
            "Este negocio recibió muchas reservas sin seña en poco tiempo y por ahora no toma más por acá. Probá de "
            "nuevo más tarde o comunicate con el negocio.")


# --- Con una agenda externa (agendas/flujo.py habla con ella; acá, lo que le pasa a la reserva) ---


def _agenda_externa(negocio: Negocio) -> bool:
    from .agendas import fuentes  # acá adentro: importa este módulo

    return fuentes.externa(negocio)


def _agenda_caida() -> ErrorDeConsulta:
    from .agendas import flujo as agendas

    return agendas.AgendaCaida(agendas._CAIDA)


def agenda_ocupada(reserva: Reserva, momento: datetime) -> bool:
    """¿Alguien está hablando con la agenda del negocio por esta reserva?"""
    return reserva.agenda_en_uso is not None and reserva.agenda_en_uso > momento


def terminar_sin_sena(reserva_id: str, *, ahora: datetime, ya_existia: bool = False) -> ReservaPublica:
    """La reserva sin seña ya quedó anotada en la agenda del negocio: pasa a confirmada. Una con seña, nunca por acá: esa
    la confirma solo registrar_pago. HorarioOcupado si se pasó el plazo y el horario ya es de otra."""
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None:
            raise NoExiste(_NO_EXISTE)
        if reserva.sena > 0 or reserva.espera_id is not None or not reserva.id_externo_agenda:
            raise TransicionInvalida("Esa reserva no se confirma así.")
        if reserva.estado not in ("retenida", "vencida", "confirmada"):
            raise TransicionInvalida("Esa reserva se canceló: para ese turno hay que reservar de nuevo.")
        if reserva.estado != "confirmada":
            if _cerraron_despues_de_vencer(s, reserva):
                raise HorarioOcupado(_NO_LIBRE)
            reserva.estado, reserva.confirmada_en, reserva.vence = "confirmada", ahora, None
            ocupar_bloques(s, reserva, ahora=ahora)
            avisos.anotar_reserva(s, reserva, "reserva_confirmada", ahora=ahora)
        publica = _publicar(s, reserva, ahora, ya_existia=ya_existia)
        s.commit()
    return publica


def guardar_lugar_pagado(reserva_id: str, mp_payment_id: str, *, pagado: datetime, en_uso: datetime,
                         ahora: datetime) -> Reserva | None:
    """Llegó el pago verificado de una retenida (o de una que ya venció y cuyo horario sigue libre): se le guarda el lugar
    mientras se la anota en la agenda del negocio. No la confirma.

    None si no hay nada que asegurar: registrar_pago ya sabe qué decir (ya estaba anotado o confirmada, es un segundo
    pago, no hay turno). AgendaEnUso si lo está haciendo otro."""
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None or reserva.estado not in ("retenida", "vencida") or reserva.inicio <= pagado \
                or reserva.fin <= ahora or s.scalar(select(Pago.id).where(
                    or_(Pago.mp_payment_id == mp_payment_id,
                        and_(Pago.reserva_id == reserva.id, Pago.estado == "aprobado"))).limit(1)) is not None:
            return None
        if agenda_ocupada(reserva, ahora):
            from .agendas import flujo as agendas

            raise agendas.AgendaEnUso(agendas._ESPERA)
        if _cerraron_despues_de_vencer(s, reserva):
            return None
        reserva.estado, reserva.vence = "retenida", max(reserva.vence, ahora + PLAZO_PAGADA)
        reserva.sena_vista, reserva.agenda_en_uso = reserva.sena_vista or ahora, en_uso
        try:
            ocupar_bloques(s, reserva, ahora=ahora)
        except HorarioOcupado:
            return None  # se deshizo entera: registrar_pago va a encontrar lo mismo y lo anota sin turno
        s.commit()
        return reserva


def registrar_conflicto(reserva_id: str, mp_payment_id: str, *, monto: int, pagado: datetime, ahora: datetime) -> str:
    """Se pagó la seña y en la agenda del negocio el horario ya era de otro turno: la reserva pasa a «conflicto», no se
    confirma y suelta su lugar. El pago queda pago_sin_turno, como cualquier seña sin turno: la devuelve el negocio, que
    recibe el aviso, y a la persona le llega un mail que lo explica. Todo en una transacción. Devuelve «conflicto», o lo
    que corresponda si en el medio la reserva cambió."""
    try:
        with _transaccion() as s:
            reserva = _tomar(s, reserva_id)
            if reserva is None:
                raise NoExiste(_NO_EXISTE)
            reserva.agenda_en_uso = None
            en_conflicto = reserva.estado in ("retenida", "vencida")
            if en_conflicto:
                if not _pagar_sin_turno(s, reserva, mp_payment_id, monto, pagado):
                    return "ya_registrado"
                reserva.estado = "conflicto"
                s.flush()
                s.execute(delete(Bloque).where(Bloque.reserva_id == reserva.id))
                avisos.anotar(s, reserva.negocio_id, "conflicto", reserva_id=reserva.id, mp_payment_id=mp_payment_id,
                              ahora=ahora)
                avisos.anotar_conflicto(s, reserva, ahora=ahora)
            negocio_id = reserva.negocio_id
            _guardar_pago(s)
        if not en_conflicto:  # la cancelaron mientras se hablaba con la agenda
            return _anotar_sin_turno(reserva_id, mp_payment_id, monto, pagado, ahora)
    except _PagoRepetido:
        return "ya_registrado"
    se_libero(negocio_id, ahora=ahora)
    return "conflicto"


def soltar_oferta_tomada_afuera(oferta_id: str) -> None:
    """Una oferta sin seña cuyo horario, en la agenda del negocio, ya es de otro: deja de estar guardada."""
    with _transaccion() as s:
        oferta = _tomar(s, oferta_id)
        oferta.agenda_en_uso = None
        if oferta.estado == "retenida":
            oferta.estado = "vencida"
            s.flush()
            s.execute(delete(Bloque).where(Bloque.reserva_id == oferta.id))
        s.commit()


# --- La lista de espera (espera.py arma las ofertas; acá, lo que les pasa como reservas) ---

_OFERTA_CON_SENA = ("Ese turno pide seña: se confirma solo cuando se acredita el pago. Pedí el link de pago desde el link "
                    "del mail.")
_OFERTA_QUE_NO_ESTA = "Ese turno ya no está guardado para vos: la oferta se canceló."
_FALTA_TELEFONO = ("Para tomar el turno hace falta un teléfono: es el que usa el negocio si tiene que avisarte algo del "
                   "turno.")


def _soltar_oferta(s, oferta_id: str, codigo: str, servicio: Servicio, recurso: Recurso, inicio: datetime,
                   momento: datetime) -> Reserva:
    """La retenida de una oferta sin seña le deja el lugar a la reserva que la toma: con su fila tomada, pasa a
    «vencida» y suelta sus bloques, todo en la transacción de retener (si retener falla, se deshace y la oferta sigue).

    Solo con el código de esa oferta y para su mismo servicio, profesional y horario. Con seña, nunca: una oferta con
    seña la confirma solo el pago verificado. Una oferta ya vencida también vale, como un pago que llega tarde: si el
    horario sigue libre, retener lo toma; si no, da HorarioOcupado."""
    hold = _tomar(s, oferta_id)
    if hold is None or hold.espera_id is None or accesos.verificar(s, hold, codigo, momento) != "ok" \
            or (hold.servicio_id, hold.recurso_id, hold.inicio) != (servicio.id, recurso.id, inicio):
        raise NoExiste(_NO_ENCONTRADA_CON_CODIGO)
    if hold.sena > 0 or servicio.sena > 0:
        raise TransicionInvalida(_OFERTA_CON_SENA)
    if hold.estado not in ("retenida", "vencida"):
        raise TransicionInvalida(_OFERTA_QUE_NO_ESTA)
    hold.estado = "vencida"
    s.flush()
    s.execute(delete(Bloque).where(Bloque.reserva_id == hold.id))
    return hold


def _espera_cumplida(s, reserva: Reserva, momento: datetime) -> bool:
    """Un turno que salió de la lista de espera quedó confirmado: esa espera ya tiene su turno. Se llama con la fila de
    la reserva tomada, en la transacción que la confirma (primero las reservas y después la espera, siempre).

    Si lo que se confirmó es una oferta vieja (un pago que entró tarde, o se tomó tarde y el horario seguía libre), la
    persona puede tener guardado además el turno que se le ofreció después: se suelta acá mismo, así no se queda con
    dos. Devuelve si soltó alguno: quien llama lo ofrece a la siguiente con se_libero, después de su commit."""
    if not reserva.espera_id:
        return False

    def soltar(**candado) -> bool:
        otras = s.scalars(select(Reserva).where(
            Reserva.espera_id == reserva.espera_id, Reserva.id != reserva.id, Reserva.estado == "retenida",
            Reserva.vence > momento).order_by(Reserva.id).with_for_update(key_share=True, **candado)
            .execution_options(populate_existing=True)).all()
        for otra in otras:
            otra.estado = "vencida"
        if otras:
            s.flush()
            s.execute(delete(Bloque).where(Bloque.reserva_id.in_([otra.id for otra in otras])))
        return bool(otras)

    solto = soltar()
    s.execute(update(Espera).where(Espera.id == reserva.espera_id, Espera.estado.in_(("activa", "ofrecida")))
              .values(estado="reservo").execution_options(synchronize_session=False))
    # Otra vez: si en ese instante se le estaba ofreciendo otro turno, el UPDATE de arriba esperó a que se guardara y
    # recién ahora se ve. Ya con la fila de la espera tomada no se espera por una reserva (sería el orden al revés).
    return soltar(skip_locked=True) or solto


def tomar_oferta(reserva_id: object, codigo: object, telefono: object = None, *,
                 ahora: datetime | None = None) -> ReservaPublica:
    """Lo que hace la persona de la lista de espera con el link del mail: tomar el turno que se le guardó. Solo con el
    código de esa oferta (el mismo NoExiste si no es, o si esa reserva no es una oferta).

    - Con seña no confirma nada: devuelve la oferta como está, para que pagos/flujo.py le sume el link de pago. La confirma
      solo el pago verificado (registrar_pago), como a cualquier reserva con seña.
    - Sin seña, la reserva se hace con retener (el camino de cualquier reserva sin seña) y la oferta le deja el lugar.
      Repetirlo devuelve esa misma reserva (ya_existia).
    El teléfono hace falta si la persona no lo dejó al anotarse en la lista; si lo dejó, vale ese.
    Errores: los de retener, DatoInvalido (código o teléfono), NoExiste, CodigoVencido.
    """
    codigo = accesos.validar_formato(codigo)
    telefono = _o_nada(telefono)
    if telefono is not None:
        telefono = normalizar_telefono(telefono)
    momento = ahora or _ahora()
    with _transaccion(telefono) as s:
        oferta = _con_el_codigo(s, reserva_id, _tomar(s, reserva_id), codigo, momento)
        if oferta.espera_id is None:
            raise NoExiste(_NO_ENCONTRADA_CON_CODIGO)
        retenida = _estado_visible(oferta, momento) == "retenida"
        if oferta.sena > 0 or oferta.confirmada_en is not None:
            if retenida and not oferta.cliente_telefono:
                if telefono is None:
                    raise DatoInvalido(_FALTA_TELEFONO)
                oferta.cliente_telefono = telefono
            publica = _publicar(s, oferta, momento, ya_existia=True)
            s.commit()
            return publica
        telefono = oferta.cliente_telefono or telefono
        if not telefono:
            raise DatoInvalido(_FALTA_TELEFONO)
        horario_id = armar_horario_id(oferta.servicio_id, oferta.recurso_id, oferta.inicio)
        oferta_id, nombre, email, canal = oferta.id, oferta.cliente_nombre, oferta.cliente_email, oferta.origen
    from .agendas import flujo as agendas  # acá adentro: importa este módulo

    return agendas.tomar_oferta_sin_sena(oferta_id, horario_id, nombre, telefono, email, canal=canal, ahora=momento,
                                         codigo=codigo)


def se_libero(negocio_id: str, *, ahora: datetime | None = None) -> None:
    """Para llamar después del commit de quien dejó un horario libre (una cancelación, un horario que el dueño liberó):
    se lo saca de la agenda externa del negocio, si usa una, y se lo ofrece a la lista de espera, si hay alguien. Nunca
    levanta un error (ver espera.se_libero)."""
    from . import espera  # acá adentro: importan este módulo
    from .agendas import flujo as agendas

    agendas.soltar_pendientes(negocio_id, ahora=ahora)
    espera.se_libero(negocio_id, ahora=ahora)


def confirmar(reserva_id: object, *, ahora: datetime | None = None) -> ReservaPublica:
    """Pasa una retenida a confirmada (llegó el pago). Confirmar una confirmada no cambia nada.

    Hoy la app no la llama (el aviso de pago confirma con registrar_pago): la usan los tests de la máquina de
    estados. Nunca una tool ni una ruta pública, que confirmarían sin pagar.
    Pago tardío: si la reserva ya venció y su horario sigue libre, se confirma y lo vuelve a ocupar; si el horario ya
    es de otra reserva, HorarioOcupado y no cambia nada. Siempre vuelve a ocupar sus bloques (ocupar_bloques sabe
    soltar y retomar los propios): así, aunque la reserva se haya leído vieja, nunca queda confirmada sin horario.
    """
    momento = ahora or _ahora()
    solto_otra = False
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None:
            raise NoExiste(_NO_EXISTE)
        if reserva.estado == "cancelada":
            raise TransicionInvalida("Esa reserva está cancelada: no se puede confirmar.")
        if reserva.estado in ("asistio", "ausente"):
            raise TransicionInvalida("Ese turno ya pasó: no se puede confirmar.")
        if reserva.estado in ("retenida", "vencida"):
            if _cerraron_despues_de_vencer(s, reserva):
                raise HorarioOcupado("El negocio cerró ese horario: no se puede confirmar.")
            reserva.estado, reserva.confirmada_en = "confirmada", momento
            try:
                ocupar_bloques(s, reserva, ahora=momento)
            except HorarioOcupado:
                raise HorarioOcupado("El horario de esa reserva ya lo tomó otra persona: no se puede confirmar.") \
                    from None
            avisos.anotar_reserva(s, reserva, "reserva_confirmada", ahora=momento)
            solto_otra = _espera_cumplida(s, reserva, momento)
        publica = _publicar(s, reserva, momento, ya_existia=False)
        s.commit()
    if solto_otra:
        se_libero(publica.negocio.id, ahora=momento)
    return publica


def cancelar(reserva_id: object, *, codigo: object, ahora: datetime | None = None) -> ReservaPublica:
    """Cancela una retenida vigente o una confirmada que todavía no empezó, y suelta sus bloques. Lo que usa la persona.

    Siempre con el código para ver y cancelar: sin él (None, vacío o con mala forma) da DatoInvalido y no mira nada. Si
    no es de esa reserva, el mismo NoExiste que si no existiera; si ya terminó el turno, CodigoVencido. El teléfono ya
    no alcanza para cancelar. Cancelar una cancelada no es un error: devuelve la reserva como está, con un aviso (sirve
    para reintentar).
    """
    codigo = accesos.validar_formato(codigo)
    return _cancelar(reserva_id, codigo, ahora or _ahora())


def cancelar_por_el_negocio(reserva_id: object, *, negocio_id: str | None = None,
                            ahora: datetime | None = None) -> ReservaPublica:
    """Lo mismo que cancelar, sin código: para el negocio. Solo la llaman la ruta del panel (con ADMIN_CLAVE) y la de la
    agenda del dueño (con la llave de SU negocio, que pasa negocio_id: una reserva de otro negocio no existe para él);
    nunca una tool ni una ruta pública (test_reglas_del_modulo lo controla)."""
    return _cancelar(reserva_id, None, ahora or _ahora(), negocio_id=negocio_id)


def pedir_devolucion(s, reserva_id: str, momento: datetime) -> None:
    """Lo que se pagó por esa reserva queda en «Devolver la seña» de la agenda del dueño (reprogramar.devoluciones): el
    turno se canceló por el negocio. También un segundo pago. Aparecé no mueve plata: solo lo anota. Con la fila de la
    reserva tomada; el commit lo hace quien llama."""
    for pago in s.scalars(select(Pago).where(Pago.reserva_id == reserva_id, Pago.estado.in_(("aprobado", "pago_doble")))
                          .with_for_update()).all():
        pago.devolver_pedido = pago.devolver_pedido or momento


def _de_otro_negocio(reserva: Reserva | None, negocio_id: str | None) -> bool:
    return reserva is not None and negocio_id is not None and reserva.negocio_id != negocio_id


def _cancelar(reserva_id: object, codigo: str | None, momento: datetime, *,
              negocio_id: str | None = None) -> ReservaPublica:
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if codigo is not None:
            reserva = _con_el_codigo(s, reserva_id, reserva, codigo, momento)
        elif reserva is None or _de_otro_negocio(reserva, negocio_id):
            raise NoExiste(_NO_EXISTE)
        estado = _estado_visible(reserva, momento)
        if estado == "vencida":
            raise TransicionInvalida("Esa reserva venció porque la seña no se pagó a tiempo: el horario ya quedó libre "
                                     "y no hace falta cancelarla.")
        if estado == "cancelada" and reserva.reemplazada_por is not None:
            # No está cancelada: se pasó de horario y el turno sigue en pie con otro número. Decir «ya estaba
            # cancelada» le haría creer a la persona que canceló un turno que la sigue esperando.
            raise TransicionInvalida(
                f"Ese turno se pasó a otro horario y sigue en pie: ahora es la reserva {reserva.reemplazada_por}. Para "
                "cancelarlo, cancelá esa reserva" + (", con el mismo código." if codigo is not None else "."))
        if estado == "cancelada":
            # Cancelar de nuevo es un reintento: no es un error (la reserva ya está como se pidió).
            return _publicar(s, reserva, momento, ya_existia=False,
                             aclaraciones=("Esa reserva ya estaba cancelada: no cambió nada.",))
        if estado == "conflicto":
            raise TransicionInvalida("Esa reserva no llegó a ser un turno: en la agenda del negocio el horario ya era de "
                                     "otra persona. No hay nada que cancelar.")
        if estado in ("asistio", "ausente") or reserva.inicio <= momento:
            raise TransicionInvalida("El turno ya empezó o ya pasó: no se puede cancelar.")
        if codigo is None:
            pedir_devolucion(s, reserva.id, momento)  # canceló el negocio: la seña paga le queda para devolver
        if reserva.estado == "confirmada":
            # Una retenida que se cancela no tenía turno todavía: ni el negocio ni la persona recibieron nada.
            avisos.anotar_reserva(s, reserva, "reserva_cancelada", ahora=momento)
        reserva.estado = "cancelada"
        s.flush()
        s.execute(delete(Bloque).where(Bloque.reserva_id == reserva.id))
        publica = _publicar(s, reserva, momento, ya_existia=False)
        s.commit()
    se_libero(publica.negocio.id, ahora=momento)  # después del commit: el horario que quedó libre, a la lista de espera
    return publica


def marcar_asistencia(reserva_id: object, estado: object, *, negocio_id: str | None = None,
                      ahora: datetime | None = None) -> ReservaPublica:
    """El negocio marca si la persona vino (asistio) o faltó (ausente). Solo la llaman la ruta del panel (con
    ADMIN_CLAVE) y la de la agenda del dueño (con negocio_id: una reserva de otro negocio no existe para él).

    Por la máquina de estados: solo una confirmada, y solo cuando el turno ya terminó. Marcar lo mismo otra vez es un
    reintento y no cambia nada; para cambiar de asistio a ausente (o al revés) primero se deshace (deshacer_asistencia).
    Solo el estado y cuándo se marcó: sin notas.
    Errores: DatoInvalido (estado), NoExiste, TransicionInvalida.
    """
    if estado not in ("asistio", "ausente"):
        raise DatoInvalido("La asistencia es «asistio» o «ausente».")
    momento = ahora or _ahora()
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None or _de_otro_negocio(reserva, negocio_id):
            raise NoExiste(_NO_EXISTE)
        if reserva.estado == estado:
            return _publicar(s, reserva, momento, ya_existia=False,
                             aclaraciones=("La asistencia de ese turno ya estaba marcada así: no cambió nada.",))
        if reserva.estado in ("asistio", "ausente"):
            raise TransicionInvalida("La asistencia de ese turno ya está marcada. Si fue un error, primero deshacela.")
        if reserva.estado != "confirmada":
            raise TransicionInvalida("Solo se marca la asistencia de un turno confirmado.")
        if reserva.fin > momento:
            raise TransicionInvalida("El turno todavía no terminó: la asistencia se marca cuando termina.")
        reserva.estado, reserva.asistencia_marcada = estado, momento
        publica = _publicar(s, reserva, momento, ya_existia=False)
        s.commit()
    return publica


def se_puede_deshacer(reserva: Reserva, momento: datetime) -> bool:
    """¿La marca de asistencia es de las últimas 24 horas? Las de antes de guardar la hora no se deshacen."""
    return (reserva.estado in ("asistio", "ausente") and reserva.asistencia_marcada is not None
            and momento <= reserva.asistencia_marcada + PLAZO_PARA_DESHACER)


def deshacer_asistencia(reserva_id: object, *, negocio_id: str | None = None,
                        ahora: datetime | None = None) -> ReservaPublica:
    """Saca una marca de «vino» o «faltó» puesta por error, hasta 24 horas después: el turno vuelve a quedar como estaba
    antes de marcarlo. La llaman las mismas dos rutas que marcar_asistencia.

    No es otra forma de confirmar: solo vale para un turno que ya estaba confirmado cuando se marcó. Si no tiene marca, es
    un reintento y no cambia nada. Queda anotado cuándo se deshizo. Errores: NoExiste, TransicionInvalida.
    """
    momento = ahora or _ahora()
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None or _de_otro_negocio(reserva, negocio_id):
            raise NoExiste(_NO_EXISTE)
        if reserva.estado == "confirmada":
            return _publicar(s, reserva, momento, ya_existia=False,
                             aclaraciones=("Ese turno no tiene la asistencia marcada: no cambió nada.",))
        if reserva.estado not in ("asistio", "ausente"):
            raise TransicionInvalida("Ese turno no tiene la asistencia marcada.")
        if not se_puede_deshacer(reserva, momento):
            raise TransicionInvalida("Esa marca ya no se puede deshacer: el plazo es de 24 horas.")
        reserva.estado, reserva.asistencia_deshecha = "confirmada", momento
        publica = _publicar(s, reserva, momento, ya_existia=False)
        s.commit()
    return publica


def vencer_retenidas(*, ahora: datetime | None = None, lote: int = 500) -> int:
    """Pasa a «vencida» las retenidas cuyo plazo ya pasó y suelta sus bloques. Devuelve cuántas venció.

    Nunca espera a nadie (SKIP LOCKED): una reserva que otra transacción tiene tomada (un pago que está llegando) se
    saltea y queda para la próxima vuelta. Así no se puede trabar con ocupar_bloques ni con confirmar.
    """
    momento = ahora or _ahora()
    total = 0
    while True:
        with _transaccion() as s:
            ids = s.scalars(
                select(Reserva.id).where(Reserva.estado == "retenida", Reserva.vence <= momento)
                .order_by(Reserva.id).limit(lote).with_for_update(key_share=True, skip_locked=True)
            ).all()
            # El UPDATE vuelve a mirar estado y vencimiento: en SQLite no hay bloqueo por fila.
            vencidas = s.scalars(
                update(Reserva).where(Reserva.id.in_(ids), Reserva.estado == "retenida", Reserva.vence <= momento)
                .values(estado="vencida").returning(Reserva.id).execution_options(synchronize_session=False)
            ).all() if ids else []
            if vencidas:
                s.execute(delete(Bloque).where(Bloque.reserva_id.in_(vencidas)))
            s.commit()
        total += len(vencidas)
        if len(ids) < lote or not vencidas:
            return total


def ver_reserva(reserva_id: object, telefono: object = None, *, codigo: object = None,
                ahora: datetime | None = None) -> ReservaPublica:
    """La reserva, con el código para ver y cancelar o con el teléfono con el que se reservó (si vienen los dos, vale
    el código).

    - Con el código: hasta que termina el turno; después, CodigoVencido. Un código equivocado no traba nada.
    - Con el teléfono: también solo hasta que termina el turno, y con el límite de 5 teléfonos equivocados por día.
      Pasado el turno da el mismo «no encontramos» que un teléfono equivocado, y no cuenta como intento.
    Si no coincide, el mismo NoExiste que si no existiera. Un código o un teléfono vacío (o con solo espacios) es lo
    mismo que no mandarlo, como en todos los opcionales: los agentes suelen llenarlos con «».
    """
    codigo, telefono = _o_nada(codigo), _o_nada(telefono)
    if codigo is not None:
        codigo = accesos.validar_formato(codigo)
    elif telefono is None:
        raise DatoInvalido("Para ver una reserva hace falta el código para ver y cancelar (el del link o del mail) o "
                           "el teléfono con el que se reservó.")
    else:
        telefono = normalizar_telefono(telefono)
    momento = ahora or _ahora()
    with _transaccion(escribe=False) as s:
        reserva = s.get(Reserva, reserva_id) if es_id(reserva_id) else None
        if codigo is not None:
            reserva = _con_el_codigo(s, reserva_id, reserva, codigo, momento)
        else:
            if reserva is not None and _fin_del_turno(s, reserva) <= momento:
                reserva = None  # pasado el turno, con el teléfono ya no se ve (y no se cuenta como intento)
            reserva = _de_quien_llama(reserva, telefono)
            if reserva is None:
                raise NoExiste(_NO_ENCONTRADA)
        return _publicar(s, reserva, momento, ya_existia=False)


def _o_nada(valor: object) -> object:
    return None if isinstance(valor, str) and not valor.strip() else valor


_NUMERO_EN_VEZ_DEL_CODIGO = ("Eso es el número de reserva, no el código para ver y cancelar: el código está en el link o "
                             "en el mail de confirmación, debajo del número.")


CADENA_MAXIMA = 50  # cuántas veces se sigue un turno que se pasó de horario (cada persona lo cambia una sola vez)


def _fin_del_turno(s, reserva: Reserva) -> datetime:
    """Cuándo termina el turno de esa reserva. Si se pasó de horario, el del turno que hoy la reemplaza: hasta entonces
    la reserva de antes sigue diciendo cuál es la nueva."""
    vueltas = 0
    while reserva.reemplazada_por and vueltas < CADENA_MAXIMA:
        nueva = s.get(Reserva, reserva.reemplazada_por)
        if nueva is None:
            break
        reserva, vueltas = nueva, vueltas + 1
    return reserva.fin


def _con_el_codigo(s, reserva_id: object, reserva: Reserva | None, codigo: str, momento: datetime) -> Reserva:
    """La reserva, si el código es suyo y no venció. Si no es suyo (o la reserva no existe), el mismo NoExiste; si
    venció, CodigoVencido. Nunca mira ni suma intentos_fallidos: un código no se adivina (192 bits) y así nadie le
    puede trabar la reserva a quien tiene el suyo. El número pasado como código se explica exista o no la reserva:
    si no, la respuesta diría si existe."""
    if codigo == reserva_id:
        raise DatoInvalido(_NUMERO_EN_VEZ_DEL_CODIGO)
    resultado = accesos.verificar(s, reserva, codigo, momento) if reserva is not None else "no"
    # Un turno que se pasó de horario (reprogramar.py) se sigue abriendo con el código de la reserva de la que viene:
    # es el que la persona tiene en su mail y en su link, lo haya movido ella o con el link que le mandó el negocio.
    anterior, vueltas = (reserva.reprograma_de if reserva is not None else None), 0
    while resultado == "no" and anterior and vueltas < CADENA_MAXIMA:
        vieja = s.get(Reserva, anterior)
        if vieja is None or vieja.negocio_id != reserva.negocio_id or vieja.reemplazada_por is None:
            break
        resultado = accesos.verificar(s, vieja, codigo, momento)
        anterior, vueltas = vieja.reprograma_de, vueltas + 1
    if resultado == "vencido":
        raise CodigoVencido(_CODIGO_VENCIDO)
    if resultado != "ok":
        raise NoExiste(_NO_ENCONTRADA_CON_CODIGO)
    return reserva


def codigo_vale(reserva_id: str, codigo: object, *, ahora: datetime | None = None) -> bool:
    """¿Ese código ya sirve para ver y cancelar esa reserva? Para la web, cuando reservar devuelve una reserva que ya
    existía (ya_existia): el código que mandó solo se registra si la reserva se crea, así que la página tiene que
    saber si el link que va a mostrar anda. No dice nada nuevo: quien llama ya probó el nombre, el teléfono y el
    horario."""
    if not accesos.tiene_forma(codigo):
        return False
    momento = ahora or _ahora()
    with _transaccion(escribe=False) as s:
        reserva = s.get(Reserva, reserva_id) if es_id(reserva_id) else None
        return reserva is not None and accesos.verificar(s, reserva, codigo, momento) == "ok"


# --- La seña (lo usa pagos/; ninguna tool ni ruta pública llama a esto directo) ---


def publicar_por_id(reserva_id: str, *, ahora: datetime | None = None, ya_existia: bool = False) -> ReservaPublica:
    """La reserva como la ve quien la hizo, sin pedir el teléfono: solo para pagos/flujo.py, después de retener (que ya
    validó el teléfono) y de guardar el link de pago."""
    momento = ahora or _ahora()
    with _transaccion(escribe=False) as s:
        reserva = s.get(Reserva, reserva_id) if es_id(reserva_id) else None
        if reserva is None:
            raise NoExiste(_NO_ENCONTRADA)
        return _publicar(s, reserva, momento, ya_existia=ya_existia)


def link_guardado(reserva_id: str) -> str | None:
    """El link de pago que ya tiene la reserva (el mismo pedido repetido no crea otra preferencia)."""
    with _transaccion(escribe=False) as s:
        return s.scalar(select(Pago.link_pago).where(Pago.reserva_id == reserva_id, Pago.estado == "pendiente",
                                                     Pago.link_pago.is_not(None)).order_by(Pago.creado).limit(1))


def clave_de_cobro(reserva_id: str) -> str:
    """La clave de idempotencia del cobro de la seña: una por reserva, siempre la misma."""
    return f"sena-{reserva_id}"


def cobro_guardado(clave: str) -> tuple[str, str] | None:
    """(id en el proveedor, link) del cobro que ya se creó con esa clave de idempotencia. None si no hay."""
    with _transaccion(escribe=False) as s:
        fila = s.execute(select(Reserva.id_externo, Pago.link_pago).join(Pago, Pago.reserva_id == Reserva.id).where(
            Reserva.id == clave.removeprefix("sena-"), Reserva.clave_idempotencia == clave,
            Reserva.id_externo.is_not(None), Pago.link_pago.is_not(None)).order_by(Pago.creado).limit(1)).first()
        return (fila[0], fila[1]) if fila else None


def guardar_link(reserva_id: str, *, preference_id: str, link: str, proveedor: str = "mercadopago",
                 clave: str | None = None) -> bool:
    """Guarda el cobro de la seña como Pago «pendiente», y en la reserva con qué proveedor se creó, su id allá
    (preference_id: en Mercado Pago, la preferencia) y la clave de idempotencia. Devuelve False si no lo guardó: la
    reserva ya no está retenida, o ya tenía un pago (otro pedido igual llegó primero; vale el de ese)."""
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None or reserva.estado != "retenida":
            return False
        if s.scalar(select(Pago.id).where(Pago.reserva_id == reserva.id).limit(1)) is not None:
            return False
        reserva.proveedor_pago, reserva.id_externo = proveedor, preference_id
        reserva.clave_idempotencia = clave or clave_de_cobro(reserva.id)
        s.add(Pago(reserva_id=reserva.id, negocio_id=reserva.negocio_id, monto=reserva.sena, estado="pendiente",
                   mp_preference_id=preference_id, link_pago=link))
        s.commit()
    return True


def cancelar_sin_link(reserva_id: str, *, ahora: datetime | None = None) -> bool:
    """Suelta una retenida que se quedó sin link de pago (Mercado Pago no lo pudo crear), solo si nadie guardó un pago
    para ella mientras tanto. Devuelve si la canceló."""
    momento = ahora or _ahora()
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None or _estado_visible(reserva, momento) != "retenida":
            return False
        if s.scalar(select(Pago.id).where(Pago.reserva_id == reserva.id).limit(1)) is not None:
            return False
        reserva.estado = "cancelada"
        s.flush()
        s.execute(delete(Bloque).where(Bloque.reserva_id == reserva.id))
        negocio_id = reserva.negocio_id
        s.commit()
    se_libero(negocio_id, ahora=momento)
    return True


def _es_pago_repetido(error: IntegrityError) -> bool:
    return _falla_el_unique(error, "uq_res_pagos_mp_payment", "res_pagos.mp_payment_id")


class _PagoRepetido(Exception):
    """Otro proceso anotó el mismo pago de Mercado Pago justo antes (el UNIQUE de res_pagos.mp_payment_id)."""


def _guardar_pago(s) -> None:
    """commit; si el UNIQUE de mp_payment_id lo rechaza, _PagoRepetido (antes de que _transaccion lo traduzca)."""
    try:
        s.commit()
    except IntegrityError as error:
        s.rollback()
        if _es_pago_repetido(error):
            raise _PagoRepetido() from None
        raise


def _volcar_pago(s) -> None:
    """flush; si el UNIQUE de mp_payment_id lo rechaza, _PagoRepetido (como _guardar_pago, pero antes del commit)."""
    try:
        s.flush()
    except IntegrityError as error:
        s.rollback()
        if _es_pago_repetido(error):
            raise _PagoRepetido() from None
        raise


def registrar_pago(reserva_id: str, mp_payment_id: str, *, monto: int, pagado: datetime,
                   ahora: datetime | None = None) -> str:
    """Anota un pago de la seña que pagos/flujo.py ya verificó con el proveedor (aprobado, de esta reserva, por el monto y
    la moneda de la seña, cobrado por la cuenta del negocio). Devuelve qué pasó:

    - «confirmada»: la reserva quedó confirmada (también si había vencido y su horario seguía libre: pago tardío).
    - «pago_sin_turno»: el horario ya era de otra persona, la reserva estaba cancelada, se pagó con el turno ya
      empezado o el turno ya terminó. La reserva no cambia y se avisa al negocio para que devuelva la plata o
      reprograme. Una seña pagada antes del inicio confirma aunque el aviso se procese con el turno empezado.
    - «pago_doble»: la reserva ya tenía un pago aprobado. Vale el primero; este se anota para que el negocio lo devuelva.
    - «ya_registrado»: ese pago ya estaba anotado (el mismo aviso dos veces). No cambia nada.

    Si el turno se pasó a otro horario, el pago es del turno de hoy: el link viejo nombra la reserva de antes, que ya no
    vale. Lo que haya que devolver queda además en «Devolver la seña» de la agenda del dueño.

    Aparecé nunca devuelve plata: solo anota y avisa. Todo en una transacción, con la fila de la reserva tomada. Si la
    persona tenía guardado además otro turno de la lista de espera, se suelta en esa misma transacción
    (_espera_cumplida) y después del commit se le ofrece a la siguiente.
    """
    momento = ahora or _ahora()
    con_turno_libre: list[str] = []
    try:
        resultado = _registrar(reserva_id, mp_payment_id, monto, pagado, momento, con_turno_libre)
        if resultado == "sin_lugar":
            resultado = _anotar_sin_turno(reserva_id, mp_payment_id, monto, pagado, momento)
    except _PagoRepetido:
        return "ya_registrado"
    for negocio_id in con_turno_libre:
        se_libero(negocio_id, ahora=ahora)
    return resultado


def _la_de_hoy(s, reserva: Reserva) -> Reserva:
    """La reserva que hoy tiene ese turno: si se pasó de horario, la última de la cadena. Con cada fila tomada, de la
    vieja a la nueva (el orden de reprogramar y de anotar_devolucion)."""
    for _ in range(CADENA_MAXIMA):
        nueva = _tomar(s, reserva.reemplazada_por) if reserva.reemplazada_por is not None else None
        if nueva is None:
            break
        reserva = nueva
    return reserva


def _registrar(reserva_id: str, mp_payment_id: str, monto: int, pagado: datetime, momento: datetime,
               con_turno_libre: list[str]) -> str:
    """con_turno_libre: acá se anota el negocio si al confirmar se soltó otra oferta de la misma persona."""
    solto_otra = False
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None:
            raise NoExiste(_NO_EXISTE)
        if s.scalar(select(Pago.id).where(Pago.mp_payment_id == mp_payment_id)) is not None:
            return "ya_registrado"
        reserva = _la_de_hoy(s, reserva)
        movido_de = reserva_id if reserva.id != reserva_id else None
        pagos = s.scalars(select(Pago).where(Pago.reserva_id == reserva.id).order_by(Pago.creado, Pago.id)).all()
        if any(p.estado == "aprobado" for p in pagos):
            s.add(Pago(reserva_id=reserva.id, negocio_id=reserva.negocio_id, monto=monto, estado="pago_doble",
                       mp_payment_id=mp_payment_id, pagado=pagado, movido_de=movido_de,
                       devolver_pedido=momento if movido_de else None))
            avisos.anotar(s, reserva.negocio_id, "pago_doble", reserva_id=reserva.id, mp_payment_id=mp_payment_id,
                          ahora=momento)
            _guardar_pago(s)
            return "pago_doble"
        # Cuenta cuándo se pagó, no cuándo se pudo consultar el pago: una seña pagada antes del inicio confirma aunque
        # el aviso se procese con el turno empezado (Mercado Pago no contestaba, o la búsqueda periódica la encontró
        # después). Un turno que ya terminó no se confirma: queda sin turno y decide el negocio.
        empezado_al_pagar = reserva.inicio <= (pagado or momento)
        if reserva.estado not in ("retenida", "vencida", "confirmada") or empezado_al_pagar or reserva.fin <= momento:
            return "sin_lugar"
        if reserva.estado != "confirmada":
            if _cerraron_despues_de_vencer(s, reserva):
                return "sin_lugar"
            # Primero un estado vivo y después los bloques: una vencida con bloques taparía el horario para siempre.
            reserva.estado, reserva.confirmada_en = "confirmada", momento
            try:
                ocupar_bloques(s, reserva, ahora=momento)
            except HorarioOcupado:
                return "sin_lugar"  # la transacción ya se deshizo entera; se anota aparte
            avisos.anotar_reserva(s, reserva, "reserva_confirmada", ahora=momento)
            solto_otra = _espera_cumplida(s, reserva, momento)
        negocio_id = reserva.negocio_id
        pago = next((p for p in pagos if p.estado == "pendiente" and p.mp_payment_id is None), None)
        if pago is None:
            pago = Pago(reserva_id=reserva.id, negocio_id=reserva.negocio_id)
            s.add(pago)
        pago.estado, pago.mp_payment_id, pago.monto, pago.pagado = "aprobado", mp_payment_id, monto, pagado
        pago.movido_de = pago.movido_de or movido_de
        _guardar_pago(s)
    if solto_otra:
        con_turno_libre.append(negocio_id)
    return "confirmada"


def anotar_devolucion(reserva_id: str, mp_payment_id: str, *, ahora: datetime | None = None) -> bool:
    """Mercado Pago dice que un pago ya anotado se devolvió o tuvo un contracargo (la plata salió de la cuenta del
    negocio). Pasa a «devuelto». Si era la seña que valía («aprobado»):

    - Con otro pago de la misma reserva esperando que el negocio lo devuelva (pago_doble), el más viejo de esos pasa a
      ser la seña que vale. El negocio devolvió uno de los dos, que es lo que se le pidió (en Mercado Pago se ven
      iguales, y un contracargo no lo elige él): la reserva sigue con su seña paga, sin aviso.
    - Si no hay otro y la reserva sigue confirmada y todavía no empezó, se avisa al negocio: la reserva sigue
      confirmada y decide el negocio. Si ya está cancelada (devolver la seña es lo que se le pidió) o el turno ya
      empezó, no hay nada que decidir: sin aviso.

    Devuelve si cambió algo (otra vez el mismo aviso no cambia nada). Con la fila de la reserva tomada."""
    momento = ahora or _ahora()
    with _transaccion() as s:
        # Si el turno se pasó de horario, la seña pasó con él (reprogramar.py): Mercado Pago sigue nombrando la reserva
        # para la que se pagó, y la devolución es de la que hoy tiene ese pago. Se sigue la cadena con cada fila
        # tomada, de la vieja a la nueva (el orden de reprogramar): si justo se está pasando de horario, se espera a
        # que termine y se la encuentra en la nueva, en vez de perder el aviso.
        reserva = _tomar(s, reserva_id)
        pago = None
        for _ in range(CADENA_MAXIMA):
            if reserva is None:
                return False
            pago = s.scalar(select(Pago).where(Pago.reserva_id == reserva.id, Pago.mp_payment_id == mp_payment_id,
                                               Pago.estado.in_(("aprobado", "pago_sin_turno", "pago_doble"))))
            if pago is not None or reserva.reemplazada_por is None:
                break
            reserva = _tomar(s, reserva.reemplazada_por)
        if reserva is None:
            return False
        if pago is None:
            if reserva.sena_vista is not None and reserva.estado in ("retenida", "vencida"):
                # La devolvió mientras se esperaba a su agenda, antes de anotarla: ya no hay seña que guarde el lugar. Si
                # había otro pago esperando, su reintento la vuelve a poner.
                reserva.sena_vista = None
                s.commit()
            return False
        if pago.devolucion_hecha is None:
            # El dueño devolvió este y en su agenda marcó otro del mismo turno (se ven iguales): la marca era de este, y
            # el otro sigue sin devolver.
            marcado = s.scalar(select(Pago).where(
                Pago.reserva_id == reserva.id, Pago.id != pago.id, Pago.devolucion_hecha.is_not(None),
                Pago.estado.in_(("aprobado", "pago_doble", "pago_sin_turno")))
                .order_by(Pago.creado, Pago.id).limit(1))
            if marcado is not None:
                marcado.devolucion_hecha = None
        if pago.estado == "aprobado":
            otro = s.scalar(select(Pago).where(Pago.reserva_id == reserva.id, Pago.estado == "pago_doble")
                            .order_by(Pago.creado, Pago.id).limit(1))
            if otro is not None:
                otro.estado = "aprobado"
                # La otra, que el negocio todavía tiene, ocupa el lugar de esta en «Devolver la seña»: si esta estaba
                # para devolver (se canceló el turno), la otra también; si era la que valía, la otra ya no está de más.
                otro.devolver_pedido = pago.devolver_pedido
            elif reserva.estado == "confirmada" and reserva.inicio > momento:
                avisos.anotar(s, reserva.negocio_id, "sena_devuelta", reserva_id=reserva.id,
                              mp_payment_id=mp_payment_id, ahora=momento)
        pago.estado = "devuelto"
        s.commit()
    return True


def _pagar_sin_turno(s, reserva: Reserva, mp_payment_id: str, monto: int, pagado: datetime, *,
                     de_antes: tuple[str, datetime] | None = None) -> bool:
    """El pago queda como una seña sin turno, con la fila de la reserva tomada. False si ya estaba anotado. «de_antes»: se
    pagó con el link de esa reserva, de antes de mover el turno; queda además en «Devolver la seña»."""
    if s.scalar(select(Pago.id).where(Pago.mp_payment_id == mp_payment_id)) is not None:
        return False
    pago = s.scalar(select(Pago).where(Pago.reserva_id == reserva.id, Pago.estado == "pendiente",
                                       Pago.mp_payment_id.is_(None)).order_by(Pago.creado, Pago.id).limit(1))
    if pago is None:
        pago = Pago(reserva_id=reserva.id, negocio_id=reserva.negocio_id)
        s.add(pago)
    pago.estado, pago.mp_payment_id, pago.monto, pago.pagado = "pago_sin_turno", mp_payment_id, monto, pagado
    if de_antes is not None:
        pago.movido_de, pago.devolver_pedido = de_antes
    reserva.sena_vista = None  # ya no espera a la agenda del negocio: no va a haber turno
    _volcar_pago(s)
    return True


def _anotar_sin_turno(reserva_id: str, mp_payment_id: str, monto: int, pagado: datetime, momento: datetime) -> str:
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None:
            raise NoExiste(_NO_EXISTE)
        reserva = _la_de_hoy(s, reserva)
        if not _pagar_sin_turno(s, reserva, mp_payment_id, monto, pagado,
                                de_antes=(reserva_id, momento) if reserva.id != reserva_id else None):
            return "ya_registrado"
        avisos.anotar(s, reserva.negocio_id, "pago_sin_turno", reserva_id=reserva.id, mp_payment_id=mp_payment_id)
        _guardar_pago(s)
    return "pago_sin_turno"
