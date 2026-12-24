"""Negocios de demostración: inventados, para probar el puente sin datos de nadie. «Consultorio Demo» y «Estética Demo»
son los de siempre; «Dental Palermo Demo» y «Sonrisas Belgrano Demo» se sumaron con el buscador entre negocios
(buscador.py), para que una búsqueda como «limpieza dental demo» tenga varios consultorios para comparar.

Cada uno está completo, como un negocio de verdad: precios, política de cancelación, coberturas, preguntas frecuentes y 2 o
3 turnos ya tomados por día (ocupar_demos). Todo es inventado, y cada respuesta que los nombra lo dice (AVISO_DEMO). No
tienen dirección ni teléfono: podrían ser de alguien.

Se cargan con:  cd api && python -m app.reservas.semilla
En Render corre sola en cada publicación. Solo toca negocios con demo = true, y de esos completa lo que falta.
"""

import logging
import random
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from ..db import _ahora, sesion
from . import disponibilidad, politica
from .ajustes import ajustes_mp
from .modelos import (
    ZONA_HORARIA, Bloqueo, CambioDeTurnera, DiaSuelto, Negocio, Pregunta, Recurso, Regla, Servicio,
)

registro = logging.getLogger(__name__)

# Ids fijos y fáciles de escribir a mano en el inspector de MCP o en el navegador.
NEGOCIO_ID = "consultorio-demo"
ESTETICA_ID = "estetica-demo"
DENTAL_ID = "dental-demo"
SONRISAS_ID = "sonrisas-demo"
PROFESIONALES = (("demo-dra-ana", "Dra. Ana Demo"), ("demo-dr-luis", "Dr. Luis Demo"))
# (id, nombre, duración en minutos, seña en pesos, precio en pesos).
SERVICIOS = (
    ("demo-consulta", "Consulta", 30, 5000, 25000),
    ("demo-limpieza", "Limpieza", 45, 0, 35000),
    ("demo-blanqueamiento", "Blanqueamiento", 60, 0, 120000),
)
# (días, desde, hasta) en minutos desde la medianoche: lunes a viernes de 9 a 18 y sábados de 9 a 13.
HORARIO = ((range(0, 5), 9 * 60, 18 * 60), ([5], 9 * 60, 13 * 60))


@dataclass(frozen=True)
class Demo:
    id: str
    nombre: str
    rubro: str
    zona: str
    profesionales: tuple
    servicios: tuple  # (id, nombre, minutos, seña, precio)
    horario: tuple
    # La política de cancelación con la que nace: (horas de aviso, la seña se descuenta, minutos de tolerancia). No es la
    # misma en todos: comparar negocios es también comparar políticas. Se cambia desde el panel, como cualquiera.
    politica: tuple
    coberturas: tuple  # ids de listas.COBERTURAS, en ese orden
    preguntas: tuple  # (pregunta, respuesta), con los límites de ficha.PreguntaFrecuente
    # Dónde queda, para el buscador: ids de listas.py y un punto redondeado a tres decimales. Inventado, como todo.
    localidad: str | None = None
    barrio: str | None = None
    lat: float | None = None
    lng: float | None = None


