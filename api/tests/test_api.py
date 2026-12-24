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


def test_evolucion_de_un_local(cliente):
    datos = {"local": "Verde Bistró", "zona": "Palermo", "rubro": "gastronomia"}
    primero = cliente.post("/api/diagnosticos", json=datos).json()["id"]
    d1 = cliente.get(f"/api/diagnosticos/{primero}").json()
    assert d1["local_id"]
    assert len(d1["evolucion"]) == 1

    # El mismo local escrito distinto es el mismo local.
    segundo = cliente.post("/api/diagnosticos", json={**datos, "local": "verde bistro"}).json()["id"]
    d2 = cliente.get(f"/api/diagnosticos/{segundo}").json()
    assert d2["local_id"] == d1["local_id"]

    tercero = cliente.post(f"/api/locales/{d1['local_id']}/diagnosticos", json={}).json()["id"]
    d3 = cliente.get(f"/api/diagnosticos/{tercero}").json()
    assert [e["id"] for e in d3["evolucion"]] == [primero, segundo, tercero]
    assert d3["oferta"]["promo"]

    locales = cliente.get("/api/locales").json()
    assert locales[0]["mediciones"] == 3


def test_clave_del_panel(cliente, monkeypatch):
    diag = cliente.post("/api/diagnosticos", json={"local": "Tienda Alma", "zona": "Palermo", "rubro": "ropa"}).json()
    monkeypatch.setenv("ADMIN_CLAVE", "secreta")
    assert cliente.get("/api/diagnosticos").status_code == 401
    assert cliente.get("/api/diagnosticos", headers={"X-Clave": "otra"}).status_code == 401
    assert cliente.get("/api/diagnosticos", headers={"X-Clave": "secreta"}).status_code == 200
    # El informe sigue siendo público por su link.
    assert cliente.get(f"/api/diagnosticos/{diag['id']}").status_code == 200
    assert cliente.get("/api/salud").json()["pide_clave"] is True


def test_gestion_del_cliente(cliente):
    diag = cliente.post("/api/diagnosticos", json={
        "local": "Estudio Díaz", "zona": "el centro de La Plata", "rubro": "abogados",
        "direccion": "calle 48 nº 726", "horario": "de lunes a viernes de 9 a 18"}).json()
    local_id = cliente.get(f"/api/diagnosticos/{diag['id']}").json()["local_id"]

    g = cliente.get(f"/api/locales/{local_id}/gestion?mes=2026-12").json()
    assert len(g["items"]) == 9
    assert g["hechas"] == 0 and g["ultimo"]["id"] == diag["id"] and g["contenido"] is None

    g = cliente.put(f"/api/locales/{local_id}/gestion/2026-12/ficha_fotos", json={"hecha": True}).json()
    assert g["hechas"] == 1
    assert next(i for i in g["items"] if i["clave"] == "ficha_fotos")["fecha"]
    assert cliente.get(f"/api/locales/{local_id}/gestion?mes=2027-01").json()["hechas"] == 0, "cada mes arranca de cero"
    assert cliente.put(f"/api/locales/{local_id}/gestion/2026-12/inventada", json={"hecha": True}).status_code == 404

    c = cliente.post(f"/api/locales/{local_id}/gestion/contenidos").json()
    assert c["origen"] == "demo" and len(c["faqs"]) == 5 and len(c["resenas"]) == 3
    assert "estudio jurídico" in c["descripcion"] and "calle 48 nº 726" in c["descripcion"]
    assert cliente.get(f"/api/locales/{local_id}/gestion").json()["contenido"]["id"] == c["id"]


def test_rubros_de_salud_y_estetica(cliente):
    rubros = {r["id"]: r for r in cliente.get("/api/rubros").json()}
    assert {"odontologia", "estetica"} <= set(rubros)
    assert rubros["odontologia"]["nombre"] == "Odontología" and len(rubros["odontologia"]["consultas"]) == 12
    for rubro, local in (("odontologia", "Consultorio Sonríe"), ("estetica", "Estética Lumière")):
        diag = cliente.post("/api/diagnosticos", json={"local": local, "zona": "City Bell", "rubro": rubro}).json()
        d = cliente.get(f"/api/diagnosticos/{diag['id']}").json()
        assert d["estado"] == "listo" and d["resumen"]["competidores"]
        assert "City Bell" in d["respuestas"][0]["consulta"]
        c = cliente.post(f"/api/locales/{d['local_id']}/gestion/contenidos").json()
        assert len(c["faqs"]) == 5
        singular = {"odontologia": "consultorio odontológico", "estetica": "centro de estética"}[rubro]
        assert singular in c["descripcion"]


