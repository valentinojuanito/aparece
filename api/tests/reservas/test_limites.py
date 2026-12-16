"""Límites en memoria: la IP de cada pedido (también detrás de Render y Cloudflare) y los pedidos por minuto."""

import pytest

from app.reservas import limites
from app.reservas.limites import PorMinuto, ip_del_pedido

BORDE = "104.16.0.10"  # una IP del borde de Cloudflare
RENDER_ADENTRO = "10.0.0.5"


def pedido(conexion="10.1.2.3", xff=None):
    cabeceras = [(b"host", b"localhost")]
    for valor in [xff] if isinstance(xff, str) else (xff or []):
        cabeceras.append((b"x-forwarded-for", valor.encode()))
    return {"type": "http", "client": (conexion, 50000) if conexion else None, "headers": cabeceras}


@pytest.fixture()
def en_render(monkeypatch):
    monkeypatch.setenv("RENDER", "true")


@pytest.fixture()
def fuera_de_render(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)


def test_fuera_de_render_cuenta_la_conexion_y_no_mira_x_forwarded_for(fuera_de_render):
    assert ip_del_pedido(pedido("200.1.1.1", xff="9.9.9.9")) == "200.1.1.1"
    assert ip_del_pedido(pedido("10.0.0.1", xff="9.9.9.9")) == "10.0.0.1"


@pytest.mark.parametrize("xff, esperada", [
    (f"200.10.10.10, {BORDE}, {RENDER_ADENTRO}", "200.10.10.10"),  # lo de siempre: cliente, Cloudflare, Render
    (f"1.1.1.1, 2.2.2.2, 200.10.10.10, {BORDE}, {RENDER_ADENTRO}", "200.10.10.10"),  # lo de la izquierda lo inventa
    (f"cualquier cosa, 200.10.10.10, {BORDE}", "200.10.10.10"),  # el cliente y no se usa
    (f"200.10.10.10, {BORDE}, 10.0.0.9, 127.0.0.1", "200.10.10.10"),  # varios saltos internos
    (["200.10.10.10", f"{BORDE}, {RENDER_ADENTRO}"], "200.10.10.10"),  # la cabecera repetida es una sola lista
    ("200.10.10.10:4433, [2606:4700::1]:443", "200.10.10.10"),  # con puertos
    ("::ffff:200.10.10.10, 104.16.0.10", "200.10.10.10"),  # una IPv4 escrita como IPv6
    ("2800:810:1234:5678:aaaa::1, 104.16.0.10", "2800:810:1234:5678::/64"),  # una IPv6 cuenta por su /64
    ("200.30.30.30", "200.30.30.30"),  # sin Cloudflare: la pública más a la derecha
])
def test_en_render_la_ip_sale_de_x_forwarded_for_de_derecha_a_izquierda(en_render, xff, esperada):
    assert ip_del_pedido(pedido(RENDER_ADENTRO, xff=xff)) == esperada


def test_dos_ipv6_de_la_misma_casa_comparten_balde(en_render):
    una = ip_del_pedido(pedido(xff=f"2800:810:1234:5678::1, {BORDE}"))
    otra = ip_del_pedido(pedido(xff=f"2800:810:1234:5678:ffff::2, {BORDE}"))
    assert una == otra


@pytest.mark.parametrize("xff", [None, "", "basura", "no-es-ip, tampoco", f"{RENDER_ADENTRO}, 10.9.9.9"])
def test_en_render_sin_una_cadena_util_queda_la_conexion(en_render, xff):
    assert ip_del_pedido(pedido("10.1.2.3", xff=xff)) == "10.1.2.3"


def test_en_render_una_conexion_publica_no_mira_x_forwarded_for(en_render):
    """Si alguien llega directo (sin pasar por el proxy de Render), lo que escriba en X-Forwarded-For no cuenta."""
    assert ip_del_pedido(pedido("200.50.50.50", xff=f"9.9.9.9, {BORDE}")) == "200.50.50.50"


