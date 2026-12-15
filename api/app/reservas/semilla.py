"""Negocio de prueba «Consultorio Demo»: inventado, para probar el puente sin datos de nadie.

Se carga con:  cd api && python -m app.reservas.semilla
"""

from ..db import sesion
from .modelos import Negocio, Recurso, Regla, Servicio

# Ids fijos y fáciles de escribir a mano en el inspector de MCP o en el navegador.
NEGOCIO_ID = "consultorio-demo"
PROFESIONALES = (("demo-dra-ana", "Dra. Ana Demo"), ("demo-dr-luis", "Dr. Luis Demo"))
# (id, nombre, duración en minutos, seña en pesos). Sin precio: el pedido no lo da y los precios no se inventan.
SERVICIOS = (
    ("demo-consulta", "Consulta", 30, 5000),
    ("demo-limpieza", "Limpieza", 45, 0),
    ("demo-blanqueamiento", "Blanqueamiento", 60, 0),
)
# (días, desde, hasta) en minutos desde la medianoche: lunes a viernes de 9 a 18 y sábados de 9 a 13.
HORARIO = ((range(0, 5), 9 * 60, 18 * 60), ([5], 9 * 60, 13 * 60))


def sembrar(s) -> Negocio:
    """Crea el Consultorio Demo si no existe y lo devuelve. Correrla dos veces no duplica nada."""
    negocio = s.get(Negocio, NEGOCIO_ID)
    if negocio is not None:
        return negocio
    negocio = Negocio(id=NEGOCIO_ID, nombre="Consultorio Demo", rubro="odontologia", zona="CABA", grilla_minutos=30,
                      demo=True)
    s.add(negocio)
    s.flush()
    for orden, (recurso_id, nombre) in enumerate(PROFESIONALES, start=1):
        s.add(Recurso(id=recurso_id, negocio_id=negocio.id, tipo="profesional", nombre=nombre, orden=orden))
    for orden, (servicio_id, nombre, duracion, sena) in enumerate(SERVICIOS, start=1):
        s.add(Servicio(id=servicio_id, negocio_id=negocio.id, nombre=nombre, duracion_minutos=duracion, sena=sena,
                       orden=orden))
    s.flush()
    for recurso_id, _ in PROFESIONALES:
        for dias, desde, hasta in HORARIO:
            for dia in dias:
                s.add(Regla(recurso_id=recurso_id, dia=dia, desde=desde, hasta=hasta))
    s.flush()
    return negocio


if __name__ == "__main__":
    with sesion() as s:
        negocio = sembrar(s)
        s.commit()
    print(f"Listo: «{negocio.nombre}» (negocio de demostración, datos inventados).")
    print(f"  negocio_id:  {NEGOCIO_ID}")
    print("  servicio_id: " + " | ".join(servicio_id for servicio_id, *_ in SERVICIOS))
    print("Con la API andando (uvicorn app.main:app --port 8000), los horarios se ven en:")
    print(f"  http://localhost:8000/api/reservas/negocios/{NEGOCIO_ID}/horarios?servicio_id={SERVICIOS[0][0]}")
