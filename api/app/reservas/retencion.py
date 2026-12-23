"""Cuánto se guardan los datos de las personas: 12 meses después del turno se borran (decisión de Valentino, 19/12/2026).

- Se borran nombre, teléfono y email de la reserva (quedan vacíos) y se anota cuándo (datos_borrados). La reserva
  queda, sin datos personales, para las métricas: servicio, día, estado, canal, via, precio y seña.
- También se borran las huellas de sus códigos para ver y cancelar (res_accesos): ya habían vencido con el turno.
- Lo mismo con quien se anotó en la lista de espera (res_espera): nombre, email, teléfono y la llave de su link de
  baja, 12 meses después del último día que pidió.
- El registro de la seña (res_pagos: monto, fechas y el número de pago de Mercado Pago) se conserva: no tiene datos de
  la persona y hace falta para las cuentas del negocio. Cuánto tiempo, lo define Valentino con el contador.
- Es idempotente: correrlo de nuevo no cambia nada, y una reserva ya borrada no se vuelve a tocar.
- Corre sola una vez por día con la tarea periódica de la app (ver __init__._periodica) y a mano con
  `python -m app.reservas.retencion` (desde api/).

Nunca espera a nadie (SKIP LOCKED en Postgres): una reserva que otra transacción tiene tomada queda para la próxima.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update

from .modelos import Acceso, Reserva
from .reservas import _ahora, _transaccion

MESES = 12
CADA = timedelta(hours=24)

registro = logging.getLogger(__name__)
_ultima_vuelta: datetime | None = None


def limite(momento: datetime) -> datetime:
    """El mismo momento, MESES antes. Un 29 de febrero pasa al 28 (el año de antes puede no tenerlo)."""
    anio, mes = divmod(momento.year * 12 + momento.month - 1 - MESES, 12)
    try:
        return momento.replace(year=anio, month=mes + 1)
    except ValueError:
        return momento.replace(year=anio, month=mes + 1, day=28)


def borrar_datos_viejos(*, ahora: datetime | None = None, lote: int = 500) -> int:
    """Borra nombre, teléfono y email de las reservas cuyo turno terminó hace más de MESES. Devuelve cuántas."""
    momento = ahora or _ahora()
    hasta = limite(momento)
    total = 0
    while True:
        with _transaccion() as s:
            ids = s.scalars(
                select(Reserva.id).where(Reserva.fin < hasta, Reserva.datos_borrados.is_(None))
                .order_by(Reserva.id).limit(lote).with_for_update(key_share=True, skip_locked=True)
            ).all()
            # El UPDATE vuelve a mirar las condiciones: en SQLite no hay bloqueo por fila.
            borradas = s.scalars(
                update(Reserva).where(Reserva.id.in_(ids), Reserva.fin < hasta, Reserva.datos_borrados.is_(None))
                .values(cliente_nombre="", cliente_telefono="", cliente_email=None, datos_borrados=momento)
                .returning(Reserva.id).execution_options(synchronize_session=False)
            ).all() if ids else []
            if borradas:
                s.execute(delete(Acceso).where(Acceso.reserva_id.in_(borradas)))
            s.commit()
        total += len(borradas)
        if len(ids) < lote or not borradas:
            break
    # Lo mismo para la lista de espera: nombre, email y teléfono, 12 meses después de los días que la persona pidió.
    from . import espera

    with _transaccion() as s:
        total += espera.borrar_datos_viejos(s, hasta, momento)
        s.commit()
    return total


def tarea_diaria(*, ahora: datetime | None = None) -> int | None:
    """Para la tarea periódica: borra lo vencido si pasó un día desde la última vuelta. None si no tocaba."""
    global _ultima_vuelta
    momento = ahora or datetime.now(UTC)
    if _ultima_vuelta is not None and momento - _ultima_vuelta < CADA:
        return None
    borradas = borrar_datos_viejos(ahora=ahora)
    _ultima_vuelta = momento
    if borradas:
        registro.info("Reservas: se borraron los datos personales de %d reservas de hace más de %d meses",
                      borradas, MESES)
    return borradas


if __name__ == "__main__":
    from ..db import iniciar

    iniciar()
    cuantas = borrar_datos_viejos()
    print(f"Listo: se borraron nombre, teléfono y email de {cuantas} reservas con el turno de hace más de {MESES} "
          "meses. Las señas quedan.")
