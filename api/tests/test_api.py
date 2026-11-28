"""Recorrido completo en modo demo, sin claves de API."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def cliente(tmp_path, monkeypatch):
    for clave in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(clave, "")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    from app import db
    from app.main import app

    db.iniciar(f"sqlite:///{tmp_path / 'test.db'}")
    with TestClient(app) as c:
        yield c


def test_salud_en_modo_demo(cliente):
    r = cliente.get("/api/salud").json()
    assert r["modo"] == "demo"


def test_diagnostico_completo(cliente):
    r = cliente.post("/api/diagnosticos", json={
        "local": "Café del Bosque", "zona": "el centro de La Plata", "rubro": "gastronomia",
        "direccion": "calle 12 nº 1234", "horario": "de martes a domingo de 8 a 20",
    })
    assert r.status_code == 201
    diag_id = r.json()["id"]

    d = cliente.get(f"/api/diagnosticos/{diag_id}").json()
    assert d["estado"] == "listo"
    assert d["total"] == 12 * 3
    assert len(d["respuestas"]) == 36
    resumen = d["resumen"]
    assert resumen["respuestas"] == 30
    assert 0 <= d["puntaje"] <= 100
    assert d["nivel"] in ("rojo", "amarillo", "verde")
    assert len(resumen["acciones"]) == 3
    assert "aparecés en" in resumen["whatsapp"]
    assert resumen["competidores"], "tiene que haber competidores en las respuestas simuladas"

    # Marcar los datos a mano recalcula el puntaje.
    r = cliente.patch(f"/api/diagnosticos/{diag_id}/datos", json={"datos": "varios_errores"})
    assert r.status_code == 200
    assert r.json()["datos_origen"] == "manual"
    assert r.json()["resumen"]["exactitud"] == 0


def test_rubro_invalido(cliente):
    r = cliente.post("/api/diagnosticos", json={"local": "X Y", "zona": "Palermo", "rubro": "autos"})
    assert r.status_code == 422


def test_motor_sin_clave(cliente):
    r = cliente.post("/api/diagnosticos", json={
        "local": "Tienda Alma", "zona": "Palermo", "rubro": "ropa", "motores": ["chatgpt"],
    })
    assert r.status_code == 422
