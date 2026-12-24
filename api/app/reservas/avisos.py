"""Avisos: lo que el negocio tiene que saber o hacer, y lo que le llega a quien reservó.

- Al negocio: un turno confirmado o cancelado, y lo de la plata y Mercado Pago (un pago que tiene que devolver, una
  seña sin turno, que dejó de tomar señas). Esos últimos quedan además en res_avisos y se ven en el panel
  (GET /api/reservas/admin/avisos); en la base va solo el tipo y los ids: el texto sale del tipo al mostrarlo.
- Al negocio, los lunes, el resumen de la semana (resumen.py), si RESERVAS_RESUMEN_SEMANAL=1.
- A la persona, si dejó su email: el turno confirmado, con el código para ver y cancelar (accesos.py), y la cancelación.

Cómo sale cada uno (la «bandeja de salida», res_envios):
1. Quien cambia la reserva anota el envío en SU transacción (anotar o anotar_reserva): se guarda junto con lo que lo
   causó, o no se guarda. La clave UNIQUE del envío es el evento y su destinatario: aunque el aviso de Mercado Pago
   llegue repetido o en paralelo, el cambio de estado pasa una sola vez (la fila de la reserva está tomada) y el envío
   se anota una sola vez.
2. Después del commit, nunca adentro, despachar() lo manda: lo toma con un UPDATE condicional (si dos lo intentan a la
   vez, lo toma uno), arma el mensaje, hace commit, recién ahí habla con el proveedor y anota el resultado. Si el mail
   falla, la reserva queda como estaba: solo el envío pasa a reintentar.
3. Sin RESERVAS_MAIL_* no se manda nada: los envíos quedan guardados («pendiente») y salen cuando se configura, salvo
   los que ya no sirven (empezó el turno).

Aparecé no devuelve plata: el aviso le dice al negocio qué pago devolver desde SU Mercado Pago.
"""

import logging
import threading
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import and_, case, event, exists, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import _id, sesion
from . import accesos, catalogo, mensajes, resumen
from .ajustes import _entero, _texto, solo_demo
from .canales import Canal, FallaDeEnvio, Mensaje
from .clientes import _EMAIL, LARGO_EMAIL
from .mail import CanalMail, ajustes_mail
from .modelos import ZONA_HORARIA, Aviso, Envio, Espera, Negocio, Pago, Recurso, Reserva, Servicio

registro = logging.getLogger(__name__)

TEXTOS = {
    "mp_conectado": "Se conectó una cuenta de Mercado Pago al negocio: desde ahora las señas se cobran en esa cuenta.",
    "mp_sin_cobro": "Mercado Pago no renovó el permiso de cobro: el negocio dejó de tomar reservas con seña hasta que "
                    "vuelva a conectar su cuenta.",
    "mp_reconectar": "Mercado Pago no dejó renovar el permiso de cobro: el negocio tiene que volver a conectar su Mercado "
                     "Pago. Si el dueño quitó el permiso desde su cuenta, deja de tomar señas en la próxima reserva con "
                     "seña; si no, sigue tomando señas hasta un rato antes de que venza el permiso de ahora (la fecha de "
                     "corte está en el panel).",
    "mp_corte": "Llegó la fecha de corte: Mercado Pago no dejó renovar el permiso de cobro y el negocio dejó de tomar "
                "reservas con seña. Las reservas sin seña siguen andando. Para volver a tomar señas, el dueño tiene "
                "que volver a conectar su Mercado Pago.",
    "pago_sin_turno": "Entró el pago de una seña cuando el horario ya no estaba disponible (venció la retención y otra "
                      "persona lo tomó, o la reserva estaba cancelada). La plata está en la cuenta de Mercado Pago del "
                      "negocio: tiene que devolverla desde ahí o acordar otro horario con la persona.",
    "pago_doble": "Entró un segundo pago para una reserva que ya tenía la seña paga. Vale una sola seña: la otra hay "
                  "que devolverla desde la cuenta de Mercado Pago del negocio. Da lo mismo cuál de las dos se devuelva "
                  "(el número de operación de este aviso es el del segundo pago).",
    "sena_devuelta": "Se devolvió la seña de una reserva confirmada, o tuvo un contracargo: la plata ya no está en la "
                     "cuenta de Mercado Pago del negocio. La reserva sigue confirmada: decidí si la mantenés o la "
                     "cancelás.",
    "pago_no_coincide": "Entró un pago en la cuenta de Mercado Pago del negocio con la referencia de una reserva, pero "
                        "el monto o la moneda no coinciden con la seña: la reserva NO se confirmó. Revisalo en Mercado "
                        "Pago y devolvelo si corresponde.",
    "conflicto": "Se pagó una seña y, en la agenda externa del negocio, ese horario ya era de otro turno: la reserva NO se "
                 "confirmó. La plata está en la cuenta de Mercado Pago del negocio: tiene que devolverla desde ahí o "
                 "acordar otro horario con la persona, que ya recibió un mail si dejó su email.",
    "turno_para_revisar": "Un turno confirmado ya no está en la agenda externa del negocio, o está a otra hora. No se "
                          "canceló: el negocio tiene que decidir si lo mantiene (y volver a anotarlo) o lo cancela.",
    "agenda_sin_permiso": "La agenda externa del negocio ya no le da permiso a Aparecé (lo quitaron, venció, o borraron "
                          "el calendario). El negocio quedó en pausa: no se ofrecen horarios ni se toman reservas online "
                          "hasta que vuelva a conectar su agenda.",
    "agenda_sin_respuesta": "La agenda externa del negocio no responde hace varios minutos. El negocio quedó en pausa: no "
                            "se ofrecen horarios ni se toman reservas online hasta que vuelva a responder. Sale sola de "
                            "la pausa.",
    "agenda_volvio": "La agenda externa del negocio volvió a responder: salió de la pausa y se toman reservas online de "
                     "nuevo.",
}
# Los que piden devolver o revisar plata que ya entró. Con RESERVAS_SOLO_DEMO cerrado no se pierden: esperan (ver
# _preparar). Solo existen si el negocio cobró con el interruptor abierto.
AVISOS_DE_PLATA = ("pago_sin_turno", "pago_doble", "sena_devuelta", "pago_no_coincide", "conflicto")
# Los de una reserva: van al negocio y a la persona. No quedan en res_avisos (no hay nada que hacer: es informativo).
TIPOS_DE_RESERVA = ("reserva_confirmada", "reserva_cancelada")
# A quien pagó la seña y no tiene turno, porque en la agenda externa del negocio ya era de otra persona. Solo a ella: el
# negocio recibe el aviso «conflicto».
CONFLICTO = "reserva_en_conflicto"
# A quien estaba en la lista de espera (espera.py): se liberó un turno y lo tiene guardado un rato. Va solo a la persona.
OFERTA = "espera_oferta"
# Los otros dos de la lista de espera, también solo a la persona: el link para confirmar que ese email es suyo, y (si
# alguien repite el pedido de una espera ya confirmada) el link para salir. Van siempre a la dirección de la espera.
CONFIRMAR = "espera_confirmar"
LINK_DE_BAJA = "espera_baja"
DE_LA_LISTA = (CONFIRMAR, LINK_DE_BAJA)
# Cuánto vale el link para confirmar, desde que sale el mail (lo que se guarda es su huella: accesos.py).
PLAZO_PARA_CONFIRMAR = timedelta(hours=24)

