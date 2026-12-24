"""El alta y la edición de un negocio real, desde el panel (/admin/reservas/alta, con ADMIN_CLAVE).

- El id se arma legible con el nombre («Consultorio Dra. Pérez» → «consultorio-dra-perez») y se puede corregir antes de
  guardar. Después no cambia nunca: lo llevan los links y los QR impresos.
- Un negocio nace activo, con demo = false y prueba = false (salvo que se marque), y sin Mercado Pago: hasta que lo conecta, los servicios con
  seña salen con se_puede_reservar = false y los demás se reservan (lo resuelve catalogo.toma_senas, como siempre).
- Editar nunca borra: un servicio o un profesional que se saca queda inactivo, porque sus reservas lo nombran. Una
  reserva ya hecha conserva el nombre del servicio, la duración, el precio y la seña que tenía (son copias).
- Los negocios de demostración no se ven ni se tocan desde acá: los carga la semilla.

Nada de esto confirma, cobra ni manda mails.
"""

import re
from datetime import date, datetime
from typing import Annotated, Self

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import avisos, bloqueos, catalogo, categorias, disponibilidad, turnera
from .clientes import _sin_tildes
from .disponibilidad import DatoInvalido, ErrorDeConsulta, NoExiste
from .modelos import MINUTOS_BLOQUE, ZONA_HORARIA, Excepcion, Negocio, Recurso, Regla, Reserva, Servicio
from .reservas import _transaccion, _viva, se_libero
from .semilla import DEMOS
from .textos import limpiar
from .turnera import Tramo, _Datos, _hhmm, _hora_valida, _minutos, sin_pisarse  # noqa: F401  (los usan las rutas)

LARGO_ID = 32
_ID_LEGIBLE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
# Son de la semilla: aunque todavía no se haya corrido, un negocio real no puede quedarse con su id.
_IDS_DEL_DEMO = tuple(demo.id for demo in DEMOS)
_SUELTAS = ("y", "e", "de", "del", "la", "las", "el", "los", "en")
_TELEFONO = re.compile(r"[0-9 +()/.-]{6,40}")
PRECIO_MAXIMO = 100_000_000
_NO_EXISTE = "No existe ese negocio."
_CAMPOS = ("nombre", "rubro", "zona", "direccion", "direccion_publica", "telefono", "email", "faltas_de_cada_10")


class IdOcupado(ErrorDeConsulta):
    """Ya hay un negocio con ese id."""


# --- El id ---


def id_desde_nombre(nombre: str) -> str:
    """«Consultorio Dra. Pérez» → «consultorio-dra-perez»: sin acentos, en minúscula y de hasta 32 caracteres, cortado
    entre palabras. Un nombre sin ninguna letra que se pueda escribir así da «negocio»."""
    entero = re.sub(r"[^a-z0-9]+", "-", _sin_tildes(nombre).casefold()).strip("-")
    if len(entero) > LARGO_ID:
        cortado = entero[:LARGO_ID + 1].rpartition("-")[0] or entero[:LARGO_ID]
        palabras = cortado.split("-")
        while len(palabras) > 1 and palabras[-1] in _SUELTAS:
            palabras.pop()
        entero = "-".join(palabras)
    return entero if len(entero) >= 3 else "negocio"


def _id_libre(s, nombre: str) -> str:
    """El del nombre o, si ya está, con -2, -3… Es una propuesta: si dos altas eligen el mismo, decide la clave primaria."""
    base = id_desde_nombre(nombre)
    tomados = {*s.scalars(select(Negocio.id)), *_IDS_DEL_DEMO}
    numero, candidato = 1, base
    while candidato in tomados:
        numero += 1
        sufijo = f"-{numero}"
        candidato = base[:LARGO_ID - len(sufijo)].rstrip("-") + sufijo
    return candidato


# --- Los datos que se cargan ---


def _una_linea(valor: str, que: str) -> str:
    limpio = limpiar(valor, 1000)
    if not limpio:
        raise ValueError(f"falta {que}")
    return limpio


