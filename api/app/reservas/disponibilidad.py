"""Horarios libres de un servicio = horario semanal (o el del día suelto) - feriados que no atiende - ausencias y
cierres (excepciones) - bloques ocupados. Un solo motor: lo usan ver_horarios, buscar_turnos, ver_negocio, /reservar y la
lista de espera.

Nadie carga la turnera mes a mes: el horario semanal se carga una vez y se repite solo, y la ventana de días que se
ofrecen avanza con el reloj.

Solo lee: mirar horarios no cambia nada en la base. Lo usan igual la tool MCP ver_horarios y la API REST.
"""

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select

from ..db import _ahora, sesion
from . import feriados
from .ajustes import ajustes
from .modelos import (
    MINUTOS_BLOQUE, ZONA_HORARIA, Bloque, DiaSuelto, Excepcion, Negocio, Recurso, Regla, Reserva, Servicio,
)
from .textos import limpiar

# Una respuesta trae como mucho esta cantidad de horarios, cortando en días enteros (el primer día entra siempre).
TOPE_HORARIOS = 120
# Sin «hasta», corta antes (arreglos del 18/12/2026): sin fechas devolvía más de 100 horarios, demasiado para leerle a
# una persona. Con «desde» y «hasta» vale TOPE_HORARIOS. Igual para la tool ver_horarios y la API REST de la web, que
# devuelven exactamente lo mismo (la web pasa de días con «Ver más días», desde el «hasta» de cada tanda).
TOPE_SIN_HASTA = 80
# Sin fechas, se muestran estos días contando desde hoy.
DIAS_POR_DEFECTO = 7
DIAS_SEMANA = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
AVISO_DEMO = "Negocio de demostración: los datos y los horarios son inventados, para probar."
# Con una agenda externa (agendas/). La página de reservas los reconoce por cómo empiezan (web/app/reservar/_lib/api.ts):
# si cambia el principio, cambia allá también (test_web_pantallas.py lo controla).
AVISO_AGENDA_CAIDA = ("No pudimos consultar la agenda del negocio en este momento: no quiere decir que no haya horarios. "
                      "Probá de nuevo en unos minutos.")
AVISO_SUJETO = ("Los horarios de este negocio están sujetos a confirmación: se vuelven a mirar en su agenda justo antes de "
                "confirmar el turno. Si se paga la seña y el horario ya no está, no hay turno y la seña la devuelve el "
                "negocio.")


class ErrorDeConsulta(Exception):
    """Un pedido que no se puede responder. El mensaje está pensado para mostrárselo a quien preguntó."""


class NoExiste(ErrorDeConsulta):
    pass


class DatoInvalido(ErrorDeConsulta):
    pass


class HorarioPasado(DatoInvalido):
    """El horario existió y ya no se puede reservar por la hora que es: ya pasó, quedó dentro de la anticipación mínima
    o empieza tan pronto que no da para pagar la seña. No es un dato mal escrito: como un horario que se ocupó, se
    arregla eligiendo otro, y por HTTP sale con el mismo código (409)."""


class HorarioInvalido(ValueError):
    """El horario_id no salió de ver_horarios: está inventado, cortado o mal copiado."""


_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")


def es_id(valor) -> bool:
    """¿Tiene forma de id? Letras sin acento, números, guion y guion bajo; hasta 32 (así son todos los del módulo).

    Lo que no tiene esa forma no existe, y no se le pregunta a la base: Postgres rechaza con un error (sería un 500)
    un texto con el carácter nulo.
    """
    return isinstance(valor, str) and _ID.fullmatch(valor) is not None


# --- El motor ---


@dataclass(frozen=True)
class Horario:
    """Un turno que se puede reservar: este servicio, con este recurso, a esta hora (en UTC)."""
    servicio_id: str
    recurso_id: str
    recurso_nombre: str
    inicio: datetime
    fin: datetime  # fin del turno, sin el buffer

    @property
    def horario_id(self) -> str:
        return armar_horario_id(self.servicio_id, self.recurso_id, self.inicio)


def _instante(dia: date, minutos: int) -> datetime:
    """Ese día, a esos minutos desde la medianoche de Buenos Aires, como instante UTC."""
    local = datetime(dia.year, dia.month, dia.day, tzinfo=ZONA_HORARIA) + timedelta(minutes=minutos)
    return local.astimezone(timezone.utc)