# Los canales andando. Para sumar WhatsApp: su canal acá (ver canales.Canal). reservas.py no cambia.
CANALES: dict[str, Canal] = {"mail": CanalMail()}

# Si un envío falla y se puede reintentar: a los 1, 5, 15 minutos, 1, 3, 6 y 12 horas. Después del octavo intento,
# fallido. Un aviso del negocio deja de intentarse a los 7 días; uno de una reserva, cuando empieza el turno.
ESPERAS_MINUTOS = (1, 5, 15, 60, 180, 360, 720)
MAX_INTENTOS = 8
CADUCA_AVISO = timedelta(days=7)
# El resumen semanal, si no pudo salir el lunes (Resend caído, la cuota del día): después ya es viejo.
RESUMEN = "resumen_semanal"
CADUCA_RESUMEN = timedelta(hours=48)
# La última semana que esta copia de la API ya anotó: para no mirar la base en cada vuelta. La que manda es la base.
_semana_anotada: date | None = None
# Un envío tomado hace más de esto sin resultado (se cortó el proceso en el medio) se vuelve a tomar.
TOMADO_VENCE = timedelta(minutes=10)
# Contra quien use las reservas para mandarle mails a otra persona: como mucho 5 mails por día a una misma casilla
# (con «+algo» o, en Gmail, con puntos, es la misma: ver buzon), y un tope por día para todos los mails a personas
# (RESERVAS_MAIL_TOPE_DIARIO, 60 si no se dice), que deja lugar en los 100 por día del plan gratis de Resend para los
# avisos al negocio, que no tienen tope. El que pasa un tope no se pierde: espera (sin gastar intentos) y se vuelve a
# mirar cada hora, hasta que haya lugar o caduque. Así, si alguien gasta el tope del día a propósito, los mails con
# el código salen tarde, pero salen.
TOPE_POR_DIRECCION = 5
# De esos 5, como mucho cuántos pueden ser de DE_LA_LISTA: repetir el pedido con el email de otra persona no le gasta el
# lugar de una oferta ni el del código de un turno.
TOPE_DE_LA_LISTA = 3
ESPERA_POR_TOPE = timedelta(hours=1)

# Mandar enseguida, en un hilo aparte, después de cada commit que anota envíos. Los tests lo apagan y llaman a
# despachar() a mano; si el hilo no corre, la tarea periódica los manda igual (cada RESERVAS_MP_MINUTOS_TAREA).
EN_SEGUNDO_PLANO = True
# Cuántos envíos se toman por vuelta (el hilo sigue con otra vuelta si había más).
POR_VUELTA = 20


def tope_diario() -> int:
    return _entero("RESERVAS_MAIL_TOPE_DIARIO", 60, 0, 100_000)


def _tope_diario_de_la_lista() -> int:
    """De los del día, cuántos pueden ser de DE_LA_LISTA: la mitad. Anotarse no ocupa ningún horario: sin esto, con
    muchos emails inventados se dejaría sin mails a los turnos confirmados y a las ofertas."""
    return (tope_diario() + 1) // 2


def tope_diario_de_lo_gratis() -> int:
    """De los del día, cuántos pueden ser mails que cualquiera hace salir sin pagar nada: los de la lista de espera y
    los de una reserva sin seña (ver _es_gratis). El resto, un sexto, queda para lo que no se fabrica gratis: el código
    de un turno con la seña paga y la oferta de un turno que se liberó. Así, por muchos mails gratis que salgan en un
    día, los códigos de los turnos pagos no se demoran y a la lista de espera se le sigue ofreciendo (con_cupo). Con un
    tope de menos de 6 no se guarda nada."""
    return tope_diario() - tope_diario() // 6


def _es_gratis(tipo: str, sena: int | None) -> bool:
    return tipo in DE_LA_LISTA or (tipo in TIPOS_DE_RESERVA and not sena)


def _ahora() -> datetime:
    from . import disponibilidad  # el mismo reloj que el resto del módulo (los tests lo cambian en un solo lugar)

    return disponibilidad._ahora()


# --- Anotar (en la transacción de quien llama) ---


def anotar(s, negocio_id: str, tipo: str, *, reserva_id: str | None = None, mp_payment_id: str | None = None,
           ahora: datetime | None = None) -> Aviso:
    """Guarda el aviso al negocio y su envío en la transacción de quien llama (se guarda junto con lo que lo causó, o
    no se guarda)."""
    if tipo not in TEXTOS:
        raise ValueError(f"Tipo de aviso desconocido: {tipo}")
    momento = ahora or _ahora()
    aviso = Aviso(id=_id(), negocio_id=negocio_id, tipo=tipo, reserva_id=reserva_id, mp_payment_id=mp_payment_id)
    s.add(aviso)
    for canal in CANALES:
        s.add(Envio(clave=f"aviso:{aviso.id}:negocio:{canal}", tipo=tipo, destinatario="negocio", canal=canal,
                    negocio_id=negocio_id, reserva_id=reserva_id, aviso=aviso, proximo=momento,
                    caduca=momento + CADUCA_AVISO))
    _despertar_despues_del_commit(s)
    # Al log, solo el tipo y los ids: nada del cliente.
    registro.warning("Reservas: aviso %s para el negocio %s (reserva %s, pago %s)", tipo, negocio_id,
                     reserva_id or "-", mp_payment_id or "-")
    return aviso


def anotar_reserva(s, reserva: Reserva, tipo: str, *, ahora: datetime | None = None) -> None:
    """La reserva acaba de quedar confirmada o cancelada: anota el aviso al negocio y a la persona, en la transacción
    de quien llama. Solo se llama en el cambio de estado (que pasa una vez: la fila está tomada), así que la clave no
    choca. El de la persona se anota aunque no haya dejado email: al mandarlo queda «sin_destino»."""
    if tipo not in TIPOS_DE_RESERVA:
        raise ValueError(f"Tipo de aviso de reserva desconocido: {tipo}")
    momento = ahora or _ahora()
    for canal in CANALES:
        for destinatario in ("negocio", "persona"):
            s.add(Envio(clave=f"{tipo}:{reserva.id}:{destinatario}:{canal}", tipo=tipo, destinatario=destinatario,
                        canal=canal, negocio_id=reserva.negocio_id, reserva_id=reserva.id, proximo=momento,
                        caduca=reserva.inicio))
    _despertar_despues_del_commit(s)


