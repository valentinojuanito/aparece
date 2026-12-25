"""Reprogramar: pasar un turno confirmado a otro horario, en una sola operación.

- Una transacción: se suelta el horario viejo, se toma el nuevo (el mismo UNIQUE de res_bloques: regla 2) y recién ahí
  la reserva vieja queda cancelada y nace la nueva, con reprograma_de. Si el nuevo ya no está, no cambió nada.
- La seña pagada pasa al turno nuevo: se mueve el pago verificado (Pago.reserva_id) y no se toca Mercado Pago ni se crea
  otro pago. Un pago es de un solo turno a la vez; solo un pago verificado confirma un turno con seña.
- No es una cancelación ni una reserva nueva: la vieja queda con reemplazada_por y no se cuenta (metricas.py); la nueva
  conserva cuándo se hizo, por dónde y la política que la persona aceptó.
- Dos caminos:
  · la persona, con el número y el código de su turno (el mismo de cancelar): una vez, hasta las horas de aviso de la
    política que aceptó (24 si no dice) y a un horario de los próximos 30 días;
  · el negocio, por una ausencia: el dueño toca «Avisar por WhatsApp» en un turno que hay que mover y el mensaje (lo
    manda él, como «Recordar») lleva un link largo, de ese turno y de un solo uso, guardado como huella y que vence
    cuando empieza el turno. Con ese link la persona lo pasa a otro horario, sin límite de horas y sin gastar su cambio,
    o lo cancela; si cancela con la seña paga, al dueño le queda «Devolver la seña de $X», que devuelve él desde su
    Mercado Pago y marca hecha.
- Nada masivo ni automático: cada aviso lo toca el dueño, de a un turno. Los mails son los de un turno confirmado y
  respetan RESERVAS_SOLO_DEMO como siempre.
- Con una agenda externa (Google) todavía no se reprograma desde acá: el turno también vive en el calendario.
"""

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta
from urllib.parse import quote

from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from . import accesos, ausencias, avisos, direccion, recordar, reservas
from .ajustes import solo_demo
from .clientes import normalizar_telefono
from .disponibilidad import (
    DIAS_SEMANA, DatoInvalido, ErrorDeConsulta, HorarioInvalido, NoExiste, es_id, horarios_libres, leer_horario_id, limpiar,
)
from .mensajes import _sin_links, pesos
from .modelos import ZONA_HORARIA, Bloque, LinkDeCambio, Negocio, Pago, Recurso, Reserva, Servicio
from .reservas import ReservaPublica, TransicionInvalida
from .textos import inicial

DIAS_ADELANTE = 30
_FORMA_DEL_LINK = 43  # secrets.token_urlsafe(32)

_SIN_AGENDA_EXTERNA = reservas.SIN_CAMBIO_POR_LA_AGENDA
_NO_ES_UN_TURNO = reservas.NO_ES_UN_TURNO_PARA_CAMBIAR
_LINK_VIEJO = "Ese link ya no sirve: se usó, se venció o el negocio mandó otro. Pedile uno nuevo al negocio."
_YA_NO_HACE_FALTA = ("Ese link ya no hace falta: el negocio va a atender ese turno como estaba. Si tenés dudas, "
                     "comunicate con el negocio.")
_SOLO_PARA_MOVER = ("Se avisa por un turno que hay que mover: uno que cae en un rato que cargaste en «No atiendo» y que "
                    "no marcaste como «Lo atiendo igual».")


class LinkInvalido(ErrorDeConsulta):
    """El link de cambio no es de ese negocio y ese turno, ya se usó o venció. La ruta responde 401."""


# --- La operación ---