def unir(tramos) -> list[tuple[int, int]]:
    """Los tramos (desde, hasta) de un día, en orden y unidos cuando se tocan o se pisan."""
    unidos: list[tuple[int, int]] = []
    for desde, hasta in sorted(tramos):
        if unidos and desde <= unidos[-1][1]:
            unidos[-1] = (unidos[-1][0], max(unidos[-1][1], hasta))
        else:
            unidos.append((desde, hasta))
    return unidos


class Atencion:
    """Cuándo atiende cada recurso cada día: su horario semanal (las reglas que valen ese día) o, si ese día tiene uno
    suelto, ese y no el de la semana. Las ausencias, los cierres y los feriados se restan después."""

    def __init__(self, reglas: list[Regla], sueltos: list[DiaSuelto]):
        self._semana: dict[tuple[str, int], list[Regla]] = {}
        for regla in reglas:
            self._semana.setdefault((regla.recurso_id, regla.dia), []).append(regla)
        self._sueltos: dict[tuple[str, date], list[tuple[int, int]]] = {}
        for suelto in sueltos:
            self._sueltos.setdefault((suelto.recurso_id, suelto.dia), []).append((suelto.desde, suelto.hasta))

    def es_suelto(self, recurso_id: str, dia: date) -> bool:
        return (recurso_id, dia) in self._sueltos

    def del_dia(self, recurso_id: str, dia: date) -> list[tuple[int, int]]:
        if (recurso_id, dia) in self._sueltos:
            return unir(self._sueltos[recurso_id, dia])
        return unir((r.desde, r.hasta) for r in self._semana.get((recurso_id, dia.weekday()), ()) if r.vale_el(dia))


def leer_atencion(s, recurso_ids: list[str], primer_dia: date, ultimo_dia: date) -> Atencion:
    """La atención de esos recursos entre dos días de Buenos Aires (los dos incluidos)."""
    reglas = s.scalars(select(Regla).where(
        Regla.recurso_id.in_(recurso_ids), or_(Regla.vale_desde.is_(None), Regla.vale_desde <= ultimo_dia),
        or_(Regla.vale_hasta.is_(None), Regla.vale_hasta >= primer_dia))).all()
    sueltos = s.scalars(select(DiaSuelto).where(
        DiaSuelto.recurso_id.in_(recurso_ids), DiaSuelto.dia >= primer_dia, DiaSuelto.dia <= ultimo_dia)).all()
    return Atencion(reglas, sueltos)


def vigentes(dia: date) -> tuple:
    """La condición de las reglas que valen ese día, para quien las lee con SQL (la agenda, la ficha, el alta)."""
    return (or_(Regla.vale_desde.is_(None), Regla.vale_desde <= dia), or_(Regla.vale_hasta.is_(None), Regla.vale_hasta >= dia))