def anotar_conflicto(s, reserva: Reserva, *, ahora: datetime | None = None) -> None:
    """La persona pagó y no hay turno (reservas.registrar_conflicto): el mail que se lo explica, en la transacción de quien
    llama. Una sola vez por reserva. Vale también con el turno ya empezado (la agenda pudo contestar tarde): al menos un día."""
    momento = ahora or _ahora()
    caduca = max(reserva.inicio, momento + timedelta(days=1))
    for canal in CANALES:
        s.add(Envio(clave=f"{CONFLICTO}:{reserva.id}:persona:{canal}", tipo=CONFLICTO, destinatario="persona",
                    canal=canal, negocio_id=reserva.negocio_id, reserva_id=reserva.id, proximo=momento,
                    caduca=caduca))
    _despertar_despues_del_commit(s)


def anotar_oferta(s, reserva: Reserva, *, ahora: datetime | None = None) -> None:
    """A alguien de la lista de espera se le acaba de retener un turno (espera.py): anota el aviso, en la transacción
    de quien llama. Sale después del commit, como todos, y deja de intentarse cuando vence la oferta."""
    momento = ahora or _ahora()
    for canal in CANALES:
        s.add(Envio(clave=f"{OFERTA}:{reserva.id}:persona:{canal}", tipo=OFERTA, destinatario="persona", canal=canal,
                    negocio_id=reserva.negocio_id, reserva_id=reserva.id, proximo=momento, caduca=reserva.vence))
    _despertar_despues_del_commit(s)


def anotar_de_la_lista(s, e: Espera, *, ahora: datetime | None = None) -> None:
    """Para una espera nueva y para un pedido repetido: el mail para confirmar si está pendiente, o el del link de baja
    si ya está en la lista. En la transacción de quien llama, y siempre a la dirección de la espera (no a la del
    pedido). Si uno igual todavía no salió, no se junta otro."""
    momento = ahora or _ahora()
    tipo = CONFIRMAR if e.estado == "pendiente" else LINK_DE_BAJA
    for canal in CANALES:
        if s.scalar(select(exists().where(Envio.espera_id == e.id, Envio.tipo == tipo, Envio.canal == canal,
                                          Envio.estado.in_(("pendiente", "enviando")), Envio.caduca > momento))):
            continue
        s.add(Envio(clave=f"{tipo}:{e.id}:{uuid.uuid4().hex}:persona:{canal}", tipo=tipo, destinatario="persona",
                    canal=canal, negocio_id=e.negocio_id, espera_id=e.id, proximo=momento,
                    caduca=min(momento + PLAZO_PARA_CONFIRMAR, e.hasta)))
    _despertar_despues_del_commit(s)


def anotar_resumenes(*, ahora: datetime | None = None) -> int | None:
    """Para la tarea periódica: los lunes desde las 9, anota el resumen de la semana de cada negocio. Llamarla de nuevo la
    misma semana no anota otro. None si no tocaba o está apagado; si no, cuántos anotó."""
    global _semana_anotada
    momento = ahora or _ahora()
    lunes = resumen.semana_que_toca(momento)
    if not resumen.encendido() or lunes is None or lunes == _semana_anotada:
        return None
    if mensajes.web_url() is None:
        registro.warning("Reservas: el resumen semanal no sale sin RESERVAS_WEB_URL (no tendría link para darse de baja)")
        return None
    cuantos = _anotar_resumenes(lunes, momento)
    _semana_anotada = lunes
    return cuantos


def _anotar_resumenes(lunes: date, momento: datetime) -> int:
    """Uno por negocio activo que no se haya dado de baja. La clave lleva la semana y es UNIQUE: si ya está (otra copia de
    la API, un reinicio), ese negocio se saltea. Una transacción por negocio, así uno que choca no frena al resto."""
    with sesion() as s:
        ids = s.scalars(select(Negocio.id).where(Negocio.activo.is_(True), Negocio.resumen_baja.is_(None))
                        .order_by(Negocio.id)).all()
        claves = {f"{RESUMEN}:{id_}:{lunes.isoformat()}:negocio:mail": id_ for id_ in ids}
        ya = set(s.scalars(select(Envio.clave).where(Envio.clave.in_(claves)))) if claves else set()
    cuantos = 0
    for clave, negocio_id in claves.items():
        if clave in ya:
            continue
        with sesion() as s:
            try:
                s.execute(insert(Envio).values(
                    clave=clave, tipo=RESUMEN, destinatario="negocio", canal="mail", negocio_id=negocio_id,
                    proximo=momento, caduca=momento + CADUCA_RESUMEN))
            except IntegrityError:  # lo anotó otra copia recién
                s.rollback()
                continue
            resumen.poner_llave(s, negocio_id)
            _despertar_despues_del_commit(s)
            s.commit()
        cuantos += 1
    return cuantos


def _despertar_despues_del_commit(s) -> None:
    """Marca la sesión: si su commit sale bien, se despierta al hilo de los avisos (ver _al_commit)."""
    s.info["envios_nuevos"] = True


@event.listens_for(Session, "after_commit")
def _al_commit(s) -> None:
    """Para todas las sesiones, pero solo hace algo en las que anotaron envíos. Nunca levanta un error: la reserva ya
    está guardada y un problema acá no la puede romper."""
    if s.info.pop("envios_nuevos", False):
        try:
            despertar()
        except Exception as error:  # noqa: BLE001
            registro.warning("Reservas: no se pudo despertar el envío de avisos (%s)", type(error).__name__)


@event.listens_for(Session, "after_rollback")
def _al_deshacer(s) -> None:
    s.info.pop("envios_nuevos", None)  # lo anotado se deshizo: no hay nada nuevo


# --- A quién y si le llega ---


def _email_del_demo() -> str:
    return _texto("RESERVAS_DEMO_EMAIL").lower()


def remitente_de_prueba() -> bool:
    """¿Se manda con el remitente de prueba de Resend (…@resend.dev)? Resend le entrega solo al dueño de la cuenta: los
    mails van solo a RESERVAS_DEMO_EMAIL (a los demás no se intenta, en vez de fallar 8 veces)."""
    return ajustes_mail().remitente.lower().rstrip("> ").endswith("@resend.dev")