class Profesional(_Datos):
    id: str | None = Field(None, max_length=32, description="El suyo si ya existe; sin id, es nuevo.")
    nombre: Annotated[str, Field(max_length=120)]
    horario: list[Tramo] = Field(min_length=1, max_length=42)

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, valor: str) -> str:
        return _una_linea(valor, "el nombre del profesional")

    @model_validator(mode="after")
    def _sin_pisarse(self) -> Self:
        sin_pisarse([(t.dia, *t.minutos) for t in self.horario])
        return self


class ServicioDelAlta(_Datos):
    id: str | None = Field(None, max_length=32, description="El suyo si ya existe; sin id, es nuevo.")
    nombre: Annotated[str, Field(max_length=120)]
    duracion_minutos: int = Field(gt=0, le=720, multiple_of=MINUTOS_BLOQUE)
    precio: int | None = Field(ge=0, le=PRECIO_MAXIMO, description="En pesos. null si no lo publica.")
    sena: int = Field(ge=0, le=PRECIO_MAXIMO, description="En pesos. 0 = sin seña.")
    categoria: str | None = Field(None, max_length=20, description="En qué categoría lo encuentra el buscador entre "
                                                                    "negocios: una de la lista fija (odontologia, "
                                                                    "estetica, kinesiologia, nutricion, peluqueria, "
                                                                    "barberia, veterinaria, otro). null: la del rubro "
                                                                    "del negocio.")

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, valor: str) -> str:
        return _una_linea(valor, "el nombre del servicio")

    @field_validator("categoria")
    @classmethod
    def _categoria(cls, valor: str | None) -> str | None:
        if valor is not None and valor not in categorias.CATEGORIAS:
            raise ValueError("no es una categoría de la lista")
        return valor

    @model_validator(mode="after")
    def _sena_menor_al_precio(self) -> Self:
        if self.precio is not None and self.sena > self.precio:
            raise ValueError("la seña no puede ser más que el precio")
        return self


class Mostrador(_Datos):
    desde: str = Field(description="HH:MM.")
    hasta: str = Field(description="HH:MM (24:00 = medianoche).")
    dias: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7, description="0 = lunes.")

    _hora = field_validator("desde", "hasta")(_hora_valida)

    @model_validator(mode="after")
    def _en_orden(self) -> Self:
        if _minutos(self.desde) >= _minutos(self.hasta):
            raise ValueError("el horario del mostrador termina antes de empezar")
        if len(set(self.dias)) < len(self.dias):
            raise ValueError("hay un día repetido en el mostrador")
        return self


class Dias(_Datos):
    """Días enteros sin atención de todo el negocio, los dos incluidos."""
    desde: date
    hasta: date

    @model_validator(mode="after")
    def _en_orden(self) -> Self:
        if self.hasta < self.desde:
            raise ValueError("un cierre termina antes de empezar")
        if (self.hasta - self.desde).days > 366 or not 2000 < self.desde.year < 2100:
            raise ValueError("un cierre dura hasta un año")
        return self


