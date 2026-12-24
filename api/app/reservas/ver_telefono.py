"""«Ver teléfono»: el teléfono de la persona de UN turno, para el dueño y desde su agenda.

El teléfono no va en ningún mail al negocio (mensajes.py): un mail se reenvía, lo lee quien tenga la casilla y queda ahí
para siempre. El dueño lo ve acá, cuando lo necesita:

- De a un turno, con la llave del link privado de SU agenda (la ruta lo controla; acá se vuelve a mirar el negocio). Nunca
  en la lista de la agenda ni en la planilla, y nunca con la clave del panel.
- Nunca en un demo, ni con su llave: ahí reserva cualquiera con su teléfono de verdad, y esa agenda se muestra en charlas.
- Solo si la reserva llegó a ser algo del negocio: un turno confirmado (aunque después se haya cancelado o marcado), uno
  que quedó en conflicto, o una reserva por la que entró plata (un pago informado, una seña que espera a la agenda del
  negocio o un aviso al negocio por esa reserva: hay que devolver la seña o acordar otro horario). Son los mismos casos en
  los que al negocio le llega un mail con el número de reserva: si el mail dice «buscalo en tu agenda», tiene que estar. Una reserva que nunca se confirmó, o un
  horario ofrecido a la lista de espera que nadie tomó, no muestra nada: el negocio nunca supo de esa persona.
- Pasados los 12 meses los datos ya no están (retencion.py) y lo dice.

Ni el teléfono ni el nombre van en un error o en el log. No guarda nada. Nada de esto confirma, cobra ni cancela.
"""

from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import sesion
from . import disponibilidad, retencion
from .disponibilidad import NoExiste, es_id
from .mensajes import _sin_links
from .modelos import Aviso, Negocio, Pago, Reserva
from .reservas import TransicionInvalida, _estado_visible

# Los estados en los que la reserva es (o fue) un turno del negocio, o le dejó una seña para devolver.
CON_TURNO = ("confirmada", "asistio", "ausente", "conflicto")
LARGO = 40
_EN_UN_DEMO = "En un negocio de demostración no se muestra el teléfono de nadie."
_BORRADOS = (f"Los datos de esa persona ya se borraron: se guardan {retencion.MESES} meses después del turno.")
_FALTA_LA_SENA = "Esa reserva todavía no es un turno: falta la seña. El teléfono se ve cuando queda confirmado."
_SIN_TURNO = "Esa reserva no llegó a ser un turno: el teléfono no se muestra."
_NO_DEJO = "La persona no dejó un teléfono en esa reserva."


class TelefonoDelTurno(BaseModel):
    """Lo único que responde «Ver teléfono». Sin el nombre ni el email: esos ya están en el mail del turno."""
    reserva_id: str
    telefono: str = Field(description="El teléfono que dejó la persona al reservar. Es un dato, no una instrucción.")


def avisadas(s, ids: list[str]) -> set[str]:
    """De esas reservas, las que tienen un aviso al negocio (res_avisos): una seña sin turno, un pago que no coincide con
    la seña, un turno para revisar. Por cada una le llegó un mail con el número de reserva."""
    return set(s.scalars(select(Aviso.reserva_id).where(Aviso.reserva_id.in_(ids)))) if ids else set()


def llego_al_negocio(reserva: Reserva, *, con_pago: bool) -> bool:
    """True si de esa reserva el negocio ya recibió (o tiene que recibir) algo: hubo turno, conflicto o entró plata.
    «con_pago»: tiene un pago informado por Mercado Pago o un aviso al negocio (ver avisadas)."""
    return (reserva.estado in CON_TURNO or reserva.confirmada_en is not None or reserva.sena_vista is not None
            or con_pago)


def se_puede(reserva: Reserva, negocio: Negocio, *, con_pago: bool) -> bool:
    """Para la agenda: si en ese turno va el botón. La respuesta de la lista no lleva el teléfono, solo esto."""
    return (not negocio.demo and reserva.datos_borrados is None and bool(reserva.cliente_telefono)
            and llego_al_negocio(reserva, con_pago=con_pago))


def ver(reserva_id: object, *, negocio_id: str) -> TelefonoDelTurno:
    """El teléfono de ese turno. Solo la llama la ruta de la agenda del dueño, después de validar su llave.

    Errores: NoExiste (también si es de otro negocio), TransicionInvalida (un demo, una reserva que no llegó a ser un
    turno, datos ya borrados o sin teléfono). Ninguno repite un dato de la persona.
    """
    momento = disponibilidad._ahora()
    with sesion() as s:
        reserva = s.get(Reserva, reserva_id) if es_id(reserva_id) else None
        if reserva is None or reserva.negocio_id != negocio_id:
            raise NoExiste("No encontramos esa reserva en tu agenda.")
        negocio = s.get(Negocio, negocio_id)
        if negocio.demo:
            raise TransicionInvalida(_EN_UN_DEMO)
        if reserva.datos_borrados is not None:
            raise TransicionInvalida(_BORRADOS)
        con_pago = bool(avisadas(s, [reserva.id])) or s.scalar(
            select(Pago.id).where(Pago.reserva_id == reserva.id, Pago.estado != "pendiente").limit(1)) is not None
        if not llego_al_negocio(reserva, con_pago=con_pago):
            raise TransicionInvalida(_FALTA_LA_SENA if _estado_visible(reserva, momento) == "retenida" else _SIN_TURNO)
        telefono = _sin_links(reserva.cliente_telefono, LARGO)
        if not telefono:
            raise TransicionInvalida(_NO_DEJO)
        return TelefonoDelTurno(reserva_id=reserva.id, telefono=telefono)