def de_la_persona(reserva_id: object, horario_id: object, *, codigo: object,
                  ahora: datetime | None = None) -> ReservaPublica:
    """La persona pasa su turno a otro horario, con el número y el código para ver y cancelar. Devuelve la reserva nueva
    (otro número; el mismo código la abre).

    Errores: DatoInvalido (código u horario mal formados, otro servicio, más de 30 días, el mismo horario), NoExiste (el
    código no es de esa reserva), CodigoVencido, TransicionInvalida (no es un turno confirmado por empezar, ya usó su
    cambio, pasó el plazo, agenda externa), HorarioOcupado (el nuevo ya no está: el turno queda como estaba).
    """
    codigo = accesos.validar_formato(codigo)
    publica, _ = _reprogramar(reserva_id, horario_id, ahora or reservas._ahora(), codigo=codigo)
    return publica


class TurnoPorElLink(ReservaPublica):
    """La reserva como la recibe quien entra con el link del negocio: sin el nombre, el teléfono ni el email. Ese link
    lo arma la agenda del dueño, y con la llave de la agenda no sale ningún dato de la persona."""
    cliente: None = None


def _sin_la_persona(publica: ReservaPublica) -> dict:
    return publica.model_dump() | {"cliente": None}


class TurnoCambiado(TurnoPorElLink):
    codigo_vale: bool = Field(description="true si el código que mandó la página quedó registrado para ver y cancelar "
                                          "el turno nuevo. false en un pedido repetido con otro código.")


def con_el_link(negocio_id: object, reserva_id: object, llave: object, horario_id: object, *, codigo: object,
                ahora: datetime | None = None) -> TurnoCambiado:
    """La persona pasa a otro horario el turno que el negocio le pidió mover, con el link que recibió. Sin límite de
    horas y sin gastar su cambio. El link queda usado. «codigo» es el código para ver y cancelar el turno nuevo: lo
    arma la página al azar, como al reservar, y acá queda solo su huella. Errores: LinkInvalido, DatoInvalido (código
    débil o mal formado) y los de de_la_persona."""
    nuevo = accesos.validar_para_registrar(codigo)
    publica, vale = _reprogramar(reserva_id, horario_id, ahora or reservas._ahora(), llave=llave,
                                 negocio_id=negocio_id, codigo_nuevo=nuevo)
    return TurnoCambiado(**_sin_la_persona(publica), codigo_vale=vale)


