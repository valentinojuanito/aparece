"""De dónde vienen las reservas y cuántas se concretan: «via», los contadores y las métricas del panel (día 6).

- via: solo en las reservas de la web, de qué link llegó la persona (qr, instagram, google, whatsapp_link, link u otro). La
  pone el código a partir del parámetro «via» de la dirección de /reservar: lo que no está en la lista queda «otro» y,
  sin parámetro, «link». Por MCP queda vacía. Es una pista para contar, nunca un permiso: no cambia límites, precios,
  estados ni nada del recorrido, igual que el canal de origen (decisiones.md, día 2 y día 6).
- Contadores (res_contadores): cuántas «visitas» (la página /reservar cargó los servicios de un negocio, con su via) y
  cuántas «busquedas» (un agente pidió ver_horarios, con su canal) hubo por día de Argentina. Solo números: nada de IP,
  teléfono, user agent ni texto del cliente. Se suman con un upsert atómico; si la tabla falla, se anota en el log y
  la página o la búsqueda siguen igual.
- La lista de espera (espera.py): cuántas personas se anotaron, cuántas ofertas salieron, cuántos turnos se recuperaron
  (una oferta que terminó en una reserva confirmada) y cuánta seña entró por esos turnos. Una oferta que nadie tomó no
  es una reserva que alguien hizo: no cuenta en «reservas» ni en «vencidas sin pagar».
- calcular: las métricas del panel (GET /api/reservas/admin/metricas), por canal y via. El demo y los negocios
  marcados como prueba quedan afuera salvo que se pidan, y aun así van en filas y totales aparte (de_prueba = true).

Nada de esto confirma, retiene ni cancela una reserva: solo lee y cuenta.
"""

import csv
import io
import logging
import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select, text

from ..db import sesion
from . import disponibilidad, faltas
from .clientes import CANALES
from .disponibilidad import DatoInvalido, NoExiste, es_id
from .modelos import ZONA_HORARIA, Contador, Envio, Espera, Negocio, Pago, Recurso, Regla, Reserva

# De qué link vino una reserva de la web. Lista fija: lo que no está acá se guarda como «otro».
VIAS = ("qr", "instagram", "google", "whatsapp_link", "link", "otro")
# Sin parámetro «via», la persona llegó por el link común (el que el negocio pasó a mano, sin marcar).
VIA_SIN_PARAMETRO = "link"
PASOS = ("visita", "busqueda", "busqueda_red")
# El rango más largo que se puede pedir de una vez, en días (un año, contando el 29 de febrero).
DIAS_MAXIMOS = 366
# Sin fechas: los últimos 30 días, hoy incluido.
DIAS_POR_DEFECTO = 30

_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")

registro = logging.getLogger(__name__)


def via_para(canal: str, via: object) -> str:
    """La via que se guarda: de VIAS para la web («link» si no vino, «otro» si no es de la lista); vacía si no es web.

    Lo que manda la persona no se guarda nunca tal cual: solo sirve para elegir un valor de la lista.
    """
    if canal != "web":
        return ""
    if via is None:
        return VIA_SIN_PARAMETRO
    texto = via.strip().lower() if isinstance(via, str) else None
    if texto == "":
        return VIA_SIN_PARAMETRO
    return texto if texto in VIAS else "otro"


# --- Contadores ---


def contar(paso: str, negocio_id: str, canal: str, via: str = "", *, ahora: datetime | None = None) -> None:
    """Suma 1 al contador de ese día (de Argentina), negocio, canal, via y paso.

    Valores fuera de las listas fijas: ValueError (es un error de programación, no de quien pide). Si la base falla,
    lo anota en el log, sin datos de nadie, y sigue: contar nunca frena una página ni una búsqueda.
    """
    contar_varios(paso, (negocio_id,), canal, via, ahora=ahora)