def _direccion(canal: Canal, envio: Envio, negocio: Negocio, persona: Reserva | Espera | None) -> str | None:
    """Adonde va («persona»: la reserva o la espera de la que es el aviso, con sus datos). El negocio de demostración no le escribe a nadie más que a RESERVAS_DEMO_EMAIL (la persona, solo si
    reservó con esa misma dirección): así el demo, que cualquiera puede usar, no sirve para mandarle mails a otro.
    Con el remitente de prueba de Resend, lo mismo para todos los negocios. Con RESERVAS_SOLO_DEMO cerrado, los demás
    negocios no le escriben a nadie: el envío queda «sin_destino» y no sale nunca (tampoco si después se abre)."""
    if isinstance(persona, Espera):
        cliente_email, cliente_telefono = persona.email or None, persona.telefono or None
    else:
        cliente_email = persona.cliente_email if persona is not None else None
        cliente_telefono = persona.cliente_telefono if persona is not None else None
    email_demo = _email_del_demo()
    if negocio.demo:
        if not email_demo:
            return None
        # Los de una reserva o una espera, solo si la hizo quien prueba (con RESERVAS_DEMO_EMAIL): las de otros no le
        # llenan la casilla ni gastan la cuota del día.
        if persona is not None and (not cliente_email or cliente_email.lower() != email_demo):
            return None
        if envio.destinatario == "negocio":
            return email_demo if canal.nombre == "mail" else None
        return cliente_email
    if solo_demo():  # RESERVAS_SOLO_DEMO: hasta la prueba real, solo el demo manda mails
        return None
    para = canal.direccion(negocio_email=_email_valido(negocio.email), negocio_telefono=negocio.telefono,
                           cliente_email=cliente_email, cliente_telefono=cliente_telefono,
                           destinatario=envio.destinatario)
    if para and canal.nombre == "mail" and remitente_de_prueba() and para.lower() != email_demo:
        return None
    return para


def _email_valido(email: str | None) -> str | None:
    """El email que cargó el negocio, si tiene forma de email (va al «para» o al «responder a»)."""
    email = (email or "").strip()
    return email if email and len(email) <= LARGO_EMAIL and _EMAIL.fullmatch(email) and ".." not in email else None


def avisa_por_mail(negocio: Negocio) -> bool:
    """¿A quien deja su email le llega la confirmación con el código? Si el mail está configurado, con un remitente de
    verdad, y no es el negocio de demostración. En el demo y con el remitente de prueba de Resend nunca se promete
    (solo le llega a RESERVAS_DEMO_EMAIL, el de quien prueba): si se prometiera solo a esa dirección, la respuesta
    serviría para adivinarla."""
    return (not negocio.demo and not solo_demo() and not remitente_de_prueba()
            and CANALES["mail"].configurado())


def le_llegaria(negocio: Negocio, email: str) -> bool:
    """¿Saldría hoy un mail de este negocio a esa dirección? Las mismas reglas que _direccion, para saberlo antes de
    anotar el envío: la lista de espera no le retiene un turno a quien no se va a enterar. El de demostración le
    escribe solo a RESERVAS_DEMO_EMAIL; los demás, a nadie con RESERVAS_SOLO_DEMO cerrado y, con el remitente de
    prueba, solo a esa misma dirección. Hace falta también la web: el mail lleva el link para tomar el turno."""
    if not CANALES["mail"].configurado() or mensajes.web_url() is None or not email:
        return False
    de_quien_prueba = bool(_email_del_demo()) and email.lower() == _email_del_demo()
    if negocio.demo:
        return de_quien_prueba
    if solo_demo():
        return False
    return de_quien_prueba or not remitente_de_prueba()


def recibe_codigo(reserva: Reserva, negocio: Negocio) -> bool:
    """¿Le va a llegar a la persona el código para ver y cancelar cuando el turno quede confirmado? Si dejó email y
    hay un canal andando que le escribe (hoy, el mail). Lo que dice reservar al agente sale de acá: nunca promete un
    mail que no va a salir. (Si alguien gastó el tope del día, sale más tarde: ver TOPE_POR_DIRECCION.)"""
    return bool(reserva.cliente_email) and avisa_por_mail(negocio)


_GMAIL = ("gmail.com", "googlemail.com")


def buzon(email: str) -> str:
    """La casilla a la que llega un email, para contar el tope: sin mayúsculas, sin «+algo» y, en Gmail, sin puntos
    (Gmail los ignora): «Ana.Perez+turnos@GMail.com» y «anaperez@gmail.com» son la misma."""
    local, _, dominio = email.strip().lower().rpartition("@")
    local = local.split("+", 1)[0]
    if dominio in _GMAIL:
        local, dominio = local.replace(".", ""), "gmail.com"
    return f"{local}@{dominio}"


def _tope_alcanzado(s, para: str, momento: datetime, tipo: str = "", *, gratis: bool = False) -> str | None:
    """¿Pasa el tope de mails a personas? Devuelve cuál (tope_direccion o tope_del_dia), o None. Solo cuenta los que
    salieron en las últimas 24 horas (como mucho el tope del día: se comparan en Python, con la casilla).
    gratis: es el mail de una reserva sin seña (los de la lista de espera lo son siempre: ver tope_diario_de_lo_gratis)."""
    mandados = _mandados_en_un_dia(s, momento)
    casilla = buzon(para)
    a_esa = [t for t, d, _ in mandados if d and buzon(d) == casilla]
    if len(a_esa) >= TOPE_POR_DIRECCION or (
            tipo in DE_LA_LISTA and sum(1 for t in a_esa if t in DE_LA_LISTA) >= TOPE_DE_LA_LISTA):
        return "tope_direccion"
    if len(mandados) >= tope_diario() or (tipo in DE_LA_LISTA and sum(
            1 for t, _, _ in mandados if t in DE_LA_LISTA) >= _tope_diario_de_la_lista()):
        return "tope_del_dia"
    if (gratis or tipo in DE_LA_LISTA) and sum(1 for _, _, suyo in mandados if suyo) >= tope_diario_de_lo_gratis():
        return "tope_del_dia"
    return None


def _a_personas_en_un_dia(s, momento: datetime) -> list[tuple[str, str | None]]:
    """(tipo, dirección) de los mails a personas que salieron en las últimas 24 horas: los de un turno y los de la lista
    de espera."""
    return [(tipo, direccion) for tipo, direccion, _ in _mandados_en_un_dia(s, momento)]


def _mandados_en_un_dia(s, momento: datetime) -> list[tuple[str, str | None, bool]]:
    """Lo mismo, con un dato más: si ese mail es de los que salen gratis (_es_gratis)."""
    filas = s.execute(select(Envio.tipo, func.coalesce(Reserva.cliente_email, Espera.email), Reserva.sena)
                      .select_from(Envio)
                      .outerjoin(Reserva, Reserva.id == Envio.reserva_id)
                      .outerjoin(Espera, Espera.id == Envio.espera_id)
                      .where(Envio.destinatario == "persona", Envio.estado == "enviado",
                             Envio.enviado > momento - timedelta(days=1))).all()
    return [(tipo, direccion, _es_gratis(tipo, sena)) for tipo, direccion, sena in filas]


def con_cupo(s, momento: datetime):
    """Para la lista de espera: una función que dice si a esa dirección todavía le puede salir un mail hoy (no pasó
    el tope por dirección ni se gastó el del día). Lee los envíos una sola vez. A quien ya no le puede salir no se le
    retiene un turno: no se enteraría hasta que el tope afloje, con la oferta ya vencida."""
    mandados = _a_personas_en_un_dia(s, momento)
    if len(mandados) >= tope_diario():
        return lambda email: False
    por_casilla: dict[str, int] = {}
    for _, direccion in mandados:
        if direccion:
            por_casilla[buzon(direccion)] = por_casilla.get(buzon(direccion), 0) + 1
    return lambda email: por_casilla.get(buzon(email), 0) < TOPE_POR_DIRECCION


