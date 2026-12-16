"""Puntos C y D del día 4, del lado de la API: lo que necesita la página /reservar.

- ver_servicios trae los datos públicos del negocio (rubro, zona, dirección y teléfono): la página los muestra y con
  ellos arma su JSON-LD. Lo que no cargó el negocio va null: nada inventado.
- Una seña reservada desde la web vuelve a /turnos/?r=<reserva> (back_urls), solo con RESERVAS_WEB_URL en https y un
  host público. Si Mercado Pago rechaza esa vuelta, la preferencia se crea igual, sin ella.
- La página /turnos nunca confirma por lo que dice la dirección: consulta a la API (test de la web, en web/scripts).
- CORS: el navegador solo deja llamar a la API desde los orígenes de CORS_ORIGINS.

Mercado Pago está simulado (mp_falso.py). La guardia de la regla 1 de test_mp_sena.py corre también acá.
"""

import pytest

from app.config import config
from app.db import sesion
from app.reservas import catalogo, mp_api, pagos_mp
from app.reservas.modelos import Negocio

from .ayudas import AHORA
from .mp_falso import MercadoPagoFalso
from .test_mp_sena import TEL, c, hid, preferencias  # noqa: F401  (c es la fixture, con la guardia de la regla 1)


def reservar(c, canal="web", hora="9:00"):
    return pagos_mp.reservar(hid(c, hora), "Ana Pérez", TEL, canal=canal, ahora=AHORA)


def cuerpo_de_la_preferencia(c) -> dict:
    return MercadoPagoFalso.cuerpo(preferencias(c)[-1])


# --- Los datos del negocio para la página ---


def test_ver_servicios_trae_los_datos_publicos_del_negocio_y_nada_inventado(c):
    ficha = catalogo.ver_servicios(c.negocio).negocio
    assert ficha.model_dump() == {"id": c.negocio, "nombre": "Consultorio Sonrisas", "demo": False,
                                  "rubro": "odontologia", "zona": "CABA", "direccion": None, "telefono": None}
    with sesion() as s:
        negocio = s.get(Negocio, c.negocio)
        negocio.direccion, negocio.telefono = "Av. Corrientes 1234\n<b>piso 2</b>", "11 4444-5555"
        s.commit()
    ficha = catalogo.ver_servicios(c.negocio).negocio
    assert (ficha.direccion, ficha.telefono) == ("Av. Corrientes 1234 bpiso 2/b", "11 4444-5555")  # limpios


# --- La vuelta de Mercado Pago a la web ---


@pytest.mark.parametrize("web, vuelve", [
    ("https://aparece.com.ar", True),
    ("https://reservas.aparece.com.ar/", True),
    ("http://aparece.com.ar", False),  # Mercado Pago descarta las http
    ("https://localhost:3000", False),  # su guía pide no usar localhost
    ("https://127.0.0.1", False),
    ("https://192.168.0.10", False),
    ("http://localhost:3000", False),
    ("", False),
])
def test_la_sena_de_la_web_vuelve_a_la_pantalla_del_turno(c, monkeypatch, web, vuelve):
    monkeypatch.setenv("RESERVAS_WEB_URL", web)
    publica = reservar(c)
    assert publica.link_pago
    cuerpo = cuerpo_de_la_preferencia(c)
    if not vuelve:
        assert "back_urls" not in cuerpo and "auto_return" not in cuerpo
        return
    url = f"{web.rstrip('/')}/turnos/?r={publica.reserva_id}"
    assert cuerpo["back_urls"] == {"success": url, "pending": url, "failure": url}
    assert cuerpo["auto_return"] == "approved"
    # La vuelta lleva solo el número de reserva: ni el código ni datos de la persona.
    assert "Ana" not in url and TEL.replace(" ", "") not in url


def test_lo_que_reserva_un_agente_no_lleva_vuelta(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://aparece.com.ar")
    reservar(c, canal="claude")
    assert "back_urls" not in cuerpo_de_la_preferencia(c)


def test_si_mercado_pago_rechaza_la_vuelta_la_sena_se_cobra_igual(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://aparece.com.ar")
    crear = mp_api.crear_preferencia

    def sin_vuelta(token, cuerpo):
        if "back_urls" in cuerpo:
            raise mp_api.ErrorMercadoPago(400, "invalid_back_urls")
        return crear(token, cuerpo)

    monkeypatch.setattr(mp_api, "crear_preferencia", sin_vuelta)
    publica = reservar(c)
    assert publica.estado == "retenida" and publica.link_pago
    cuerpo = cuerpo_de_la_preferencia(c)
    assert "back_urls" not in cuerpo and cuerpo["marketplace_fee"] == 0


def test_el_mercado_pago_simulado_rechaza_auto_return_sin_https(c, monkeypatch):
    """Como el de verdad: si la vuelta llegara en http, Mercado Pago la descarta y responde 400 por el auto_return. El
    código nunca la manda así, pero si pasara, la reserva toma su link igual (sin vuelta)."""
    monkeypatch.setattr(pagos_mp, "vuelta_de_la_web", lambda reserva_id: f"http://aparece.com.ar/turnos/?r={reserva_id}")
    publica = reservar(c)
    assert publica.link_pago
    pedidos = preferencias(c)
    assert len(pedidos) == 2  # el primero con la vuelta (400) y el segundo sin ella
    assert "back_urls" in MercadoPagoFalso.cuerpo(pedidos[0]) and "back_urls" not in MercadoPagoFalso.cuerpo(pedidos[1])


# --- CORS ---


def test_cors_solo_para_los_origenes_de_la_variable(cliente, monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://aparece.com.ar/, https://reservas.aparece.com.ar")
    assert config().cors_origins == ["https://aparece.com.ar", "https://reservas.aparece.com.ar"]

    # La app ya arrancó con los de siempre (sin la variable: la web en la compu).
    pedido = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
    propia = cliente.options("/api/reservas/reservas", headers={"Origin": "http://localhost:3000", **pedido})
    assert propia.status_code == 200 and propia.headers["access-control-allow-origin"] == "http://localhost:3000"
    ajena = cliente.options("/api/reservas/reservas", headers={"Origin": "https://otro-sitio.com", **pedido})
    assert "access-control-allow-origin" not in ajena.headers
    lectura = cliente.get("/api/reservas/negocios", headers={"Origin": "https://otro-sitio.com"})
    assert "access-control-allow-origin" not in lectura.headers