def veces(excepcion: Excepcion, desde: datetime, hasta: datetime):
    """Cada vez [inicio, fin) que esa excepción toca el rango [desde, hasta). Una que no se repite da una sola o ninguna;
    una que se repite, una por semana (o cada dos) hasta su último día. En Argentina no hay cambio de hora: sumar días
    en UTC es sumar días de Buenos Aires."""
    if not excepcion.repite_cada:
        if excepcion.hasta > desde and excepcion.desde < hasta:
            yield excepcion.desde, excepcion.hasta
        return
    paso = timedelta(days=excepcion.repite_cada)
    n = max(0, (desde - excepcion.hasta) // paso)
    while True:
        inicio, fin = excepcion.desde + paso * n, excepcion.hasta + paso * n
        if inicio >= hasta or (excepcion.repite_hasta is not None
                               and inicio.astimezone(ZONA_HORARIA).date() > excepcion.repite_hasta):
            return
        if fin > desde:
            yield inicio, fin
        n += 1


# Una vez de una excepción que se repite dura menos que su paso, y el paso más largo es de 14 días: pasados 14 días de
# su último día, a una serie no le queda nada.
DIAS_DE_COLA = 14


def repetida_vigente(dia: date):
    """La condición de una excepción que se repite y a la que, desde ese día, le puede quedar alguna vez."""
    return and_(Excepcion.repite_cada > 0, or_(Excepcion.repite_hasta.is_(None),
                                               Excepcion.repite_hasta >= dia - timedelta(days=DIAS_DE_COLA)))


def cierres_entre(s, negocio_id: str, desde: datetime, hasta: datetime, *, de: tuple = ()) -> list[tuple]:
    """(excepción, inicio, fin) de cada vez que una excepción del negocio toca [desde, hasta), con las que se repiten ya
    abiertas. Es la única lectura de «cuándo no se atiende»: la usan el motor, la agenda y las ausencias. «de» suma
    condiciones (por ejemplo, de qué recurso). Las series que ya terminaron no se leen: lo que se lee es lo que cuenta
    para el tope de bloqueos.con_lugar_para_otro."""
    excepciones = s.scalars(select(Excepcion).where(
        Excepcion.negocio_id == negocio_id, Excepcion.desde < hasta,
        or_(repetida_vigente(desde.astimezone(ZONA_HORARIA).date()), Excepcion.hasta > desde),
        *de).order_by(Excepcion.desde, Excepcion.id)).all()
    return [(e, inicio, fin) for e in excepciones for inicio, fin in veces(e, desde, hasta)]


def horarios_libres(s, servicio: Servicio, desde: date, hasta: date, *, ahora: datetime | None = None,
                    sin_aprobar: bool = False) -> list[Horario]:
    """Los horarios en que se puede reservar el servicio entre dos días de Buenos Aires (los dos incluidos), por recurso.

    Un horario se ofrece si arranca sobre la grilla del negocio, el turno entra entero en el horario del recurso,
    no cae en un feriado que el negocio no atiende (feriados.py), no lo pisa una excepción, respeta la anticipación mínima y el tope de días, y ninguno de sus bloques de
    5 minutos (turno + buffer) está ocupado. Los bloques de una retenida ya vencida no cuentan como ocupados.

    Mientras la turnera del negocio no está aprobada (turnera.py) no hay ninguno. «sin_aprobar» los calcula igual: es
    solo para mostrarle al dueño y a Aparecé cómo quedaría, nunca para ofrecerlos.
    """
    return [horario for _, del_dia in _dia_por_dia(s, servicio, desde, hasta, ahora=ahora, sin_aprobar=sin_aprobar)
            for horario in del_dia]


def _dia_por_dia(s, servicio: Servicio, desde: date, hasta: date, *, ahora: datetime | None = None,
                 sin_aprobar: bool = False):
    """Lo mismo que horarios_libres, de a un día de Buenos Aires: (día, sus horarios en orden), con los días en orden.

    Lee la base una sola vez, cuando le piden el primer día, y calcula cada día recién cuando se lo piden: si quien
    arma la respuesta deja de pedir porque ya la llenó, los días que faltan no se calculan.
    """
    momento = (ahora or _ahora()).astimezone(timezone.utc)
    a = ajustes()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    primer_dia, ultimo_dia = max(desde, hoy), min(hasta, hoy + timedelta(days=a.dias_adelante))
    if primer_dia > ultimo_dia:
        return
    negocio = s.get(Negocio, servicio.negocio_id)
    recursos = s.scalars(
        select(Recurso).where(Recurso.negocio_id == servicio.negocio_id, Recurso.activo.is_(True))
        .order_by(Recurso.orden, Recurso.nombre, Recurso.id)
    ).all()
    if negocio is None or not recursos or (negocio.turnera_estado != "aprobada" and not sin_aprobar):
        return
    ids = [r.id for r in recursos]
    grilla, duracion = negocio.grilla_minutos, servicio.duracion_minutos
    bloques_por_turno = (duracion + servicio.buffer_minutos) // MINUTOS_BLOQUE
    rango_desde, rango_hasta = _instante(primer_dia, 0), _instante(ultimo_dia, 24 * 60)
    minimo = momento + timedelta(minutes=a.anticipacion_minutos)

    atencion = leer_atencion(s, ids, primer_dia, ultimo_dia)
    excepciones = [(e.recurso_id, inicio, fin) for e, inicio, fin in cierres_entre(
        s, servicio.negocio_id, rango_desde, rango_hasta,
        de=(or_(Excepcion.recurso_id.is_(None), Excepcion.recurso_id.in_(ids)),))]
    # Ocupado = cualquier bloque, salvo los de una retenida vencida (los mismos que ocupar_bloques puede pisar).
    ocupados = {(recurso_id, inicio) for recurso_id, inicio in s.execute(
        select(Bloque.recurso_id, Bloque.inicio).outerjoin(Reserva, Reserva.id == Bloque.reserva_id).where(
            Bloque.recurso_id.in_(ids), Bloque.inicio >= rango_desde,
            Bloque.inicio < rango_hasta + timedelta(minutes=servicio.buffer_minutos),
            or_(Reserva.id.is_(None), Reserva.estado != "retenida", Reserva.vence.is_(None), Reserva.vence > momento),
        )
    )}

    # Lo que cierra a cada recurso: los feriados que el negocio no atiende, las excepciones de todo el negocio y las
    # suyas. Un feriado no cierra al recurso que ese día tiene un horario suelto: abrió ese día a propósito.
    no_atiende = sorted(feriados.cerrados(s, servicio.negocio_id, primer_dia, ultimo_dia))
    cerrado = {r.id: [(_instante(dia, 0), _instante(dia, 24 * 60)) for dia in no_atiende
                      if not atencion.es_suelto(r.id, dia)]
               + [(d, h) for r_id, d, h in excepciones if r_id is None or r_id == r.id] for r in recursos}

    for n in range((ultimo_dia - primer_dia).days + 1):
        dia = primer_dia + timedelta(days=n)
        libres: list[tuple[datetime, int, Horario]] = []
        for posicion, recurso in enumerate(recursos):
            for tramo_desde, tramo_hasta in atencion.del_dia(recurso.id, dia):
                for minuto in range(tramo_desde, tramo_hasta - duracion + 1, grilla):
                    inicio = _instante(dia, minuto)
                    fin = inicio + timedelta(minutes=duracion)
                    if inicio < minimo or any(d < fin and inicio < h for d, h in cerrado[recurso.id]):
                        continue
                    if any((recurso.id, inicio + timedelta(minutes=MINUTOS_BLOQUE * b)) in ocupados
                           for b in range(bloques_por_turno)):
                        continue
                    libres.append((inicio, posicion, Horario(servicio.id, recurso.id, recurso.nombre, inicio, fin)))
        # Por hora y, a igual hora, por el orden del recurso. Un día termina antes de que empiece el siguiente.
        libres.sort(key=lambda fila: fila[:2])
        yield dia, [horario for _, _, horario in libres]


# --- horario_id ---

_PREFIJO = "h1_"
# El cero de los minutos del horario_id. Se suma a mano y no con datetime.fromtimestamp: esa usa el reloj de la
# plataforma, que en Windows solo conoce de 1970 al año 3000 y rompía con fechas que sí existen (decisiones.md, día 6).
_EPOCA = datetime(1970, 1, 1, tzinfo=timezone.utc)


def armar_horario_id(servicio_id: str, recurso_id: str, inicio: datetime) -> str:
    """El id que un agente devuelve para reservar: dice servicio, recurso e inicio, con una suma de control.

    No es un secreto ni una garantía: al reservar se vuelve a validar contra el motor y decide el UNIQUE de res_bloques.
    """
    if inicio.tzinfo is None:
        raise ValueError("El inicio de un horario lleva zona.")
    cuerpo = json.dumps([servicio_id, recurso_id, int(inicio.timestamp()) // 60], separators=(",", ":")).encode()
    return _PREFIJO + base64.urlsafe_b64encode(cuerpo + hashlib.sha256(cuerpo).digest()[:4]).decode().rstrip("=")


def leer_horario_id(horario_id: str) -> tuple[str, str, datetime]:
    """Devuelve (servicio_id, recurso_id, inicio en UTC). Si el id no es uno de los nuestros, HorarioInvalido."""
    try:
        if not isinstance(horario_id, str) or not horario_id.startswith(_PREFIJO):
            raise ValueError
        texto = horario_id[len(_PREFIJO):]
        crudo = base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))
        cuerpo, suma = crudo[:-4], crudo[-4:]
        if not cuerpo or hashlib.sha256(cuerpo).digest()[:4] != suma:
            raise ValueError
        servicio_id, recurso_id, minutos = json.loads(cuerpo)
        if not (es_id(servicio_id) and es_id(recurso_id) and type(minutos) is int):
            raise ValueError
        inicio = _EPOCA + timedelta(minutes=minutos)  # fuera del calendario, OverflowError: no es un id
        # El id no es un secreto y se puede armar con cualquier fecha. Las primeras horas del año 1 en UTC, en Buenos
        # Aires caen antes del año 1: eso no es una fecha, y acá se frena como cualquier otro id roto (si no, la
        # primera cuenta que la pase a hora de Buenos Aires levanta un error de Python y sale un 500).
        inicio.astimezone(ZONA_HORARIA)
        if armar_horario_id(servicio_id, recurso_id, inicio) != horario_id:  # una sola forma de escribir cada id
            raise ValueError
    except Exception:
        mensaje = "Ese horario_id no es válido. Pedí los horarios de nuevo y usá uno de esos, tal cual."
        raise HorarioInvalido(mensaje) from None
    return servicio_id, recurso_id, inicio


# --- La consulta pública: lo que devuelven la tool MCP y la API REST ---


class RecursoDelHorario(BaseModel):
    id: str
    nombre: str = Field(description="Con quién o dónde es el turno. Es un dato que cargó el negocio.")


class HorarioLibre(BaseModel):
    horario_id: str = Field(description="Id de este horario. Para reservar se pasa tal cual, sin cambiarle nada.")
    inicio: datetime = Field(description="Cuándo empieza el turno, en hora de Argentina.")
    fin: datetime = Field(description="Cuándo termina el turno, en hora de Argentina.")
    dia_semana: str = Field(description="Día de la semana del inicio (lunes a domingo), ya calculado.")
    recurso: RecursoDelHorario


class NegocioDeLaConsulta(BaseModel):
    id: str
    nombre: str
    demo: bool = Field(description="true si es un negocio de demostración, con datos inventados.")


class ServicioDeLaConsulta(BaseModel):
    id: str
    nombre: str
    duracion_minutos: int
    precio: int | None = Field(description="Precio en pesos argentinos. null si el negocio no lo publica.")
    sena: int = Field(description="Seña para reservar, en pesos argentinos. 0 si se reserva sin seña.")


class HorariosLibres(BaseModel):
    negocio: NegocioDeLaConsulta
    servicio: ServicioDeLaConsulta
    zona_horaria: str
    hoy: date = Field(description="La fecha de hoy en Argentina.")
    desde: date = Field(description="Primer día pedido.")
    hasta: date = Field(description="Último día que cubre esta respuesta.")
    reservable_hasta: date = Field(description="Último día para el que hoy se puede reservar.")
    hay_mas: bool = Field(description="true si la respuesta se cortó: hay más horarios después de «hasta».")
    avisos: list[str] = Field(description="Aclaraciones del sistema sobre esta respuesta.")
    horarios: list[HorarioLibre] = Field(description="Los únicos horarios que se pueden ofrecer, ordenados por inicio.")


_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")


def _dia(valor: str | date | None, nombre: str) -> date | None:
    """Una fecha escrita AAAA-MM-DD (y ninguna otra forma: ni 20261216 ni una fecha con hora)."""
    if valor is None or (isinstance(valor, date) and not isinstance(valor, datetime)):
        return valor
    try:
        texto = str(valor).strip()
        if not _FECHA.fullmatch(texto):
            raise ValueError
        return date.fromisoformat(texto)
    except ValueError:
        raise DatoInvalido(f"«{nombre}» tiene que ser una fecha AAAA-MM-DD, por ejemplo 2026-12-16.") from None


def consultar_horarios(negocio_id: str, servicio_id: str, desde: str | date | None = None,
                       hasta: str | date | None = None, *, ahora: datetime | None = None) -> HorariosLibres:
    """Horarios libres de un servicio de un negocio, listos para mostrar: en hora de Argentina y con los nombres limpios.

    «desde» y «hasta» son días de Argentina (AAAA-MM-DD), los dos incluidos. Sin fechas, los próximos 7 días. Como
    mucho TOPE_HORARIOS horarios, o TOPE_SIN_HASTA si falta «hasta», en días enteros (el primer día con horarios entra
    igual).
    """
    momento = ahora or _ahora()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    ultimo_pedido = _dia(hasta, "hasta")
    primer_dia = _dia(desde, "desde") or (min(hoy, ultimo_pedido) if ultimo_pedido else hoy)
    # Sin «hasta», 6 días más, sin pasarse del último día del calendario (con desde = 9999-12-30 no hay 6 días más).
    por_defecto = timedelta(days=DIAS_POR_DEFECTO - 1)
    ultimo_dia = ultimo_pedido or min(primer_dia, date.max - por_defecto) + por_defecto
    if ultimo_dia < primer_dia:
        raise DatoInvalido("«hasta» no puede ser anterior a «desde».")
    reservable_hasta = hoy + timedelta(days=ajustes().dias_adelante)
    tope = TOPE_HORARIOS if ultimo_pedido is not None else TOPE_SIN_HASTA

    with sesion() as s:
        negocio = s.get(Negocio, negocio_id) if es_id(negocio_id) else None
        if negocio is None or not negocio.activo:
            raise NoExiste("No existe ese negocio.")
        servicio = s.get(Servicio, servicio_id) if es_id(servicio_id) else None
        if servicio is None or not servicio.activo or servicio.negocio_id != negocio.id:
            raise NoExiste("Ese negocio no tiene ese servicio.")
        from .agendas import flujo as agendas, fuentes  # acá adentro: importan este módulo

        mirada = agendas.PROPIA
        if fuentes.externa(negocio):
            s.commit()  # solo se leyó: con la agenda de afuera se habla sin ninguna transacción abierta
            mirada = agendas.mirar(negocio, servicio, primer_dia, ultimo_dia, ahora=momento)
        # Tope de tamaño: días enteros hasta llegar al tope (el primer día con horarios entra siempre). El primer día
        # que ya no entra corta la respuesta, y los que le siguen ni se calculan.
        elegidos: list[Horario] = []
        sigue_en: date | None = None
        por_dia = () if mirada.falla else _dia_por_dia(s, servicio, primer_dia, ultimo_dia, ahora=momento)
        for dia, del_dia in por_dia:
            del_dia = mirada.filtrar(del_dia)
            if elegidos and del_dia and len(elegidos) + len(del_dia) > tope:
                sigue_en = dia
                break
            elegidos += del_dia

    avisos = [AVISO_DEMO] if negocio.demo else []
    if ultimo_dia < hoy:
        avisos.append(f"Ese rango ya pasó: hoy es {hoy.isoformat()}.")
    elif primer_dia > reservable_hasta:
        avisos.append(f"Todavía no se puede reservar tan adelante: hoy se puede hasta el {reservable_hasta.isoformat()}.")
    elif ultimo_dia > reservable_hasta:
        avisos.append(f"Hoy se puede reservar hasta el {reservable_hasta.isoformat()}: "
                      "los días que siguen todavía no se ofrecen.")

    if mirada.falla:
        avisos.append(AVISO_AGENDA_CAIDA)
    elif not mirada.provisionales:
        avisos.append(AVISO_SUJETO)
    if sigue_en:
        avisos.append(f"Hay más horarios: pedilos de nuevo con desde = {sigue_en.isoformat()}.")

    return HorariosLibres(
        negocio=NegocioDeLaConsulta(id=negocio.id, nombre=limpiar(negocio.nombre), demo=negocio.demo),
        servicio=ServicioDeLaConsulta(id=servicio.id, nombre=limpiar(servicio.nombre), precio=servicio.precio,
                                      duracion_minutos=servicio.duracion_minutos, sena=servicio.sena),
        zona_horaria=ZONA_HORARIA.key, hoy=hoy, desde=primer_dia, reservable_hasta=reservable_hasta,
        hasta=sigue_en - timedelta(days=1) if sigue_en else ultimo_dia, hay_mas=sigue_en is not None, avisos=avisos,
        horarios=[publicar_horario(h) for h in elegidos],
    )


def publicar_horario(h: Horario) -> HorarioLibre:
    """Un horario del motor, listo para mostrar: en hora de Argentina y con el nombre del recurso limpio."""
    inicio = h.inicio.astimezone(ZONA_HORARIA)
    return HorarioLibre(horario_id=h.horario_id, inicio=inicio, fin=h.fin.astimezone(ZONA_HORARIA),
                        dia_semana=DIAS_SEMANA[inicio.weekday()],
                        recurso=RecursoDelHorario(id=h.recurso_id, nombre=limpiar(h.recurso_nombre)))