def _reprogramar(reserva_id: object, horario_id: object, momento: datetime, *, codigo: str | None = None,
                 llave: object = None, negocio_id: object = None,
                 codigo_nuevo: str | None = None) -> tuple[ReservaPublica, bool]:
    try:
        servicio_id, recurso_id, inicio = leer_horario_id(horario_id)
    except HorarioInvalido as error:
        raise DatoInvalido(str(error)) from None
    with reservas._transaccion() as s:
        vieja = reservas._tomar(s, reserva_id)
        link = None
        if codigo is not None:
            vieja = reservas._con_el_codigo(s, reserva_id, vieja, codigo, momento)
        else:
            link = _link_de(s, vieja, negocio_id, llave, momento, usado=True)
        if vieja.reemplazada_por is not None:
            # El pedido repetido (se perdió la respuesta): el turno ya está donde se pidió.
            nueva = s.get(Reserva, vieja.reemplazada_por)
            if nueva is not None and (nueva.servicio_id, nueva.recurso_id, nueva.inicio) == (servicio_id, recurso_id,
                                                                                            inicio):
                # ...salvo que después haya cambiado otra vez: el pedido viejo de una pestaña que quedó abierta no puede
                # contestar «listo» con un horario que ya no es el del turno, o de un turno que se canceló.
                if nueva.reemplazada_por is not None:
                    raise TransicionInvalida("Ese turno después se pasó a otro horario: fijate en el turno nuevo.")
                if nueva.estado == "cancelada":
                    raise TransicionInvalida("Ese turno después se canceló: ya no está reservado.")
                vale = codigo_nuevo is None or accesos.verificar(s, nueva, codigo_nuevo, momento) == "ok"
                return reservas._publicar(s, nueva, momento, ya_existia=True), vale
            raise TransicionInvalida("Ese turno ya se pasó a otro horario: fijate en el turno nuevo.")
        if link is not None and link.usado is not None:
            raise LinkInvalido(_LINK_VIEJO)
        if reservas._estado_visible(vieja, momento) != "confirmada" or vieja.inicio <= momento:
            raise TransicionInvalida(_NO_ES_UN_TURNO)
        negocio = s.get(Negocio, vieja.negocio_id)
        if reservas._agenda_externa(negocio):
            raise TransicionInvalida(_SIN_AGENDA_EXTERNA)
        if codigo is not None:
            hasta, por_que_no = reservas.cambio_hasta(s, vieja, momento)
            if hasta is None:
                raise TransicionInvalida(por_que_no)
        if servicio_id != vieja.servicio_id:
            raise DatoInvalido("Ese horario es de otro servicio. Un turno se cambia de día o de hora, no de servicio: "
                               "pedí los horarios de este mismo servicio.")
        servicio, recurso = s.get(Servicio, servicio_id), s.get(Recurso, recurso_id)
        if not (servicio and recurso and servicio.activo and recurso.activo and negocio.activo
                and recurso.negocio_id == negocio.id and servicio.negocio_id == negocio.id):
            raise NoExiste("Ese horario ya no existe: pedí los horarios de nuevo.")
        if (recurso_id, inicio) == (vieja.recurso_id, vieja.inicio):
            raise DatoInvalido("Ese es el horario que ya tiene el turno: elegí otro.")
        hoy = momento.astimezone(ZONA_HORARIA).date()
        dia = inicio.astimezone(ZONA_HORARIA).date()
        if dia > hoy + timedelta(days=DIAS_ADELANTE):
            raise DatoInvalido(f"Un turno se cambia a un horario de los próximos {DIAS_ADELANTE} días.")
        # Desactivar un servicio toma la fila del negocio: lo que se leyó arriba pudo cambiar en esa espera (como en
        # reservas.retener).
        if not reservas._compartir_negocio(s, negocio.id) or \
                not s.scalar(select(Servicio.activo).where(Servicio.id == servicio.id)):
            raise NoExiste("Ese horario ya no existe: pedí los horarios de nuevo.")
        # Primero se suelta el horario viejo: el nuevo puede pisarlo (el mismo turno, media hora más tarde). Si después
        # algo falla, la transacción se deshace entera y el turno queda como estaba.
        s.execute(delete(Bloque).where(Bloque.reserva_id == vieja.id))
        s.flush()
        libres = horarios_libres(s, servicio, dia, dia, ahora=momento)
        if not any(h.recurso_id == recurso.id and h.inicio == inicio for h in libres):
            raise reservas._por_que_no_esta_libre(inicio, momento)
        nueva = Reserva(
            id=uuid.uuid4().hex, creado=vieja.creado, negocio_id=negocio.id, servicio_id=servicio.id,
            recurso_id=recurso.id, inicio=inicio, fin=inicio + timedelta(minutes=servicio.duracion_minutos),
            buffer_minutos=servicio.buffer_minutos, estado="confirmada", vence=None, origen=vieja.origen, via=vieja.via,
            confirmada_en=vieja.confirmada_en or momento, cliente_nombre=vieja.cliente_nombre,
            cliente_telefono=vieja.cliente_telefono, cliente_email=vieja.cliente_email,
            servicio_nombre=vieja.servicio_nombre, precio=vieja.precio, sena=vieja.sena,
            politica_version=vieja.politica_version, politica_texto=vieja.politica_texto,
            # Si el turno lo recuperó la lista de espera, lo sigue siendo: no deja de contar por cambiar de día.
            espera_id=vieja.espera_id,
            reprograma_de=vieja.id, cambios=vieja.cambios + (1 if codigo is not None else 0))
        reservas.ocupar_bloques(s, nueva, ahora=momento)  # si ya no está, HorarioOcupado: no cambió nada
        vieja.estado, vieja.reemplazada_por = "cancelada", nueva.id
        # La seña pagada pasa al turno nuevo: el mismo pago, ahora de esta reserva. Una sola vez por cambio y en la
        # misma transacción que cancela la vieja: nunca hay dos turnos vivos con el mismo pago.
        # Con ella va el pago de más que el negocio todavía tiene que devolver (pago_doble): si devuelve el que valía,
        # ese pasa a ser la seña, y tiene que estar en el mismo turno.
        for pago in s.scalars(select(Pago).where(Pago.reserva_id == vieja.id,
                                                 Pago.estado.in_(("aprobado", "pago_doble")))
                              .with_for_update()).all():
            pago.movido_de = pago.movido_de or vieja.id
            pago.reserva_id = nueva.id
        s.flush()
        # El código con el que se reservó sigue abriendo el turno, con el número viejo (que dice cuál es el nuevo) y
        # con el nuevo (reservas._con_el_codigo sigue la cadena): vence cuando termina el turno nuevo, no el de antes.
        # Con el link del negocio se suma el que armó la página.
        # El que armó la página del link no muestra los datos de la persona, y el turno al que se pase después con ese
        # mismo código, tampoco.
        con_la_persona = codigo is not None and not accesos.sin_la_persona(s)
        accesos.guardar(s, nueva, codigo or codigo_nuevo, "web" if con_la_persona else accesos.SIN_LA_PERSONA)
        anteriores, anterior = [], vieja
        while anterior is not None and len(anteriores) < reservas.CADENA_MAXIMA:
            anteriores.append(anterior.id)
            anterior = s.get(Reserva, anterior.reprograma_de) if anterior.reprograma_de else None
        accesos.extender(s, anteriores, nueva.fin)
        if link is not None:
            link.usado = momento
        avisos.anotar_reserva(s, nueva, "reserva_confirmada", ahora=momento)
        publica = reservas._publicar(s, nueva, momento, ya_existia=False)
        s.commit()
    reservas.se_libero(publica.negocio.id, ahora=momento)  # el horario viejo, a la lista de espera
    return publica, True