def contar_varios(paso: str, negocio_ids, canal: str, via: str = "", *, ahora: datetime | None = None) -> None:
    """contar(), para varios negocios de una vez: el buscador entre negocios suma 1 a «busqueda_red» por cada negocio
    que salió como opción (una búsqueda sin opciones no tiene a qué negocio anotarse y no suma nada). Solo números: de
    lo que escribió la persona no se guarda nada."""
    if paso not in PASOS:
        raise ValueError(f"paso desconocido: {paso!r}")
    if canal not in CANALES:
        raise ValueError(f"canal desconocido: {canal!r}")
    if via not in (VIAS if canal == "web" else ("",)):
        raise ValueError(f"via desconocida para el canal {canal}: {via!r}")
    ids = sorted(set(negocio_ids))  # siempre en el mismo orden: dos búsquedas juntas no se traban entre ellas
    if not ids:
        return
    fecha = (ahora or disponibilidad._ahora()).astimezone(ZONA_HORARIA).date()
    try:
        if len(ids) == 1:
            _sumar(fecha, ids[0], canal, via, paso)
        else:
            _sumar_varios(fecha, ids, canal, via, paso)
    except Exception as error:  # noqa: BLE001  (contar es lo de menos: la página sigue)
        registro.warning("Reservas: no se pudo contar una %s (%s)", paso, type(error).__name__)


def _sumar(fecha: date, negocio_id: str, canal: str, via: str, paso: str) -> None:
    _sumar_varios(fecha, [negocio_id], canal, via, paso)


def _sumar_varios(fecha: date, negocio_ids: list[str], canal: str, via: str, paso: str) -> None:
    """INSERT … ON CONFLICT DO UPDATE SET cantidad = cantidad + 1: atómico en SQLite y en Postgres, sin leer antes."""
    tabla = Contador.__table__
    with sesion() as s:
        dialecto = s.get_bind().dialect.name
        if dialecto == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
            # Contar es lo de menos: si la fila está tomada mucho rato, mejor perder una visita que demorar la página.
            s.execute(text("SET LOCAL statement_timeout = 2000"))
        elif dialecto == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        else:
            raise RuntimeError(f"base sin upsert conocido: {dialecto}")
        pedido = insert(tabla).values([dict(fecha=fecha, negocio_id=negocio_id, canal=canal, via=via, paso=paso,
                                            cantidad=1) for negocio_id in negocio_ids])
        pedido = pedido.on_conflict_do_update(
            index_elements=[tabla.c.fecha, tabla.c.negocio_id, tabla.c.canal, tabla.c.via, tabla.c.paso],
            set_={"cantidad": tabla.c.cantidad + pedido.excluded.cantidad})
        s.execute(pedido)
        s.commit()


# --- Métricas del panel ---


class FilaDeMetricas(BaseModel):
    """Los números de un canal y una via (o el total). Las reservas se cuentan por el día en que se hicieron."""
    canal: str = Field(description="claude, chatgpt, gemini, web, whatsapp, otro o «total».")
    via: str = Field(description="Solo en la web: qr, instagram, google, whatsapp_link, link u otro. Vacía en el resto.")
    de_prueba: bool = Field(description="true: números del demo o de negocios marcados como prueba. No sumar a los "
                                        "reales.")
    visitas: int = Field(description="Veces que la página para reservar cargó los servicios del negocio.")
    busquedas: int = Field(description="Veces que un agente pidió los horarios libres (ver_horarios).")
    reservas: int = Field(description="Reservas hechas en el rango, en cualquier estado.")
    retenidas: int = Field(description="De esas, las que pidieron seña (empezaron retenidas, esperando el pago).")
    confirmadas: int = Field(description="Las que llegaron a confirmadas (sin seña, al reservar; con seña, al pagarla), "
                                         "aunque después se hayan cancelado o se haya marcado la asistencia.")
    vencidas_sin_pagar: int = Field(description="Retenidas cuya seña no se pagó a tiempo.")
    canceladas: int
    asistio: int = Field(description="Turnos que el negocio marcó como «asistió».")
    ausente: int = Field(description="Turnos que el negocio marcó como «faltó».")
    senas_cobradas: int = Field(description="Pagos de seña aprobados por Mercado Pago (en la cuenta del negocio).")
    senas_pesos: int = Field(description="La suma de esas señas, en pesos.")
    porcentaje_retenidas_confirmadas: float | None = Field(
        description="De las retenidas, qué porcentaje se confirmó (pagó la seña). null si no hubo retenidas.")
    minutos_promedio_retener_a_confirmar: float | None = Field(
        description="Entre las retenidas que se confirmaron, minutos promedio entre reservar y confirmar. null si no "
                    "hubo ninguna.")
    fuera_de_horario: int = Field(description="Reservas hechas en un momento en que el negocio no atiende (según sus "
                                              "horarios semanales de hoy).")
    esperas: int = Field(0, description="Personas que se anotaron en la lista de espera en el rango y confirmaron su "
                                        "email (por el canal en que se anotaron; sin via).")
    ofertas_mandadas: int = Field(0, description="Avisos de «se liberó un turno» que salieron a alguien de la lista de "
                                                 "espera.")
    turnos_recuperados: int = Field(0, description="Turnos que se liberaron, se le ofrecieron a alguien de la lista de "
                                                   "espera y quedaron confirmados. Ya están contados en «reservas» y "
                                                   "en «confirmadas».")
    senas_recuperadas_pesos: int = Field(0, description="Las señas de esos turnos recuperados, en pesos (cobradas en "
                                                        "la cuenta del negocio). Ya están contadas en senas_pesos.")


