"""Lo común a cualquier agenda externa. Con la agenda propia, que es la de todos los negocios hasta que se cargue otra,
nada de esto hace nada: reservas.py sigue decidiendo todo en su transacción.

La regla de oro: el puente es el dueño de la reserva y la agenda externa, de qué horarios están ocupados. Por eso:
- Un horario se ofrece si lo da el motor del puente y además está libre afuera (Mirada). Si la agenda no contesta, no se
  ofrece ninguno: nunca se inventa.
- Los bloques del puente siguen decidiendo quién se queda con el horario (regla 2). Primero se ocupa acá y después allá.
- Nada de acá confirma una reserva con seña: antes_de_confirmar se asegura el horario afuera, y la que confirma es
  reservas.registrar_pago, con el pago ya verificado.
- Nunca se habla con la agenda con una transacción abierta. Mientras se habla por una reserva, agenda_en_uso le avisa a
  los demás que esperen.
- Si algo queda a medias (se cortó el proceso, la agenda se cayó), lo arregla la conciliación: cada paso se puede repetir.
- Si la agenda deja de dar permiso, o no se la puede leer por un rato, el negocio queda en pausa: no se ofrece ningún
  horario, se le avisa al dueño, y la conciliación la saca de la pausa cuando la vuelve a leer.
"""

import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import and_, delete, exists, func, or_, select, update

from app.db import sesion
from app.reservas import avisos, disponibilidad, reservas
from app.reservas.agendas import conexion as conexiones
from app.reservas.agendas import fuentes
from app.reservas.agendas.base import (
    Agenda, AgendaCaida, AgendaEnUso, AgendaSinPermiso, Conexion, CursorVencido, FaltaConfigurar, FirmaInvalida,
    HorarioTomado, NoSoportado, QuePaso, SinPermiso, TurnoAfuera, TurnoDelPuente,
)
from app.reservas.ajustes import ajustes
from app.reservas.disponibilidad import Horario, HorarioInvalido, es_id, leer_horario_id
from app.reservas.modelos import ZONA_HORARIA, Bloque, Envio, Espera, Negocio, Reserva, Servicio
from app.reservas.reservas import HorarioOcupado, ReservaPublica

registro = logging.getLogger(__name__)

# Cuánto vale lo que se leyó de una agenda externa.
SEGUNDOS_DE_CACHE = 60
# Cuánto se le deja a quien está hablando con la agenda por una reserva: bastante más que base.SEGUNDOS_MAXIMOS. Si el
# proceso se corta, después de esto lo puede retomar otro.
EN_USO = timedelta(minutes=2)
# Cada cuánto se concilia. La tarea de la app da una vuelta cada 2 minutos: con 4, pasa a los 4 y nunca a más de 5 o 6.
CADA = timedelta(minutes=4)
# Cuántas reservas se sueltan o se anotan por vuelta en un negocio, como mucho. Las demás, en la que sigue.
POR_VUELTA = 50
# Con cuántas fallas seguidas se deja de anotar en esa vuelta: una sola puede ser de ese turno y no de la agenda.
FALLAS_SEGUIDAS = 3

_CAIDA = ("No pudimos consultar la agenda del negocio en este momento, así que no sabemos si ese horario está libre. No se "
          "reservó nada: probá de nuevo en unos minutos.")
# Cuánto tiempo seguido sin poder leer la agenda hace falta para poner al negocio en pausa y avisarle. Si es el permiso
# (lo quitaron, venció), no se espera: no se arregla solo.
PAUSA_SIN_RESPUESTA = timedelta(minutes=10)
SIN_PERMISO, SIN_RESPUESTA = "sin_permiso", "sin_respuesta"
# Empieza igual que _CAIDA: la web reconoce el aviso por ese comienzo.
_EN_PAUSA = ("No pudimos consultar la agenda del negocio, así que por ahora no se pueden hacer reservas online. No se "
             "reservó nada: probá más tarde o comunicate con el negocio.")
_ESPERA = "Estamos terminando de anotar ese turno en la agenda del negocio: probá de nuevo en unos segundos."


# --- Mirar qué está libre ---


@dataclass(frozen=True)
class Mirada:
    """Lo que dice la agenda del negocio de un servicio, leído antes de abrir la transacción que lo usa."""
    externa: bool = False
    provisionales: bool = True
    libres: frozenset[tuple[str, datetime]] | None = None  # (recurso_id, inicio); None: con la propia, todo pasa
    falla: str | None = None
    sin_permiso: bool = False  # la falla es que perdió el permiso: no se arregla probando de nuevo
    firme: str | None = None  # el id allá, si el turno ya quedó anotado firme (una oferta sin seña que se toma)

    def filtrar(self, horarios: list[Horario]) -> list[Horario]:
        """Los del motor que además están libres afuera. AgendaCaida si no se pudo leer."""
        if self.falla is not None:
            raise AgendaCaida(self.falla)
        if self.libres is None:
            return horarios
        return [h for h in horarios if (h.recurso_id, h.inicio) in self.libres]


PROPIA = Mirada()


# Una agenda que no contesta tiene a cada pedido esperando varios segundos con un hilo del servidor ocupado, y los
# horarios los puede pedir cualquiera: muchos pedidos juntos dejarían sin hilos a todos los negocios. Después de una
# lectura que falló no se le vuelve a preguntar a esa agenda durante este rato: los que lleguen mientras tanto reciben
# enseguida «no se pudo mirar» (nunca horarios sin chequear). Reservar y confirmar no pasan por este freno.
SEGUNDOS_SIN_MIRAR = 15.0
# Y mientras la primera lectura todavía no falló, cuántos pedidos pueden estar esperando a la vez a la agenda de un
# mismo negocio: el que sigue recibe «no se pudo mirar» sin esperar. Con la agenda sana una lectura tarda menos de un
# segundo y lo leído queda en la caché: un negocio no llega a tener tantas lecturas distintas a la vez.
LECTURAS_A_LA_VEZ = 3