# --- El link que manda el negocio ---


def _huella(negocio_id: str, reserva_id: str, llave: str) -> str:
    return hashlib.sha256(f"res_cambio|{negocio_id}|{reserva_id}|{llave}".encode()).hexdigest()


def _tiene_forma(llave: object) -> bool:
    return isinstance(llave, str) and len(llave) == _FORMA_DEL_LINK and all(
        c.isascii() and (c.isalnum() or c in "-_") for c in llave)


def _link_de(s, reserva: Reserva | None, negocio_id: object, llave: object, momento: datetime, *,
             usado: bool = False) -> LinkDeCambio:
    """El link, si esa llave es de ese negocio y de ese turno y no venció. Si no, LinkInvalido, siempre el mismo: no dice
    si el turno existe. Con usado=True devuelve también el que ya se usó (para el pedido repetido)."""
    if reserva is None or not isinstance(negocio_id, str) or reserva.negocio_id != negocio_id or not _tiene_forma(llave):
        raise LinkInvalido(_LINK_VIEJO)
    link = s.scalars(select(LinkDeCambio).where(LinkDeCambio.reserva_id == reserva.id).with_for_update()).first()
    if link is None or not hmac.compare_digest(link.huella.encode(),
                                               _huella(negocio_id, reserva.id, llave).encode()):
        raise LinkInvalido(_LINK_VIEJO)
    if link.vence <= momento or (link.usado is not None and not usado):
        raise LinkInvalido(_LINK_VIEJO)
    if link.usado is None and reserva.estado == "confirmada" and not ausencias.hay_que_moverlo(s, reserva):
        # El dueño lo resolvió de otra manera después de avisar («Lo atiendo igual», otro profesional, borró la
        # ausencia): el turno sigue en pie y este link ya no lo mueve ni lo cancela.
        raise LinkInvalido(_YA_NO_HACE_FALTA)
    return link


