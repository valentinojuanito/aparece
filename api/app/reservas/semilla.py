"""Negocios de demostración: inventados, para probar el puente sin datos de nadie. «Consultorio Demo» y «Estética Demo»
son los de siempre; «Dental Palermo Demo» y «Sonrisas Belgrano Demo» se sumaron con el buscador entre negocios
(buscador.py), para que una búsqueda como «limpieza dental demo» tenga varios consultorios para comparar.

Se cargan con:  cd api && python -m app.reservas.semilla
"""

from dataclasses import dataclass

from ..db import _ahora, sesion
from . import politica
from .modelos import Negocio, Recurso, Regla, Servicio

# Ids fijos y fáciles de escribir a mano en el inspector de MCP o en el navegador.
NEGOCIO_ID = "consultorio-demo"
ESTETICA_ID = "estetica-demo"
DENTAL_ID = "dental-demo"
SONRISAS_ID = "sonrisas-demo"
PROFESIONALES = (("demo-dra-ana", "Dra. Ana Demo"), ("demo-dr-luis", "Dr. Luis Demo"))
# (id, nombre, duración en minutos, seña en pesos). Sin precio: el pedido no lo da y los precios no se inventan.
SERVICIOS = (
    ("demo-consulta", "Consulta", 30, 5000),
    ("demo-limpieza", "Limpieza", 45, 0),
    ("demo-blanqueamiento", "Blanqueamiento", 60, 0),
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
    servicios: tuple  # (id, nombre, minutos, seña) o, con precio, (id, nombre, minutos, seña, precio)
    horario: tuple
    # Dónde queda, para el buscador: ids de listas.py y un punto redondeado a tres decimales. Inventado, como todo.
    localidad: str | None = None
    barrio: str | None = None
    lat: float | None = None
    lng: float | None = None
    # La política de cancelación con la que nace: (horas de aviso, la seña se descuenta, minutos de tolerancia). Solo
    # los demos del buscador: comparar negocios es también comparar políticas. Se cambia desde el panel, como cualquiera.
    politica: tuple | None = None


DEMOS = (
    Demo(NEGOCIO_ID, "Consultorio Demo", "odontologia", "CABA", PROFESIONALES, SERVICIOS, HORARIO,
         localidad="caba", barrio="palermo", lat=-34.580, lng=-58.425),
    # Día 7: el segundo rubro del primer cliente. Sin precios, fotos, dirección ni teléfono (no se inventan). Su seña
    # es siempre simulada, aunque RESERVAS_DEMO_COBRA haga cobrar al consultorio (SIEMPRE_SIMULADA y catalogo.cobra_con_demo_cobra).
    Demo(ESTETICA_ID, "Estética Demo", "estetica", "La Plata",
         (("estetica-sofia", "Sofía Demo"), ("estetica-marta", "Marta Demo")),
         (("estetica-limpieza-facial", "Limpieza facial", 60, 0),
          ("estetica-cejas", "Perfilado de cejas", 30, 0),
          ("estetica-depilacion", "Depilación láser", 45, 5000)),
         # Martes a viernes de 10 a 19 y sábados de 9 a 14.
         ((range(1, 5), 10 * 60, 19 * 60), ([5], 9 * 60, 14 * 60)),
         localidad="la-plata", barrio="centro", lat=-34.921, lng=-57.954),
    # Mejora 2 (el buscador entre negocios): dos consultorios más, cerca del primero, para comparar. Estos sí tienen
    # precios, porque el buscador los compara y filtra por precio máximo: son inventados, como todo en un negocio de
    # demostración, y cada respuesta que los trae lo dice (AVISO_DEMO). Su seña es siempre simulada.
    Demo(DENTAL_ID, "Dental Palermo Demo", "odontologia", "CABA", (("dental-dra-lucia", "Dra. Lucía Demo"),),
         (("dental-limpieza", "Limpieza dental", 45, 0, 35000),
          ("dental-consulta", "Consulta", 30, 0, 20000),
          ("dental-blanqueamiento", "Blanqueamiento", 60, 10000, 120000)),
         ((range(0, 5), 10 * 60, 20 * 60),),  # lunes a viernes de 10 a 20
         localidad="caba", barrio="palermo", lat=-34.588, lng=-58.430, politica=(24, True, 10)),
    Demo(SONRISAS_ID, "Sonrisas Belgrano Demo", "odontologia", "CABA", (("sonrisas-dr-martin", "Dr. Martín Demo"),),
         (("sonrisas-limpieza", "Limpieza dental", 45, 5000, 28000),
          ("sonrisas-consulta", "Consulta", 30, 0, 18000)),
         ((range(0, 5), 12 * 60, 20 * 60), ([5], 9 * 60, 13 * 60)),  # lunes a viernes de 12 a 20 y sábados de 9 a 13
         localidad="caba", barrio="belgrano", lat=-34.562, lng=-58.456, politica=(48, True, 15)),
)
# Los demos que simulan la seña siempre, aunque RESERVAS_DEMO_COBRA=1 (que es para cobrar de verdad con el consultorio).
SIEMPRE_SIMULADA = (ESTETICA_ID, DENTAL_ID, SONRISAS_ID)


def _crear(s, demo: Demo) -> Negocio:
    negocio = Negocio(id=demo.id, nombre=demo.nombre, rubro=demo.rubro, zona=demo.zona, grilla_minutos=30, demo=True,
                      localidad=demo.localidad, barrio=demo.barrio, lat=demo.lat, lng=demo.lng)
    s.add(negocio)
    s.flush()
    for orden, (recurso_id, nombre) in enumerate(demo.profesionales, start=1):
        s.add(Recurso(id=recurso_id, negocio_id=negocio.id, tipo="profesional", nombre=nombre, orden=orden))
    for orden, (servicio_id, nombre, duracion, sena, *precio) in enumerate(demo.servicios, start=1):
        s.add(Servicio(id=servicio_id, negocio_id=negocio.id, nombre=nombre, duracion_minutos=duracion, sena=sena,
                       precio=precio[0] if precio else None, orden=orden))
    s.flush()
    for recurso_id, _ in demo.profesionales:
        for dias, desde, hasta in demo.horario:
            for dia in dias:
                s.add(Regla(recurso_id=recurso_id, dia=dia, desde=desde, hasta=hasta))
    s.flush()
    if demo.politica:
        horas, descuenta, tolerancia = demo.politica
        politica.guardar(s, negocio.id, politica.DatosDePolitica(horas_aviso=horas, sena_descuenta=descuenta,
                                                                 tolerancia_minutos=tolerancia),
                         _ahora())
    return negocio


def sembrar(s) -> Negocio:
    """Crea los negocios de demostración que falten y devuelve el Consultorio Demo. Mira cada uno por su id: si ya
    está, no toca sus servicios ni sus horarios, así que correrla dos veces no duplica ni pisa lo que se cambió a mano.

    Lo único que completa en uno que ya está es dónde queda (localidad, barrio y punto), y solo si no tiene localidad
    cargada: los demos de antes del buscador entre negocios no la tenían, y sin eso no salen en una búsqueda por zona.
    Si alguien ya la cargó desde el panel, queda como está."""
    for demo in DEMOS:
        negocio = s.get(Negocio, demo.id)
        if negocio is None:
            _crear(s, demo)
        elif negocio.demo and not negocio.localidad:
            negocio.localidad, negocio.barrio, negocio.lat, negocio.lng = demo.localidad, demo.barrio, demo.lat, demo.lng
    return s.get(Negocio, NEGOCIO_ID)


if __name__ == "__main__":
    with sesion() as s:
        sembrar(s)
        s.commit()
    for demo in DEMOS:
        print(f"Listo: «{demo.nombre}» (negocio de demostración, datos inventados).")
        print(f"  negocio_id:  {demo.id}")
        print("  servicio_id: " + " | ".join(servicio_id for servicio_id, *_ in demo.servicios))
    print("Con la API andando (uvicorn app.main:app --port 8000), los horarios se ven en:")
    print(f"  http://localhost:8000/api/reservas/negocios/{NEGOCIO_ID}/horarios?servicio_id={SERVICIOS[0][0]}")
