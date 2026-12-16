"""El canal de mail de los avisos: Resend (https://resend.com), por HTTPS.

Un POST JSON con una sola clave, un plan gratis que no vence (100 mails por día y 3.000 por mes) y un encabezado
Idempotency-Key de verdad: si un intento «falló» por un corte pero el mail salió, el reintento con la misma clave no
lo manda dos veces. Por HTTPS y no por SMTP: Render no deja salir por los puertos de SMTP en el plan gratis.

Los tests nunca llaman a Resend: cambian «transporte» por un httpx.MockTransport (regla 7).
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx

from .ajustes import _texto
from .canales import FallaDeEnvio, Mensaje
from .clientes import _EMAIL

registro = logging.getLogger(__name__)

URL = "https://api.resend.com/emails"
SEGUNDOS = 10
# Lo cambian los tests (httpx.MockTransport). None: la red de verdad.
transporte: httpx.BaseTransport | None = None

PROVEEDORES = ("resend",)
# «reservas@aparece.com.ar» o «Aparecé Reservas <reservas@aparece.com.ar>».
_REMITENTE = re.compile(r"(?:[^<>\"\r\n]{1,80}?\s*<(?P<entre>[^<>\s]+)>|(?P<solo>[^<>\s]+))")
# Lo que devuelve Resend al aceptar un mail (un uuid): se guarda para buscarlo en su panel.
_ID_DEL_PROVEEDOR = re.compile(r"[A-Za-z0-9-]{1,64}")


def remitente_valido(texto: str) -> bool:
    encontrado = _REMITENTE.fullmatch(texto.strip())
    if not encontrado:
        return False
    email = encontrado.group("entre") or encontrado.group("solo")
    return bool(_EMAIL.fullmatch(email)) and ".." not in email


@dataclass(frozen=True)
class AjustesMail:
    """RESERVAS_MAIL_*. La clave no sale en el repr: así no termina en un log."""
    proveedor: str
    clave: str = field(repr=False)
    # «Aparecé Reservas <reservas@aparece.com.ar>», o «onboarding@resend.dev» para probar (solo le llega al dueño de
    # la cuenta de Resend).
    remitente: str

    def faltan(self) -> list[str]:
        """Las variables que faltan para mandar mails (vacío = está todo). Solo los nombres, nunca los valores."""
        faltan = []
        if self.proveedor not in PROVEEDORES:
            faltan.append("RESERVAS_MAIL_PROVEEDOR")
        if not self.clave:
            faltan.append("RESERVAS_MAIL_CLAVE")
        if not remitente_valido(self.remitente):
            # Vacío o mal escrito (sin el «<>» alrededor del email): Resend lo rechazaría con cada mail.
            faltan.append("RESERVAS_MAIL_REMITENTE")
        return faltan


def ajustes_mail() -> AjustesMail:
    return AjustesMail(proveedor=_texto("RESERVAS_MAIL_PROVEEDOR").lower(), clave=_texto("RESERVAS_MAIL_CLAVE"),
                       remitente=_texto("RESERVAS_MAIL_REMITENTE"))


def configurado() -> bool:
    return not ajustes_mail().faltan()


def _nombre_del_error(respuesta: httpx.Response) -> str:
    try:
        datos = respuesta.json()
    except ValueError:
        return ""
    nombre = datos.get("name") if isinstance(datos, dict) else None
    return nombre if isinstance(nombre, str) and nombre.replace("_", "").isalnum() and len(nombre) <= 60 else ""


def mandar(*, para: str, asunto: str, html: str, texto: str, responder_a: str | None = None, clave: str,
           ahora: datetime) -> str | None:
    """Manda un mail con Resend y devuelve el id que le dio Resend (None si no vino uno). Si no sale, FallaDeEnvio con
    un código fijo. «clave» es la de idempotencia (hasta 256 caracteres): el mismo pedido con la misma clave, dentro
    de 24 horas, no se manda dos veces."""
    a = ajustes_mail()
    if a.faltan():
        raise FallaDeEnvio("sin_configurar", reintentar=True)
    cuerpo = {"from": a.remitente, "to": [para], "subject": asunto, "html": html, "text": texto}
    if responder_a:
        cuerpo["reply_to"] = responder_a
    try:
        with httpx.Client(transport=transporte, timeout=SEGUNDOS) as cliente:
            respuesta = cliente.post(URL, json=cuerpo, headers={"Authorization": f"Bearer {a.clave}",
                                                               "Idempotency-Key": clave[:256]})
    except httpx.TimeoutException:
        raise FallaDeEnvio("timeout", reintentar=True) from None
    except httpx.HTTPError:
        raise FallaDeEnvio("red", reintentar=True) from None
    estado = respuesta.status_code
    if 200 <= estado < 300:
        return _id_de(respuesta)
    nombre = _nombre_del_error(respuesta)
    if estado == 409 and nombre == "invalid_idempotent_request":
        # Esa clave ya mandó un mail (con un cuerpo que no era idéntico): ya salió, no se repite.
        return None
    # Lo que Resend no llegó a mirar no gasta intentos: otro pedido con la misma clave en curso, la cuota del día o
    # del mes, o demasiados pedidos por segundo. Resend no encola lo que pasa de la cuota: se prueba más tarde (la
    # hora exacta en que se renueva no está en su documentación pública; el envío caduca igual cuando ya no sirve).
    if estado == 409:
        raise FallaDeEnvio("en_curso", reintentar=True, desde=ahora + timedelta(minutes=1), cuenta=False)
    if estado == 429 and nombre == "daily_quota_exceeded":
        raise FallaDeEnvio("cuota_diaria", reintentar=True, desde=ahora + timedelta(hours=1), cuenta=False)
    if estado == 429 and nombre == "monthly_quota_exceeded":
        raise FallaDeEnvio("cuota_mensual", reintentar=True, desde=ahora + timedelta(hours=12), cuenta=False)
    if estado == 429:
        raise FallaDeEnvio("http_429", reintentar=True, desde=ahora + timedelta(minutes=1), cuenta=False)
    if estado == 422 and nombre == "invalid_from_address":
        # El remitente: es configuración de Aparecé y se arregla. Se reintenta.
        registro.warning("Reservas: Resend rechazó el remitente: revisá RESERVAS_MAIL_REMITENTE")
        raise FallaDeEnvio("remitente", reintentar=True)
    if estado in (401, 403):
        # La clave o el dominio del remitente (o el remitente de prueba de Resend, que solo manda al dueño de la
        # cuenta): es configuración de Aparecé y se arregla. Se reintenta con la espera de siempre.
        registro.warning("Reservas: Resend rechazó la clave o el remitente (%s %s): revisá RESERVAS_MAIL_CLAVE y "
                         "RESERVAS_MAIL_REMITENTE", estado, nombre or "-")
        raise FallaDeEnvio(f"http_{estado}", reintentar=True)
    if estado >= 500:
        raise FallaDeEnvio(f"http_{estado}", reintentar=True)
    # 400, 422 y el resto de los 4xx: el pedido está mal y repetirlo da lo mismo.
    raise FallaDeEnvio(f"http_{estado}", reintentar=False)


def _id_de(respuesta: httpx.Response) -> str | None:
    try:
        datos = respuesta.json()
    except ValueError:
        return None
    valor = datos.get("id") if isinstance(datos, dict) else None
    return valor if isinstance(valor, str) and _ID_DEL_PROVEEDOR.fullmatch(valor) else None


class CanalMail:
    """El canal de mail para avisos.py (ver canales.Canal)."""
    nombre = "mail"

    def configurado(self) -> bool:
        return configurado()

    def faltan(self) -> list[str]:
        return ajustes_mail().faltan()

    def direccion(self, *, negocio_email: str | None, negocio_telefono: str | None, cliente_email: str | None,
                  cliente_telefono: str | None, destinatario: str) -> str | None:
        return (negocio_email if destinatario == "negocio" else cliente_email) or None

    def mandar(self, mensaje: Mensaje, *, para: str, clave: str, ahora: datetime) -> str | None:
        return mandar(para=para, asunto=mensaje.asunto, html=mensaje.html, texto=mensaje.texto,
               responder_a=mensaje.responder_a, clave=clave, ahora=ahora)