class DatosDelNegocio(_Datos):
    nombre: Annotated[str, Field(max_length=120)]
    rubro: str
    zona: Annotated[str, Field(max_length=120)]
    direccion: Annotated[str, Field(max_length=200)] | None = None
    direccion_publica: bool = Field(True, description="false: no sale en ningún lado (ni en la web, ni para los "
                                                      "agentes, ni en los mails).")
    telefono: Annotated[str, Field(max_length=40)] | None = Field(None, description="El que publica el negocio.")
    email: Annotated[str, Field(max_length=200)] = Field(description="Del dueño: ahí le llegan los avisos.")
    faltas_de_cada_10: Annotated[int, Field(ge=0, le=10, strict=True)] | None = Field(
        None, description="Cuántos turnos de cada 10 faltan, según el dueño, antes de empezar. No es un dato medido.")
    mostrador: Mostrador | None = Field(None, description="Cuándo hay alguien para atender el teléfono: solo para el "
                                                          "resumen semanal. Sin mandarlo, queda como está (en un alta, "
                                                          "de lunes a viernes de 9 a 19).")
    prueba: bool | None = Field(None, description="true: es de Aparecé, para probar. Sus números quedan aparte y puede usar "
                                                  "«Recordar» con RESERVAS_SOLO_DEMO en 1; no abre los cobros. Sin "
                                                  "mandarlo, queda como está (en un alta, false).")
    atiende_feriados: bool | None = Field(None, description="false: no se ofrecen turnos en los feriados nacionales "
                                          "(feriados.py), salvo los que el dueño abra de a uno. Sin mandarlo, queda como "
                                          "está (en un alta, false).")
    grilla_minutos: int | None = Field(None, ge=MINUTOS_BLOQUE, le=240, multiple_of=MINUTOS_BLOQUE,
                                       description="Cada cuántos minutos puede empezar un turno. Sin mandarlo, queda "
                                                   "como está (en un alta, 30).")
    turnera_de_ejemplo: bool | None = Field(None, description="true: la turnera que se carga es de ejemplo (la de base "
                                            "del rubro, o una que nadie revisó): no se ofrece ningún horario hasta que el "
                                            "dueño la confirme y Aparecé la apruebe. Solo cuenta mientras la turnera no "
                                            "está aprobada; una aprobada no vuelve atrás. Sin mandarlo, queda como está "
                                            "(en un alta, aprobada: la cargó Aparecé con la clave).")
    profesionales: list[Profesional] = Field(min_length=1, max_length=20)
    servicios: list[ServicioDelAlta] = Field(min_length=1, max_length=40)
    cierres: list[Dias] = Field(default_factory=list, max_length=40, description="Los que se suman.")

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, valor: str) -> str:
        return _una_linea(valor, "el nombre del negocio")

    @field_validator("zona")
    @classmethod
    def _zona(cls, valor: str) -> str:
        return _una_linea(valor, "la zona")

    @field_validator("rubro")
    @classmethod
    def _rubro(cls, valor: str) -> str:
        if valor not in catalogo.RUBROS:
            raise ValueError("no es un rubro de la lista")
        return valor

    @field_validator("direccion")
    @classmethod
    def _direccion(cls, valor: str | None) -> str | None:
        return limpiar(valor, 200) or None

    @field_validator("telefono")
    @classmethod
    def _telefono(cls, valor: str | None) -> str | None:
        limpio = limpiar(valor, 40)
        if limpio and (not _TELEFONO.fullmatch(limpio) or sum(c.isdigit() for c in limpio) < 6):
            raise ValueError("el teléfono va con números")
        return limpio or None

    @field_validator("email")
    @classmethod
    def _email(cls, valor: str) -> str:
        # Solo la forma: la lista de datos de salud de validar_email es para el email de un paciente, y dejaría afuera
        # el de un consultorio.
        valido = avisos._email_valido(valor)
        if valido is None:
            raise ValueError("ese email no parece válido")
        return valido

    @model_validator(mode="after")
    def _sin_repetidos(self) -> Self:
        for que, lista in (("servicios", self.servicios), ("profesionales", self.profesionales)):
            nombres = [catalogo._normal(x.nombre) for x in lista]
            ids = [x.id for x in lista if x.id]
            if len(set(nombres)) < len(nombres) or len(set(ids)) < len(ids):
                raise ValueError(f"hay dos {que} con el mismo nombre")
        return self


class NegocioNuevo(DatosDelNegocio):
    id: str | None = Field(None, description="El id corregido a mano. Sin id, sale del nombre. Después no cambia.")

    @field_validator("id")
    @classmethod
    def _id(cls, valor: str | None) -> str | None:
        if valor is None:
            return None
        if not 3 <= len(valor) <= LARGO_ID or not _ID_LEGIBLE.fullmatch(valor) or valor in _IDS_DEL_DEMO:
            raise ValueError("el id lleva de 3 a 32 letras minúsculas sin acento, números y guiones")
        return valor


class NegocioEditado(DatosDelNegocio):
    quitar_cierres: list[Annotated[str, Field(max_length=32)]] = Field(
        default_factory=list, max_length=40,
        description="Los ids de los cierres que se sacan. Va aparte y no por ausencia: el dueño puede haber cerrado "
                    "días desde su agenda mientras la pantalla estaba abierta.")


class EstadoDelNegocio(_Datos):
    activo: bool


