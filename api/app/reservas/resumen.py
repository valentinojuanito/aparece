"""El resumen semanal para el dueño: qué dice, a qué hora toca y cómo se deja de recibir. Lo manda avisos.py.

- Apagado salvo con RESERVAS_RESUMEN_SEMANAL=1. Toca los lunes desde las 9 (Argentina) y cuenta la semana anterior, de
  lunes a domingo.
- Solo números del negocio: ni nombres, ni teléfonos, ni turnos. Los números se leen al mandar, no se guardan.
- «Reservas» son las que se confirmaron, por el día en que se hicieron, aunque después se hayan cancelado: una retenida
  que venció sin pagar no fue una reserva.
- La llave del link para darse de baja (Negocio.resumen_llave) se guarda tal cual porque cada mail la vuelve a llevar.
  Solo sirve para prender y apagar este mail: no abre la agenda ni muestra nada.

Nada de esto confirma, cobra ni cancela.
"""

import secrets
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from ..db import sesion
from . import faltas
from .ajustes import _texto
from .disponibilidad import NoExiste, es_id
from .modelos import ZONA_HORARIA, Negocio, Pago, Reserva

HORA = 9
# Una reserva por MCP de un cliente que no se reconoce queda como «otro»: también es un agente.
CANALES_DE_IA = ("claude", "chatgpt", "gemini", "otro")
_LINK_QUE_NO_ES = "Ese link no anda. Si querés dejar de recibir el resumen, escribile a Aparecé."


def encendido() -> bool:
    return _texto("RESERVAS_RESUMEN_SEMANAL") == "1"


def semana_que_toca(momento: datetime) -> date | None:
    """El lunes de la semana para contar, si ahora es lunes y ya son las 9. Si no, None."""
    local = momento.astimezone(ZONA_HORARIA)
    if local.weekday() != 0 or local.hour < HORA:
        return None
    return local.date() - timedelta(days=7)


@dataclass(frozen=True)
class Resumen:
    desde: date
    hasta: date
    por_ia: int
    por_link: int
    por_qr: int
    por_google: int
    fuera_del_mostrador: int
    senas: int
    senas_pesos: int
    asistio: int
    ausente: int
    recordatorios: int

    @property
    def reservas(self) -> int:
        return self.por_ia + self.por_link + self.por_qr + self.por_google

    @property
    def faltas(self) -> float | None:
        """null con menos de faltas.MINIMO_MARCADOS turnos marcados en la semana."""
        return faltas.porcentaje(self.asistio, self.ausente)

    @property
    def vacio(self) -> bool:
        return not self.reservas and not self.senas and not self.recordatorios and self.faltas is None


def _inicio(dia: date) -> datetime:
    return datetime.combine(dia, time(0), ZONA_HORARIA)


def de_la_semana(s, negocio: Negocio, lunes: date) -> Resumen:
    """Los números de esa semana, con la sesión de quien llama."""
    desde, hasta = _inicio(lunes), _inicio(lunes + timedelta(days=7))
    n = dict.fromkeys(("ia", "link", "qr", "google", "fuera"), 0)
    for origen, via, creado in s.execute(select(Reserva.origen, Reserva.via, Reserva.creado).where(
            Reserva.negocio_id == negocio.id, Reserva.creado >= desde, Reserva.creado < hasta,
            Reserva.confirmada_en.is_not(None), Reserva.reemplazada_por.is_(None))):  # sin las que se reprogramaron
        n["ia" if origen in CANALES_DE_IA else via if via in ("qr", "google") else "link"] += 1
        local = creado.astimezone(ZONA_HORARIA)
        abierto = (str(local.weekday()) in negocio.mostrador_dias
                   and negocio.mostrador_desde <= local.hour * 60 + local.minute < negocio.mostrador_hasta)
        n["fuera"] += not abierto
    senas, senas_pesos = s.execute(select(func.count(Pago.id), func.coalesce(func.sum(Pago.monto), 0)).where(
        Pago.negocio_id == negocio.id, Pago.estado == "aprobado", Pago.pagado >= desde, Pago.pagado < hasta)).one()
    marcados = dict(s.execute(select(Reserva.estado, func.count()).where(
        Reserva.negocio_id == negocio.id, Reserva.inicio >= desde, Reserva.inicio < hasta,
        Reserva.estado.in_(("asistio", "ausente"))).group_by(Reserva.estado)).all())
    recordatorios = s.scalar(select(func.count(Reserva.id)).where(
        Reserva.negocio_id == negocio.id, Reserva.recordatorio_abierto >= desde, Reserva.recordatorio_abierto < hasta))
    return Resumen(desde=lunes, hasta=lunes + timedelta(days=6), por_ia=n["ia"], por_link=n["link"], por_qr=n["qr"],
                   por_google=n["google"], fuera_del_mostrador=n["fuera"], senas=senas, senas_pesos=int(senas_pesos),
                   asistio=marcados.get("asistio", 0), ausente=marcados.get("ausente", 0),
                   recordatorios=recordatorios)


# --- La baja ---


class Suscripcion(BaseModel):
    recibir: bool = Field(description="false: no le llega más. true: le vuelve a llegar.")


def poner_llave(s, negocio_id: str) -> None:
    """Una llave para el link de baja, si el negocio todavía no tiene. No cambia nunca: los mails viejos la llevan."""
    s.execute(update(Negocio).where(Negocio.id == negocio_id, Negocio.resumen_llave.is_(None))
              .values(resumen_llave=secrets.token_urlsafe(24)).execution_options(synchronize_session=False))


def cambiar(negocio_id: object, llave: object, recibir: bool, *, ahora: datetime) -> Suscripcion:
    """Deja de mandar el resumen, o vuelve a mandarlo, con la llave que lleva cada mail. NoExiste, siempre con el mismo
    texto, si la llave no es la de ese negocio (exista o no)."""
    with sesion() as s:
        negocio = s.get(Negocio, negocio_id) if es_id(negocio_id) else None
        if negocio is None or not negocio.resumen_llave or not isinstance(llave, str) or not secrets.compare_digest(
                negocio.resumen_llave.encode(), llave.encode("utf-8", "surrogatepass")):
            raise NoExiste(_LINK_QUE_NO_ES)
        if recibir:
            negocio.resumen_baja = None
        elif negocio.resumen_baja is None:
            negocio.resumen_baja = ahora
        s.commit()
    return Suscripcion(recibir=recibir)
