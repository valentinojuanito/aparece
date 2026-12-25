"""La agenda del negocio (día 7): los turnos de hoy y de mañana (Argentina) y los números del día, para /reservar/agenda.

Lo que se ve de cada turno: hora, servicio, profesional, estado, si la seña está paga, canal y via, y solo la inicial
del nombre. Nunca el teléfono, el email, el nombre completo ni el código: la agenda se mira en el mostrador o en un
video, y la del demo se abre sin clave. El número de reserva (para marcar la asistencia o cancelar desde la página) sale
solo cuando el pedido trae ADMIN_CLAVE en X-Clave.

Un negocio real se ve solo con X-Clave. El demo (Negocio.demo) se ve sin clave: sus datos son inventados.

Con la clave o la llave salen además los turnos de después de mañana y lo que hace falta para ocupar un horario. Los
bloqueos del negocio (bloqueos.py) y los días cerrados se ven siempre; su rótulo, solo con clave y nunca en el demo.

Con la clave o la llave sale también lo que sirve para medir las faltas (faltas.py): la tasa por semana, cuántos turnos de
ayer quedaron sin marcar y los de los últimos días que se pueden marcar o deshacer. Sin nada de la persona, como el resto.

El teléfono y el nombre de pila salen de otro lado, y solo al tocar «Recordar»: en la redirección a WhatsApp de ese turno
(recordar.py), nunca en esta respuesta. El teléfono solo, al tocar «Ver teléfono» (ver_telefono.py): de a un turno, con la
llave del dueño y nunca en un demo. Acá va solo si ese botón se puede ofrecer.

Los números del día son los de /admin/metricas (metricas.calcular) para hoy y ese negocio, sin copiar la cuenta.

Nada de esto confirma, retiene ni cancela: solo lee.
"""

import csv
import io
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import sesion
from . import ausencias, bloqueos, disponibilidad, espera, feriados, metricas, recordar, reprogramar, ver_telefono
from .ausencias import TurnoAfectado
from .bloqueos import BloqueoDeLaAgenda, CierreDeLaAgenda, FeriadoDeLaAgenda
from .disponibilidad import AVISO_DEMO, NoExiste, es_id
from .espera import Recuperados
from .faltas import Faltas
from .modelos import ZONA_HORARIA, Negocio, Pago, Recurso, Regla, Reserva, Servicio
from .reservas import _estado_visible, se_puede_deshacer
from .textos import inicial as _inicial
from .textos import limpiar

# Cuántos turnos de después de mañana se muestran, como mucho.
TOPE_DESPUES = 200
# Hasta cuántos días para atrás se ven los turnos que quedaron sin marcar: el lunes se marca lo del viernes.
DIAS_PARA_MARCAR = 7
# Las vencidas (la seña no se pagó a tiempo) no ocupan el horario: en la agenda serían ruido.
SIN_MOSTRAR = ("vencida",)
DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