class NegocioDeLasMetricas(BaseModel):
    id: str
    nombre: str
    de_prueba: bool = Field(description="Demo o marcado como prueba.")


class FaltasDelNegocio(faltas.Faltas):
    negocio_id: str
    nombre: str
    de_prueba: bool = Field(description="Demo o marcado como prueba.")


class Metricas(BaseModel):
    desde: str = Field(description="Primer día, AAAA-MM-DD (Argentina), incluido.")
    hasta: str = Field(description="Último día, AAAA-MM-DD (Argentina), incluido.")
    negocio_id: str | None
    incluye_demo_y_prueba: bool
    negocios: list[NegocioDeLasMetricas] = Field(description="Los negocios que entran en la cuenta.")
    filas: list[FilaDeMetricas] = Field(description="Una por canal y via con algo para contar.")
    totales: list[FilaDeMetricas] = Field(description="El total de los reales y, aparte, el de los de prueba.")
    faltas: list[FaltasDelNegocio] = Field(description="La tasa de faltas por semana de cada negocio, desde su alta (no "
                                                       "depende de «desde» ni de «hasta»). No va en la planilla.")
    avisos: list[str]


class _Suma:
    """Lo que se va juntando de una fila, con lo necesario para el porcentaje y el promedio."""

    def __init__(self) -> None:
        self.n: dict[str, int] = defaultdict(int)
        self.retenidas_confirmadas = 0
        self.minutos = 0.0

    def sumar(self, otra: "_Suma") -> None:
        for clave, valor in otra.n.items():
            self.n[clave] += valor
        self.retenidas_confirmadas += otra.retenidas_confirmadas
        self.minutos += otra.minutos

    def fila(self, canal: str, via: str, de_prueba: bool) -> FilaDeMetricas:
        n = self.n
        retenidas = n["retenidas"]
        porcentaje = round(100 * self.retenidas_confirmadas / retenidas, 1) if retenidas else None
        promedio = round(self.minutos / self.retenidas_confirmadas, 1) if self.retenidas_confirmadas else None
        return FilaDeMetricas(
            canal=canal, via=via, de_prueba=de_prueba, visitas=n["visitas"], busquedas=n["busquedas"],
            reservas=n["reservas"], retenidas=retenidas, confirmadas=n["confirmadas"],
            vencidas_sin_pagar=n["vencidas_sin_pagar"], canceladas=n["canceladas"], asistio=n["asistio"],
            ausente=n["ausente"], senas_cobradas=n["senas_cobradas"], senas_pesos=n["senas_pesos"],
            porcentaje_retenidas_confirmadas=porcentaje, minutos_promedio_retener_a_confirmar=promedio,
            fuera_de_horario=n["fuera_de_horario"], esperas=n["esperas"], ofertas_mandadas=n["ofertas_mandadas"],
            turnos_recuperados=n["turnos_recuperados"], senas_recuperadas_pesos=n["senas_recuperadas_pesos"])