def test_rubro_suplementos(cliente):
    from app import gestion
    from app.consultas import RUBROS, consultas_para
    from app.motores import demo
    from app.recomendaciones import accion_resenas

    # Todos los rubros tienen sus 10 consultas con la zona y sus textos propios: ninguno cae en el genérico.
    for rid, r in RUBROS.items():
        assert len(r["consultas"]) == 10 and all("{zona}" in c for c in r["consultas"]), rid
        assert rid in gestion.SINGULAR and len(gestion.PREGUNTAS[rid]) == 4, rid
        assert rid == "gastronomia" or accion_resenas(rid) != accion_resenas("gastronomia"), rid
        assert len(demo.NEGOCIOS[rid]) >= 8 and demo.FUENTES[rid], rid
    consultas = [c["consulta"] for c in consultas_para("suplementos", "el centro de La Plata", "Suplementos El Galpón")]
    assert "Mejores tiendas de suplementos del centro de La Plata" in consultas
    assert any("creatina" in c for c in consultas) and any("proteína" in c for c in consultas)

    rubros = {r["id"]: r for r in cliente.get("/api/rubros").json()}
    assert rubros["suplementos"]["nombre"] == "Suplementos" and len(rubros["suplementos"]["consultas"]) == 12
    diag = cliente.post("/api/diagnosticos", json={
        "local": "Suplementos El Galpón", "zona": "Tolosa", "rubro": "suplementos"}).json()
    d = cliente.get(f"/api/diagnosticos/{diag['id']}").json()
    assert d["estado"] == "listo" and d["rubro_nombre"] == "Suplementos" and d["resumen"]["competidores"]
    assert "Tolosa" in d["respuestas"][0]["consulta"]
    assert "ideal para ir en grupo" not in " ".join(r["texto"] for r in d["respuestas"])
    assert accion_resenas("suplementos")[1].endswith("«productos originales» o «buen asesoramiento»).")

    # Los textos de Gestión: una tienda, sin «reserva» ni «consulta», y sin promesas de salud ni de resultados.
    c = cliente.post(f"/api/locales/{d['local_id']}/gestion/contenidos").json()
    assert "una tienda de suplementos deportivos en Tolosa" in c["descripcion"]
    assert "sin prometer resultados físicos ni de salud" in c["descripcion"] and "se reserva" not in c["descripcion"]
    assert [f["pregunta"] for f in c["faqs"]][1:] == gestion.PREGUNTAS["suplementos"]
    info = {"nombre": "Suplementos El Galpón", "rubro": "suplementos", "rubro_nombre": "Suplementos", "zona": "Tolosa"}
    pedido = gestion._pedido(info, {}, consultas)
    assert "no prometas resultados físicos ni de salud" in pedido and "no recomiendes dosis" in pedido
    assert "resultados físicos" not in gestion._pedido({**info, "rubro": "ropa", "rubro_nombre": "Ropa"}, {}, consultas)


def test_planes_sin_permanencia(cliente, monkeypatch):
    # Los planes son mes a mes: aunque quede cargada la variable vieja, la oferta no trae permanencia.
    monkeypatch.setenv("PERMANENCIA_GESTION", "3")
    diag = cliente.post("/api/diagnosticos", json={"local": "Verde Bistró", "zona": "Palermo", "rubro": "gastronomia"})
    d = cliente.get(f"/api/diagnosticos/{diag.json()['id']}").json()
    assert "permanencia_gestion" not in d["oferta"]
    assert "plan mensual" in d["oferta"]["promo"]


def test_un_informe_viejo_se_abre_igual(cliente):
    """Un diagnóstico guardado antes de mejorar la lectura: el informe muestra lo que se guardó, sin releer nada."""
    from app.db import Diagnostico, Respuesta, sesion

    resumen = {
        "respuestas": 2, "apariciones": 1, "visibilidad": 30, "posicion": 20, "exactitud": 10, "puntaje": 60,
        "nivel": "amarillo", "competidores": [{"nombre": "Por qué ir", "veces": 2}, {"nombre": "Bar Tilo", "veces": 1}],
        "fuentes": [], "acciones": ["Completar la ficha de Google."], "whatsapp": "Hola, aparecés en 1 de 2.",
        "errores": 0,
    }
    texto = "1. **Café del Bosque**\n- **Por qué ir:** el patio.\n2. **Bar Tilo**\n- **Por qué ir:** los tragos."
    with sesion() as s:
        d = Diagnostico(local="Café del Bosque", zona="el centro de La Plata", rubro="gastronomia",
                        motores=["chatgpt"], estado="listo", progreso=2, total=2, datos="un_error",
                        datos_origen="auto", puntaje=60, nivel="amarillo", resumen=resumen)
        s.add(d)
        s.flush()
        diag_id = d.id
        # Así lo guardaba la lectura vieja: con «Por qué ir» entre los negocios y el nombre negado como aparición.
        s.add(Respuesta(diagnostico_id=diag_id, orden=0, numero=1, tipo="base", consulta="¿Dónde tomo un café?",
                        motor="chatgpt", texto=texto, negocios=["Café del Bosque", "Por qué ir", "Bar Tilo"],
                        aparece=True, posicion=1))
        s.add(Respuesta(diagnostico_id=diag_id, orden=1, numero=2, tipo="base", consulta="¿Y para merendar?",
                        motor="chatgpt", texto="No te recomiendo Café del Bosque.", negocios=[],
                        aparece=False, posicion=None))
        s.commit()

    d = cliente.get(f"/api/diagnosticos/{diag_id}").json()
    assert d["estado"] == "listo"
    assert d["puntaje"] == 60 and d["nivel"] == "amarillo"
    assert d["resumen"] == resumen
    assert [(r["aparece"], r["posicion"]) for r in d["respuestas"]] == [(True, 1), (False, None)]

    # Marcar los datos a mano recalcula el puntaje con lo guardado de cada respuesta: no vuelve a leer los textos.
    d = cliente.patch(f"/api/diagnosticos/{diag_id}/datos", json={"datos": "correctos"}).json()
    assert d["resumen"]["apariciones"] == 1 and d["resumen"]["respuestas"] == 2
    assert d["resumen"]["visibilidad"] == 30 and d["resumen"]["posicion"] == 20 and d["resumen"]["exactitud"] == 20
    assert d["puntaje"] == 70
    assert [(r["aparece"], r["posicion"]) for r in d["respuestas"]] == [(True, 1), (False, None)]
