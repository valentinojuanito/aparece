"""El link privado de la agenda del dueño: una llave por negocio que abre su agenda y nada más.

- Con la llave (en el encabezado X-Agenda), el dueño ve /reservar/agenda de SU negocio con el número de cada reserva,
  baja el CSV, marca quién vino, cancela un turno, ocupa y libera horarios, cierra días y cambia su link, solo de su
  negocio. No abre /admin ni otro negocio: para eso
  sigue haciendo falta ADMIN_CLAVE, que no se le da a nadie de afuera.
- La llave es un secreto de 43 caracteres (32 bytes al azar, 256 bits). En la base va solo su huella (sha256 de
  «res_agenda|negocio|llave»), nunca la llave: ni en la base, ni en el log, ni en una respuesta salvo la que la crea.
  Atada al negocio: una llave no sirve para otro aunque alguien copie la huella a otra fila.
- Una sola por negocio. Sacar una nueva pisa la huella y la anterior deja de andar en el próximo pedido; revocar la
  borra y el negocio queda sin link. Desde el panel (ADMIN_CLAVE) se puede las dos cosas; el dueño, con la que anda,
  puede cambiarla por una nueva («Cambiar mi link»).
- En el link va después de «#» (/reservar/agenda/?n=NEGOCIO#k=LLAVE): esa parte no viaja en la dirección, así que no
  queda en los registros de ningún servidor ni sale en el Referer.
"""

import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import sesion
from . import mensajes
from .disponibilidad import ErrorDeConsulta, NoExiste, es_id
from .modelos import Negocio

LARGO = 43
_FORMA = re.compile(r"[A-Za-z0-9_-]{%d}" % LARGO)
_NO_EXISTE = "No existe ese negocio."


class LlaveVencida(ErrorDeConsulta):
    """La llave con la que se pidió el cambio ya no es la que anda."""


class LinkDeLaAgenda(BaseModel):
    negocio_id: str
    llave: str = Field(description="La llave, una sola vez: no se guarda en ningún lado. Va en el link después de #k=.")
    link: str = Field(description="El link para el dueño. Con RESERVAS_WEB_URL, entero; si no, desde /reservar.")
    desde: str = Field(description="Cuándo se sacó, ISO 8601 en UTC.")
    aviso: str


class EstadoDelLink(BaseModel):
    negocio_id: str
    tiene_link: bool
    desde: str | None = Field(description="Cuándo se sacó el link que anda, ISO 8601 en UTC. null si no tiene.")


AVISO = ("Pasale este link solo al dueño del negocio. Abre su agenda: ve sus turnos, marca quién vino, cancela y "
         "ocupa horarios. Si se filtra, sacá uno nuevo: el anterior deja de andar.")


def huella(negocio_id: str, llave: str) -> str:
    return hashlib.sha256(f"res_agenda|{negocio_id}|{llave}".encode()).hexdigest()


def _negocio(s, negocio_id: object) -> Negocio:
    negocio = s.get(Negocio, negocio_id) if es_id(negocio_id) else None
    if negocio is None:
        raise NoExiste(_NO_EXISTE)
    return negocio


def generar(negocio_id: object, *, con_la_llave: str | None = None, ahora: datetime | None = None) -> LinkDeLaAgenda:
    """Una llave nueva para el negocio. La anterior, si había, deja de andar.

    con_la_llave: la que trae el dueño que la cambia. Se vuelve a mirar con la fila tomada: si dos la cambian a la vez
    (el dueño y quien se la copió), la vieja sirve una sola vez. LlaveVencida si ya no es la que anda."""
    momento = ahora or datetime.now(UTC)
    llave = secrets.token_urlsafe(32)
    with sesion() as s:
        negocio = _negocio(s, negocio_id)
        if con_la_llave is not None:
            actual = s.scalar(select(Negocio.agenda_huella).where(Negocio.id == negocio.id)
                              .with_for_update(key_share=True))
            if not actual or not hmac.compare_digest(actual, huella(negocio.id, con_la_llave)):
                raise LlaveVencida("Ese link de la agenda ya no anda.")
        negocio.agenda_huella = huella(negocio.id, llave)
        negocio.agenda_desde = momento
        s.commit()
        nid = negocio.id
    camino = f"/reservar/agenda/?n={nid}#k={llave}"
    web = mensajes.web_url()
    return LinkDeLaAgenda(negocio_id=nid, llave=llave, link=f"{web}{camino}" if web else camino,
                          desde=momento.isoformat(), aviso=AVISO)


def revocar(negocio_id: object) -> EstadoDelLink:
    """Borra la llave del negocio: el link deja de andar y no queda ninguno."""
    with sesion() as s:
        negocio = _negocio(s, negocio_id)
        negocio.agenda_huella = None
        negocio.agenda_desde = None
        s.commit()
        return EstadoDelLink(negocio_id=negocio.id, tiene_link=False, desde=None)


def estado(negocio_id: object) -> EstadoDelLink:
    with sesion() as s:
        negocio = _negocio(s, negocio_id)
        return EstadoDelLink(negocio_id=negocio.id, tiene_link=negocio.agenda_huella is not None,
                             desde=negocio.agenda_desde.isoformat() if negocio.agenda_desde else None)


def vale(negocio_id: object, llave: object) -> bool:
    """¿La llave abre la agenda de este negocio? Lo que no tiene la forma de una llave no se le pregunta a la base."""
    if not es_id(negocio_id) or not isinstance(llave, str) or not _FORMA.fullmatch(llave):
        return False
    with sesion() as s:
        guardada = s.scalar(select(Negocio.agenda_huella).where(Negocio.id == negocio_id))
    if not guardada:
        return False
    return hmac.compare_digest(guardada, huella(negocio_id, llave))