def _leer_fecha(valor: str | None, nombre: str) -> date | None:
    if valor is None:
        return None
    if not isinstance(valor, str) or not _FECHA.fullmatch(valor):
        raise DatoInvalido(f"«{nombre}» tiene que ser un día con la forma AAAA-MM-DD.")
    try:
        return date.fromisoformat(valor)
    except ValueError:
        raise DatoInvalido(f"«{nombre}» no es un día que exista.") from None


def rango(desde: str | None, hasta: str | None, *, ahora: datetime | None = None) -> tuple[date, date]:
    """Los días pedidos. Sin «hasta», hoy (Argentina); sin «desde», los 30 días que terminan en «hasta»."""
    hoy = (ahora or disponibilidad._ahora()).astimezone(ZONA_HORARIA).date()
    primero, ultimo = _leer_fecha(desde, "desde"), _leer_fecha(hasta, "hasta")
    ultimo = ultimo or (max(hoy, primero) if primero else hoy)
    primero = primero or ultimo - timedelta(days=DIAS_POR_DEFECTO - 1)
    if primero > ultimo:
        raise DatoInvalido("«desde» tiene que ser el mismo día que «hasta» o uno anterior.")
    if (ultimo - primero).days + 1 > DIAS_MAXIMOS:
        raise DatoInvalido(f"Se pueden pedir hasta {DIAS_MAXIMOS} días de una vez.")
    return primero, ultimo


def _a_utc(dia: date) -> datetime:
    return datetime.combine(dia, time(0), ZONA_HORARIA).astimezone(timezone.utc)


def calcular(desde: str | None = None, hasta: str | None = None, negocio_id: str | None = None,
             incluir_demo: bool = False, *, ahora: datetime | None = None, con_faltas: bool = True) -> Metricas:
    """Las métricas por canal y via entre dos días de Argentina. Errores: DatoInvalido (fechas), NoExiste (negocio).

    Sin «con_faltas», esa lista va vacía: la agenda sin clave no la muestra y se pide cada 15 segundos."""
    momento = ahora or disponibilidad._ahora()
    primero, ultimo = rango(desde, hasta, ahora=momento)
    if negocio_id is not None and not es_id(negocio_id):
        raise NoExiste("No existe ese negocio.")
    avisos: list[str] = []

    with sesion() as s:
        consulta = select(Negocio.id, Negocio.nombre, Negocio.demo, Negocio.prueba, Negocio.creado,
                          Negocio.faltas_de_cada_10).order_by(Negocio.id)
        if negocio_id is not None:
            consulta = consulta.where(Negocio.id == negocio_id)
        todos = s.execute(consulta).all()
        if negocio_id is not None and not todos:
            raise NoExiste("No existe ese negocio.")
        de_prueba = {n.id: bool(n.demo or n.prueba) for n in todos}
        incluidos = [n for n in todos if incluir_demo or not de_prueba[n.id]]
        if negocio_id is not None and not incluidos:
            avisos.append("Ese negocio es de demostración o está marcado como prueba: sus números quedan afuera. "
                          "Pedilos con incluir_demo=1 (salen aparte de los reales).")
        if incluir_demo:
            avisos.append("Incluye negocios de demostración o de prueba: van en filas y totales aparte, con de_prueba = "
                          "true. No los sumes a los números reales.")
        ids = [n.id for n in incluidos]
        filas: dict[tuple[bool, str, str], _Suma] = defaultdict(_Suma)
        if ids:
            _contadores(s, filas, ids, de_prueba, primero, ultimo)
            _reservas(s, filas, ids, de_prueba, primero, ultimo, momento)
            _lista_de_espera(s, filas, ids, de_prueba, primero, ultimo)
        por_negocio = faltas.calcular(s, incluidos, momento) if con_faltas else {}

    ordenadas = sorted(filas.items(), key=lambda item: (item[0][0], item[0][1], item[0][2]))
    grupos = [False, True] if incluir_demo else [False]
    totales = []
    for grupo in grupos:
        total = _Suma()
        for (prueba, _, _), suma in ordenadas:
            if prueba == grupo:
                total.sumar(suma)
        totales.append(total.fila("total", "", grupo))
    return Metricas(
        desde=primero.isoformat(), hasta=ultimo.isoformat(), negocio_id=negocio_id, incluye_demo_y_prueba=incluir_demo,
        negocios=[NegocioDeLasMetricas(id=n.id, nombre=n.nombre, de_prueba=de_prueba[n.id]) for n in incluidos],
        filas=[suma.fila(canal, via, prueba) for (prueba, canal, via), suma in ordenadas],
        totales=totales, avisos=avisos,
        faltas=[FaltasDelNegocio(negocio_id=n.id, nombre=n.nombre, de_prueba=de_prueba[n.id], **dict(por_negocio[n.id]))
                for n in incluidos if n.id in por_negocio])