class _Cache:
    """Lo que se leyó de cada agenda externa, por negocio, servicio y día. En memoria: cada proceso tiene la suya. Un
    error nunca se guarda."""

    def __init__(self) -> None:
        self._candado = threading.Lock()
        self._dias: dict[str, dict[tuple[str, date], tuple[float, frozenset]]] = {}
        self._versiones: dict[str, int] = {}
        self._frenos: dict[str, float] = {}  # negocio → hasta cuándo no se le pregunta de nuevo a su agenda
        self._leyendo: dict[str, int] = {}  # negocio → cuántos pedidos le están preguntando ahora

    def leer(self, negocio_id: str, servicio_id: str, dias: list[date]) -> dict[date, frozenset]:
        desde = time.monotonic() - SEGUNDOS_DE_CACHE
        with self._candado:
            guardados = self._dias.get(negocio_id, {})
            return {dia: fila[1] for dia in dias if (fila := guardados.get((servicio_id, dia))) and fila[0] > desde}

    def version(self, negocio_id: str) -> int:
        with self._candado:
            return self._versiones.get(negocio_id, 0)

    def guardar(self, negocio_id: str, servicio_id: str, por_dia: dict[date, frozenset], version: int,
                leido: float) -> None:
        """«version», la de antes de leer: si mientras se leía cambió algo, lo leído ya puede ser viejo y no se guarda."""
        with self._candado:
            if self._versiones.get(negocio_id, 0) != version:
                return
            guardados = {clave: fila for clave, fila in self._dias.get(negocio_id, {}).items()
                         if fila[0] > leido - SEGUNDOS_DE_CACHE}
            guardados.update({(servicio_id, dia): (leido, libres) for dia, libres in por_dia.items()})
            self._dias[negocio_id] = guardados

    def olvidar(self, negocio_id: str) -> None:
        with self._candado:
            self._versiones[negocio_id] = self._versiones.get(negocio_id, 0) + 1
            self._dias.pop(negocio_id, None)
            self._frenos.pop(negocio_id, None)

    def frenar(self, negocio_id: str) -> None:
        """La agenda de ese negocio no se pudo leer: por un rato no se le vuelve a preguntar (ver SEGUNDOS_SIN_MIRAR)."""
        with self._candado:
            self._frenos[negocio_id] = time.monotonic() + SEGUNDOS_SIN_MIRAR

    def entrar(self, negocio_id: str) -> bool:
        """¿Se le puede preguntar ahora a la agenda de ese negocio? Si sí, queda anotado: después va salir()."""
        with self._candado:
            if self._frenos.get(negocio_id, 0) > time.monotonic():
                return False
            if self._leyendo.get(negocio_id, 0) >= LECTURAS_A_LA_VEZ:
                return False
            self._leyendo[negocio_id] = self._leyendo.get(negocio_id, 0) + 1
            return True

    def salir(self, negocio_id: str) -> None:
        with self._candado:
            quedan = self._leyendo.get(negocio_id, 0) - 1
            if quedan > 0:
                self._leyendo[negocio_id] = quedan
            else:
                self._leyendo.pop(negocio_id, None)


_cache = _Cache()


def olvidar(negocio_id: str) -> None:
    """Algo cambió en la agenda de ese negocio: lo que estaba en la caché ya no vale."""
    _cache.olvidar(negocio_id)


@contextmanager
def _hablando(negocio_id: str, que: str):
    """Cualquier falla de una agenda externa (sin respuesta, sin conexión cargada, un error del adaptador) sale como
    AgendaCaida. Al log, solo el tipo: su texto podría traer datos de la conexión o de un turno."""
    try:
        yield
    except (HorarioTomado, CursorVencido, AgendaCaida, reservas.BaseOcupada):
        raise
    except SinPermiso as error:
        registro.warning("Reservas: la agenda del negocio %s ya no da permiso para %s (%s)", negocio_id, que,
                         type(error).__name__)
        raise AgendaSinPermiso(_CAIDA) from None
    except Exception as error:  # noqa: BLE001
        registro.warning("Reservas: la agenda del negocio %s no se pudo %s (%s)", negocio_id, que, type(error).__name__)
        raise AgendaCaida(_CAIDA) from None


def _abrir(negocio: Negocio) -> tuple[Agenda, Conexion]:
    agenda = fuentes.la(negocio.fuente_agenda)
    with reservas.errores_de_la_base(), sesion() as s:
        return agenda, conexiones.leer(s, negocio)


def _negocio(negocio_id: str) -> Negocio | None:
    with reservas.errores_de_la_base(), sesion() as s:
        return s.get(Negocio, negocio_id) if es_id(negocio_id) else None


def mirar(negocio: Negocio, servicio: Servicio, desde: date, hasta: date, *, ahora: datetime,
          fresco: bool = False) -> Mirada:
    """Qué hay libre afuera para ese servicio entre dos días de Buenos Aires. Con la agenda propia, PROPIA y ni una
    consulta. Nunca levanta: si no se pudo leer, la Mirada lo dice (y filtrar() da el error).

    Nunca con una transacción abierta. «fresco»: sin usar la caché, para reservar en una agenda que no aparta."""
    if not fuentes.externa(negocio):
        return PROPIA
    if negocio.agenda_pausa is not None:
        return Mirada(externa=True, falla=_EN_PAUSA)  # sin preguntarle nada a la agenda
    hoy = ahora.astimezone(ZONA_HORARIA).date()
    primero, ultimo = max(desde, hoy), min(hasta, hoy + timedelta(days=ajustes().dias_adelante))
    dias = [primero + timedelta(days=n) for n in range((ultimo - primero).days + 1)]
    provisionales, preguntando = True, False
    try:
        with _hablando(negocio.id, "leer"):
            agenda, conexion = _abrir(negocio)
            provisionales = agenda.capacidades().provisionales
            if not any(v.servicio_id == servicio.id for v in conexion.vinculos):
                registro.warning("Reservas: el servicio %s no está vinculado con la agenda del negocio %s: no se ofrece",
                                 servicio.id, negocio.id)
                raise AgendaCaida(_CAIDA)
            por_dia = {} if fresco and not provisionales else _cache.leer(negocio.id, servicio.id, dias)
            faltan = [dia for dia in dias if dia not in por_dia]
            if faltan:
                if not fresco and not _cache.entrar(negocio.id):
                    raise AgendaCaida(_CAIDA)  # recién falló, o ya hay varios esperándola: no se le pregunta ahora
                try:
                    # Lo que venció hace un rato y sigue anotado afuera taparía un horario que ya está libre.
                    soltar_pendientes(negocio.id, ahora=ahora)
                    preguntando = True
                    por_dia |= _leer(agenda, conexion, negocio, servicio, faltan, ahora)
                finally:
                    if not fresco:
                        _cache.salir(negocio.id)
    except AgendaCaida as error:
        if preguntando and not isinstance(error, AgendaSinPermiso):
            _cache.frenar(negocio.id)
        return Mirada(externa=True, provisionales=provisionales, falla=str(error),
                      sin_permiso=isinstance(error, AgendaSinPermiso))
    except reservas.BaseOcupada:
        return Mirada(externa=True, provisionales=provisionales, falla=_CAIDA)
    return Mirada(externa=True, provisionales=provisionales,
                  libres=frozenset(libre for dia in dias for libre in por_dia[dia]))


