"""Reservas del puente: la máquina de estados y lo que sostiene la regla 2 (ocupar los bloques de una reserva).

Estados: retenida → confirmada | vencida | cancelada; confirmada → cancelada | asistio | ausente.
- retener: crea la reserva. Si el servicio pide seña queda «retenida» RESERVAS_MINUTOS_RETENCION minutos (15); si no,
  «confirmada» directo. Ocupa sus bloques en la misma transacción.
- confirmar: la retenida pasa a confirmada (cuando llega el pago). Si llega tarde y el horario sigue libre, también.
- cancelar: suelta los bloques.
- vencer_retenidas: pasa a «vencida» las retenidas cuyo plazo ya pasó y suelta sus bloques. No hace falta que corra
  para que el horario se libere: el motor de horarios y ocupar_bloques ya no cuentan una retenida vencida.

Todas reciben «ahora» (el reloj se puede inyectar) y abren su propia transacción.
"""

import hashlib
import hmac
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, insert, or_, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolAgotado

from ..db import _ahora, sesion
from .ajustes import ajustes
from .clientes import (
    enmascarar_email, enmascarar_telefono, normalizar_telefono, validar_canal, validar_email, validar_nombre,
)
from .disponibilidad import (
    AVISO_DEMO, DIAS_SEMANA, DatoInvalido, ErrorDeConsulta, HorarioInvalido, NegocioDeLaConsulta, NoExiste,
    RecursoDelHorario, ServicioDeLaConsulta, es_id, horarios_libres, leer_horario_id,
)
from .modelos import MINUTOS_BLOQUE, ZONA_HORARIA, Bloque, Negocio, Recurso, Reserva, Servicio
from .textos import limpiar

_BLOQUE = timedelta(minutes=MINUTOS_BLOQUE)
# Cuántas reservas esperando el pago de la seña puede tener a la vez un mismo teléfono, sumando todos los negocios.
TOPE_RETENIDAS = 3

_NO_LIBRE = "Ese horario ya no está libre: pedí los horarios de nuevo y elegí otro."
# El mismo texto si la reserva no existe y si el teléfono no coincide: así no se confirma que exista.
_NO_ENCONTRADA = "No encontramos una reserva con ese id y ese teléfono."
_BASE_OCUPADA = "La base está ocupada en este momento: probá de nuevo en unos segundos."


class HorarioOcupado(ErrorDeConsulta):
    """Ese horario ya no está libre para ese recurso: alguno de sus bloques de 5 minutos es de otra reserva."""


class TransicionInvalida(ErrorDeConsulta):
    """La reserva está en un estado desde el que no se puede hacer eso (por ejemplo, cancelar una vencida)."""


class LimiteDeRetenidas(ErrorDeConsulta):
    """Ese teléfono ya tiene TOPE_RETENIDAS reservas esperando el pago de la seña."""


class BaseOcupada(ErrorDeConsulta):
    """La base no pudo atender (un bloqueo que tardó demasiado, «database is locked»): se puede probar de nuevo."""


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
            raise HorarioOcupado(_NO_LIBRE) from None
        raise
    return len(instantes)


# --- Lo que ve quien reservó ---


class ClienteDeLaReserva(BaseModel):
    nombre: str
    telefono: str = Field(description="Enmascarado: solo se ven los últimos 4 dígitos.")
    email: str | None = Field(description="Enmascarado. null si no se dejó email.")


class ReservaPublica(BaseModel):
    reserva_id: str = Field(description="Id de la reserva. Con este id y el teléfono se la consulta o se la cancela.")
    estado: str = Field(description="retenida (espera el pago de la seña), confirmada, vencida, cancelada, asistio o "
                                    "ausente.")
    ya_existia: bool = Field(description="true si esta misma reserva ya estaba hecha (mismo teléfono y mismo horario): "
                                         "no se creó otra.")
    negocio: NegocioDeLaConsulta
    servicio: ServicioDeLaConsulta = Field(description="Precio y seña como quedaron al reservar.")
    recurso: RecursoDelHorario
    inicio: datetime = Field(description="Cuándo empieza el turno, en hora de Argentina.")
    fin: datetime = Field(description="Cuándo termina el turno, en hora de Argentina.")
    dia_semana: str = Field(description="Día de la semana del inicio (lunes a domingo), ya calculado.")
    cliente: ClienteDeLaReserva
    vence: datetime | None = Field(description="Hasta cuándo se guarda el lugar si falta pagar la seña, en hora de "
                                               "Argentina. null si no está retenida.")
    falta_pagar_sena: bool
    proximo_paso: str = Field(description="Qué sigue, para decírselo a la persona.")
    avisos: list[str] = Field(description="Aclaraciones del sistema sobre esta respuesta.")