DEMOS = (
    Demo(NEGOCIO_ID, "Consultorio Demo", "odontologia", "CABA", PROFESIONALES, SERVICIOS, HORARIO,
         politica=(24, True, 10), coberturas=("particular", "osde", "swiss-medical", "galeno"),
         preguntas=(
             ("¿Cómo llego?", "Estamos en Palermo, a pocas cuadras del subte D. También paran varios colectivos cerca."),
             ("¿Atienden con obra social?", "Sí: OSDE, Swiss Medical y Galeno. También atendemos en forma particular."),
             ("¿Qué tengo que llevar?", "Tu DNI y, si venís con cobertura, la credencial. Llegá 5 minutos antes."),
         ),
         localidad="caba", barrio="palermo", lat=-34.580, lng=-58.425),
    # Día 7: el segundo rubro del primer cliente. Sin fotos, dirección ni teléfono (no se inventan). Su seña es
    # simulada, aunque RESERVAS_DEMO_COBRA haga cobrar al consultorio (SIEMPRE_SIMULADA y catalogo.cobra_con_demo_cobra).
    Demo(ESTETICA_ID, "Estética Demo", "estetica", "La Plata",
         (("estetica-sofia", "Sofía Demo"), ("estetica-marta", "Marta Demo")),
         (("estetica-limpieza-facial", "Limpieza facial", 60, 0, 35000),
          ("estetica-cejas", "Perfilado de cejas", 30, 0, 18000),
          ("estetica-depilacion", "Depilación láser", 45, 5000, 40000)),
         # Martes a viernes de 10 a 19 y sábados de 9 a 14.
         ((range(1, 5), 10 * 60, 19 * 60), ([5], 9 * 60, 14 * 60)),
         politica=(48, True, 10), coberturas=("particular", "osde", "ioma"),
         preguntas=(
             ("¿Cómo llego?", "Estamos en el centro de La Plata, con varias líneas de colectivo cerca."),
             ("¿Atienden con obra social?", "Trabajamos con OSDE e IOMA, según el plan. Si no, en forma particular."),
             ("¿Qué tengo que llevar?", "Tu DNI y, si venís con cobertura, la credencial. Vení sin maquillaje."),
         ),
         localidad="la-plata", barrio="centro", lat=-34.921, lng=-57.954),
    # Mejora 2 (el buscador entre negocios): dos consultorios más, cerca del primero, para comparar. Su seña es
    # siempre simulada.
    Demo(DENTAL_ID, "Dental Palermo Demo", "odontologia", "CABA", (("dental-dra-lucia", "Dra. Lucía Demo"),),
         (("dental-limpieza", "Limpieza dental", 45, 0, 35000),
          ("dental-consulta", "Consulta", 30, 0, 20000),
          ("dental-blanqueamiento", "Blanqueamiento", 60, 10000, 120000)),
         ((range(0, 5), 10 * 60, 20 * 60),),  # lunes a viernes de 10 a 20
         politica=(24, True, 10), coberturas=("particular", "osde", "omint", "medife"),
         preguntas=(
             ("¿Cómo llego?", "Estamos en Palermo, cerca de la avenida Santa Fe. Se llega en subte y en colectivo."),
             ("¿Atienden con obra social?", "Sí: OSDE, Omint y Medifé. También atendemos en forma particular."),
             ("¿Qué tengo que llevar?", "Tu DNI y, si venís con cobertura, la credencial."),
         ),
         localidad="caba", barrio="palermo", lat=-34.588, lng=-58.430),
    Demo(SONRISAS_ID, "Sonrisas Belgrano Demo", "odontologia", "CABA", (("sonrisas-dr-martin", "Dr. Martín Demo"),),
         (("sonrisas-limpieza", "Limpieza dental", 45, 5000, 28000),
          ("sonrisas-consulta", "Consulta", 30, 0, 18000)),
         ((range(0, 5), 12 * 60, 20 * 60), ([5], 9 * 60, 13 * 60)),  # lunes a viernes de 12 a 20 y sábados de 9 a 13
         politica=(48, True, 15), coberturas=("particular", "swiss-medical", "ioma"),
         preguntas=(
             ("¿Cómo llego?", "Estamos en Belgrano, cerca del subte D y del tren Mitre."),
             ("¿Atienden con obra social?", "Sí: Swiss Medical e IOMA. También atendemos en forma particular."),
             ("¿Qué tengo que llevar?", "Tu DNI y, si venís con cobertura, la credencial. Llegá 10 minutos antes."),
         ),
         localidad="caba", barrio="belgrano", lat=-34.562, lng=-58.456),
)
# Los demos que simulan la seña siempre, aunque RESERVAS_DEMO_COBRA=1 (que es para cobrar de verdad con el consultorio).
SIEMPRE_SIMULADA = (ESTETICA_ID, DENTAL_ID, SONRISAS_ID)
# La seña con la que se grabó el pago real en el Consultorio Demo (demo.md): si quedó puesta, vuelve a la de siempre.
SENA_DEL_VIDEO = 500
# Para cuántos días, contando hoy, hay turnos ya tomados en los demos.
DIAS_OCUPADOS = 15
# Con menos horarios libres que estos (del servicio más corto), un día queda como está: hoy a última hora, lo poco que
# queda es para quien quiera reservar. Alcanza para un sábado de media jornada con un solo profesional.
MINIMO_LIBRES = 8