def _leer(agenda: Agenda, conexion: Conexion, negocio: Negocio, servicio: Servicio, faltan: list[date],
          ahora: datetime) -> dict[date, frozenset]:
    version, leido = _cache.version(negocio.id), time.monotonic()
    por_dia: dict[date, set] = {dia: set() for dia in faltan}
    tanda = agenda.capacidades().limites.dias_por_consulta or len(faltan)
    desde, ultimo = faltan[0], faltan[-1]
    while desde <= ultimo:
        hasta = min(ultimo, desde + timedelta(days=tanda - 1))
        for h in agenda.horarios_libres(negocio, servicio, desde, hasta, conexion=conexion, ahora=ahora):
            dia = h.inicio.astimezone(ZONA_HORARIA).date()
            if h.servicio_id == servicio.id and dia in por_dia:
                por_dia[dia].add((h.recurso_id, h.inicio))
        desde = hasta + timedelta(days=1)
    leidos = {dia: frozenset(libres) for dia, libres in por_dia.items()}
    _cache.guardar(negocio.id, servicio.id, leidos, version, leido)
    return leidos


def mirar_dias(negocio_id: object, servicio_id: object, desde: date, hasta: date, *, ahora: datetime) -> Mirada:
    """mirar(), con los ids. PROPIA si no existen: el error lo da quien preguntó."""
    negocio = _negocio(negocio_id)
    if negocio is None or not fuentes.externa(negocio):
        return PROPIA
    with reservas.errores_de_la_base(), sesion() as s:
        servicio = s.get(Servicio, servicio_id) if es_id(servicio_id) else None
    if servicio is None or servicio.negocio_id != negocio.id:
        return PROPIA
    return mirar(negocio, servicio, desde, hasta, ahora=ahora)


def mirar_servicios(negocio_id: object, desde: date, hasta: date, *, ahora: datetime) -> dict[str, Mirada] | None:
    """Una Mirada por servicio activo, para la ficha. None con la agenda propia. Si la agenda no contesta una vez, no se
    la vuelve a esperar por cada servicio."""
    negocio = _negocio(negocio_id)
    if negocio is None or not fuentes.externa(negocio):
        return None
    with reservas.errores_de_la_base(), sesion() as s:
        servicios = s.scalars(select(Servicio).where(Servicio.negocio_id == negocio.id, Servicio.activo.is_(True))
                              .order_by(Servicio.orden, Servicio.id)).all()
    return _mirar_varios(negocio, [(servicio, desde, hasta) for servicio in servicios], ahora)


def mirar_para_ofrecer(negocio_id: str, *, ahora: datetime) -> dict[str, Mirada] | None:
    """Para la lista de espera: una Mirada por servicio que alguien espera, en los días que piden. None con la propia."""
    negocio = _negocio(negocio_id)
    if negocio is None or not fuentes.externa(negocio):
        return None
    with reservas.errores_de_la_base(), sesion() as s:
        filas = s.execute(select(Servicio, func.min(Espera.desde), func.max(Espera.hasta))
                          .join(Espera, Espera.servicio_id == Servicio.id)
                          .where(Espera.negocio_id == negocio.id, Espera.estado == "activa", Espera.hasta > ahora)
                          .group_by(Servicio.id).order_by(Servicio.id)).all()
    return _mirar_varios(negocio, [
        (servicio, desde.astimezone(ZONA_HORARIA).date(),
         (hasta - timedelta(microseconds=1)).astimezone(ZONA_HORARIA).date()) for servicio, desde, hasta in filas], ahora)


def servicios_vinculados(negocio_id: str) -> set[str]:
    """Los servicios de ese negocio que tienen a qué responder en su agenda de afuera."""
    with reservas.errores_de_la_base(), sesion() as s:
        return {v.servicio_id for v in conexiones.vinculos(s, negocio_id)}


def _mirar_varios(negocio: Negocio, pedidos: list[tuple[Servicio, date, date]], ahora: datetime) -> dict[str, Mirada]:
    vinculados = servicios_vinculados(negocio.id)
    miradas: dict[str, Mirada] = {}
    caida: Mirada | None = None
    for servicio, desde, hasta in pedidos:
        mirada = caida or mirar(negocio, servicio, desde, hasta, ahora=ahora)
        if mirada.falla is not None and servicio.id in vinculados:  # sin vínculo falla ese servicio solo
            caida = mirada
        miradas[servicio.id] = mirada
    return miradas


def sujeto_a_confirmacion(negocio: Negocio) -> bool:
    """¿El turno se vuelve a mirar en la agenda del negocio justo antes de confirmarlo, porque ella no aparta?"""
    if not fuentes.externa(negocio):
        return False
    try:
        return not fuentes.la(negocio.fuente_agenda).capacidades().provisionales
    except fuentes.FuenteDesconocida:
        return False


# --- La palabra: quién habla con la agenda por una reserva ---


