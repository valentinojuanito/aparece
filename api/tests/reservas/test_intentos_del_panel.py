"""El límite de claves equivocadas (app/intentos.py) en las rutas del puente que abren con la clave del panel."""

import inspect

import pytest

from app import ip_cliente
from app.intentos import MAXIMO
from app.reservas import limites
from app.reservas.rutas import admin_router

from .test_agenda import CLAVE, demo  # noqa: F401 (fixture)

DEMO = "consultorio-demo"


@pytest.fixture()
def api(demo, monkeypatch):
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    monkeypatch.setenv("RENDER", "true")

    def pedir(ruta, clave=None, ip="200.10.10.10", metodo="GET"):
        cabeceras = {"CF-Connecting-IP": ip} | ({"X-Clave": clave} if clave else {})
        return demo.request(metodo, ruta, headers=cabeceras)

    return pedir


def test_el_panel_la_agenda_y_el_panel_de_siempre_comparten_la_cuenta(api):
    rutas = ["/api/reservas/admin/negocios", f"/api/reservas/negocios/{DEMO}/agenda",
             f"/api/reservas/negocios/{DEMO}/agenda/horarios", "/api/acceso"]
    for n in range(MAXIMO):
        assert api(rutas[n % len(rutas)], f"mala-{n}").status_code == 401
    for ruta in rutas:
        r = api(ruta, CLAVE)
        assert r.status_code == 429 and r.json()["detail"].startswith("Hubo demasiados intentos"), ruta
        assert int(r.headers["Retry-After"]) > 0


def test_frenada_una_conexion_las_demas_entran(api):
    for n in range(MAXIMO + 3):
        api("/api/reservas/admin/negocios", f"mala-{n}", "190.1.1.1")
    assert api("/api/reservas/admin/negocios", CLAVE, "190.1.1.1").status_code == 429
    assert api("/api/reservas/admin/negocios", CLAVE, "200.10.10.10").status_code == 200


def test_frenada_el_demo_se_sigue_viendo_sin_clave_y_se_puede_buscar(api):
    for n in range(MAXIMO):
        api("/api/reservas/admin/negocios", f"mala-{n}")
    assert api(f"/api/reservas/negocios/{DEMO}/agenda").status_code == 200
    assert api("/api/reservas/negocios?texto=demo").status_code == 200


def test_la_clave_correcta_no_gasta_intentos(api):
    for _ in range(MAXIMO + 5):
        assert api("/api/reservas/admin/negocios", CLAVE).status_code == 200


def test_todas_las_rutas_del_panel_pasan_por_el_control(api):
    """Con la conexión frenada, ninguna contesta otra cosa que 429 (el límite de pedidos también da 429: se mira el
    texto)."""
    for n in range(MAXIMO):
        api("/api/acceso", f"mala-{n}")
    for ruta in admin_router.routes[:20]:
        camino = ruta.path.replace("{", "").replace("}", "")
        r = api(camino, CLAVE, metodo=next(iter(ruta.methods)))
        assert r.status_code == 429 and "clave equivocada" in r.json()["detail"], ruta.path


def test_la_conexion_se_reconoce_igual_adentro_y_afuera_del_modulo():
    """El módulo no importa nada de afuera (regla 6), así que este código está dos veces. Si cambia uno, cambia el otro."""
    for nombre in ("_ip", "_es_interna", "_es_de_cloudflare", "_clave", "red_de", "en_render",
                   "_la_que_anoto_cloudflare", "ip_del_pedido"):
        assert inspect.getsource(getattr(ip_cliente, nombre)) == inspect.getsource(getattr(limites, nombre)), nombre
    for nombre in ("_CLOUDFLARE", "_INTERNAS", "VECES_POR_RED", "_PREFIJO_DE_RED"):
        assert getattr(ip_cliente, nombre) == getattr(limites, nombre), nombre