# --- Lo que se devuelve ---


class Cierre(BaseModel):
    id: str
    desde: date
    hasta: date


class Ficha(BaseModel):
    """Todo lo que se cargó del negocio, para el formulario. Solo sale en el panel."""
    negocio_id: str
    nombre: str
    rubro: str
    zona: str
    direccion: str | None
    direccion_publica: bool
    telefono: str | None
    email: str | None
    faltas_de_cada_10: int | None
    mostrador: Mostrador
    activo: bool
    prueba: bool
    atiende_feriados: bool
    mp_conectado: bool
    tiene_link: bool = Field(description="true si ya se sacó un link privado de la agenda.")
    grilla_minutos: int = Field(30, description="Cada cuántos minutos puede empezar un turno.")
    turnera_estado: str = Field("aprobada", description="borrador, para_revisar o aprobada (turnera.py). Hasta "
                                                        "«aprobada» no se ofrece ningún horario.")
    profesionales: list[Profesional]
    servicios: list[ServicioDelAlta]
    cierres: list[Cierre] = Field(description="Los de días enteros y de todo el negocio que no pasaron.")
    avisos: list[str] = Field(description="Lo que conviene mirar después de guardar (turnos que siguen en pie).")


class NegocioDelPanel(BaseModel):
    negocio_id: str
    nombre: str
    zona: str
    activo: bool
    prueba: bool
    mp_conectado: bool


class NegociosDelPanel(BaseModel):
    negocios: list[NegocioDelPanel]


class IdPropuesto(BaseModel):
    negocio_id: str


def _hhmm(minutos: int) -> str:
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


def _negocio(s, negocio_id: object, *, para_cambiar: bool = False) -> Negocio:
    """El negocio, si es real. El demo no existe para el alta."""
    if not disponibilidad.es_id(negocio_id):
        raise NoExiste(_NO_EXISTE)
    consulta = select(Negocio).where(Negocio.id == negocio_id, Negocio.demo.is_(False))
    if para_cambiar:  # dos ediciones a la vez van de a una, y cerrar días espera a quien reserva (ver bloqueos)
        consulta = consulta.with_for_update()
    negocio = s.scalars(consulta).first()
    if negocio is None:
        raise NoExiste(_NO_EXISTE)
    return negocio


def _ficha(s, negocio: Negocio, momento: datetime, avisos_: list[str] | None = None) -> Ficha:
    s.flush()
    recursos = s.scalars(select(Recurso).where(Recurso.negocio_id == negocio.id, Recurso.activo.is_(True))
                         .order_by(Recurso.orden, Recurso.nombre, Recurso.id)).all()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    reglas = s.scalars(select(Regla).where(Regla.recurso_id.in_([r.id for r in recursos]), *disponibilidad.vigentes(hoy))
                       .order_by(Regla.dia, Regla.desde)).all()
    servicios = s.scalars(select(Servicio).where(Servicio.negocio_id == negocio.id, Servicio.activo.is_(True))
                          .order_by(Servicio.orden, Servicio.nombre, Servicio.id)).all()
    excepciones = s.scalars(select(Excepcion).where(
        Excepcion.negocio_id == negocio.id, Excepcion.recurso_id.is_(None), Excepcion.hasta > momento,
        Excepcion.repite_cada == 0)
        .order_by(Excepcion.desde, Excepcion.id)).all()
    # model_construct: lo que ya está guardado se muestra como está, aunque se haya cargado con SQL y hoy no pasaría.
    return Ficha.model_construct(
        negocio_id=negocio.id, nombre=negocio.nombre, rubro=negocio.rubro, zona=negocio.zona,
        direccion=negocio.direccion, direccion_publica=negocio.direccion_publica, telefono=negocio.telefono,
        email=negocio.email, faltas_de_cada_10=negocio.faltas_de_cada_10, activo=negocio.activo, prueba=negocio.prueba,
        atiende_feriados=negocio.atiende_feriados,
        mostrador=Mostrador.model_construct(desde=_hhmm(negocio.mostrador_desde), hasta=_hhmm(negocio.mostrador_hasta),
                                            dias=[int(d) for d in negocio.mostrador_dias]),
        mp_conectado=catalogo.mp_conectado(negocio), tiene_link=negocio.agenda_huella is not None,
        turnera_estado=negocio.turnera_estado or "aprobada", grilla_minutos=negocio.grilla_minutos,
        profesionales=[Profesional.model_construct(id=r.id, nombre=r.nombre, horario=[
            Tramo.model_construct(dia=g.dia, desde=_hhmm(g.desde), hasta=_hhmm(g.hasta))
            for g in reglas if g.recurso_id == r.id]) for r in recursos],
        servicios=[ServicioDelAlta.model_construct(id=sv.id, nombre=sv.nombre, duracion_minutos=sv.duracion_minutos,
                                                   precio=sv.precio, sena=sv.sena, categoria=sv.categoria or None)
                   for sv in servicios],
        cierres=[Cierre(id=e.id, desde=dias[0], hasta=dias[1]) for e in excepciones
                 if (dias := bloqueos.dias_enteros(e)) is not None],
        avisos=avisos_ or [])