def _tomar_la_palabra(reserva_id: str, momento: datetime, sirve) -> Reserva | None:
    """Marca que se va a hablar con la agenda por esa reserva. None si ya lo está haciendo otro o si «sirve» dice que no
    hace falta."""
    with reservas._transaccion() as s:
        # Con la fila del negocio compartida: panel.guardar la toma entera, así que ve esta marca o termina antes, y en
        # ese caso _al_dia lee la agenda nueva.
        if es_id(reserva_id):
            reservas._compartir_negocio(s, s.scalar(select(Reserva.negocio_id).where(Reserva.id == reserva_id)))
        reserva = reservas._tomar(s, reserva_id)
        if reserva is None or reservas.agenda_ocupada(reserva, momento) or not sirve(reserva):
            return None
        reserva.agenda_en_uso = momento + EN_USO
        s.commit()
    return reserva


def _dejar_la_palabra(reserva_id: str, **cambios) -> None:
    """Terminó de hablar, y lo que quedó (id_externo_agenda)."""
    with reservas._transaccion() as s:
        reserva = reservas._tomar(s, reserva_id)
        if reserva is None:
            return
        reserva.agenda_en_uso = None
        for campo, valor in cambios.items():
            setattr(reserva, campo, valor)
        s.commit()


def _al_dia(negocio: Negocio) -> tuple[Agenda, Conexion]:
    """La agenda del negocio leída con la palabra ya tomada: pudo cambiar desde que se leyó el negocio."""
    ahora = _negocio(negocio.id)
    if ahora is None or not fuentes.externa(ahora):
        raise AgendaCaida(_CAIDA)  # volvió a la propia en este instante: que se pida de nuevo
    return _abrir(ahora)


def _reloj(momento: datetime):
    """La hora, contando desde «momento» lo que va pasando: una vuelta con muchos turnos puede durar más que EN_USO."""
    desde = time.monotonic()
    return lambda: momento + timedelta(seconds=time.monotonic() - desde)


def _pedir(negocio: Negocio, reserva: Reserva, que: str) -> str:
    """apartar o confirmar en la agenda del negocio. Con la palabra tomada y sin transacción. Devuelve el id allá.
    HorarioTomado o AgendaCaida, y nada más: quien llama suelta la reserva con cualquiera de los dos."""
    try:
        with _hablando(negocio.id, que):
            agenda, conexion = _al_dia(negocio)
            turno = TurnoDelPuente.de(reserva)
            id_externo = agenda.apartar(turno, conexion=conexion) if que == "apartar" \
                else agenda.confirmar(reserva.id_externo_agenda, turno, conexion=conexion)
            if not id_externo or len(id_externo) > 200:
                raise ValueError("la agenda no devolvió un id que se pueda guardar")
            return id_externo
    except reservas.BaseOcupada:
        raise AgendaCaida(_CAIDA) from None
    finally:
        olvidar(negocio.id)  # también si falló: pudo haberse anotado igual


# --- Reservar ---


def retener(horario_id: object, nombre: object, telefono: object, email: object = None, *, canal: str,
            ahora: datetime | None = None, **datos) -> ReservaPublica:
    """reservas.retener, con la agenda del negocio en el medio (los mismos parámetros y los mismos errores, más
    AgendaCaida).

    Con la propia, es reservas.retener. Con una externa, primero se ocupa acá y después allá: con seña se aparta (si la
    agenda deja); sin seña se anota firme y recién ahí queda confirmada. Si afuera lo tomó otro, HorarioOcupado; si no
    contesta, AgendaCaida: en los dos casos se suelta. El mismo pedido repetido completa lo que haya quedado a medias."""
    momento = ahora or disponibilidad._ahora()
    negocio, mirada = _mirar_el_horario(horario_id, momento)
    publica = reservas.retener(horario_id, nombre, telefono, email, canal=canal, ahora=momento, agenda=mirada, **datos)
    if not mirada.externa or publica.estado != "retenida" or publica.oferta:
        return publica
    return _anotar(publica, negocio, mirada, momento)


def _mirar_el_horario(horario_id: object, momento: datetime) -> tuple[Negocio | None, Mirada]:
    try:
        servicio_id, _recurso, inicio = leer_horario_id(horario_id)
    except HorarioInvalido:
        return None, PROPIA  # reservas.retener da el error de siempre
    with reservas.errores_de_la_base(), sesion() as s:
        servicio = s.get(Servicio, servicio_id)
        negocio = s.get(Negocio, servicio.negocio_id) if servicio else None
    if negocio is None:
        return None, PROPIA
    dia = inicio.astimezone(ZONA_HORARIA).date()
    return negocio, mirar(negocio, servicio, dia, dia, ahora=momento, fresco=True)


def _anotar(publica: ReservaPublica, negocio: Negocio, mirada: Mirada, momento: datetime) -> ReservaPublica:
    con_sena = publica.servicio.sena > 0
    if con_sena and not mirada.provisionales:
        return publica  # no se puede apartar: se vuelve a mirar al llegar el pago (antes_de_confirmar)
    reserva = _tomar_la_palabra(publica.reserva_id, momento, lambda r: (
        r.estado == "retenida" and r.vence > momento and r.sena_vista is None
        and (not con_sena or r.id_externo_agenda is None)))
    if reserva is None:  # ya estaba anotada, o la está anotando otro pedido igual
        if con_sena and _sin_apartar(publica.reserva_id, momento):
            raise AgendaEnUso(_ESPERA)  # todavía puede resultar ocupado: sin link para pagar hasta que se sepa
        return reservas.publicar_por_id(publica.reserva_id, ahora=momento, ya_existia=publica.ya_existia)
    try:
        id_externo = _pedir(negocio, reserva, "apartar" if con_sena else "confirmar")
    except HorarioTomado:
        reservas.cancelar_sin_link(reserva.id, ahora=momento)
        _dejar_la_palabra(reserva.id)
        raise HorarioOcupado(reservas._NO_LIBRE) from None
    except AgendaCaida:
        # Pudo haberse anotado igual (se cortó la respuesta): lo encuentra y lo saca la conciliación (_del_puente).
        reservas.cancelar_sin_link(reserva.id, ahora=momento)
        _dejar_la_palabra(reserva.id)
        raise
    _dejar_la_palabra(reserva.id, id_externo_agenda=id_externo)
    if con_sena:
        return publica
    try:
        return reservas.terminar_sin_sena(reserva.id, ahora=momento, ya_existia=publica.ya_existia)
    except disponibilidad.ErrorDeConsulta:
        soltar_pendientes(negocio.id, ahora=momento)
        raise