class TurnoDeLaAgenda(BaseModel):
    reserva_id: str | None = Field(description="Número de la reserva: solo con X-Clave (para marcar la asistencia o "
                                                "cancelar). null sin clave.")
    dia: str = Field(description="AAAA-MM-DD, Argentina.")
    hora: str = Field(description="HH:MM de inicio, Argentina.")
    hora_fin: str = Field(description="HH:MM de fin, Argentina.")
    servicio: str
    profesional: str
    estado: str = Field(description="retenida (espera la seña), confirmada, cancelada, asistio, ausente o conflicto (se "
                                    "pagó la seña, pero en la agenda externa del negocio el horario ya era de otro: no "
                                    "hay turno y hay que devolverla).")
    para_revisar: bool = Field(False, description="true si el turno está confirmado acá, pero en la agenda externa del "
                                                  "negocio ya no está o figura a otra hora. No se cancela solo.")
    sena: int = Field(description="La seña del turno, en pesos. 0 si no lleva.")
    sena_pagada: bool = Field(description="true si Mercado Pago confirmó el pago de la seña. En una retenida: ya pagó y falta que "
                                         "conteste la agenda externa del negocio.")
    canal: str = Field(description="claude, chatgpt, gemini, web, whatsapp u otro.")
    via: str = Field(description="Solo en la web: qr, instagram, google, whatsapp_link, link u otro.")
    inicial: str = Field(description="La inicial del nombre, con punto (por ejemplo «J.»). Nada más de la persona.")
    termino: bool = Field(description="true si el turno ya terminó (se puede marcar la asistencia).")
    se_puede_deshacer: bool = Field(description="true si la asistencia se marcó en las últimas 24 horas. false sin clave.")
    se_puede_recordar: bool = Field(description="true si se puede abrir el recordatorio por WhatsApp: confirmado, de hoy o "
                                                "mañana y con más de una hora por delante. false sin clave y en un demo.")
    se_puede_llamar: bool = Field(False, description="true si el dueño puede pedir el número de la persona de ese turno "
                                  "con «Ver teléfono» (ver_telefono.py). El número nunca viene en esta lista. false sin "
                                  "la llave del dueño, con la clave del panel y en un demo.")
    recordatorio_abierto: str | None = Field(description="Cuándo se tocó «Recordar» por última vez (D/M a las HH:MM). No "
                                                         "dice si el mensaje se mandó. null si nunca o sin clave.")
    de_la_lista_de_espera: bool = Field(False, description="true si el turno salió de la lista de espera: se liberó y "
                                        "se le ofreció a alguien anotado. Si además está retenida, todavía no lo tomó: "
                                        "el horario está guardado para esa persona unos minutos.")
    es_feriado: bool = Field(False, description="true si el turno sigue en pie en un feriado nacional que el negocio no "
                                                "atiende: ya estaba dado. No se cancela solo.")
    ejemplo_de_recordatorio: str | None = Field(description="Solo en un demo: un link a WhatsApp sin número y con un "
                                                            "texto de ejemplo.")


class DiaDeLaAgenda(BaseModel):
    fecha: str = Field(description="AAAA-MM-DD, Argentina.")
    nombre: str = Field(description="«Hoy» o «Mañana», con el día de la semana.")
    turnos: list[TurnoDeLaAgenda]


class RatoDeAtencion(BaseModel):
    dia: int = Field(description="0 = lunes … 6 = domingo.")
    desde: int = Field(description="Minutos desde la medianoche.")
    hasta: int


class ProfesionalParaOcupar(BaseModel):
    id: str
    nombre: str
    atencion: list[RatoDeAtencion]


class ServicioParaOcupar(BaseModel):
    id: str
    nombre: str
    duracion_minutos: int


class ParaOcupar(BaseModel):
    """Lo que la página necesita para ofrecer horas al ocupar un horario. Quien decide si está libre es la API."""
    grilla_minutos: int
    profesionales: list[ProfesionalParaOcupar]
    servicios: list[ServicioParaOcupar]


class NumerosDelDia(BaseModel):
    """Lo de hoy, de /admin/metricas: las reservas se cuentan por el día en que se hicieron, no por el del turno."""
    visitas: int
    busquedas: int
    reservas: int
    confirmadas: int
    canceladas: int
    senas_cobradas: int
    senas_pesos: int


