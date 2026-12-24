"""«Dejar la demo como nueva»: entre una charla y otra, saca lo que se probó en un negocio de demostración.

Borra sus reservas de prueba, su lista de espera, los horarios que se ocuparon a mano, los días cerrados y los feriados
abiertos, deja la turnera como la de la semilla (la semana de siempre, sin días sueltos ni historial de cambios) y repone
los turnos tomados de la semilla que falten. No toca nada más: ni los servicios, ni la ficha, ni el link privado, ni los
contadores.

- Es la única parte del módulo que borra reservas. Se puede porque en un demo son inventadas; un negocio real o de prueba
  recibe NoEsDemo (403), aunque se llame a la función directo.
- Con la fila del negocio tomada (FOR NO KEY UPDATE): los cierres, las ediciones y otro reinicio esperan. Una reserva
  nueva o una que se confirma o se cancela en ese instante no: esas toman primero la reserva y después el negocio, y con
  FOR UPDATE se trabarían entre sí. Una que entra justo mientras se limpia puede quedar.
- Una reserva con un pago de Mercado Pago (RESERVAS_DEMO_COBRA=1) no se borra: es plata de verdad, y su aviso puede
  llegar después. Tampoco una que esté anotada en una agenda externa. Se dice cuántas quedaron.

Solo la llama la ruta de la agenda, con la llave del dueño; nunca una tool.
"""

import logging
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import delete, or_, select, update

from . import disponibilidad, semilla
from .disponibilidad import ErrorDeConsulta, NoExiste, es_id
from .modelos import (
    Acceso, Aviso, Bloque, Bloqueo, CodigoDeEspera, Envio, Espera, Excepcion, FeriadoAbierto, LinkDeCambio, Negocio,
    Pago, Reserva,
)
from .reservas import _transaccion

registro = logging.getLogger(__name__)


class NoEsDemo(ErrorDeConsulta):
    """El negocio no es de demostración: acá no se borra nada."""


class DemoNueva(BaseModel):
    ok: bool = True
    reservas: int  # las que se borraron
    quedan: int  # con un pago de verdad o en una agenda externa: no se borran


def dejar_como_nueva(negocio_id: object, *, ahora: datetime | None = None) -> DemoNueva:
    """Errores: NoExiste y NoEsDemo. Repetirla no cambia nada."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion() as s:
        negocio = s.scalars(select(Negocio).where(Negocio.id == negocio_id).with_for_update(key_share=True)).first() \
            if es_id(negocio_id) else None
        if negocio is None:
            raise NoExiste("No existe ese negocio.")
        if not negocio.demo or negocio.prueba:
            raise NoEsDemo("Esto es solo para los negocios de demostración.")
        nid = negocio.id
        borradas, quedan = _borrar_reservas(s, nid)
        esperas = select(Espera.id).where(Espera.negocio_id == nid)
        s.execute(delete(CodigoDeEspera).where(CodigoDeEspera.espera_id.in_(esperas)))
        s.execute(delete(Envio).where(Envio.negocio_id == nid, Envio.espera_id.in_(esperas)))
        s.execute(delete(Espera).where(Espera.negocio_id == nid))
        s.execute(delete(LinkDeCambio).where(LinkDeCambio.negocio_id == nid))  # también los de reservas que quedan
        a_mano = [b for b in s.scalars(select(Bloqueo.id).where(Bloqueo.negocio_id == nid))
                  if not semilla.es_tomado(nid, b)]
        s.execute(delete(Bloque).where(Bloque.bloqueo_id.in_(a_mano)))
        s.execute(delete(Bloqueo).where(Bloqueo.id.in_(a_mano)))
        s.execute(delete(Excepcion).where(Excepcion.negocio_id == nid))
        s.execute(delete(FeriadoAbierto).where(FeriadoAbierto.negocio_id == nid))
        semilla.reponer_turnera(s, negocio)
        s.commit()
    try:
        semilla.ocupar_demos(ahora=momento, reponer=nid)
    except Exception as error:  # noqa: BLE001  lo de la charla ya se borró: la tarea diaria o el próximo toque reponen
        registro.warning("Reservas: no se pudieron reponer los turnos tomados del demo (%s)", type(error).__name__)
    return DemoNueva(reservas=borradas, quedan=quedan)


def _borrar_reservas(s, nid: str) -> tuple[int, int]:
    """(borradas, las que quedan). Primero se toman las filas y después se mira cuáles tienen un pago: uno que se esté
    anotando a la vez ya está a la vista."""
    todas = set(s.scalars(select(Reserva.id).where(Reserva.negocio_id == nid).order_by(Reserva.id).with_for_update()))
    quedan = set(s.scalars(select(Pago.reserva_id).where(Pago.negocio_id == nid))) & todas
    quedan |= set(s.scalars(select(Reserva.id).where(Reserva.negocio_id == nid, or_(
        Reserva.id_externo_agenda.is_not(None), Reserva.agenda_en_uso.is_not(None)))))
    ids = sorted(todas - quedan)
    for desde in range(0, len(ids), 500):  # de a partes: SQLite tiene un tope de parámetros por consulta
        tanda = ids[desde:desde + 500]
        avisos = select(Aviso.id).where(Aviso.reserva_id.in_(tanda))
        s.execute(delete(Envio).where(or_(Envio.reserva_id.in_(tanda), Envio.aviso_id.in_(avisos))))
        s.execute(delete(Aviso).where(Aviso.reserva_id.in_(tanda)))
        s.execute(delete(Acceso).where(Acceso.reserva_id.in_(tanda)))
        s.execute(delete(LinkDeCambio).where(LinkDeCambio.reserva_id.in_(tanda)))
        s.execute(delete(Bloque).where(Bloque.reserva_id.in_(tanda)))
        s.execute(update(Reserva).where(Reserva.reprograma_de.in_(tanda)).values(reprograma_de=None)
                  .execution_options(synchronize_session=False))
        s.execute(update(Reserva).where(Reserva.reemplazada_por.in_(tanda)).values(reemplazada_por=None)
                  .execution_options(synchronize_session=False))
        s.execute(delete(Reserva).where(Reserva.id.in_(tanda)))
    return len(ids), len(todas) - len(ids)