def _direccion_del_link(negocio_id: str, reserva_id: str, llave: str) -> str | None:
    web = direccion.web_url()
    if not web:
        return None
    # La llave va después de «#»: no viaja en la dirección ni queda en los registros del servidor.
    return f"{web}/turnos/cambiar/?n={quote(negocio_id, safe='')}&r={reserva_id}#t={llave}"


def _texto_del_aviso(nombre: str, servicio: str, negocio: str, reserva: Reserva, link: str) -> str:
    inicio = reserva.inicio.astimezone(ZONA_HORARIA)
    cuando = f"{DIAS_SEMANA[inicio.weekday()]} {inicio.day}/{inicio.month} a las {inicio:%H:%M}"
    return (f"Hola{' ' + nombre if nombre else ''}, te escribimos de {_sin_links(negocio)}. No vamos a poder atenderte en "
            f"tu turno de {_sin_links(servicio)} del {cuando}. Disculpá la molestia. Desde este link lo pasás a otro "
            f"horario, con la seña que ya pagaste si tenías una, o lo cancelás: {link}")


def avisar(negocio_id: str, reserva_id: object, *, ahora: datetime | None = None) -> str:
    """«Avisar por WhatsApp»: el link de wa.me con el mensaje ya escrito, que lleva un link nuevo para que la persona
    pase ese turno a otro horario. Solo lo llama la ruta de la agenda del dueño, de a un turno. Aparecé no manda nada:
    el dueño lo lee y lo manda él.

    Pedirlo de nuevo arma otro link y deja sin efecto el anterior. En un demo va sin número y con un nombre inventado,
    como «Recordar». Errores: NoExiste (también si es de otro negocio), TransicionInvalida, DatoInvalido (el teléfono no
    sirve; sin repetirlo).
    """
    momento = ahora or reservas._ahora()
    with reservas._transaccion() as s:
        reserva = reservas._tomar(s, reserva_id)
        if reserva is None or reserva.negocio_id != negocio_id:
            raise NoExiste("No encontramos esa reserva en tu agenda.")
        negocio = s.get(Negocio, negocio_id)
        if reserva.estado != "confirmada" or reserva.inicio <= momento:
            raise TransicionInvalida("Solo se avisa por un turno confirmado que todavía no empezó.")
        if reservas._agenda_externa(negocio):
            raise TransicionInvalida("Con una agenda externa conectada, el cambio de horario se arregla hablando con "
                                     "la persona: usá «Ver teléfono».")
        if not ausencias.hay_que_moverlo(s, reserva):
            raise TransicionInvalida(_SOLO_PARA_MOVER)
        if not negocio.demo and not negocio.prueba and solo_demo():
            raise TransicionInvalida("Los avisos por WhatsApp todavía no están habilitados.")
        llave = secrets.token_urlsafe(32)
        link = _direccion_del_link(negocio.id, reserva.id, llave)
        if link is None:
            raise TransicionInvalida("Falta configurar la dirección de la web: avisale a Aparecé.")
        s.execute(delete(LinkDeCambio).where(LinkDeCambio.reserva_id == reserva.id))
        s.flush()
        s.add(LinkDeCambio(negocio_id=negocio.id, reserva_id=reserva.id, huella=_huella(negocio.id, reserva.id, llave),
                           vence=reserva.inicio, creado=momento))
        servicio = reserva.nombre_del(s.get(Servicio, reserva.servicio_id))
        if negocio.demo:
            # En un demo puede haber reservado cualquiera con su teléfono de verdad: sin número y sin su nombre.
            texto = "(Ejemplo de un negocio de demostración, con datos inventados.) " + _texto_del_aviso(
                "Ana", servicio, negocio.nombre, reserva, link)
            destino = "https://wa.me/"
        else:
            try:
                numero = normalizar_telefono(reserva.cliente_telefono).removeprefix("+")
            except DatoInvalido:
                raise DatoInvalido(recordar._SIN_TELEFONO) from None
            nombre = next(iter(_sin_links(reserva.cliente_nombre).split()), "")[:recordar.LARGO_NOMBRE]
            texto = _texto_del_aviso(nombre, servicio, negocio.nombre, reserva, link)
            destino = f"https://wa.me/{numero}"
        s.commit()
    return f"{destino}?text={quote(texto, safe='')}"


