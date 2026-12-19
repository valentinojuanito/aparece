"""Negocios de prueba «Consultorio Demo» y «Estética Demo»: inventados, para probar el puente sin datos de nadie.

Se cargan con:  cd api && python -m app.reservas.semilla
"""

from dataclasses import dataclass

from ..db import sesion
from .modelos import Negocio, Recurso, Regla, Servicio

# Ids fijos y fáciles de escribir a mano en el inspector de MCP o en el navegador.
NEGOCIO_ID = "consultorio-demo"
ESTETICA_ID = "estetica-demo"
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
    servicios: tuple
    horario: tuple


DEMOS = (
    Demo(NEGOCIO_ID, "Consultorio Demo", "odontologia", "CABA", PROFESIONALES, SERVICIOS, HORARIO),
    # Día 7: el segundo rubro del primer cliente. Sin precios, fotos, dirección ni teléfono (no se inventan). Su seña
    # es siempre simulada, aunque RESERVAS_DEMO_COBRA haga cobrar al consultorio (SIEMPRE_SIMULADA y catalogo.cobra_con_demo_cobra).
    Demo(ESTETICA_ID, "Estética Demo", "estetica", "La Plata",
         (("estetica-sofia", "Sofía Demo"), ("estetica-marta", "Marta Demo")),
         (("estetica-limpieza-facial", "Limpieza facial", 60, 0),
          ("estetica-cejas", "Perfilado de cejas", 30, 0),
          ("estetica-depilacion", "Depilación láser", 45, 5000)),
         # Martes a viernes de 10 a 19 y sábados de 9 a 14.
         ((range(1, 5), 10 * 60, 19 * 60), ([5], 9 * 60, 14 * 60))),
)
# Los demos que simulan la seña siempre, aunque RESERVAS_DEMO_COBRA=1 (que es para cobrar de verdad con el consultorio).
SIEMPRE_SIMULADA = (ESTETICA_ID,)


def _crear(s, demo: Demo) -> Negocio:
    negocio = Negocio(id=demo.id, nombre=demo.nombre, rubro=demo.rubro, zona=demo.zona, grilla_minutos=30, demo=True)
    s.add(negocio)
    s.flush()
    for orden, (recurso_id, nombre) in enumerate(demo.profesionales, start=1):
        s.add(Recurso(id=recurso_id, negocio_id=negocio.id, tipo="profesional", nombre=nombre, orden=orden))
    for orden, (servicio_id, nombre, duracion, sena) in enumerate(demo.servicios, start=1):
        s.add(Servicio(id=servicio_id, negocio_id=negocio.id, nombre=nombre, duracion_minutos=duracion, sena=sena,
                       orden=orden))
    s.flush()
    for recurso_id, _ in demo.profesionales:
        for dias, desde, hasta in demo.horario:
            for dia in dias:
                s.add(Regla(recurso_id=recurso_id, dia=dia, desde=desde, hasta=hasta))
    s.flush()
    return negocio


def sembrar(s) -> Negocio:
    """Crea los negocios de demostración que falten y devuelve el Consultorio Demo. Mira cada uno por su id: si ya
    está, no toca nada de él (ni sus servicios ni sus horarios), así que correrla dos veces no duplica ni pisa lo que se
    cambió a mano."""
    for demo in DEMOS:
        if s.get(Negocio, demo.id) is None:
            _crear(s, demo)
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