def _sin_apartar(reserva_id: str, momento: datetime) -> bool:
    with reservas.errores_de_la_base(), sesion() as s:
        r = s.get(Reserva, reserva_id)
        return reservas._estado_visible(r, momento) == "retenida" and r.sena_vista is None and r.id_externo_agenda is None


class _NoEstaba(Exception):
    """Nadie había tomado todavía esa oferta."""


def tomar_oferta_sin_sena(oferta_id: str, horario_id: str, nombre: str, telefono: str, email: str | None, *, canal: str,
                          ahora: datetime, codigo: str) -> ReservaPublica:
    """La persona de la lista de espera toma un turno sin seña: reservas.retener con «oferta». Con una agenda externa,
    antes se anota firme allá el lugar que ya tenía apartado: si no contesta, AgendaCaida y la oferta sigue guardada."""
    def retener_(**mas) -> ReservaPublica:
        return reservas.retener(horario_id, nombre, telefono, email, canal=canal, ahora=ahora, codigo=codigo,
                                oferta=oferta_id, **mas)

    with reservas.errores_de_la_base(), sesion() as s:
        oferta = s.get(Reserva, oferta_id)
        negocio = s.get(Negocio, oferta.negocio_id)
    if not fuentes.externa(negocio):
        return retener_()
    try:
        return retener_(no_retener=_NoEstaba())  # si ya la tomó, la misma reserva: no se habla con la agenda
    except _NoEstaba:
        pass
    reserva = _tomar_la_palabra(oferta_id, ahora, lambda r: r.estado in ("retenida", "vencida"))
    if reserva is None:
        with reservas.errores_de_la_base(), sesion() as s:
            viva = reservas.agenda_ocupada(s.get(Reserva, oferta_id), ahora)
        if viva:
            raise AgendaEnUso(_ESPERA)
        return retener_(agenda=Mirada(externa=True, falla=_CAIDA))  # el error de una oferta que ya no está
    try:
        id_externo = _pedir(negocio, reserva, "confirmar")
    except HorarioTomado:
        reservas.soltar_oferta_tomada_afuera(oferta_id)
        reservas.se_libero(negocio.id, ahora=ahora)
        raise HorarioOcupado(reservas._NO_LIBRE) from None
    except AgendaCaida:
        _dejar_la_palabra(oferta_id)
        raise
    _dejar_la_palabra(oferta_id, id_externo_agenda=id_externo)
    try:
        return retener_(agenda=Mirada(externa=True, firme=id_externo))
    except disponibilidad.ErrorDeConsulta:
        soltar_pendientes(negocio.id, ahora=ahora)  # si la oferta sigue viva, no la toca
        raise


# --- La seña ---


def antes_de_confirmar(reserva_id: str, pago_id: str, *, monto: int, pagado: datetime, ahora: datetime) -> str | None:
    """Lo llama pagos/flujo.py con un pago ya verificado, justo antes de reservas.registrar_pago: asegura el horario en la
    agenda del negocio. No confirma nada.

    None: seguir con registrar_pago (siempre, con la agenda propia; o el horario ya es firme afuera; o registrar_pago va a
    decir que no hay turno). «conflicto»: afuera ya era de otro, y quedó anotado y avisado. AgendaCaida: la agenda no
    contesta; el lugar queda guardado acá y se reintenta como cualquier aviso de pago."""
    with reservas.errores_de_la_base(), sesion() as s:
        reserva = s.get(Reserva, reserva_id)
        negocio = s.get(Negocio, reserva.negocio_id) if reserva else None
    if negocio is None or not fuentes.externa(negocio):
        return None
    reserva = reservas.guardar_lugar_pagado(reserva_id, pago_id, pagado=pagado, en_uso=ahora + EN_USO, ahora=ahora)
    if reserva is None:
        return None
    try:
        id_externo = _pedir(negocio, reserva, "confirmar")
    except HorarioTomado:
        return reservas.registrar_conflicto(reserva_id, pago_id, monto=monto, pagado=pagado, ahora=ahora)
    except AgendaCaida:
        _dejar_la_palabra(reserva_id)
        raise
    _dejar_la_palabra(reserva_id, id_externo_agenda=id_externo)
    return None


# --- Soltar ---


def _hay_que_soltar(momento: datetime):
    """Reservas que ya no viven y siguen anotadas afuera. Una con la seña ya pagada que espera a la agenda, no: su lugar
    es de ella hasta que se sepa."""
    return and_(Reserva.id_externo_agenda.is_not(None),
                or_(Reserva.agenda_en_uso.is_(None), Reserva.agenda_en_uso <= momento),
                or_(Reserva.estado.in_(("cancelada", "conflicto")),
                    and_(Reserva.sena_vista.is_(None),
                         or_(Reserva.estado == "vencida",
                             and_(Reserva.estado == "retenida", Reserva.vence <= momento)))))


def soltar_pendientes(negocio_id: str, *, ahora: datetime | None = None) -> int:
    """Saca de la agenda externa los turnos de las reservas que vencieron o se cancelaron. Devuelve cuántos. Nunca
    levanta: lo que no se pudo sacar queda para la próxima (la conciliación, como mucho)."""
    momento = ahora or disponibilidad._ahora()
    reloj = _reloj(momento)
    try:
        negocio = _negocio(negocio_id)
        if negocio is None or not fuentes.externa(negocio):
            return 0
        with reservas.errores_de_la_base(), sesion() as s:
            ids = s.scalars(select(Reserva.id).where(Reserva.negocio_id == negocio_id, _hay_que_soltar(momento))
                            .order_by(Reserva.inicio, Reserva.id).limit(POR_VUELTA)).all()
        sueltas = 0
        for reserva_id in ids:
            if not _soltar(negocio, reserva_id, reloj()):
                break  # la agenda no contesta: no se espera por cada una
            sueltas += 1
        return sueltas
    except Exception as error:  # noqa: BLE001
        registro.warning("Reservas: no se pudo soltar en la agenda del negocio %s (%s)", negocio_id, type(error).__name__)
        return 0