# --- Despachar (después del commit) ---


# Un solo despacho a la vez en este proceso (el hilo y la tarea periódica): así no se pisan con el límite de pedidos
# por segundo del proveedor. Entre procesos (dos instancias) los separa la toma con UPDATE condicional.
_despachando = threading.Lock()


def despachar(*, ahora: datetime | None = None, esperar: bool = False) -> dict[str, int]:
    """Manda los envíos que están para salir, de a uno, del más viejo al más nuevo. Devuelve cuántos terminaron en
    cada estado. Sin ningún canal configurado no hace nada (quedan guardados). Si ya hay un despacho andando en este
    proceso, no hace nada (los manda ese), salvo con «esperar» (el hilo: lo nuevo puede no estar en lo que leyó el
    otro). Nunca levanta un error: si un envío falla de una forma inesperada, va el
    tipo al log y sigue con el próximo."""
    listos = [nombre for nombre, canal in CANALES.items() if canal.configurado()]
    if not listos or not _despachando.acquire(timeout=60 if esperar else -1, blocking=esperar):
        return {}
    try:
        return _despachar(listos, ahora)
    finally:
        _despachando.release()


def _despachar(listos: list[str], ahora: datetime | None) -> dict[str, int]:
    reloj = (lambda: ahora) if ahora is not None else _ahora
    momento = reloj()
    try:
        with sesion() as s:
            # Primero las ofertas de la lista de espera: son las únicas con los minutos contados (el turno se guarda
            # un rato y el mail es la única forma de enterarse). Después, del más viejo al más nuevo.
            ids = s.scalars(select(Envio.id).where(Envio.canal.in_(listos), _para_tomar(momento))
                            .order_by(case((Envio.tipo == OFERTA, 0), else_=1), Envio.creado, Envio.id)
                            .limit(POR_VUELTA)).all()
    except Exception as error:  # noqa: BLE001  la base no responde: la vuelta que viene
        registro.warning("Reservas: no se pudieron leer los envíos pendientes (%s)", type(error).__name__)
        return {}
    hecho: Counter[str] = Counter()
    for envio_id in ids:
        try:
            hecho[_despachar_uno(envio_id, reloj())] += 1
        except Exception as error:  # noqa: BLE001  sigue con el próximo
            registro.warning("Reservas: falló el envío %s (%s)", envio_id, type(error).__name__)
            hecho["error"] += 1
    return dict(hecho)


def _para_tomar(momento: datetime):
    return or_(and_(Envio.estado == "pendiente", Envio.proximo <= momento),
               and_(Envio.estado == "enviando", Envio.tomado <= momento - TOMADO_VENCE))


def _despachar_uno(envio_id: str, momento: datetime) -> str:
    from .reservas import _transaccion  # reservas importa este módulo: se importa recién acá

    try:
        with _transaccion() as s:
            # Lo toma uno solo: si otro proceso lo tomó entre la lectura y acá, el UPDATE no cambia ninguna fila.
            tomado = s.execute(update(Envio).where(Envio.id == envio_id, _para_tomar(momento))
                               .values(estado="enviando", tomado=momento, intentos=Envio.intentos + 1)
                               .execution_options(synchronize_session=False)).rowcount
            if tomado != 1:
                s.rollback()
                return "lo_tomo_otro"
            envio = s.get(Envio, envio_id)
            intento = envio.intentos
            # Un envío que se retomó por viejo también respeta el tope de intentos.
            preparado = "fallido" if intento > MAX_INTENTOS else _preparar(s, envio, momento)
            if isinstance(preparado, Limitado):
                # Espera sin gastar un intento: no es una falla.
                envio.estado, envio.tomado, envio.intentos = "pendiente", None, intento - 1
                envio.proximo, envio.error = momento + ESPERA_POR_TOPE, preparado.tope
                s.commit()
                registro.info("Reservas: envío %s (%s, %s): espera por %s", envio_id, envio.tipo, envio.destinatario,
                              preparado.tope)
                return "limitado"
            if isinstance(preparado, str):
                envio.estado, envio.tomado = preparado, None
                s.commit()
                registro.info("Reservas: envío %s (%s, %s): %s", envio_id, envio.tipo, envio.destinatario, preparado)
                return preparado
            # Todo lo que hace falta para mandar queda en textos: después del commit no se toca la base.
            mensaje, para = preparado
            canal = CANALES[envio.canal]
            s.commit()  # el código del mail (su huella) queda guardado antes de mandarlo
    except Exception as error:  # noqa: BLE001  un error al armarlo (la base, un dato raro): se reintenta con espera
        registro.warning("Reservas: no se pudo preparar el envío %s (%s)", envio_id, type(error).__name__)
        return _anotar_error_interno(envio_id, momento)

    try:
        # Siempre la misma clave para el mismo envío, también en el mail con código: si un intento «falló» pero el
        # mail salió, el reintento (con otro código) recibe de Resend «esa clave ya se usó» (409) y no sale dos
        # veces; el código del primero sigue valiendo. Resend no guarda los pedidos que fallaron.
        proveedor_id = canal.mandar(mensaje, para=para, clave=f"aparece-reservas/{envio_id}", ahora=momento)
    except FallaDeEnvio as falla:
        return _anotar_falla(envio_id, intento, momento, falla)
    except Exception as error:  # noqa: BLE001  un error inesperado del canal: como una falla que se reintenta
        registro.warning("Reservas: error inesperado al mandar el envío %s (%s)", envio_id, type(error).__name__)
        return _anotar_falla(envio_id, intento, momento, FallaDeEnvio("interno", reintentar=True))
    _anotar_enviado(envio_id, intento, momento, proveedor_id)
    return "enviado"