class TurnoParaCambiar(BaseModel):
    """Lo que ve la persona al abrir el link: su turno y nada más."""
    negocio_id: str
    negocio: str
    demo: bool
    reserva_id: str
    servicio_id: str
    servicio: str
    profesional: str
    inicio: datetime
    dia_semana: str
    sena: int
    sena_pagada: bool
    dias_adelante: int = DIAS_ADELANTE


def ver_con_el_link(negocio_id: object, reserva_id: object, llave: object, *,
                    ahora: datetime | None = None) -> TurnoParaCambiar:
    """El turno de ese link, para elegirle otro horario. Errores: LinkInvalido."""
    momento = ahora or reservas._ahora()
    with reservas._transaccion(escribe=False) as s:
        reserva = s.get(Reserva, reserva_id) if es_id(reserva_id) else None
        _link_de(s, reserva, negocio_id, llave, momento)
        if reserva.estado != "confirmada" or reserva.inicio <= momento:
            raise LinkInvalido(_LINK_VIEJO)
        negocio, servicio = s.get(Negocio, reserva.negocio_id), s.get(Servicio, reserva.servicio_id)
        inicio = reserva.inicio.astimezone(ZONA_HORARIA)
        pagada = s.scalar(select(Pago.id).where(Pago.reserva_id == reserva.id, Pago.estado == "aprobado")
                          .limit(1)) is not None
        return TurnoParaCambiar(
            negocio_id=negocio.id, negocio=limpiar(negocio.nombre), demo=bool(negocio.demo), reserva_id=reserva.id,
            servicio_id=servicio.id, servicio=limpiar(reserva.nombre_del(servicio)),
            profesional=limpiar(s.get(Recurso, reserva.recurso_id).nombre), inicio=inicio,
            dia_semana=DIAS_SEMANA[inicio.weekday()], sena=reserva.sena, sena_pagada=pagada)


def cancelar_con_el_link(negocio_id: object, reserva_id: object, llave: object, *,
                         ahora: datetime | None = None) -> TurnoPorElLink:
    """La persona cancela, con el link, el turno que el negocio le pidió mover. Si la seña estaba paga, al dueño le
    queda «Devolver la seña»: la ausencia es del negocio. Errores: LinkInvalido, TransicionInvalida."""
    momento = ahora or reservas._ahora()
    with reservas._transaccion() as s:
        reserva = reservas._tomar(s, reserva_id)
        link = _link_de(s, reserva, negocio_id, llave, momento, usado=True)
        if link.usado is not None:
            if reserva.estado == "cancelada" and reserva.reemplazada_por is None:  # el pedido repetido
                return TurnoPorElLink(**_sin_la_persona(reservas._publicar(
                    s, reserva, momento, ya_existia=False,
                    aclaraciones=("Esa reserva ya estaba cancelada: no cambió nada.",))))
            raise LinkInvalido(_LINK_VIEJO)
        if reserva.estado != "confirmada" or reserva.inicio <= momento:
            raise TransicionInvalida(_NO_ES_UN_TURNO)
        reservas.pedir_devolucion(s, reserva.id, momento)
        link.usado = momento
        avisos.anotar_reserva(s, reserva, "reserva_cancelada", ahora=momento)
        reserva.estado = "cancelada"
        s.flush()
        s.execute(delete(Bloque).where(Bloque.reserva_id == reserva.id))
        publica = reservas._publicar(s, reserva, momento, ya_existia=False)
        s.commit()
    reservas.se_libero(publica.negocio.id, ahora=momento)
    return TurnoPorElLink(**_sin_la_persona(publica))