# --- Guardar ---


def _propios(s, clase, negocio: Negocio) -> dict:
    return {x.id: x for x in s.scalars(select(clase).where(clase.negocio_id == negocio.id))}


def _guardar(s, negocio: Negocio, datos: DatosDelNegocio, momento: datetime) -> list[str]:
    """Pone el negocio como dicen los datos. Lo que falta de la lista queda inactivo. Devuelve los avisos."""
    for campo in _CAMPOS:
        setattr(negocio, campo, getattr(datos, campo))
    if datos.prueba is not None:
        negocio.prueba = datos.prueba
    if datos.atiende_feriados is not None:
        negocio.atiende_feriados = datos.atiende_feriados
    if datos.mostrador is not None:
        m = datos.mostrador
        negocio.mostrador_desde, negocio.mostrador_hasta = _minutos(m.desde), _minutos(m.hasta)
        negocio.mostrador_dias = "".join(str(d) for d in sorted(m.dias))
    if datos.grilla_minutos is not None:
        negocio.grilla_minutos = datos.grilla_minutos
    # La turnera nunca vuelve atrás: ni una aprobada, ni una que el dueño ya confirmó («para_revisar»). Destildar
    # «es de ejemplo» en una que no estaba aprobada la aprueba, y queda en el historial como cualquier aprobación (en un
    # alta nueva no hay nada que anotar: nace aprobada).
    if datos.turnera_de_ejemplo is False and negocio.turnera_estado != "aprobada":
        negocio.turnera_estado = "aprobada"
        turnera._anotar(s, negocio, "aparece", "aprobo", turnera.APROBADA, momento)
    recursos, servicios = _propios(s, Recurso, negocio), _propios(s, Servicio, negocio)
    hoy = momento.astimezone(ZONA_HORARIA).date()

    quedan = set()
    for orden, dato in enumerate(datos.profesionales):
        nuevo = dato.id is None
        if nuevo:
            recurso = Recurso(negocio_id=negocio.id, tipo="profesional")
            s.add(recurso)
        elif (recurso := recursos.get(dato.id)) is None:
            raise NoExiste("Ese profesional no es de este negocio: volvé a abrir la edición.")
        recurso.nombre, recurso.orden, recurso.activo = dato.nombre, orden, True
        s.flush()
        quedan.add(recurso.id)
        # La semana se toca solo si cambió: guardar otro dato del negocio no pisa un horario que el dueño dejó cargado
        # para más adelante. Va por el mismo camino que «Mis horarios» (turnera.py), y queda en el historial.
        tramos = sorted((t.dia, *t.minutos) for t in dato.horario)
        vigentes = sorted((r.dia, r.desde, r.hasta) for r in s.scalars(
            select(Regla).where(Regla.recurso_id == recurso.id, *disponibilidad.vigentes(hoy))))
        if tramos != vigentes:
            antes = None if nuevo else turnera._foto(s, recurso)
            turnera.poner_reglas(s, recurso, tramos, hoy, hoy, solo_la_de_hoy=True)
            if not nuevo:
                turnera._anotar(s, negocio, "aparece", "semana",
                                f"{limpiar(recurso.nombre)}: {turnera.semana_en_texto(tramos)}.", momento, antes=antes,
                                raros=turnera._raros(s, negocio, antes, turnera._foto(s, recurso), momento))
    avisos_ = []
    for recurso in recursos.values():
        if recurso.id not in quedan and recurso.activo:
            recurso.activo = False
            por_delante = s.scalar(select(func.count()).select_from(Reserva).where(
                Reserva.recurso_id == recurso.id, _viva(momento), Reserva.inicio > momento))
            if por_delante:
                avisos_.append(f"{limpiar(recurso.nombre)} ya no atiende y tiene {_turnos(por_delante)} por delante: "
                               "siguen en pie en la agenda.")

    quedan = set()
    for orden, dato in enumerate(datos.servicios):
        if dato.id is None:
            servicio = Servicio(negocio_id=negocio.id)
            s.add(servicio)
        elif (servicio := servicios.get(dato.id)) is None:
            raise NoExiste("Ese servicio no es de este negocio: volvé a abrir la edición.")
        servicio.nombre, servicio.duracion_minutos = dato.nombre, dato.duracion_minutos
        servicio.precio, servicio.sena, servicio.orden, servicio.activo = dato.precio, dato.sena, orden, True
        # Quien edita sin mandar el campo (el panel no lo muestra) no la cambia: se vacía solo con un null a propósito.
        if dato.id is None or "categoria" in dato.model_fields_set:
            servicio.categoria = dato.categoria or ""
        s.flush()
        quedan.add(servicio.id)
    for servicio in servicios.values():
        if servicio.id not in quedan:
            servicio.activo = False

    for dias in datos.cierres:
        _, en_pie = bloqueos.anotar_cierre(s, negocio, dias.desde, dias.hasta, momento)
        if en_pie:
            avisos_.append(f"En los días que cerraste (desde el {dias.desde:%d/%m}) hay {_turnos(en_pie)}: siguen en "
                           "pie. Si no se atienden, hay que cancelarlos desde la agenda.")
    return avisos_


