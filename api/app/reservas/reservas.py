"""Reservas del puente. Hoy, lo que sostiene la regla 2: ocupar los bloques de una reserva.

La máquina de estados (retener, confirmar, cancelar, vencer) llega con los pagos.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from ..db import _ahora
from .modelos import MINUTOS_BLOQUE, Bloque, Reserva

_BLOQUE = timedelta(minutes=MINUTOS_BLOQUE)


class HorarioOcupado(Exception):
    """Ese horario ya no está libre para ese recurso: alguno de sus bloques de 5 minutos es de otra reserva."""


def _es_choque_de_bloques(error: IntegrityError) -> bool:
    """¿Falló el UNIQUE de res_bloques? Postgres dice el nombre de la restricción; SQLite, las columnas."""
    original = error.orig
    restriccion = getattr(getattr(original, "diag", None), "constraint_name", None)
    if restriccion:
        return restriccion == "uq_res_bloques_recurso_inicio"
    return "res_bloques.recurso_id, res_bloques.inicio" in str(original)


def ocupar_bloques(s, reserva: Reserva, *, ahora: datetime | None = None) -> int:
    """Ocupa los bloques de 5 minutos de la reserva (turno + buffer) dentro de la transacción de «s». Devuelve cuántos.

    Decide la base y no un chequeo previo (regla 2): si algún bloque ya es de otra reserva, el UNIQUE de res_bloques
    rechaza la inserción entera, se deshace toda la transacción y se levanta HorarioOcupado. No hace commit: lo hace
    quien llama. Las retenidas ya vencidas que pisan el horario pasan a «vencida» y sueltan sus bloques acá mismo,
    así lo que disponibilidad muestra libre se puede ocupar. Si la reserva ya tenía bloques (un pago que llega tarde
    y nadie tomó su horario), los suelta y los vuelve a tomar: nunca choca consigo misma.

    Para quien la llama:
    - Si levanta HorarioOcupado (o cualquier otro error de la base), la transacción entera de «s» ya está deshecha:
      también lo que se había escrito antes en esa sesión. Es a propósito: así nunca queda una reserva viva sin
      bloques. Lo que no se puede perder (por ejemplo, el aviso de un pago que llegó) se guarda con su propio commit
      ANTES de llamar; lo que hay que anotar cuando no hay lugar, DESPUÉS del except.
    - No mira el horario de atención, las excepciones ni la anticipación: eso se valida antes, con horarios_libres.
    - Una sola llamada por transacción, y nunca hablar con Mercado Pago con la transacción abierta: hasta el commit,
      quien quiere ese mismo horario se queda esperando.
    """
    momento = ahora or _ahora()
    if reserva.inicio.tzinfo is None or reserva.fin.tzinfo is None or momento.tzinfo is None:
        raise ValueError("El inicio y el fin de una reserva, y la hora actual, llevan zona.")
    inicio = reserva.inicio.astimezone(timezone.utc)
    total = reserva.fin - reserva.inicio + timedelta(minutes=reserva.buffer_minutos or 0)
    if inicio.minute % MINUTOS_BLOQUE or inicio.second or inicio.microsecond:
        raise ValueError("Una reserva empieza en un múltiplo de 5 minutos.")
    if total <= timedelta(0) or total % _BLOQUE:
        raise ValueError("El turno más el buffer tiene que durar un múltiplo de 5 minutos.")
    # Siempre de menor a mayor: en otro orden, dos reservas que se pisan a la vez se interbloquean en Postgres.
    instantes = [inicio + _BLOQUE * n for n in range(total // _BLOQUE)]

    try:
        s.add(reserva)
        s.flush()
        # Primero la fila de la reserva y después los bloques, igual que hace quien viene a pisarla si está vencida:
        # en el mismo orden, dos transacciones se esperan; en órdenes distintos, en Postgres se traban entre sí.
        s.scalar(select(Reserva.id).where(Reserva.id == reserva.id).with_for_update(key_share=True))
        # Después, las retenidas ya vencidas que pisan el horario, de a una y en orden de id: dos reservas que pisan a
        # las mismas las esperan en el mismo orden. Con un UPDATE solo, el orden lo elige Postgres y se pueden trabar.
        ya_vencio = (Reserva.estado == "retenida", Reserva.vence <= momento, Reserva.id != reserva.id)
        pisadas = s.scalars(
            select(Reserva.id)
            .where(*ya_vencio, Reserva.id.in_(select(Bloque.reserva_id).where(
                Bloque.recurso_id == reserva.recurso_id, Bloque.inicio >= inicio, Bloque.inicio < inicio + total)))
            .order_by(Reserva.id)
            .with_for_update(key_share=True)
        ).all()
        # El UPDATE vuelve a mirar el estado: en SQLite no hay bloqueo por fila y alguna pudo confirmarse recién.
        vencidas = s.scalars(
            update(Reserva).where(*ya_vencio, Reserva.id.in_(pisadas)).values(estado="vencida")
            .returning(Reserva.id).execution_options(synchronize_session="fetch")
        ).all() if pisadas else []
        # Sueltan sus bloques las vencidas y también esta reserva, si ya los tenía: vuelven a entrar acá abajo.
        s.execute(delete(Bloque).where(Bloque.reserva_id.in_([*vencidas, reserva.id])))
        # Una sola sentencia INSERT con todas las filas: entra entera o no entra ninguna, en los dos motores.
        s.execute(insert(Bloque).values(
            [{"reserva_id": reserva.id, "recurso_id": reserva.recurso_id, "inicio": i} for i in instantes]))
    except DBAPIError as error:
        # Con cualquier error de la base se deshace todo: SQLite, si no, deja guardado lo que ya se había escrito.
        s.rollback()
        if isinstance(error, IntegrityError) and _es_choque_de_bloques(error):
            raise HorarioOcupado("Ese horario ya no está libre.") from None
        raise
    return len(instantes)