# --- «Devolver la seña de $X» ---


class Devolucion(BaseModel):
    pago_id: str
    reserva_id: str
    monto: int
    texto: str = Field(description="«Devolver la seña de $ 5.000».")
    por_que: str = Field(description="Por qué hay que devolverla, en una frase.")
    dia: str
    hora: str
    servicio: str
    inicial: str


class Devoluciones(BaseModel):
    devoluciones: list[Devolucion]


def avisados(s, negocio_id: str, momento: datetime) -> list[str]:
    """Los turnos de ese negocio con un link de cambio mandado y todavía sin usar: la agenda los marca «avisado»."""
    return list(s.scalars(select(LinkDeCambio.reserva_id).where(
        LinkDeCambio.negocio_id == negocio_id, LinkDeCambio.usado.is_(None), LinkDeCambio.vence > momento)
        .order_by(LinkDeCambio.reserva_id)))


def _por_que(pago: Pago, reserva: Reserva) -> str:
    if pago.estado == "pago_sin_turno":
        return "Pagó cuando ya no había turno."
    if pago.estado == "pago_doble":
        return "Pagó dos veces." if reserva.estado == "cancelada" else "Pagó dos veces: devolvé una sola."
    return "El turno se canceló."


def devoluciones(s, negocio: Negocio) -> list[Devolucion]:
    """Las señas que el dueño tiene que devolver: canceló él un turno con la seña paga, la persona canceló uno que él no
    podía atender, o entró un pago de más por el link de antes de mover el turno. Salen de la lista cuando las marca
    hechas, o cuando Mercado Pago avisa que el pago se devolvió."""
    filas = s.execute(select(Pago, Reserva).join(Reserva, Reserva.id == Pago.reserva_id).where(
        Pago.negocio_id == negocio.id, Pago.estado.in_(("aprobado", "pago_doble", "pago_sin_turno")),
        Pago.devolver_pedido.is_not(None),
        Pago.devolucion_hecha.is_(None)).order_by(Pago.devolver_pedido, Pago.id)).all()
    salida = []
    for pago, reserva in filas:
        inicio = reserva.inicio.astimezone(ZONA_HORARIA)
        salida.append(Devolucion(
            pago_id=pago.id, reserva_id=reserva.id, monto=pago.monto, texto=f"Devolver la seña de {pesos(pago.monto)}",
            por_que=_por_que(pago, reserva),
            dia=inicio.date().isoformat(), hora=f"{inicio:%H:%M}",
            servicio=limpiar(reserva.nombre_del(s.get(Servicio, reserva.servicio_id))),
            inicial="A." if negocio.demo else inicial(reserva.cliente_nombre)))
    return salida


def devolucion_hecha(negocio_id: str, pago_id: object, *, ahora: datetime | None = None) -> Devoluciones:
    """El dueño marca que ya devolvió esa seña desde su Mercado Pago. Aparecé no mueve plata: solo lo anota. Marcarla
    dos veces no cambia nada. Errores: NoExiste (también si es de otro negocio)."""
    momento = ahora or reservas._ahora()
    with reservas._transaccion() as s:
        pago = s.scalars(select(Pago).where(Pago.id == pago_id, Pago.negocio_id == negocio_id)
                         .with_for_update()).first() if es_id(pago_id) else None
        if pago is None or pago.devolver_pedido is None:
            raise NoExiste("No encontramos esa seña entre las que tenés para devolver.")
        pago.devolucion_hecha = pago.devolucion_hecha or momento
        quedan = devoluciones(s, s.get(Negocio, negocio_id))
        s.commit()
    return Devoluciones(devoluciones=quedan)