def _turnos(cuantos: int) -> str:
    return f"{cuantos} {'turno' if cuantos == 1 else 'turnos'}"


def _el_mismo(s, negocio_id: str, datos: NegocioNuevo, momento: datetime) -> Ficha | None:
    """La ficha del negocio que ya tiene ese id, si es este mismo pedido repetido: todos los datos iguales y todavía sin
    link de la agenda («Listo» lo saca apenas aparece, así que nadie llegó a verla). Si no, None."""
    negocio = s.get(Negocio, negocio_id)
    if negocio is None or negocio.demo or not negocio.activo or negocio.agenda_huella is not None:
        return None
    ficha = _ficha(s, negocio, momento)
    hoy = momento.astimezone(ZONA_HORARIA).date()

    def lo_cargado(x) -> tuple:
        m = x.mostrador or ficha.mostrador
        de_ejemplo = x.turnera_estado == "borrador" if isinstance(x, Ficha) else bool(x.turnera_de_ejemplo)
        return (*(getattr(x, campo) for campo in _CAMPOS), bool(x.prueba), bool(x.atiende_feriados), de_ejemplo,
                x.grilla_minutos or 30,
                (m.desde, m.hasta, sorted(m.dias)),
                [(p.nombre, sorted((t.dia, *t.minutos) for t in p.horario)) for p in x.profesionales],
                [(v.nombre, v.duracion_minutos, v.precio, v.sena, v.categoria or None) for v in x.servicios],
                {(c.desde, c.hasta) for c in x.cierres if c.hasta >= hoy})
    return ficha if lo_cargado(ficha) == lo_cargado(datos) else None


