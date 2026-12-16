"""Lo que tiene que cumplir un canal de avisos (mail hoy; WhatsApp cuando Meta apruebe).

avisos.py arma el mensaje y elige la dirección; el canal solo lo manda. Para sumar WhatsApp alcanza con escribir su
canal (por ejemplo whatsapp.py, con su plantilla aprobada) y anotarlo en avisos.CANALES: reservas.py no cambia, porque
solo le dice a avisos qué pasó («la reserva quedó confirmada»), nunca por dónde avisarlo.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class Mensaje:
    """Un aviso listo para mandar. «datos» lleva los mismos campos sueltos (negocio, servicio, día, hora, seña, link):
    un canal que no manda texto libre, como WhatsApp con sus plantillas, arma su mensaje con ellos."""
    asunto: str
    html: str
    texto: str
    datos: dict[str, str] = field(default_factory=dict)
    # Adonde va la respuesta, si la persona contesta (el mail del negocio). None: a nadie.
    responder_a: str | None = None


class FallaDeEnvio(Exception):
    """El aviso no salió. «codigo» es fijo (http_422, red, timeout, cuota_diaria…): nunca el texto del proveedor, que
    puede repetir la dirección. «reintentar» dice si tiene sentido probar de nuevo; «desde», desde cuándo.
    «cuenta»: False si el proveedor no lo miró (sin cuota, demasiados pedidos por segundo): no gasta un intento."""

    def __init__(self, codigo: str, *, reintentar: bool, desde: datetime | None = None, cuenta: bool = True) -> None:
        super().__init__(codigo)
        self.codigo, self.reintentar, self.desde, self.cuenta = codigo, reintentar, desde, cuenta


class Canal(Protocol):
    nombre: str

    def configurado(self) -> bool:
        """¿Están las variables para mandar? Si no, los avisos de este canal quedan guardados sin mandar."""

    def faltan(self) -> list[str]:
        """Los nombres de las variables que faltan (nunca sus valores)."""

    def direccion(self, *, negocio_email: str | None, negocio_telefono: str | None, cliente_email: str | None,
                  cliente_telefono: str | None, destinatario: str) -> str | None:
        """Adonde va, según el canal (un mail o un teléfono). None si no hay."""

    def mandar(self, mensaje: Mensaje, *, para: str, clave: str, ahora: datetime) -> str | None:
        """Lo manda o levanta FallaDeEnvio. «clave» es la de idempotencia: el mismo pedido con la misma clave no sale
        dos veces. Devuelve el id que le dio el proveedor (para buscarlo en su panel), si dio uno."""
