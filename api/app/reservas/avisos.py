"""Avisos al negocio: lo que tiene que saber o hacer (devolver un pago, volver a conectar Mercado Pago).

Hoy se guardan en res_avisos y se ven en el panel (GET /api/reservas/admin/avisos); el mail va con el día de los
avisos y WhatsApp cuando Meta apruebe. En la base va solo el tipo y los ids: el texto sale del tipo al mostrarlo, así
nunca se guarda un dato del cliente ni un texto de afuera. Aparecé no devuelve plata: el aviso le dice al negocio
qué pago devolver desde SU Mercado Pago.
"""

import logging
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import sesion
from .modelos import ZONA_HORARIA, Aviso

registro = logging.getLogger(__name__)

TEXTOS = {
    "mp_conectado": "Se conectó una cuenta de Mercado Pago al negocio: desde ahora las señas se cobran en esa cuenta.",
    "mp_sin_cobro": "Mercado Pago no renovó el permiso de cobro: el negocio dejó de tomar reservas con seña hasta que "
                    "vuelva a conectar su cuenta.",
    "mp_reconectar": "Mercado Pago no dejó renovar el permiso de cobro: el negocio tiene que volver a conectar su Mercado "
                     "Pago. Si el dueño quitó el permiso desde su cuenta, deja de tomar señas en la próxima reserva con "
                     "seña; si no, sigue tomando señas hasta un rato antes de que venza el permiso de ahora (la fecha de "
                     "corte está en el panel).",
    "pago_sin_turno": "Entró el pago de una seña cuando el horario ya no estaba disponible (venció la retención y otra "
                      "persona lo tomó, o la reserva estaba cancelada). La plata está en la cuenta de Mercado Pago del "
                      "negocio: tiene que devolverla desde ahí o acordar otro horario con la persona.",
    "pago_doble": "Entró un segundo pago para una reserva que ya tenía la seña paga. La reserva quedó confirmada con el "
                  "primero; el segundo hay que devolverlo desde la cuenta de Mercado Pago del negocio.",
    "sena_devuelta": "Se devolvió la seña de una reserva confirmada, o tuvo un contracargo: la plata ya no está en la "
                     "cuenta de Mercado Pago del negocio. La reserva sigue confirmada: decidí si la mantenés o la "
                     "cancelás.",
    "pago_no_coincide": "Entró un pago en la cuenta de Mercado Pago del negocio con la referencia de una reserva, pero "
                        "el monto o la moneda no coinciden con la seña: la reserva NO se confirmó. Revisalo en Mercado "
                        "Pago y devolvelo si corresponde.",
}


def anotar(s, negocio_id: str, tipo: str, *, reserva_id: str | None = None, mp_payment_id: str | None = None) -> Aviso:
    """Guarda el aviso en la transacción de quien llama (se guarda junto con lo que lo causó, o no se guarda)."""
    if tipo not in TEXTOS:
        raise ValueError(f"Tipo de aviso desconocido: {tipo}")
    aviso = Aviso(negocio_id=negocio_id, tipo=tipo, reserva_id=reserva_id, mp_payment_id=mp_payment_id)
    s.add(aviso)
    # Al log, solo el tipo y los ids: nada del cliente.
    registro.warning("Reservas: aviso %s para el negocio %s (reserva %s, pago %s)", tipo, negocio_id,
                     reserva_id or "-", mp_payment_id or "-")
    return aviso


class AvisoAlNegocio(BaseModel):
    id: str
    creado: datetime = Field(description="En hora de Argentina.")
    negocio_id: str
    tipo: str
    texto: str
    reserva_id: str | None
    mp_payment_id: str | None = Field(description="El número de operación en Mercado Pago, para encontrar el pago.")


def ultimos(negocio_id: str | None = None, cantidad: int = 100) -> list[AvisoAlNegocio]:
    """Los últimos avisos, del más nuevo al más viejo (de un negocio o de todos)."""
    with sesion() as s:
        consulta = select(Aviso).order_by(Aviso.creado.desc(), Aviso.id).limit(cantidad)
        if negocio_id:
            consulta = consulta.where(Aviso.negocio_id == negocio_id)
        filas = s.scalars(consulta).all()
    return [AvisoAlNegocio(id=a.id, creado=a.creado.astimezone(ZONA_HORARIA), negocio_id=a.negocio_id, tipo=a.tipo,
                           texto=TEXTOS.get(a.tipo, a.tipo), reserva_id=a.reserva_id, mp_payment_id=a.mp_payment_id)
            for a in filas]