def test_lo_que_no_es_ip_no_se_usa_como_clave(fuera_de_render):
    assert ip_del_pedido(pedido("testclient")) == "sin-ip:testclient"
    assert ip_del_pedido(pedido(None)) == "sin-ip:"
    assert len(ip_del_pedido(pedido("x" * 500))) <= 60


def test_30_por_minuto_y_la_ventana_se_corre_sola():
    reloj = [1000.0]
    balde = PorMinuto(30, reloj=lambda: reloj[0])
    assert [balde.pasar("a") for _ in range(30)] == [0.0] * 30
    assert balde.pasar("a") == pytest.approx(60)  # el 31 espera a que salga el primero
    assert balde.pasar("b") == 0.0  # otra IP, otro balde
    reloj[0] += 30
    assert balde.pasar("a") == pytest.approx(30)  # lo rechazado no se anota
    reloj[0] += 30
    assert balde.pasar("a") == 0.0


def test_inventar_ips_no_llena_la_memoria():
    balde = PorMinuto(1, tope_claves=100)
    for n in range(1000):
        balde.pasar(f"ip-{n}")
    assert len(balde._ventanas) == 100


def test_cada_arranque_empieza_con_los_baldes_vacios(monkeypatch):
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "1")
    monkeypatch.setattr(limites, "_actuales", None)  # al terminar, vuelven los de antes
    limites.arrancar()
    assert limites.actuales().mcp.pasar("a") == 0.0 and limites.actuales().mcp.pasar("a") > 0
    assert limites.actuales().rest.pasar("a") == 0.0  # el de la web es otro balde
    limites.arrancar()
    assert limites.actuales().mcp.pasar("a") == 0.0


def test_intentos_fallidos_vencen_y_tienen_tope():
    reloj = [0.0]
    intentos = limites.IntentosFallidos(maximo=2, segundos=60, reloj=lambda: reloj[0], tope_claves=10)
    intentos.fallo("r1", "200.1.1.1")
    assert not intentos.bloqueada("r1", "200.1.1.1")
    intentos.fallo("r1", "200.1.1.1")
    assert intentos.bloqueada("r1", "200.1.1.1") and not intentos.bloqueada("r2", "200.1.1.1")
    reloj[0] = 61
    assert not intentos.bloqueada("r1", "200.1.1.1")
    for n in range(50):
        intentos.fallo(f"otra-{n}", f"200.1.1.{n}")
    assert len(intentos._por_quien) == 10 and len(intentos._por_reserva) == 10


def test_los_intentos_fallidos_cierran_la_reserva_solo_para_quien_falla():
    """Quien tiene un código que circuló y prueba teléfonos se cierra a sí mismo: la dueña, desde otra conexión, entra.

    Contra muchos que prueban a la vez desde conexiones distintas, hay un tope más alto por reserva.
    """
    reloj = [0.0]
    intentos = limites.IntentosFallidos(maximo=5, maximo_por_reserva=12, segundos=3600, reloj=lambda: reloj[0])
    for _ in range(5):
        intentos.fallo("r1", "atacante")
    assert intentos.bloqueada("r1", "atacante")
    assert not intentos.bloqueada("r1", "duena")

    # Un intento por minuto durante horas, desde la misma conexión, no cierra la reserva para la dueña.
    for minuto in range(1, 360):
        reloj[0] = minuto * 60.0
        if not intentos.bloqueada("r1", "atacante"):
            intentos.fallo("r1", "atacante")
        assert not intentos.bloqueada("r1", "duena")

    # Muchas conexiones distintas sí la cierran para todos, por una hora.
    for n in range(12):
        intentos.fallo("r2", f"200.1.1.{n}")
    assert intentos.bloqueada("r2", "duena") and not intentos.bloqueada("r1", "duena")
    reloj[0] += 3601
    assert not intentos.bloqueada("r2", "duena")