def _vigente(s, envio: Envio, negocio: Negocio, reserva: Reserva | None, e: Espera | None, momento: datetime) -> bool:
    """¿Sigue siendo cierto lo que dice el aviso? Uno atrasado (sin proveedor, cuota del día, Resend caído) no sale si
    ya no lo es: un «turno confirmado» de una reserva que se canceló, o «volvé a conectar» de un negocio que ya
    volvió a conectar."""
    if envio.tipo == "reserva_confirmada":
        return reserva is not None and reserva.estado == "confirmada"
    if envio.tipo == CONFLICTO:
        # Si el negocio ya devolvió la seña antes de que salga el mail, lo que dice de la plata no es cierto.
        return reserva is not None and reserva.estado == "conflicto" and bool(s.scalar(select(exists().where(
            Pago.reserva_id == reserva.id, Pago.estado == "pago_sin_turno"))))
    if envio.tipo == "turno_para_revisar":
        return reserva is not None and reserva.estado == "confirmada" and reserva.agenda_revisar is not None \
            and reserva.inicio > momento
    if envio.tipo in ("agenda_sin_permiso", "agenda_sin_respuesta"):
        # Sigue siendo cierto mientras siga en pausa por eso mismo: si ya volvió, o volvió a la agenda propia, no.
        return negocio.agenda_pausa is not None and f"agenda_{negocio.agenda_pausa_motivo}" == envio.tipo
    if envio.tipo == "agenda_volvio":
        return negocio.agenda_pausa is None and negocio.fuente_agenda != "propia"
    if envio.tipo == OFERTA:
        # «Te lo guardamos hasta…» vale mientras la oferta siga retenida y no haya vencido.
        return reserva is not None and reserva.estado == "retenida" and reserva.vence is not None \
            and reserva.vence > momento
    if envio.tipo == CONFIRMAR:
        return e is not None and e.estado == "pendiente" and e.pendiente_hasta > momento and e.hasta > momento
    if envio.tipo == LINK_DE_BAJA:
        return e is not None and e.estado in ("activa", "ofrecida") and e.hasta > momento
    if envio.tipo == RESUMEN:
        return resumen.encendido() and negocio.activo and negocio.resumen_baja is None and bool(negocio.resumen_llave)
    if envio.tipo == "sena_devuelta":
        # Dice que el turno sigue confirmado y que el negocio decide si lo mantiene: si se canceló o ya empezó antes de
        # que salga el mail, no hay nada que decidir. (Los de una reserva caducan solos al empezar el turno; este es
        # un aviso al negocio, que caduca a los CADUCA_AVISO.) Y dice que la plata ya no está en la cuenta: si
        # entretanto entró otra seña de esa reserva (el aviso atrasado de un segundo pago), tampoco es cierto.
        if reserva is None or reserva.estado != "confirmada" or reserva.inicio <= momento:
            return False
        return not s.scalar(select(exists().where(Pago.reserva_id == reserva.id, Pago.estado == "aprobado")))
    if envio.tipo in ("pago_doble", "pago_sin_turno", "conflicto"):
        # Piden devolver un pago y llevan su número de operación. Si ese pago ya no está en ese estado, ya no es
        # cierto: «pago_sin_turno» pasa a «devuelto» cuando el negocio lo devuelve; «pago_doble» pasa a «devuelto», o
        # a «aprobado» si se devolvió el otro (quien siga el mail devolvería la única seña que queda).
        pago_id = s.scalar(select(Aviso.mp_payment_id).where(Aviso.id == envio.aviso_id)) if envio.aviso_id else None
        return pago_id is None or not s.scalar(select(exists().where(
            Pago.mp_payment_id == pago_id,
            Pago.estado != ("pago_sin_turno" if envio.tipo == "conflicto" else envio.tipo))))
    if envio.tipo in ("mp_reconectar", "mp_corte"):
        # Sigue siendo cierto mientras no vuelva a conectar (eso trae un refresh token nuevo) ni se desconecte. Aunque
        # el permiso ya haya vencido: sigue sin tomar señas y tiene que saberlo.
        return bool(negocio.mp_access_token_cifrado and not negocio.mp_refresh_token_cifrado)
    if envio.tipo == "mp_sin_cobro":
        # Sigue siendo cierto mientras no vuelva a conectar (eso trae tokens nuevos).
        return not negocio.mp_access_token_cifrado
    return True


@dataclass(frozen=True)
class Limitado:
    """Pasó un tope de mails: el envío espera (ver TOPE_POR_DIRECCION)."""
    tope: str


def _preparar(s, envio: Envio, momento: datetime):
    """El mensaje y la dirección; Limitado si tiene que esperar; o el estado final si no hay que mandarlo."""
    if envio.caduca <= momento:
        return "caducado"
    negocio = s.get(Negocio, envio.negocio_id)
    reserva = s.get(Reserva, envio.reserva_id) if envio.reserva_id else None
    e = s.get(Espera, envio.espera_id) if envio.espera_id else None
    canal = CANALES.get(envio.canal)
    if canal is None or negocio is None or (envio.tipo in (*TIPOS_DE_RESERVA, OFERTA, CONFLICTO)
                                             and reserva is None):
        return "sin_destino"
    if not _vigente(s, envio, negocio, reserva, e, momento):
        return "sin_efecto"
    if not negocio.demo and solo_demo() and envio.tipo in AVISOS_DE_PLATA:
        # Cerrado, no sale; pero «devolvé ese pago» no se puede perder: espera sin gastar intentos, como con un tope,
        # y sale si se abre antes de que caduque (CADUCA_AVISO). Los demás quedan «sin_destino» (_direccion).
        return Limitado("solo_demo")
    para = _direccion(canal, envio, negocio, reserva if reserva is not None else e)
    if not para:
        return "sin_destino"
    tope = _tope_alcanzado(s, para, momento, envio.tipo, gratis=_es_gratis(envio.tipo, reserva.sena if reserva else 0)
                           ) if envio.destinatario == "persona" else None
    if tope:
        return Limitado(tope)
    if envio.tipo == RESUMEN:
        # Los números se leen ahora; la semana sale de la clave.
        datos = resumen.de_la_semana(s, negocio, date.fromisoformat(envio.clave.split(":")[2]))
        mensaje = None if datos.vacio else mensajes.al_negocio_resumen(datos, negocio=negocio)
        return (mensaje, para) if mensaje else "sin_efecto"
    if envio.tipo in DE_LA_LISTA:
        mensaje = _de_la_lista(s, e, negocio, envio.tipo, momento)
        return (mensaje, para) if mensaje is not None else "sin_destino"
    turno = _turno(s, reserva, negocio) if reserva is not None else None
    responder_a = _email_valido(negocio.email) if envio.destinatario == "persona" and not negocio.demo else None
    if envio.tipo == "reserva_confirmada" and envio.destinatario == "persona":
        # Un código nuevo en cada intento: solo se guarda su huella, así que el de un intento anterior no se puede
        # volver a escribir. Si salieran dos mails, valen los dos códigos.
        codigo = accesos.nuevo()
        accesos.guardar(s, reserva, codigo, "mail")
        return mensajes.a_la_persona_confirmada(turno, codigo=codigo, responder_a=responder_a), para
    if envio.tipo == "reserva_cancelada" and envio.destinatario == "persona":
        return mensajes.a_la_persona_cancelada(turno, responder_a=responder_a), para
    if envio.tipo == CONFLICTO:
        return mensajes.a_la_persona_en_conflicto(turno, responder_a=responder_a), para
    if envio.tipo == OFERTA:
        # El código largo para tomar el turno: como el de la confirmación, uno nuevo por intento y en la base solo su
        # huella. La llave de la baja sale de la espera (solo sirve para salir de la lista).
        llave = s.scalar(select(Espera.baja_llave).where(Espera.id == reserva.espera_id)) if reserva.espera_id else None
        codigo = accesos.nuevo()
        mensaje = mensajes.a_la_persona_oferta(
            turno, codigo=codigo, hasta=reserva.vence, politica=reserva.politica_texto, responder_a=responder_a,
            link_baja=mensajes.link_de_baja_de_espera(reserva.espera_id, llave) if llave else None)
        if mensaje is None:
            return "sin_destino"
        accesos.guardar(s, reserva, codigo, "mail")
        return mensaje, para
    if envio.tipo in TIPOS_DE_RESERVA:
        return mensajes.al_negocio_reserva(turno, envio.tipo), para
    aviso = s.get(Aviso, envio.aviso_id) if envio.aviso_id else None
    return mensajes.al_negocio_aviso(envio.tipo, negocio=negocio, t=turno,
                                     mp_payment_id=aviso.mp_payment_id if aviso else None,
                                     corte=catalogo.corte_sin_renovacion(negocio)), para