def _contadores(s, filas, ids, de_prueba, primero: date, ultimo: date) -> None:
    consulta = (select(Contador.negocio_id, Contador.canal, Contador.via, Contador.paso, func.sum(Contador.cantidad))
                .where(Contador.negocio_id.in_(ids), Contador.fecha >= primero, Contador.fecha <= ultimo)
                .group_by(Contador.negocio_id, Contador.canal, Contador.via, Contador.paso))
    for negocio, canal, via, paso, cantidad in s.execute(consulta):
        columna = {"visita": "visitas", "busqueda": "busquedas"}.get(paso)
        if columna:
            filas[(de_prueba[negocio], canal, via)].n[columna] += int(cantidad or 0)


def _reservas(s, filas, ids, de_prueba, primero: date, ultimo: date, momento: datetime) -> None:
    # Un turno que se pasó de horario (reprogramar.py) es una sola reserva: cuenta la que quedó, con la fecha en que se
    # hizo la primera, y no la reemplazada (que no es una cancelación).
    en_rango = and_(Reserva.negocio_id.in_(ids), Reserva.creado >= _a_utc(primero),
                    Reserva.creado < _a_utc(ultimo + timedelta(days=1)), Reserva.reemplazada_por.is_(None))
    # Los horarios semanales de cada negocio, para saber si se reservó a una hora en que no atiende.
    atiende: dict[str, list[tuple[int, int, int]]] = defaultdict(list)
    for negocio, dia, regla_desde, regla_hasta in s.execute(
            select(Recurso.negocio_id, Regla.dia, Regla.desde, Regla.hasta)
            .join(Recurso, Recurso.id == Regla.recurso_id)
            .where(Recurso.negocio_id.in_(ids), *disponibilidad.vigentes(momento.astimezone(ZONA_HORARIA).date()))):
        atiende[negocio].append((dia, regla_desde, regla_hasta))
    cobradas = {reserva_id: (cantidad, pesos) for reserva_id, cantidad, pesos in s.execute(
        select(Pago.reserva_id, func.count(Pago.id), func.coalesce(func.sum(Pago.monto), 0))
        .join(Reserva, Reserva.id == Pago.reserva_id).where(en_rango, Pago.estado == "aprobado")
        .group_by(Pago.reserva_id))}
    vencida = or_(Reserva.estado == "vencida", and_(Reserva.estado == "retenida", Reserva.vence <= momento))
    consulta = select(Reserva.id, Reserva.negocio_id, Reserva.origen, Reserva.via, Reserva.estado, Reserva.sena,
                      Reserva.creado, Reserva.confirmada_en, Reserva.espera_id, vencida.label("vencida")).where(en_rango)
    for r in s.execute(consulta):
        if r.espera_id is not None and r.confirmada_en is None:
            # Una oferta de la lista de espera que (todavía) nadie tomó: el horario lo retuvo el sistema, no una
            # persona que reservó. No es una reserva del embudo ni una seña que no se pagó.
            continue
        suma = filas[(de_prueba[r.negocio_id], r.origen or "", r.via or "")]
        n = suma.n
        n["reservas"] += 1
        if r.espera_id is not None:
            n["turnos_recuperados"] += 1
            n["senas_recuperadas_pesos"] += int(cobradas.get(r.id, (0, 0))[1])
        if r.sena and r.sena > 0:
            n["retenidas"] += 1
            if r.confirmada_en is not None:
                suma.retenidas_confirmadas += 1
                suma.minutos += max((r.confirmada_en - r.creado).total_seconds(), 0) / 60
        if r.confirmada_en is not None:
            n["confirmadas"] += 1
        if r.vencida:
            n["vencidas_sin_pagar"] += 1
        if r.estado == "cancelada":
            n["canceladas"] += 1
        if r.estado in ("asistio", "ausente"):
            n[r.estado] += 1
        cantidad, pesos = cobradas.get(r.id, (0, 0))
        n["senas_cobradas"] += int(cantidad)
        n["senas_pesos"] += int(pesos)
        local = r.creado.astimezone(ZONA_HORARIA)
        minuto = local.hour * 60 + local.minute
        if not any(dia == local.weekday() and regla_desde <= minuto < regla_hasta
                   for dia, regla_desde, regla_hasta in atiende[r.negocio_id]):
            n["fuera_de_horario"] += 1