def _soltar(negocio: Negocio, reserva_id: str, momento: datetime) -> bool:
    reserva = _tomar_la_palabra(reserva_id, momento, lambda r: r.id_externo_agenda is not None and (
        r.estado in ("cancelada", "conflicto")
        or r.sena_vista is None and reservas._estado_visible(r, momento) == "vencida"))
    if reserva is None:
        return True  # la soltó otro, o la está usando un pago que llegó recién
    try:
        with _hablando(negocio.id, "liberar"):
            agenda, conexion = _al_dia(negocio)
            agenda.liberar(reserva.id_externo_agenda, conexion=conexion)
    except (AgendaCaida, reservas.BaseOcupada):
        _dejar_la_palabra(reserva_id)
        return False
    finally:
        olvidar(negocio.id)
    _dejar_la_palabra(reserva_id, id_externo_agenda=None)
    return True


# --- La lista de espera ---


def apartar_oferta(oferta_id: str, *, ahora: datetime) -> bool | None:
    """El turno que se le acaba de guardar a alguien de la lista de espera se aparta también afuera, y recién ahí se le
    avisa. True si salió; None si afuera ya era de otro (se mira de nuevo); False si la agenda no contesta (se deja para
    la próxima pasada). Si no salió, la espera vuelve a su lugar y a la persona no le llega nada."""
    reserva = _tomar_la_palabra(oferta_id, ahora, lambda r: r.estado == "retenida" and r.id_externo_agenda is None)
    if reserva is None:
        return None
    try:
        id_externo = _pedir(_negocio(reserva.negocio_id), reserva, "apartar")
    except HorarioTomado:
        _deshacer_oferta(oferta_id)
        return None
    except AgendaCaida:
        _deshacer_oferta(oferta_id)
        return False
    with reservas._transaccion() as s:
        reserva = reservas._tomar(s, oferta_id)
        reserva.id_externo_agenda, reserva.agenda_en_uso = id_externo, None
        if reserva.estado == "retenida" and reserva.vence > ahora:
            avisos.anotar_oferta(s, reserva, ahora=ahora)
        s.commit()
    return True


def _deshacer_oferta(oferta_id: str) -> None:
    """La persona nunca se enteró: la marca es que venció cuando se creó, y así ese horario se le puede ofrecer después."""
    with reservas._transaccion() as s:
        oferta = reservas._tomar(s, oferta_id)
        oferta.agenda_en_uso = None
        if oferta.estado in ("retenida", "vencida") and oferta.sena_vista is None:
            oferta.estado, oferta.vence = "vencida", oferta.creado
            s.flush()
            s.execute(delete(Bloque).where(Bloque.reserva_id == oferta.id))
            s.execute(update(Espera).where(Espera.id == oferta.espera_id, Espera.estado == "ofrecida")
                      .values(estado="activa").execution_options(synchronize_session=False))
        s.commit()


def _deshacer_las_que_nadie_supo(negocio_id: str, momento: datetime) -> bool:
    """Ofertas guardadas cuyo mail nunca se anotó y por las que ya nadie habla: el proceso se cortó justo antes de
    apartarlas o de avisar. Se deshacen, y la persona vuelve a su lugar en la lista."""
    with reservas.errores_de_la_base(), sesion() as s:
        ids = s.scalars(select(Reserva.id).where(
            Reserva.negocio_id == negocio_id, Reserva.espera_id.is_not(None), Reserva.confirmada_en.is_(None),
            Reserva.estado.in_(("retenida", "vencida")), Reserva.vence > Reserva.creado, Reserva.sena_vista.is_(None),
            Reserva.creado > momento - timedelta(days=1), Reserva.creado <= momento - EN_USO,
            or_(Reserva.agenda_en_uso.is_(None), Reserva.agenda_en_uso <= momento),
            ~exists().where(Envio.reserva_id == Reserva.id, Envio.tipo == avisos.OFERTA)).order_by(Reserva.id)).all()
    for oferta_id in ids:
        _deshacer_oferta(oferta_id)
    return bool(ids)


# --- La conciliación ---


_ultima_vuelta: datetime | None = None


def tarea_periodica(*, ahora: datetime | None = None) -> int | None:
    """Cada 5 minutos, como mucho (la llama el ciclo de la app): concilia los negocios que usan una agenda externa.
    Devuelve cuántos; None si no tocaba."""
    global _ultima_vuelta
    momento = ahora or disponibilidad._ahora()
    if _ultima_vuelta is not None and momento - _ultima_vuelta < CADA:
        return None
    _ultima_vuelta = momento
    with reservas.errores_de_la_base(), sesion() as s:
        negocios = s.scalars(select(Negocio).where(Negocio.fuente_agenda != fuentes.POR_DEFECTO).order_by(Negocio.id)).all()
    return sum(conciliar(negocio.id, ahora=ahora) for negocio in negocios if fuentes.externa(negocio))


def conciliar(negocio_id: str, *, ahora: datetime | None = None) -> bool:
    """Pone de acuerdo al puente con la agenda externa de un negocio. Repetirla no cambia nada. Nunca levanta. Devuelve si
    pudo leer la agenda.

    1. Deshace las ofertas que quedaron a medias y saca de allá lo que ya no vive acá.
    2. Lee los cambios. Un turno confirmado que allá desapareció o se movió queda marcado para que lo revise el negocio,
       con un aviso: nunca se cancela solo. Si vuelve a su lugar, la marca se va.
    3. Anota lo confirmado que falta. Después de leer: así se reconoce lo que ya estaba allá con el número de la reserva, y
       un turno que no se pueda anotar no frena lo demás.
    4. Si algo cambió, la lista de espera mira de nuevo: un horario que se liberó allá se ofrece como cualquier otro."""
    momento = ahora or disponibilidad._ahora()
    reloj = _reloj(momento)
    try:
        negocio = _negocio(negocio_id)
        if negocio is None or not fuentes.externa(negocio):
            return False
        a_medias = _deshacer_las_que_nadie_supo(negocio_id, momento)
        soltar_pendientes(negocio_id, ahora=momento)
        hubo = _leer_cambios(negocio, momento) or a_medias
        _anotar_las_que_faltan(negocio, momento, reloj)
    except AgendaCaida as error:  # ya quedó en el log
        _no_se_pudo_leer(negocio_id, momento, sin_permiso=isinstance(error, AgendaSinPermiso))
        return False
    except Exception as error:  # noqa: BLE001
        registro.warning("Reservas: falló la conciliación de la agenda del negocio %s (%s)", negocio_id,
                         type(error).__name__)
        return False
    hubo |= _se_pudo_leer(negocio, momento)
    if hubo:
        olvidar(negocio_id)
        reservas.se_libero(negocio_id, ahora=ahora)
    return True