def _de_la_lista(s, e: Espera, negocio: Negocio, tipo: str, momento: datetime) -> Mensaje | None:
    """El mail para confirmar una espera o el del link para salir. None si no hay web (sin link no sirve)."""
    servicio = s.get(Servicio, e.servicio_id)
    link_baja = mensajes.link_de_baja_de_espera(e.id, e.baja_llave)
    if tipo == LINK_DE_BAJA:
        return mensajes.a_la_persona_ya_en_la_lista(e, negocio=negocio, servicio=servicio, link_baja=link_baja)
    # Un código nuevo en cada intento y en la base solo su huella, como el de un turno. Vale 24 horas desde que sale:
    # si el mail tuvo que esperar por un tope, la espera sigue pendiente ese tiempo.
    codigo = accesos.nuevo()
    vence = momento + PLAZO_PARA_CONFIRMAR
    mensaje = mensajes.a_la_persona_confirmar_espera(e, negocio=negocio, servicio=servicio, codigo=codigo,
                                                     hasta=min(vence, e.hasta), link_baja=link_baja)
    if mensaje is not None:
        accesos.guardar_de_espera(s, e.id, codigo, vence)
        e.pendiente_hasta = max(e.pendiente_hasta, vence)
    return mensaje


def _turno(s, reserva: Reserva, negocio: Negocio) -> mensajes.Turno:
    sena_pagada = s.scalar(select(Pago.id).where(Pago.reserva_id == reserva.id, Pago.estado == "aprobado")
                           .limit(1)) is not None
    # Un turno que se pasó de horario (reprogramar.py): el mail dice cuál era el de antes.
    antes = s.scalar(select(Reserva.inicio).where(Reserva.id == reserva.reprograma_de,
                                                  Reserva.reemplazada_por == reserva.id)) \
        if reserva.reprograma_de else None
    return mensajes.turno(reserva=reserva, negocio=negocio, servicio=s.get(Servicio, reserva.servicio_id),
                          recurso=s.get(Recurso, reserva.recurso_id), sena_pagada=sena_pagada, antes=antes)


def _mi_envio(envio_id: str, intento: int):
    """El envío, si sigue siendo el que tomó este intento (si se retomó por viejo, ya es de otro): anotar el resultado
    sin esta condición podría pisar el «enviado» de otro y hacerlo salir de nuevo."""
    return and_(Envio.id == envio_id, Envio.estado == "enviando", Envio.intentos == intento)


# Si la base falla justo al anotar que el mail salió, se reintenta: perder ese dato es lo único que lo haría salir de
# nuevo (a los TOMADO_VENCE, aunque con la misma clave Resend no lo repite dentro de las 24 horas).
_INTENTOS_DE_ANOTAR = 3


def _anotar_enviado(envio_id: str, intento: int, momento: datetime, proveedor_id: str | None = None) -> None:
    from .reservas import _transaccion

    for vuelta in range(_INTENTOS_DE_ANOTAR):
        time.sleep(0.2 * vuelta)
        try:
            with _transaccion() as s:
                cambio = s.execute(update(Envio).where(_mi_envio(envio_id, intento))
                                   .values(estado="enviado", enviado=momento, tomado=None, error=None,
                                           proveedor_id=proveedor_id)
                                   .execution_options(synchronize_session=False)).rowcount
                aviso_id = s.scalar(select(Envio.aviso_id).where(Envio.id == envio_id))
                if cambio and aviso_id:
                    s.execute(update(Aviso).where(Aviso.id == aviso_id, Aviso.enviado.is_(None))
                              .values(enviado=momento).execution_options(synchronize_session=False))
                s.commit()
            if not cambio:
                registro.warning("Reservas: el envío %s salió, pero ya lo había retomado otro intento", envio_id)
            return
        except Exception as error:  # noqa: BLE001
            ultimo = type(error).__name__
    registro.error("Reservas: el envío %s salió pero no se pudo anotar (%s): se va a retomar", envio_id, ultimo)


def _espera(intento: int) -> timedelta:
    return timedelta(minutes=ESPERAS_MINUTOS[min(intento, len(ESPERAS_MINUTOS)) - 1])


def _anotar_falla(envio_id: str, intento: int, momento: datetime, falla: FallaDeEnvio) -> str:
    from .reservas import _transaccion

    if falla.codigo == "sin_configurar" or (falla.reintentar and not falla.cuenta):
        # Se sacó la configuración en el medio, o el proveedor no lo miró (sin cuota, demasiados pedidos): no cuenta
        # como intento.
        proximo = momento + timedelta(minutes=1)
        valores = {"estado": "pendiente", "proximo": proximo if falla.desde is None else max(falla.desde, proximo),
                   "intentos": intento - 1}
        resultado = "pendiente"
    elif falla.reintentar and intento < MAX_INTENTOS:
        proximo = momento + _espera(intento)
        valores = {"estado": "pendiente", "proximo": proximo if falla.desde is None else max(falla.desde, proximo)}
        resultado = "reintento"
    else:
        valores, resultado = {"estado": "fallido"}, "fallido"
    try:
        with _transaccion() as s:
            s.execute(update(Envio).where(_mi_envio(envio_id, intento))
                      .values(tomado=None, error=falla.codigo[:40], **valores)
                      .execution_options(synchronize_session=False))
            s.commit()
    except Exception as error:  # noqa: BLE001  queda «enviando» y se retoma a los TOMADO_VENCE
        registro.warning("Reservas: no se pudo anotar la falla del envío %s (%s)", envio_id, type(error).__name__)
    # Al log, el código fijo y los ids: nunca la dirección.
    registro.warning("Reservas: no salió el envío %s (intento %s): %s; %s", envio_id, intento, falla.codigo, resultado)
    return resultado