class Agenda(BaseModel):
    negocio_id: str
    negocio: str
    demo: bool
    con_clave: bool = Field(description="true si el pedido trajo la clave: sale el número de reserva y se puede actuar.")
    se_puede_llamar: bool = Field(False, description="true si el pedido trajo la llave del dueño y el negocio no es un "
                                  "demo: puede pedir el número de la persona de un turno, de a uno, con «Ver teléfono».")
    ahora: str = Field(description="Hora de Argentina de la respuesta, HH:MM.")
    dias: list[DiaDeLaAgenda] = Field(description="Hoy y mañana, en hora de Argentina.")
    despues: list[TurnoDeLaAgenda] = Field(description="Los turnos de después de mañana. Vacía sin clave.")
    anteriores: list[TurnoDeLaAgenda] = Field(
        description=f"De los últimos {DIAS_PARA_MARCAR} días, sin hoy: los que quedaron sin marcar y los que todavía se "
                    "pueden deshacer. Vacía sin clave.")
    ayer_sin_marcar: int | None = Field(description="Turnos de ayer sin «vino» ni «faltó». null sin clave.")
    faltas: Faltas | None = Field(description="La tasa de faltas de este negocio, por semana. null sin clave.")
    recuperados: Recuperados | None = Field(None, description="Los turnos que recuperó la lista de espera en los "
                                            "últimos días, y cuánta gente espera hoy. null sin clave.")
    bloqueos: list[BloqueoDeLaAgenda] = Field(description="Horarios que ocupó el negocio, desde hoy.")
    hay_mas: bool = Field(False, description="true si hay más turnos u horarios ocupados más adelante que los que vienen "
                                             "acá: se muestran los primeros, por fecha. La página lo dice.")
    cierres: list[CierreDeLaAgenda] = Field(description="Días enteros cerrados, desde hoy.")
    feriados: list[FeriadoDeLaAgenda] = Field(description="Los feriados nacionales que vienen y si el negocio atiende.")
    para_ocupar: ParaOcupar | None = Field(description="null sin clave.")
    por_mover: list[TurnoAfectado] | None = Field(None, description="Los turnos que hay que mover: caen en una ausencia "
                                                  "(«No atiendo», ausencias.py) y nadie dijo que se atienden igual. "
                                                  "Van arriba de todo hasta resolverlos. null sin clave.")
    cambios_avisados: list[str] | None = Field(None, description="Los turnos a los que el negocio ya les mandó el "
                                               "link para cambiar de horario y todavía no lo usaron. null sin clave.")
    devoluciones: list[reprogramar.Devolucion] | None = Field(
        None, description="Señas para devolver: canceló el negocio, la persona canceló un turno que el negocio no podía "
                          "atender, o entró un pago de más por el link de antes de mover el turno. La devuelve el dueño "
                          "desde su Mercado Pago y la marca hecha. null sin clave.")
    hoy: NumerosDelDia
    avisos: list[str]


def _dias(momento: datetime) -> tuple[date, date]:
    hoy = momento.astimezone(ZONA_HORARIA).date()
    return hoy, hoy + timedelta(days=1)


def _inicio_del_dia(dia: date) -> datetime:
    return datetime.combine(dia, time(0), ZONA_HORARIA)


def _fecha_y_hora(momento: datetime | None) -> str | None:
    if momento is None:
        return None
    local = momento.astimezone(ZONA_HORARIA)
    return f"{local.day}/{local.month} a las {local:%H:%M}"


MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre",
         "diciembre")


def es_demo(negocio_id: object) -> bool:
    """¿Ese id es de un negocio de demostración? False si no existe (la ruta pide la clave y después dice 404)."""
    if not es_id(negocio_id):
        return False
    with sesion() as s:
        return bool(s.scalar(select(Negocio.demo).where(Negocio.id == negocio_id)))


def _para_ocupar(s, negocio: Negocio, hoy: date) -> ParaOcupar:
    recursos = s.scalars(select(Recurso).where(Recurso.negocio_id == negocio.id, Recurso.activo.is_(True))
                         .order_by(Recurso.orden, Recurso.nombre, Recurso.id)).all()
    reglas = s.scalars(select(Regla).where(Regla.recurso_id.in_([r.id for r in recursos]), *disponibilidad.vigentes(hoy))
                       .order_by(Regla.dia, Regla.desde)).all()
    servicios = s.scalars(select(Servicio).where(Servicio.negocio_id == negocio.id, Servicio.activo.is_(True))
                          .order_by(Servicio.orden, Servicio.nombre, Servicio.id)).all()
    return ParaOcupar(
        grilla_minutos=negocio.grilla_minutos,
        profesionales=[ProfesionalParaOcupar(id=r.id, nombre=limpiar(r.nombre), atencion=[
            RatoDeAtencion(dia=g.dia, desde=g.desde, hasta=g.hasta) for g in reglas if g.recurso_id == r.id])
            for r in recursos],
        servicios=[ServicioParaOcupar(id=sv.id, nombre=limpiar(sv.nombre),
                                      duracion_minutos=sv.duracion_minutos + sv.buffer_minutos) for sv in servicios])