def _no_se_pudo_leer(negocio_id: str, momento: datetime, *, sin_permiso: bool) -> None:
    """La conciliación no pudo leer la agenda. Si es el permiso, o si ya van PAUSA_SIN_RESPUESTA sin poder, el negocio
    queda en pausa y se le avisa al dueño, una vez. Nunca levanta."""
    try:
        with reservas._transaccion() as s:
            negocio = s.scalars(select(Negocio).where(Negocio.id == negocio_id).with_for_update()).first()
            if negocio is None or not fuentes.externa(negocio):
                return
            if negocio.agenda_falla_desde is None:
                negocio.agenda_falla_desde = momento
            motivo = SIN_PERMISO if sin_permiso else SIN_RESPUESTA \
                if momento - negocio.agenda_falla_desde >= PAUSA_SIN_RESPUESTA else None
            # De «no responde» a «sin permiso» se avisa de nuevo: ahora tiene algo que hacer. Al revés, no.
            if motivo is not None and negocio.agenda_pausa_motivo not in (motivo, SIN_PERMISO):
                negocio.agenda_pausa, negocio.agenda_pausa_motivo = momento, motivo
                avisos.anotar(s, negocio.id, f"agenda_{motivo}", ahora=momento)
            s.commit()
    except Exception as error:  # noqa: BLE001
        registro.warning("Reservas: no se pudo anotar la falla de la agenda del negocio %s (%s)", negocio_id,
                         type(error).__name__)
        return
    olvidar(negocio_id)


def _se_pudo_leer(negocio: Negocio, momento: datetime) -> bool:
    """La conciliación leyó la agenda: si venía fallando, ya no; si estaba en pausa, sale y se le avisa al dueño. Devuelve
    si estaba en pausa. Nunca levanta: si no se pudo anotar, lo hace la vuelta que sigue."""
    if negocio.agenda_falla_desde is None and negocio.agenda_pausa is None:
        return False
    try:
        with reservas._transaccion() as s:
            ahora = s.scalars(select(Negocio).where(Negocio.id == negocio.id).with_for_update()).first()
            estaba = ahora is not None and ahora.agenda_pausa is not None
            if ahora is not None:
                ahora.agenda_falla_desde = ahora.agenda_pausa = ahora.agenda_pausa_motivo = None
                if estaba:
                    avisos.anotar(s, ahora.id, "agenda_volvio", ahora=momento)
            s.commit()
    except Exception as error:  # noqa: BLE001
        registro.warning("Reservas: no se pudo sacar de la pausa a la agenda del negocio %s (%s)", negocio.id,
                         type(error).__name__)
        return False
    return estaba


def _confirmadas_por_venir(negocio_id: str, momento: datetime):
    return (Reserva.negocio_id == negocio_id, Reserva.estado == "confirmada", Reserva.inicio > momento)


def _anotar_las_que_faltan(negocio: Negocio, momento: datetime, reloj) -> None:
    """Las confirmadas que no están afuera: las de antes de conectar la agenda, o de cargar otra cuenta. La que no se puede
    anotar (el horario es de otro, o su servicio no está vinculado) queda para revisar, y se intenta en cada vuelta."""
    with reservas.errores_de_la_base(), sesion() as s:
        vinculadas = Conexion(negocio.id, {}, conexiones.vinculos(s, negocio.id))
        filas = s.execute(select(Reserva.id, Reserva.servicio_id, Reserva.recurso_id).where(
            *_confirmadas_por_venir(negocio.id, momento), Reserva.id_externo_agenda.is_(None))
            # Primero las que nunca se intentaron: las que ya chocaron no les pueden sacar el lugar.
            .order_by(Reserva.agenda_revisar.is_not(None), Reserva.inicio, Reserva.id)).all()
    ids = []
    for fila in filas:
        if vinculadas.externo_de(fila.servicio_id, fila.recurso_id) is None:
            _marcar(fila.id, momento)
        else:
            ids.append(fila.id)
    fallas = 0
    for reserva_id in ids[:POR_VUELTA]:
        reserva = _tomar_la_palabra(reserva_id, reloj(),
                                    lambda r: r.estado == "confirmada" and r.id_externo_agenda is None)
        if reserva is None:
            continue
        try:
            id_externo = _pedir(negocio, reserva, "confirmar")
        except HorarioTomado:
            _dejar_la_palabra(reserva_id)
            _marcar(reserva_id, momento)
            continue
        except AgendaCaida:
            _dejar_la_palabra(reserva_id)
            fallas += 1
            if fallas >= FALLAS_SEGUIDAS:
                return  # no contesta: las demás, en la vuelta que viene
            continue
        fallas = 0
        _dejar_la_palabra(reserva_id, id_externo_agenda=id_externo, agenda_revisar=None)