def _anotar_error_interno(envio_id: str, momento: datetime) -> str:
    """Falló al prepararlo (la transacción de la toma se deshizo): suma un intento y espera, como una falla del
    proveedor. Así un dato que rompe el armado no se reintenta sin pausa."""
    from .reservas import _transaccion

    try:
        with _transaccion() as s:
            # Solo si sigue para tomar (la toma se deshizo): si mientras tanto lo tomó otro despacho, es suyo y no se
            # toca (si no, su resultado no se podría anotar y el mail saldría de nuevo).
            envio = s.scalars(select(Envio).where(Envio.id == envio_id, _para_tomar(momento))
                              .with_for_update()).first()
            if envio is None:
                return "error"
            envio.intentos += 1
            envio.error, envio.tomado = "interno", None
            if envio.intentos >= MAX_INTENTOS:
                envio.estado = "fallido"
            else:
                envio.estado, envio.proximo = "pendiente", momento + _espera(envio.intentos)
            s.commit()
    except Exception as error:  # noqa: BLE001
        registro.warning("Reservas: no se pudo anotar el error del envío %s (%s)", envio_id, type(error).__name__)
    return "error"


# --- El hilo que manda enseguida ---

_despertador = threading.Event()
_hilo: threading.Thread | None = None
_parar = threading.Event()


def despertar() -> None:
    """Pide que se manden los envíos ya. Solo avisa: si el hilo no está andando (en los tests, o fuera de la app), no
    hace nada y los manda la tarea periódica."""
    if _hilo is not None and _hilo.is_alive():
        _despertador.set()


def arrancar() -> None:
    """Lo llama el ciclo de la app al arrancar (si EN_SEGUNDO_PLANO)."""
    global _hilo
    if not EN_SEGUNDO_PLANO or (_hilo is not None and _hilo.is_alive()):
        return
    _parar.clear()
    _hilo = threading.Thread(target=_trabajar, name="reservas-avisos", daemon=True)
    _hilo.start()
    _despertador.set()  # lo que quedó pendiente de antes


def detener() -> None:
    """Lo llama el ciclo de la app al terminar: el hilo termina el envío que está haciendo y sale."""
    global _hilo
    hilo, _hilo = _hilo, None
    if hilo is not None:
        _parar.set()
        _despertador.set()
        hilo.join(timeout=15)


def _trabajar() -> None:
    while not _parar.is_set():
        _despertador.wait()
        _despertador.clear()  # antes de mandar: un aviso que llega mientras tanto vuelve a despertarlo
        while not _parar.is_set():
            try:
                hecho = despachar(esperar=True)
            except Exception as error:  # noqa: BLE001  el hilo sigue; la tarea periódica reintenta
                registro.warning("Reservas: falló el envío de avisos (%s)", type(error).__name__)
                break
            if sum(hecho.values()) < POR_VUELTA:
                break  # no quedaba más para mandar


# --- Para el panel ---


def _ultimas_filas(modelo, negocio_id: str | None) -> list:
    """Las últimas 100 filas de avisos o de envíos, de la más nueva a la más vieja (de un negocio o de todos)."""
    with sesion() as s:
        consulta = select(modelo).order_by(modelo.creado.desc(), modelo.id).limit(100)
        if negocio_id:
            consulta = consulta.where(modelo.negocio_id == negocio_id)
        return s.scalars(consulta).all()


def _local(momento: datetime | None) -> datetime | None:
    return momento.astimezone(ZONA_HORARIA) if momento else None


class AvisoAlNegocio(BaseModel):
    id: str
    creado: datetime = Field(description="En hora de Argentina.")
    negocio_id: str
    tipo: str
    texto: str
    reserva_id: str | None
    mp_payment_id: str | None = Field(description="El número de operación en Mercado Pago, para encontrar el pago.")
    enviado: datetime | None = Field(default=None, description="Cuándo salió por mail, en hora de Argentina. null si "
                                                               "todavía no salió (ver /admin/envios).")


def ultimos(negocio_id: str | None = None) -> list[AvisoAlNegocio]:
    """Los últimos avisos, del más nuevo al más viejo (de un negocio o de todos)."""
    return [AvisoAlNegocio(id=a.id, creado=_local(a.creado), negocio_id=a.negocio_id, tipo=a.tipo,
                           texto=TEXTOS.get(a.tipo, a.tipo), reserva_id=a.reserva_id, mp_payment_id=a.mp_payment_id,
                           enviado=_local(a.enviado))
            for a in _ultimas_filas(Aviso, negocio_id)]


class EnvioDelPanel(BaseModel):
    id: str
    creado: datetime
    tipo: str
    destinatario: str = Field(description="negocio o persona. La dirección no se muestra.")
    canal: str
    negocio_id: str
    reserva_id: str | None
    estado: str = Field(description="pendiente, enviando, enviado, fallido, sin_destino (no hay dirección), caducado "
                                    "(ya no servía) o sin_efecto (la reserva ya no estaba así). Un pendiente con "
                                    "error tope_direccion o tope_del_dia espera a que haya lugar en el tope de mails.")
    intentos: int
    proximo: datetime | None = Field(description="Cuándo se vuelve a intentar, si está pendiente.")
    enviado: datetime | None
    error: str | None = Field(description="Un código fijo (http_422, red, timeout, cuota_diaria…).")
    proveedor_id: str | None = Field(None, description="El id del mail en Resend: con él se busca en su panel (Emails) "
                                                      "si llegó o rebotó.")


class EstadoDeLosAvisos(BaseModel):
    mail_configurado: bool
    faltan_variables: list[str] = Field(description="Las que faltan para mandar mails (solo los nombres).")
    link_en_los_mails: bool = Field(description="false si falta RESERVAS_WEB_URL con https: los mails van sin link, "
                                                "con el número y el código escritos.")
    aviso: str
    envios: list[EnvioDelPanel]


def estado(negocio_id: str | None = None) -> EstadoDeLosAvisos:
    canal = CANALES["mail"]
    faltan = canal.faltan()
    con_link = mensajes.web_url() is not None
    if faltan:
        aviso = ("No se mandan mails: falta configurar " + ", ".join(faltan) + ". Los avisos quedan guardados y salen "
                 "cuando se configure (los de un turno, solo si todavía no empezó).")
    elif not con_link:
        aviso = "Los mails salen, pero sin link: falta RESERVAS_WEB_URL con https (la web de Aparecé)."
    else:
        aviso = "Los mails salen."
    return EstadoDeLosAvisos(
        mail_configurado=not faltan, faltan_variables=faltan, link_en_los_mails=con_link, aviso=aviso,
        envios=[EnvioDelPanel(id=e.id, creado=_local(e.creado), tipo=e.tipo, destinatario=e.destinatario,
                              canal=e.canal, negocio_id=e.negocio_id, reserva_id=e.reserva_id, estado=e.estado,
                              intentos=e.intentos, proximo=_local(e.proximo) if e.estado == "pendiente" else None,
                              enviado=_local(e.enviado), error=e.error, proveedor_id=e.proveedor_id)
                for e in _ultimas_filas(Envio, negocio_id)])

