"""GET /api/reservas/negocios/{id}/horarios: el mismo motor y la misma respuesta que la tool MCP."""

import pytest

from app.db import sesion
from app.reservas import disponibilidad, semilla
from app.reservas.disponibilidad import consultar_horarios

from .ayudas import MARTES, bsas

AHORA = bsas(MARTES, "10:00")
URL = "/api/reservas/negocios/consultorio-demo/horarios"


@pytest.fixture()
def demo(cliente, monkeypatch):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    return cliente


def test_horarios_del_consultorio_demo(demo):
    respuesta = demo.get(URL, params={"servicio_id": "demo-consulta", "desde": "2026-12-16", "hasta": "2026-12-16"})

    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["negocio"] == {"id": "consultorio-demo", "nombre": "Consultorio Demo", "demo": True}
    assert datos["servicio"]["sena"] == 5000 and datos["servicio"]["precio"] is None
    assert len(datos["horarios"]) == 36
    assert datos["horarios"][0]["inicio"] == "2026-12-16T09:00:00-03:00"
    assert datos["horarios"][0]["recurso"] == {"id": "demo-dra-ana", "nombre": "Dra. Ana Demo"}
    # Es exactamente lo mismo que devuelve la tool MCP.
    esperado = consultar_horarios("consultorio-demo", "demo-consulta", "2026-12-16", "2026-12-16")
    assert datos == esperado.model_dump(mode="json")


def test_sin_fechas_muestra_desde_hoy(demo):
    datos = demo.get(URL, params={"servicio_id": "demo-limpieza"}).json()
    assert datos["desde"] == "2026-12-15" and datos["horarios"][0]["inicio"] == "2026-12-15T11:00:00-03:00"
    assert datos["horarios"][0]["fin"] == "2026-12-15T11:45:00-03:00"


@pytest.mark.parametrize("url, parametros, estado, detalle", [
    ("/api/reservas/negocios/no-existe/horarios", {"servicio_id": "demo-consulta"}, 404, "No existe ese negocio."),
    (URL, {"servicio_id": "no-existe"}, 404, "Ese negocio no tiene ese servicio."),
    (URL, {"servicio_id": "demo-consulta", "desde": "16-12-2026"}, 422,
     "«desde» tiene que ser una fecha AAAA-MM-DD, por ejemplo 2026-12-16."),
    (URL, {"servicio_id": "demo-consulta", "desde": "2026-12-20", "hasta": "2026-12-16"}, 422,
     "«hasta» no puede ser anterior a «desde»."),
])
def test_errores(demo, url, parametros, estado, detalle):
    respuesta = demo.get(url, params=parametros)
    assert respuesta.status_code == estado and respuesta.json()["detail"] == detalle


def test_falta_el_servicio(demo):
    assert demo.get(URL).status_code == 422