def _crear(s, demo: Demo) -> Negocio:
    negocio = Negocio(id=demo.id, nombre=demo.nombre, rubro=demo.rubro, zona=demo.zona, grilla_minutos=30, demo=True,
                      localidad=demo.localidad, barrio=demo.barrio, lat=demo.lat, lng=demo.lng)
    s.add(negocio)
    s.flush()
    for orden, (recurso_id, nombre) in enumerate(demo.profesionales, start=1):
        s.add(Recurso(id=recurso_id, negocio_id=negocio.id, tipo="profesional", nombre=nombre, orden=orden))
    for orden, (servicio_id, nombre, duracion, sena, precio) in enumerate(demo.servicios, start=1):
        s.add(Servicio(id=servicio_id, negocio_id=negocio.id, nombre=nombre, duracion_minutos=duracion, sena=sena,
                       precio=precio, orden=orden))
    s.flush()
    _poner_horario(s, demo)
    return negocio


def _poner_horario(s, demo: Demo) -> None:
    for recurso_id, _ in demo.profesionales:
        for dias, desde, hasta in demo.horario:
            for dia in dias:
                s.add(Regla(recurso_id=recurso_id, dia=dia, desde=desde, hasta=hasta))
    s.flush()


def reponer_turnera(s, negocio: Negocio) -> None:
    """Deja la turnera de un demo como la de la semilla: su semana de siempre, sin días sueltos, sin historial de cambios
    y aprobada. Lo usa «Dejar la demo como nueva» (lo que se probó en «Mis horarios» en una charla no queda para la
    próxima). Un demo que no es de la semilla solo pierde los días sueltos y el historial."""
    s.execute(delete(DiaSuelto).where(DiaSuelto.negocio_id == negocio.id))
    s.execute(delete(CambioDeTurnera).where(CambioDeTurnera.negocio_id == negocio.id))
    negocio.turnera_estado = "aprobada"
    demo = next((d for d in DEMOS if d.id == negocio.id), None)
    if demo is not None:
        negocio.grilla_minutos = 30
        s.execute(delete(Regla).where(Regla.recurso_id.in_([recurso_id for recurso_id, _ in demo.profesionales])))
        s.flush()
        _poner_horario(s, demo)
    s.flush()


def _completar(s, demo: Demo, negocio: Negocio) -> None:
    """Le pone a un demo lo que le falta, y solo eso: lo que alguien ya cargó (el lugar, una política, un precio, las
    coberturas, las preguntas) queda como está. La única que se pisa es la seña de $500 del video, que no tiene que
    quedar en un demo; salvo con RESERVAS_DEMO_COBRA prendida, que es cuando se graba: ahí se cobra de verdad."""
    if not negocio.localidad:
        negocio.localidad, negocio.barrio, negocio.lat, negocio.lng = demo.localidad, demo.barrio, demo.lat, demo.lng
    if not negocio.coberturas:
        negocio.coberturas = ",".join(demo.coberturas)
    if politica.vigente(s, negocio.id) is None:
        horas, descuenta, tolerancia = demo.politica
        politica.guardar(s, negocio.id, politica.DatosDePolitica(horas_aviso=horas, sena_descuenta=descuenta,
                                                                 tolerancia_minutos=tolerancia),
                         _ahora())
    if not s.scalar(select(func.count()).select_from(Pregunta).where(Pregunta.negocio_id == negocio.id)):
        s.add_all(Pregunta(negocio_id=negocio.id, orden=orden, pregunta=pregunta, respuesta=respuesta)
                  for orden, (pregunta, respuesta) in enumerate(demo.preguntas))
    for servicio_id, _, _, sena, precio in demo.servicios:
        servicio = s.get(Servicio, servicio_id)
        if servicio is None or servicio.negocio_id != negocio.id:
            continue
        if servicio.sena == SENA_DEL_VIDEO and not ajustes_mp().demo_cobra:
            servicio.sena = sena
        if servicio.precio is None:
            servicio.precio = precio
    s.flush()


