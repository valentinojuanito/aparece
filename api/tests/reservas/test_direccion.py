"""La dirección pública sale de una sola variable, RESERVAS_WEB_URL (direccion.py): cambiarla mueve los mails, la agenda,
la vuelta y los avisos de Mercado Pago, CORS y el MCP, y volverla atrás los devuelve. Mientras siga la de onrender.com, nada
cambia."""

import re
from pathlib import Path

import pytest

from app.reservas import direccion, mensajes
from app.reservas.ajustes import ajustes, ajustes_mp
from app.reservas.pagos import mercadopago

VIEJA = "https://aparece-reservas-web.onrender.com"
NUEVA = "https://reservas.aparece.com.ar"
API_VIEJA = "https://aparece-reservas-api.onrender.com"
API_NUEVA = "https://api.reservas.aparece.com.ar"
RAIZ = Path(__file__).resolve().parents[3]


@pytest.fixture()
def en_render(monkeypatch):
    """Las variables como están hoy en Render."""
    monkeypatch.setenv("RESERVAS_WEB_URL", VIEJA)
    monkeypatch.setenv("MP_RESERVAS_REDIRECT_URI", API_VIEJA + direccion.VUELTA_MP)
    monkeypatch.setenv("RESERVAS_MCP_HOSTS", "aparece-reservas-api.onrender.com")


def _todas() -> dict:
    return {
        "turno": mensajes.link_del_turno("res1", "c" * 32),
        "vuelta del pago": mercadopago.vuelta_de_la_web("res1"),
        "oauth": ajustes_mp().redirect_uri,
        "avisos": ajustes_mp().avisos_url,
        "mcp": ajustes().mcp_hosts,
        "cors": direccion.origenes_cors([VIEJA]),
    }


def test_con_la_de_onrender_todo_sigue_como_hoy(en_render):
    assert _todas() == {
        "turno": f"{VIEJA}/turnos/#r=res1&c={'c' * 32}",
        "vuelta del pago": f"{VIEJA}/turnos/?r=res1",
        "oauth": f"{API_VIEJA}/api/reservas/mp/oauth/vuelta",
        "avisos": f"{API_VIEJA}/api/reservas/mp/avisos",
        "mcp": ["aparece-reservas-api.onrender.com"],
        "cors": [VIEJA],
    }


def test_cambiar_una_sola_variable_mueve_todo_y_volverla_atras_lo_devuelve(en_render, monkeypatch):
    antes = _todas()
    monkeypatch.setenv("RESERVAS_WEB_URL", NUEVA + "/")
    assert _todas() == {
        "turno": f"{NUEVA}/turnos/#r=res1&c={'c' * 32}",
        "vuelta del pago": f"{NUEVA}/turnos/?r=res1",
        "oauth": f"{API_NUEVA}/api/reservas/mp/oauth/vuelta",
        "avisos": f"{API_NUEVA}/api/reservas/mp/avisos",
        # Las viejas siguen valiendo: el conector ya cargado en Claude y la web de antes, mientras redirige.
        "mcp": ["aparece-reservas-api.onrender.com", "api.reservas.aparece.com.ar"],
        "cors": [VIEJA, NUEVA],
    }
    monkeypatch.setenv("RESERVAS_WEB_URL", VIEJA)
    assert _todas() == antes


def test_un_dominio_propio_en_la_vuelta_de_mercado_pago_manda(en_render, monkeypatch):
    monkeypatch.setenv("RESERVAS_WEB_URL", NUEVA)
    monkeypatch.setenv("MP_RESERVAS_REDIRECT_URI", "https://pagos.ejemplo.com.ar" + direccion.VUELTA_MP)
    assert ajustes_mp().avisos_url == "https://pagos.ejemplo.com.ar/api/reservas/mp/avisos"


@pytest.mark.parametrize("web", ["", VIEJA, "http://localhost:3000", "http://reservas.aparece.com.ar", "https://localhost",
                                 "no es una dirección", "https://[", "https://reservas.aparece.com.ar:puerto"])
def test_con_una_direccion_que_no_es_propia_no_se_deduce_nada(en_render, monkeypatch, web):
    monkeypatch.setenv("RESERVAS_WEB_URL", web)
    assert ajustes_mp().avisos_url == f"{API_VIEJA}/api/reservas/mp/avisos"
    assert ajustes().mcp_hosts == ["aparece-reservas-api.onrender.com"]


@pytest.mark.parametrize(("url", "es"), [
    ("https://aparece.com.ar", True), (NUEVA, True), ("https://RESERVAS.aparece.com.ar", True),
    ("https://noaparece.com.ar", False), ("https://aparece.com.ar.otro.com", False), ("http://aparece.com.ar", False),
    (VIEJA, False), ("https://reservas.ejemplo.com.ar", False), ("", False), (None, False)])
def test_que_direcciones_son_de_aparece(url, es):
    assert direccion.es_de_aparece(url) is es


def test_cors_suma_la_direccion_publica_sin_repetir_ni_llevar_la_ruta(monkeypatch):
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://aparece.com.ar/puente")
    assert direccion.origenes_cors([]) == ["https://aparece.com.ar"]
    assert direccion.origenes_cors(["https://aparece.com.ar"]) == ["https://aparece.com.ar"]
    monkeypatch.delenv("RESERVAS_WEB_URL")
    assert direccion.origenes_cors(["http://localhost:3000"]) == ["http://localhost:3000"]


def test_la_app_arma_cors_con_la_direccion_publica():
    """Se lee al arrancar: acá se mira que main.py lo pida así."""
    main = (RAIZ / "api" / "app" / "main.py").read_text(encoding="utf-8")
    assert "allow_origins=reservas.origenes_cors(config().cors_origins)" in main


def test_ningun_archivo_arma_una_direccion_por_su_cuenta():
    """Las direcciones públicas están solo en la variable: en el código no hay ninguna escrita, y la web no lee otra."""
    codigo = [*(RAIZ / "api" / "app" / "reservas").rglob("*.py")]
    pantallas = [a for carpeta in ("reservar", "turnos", "admin/reservas")
                 for a in (RAIZ / "web" / "app" / carpeta).rglob("*.ts*")]
    assert codigo
    for archivo in [*codigo, *pantallas]:
        texto = archivo.read_text(encoding="utf-8")
        assert "NEXT_PUBLIC_RESERVAS_WEB_PUBLICA" not in texto, archivo
        assert not re.search(r"https://[a-z-]+\.onrender\.com", texto), archivo
        # RESERVAS_WEB_URL se lee en un solo lugar de cada lado.
        assert not re.search(r"(getenv|_texto)\(.RESERVAS_WEB_URL", texto), archivo
        if "process.env.RESERVAS_WEB_URL" in texto:
            assert archivo.name == "direccion.ts", archivo


@pytest.mark.skipif(not (RAIZ / "web" / "app" / "turnos").exists(), reason="sin la carpeta web")
def test_las_pantallas_del_puente_pasan_de_la_direccion_vieja_a_la_nueva():
    """El recorrido en un navegador está en web/scripts/probar-reservas.mjs («mudanza»)."""
    for carpeta in ("reservar", "turnos", "admin/reservas"):
        assert "<Mudanza />" in (RAIZ / "web" / "app" / carpeta / "layout.tsx").read_text(encoding="utf-8")
    # La web y la API leen la misma variable.
    assert "RESERVAS_WEB_URL: process.env.RESERVAS_WEB_URL" in (RAIZ / "web" / "next.config.ts").read_text(encoding="utf-8")