def crear(datos: NegocioNuevo, *, ahora: datetime | None = None) -> Ficha:
    """Da de alta un negocio real. Si es el mismo pedido otra vez (la respuesta anterior se perdió), devuelve el que ya
    entró. Errores: IdOcupado (el id corregido a mano ya está)."""
    momento = ahora or disponibilidad._ahora()
    ocupado = ("Ya hay un negocio con ese id: «{}». Si lo acabás de cargar, está en la lista: editalo ahí. Si es otro, "
               "probá con otro id (por ejemplo, con -2 al final).")
    with _transaccion() as s:
        negocio_id = datos.id or _id_libre(s, datos.nombre)
        negocio = Negocio(id=negocio_id, creado=momento, nombre=datos.nombre, activo=True, demo=False, prueba=False,
                          turnera_estado="borrador" if datos.turnera_de_ejemplo else "aprobada")
        s.add(negocio)
        try:
            s.flush()  # decide la clave primaria, no un chequeo previo
        except IntegrityError:
            s.rollback()
            ya_esta = _el_mismo(s, negocio_id, datos, momento)
            if ya_esta is None:
                raise IdOcupado(ocupado.format(negocio_id)) from None
            return ya_esta
        avisos_ = _guardar(s, negocio, datos, momento)
        ficha = _ficha(s, negocio, momento, avisos_)
        s.commit()
    return ficha


def editar(negocio_id: object, datos: NegocioEditado, *, ahora: datetime | None = None) -> Ficha:
    """Cambia los datos de un negocio real. El id no cambia. Errores: NoExiste."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        for cierre_id in dict.fromkeys(datos.quitar_cierres):
            cierre = s.get(Excepcion, cierre_id) if disponibilidad.es_id(cierre_id) else None
            if cierre is None:  # el dueño ya lo abrió desde su agenda: es lo que se pedía
                continue
            if cierre.negocio_id != negocio.id or cierre.recurso_id is not None:
                raise NoExiste("Ese cierre no es de este negocio: volvé a abrir la edición.")
            s.delete(cierre)
        sin_aprobar = negocio.turnera_estado != "aprobada"
        avisos_ = _guardar(s, negocio, datos, momento)
        ficha = _ficha(s, negocio, momento, avisos_)
        se_aprobo = sin_aprobar and negocio.turnera_estado == "aprobada"
        s.commit()
    if se_aprobo:
        se_libero(ficha.negocio_id, ahora=momento)  # recién ahora hay horarios: a la lista de espera, como al aprobar
    return ficha


def cambiar_estado(negocio_id: object, activo: bool, *, ahora: datetime | None = None) -> Ficha:
    """Desactiva (o vuelve a activar) un negocio real. Inactivo no sale en buscar_negocios ni en /reservar y no toma
    reservas nuevas. No borra nada: sus turnos siguen en pie y se ven en su agenda."""
    momento = ahora or disponibilidad._ahora()
    with _transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        negocio.activo = activo
        avisos_ = []
        if not activo:
            por_delante = s.scalar(select(func.count()).select_from(Reserva).where(
                Reserva.negocio_id == negocio.id, _viva(momento), Reserva.inicio > momento))
            if por_delante:
                avisos_.append(f"Tiene {_turnos(por_delante)} por delante: siguen en pie y se ven en su agenda.")
        ficha = _ficha(s, negocio, momento, avisos_)
        s.commit()
    return ficha


# --- Leer ---


def ver(negocio_id: object, *, ahora: datetime | None = None) -> Ficha:
    with _transaccion(escribe=False) as s:
        return _ficha(s, _negocio(s, negocio_id), ahora or disponibilidad._ahora())


def listar() -> NegociosDelPanel:
    """Los negocios reales, activos o no, por nombre. Sin los demos."""
    with _transaccion(escribe=False) as s:
        negocios = s.scalars(select(Negocio).where(Negocio.demo.is_(False))).all()
    return NegociosDelPanel(negocios=[
        NegocioDelPanel(negocio_id=n.id, nombre=n.nombre, zona=n.zona, activo=n.activo, prueba=n.prueba,
                        mp_conectado=catalogo.mp_conectado(n))
        for n in sorted(negocios, key=lambda n: (catalogo._normal(n.nombre), n.id))])


def proponer_id(nombre: object) -> IdPropuesto:
    if not isinstance(nombre, str) or len(nombre) > 120:
        raise DatoInvalido("El nombre puede tener hasta 120 caracteres.")
    with _transaccion(escribe=False) as s:
        return IdPropuesto(negocio_id=_id_libre(s, nombre))