def ver(negocio_id: object, *, con_clave: bool, del_dueno: bool = False, ahora: datetime | None = None) -> Agenda:
    """La agenda de hoy y mañana. Errores: NoExiste. Quién puede verla lo decide la ruta (es_demo y la clave).

    «del_dueno»: el pedido trajo la llave del link privado (no la clave del panel). Solo así dice en qué turnos se puede
    pedir el teléfono; el teléfono no viene nunca acá."""
    momento = ahora or disponibilidad._ahora()
    if not es_id(negocio_id):
        raise NoExiste("No existe ese negocio.")
    hoy, manana = _dias(momento)
    desde, hasta = _inicio_del_dia(hoy), _inicio_del_dia(manana + timedelta(days=1))
    primero = _inicio_del_dia(hoy - timedelta(days=DIAS_PARA_MARCAR)) if con_clave else desde
    with sesion() as s:
        negocio = s.get(Negocio, negocio_id)
        if negocio is None:
            raise NoExiste("No existe ese negocio.")
        filas = s.execute(
            select(Reserva, Servicio, Recurso.nombre)
            .join(Servicio, Servicio.id == Reserva.servicio_id).join(Recurso, Recurso.id == Reserva.recurso_id)
            .where(Reserva.negocio_id == negocio.id, Reserva.inicio >= primero,
                   Reserva.reemplazada_por.is_(None),  # la que se pasó a otro horario no es un turno cancelado
                   *(() if con_clave else (Reserva.inicio < hasta,)))
            .order_by(Reserva.inicio, Recurso.orden, Reserva.id)).all()
        ids = [reserva.id for reserva, _, _ in filas]
        pagos = s.execute(select(Pago.reserva_id, Pago.estado).where(Pago.reserva_id.in_(ids), Pago.estado != "pendiente")
                          ).all() if ids else []
        pagadas = {reserva_id for reserva_id, estado in pagos if estado == "aprobado"}
        con_pago = {reserva_id for reserva_id, _ in pagos} | (ver_telefono.avisadas(s, ids) if del_dueno else set())
        ultimo = filas[-1][0].inicio.astimezone(ZONA_HORARIA).date() if filas else hoy
        no_atiende = feriados.cerrados(s, negocio.id, hoy, ultimo)
        sueltos = bloqueos.con_dia_suelto(s, negocio.id, no_atiende)  # el feriado que alguien atiende igual
        por_dia: dict[date, list[TurnoDeLaAgenda]] = {hoy: [], manana: []}
        despues: list[TurnoDeLaAgenda] = []
        anteriores: list[TurnoDeLaAgenda] = []
        hay_mas = False
        for reserva, servicio, recurso in filas:
            estado = _estado_visible(reserva, momento)
            if estado in SIN_MOSTRAR:
                continue
            inicio = reserva.inicio.astimezone(ZONA_HORARIA)
            fin = reserva.fin.astimezone(ZONA_HORARIA)
            dia = inicio.date()
            if dia > manana and estado == "cancelada":
                continue
            if dia > manana and len(despues) >= TOPE_DESPUES:
                hay_mas = True
                continue
            deshacer = con_clave and se_puede_deshacer(reserva, momento)
            if dia < hoy and not deshacer and not (estado == "confirmada" and reserva.fin <= momento):
                continue
            (anteriores if dia < hoy else por_dia.get(dia, despues)).append(TurnoDeLaAgenda(
                reserva_id=reserva.id if con_clave else None, dia=dia.isoformat(), hora=inicio.strftime("%H:%M"),
                hora_fin=fin.strftime("%H:%M"), servicio=limpiar(reserva.nombre_del(servicio)), profesional=limpiar(recurso),
                estado=estado, sena=reserva.sena or 0,
                sena_pagada=reserva.id in pagadas or (estado == "retenida" and reserva.sena_vista is not None),
                canal=reserva.origen or "", via=reserva.via or "", inicial=_inicial(reserva.cliente_nombre), termino=reserva.fin <= momento,
                se_puede_deshacer=deshacer,
                se_puede_recordar=con_clave and recordar.se_puede(reserva, negocio, momento),
                se_puede_llamar=del_dueno and ver_telefono.se_puede(reserva, negocio, con_pago=reserva.id in con_pago),
                recordatorio_abierto=_fecha_y_hora(reserva.recordatorio_abierto) if con_clave else None,
                de_la_lista_de_espera=reserva.espera_id is not None,
                para_revisar=estado == "confirmada" and reserva.agenda_revisar is not None and reserva.fin > momento,
                es_feriado=(dia in no_atiende and not any(
                                desde_ <= reserva.inicio and reserva.fin <= hasta_
                                for desde_, hasta_ in sueltos.get(dia, {}).get(reserva.recurso_id, ()))
                            and estado in ("retenida", "confirmada")),
                ejemplo_de_recordatorio=recordar.ejemplo(reserva, reserva.nombre_del(servicio), negocio, momento)))
        ocupados, cierres = bloqueos.proximos(s, negocio, desde, con_clave=con_clave)
        hay_mas = con_clave and (hay_mas or len(ocupados) > bloqueos.TOPE_DE_LA_AGENDA)
        del ocupados[bloqueos.TOPE_DE_LA_AGENDA:]
        if not con_clave:  # como los turnos: sin clave, solo hoy y mañana
            ocupados = [b for b in ocupados if b.dia <= manana.isoformat()]
        los_feriados = bloqueos.feriados_proximos(s, negocio, momento)
        para_ocupar = _para_ocupar(s, negocio, hoy) if con_clave else None
        recuperados = espera.recuperados(s, negocio.id, momento) if con_clave else None
        por_mover = ausencias.para_mover(s, negocio, momento) if con_clave else None
        cambios_avisados = reprogramar.avisados(s, negocio.id, momento) if con_clave else None
        devoluciones = reprogramar.devoluciones(s, negocio) if con_clave else None
        nombre, demo, de_prueba = limpiar(negocio.nombre), bool(negocio.demo), bool(negocio.demo or negocio.prueba)

    datos = metricas.calcular(hoy.isoformat(), hoy.isoformat(), negocio_id, incluir_demo=True, ahora=momento,
                             con_faltas=con_clave)
    total = next(fila for fila in datos.totales if fila.de_prueba == de_prueba)
    avisos = [AVISO_DEMO] if demo else []
    ayer = (hoy - timedelta(days=1)).isoformat()
    return Agenda(
        negocio_id=negocio_id, negocio=nombre, demo=demo, con_clave=con_clave,
        se_puede_llamar=del_dueno and not demo,
        ahora=momento.astimezone(ZONA_HORARIA).strftime("%H:%M"),
        dias=[DiaDeLaAgenda(fecha=dia.isoformat(), nombre=f"{titulo}, {DIAS_SEMANA[dia.weekday()]} {dia.day} de {MESES[dia.month - 1]}",
                            turnos=por_dia[dia]) for titulo, dia in (("Hoy", hoy), ("Mañana", manana))],
        despues=despues, anteriores=anteriores, faltas=next(iter(datos.faltas), None), recuperados=recuperados,
        ayer_sin_marcar=sum(t.dia == ayer and t.estado == "confirmada" for t in anteriores) if con_clave else None,
        bloqueos=ocupados, hay_mas=hay_mas, cierres=cierres, feriados=los_feriados, para_ocupar=para_ocupar, por_mover=por_mover,
        cambios_avisados=cambios_avisados, devoluciones=devoluciones,
        hoy=NumerosDelDia(visitas=total.visitas, busquedas=total.busquedas, reservas=total.reservas,
                          confirmadas=total.confirmadas, canceladas=total.canceladas,
                          senas_cobradas=total.senas_cobradas, senas_pesos=total.senas_pesos),
        avisos=avisos)


COLUMNAS = ("dia", "hora", "hora_fin", "servicio", "profesional", "estado", "sena", "sena_pagada", "canal", "via",
            "inicial")


def a_csv(agenda: Agenda, *, para_excel_en_castellano: bool = False) -> str:
    """Los turnos de hoy y mañana, con las columnas de COLUMNAS (sin el número de reserva ni datos de la persona).

    Como /admin/metricas: con coma, o para Excel en castellano con punto y coma y BOM UTF-8. Sí/no como «si»/«no».
    """
    salida = io.StringIO()
    if para_excel_en_castellano:
        salida.write("\ufeff")
    escritor = csv.writer(salida, delimiter=";" if para_excel_en_castellano else ",")
    escritor.writerow(COLUMNAS)
    for dia in agenda.dias:
        for turno in dia.turnos:
            datos = turno.model_dump()
            escritor.writerow(["si" if datos[c] is True else "no" if datos[c] is False else datos[c] for c in COLUMNAS])
    return salida.getvalue()