def _estado_visible(reserva: Reserva, momento: datetime) -> str:
    """Una retenida cuyo plazo ya pasó se muestra vencida aunque vencer_retenidas todavía no la haya tocado."""
    if reserva.estado == "retenida" and reserva.vence is not None and reserva.vence <= momento:
        return "vencida"
    return reserva.estado


def _proximo_paso(estado: str, vence: datetime | None) -> str:
    if estado == "retenida" and vence is not None:
        return (f"Falta pagar la seña; el link llega en el paso siguiente. El lugar se guarda hasta las "
                f"{vence:%H:%M} (hora de Argentina) del {vence:%d/%m}.")
    return {
        "confirmada": "Turno confirmado.",
        "vencida": "La reserva venció porque la seña no se pagó a tiempo, y el horario quedó libre. Para ese turno "
                   "hay que reservar de nuevo.",
        "cancelada": "La reserva está cancelada y el horario quedó libre.",
    }.get(estado, "El turno ya pasó.")


def _publicar(s, reserva: Reserva, momento: datetime, *, ya_existia: bool) -> ReservaPublica:
    negocio = s.get(Negocio, reserva.negocio_id)
    servicio = s.get(Servicio, reserva.servicio_id)
    recurso = s.get(Recurso, reserva.recurso_id)
    estado = _estado_visible(reserva, momento)
    inicio = reserva.inicio.astimezone(ZONA_HORARIA)
    vence = reserva.vence.astimezone(ZONA_HORARIA) if estado == "retenida" else None
    return ReservaPublica(
        reserva_id=reserva.id, estado=estado, ya_existia=ya_existia,
        negocio=NegocioDeLaConsulta(id=negocio.id, nombre=limpiar(negocio.nombre), demo=negocio.demo),
        servicio=ServicioDeLaConsulta(
            id=servicio.id, nombre=limpiar(servicio.nombre), precio=reserva.precio, sena=reserva.sena,
            duracion_minutos=(reserva.fin - reserva.inicio) // timedelta(minutes=1)),
        recurso=RecursoDelHorario(id=recurso.id, nombre=limpiar(recurso.nombre)),
        inicio=inicio, fin=reserva.fin.astimezone(ZONA_HORARIA), dia_semana=DIAS_SEMANA[inicio.weekday()],
        cliente=ClienteDeLaReserva(nombre=limpiar(reserva.cliente_nombre), email=enmascarar_email(reserva.cliente_email),
                                   telefono=enmascarar_telefono(reserva.cliente_telefono)),
        vence=vence, falta_pagar_sena=estado == "retenida", proximo_paso=_proximo_paso(estado, vence),
        avisos=[AVISO_DEMO] if negocio.demo else [],
    )


# --- Transacciones ---


def _clave_del_telefono(telefono: str) -> int:
    """Un número de 64 bits con signo (lo que pide pg_advisory_xact_lock) que sale del teléfono normalizado."""
    return int.from_bytes(hashlib.sha256(f"res_telefono:{telefono}".encode()).digest()[:8], "big", signed=True)


def _empezar_escritura(s, telefono: str | None) -> None:
    """Primera sentencia de toda transacción que cambia reservas.

    SQLite: BEGIN IMMEDIATE toma ya el permiso de escritura de toda la base. Los que escriben quedan en fila y todo lo
    que se lee después es lo último guardado.
    Postgres: ninguna espera de un bloqueo dura más de 10 segundos (sale BaseOcupada) y, con teléfono, las operaciones
    de un mismo teléfono van de a una (bloqueo consultivo hasta el fin de la transacción). Así el tope de retenidas y la
    idempotencia son exactos sin «chequear y después insertar» entre dos transacciones. Se toma antes que cualquier
    fila, así que no arma un ciclo con los bloqueos de filas.
    """
    if s.get_bind().dialect.name == "sqlite":
        s.execute(text("BEGIN IMMEDIATE"))
        return
    s.execute(text("SET LOCAL lock_timeout = '10s'"))
    if telefono:
        s.execute(select(func.pg_advisory_xact_lock(_clave_del_telefono(telefono))))


@contextmanager
def _transaccion(telefono: str | None = None, *, escribe: bool = True):
    """Una sesión con su transacción. Si la base no puede atender, BaseOcupada («probá de nuevo»)."""
    with sesion() as s:
        try:
            if escribe:
                _empezar_escritura(s, telefono)
            yield s
        except (OperationalError, PoolAgotado):
            s.rollback()
            raise BaseOcupada(_BASE_OCUPADA) from None


def _viva(momento: datetime):
    """Las reservas que ocupan su horario: confirmadas y retenidas que todavía no vencieron."""
    return or_(Reserva.estado == "confirmada", and_(Reserva.estado == "retenida", Reserva.vence > momento))


def _tomar(s, reserva_id: object) -> Reserva | None:
    """La reserva con su fila bloqueada hasta el fin de la transacción (en Postgres; SQLite ya escribe de a uno).

    Mismo bloqueo y mismo orden que ocupar_bloques: primero la fila de la reserva, después los bloques.
    """
    if not es_id(reserva_id):
        return None
    return s.scalars(select(Reserva).where(Reserva.id == reserva_id).with_for_update(key_share=True)).first()


def _mismo_telefono(reserva: Reserva, telefono: str) -> bool:
    return hmac.compare_digest(reserva.cliente_telefono.encode(), telefono.encode())


# --- La máquina de estados ---


def retener(horario_id: object, nombre: object, telefono: object, email: object = None, *, canal: str,
            ahora: datetime | None = None) -> ReservaPublica:
    """Reserva un horario que devolvió ver_horarios. Con seña queda retenida; sin seña, confirmada.

    Si ese teléfono ya tiene una reserva viva en ese mismo horario, la devuelve (ya_existia = true) sin cambiar nada.
    Errores: DatoInvalido (datos del cliente o horario_id), NoExiste, HorarioOcupado, LimiteDeRetenidas, BaseOcupada.
    """
    validar_canal(canal)
    try:
        servicio_id, recurso_id, inicio = leer_horario_id(horario_id)
    except HorarioInvalido as error:
        raise DatoInvalido(str(error)) from None
    nombre = validar_nombre(nombre)
    telefono = normalizar_telefono(telefono)
    email = validar_email(email)
    momento = ahora or _ahora()

    with _transaccion(telefono) as s:
        servicio = s.get(Servicio, servicio_id)
        recurso = s.get(Recurso, recurso_id)
        negocio = s.get(Negocio, servicio.negocio_id) if servicio else None
        if not (servicio and recurso and negocio and servicio.activo and recurso.activo and negocio.activo
                and recurso.negocio_id == negocio.id):
            raise NoExiste("Ese horario ya no existe: pedí los horarios de nuevo.")

        existente = s.scalars(select(Reserva).where(
            Reserva.cliente_telefono == telefono, Reserva.servicio_id == servicio.id, Reserva.recurso_id == recurso.id,
            Reserva.inicio == inicio, _viva(momento)).order_by(Reserva.creado).limit(1)).first()
        if existente:
            return _publicar(s, existente, momento, ya_existia=True)

        # Reglas, excepciones, anticipación y días hacia adelante. Quién se queda con el horario lo decide después el
        # UNIQUE de res_bloques (regla 2), no esta lectura.
        dia = inicio.astimezone(ZONA_HORARIA).date()
        if not any(h.recurso_id == recurso.id and h.inicio == inicio
                   for h in horarios_libres(s, servicio, dia, dia, ahora=momento)):
            raise HorarioOcupado(_NO_LIBRE)

        retiene = servicio.sena > 0
        if retiene:
            esperando = s.scalar(select(func.count()).select_from(Reserva).where(
                Reserva.cliente_telefono == telefono, Reserva.estado == "retenida", Reserva.vence > momento))
            if esperando >= TOPE_RETENIDAS:
                raise LimiteDeRetenidas(
                    f"Ese teléfono ya tiene {TOPE_RETENIDAS} reservas esperando el pago de la seña. Para reservar otra, "
                    "pagá o cancelá alguna de esas, o esperá a que venzan.")

        reserva = Reserva(
            id=uuid.uuid4().hex, negocio_id=negocio.id, servicio_id=servicio.id, recurso_id=recurso.id,
            inicio=inicio, fin=inicio + timedelta(minutes=servicio.duracion_minutos),
            buffer_minutos=servicio.buffer_minutos, estado="retenida" if retiene else "confirmada",
            vence=momento + timedelta(minutes=ajustes().minutos_retencion) if retiene else None, origen=canal,
            cliente_nombre=nombre, cliente_telefono=telefono, cliente_email=email,
            precio=servicio.precio, sena=servicio.sena)
        ocupar_bloques(s, reserva, ahora=momento)
        publica = _publicar(s, reserva, momento, ya_existia=False)
        s.commit()
    return publica


def confirmar(reserva_id: object, *, ahora: datetime | None = None) -> ReservaPublica:
    """Pasa una retenida a confirmada (llegó el pago). Confirmar una confirmada no cambia nada.

    Pago tardío: si la reserva ya venció y su horario sigue libre, se confirma y lo vuelve a ocupar; si el horario ya
    es de otra reserva, HorarioOcupado y no cambia nada.
    """
    momento = ahora or _ahora()
    with _transaccion() as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None:
            raise NoExiste("No existe esa reserva.")
        if reserva.estado == "cancelada":
            raise TransicionInvalida("Esa reserva está cancelada: no se puede confirmar.")
        if reserva.estado in ("asistio", "ausente"):
            raise TransicionInvalida("Ese turno ya pasó: no se puede confirmar.")
        if reserva.estado == "retenida" and reserva.vence > momento:
            reserva.estado = "confirmada"
        elif reserva.estado in ("retenida", "vencida"):
            reserva.estado = "confirmada"
            try:
                ocupar_bloques(s, reserva, ahora=momento)
            except HorarioOcupado:
                raise HorarioOcupado("El horario de esa reserva ya lo tomó otra persona: no se puede confirmar.") \
                    from None
        publica = _publicar(s, reserva, momento, ya_existia=False)
        s.commit()
    return publica


def cancelar(reserva_id: object, *, telefono: object = None, ahora: datetime | None = None) -> ReservaPublica:
    """Cancela una retenida vigente o una confirmada que todavía no empezó, y suelta sus bloques.

    Con teléfono (lo que usa el cliente), tiene que ser el de la reserva: si no, el mismo NoExiste que si no existiera.
    Sin teléfono es para el negocio (el panel, más adelante).
    """
    telefono = normalizar_telefono(telefono) if telefono is not None else None
    momento = ahora or _ahora()
    with _transaccion(telefono) as s:
        reserva = _tomar(s, reserva_id)
        if reserva is None or (telefono is not None and not _mismo_telefono(reserva, telefono)):
            raise NoExiste(_NO_ENCONTRADA)
        estado = _estado_visible(reserva, momento)
        if estado == "vencida":
            raise TransicionInvalida("Esa reserva venció porque la seña no se pagó a tiempo: el horario ya quedó libre "
                                     "y no hace falta cancelarla.")
        if estado == "cancelada":
            raise TransicionInvalida("Esa reserva ya está cancelada.")
        if estado in ("asistio", "ausente") or reserva.inicio <= momento:
            raise TransicionInvalida("El turno ya empezó o ya pasó: no se puede cancelar.")
        reserva.estado = "cancelada"
        s.flush()
        s.execute(delete(Bloque).where(Bloque.reserva_id == reserva.id))
        publica = _publicar(s, reserva, momento, ya_existia=False)
        s.commit()
    return publica


def vencer_retenidas(*, ahora: datetime | None = None, lote: int = 500) -> int:
    """Pasa a «vencida» las retenidas cuyo plazo ya pasó y suelta sus bloques. Devuelve cuántas venció.

    Nunca espera a nadie (SKIP LOCKED): una reserva que otra transacción tiene tomada (un pago que está llegando) se
    saltea y queda para la próxima vuelta. Así no se puede trabar con ocupar_bloques ni con confirmar.
    """
    momento = ahora or _ahora()
    total = 0
    while True:
        with _transaccion() as s:
            ids = s.scalars(
                select(Reserva.id).where(Reserva.estado == "retenida", Reserva.vence <= momento)
                .order_by(Reserva.id).limit(lote).with_for_update(key_share=True, skip_locked=True)
            ).all()
            # El UPDATE vuelve a mirar estado y vencimiento: en SQLite no hay bloqueo por fila.
            vencidas = s.scalars(
                update(Reserva).where(Reserva.id.in_(ids), Reserva.estado == "retenida", Reserva.vence <= momento)
                .values(estado="vencida").returning(Reserva.id).execution_options(synchronize_session=False)
            ).all() if ids else []
            if vencidas:
                s.execute(delete(Bloque).where(Bloque.reserva_id.in_(vencidas)))
            s.commit()
        total += len(vencidas)
        if len(ids) < lote or not vencidas:
            return total


def ver_reserva(reserva_id: object, telefono: object, *, ahora: datetime | None = None) -> ReservaPublica:
    """La reserva, solo si el teléfono es el suyo. Si no coincide, el mismo NoExiste que si no existiera."""
    telefono = normalizar_telefono(telefono)
    momento = ahora or _ahora()
    with _transaccion(escribe=False) as s:
        reserva = s.get(Reserva, reserva_id) if es_id(reserva_id) else None
        if reserva is None or not _mismo_telefono(reserva, telefono):
            raise NoExiste(_NO_ENCONTRADA)
        return _publicar(s, reserva, momento, ya_existia=False)