def _lista_de_espera(s, filas, ids, de_prueba, primero: date, ultimo: date) -> None:
    """Las esperas que se anotaron y las ofertas que salieron en el rango, por el canal de la espera. Los turnos
    recuperados se cuentan con las reservas (_reservas)."""
    desde, hasta = _a_utc(primero), _a_utc(ultimo + timedelta(days=1))
    for negocio, canal, cantidad in s.execute(
            select(Espera.negocio_id, Espera.origen, func.count(Espera.id))
            .where(Espera.negocio_id.in_(ids), Espera.creado >= desde, Espera.creado < hasta,
                   # Las que confirmaron su email (y las de antes de que hubiera que confirmar).
                   or_(Espera.confirmada.is_not(None), Espera.pendiente_hasta.is_(None)))
            .group_by(Espera.negocio_id, Espera.origen)):
        filas[(de_prueba[negocio], canal or "", "")].n["esperas"] += int(cantidad)
    for negocio, canal, cantidad in s.execute(
            select(Envio.negocio_id, Reserva.origen, func.count(Envio.id))
            .join(Reserva, Reserva.id == Envio.reserva_id)
            .where(Envio.negocio_id.in_(ids), Envio.tipo == "espera_oferta", Envio.estado == "enviado",
                   Envio.enviado >= desde, Envio.enviado < hasta)
            .group_by(Envio.negocio_id, Reserva.origen)):
        filas[(de_prueba[negocio], canal or "", "")].n["ofertas_mandadas"] += int(cantidad)


def a_csv(metricas: Metricas, *, para_excel_en_castellano: bool = False) -> str:
    """Las filas y los totales, con las mismas columnas que el JSON. Sí/no como «si»/«no» y null como vacío.

    El de siempre: coma entre columnas y punto decimal. Para Excel en castellano (formato=csv_ar): punto y coma entre
    columnas, coma decimal y BOM UTF-8 al principio (sin él, Excel lee «Ã©» en lugar de «é»). Los números son los
    mismos; los enteros van sin separador de miles en los dos.
    """
    columnas = list(FilaDeMetricas.model_fields)
    separador, coma_decimal = (";", True) if para_excel_en_castellano else (",", False)

    def celda(valor: object) -> str:
        if valor is True:
            return "si"
        if valor is False:
            return "no"
        if valor is None:
            return ""
        if isinstance(valor, float) and coma_decimal:
            return str(valor).replace(".", ",")
        return str(valor)

    salida = io.StringIO()
    if para_excel_en_castellano:
        salida.write("\ufeff")
    escritor = csv.writer(salida, delimiter=separador)
    escritor.writerow(columnas)
    for fila in metricas.filas + metricas.totales:
        datos = fila.model_dump()
        escritor.writerow([celda(datos[c]) for c in columnas])
    return salida.getvalue()