def _leer_cambios(negocio: Negocio, momento: datetime) -> bool:
    # Antes de leer: una reserva que se anota mientras se lee puede no estar en la respuesta, y no es que falte.
    with reservas.errores_de_la_base(), sesion() as s:
        propias = {fila.id_externo_agenda: fila for fila in s.execute(
            select(Reserva.id, Reserva.id_externo_agenda, Reserva.inicio, Reserva.agenda_revisar).where(
                *_confirmadas_por_venir(negocio.id, momento), Reserva.id_externo_agenda.is_not(None)))}
    with _hablando(negocio.id, "conciliar"):
        agenda, conexion = _abrir(negocio)
        try:
            cambios = agenda.cambios_desde(negocio.agenda_cursor, conexion=conexion)
        except CursorVencido:
            cambios = agenda.cambios_desde(None, conexion=conexion)
        vistos: set[str] = set()
        falta_mirar = False
        # De cada turno vale cómo quedó: si lo movieron y lo devolvieron a su hora, no pasó nada.
        for turno in {t.id_externo: t for t in cambios.turnos}.values():
            vistos.add(turno.id_externo)
            if turno.id_externo in propias:
                fila = propias[turno.id_externo]
                if turno.que_paso is QuePaso.BORRADO or turno.inicio != fila.inicio:
                    _marcar(fila.id, momento, turno.id_externo)
                elif fila.agenda_revisar is not None:
                    _desmarcar(fila.id)
            elif turno.que_paso is not QuePaso.BORRADO:
                que = _del_puente(negocio.id, turno, momento)
                if que == "soltar":
                    agenda.liberar(turno.id_externo, conexion=conexion)
                falta_mirar |= que == "esperar"
        if cambios.completo:
            for id_externo, fila in propias.items():
                if id_externo not in vistos:
                    _marcar(fila.id, momento, id_externo)
    if cambios.cursor != negocio.agenda_cursor and not falta_mirar:
        with reservas._transaccion() as s:
            # Solo si nadie cambió la conexión mientras tanto: el cursor de otra cuenta no sirve.
            s.execute(update(Negocio).where(
                Negocio.id == negocio.id, Negocio.fuente_agenda == negocio.fuente_agenda,
                Negocio.agenda_conexion_cifrada.is_(None) if negocio.agenda_conexion_cifrada is None
                else Negocio.agenda_conexion_cifrada == negocio.agenda_conexion_cifrada)
                .values(agenda_cursor=cambios.cursor).execution_options(synchronize_session=False))
            s.commit()
    return cambios.completo or bool(cambios.turnos) or cambios.otros


def _del_puente(negocio_id: str, turno: TurnoAfuera, momento: datetime) -> str | None:
    """Un turno de allá con el número de una reserva del puente que acá no lo tiene anotado: se cortó la respuesta, o el
    proceso, justo al anotarlo. Si la reserva vive, se lo anota ahora (y se soltará cuando corresponda). «soltar» si ya no
    vive; «esperar» si alguien está hablando por ella: se vuelve a leer desde el mismo cursor.

    Uno con el número de una reserva que no está en esta base no se toca: no se sabe de quién es."""
    if not es_id(turno.reserva_id):
        return None
    with reservas._transaccion() as s:
        reserva = reservas._tomar(s, turno.reserva_id)
        if reserva is None or reserva.negocio_id != negocio_id:
            return None
        if reservas.agenda_ocupada(reserva, momento):
            return "esperar"
        # Una oferta que se tomó le pasa su turno a la reserva nueva: allá puede seguir con el número de la oferta.
        if s.scalar(select(Reserva.id).where(Reserva.negocio_id == negocio_id,
                                             Reserva.id_externo_agenda == turno.id_externo).limit(1)) is not None:
            return None
        vive = reservas._estado_visible(reserva, momento) in ("retenida", "confirmada") or (
            reserva.sena_vista is not None and reserva.estado in ("retenida", "vencida"))
        if not vive and reserva.espera_id is not None:
            # La oferta que se tomó, con otra cuenta recién cargada: allá sigue con su número y es de la reserva nueva.
            tomada = s.scalars(select(Reserva).where(
                Reserva.espera_id == reserva.espera_id, Reserva.id != reserva.id, Reserva.estado == "confirmada",
                Reserva.recurso_id == reserva.recurso_id, Reserva.inicio == turno.inicio,
                Reserva.id_externo_agenda.is_(None)).with_for_update(key_share=True)).first()
            if tomada is not None:
                tomada.id_externo_agenda, tomada.agenda_revisar = turno.id_externo, None
                s.commit()
                return None
        if not vive:
            return None if reserva.estado in ("asistio", "ausente") else "soltar"
        if reserva.id_externo_agenda is None and turno.inicio == reserva.inicio:
            reserva.id_externo_agenda, reserva.agenda_revisar = turno.id_externo, None
            s.commit()
    return None


def _marcar(reserva_id: str, momento: datetime, id_externo: str | None = None) -> None:
    """La reserva queda para revisar y el negocio recibe un aviso, una sola vez por marca."""
    with reservas._transaccion() as s:
        reserva = reservas._tomar(s, reserva_id)
        if reserva is None or reserva.estado != "confirmada" or reserva.agenda_revisar is not None \
                or reserva.id_externo_agenda != id_externo:
            return
        reserva.agenda_revisar = momento
        avisos.anotar(s, reserva.negocio_id, "turno_para_revisar", reserva_id=reserva.id, ahora=momento)
        s.commit()


def _desmarcar(reserva_id: str) -> None:
    with reservas._transaccion() as s:
        s.execute(update(Reserva).where(Reserva.id == reserva_id)
                  .values(agenda_revisar=None).execution_options(synchronize_session=False))
        s.commit()


# --- Los avisos de la agenda ---


def recibir_aviso(fuente: str, *, query: dict, encabezados: dict, cuerpo: bytes,
                  ahora: datetime | None = None) -> tuple[int, str | None]:
    """Valida el aviso. Devuelve (código HTTP, negocio para conciliar o None). El aviso no cambia nada: dispara la misma
    lectura que la conciliación, después de responder."""
    if fuente not in fuentes.FUENTES:
        return 404, None
    try:
        aviso = fuentes.la(fuente).leer_aviso(encabezados, cuerpo, query=query, ahora=ahora or disponibilidad._ahora())
    except NoSoportado:
        return 404, None
    except FaltaConfigurar:
        return 503, None
    except FirmaInvalida:
        return 401, None
    if aviso is None:
        return 200, None
    negocio = _negocio(aviso.negocio_id)
    suyo = negocio is not None and negocio.fuente_agenda == fuente and fuentes.externa(negocio)
    return 200, aviso.negocio_id if suyo else None
