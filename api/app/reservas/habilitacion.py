"""Lo que tiene que estar antes de poner RESERVAS_SOLO_DEMO=0 y que un negocio real cobre su primera seña.

Es una lista para mirar: no cambia nada, no abre el interruptor y nadie la consulta para cobrar. Sale en
/api/reservas/salud, que es público: solo la marca y un texto fijo, nunca un valor de una variable, un nombre de negocio
ni una cuenta. scripts/chequeo_render.py la completa con lo que se mira a mano (el plan de Render y el respaldo) y dice
si se puede habilitar.
"""

from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import exists, func, inspect, select

from ..db import sesion
from . import avisos, catalogo, direccion, mail
from .ajustes import ajustes_mp
from .modelos import EventoMP, Negocio, Politica, Reserva, Servicio

Marca = Literal["✔", "✘", "a confirmar"]


class Punto(BaseModel):
    clave: str = Field(description="webhook, remitente, dominio, dominio_aparece, plan_render, respaldo_reciente, "
                                   "respaldo_restaurado, politica o demo_simulado.")
    marca: Marca = Field(description="«a confirmar»: no se puede saber desde el servidor, o falta verlo andar.")
    texto: str
    apura: bool = Field(default=False, description="true si es un ✘ que ya le toca a un negocio real activo: el chequeo "
                                                   "termina mal aunque RESERVAS_SOLO_DEMO siga cerrado.")


def _punto(clave: str, marca: Marca, texto: str, apura: bool = False) -> Punto:
    return Punto(clave=clave, marca=marca, texto=texto, apura=apura)


def _mirar_la_base() -> tuple[bool, bool, bool, bool] | None:
    """(¿llegó algún aviso con la firma buena?, ¿hay negocios reales activos, contando los de prueba de Aparecé?, ¿y sin
    contarlos?, ¿hay un demo que cobra de verdad?), o None si la base no responde."""
    try:
        with sesion() as s:
            aviso = s.scalar(select(EventoMP.id).limit(1)) is not None  # solo se guardan los de firma válida
            reales = s.scalar(select(Negocio.id).where(Negocio.demo.is_(False), Negocio.activo.is_(True)).limit(1))
            clientes = s.scalar(select(Negocio.id).where(
                Negocio.demo.is_(False), Negocio.prueba.is_(False), Negocio.activo.is_(True)).limit(1))
            demos = s.scalars(select(Negocio).where(Negocio.demo.is_(True))).all()
            cobra = ajustes_mp().demo_cobra and any(
                catalogo.mp_conectado(d) and catalogo.cobra_con_demo_cobra(d) for d in demos)
            return aviso, reales is not None, clientes is not None, cobra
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


def _dominio(hay_reales: bool | None) -> Punto:
    url = direccion.web_url()
    if direccion.es_de_prueba(url):
        que = "Falta la dirección pública de la web" if not url else "La dirección pública de la web es de prueba"
        return _punto("dominio", "✘", f"{que} (RESERVAS_WEB_URL): hace falta el dominio propio antes de imprimir un QR"
                      + (", y ya hay negocios reales activos." if hay_reales else "."))
    return _punto("dominio", "✔", "La dirección pública de la web es de un dominio propio.")


def _dominio_aparece(hay_clientes: bool | None) -> Punto:
    """Lo que ve el dueño (su link, su agenda, los mails) tiene que decir aparece.com.ar. Los negocios de prueba de Aparecé
    no apuran: los ve solo Aparecé."""
    if direccion.es_de_aparece(direccion.web_url()):
        return _punto("dominio_aparece", "✔", f"La dirección pública de la web es de {direccion.DOMINIO}.")
    return _punto("dominio_aparece", "✘", f"La dirección pública de la web no es de {direccion.DOMINIO} "
                                          f"({direccion.VARIABLE})"
                  + (", y ya hay un negocio real activo que ve la otra: seguí «Pasar a aparece.com.ar» de deploy.md."
                     if hay_clientes else ": seguí «Pasar a aparece.com.ar» de deploy.md."), apura=bool(hay_clientes))


def _politica() -> Punto:
    """Lo lee de la base de verdad: que cada reserva pueda guardar la política que la persona tuvo delante (las columnas
    están en res_reservas, no solo en el código) y que ningún negocio real activo que pide seña esté sin política
    cargada: a esa persona, antes de pagar, se le diría «el negocio todavía no cargó su política». Los de demostración
    y los de prueba de Aparecé no cuentan. Que la web y las tools la muestren lo mira scripts/chequeo_render.py desde
    afuera."""
    try:
        with sesion() as s:
            base = inspect(s.connection())
            guarda = base.has_table(Politica.__tablename__) and {"politica_version", "politica_texto"} <= {
                columna["name"] for columna in base.get_columns(Reserva.__tablename__)}
            sin_cargar = guarda and s.scalar(
                select(func.count()).select_from(Negocio).where(
                    Negocio.demo.is_(False), Negocio.prueba.is_(False), Negocio.activo.is_(True),
                    exists().where(Servicio.negocio_id == Negocio.id, Servicio.activo.is_(True), Servicio.sena > 0),
                    ~exists().where(Politica.negocio_id == Negocio.id)))
    except Exception:  # noqa: BLE001  como en salud: si la base no anda, se dice y nada más
        return _punto("politica", "a confirmar", "La base no responde: no se sabe si las reservas guardan la política "
                                                 "de cancelación que vio la persona.")
    if not guarda:
        return _punto("politica", "✘", "La base todavía no guarda en cada reserva la política de cancelación que vio la "
                                       "persona: falta que corra la migración (se corre sola al arrancar la API).")
    if sin_cargar:
        cuantos = "Hay 1 negocio real activo que pide seña y no cargó" if sin_cargar == 1 else \
            f"Hay {sin_cargar} negocios reales activos que piden seña y no cargaron"
        return _punto("politica", "✘", f"{cuantos} su política de cancelación: cargala en el panel (alta de negocios, "
                                       "«Ficha y política»).")
    return _punto("politica", "✔", "Cada reserva guarda la política de cancelación que la persona vio antes de pagar, y "
                                   "ningún negocio real que pide seña está sin política cargada.")


def _demo(cobra: bool) -> Punto:
    if cobra:
        return _punto("demo_simulado", "✘", "¡OJO! EL DEMO COBRA SEÑAS DE VERDAD: quien llega desde un video paga plata "
                                            "real. Poné RESERVAS_DEMO_COBRA=0 o desconectá su Mercado Pago.")
    return _punto("demo_simulado", "✔", "Ningún demo cobra: sus señas son simuladas.")


def puntos() -> list[Punto]:
    mirado = _mirar_la_base()
    aviso, reales, clientes, demo_cobra = mirado if mirado else (None, None, None, False)
    demo = _demo(demo_cobra) if mirado else _punto("demo_simulado", "a confirmar", "La base no responde: no se sabe si "
                                                                                    "algún demo cobra de verdad.")
    return [
        _webhook(aviso), _remitente(reales), _dominio(reales), _dominio_aparece(clientes),
        _punto("plan_render", "a confirmar", "El plan de Render: con el gratis la API se duerme y los avisos de pago "
                                             "llegan tarde. Miralo en Render."),
        _punto("respaldo_reciente", "a confirmar", "Un respaldo de la base de menos de 7 días (scripts/respaldo.py)."),
        _punto("respaldo_restaurado", "a confirmar", "Haber restaurado un respaldo alguna vez en una base aparte."),
        _politica(), demo,
    ]