def sembrar(s) -> Negocio:
    """Crea los negocios de demostración que falten y devuelve el Consultorio Demo. Mira cada uno por su id: si ya
    está, solo completa lo que le falta (_completar), así que correrla dos veces no duplica ni pisa lo que se cambió a
    mano. Un negocio con ese id que no sea demo no se toca.

    Toma la fila de cada negocio (FOR UPDATE), como el panel al guardar la ficha: así no escriben los dos la misma versión
    de la política. Un choque acá frenaría el arranque de la API."""
    s.flush()
    for demo in DEMOS:
        negocio = s.scalars(select(Negocio).where(Negocio.id == demo.id).with_for_update()).first()
        if negocio is None:
            negocio = _crear(s, demo)
        if negocio.demo:
            _completar(s, demo, negocio)
    return s.get(Negocio, NEGOCIO_ID)


# --- Los turnos ya tomados: que la agenda de un demo no se vea vacía ni todos sus horarios libres ---


def _id_del_tomado(demo_id: str, dia: date, numero: int) -> str:
    return f"{demo_id}-{dia:%Y%m%d}-{numero}"


def es_tomado(demo_id: str, bloqueo_id: str) -> bool:
    """¿Ese bloqueo es de los turnos tomados que carga la semilla, y no uno que alguien ocupó desde la agenda?"""
    return re.fullmatch(re.escape(demo_id) + r"-\d{8}-\d", bloqueo_id) is not None


def ocupar_demos(*, ahora: datetime | None = None, reponer: str | None = None) -> int:
    """Deja 2 o 3 turnos tomados por día en cada demo, de hoy a DIAS_OCUPADOS días. Devuelve cuántos sumó.

    Son bloqueos, como los que el dueño ocupa desde su agenda: sin datos de nadie, no son reservas ni cuentan en las
    métricas. Van en horarios que el motor da libres (así no caen en un feriado, en un día cerrado ni sobre una reserva)
    y los toma reservas.ocupar_bloques, como siempre: si alguien se adelantó, gana quien ya estaba. Un día con pocos
    horarios libres (MINIMO_LIBRES) no se toca.

    Correrla otra vez no duplica: el id sale del negocio, el día y el número, y un día que ya tiene alguno no se vuelve a
    tocar, aunque después se libere uno. Cada demo usa siempre la misma suerte para cada día.

    Con «reponer» (el id de un demo), solo ese, y además completa los días a los que se les liberó alguno
    (demo_nueva.py)."""
    momento = ahora or disponibilidad._ahora()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    dias = [hoy + timedelta(days=n) for n in range(DIAS_OCUPADOS)]
    sumados = 0
    with sesion() as s:
        for demo in DEMOS:
            if reponer not in (None, demo.id):
                continue
            negocio = s.get(Negocio, demo.id)
            if negocio is None or not negocio.demo or not negocio.activo:
                continue
            listos = set(s.scalars(select(Bloqueo.id).where(
                Bloqueo.negocio_id == demo.id, Bloqueo.inicio >= disponibilidad._instante(hoy, 0),
                Bloqueo.id.startswith(f"{demo.id}-", autoescape=True))))
            faltan = [dia for dia in dias
                      if reponer or not any(_id_del_tomado(demo.id, dia, numero) in listos for numero in range(3))]
            for dia in _con_lugar(s, demo, faltan, momento):
                suerte = random.Random(f"{demo.id} {dia}")
                for numero in range(suerte.choice((2, 3))):
                    if _id_del_tomado(demo.id, dia, numero) in listos:
                        continue
                    sumados += _tomar_uno(s, demo, dia, numero, suerte, momento)
    return sumados


