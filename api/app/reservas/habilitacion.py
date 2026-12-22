"""Lo que tiene que estar antes de poner RESERVAS_SOLO_DEMO=0 y que un negocio real cobre su primera seña.

Es una lista para mirar: no cambia nada, no abre el interruptor y nadie la consulta para cobrar. Sale en
/api/reservas/salud, que es público: solo la marca y un texto fijo, nunca un valor de una variable, un nombre de negocio
ni una cuenta. scripts/chequeo_render.py la completa con lo que se mira a mano (el plan de Render y el respaldo) y dice
si se puede habilitar.
"""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import sesion
from . import avisos, catalogo, mail, mensajes
from .ajustes import ajustes_mp
from .modelos import EventoMP, Negocio, Reserva

Marca = Literal["✔", "✘", "a confirmar"]


class Punto(BaseModel):
    clave: str = Field(description="webhook, remitente, dominio, plan_render, respaldo_reciente, respaldo_restaurado, "
                                   "politica o demo_simulado.")
    marca: Marca = Field(description="«a confirmar»: no se puede saber desde el servidor, o falta verlo andar.")
    texto: str


def _punto(clave: str, marca: Marca, texto: str) -> Punto:
    return Punto(clave=clave, marca=marca, texto=texto)


def _mirar_la_base() -> tuple[bool, bool, bool] | None:
    """(¿llegó algún aviso con la firma buena?, ¿hay negocios reales activos?, ¿hay un demo que cobra de verdad?), o None
    si la base no responde."""
    try:
        with sesion() as s:
            aviso = s.scalar(select(EventoMP.id).limit(1)) is not None  # solo se guardan los de firma válida
            reales = s.scalar(select(Negocio.id).where(Negocio.demo.is_(False), Negocio.activo.is_(True)).limit(1))
            demos = s.scalars(select(Negocio).where(Negocio.demo.is_(True))).all()
            cobra = ajustes_mp().demo_cobra and any(
                catalogo.mp_conectado(d) and catalogo.cobra_con_demo_cobra(d) for d in demos)
            return aviso, reales is not None, cobra
    except Exception:  # noqa: BLE001  como en salud: si la base no anda, se dice y nada más
        return None


def _webhook(llego_un_aviso: bool | None) -> Punto:
    if not ajustes_mp().webhook_secret:
        return _punto("webhook", "✘", "Falta el secreto del webhook de Mercado Pago (MP_RESERVAS_WEBHOOK_SECRET): los "
                                      "avisos de pago no se pueden validar.")
    if not llego_un_aviso:
        return _punto("webhook", "a confirmar", "El secreto del webhook está cargado, pero todavía no llegó ningún aviso "
                                                "con la firma buena: mandá una prueba desde el panel de Mercado Pago.")
    return _punto("webhook", "✔", "El secreto del webhook está cargado y ya llegó un aviso con la firma buena.")


def _remitente(hay_reales: bool | None) -> Punto:
    if not mail.configurado():
        return _punto("remitente", "✘", "Los mails no están configurados: ni el negocio ni la persona reciben nada.")
    if avisos.remitente_de_prueba():
        return _punto("remitente", "✘", "Se manda con el remitente de prueba de Resend (RESERVAS_MAIL_REMITENTE): los "
                                        "mails no les llegan a las personas"
                      + (", y ya hay negocios reales activos." if hay_reales else "."))
    return _punto("remitente", "✔", "Los mails salen con un remitente propio.")


def es_de_prueba(url: str | None) -> bool:
    """¿Es una dirección que no se puede imprimir en un QR? Sin https, de esta máquina o de onrender.com."""
    partes = urlsplit(url or "")
    host = partes.hostname or ""
    return partes.scheme != "https" or "." not in host or host == "onrender.com" or host.endswith(".onrender.com")


def _dominio(hay_reales: bool | None) -> Punto:
    url = mensajes.web_url()
    if es_de_prueba(url):
        que = "Falta la dirección pública de la web" if not url else "La dirección pública de la web es de prueba"
        return _punto("dominio", "✘", f"{que} (RESERVAS_WEB_URL): hace falta el dominio propio antes de imprimir un QR"
                      + (", y ya hay negocios reales activos." if hay_reales else "."))
    return _punto("dominio", "✔", "La dirección pública de la web es de un dominio propio.")


def _politica() -> Punto:
    # Mejora 1 (ficha de confianza): guarda en la reserva qué versión de la política vio la persona antes de pagar.
    if any("politica" in columna.name for columna in Reserva.__table__.columns):
        return _punto("politica", "✔", "La política de cancelación se ve antes de pagar.")
    return _punto("politica", "✘", "Falta la mejora 1: que la política de cancelación se vea antes de pagar.")


def _demo(cobra: bool) -> Punto:
    if cobra:
        return _punto("demo_simulado", "✘", "¡OJO! EL DEMO COBRA SEÑAS DE VERDAD: quien llega desde un video paga plata "
                                            "real. Poné RESERVAS_DEMO_COBRA=0 o desconectá su Mercado Pago.")
    return _punto("demo_simulado", "✔", "Ningún demo cobra: sus señas son simuladas.")


def puntos() -> list[Punto]:
    mirado = _mirar_la_base()
    aviso, reales, demo_cobra = mirado if mirado else (None, None, False)
    demo = _demo(demo_cobra) if mirado else _punto("demo_simulado", "a confirmar", "La base no responde: no se sabe si "
                                                                                    "algún demo cobra de verdad.")
    return [
        _webhook(aviso), _remitente(reales), _dominio(reales),
        _punto("plan_render", "a confirmar", "El plan de Render: con el gratis la API se duerme y los avisos de pago "
                                             "llegan tarde. Miralo en Render."),
        _punto("respaldo_reciente", "a confirmar", "Un respaldo de la base de menos de 7 días (scripts/respaldo.py)."),
        _punto("respaldo_restaurado", "a confirmar", "Haber restaurado un respaldo alguna vez en una base aparte."),
        _politica(), demo,
    ]