def _con_lugar(s, demo: Demo, dias: list[date], momento: datetime) -> list[date]:
    """De esos días, los que tienen horarios de sobra. Pregunta una sola vez por demo: esto corre en cada arranque y los
    domingos y los feriados siempre faltan, porque nunca tienen nada que ocupar."""
    servicio = s.scalars(select(Servicio).where(Servicio.negocio_id == demo.id, Servicio.activo.is_(True))
                         .order_by(Servicio.duracion_minutos + Servicio.buffer_minutos, Servicio.id).limit(1)).first()
    if servicio is None or not dias:
        return []
    libres = Counter(h.inicio.astimezone(ZONA_HORARIA).date()
                     for h in disponibilidad.horarios_libres(s, servicio, dias[0], dias[-1], ahora=momento))
    return [dia for dia in dias if libres[dia] >= MINIMO_LIBRES]


def _tomar_uno(s, demo: Demo, dia: date, numero: int, suerte: random.Random, momento: datetime) -> bool:
    from .reservas import HorarioOcupado, ocupar_bloques  # acá adentro: reservas llega a este módulo por catalogo

    servicio = s.get(Servicio, suerte.choice(demo.servicios)[0])
    libres = disponibilidad.horarios_libres(s, servicio, dia, dia, ahora=momento) if servicio is not None else []
    if not libres:
        return False
    elegido = suerte.choice(libres)
    tomado = Bloqueo(id=_id_del_tomado(demo.id, dia, numero), creado=momento, negocio_id=demo.id,
                     recurso_id=elegido.recurso_id, inicio=elegido.inicio,
                     fin=elegido.fin + timedelta(minutes=servicio.buffer_minutos))
    try:
        ocupar_bloques(s, tomado, ahora=momento)
        s.commit()
    except (HorarioOcupado, IntegrityError):  # otra instancia o una reserva llegó antes: decide la base
        s.rollback()
        return False
    return True


_ultimo_dia: date | None = None


def tarea_diaria(*, ahora: datetime | None = None) -> None:
    """Para la tarea periódica: una vez por día (de Argentina), suma los turnos tomados del día que se agrega al final."""
    global _ultimo_dia
    momento = ahora or disponibilidad._ahora()
    hoy = momento.astimezone(ZONA_HORARIA).date()
    if _ultimo_dia == hoy:
        return
    ocupar_demos(ahora=momento)
    _ultimo_dia = hoy


if __name__ == "__main__":
    with sesion() as s:
        sembrar(s)
        s.commit()
    try:
        ocupar_demos()
    except Exception as error:  # noqa: BLE001  es para que se vea mejor: no puede impedir que la API arranque
        registro.warning("Reservas: no se pudieron cargar los turnos tomados de los demos (%s)", type(error).__name__)
    for demo in DEMOS:
        print(f"Listo: «{demo.nombre}» (negocio de demostración, datos inventados).")
        print(f"  negocio_id:  {demo.id}")
        print("  servicio_id: " + " | ".join(servicio_id for servicio_id, *_ in demo.servicios))
    print("Con la API andando (uvicorn app.main:app --port 8000), los horarios se ven en:")
    print(f"  http://localhost:8000/api/reservas/negocios/{NEGOCIO_ID}/horarios?servicio_id={SERVICIOS[0][0]}")
