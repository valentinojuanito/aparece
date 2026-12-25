"""Límites en memoria: la IP de cada pedido (también detrás de Render y Cloudflare) y los pedidos por minuto."""

import pytest

from app.reservas import limites
from app.reservas.ajustes import ajustes
from app.reservas.limites import PorMinuto, ip_del_pedido

BORDE = "104.16.0.10"  # una IP del borde de Cloudflare
RENDER_ADENTRO = "10.0.0.5"


def pedido(conexion="10.1.2.3", xff=None, cf=None):
    cabeceras = [(b"host", b"localhost")]
    for valor in [xff] if isinstance(xff, str) else (xff or []):
        cabeceras.append((b"x-forwarded-for", valor.encode()))
    for valor in [cf] if isinstance(cf, str) else (cf or []):
        cabeceras.append((b"cf-connecting-ip", valor.encode()))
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


def test_fuera_de_render_tampoco_mira_cf_connecting_ip(fuera_de_render):
    assert ip_del_pedido(pedido("200.1.1.1", cf="9.9.9.9")) == "200.1.1.1"
    assert ip_del_pedido(pedido("10.0.0.1", xff="8.8.8.8", cf="9.9.9.9")) == "10.0.0.1"


@pytest.mark.parametrize("conexion, xff", [
    ("200.10.10.10", "200.10.10.10"),  # sin inventar nada: uvicorn ya puso la IP de X-Forwarded-For en la conexión
    ("1.2.3.4", "1.2.3.4"),  # lo que se vio en el ensayo: el cliente escribe una IP y Render la deja primera
    ("5.6.7.8", f"5.6.7.8, {BORDE}, {RENDER_ADENTRO}"),
    ("abc", "abc"),  # ni siquiera una IP
    ("127.0.0.1", None),
    (RENDER_ADENTRO, f"9.9.9.9, {BORDE}, {RENDER_ADENTRO}"),
])
def test_en_render_vale_la_ip_que_anota_cloudflare_y_no_lo_que_escribe_el_cliente(en_render, conexion, xff):
    assert ip_del_pedido(pedido(conexion, xff=xff, cf="200.10.10.10")) == "200.10.10.10"


def test_en_render_cf_connecting_ip_con_ipv6_cuenta_por_su_64(en_render):
    assert ip_del_pedido(pedido("1.2.3.4", xff="1.2.3.4", cf="2800:810:1234:5678:aaaa::1")) == "2800:810:1234:5678::/64"
    assert ip_del_pedido(pedido("1.2.3.4", cf="::ffff:200.10.10.10")) == "200.10.10.10"


@pytest.mark.parametrize("cf", [
    ["200.10.10.10", "9.9.9.9"],  # repetida: Cloudflare manda una sola
    "basura", "", "200.10.10.10, 9.9.9.9",  # no es una IP
    "10.9.9.9", "127.0.0.1", "100.64.0.1",  # Cloudflare nunca anota una IP interna
])
def test_en_render_una_cf_connecting_ip_rara_no_se_usa(en_render, cf):
    cadena = f"200.20.20.20, {BORDE}, {RENDER_ADENTRO}"
    assert ip_del_pedido(pedido(RENDER_ADENTRO, xff=cadena, cf=cf)) == "200.20.20.20"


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
def test_en_render_sin_cf_connecting_ip_la_ip_sale_de_x_forwarded_for_de_derecha_a_izquierda(en_render, xff, esperada):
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


def test_un_pedido_que_pesa_como_varios_entra_entero_o_no_gasta_nada():
    """La carga de muchas filas pesa como varios pedidos. Si no entra, no se lleva los lugares que quedaban (dejaría
    sin poder cancelar a quien comparte la IP) y la espera que informa es la de la carga entera, no la de un lugar."""
    reloj = [1000.0]
    balde = PorMinuto(30, reloj=lambda: reloj[0])
    assert [balde.pasar("a") for _ in range(27)] == [0.0] * 27
    reloj[0] += 10
    assert balde.pasar("a", 6) == pytest.approx(50)  # faltan 3 lugares: hay que esperar a que salgan 3 de los 27
    assert [balde.pasar("a") for _ in range(3)] == [0.0] * 3  # los 3 que quedaban siguen ahí
    reloj[0] += 50
    assert balde.pasar("a", 6) == 0.0
    assert PorMinuto(4).pasar("b", 100) == 0.0  # nunca pesa más que el límite entero: si no, no entraría jamás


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


def test_mcp_tiene_un_balde_para_leer_y_otro_para_escribir(monkeypatch):
    """Como REST: las tools que solo leen gastan de RESERVAS_MCP_LECTURAS_POR_MINUTO (120) y las que escriben, de
    RESERVAS_MCP_LLAMADAS_POR_MINUTO (30). La clave sigue siendo la IP. Un solo número para leer por los dos canales
    y otro para escribir: cada /turnos que espera un pago consulta 10 veces por minuto, y con 30 lecturas tres
    personas en la misma IP le cerraban /reservar a la cuarta."""
    monkeypatch.delenv("RESERVAS_MCP_LECTURAS_POR_MINUTO", raising=False)
    monkeypatch.delenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", raising=False)
    monkeypatch.setattr(limites, "_actuales", None)  # al terminar, vuelven los de antes
    assert (ajustes().mcp_lecturas_por_minuto, ajustes().mcp_llamadas_por_minuto) == (120, 30)
    limites.arrancar()
    de_fabrica = limites.actuales()
    assert (de_fabrica.mcp_lectura.por_minuto, de_fabrica.mcp.por_minuto) == (120, 30)
    assert (de_fabrica.rest.por_minuto, de_fabrica.lectura.por_minuto) == (30, 120)  # los de la web, lo mismo

    monkeypatch.setenv("RESERVAS_MCP_LECTURAS_POR_MINUTO", "2")
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "1")
    limites.arrancar()
    baldes = limites.actuales()
    assert [baldes.mcp_lectura.pasar("a") > 0 for _ in range(3)] == [False, False, True]
    assert baldes.mcp.pasar("a") == 0.0 and baldes.mcp.pasar("a") > 0  # el de escribir es otro balde
    assert baldes.mcp_lectura.pasar("b") == 0.0  # y cada IP tiene los suyos
    assert (baldes.rest.por_minuto, baldes.lectura.por_minuto) == (1, 2)  # la web sigue a las mismas dos variables
    assert baldes.lectura.pasar("a") == 0.0  # pero en sus propios baldes


@pytest.mark.parametrize("valor, queda", [("", 120), ("no-es-un-numero", 120), ("0", 1), ("-5", 1), ("500", 500),
                                          ("9999999", 100_000)])
def test_las_lecturas_por_minuto_de_mcp_se_validan_como_las_llamadas(monkeypatch, valor, queda):
    monkeypatch.setenv("RESERVAS_MCP_LECTURAS_POR_MINUTO", valor)
    assert ajustes().mcp_lecturas_por_minuto == queda


def test_intentos_fallidos_vencen_y_tienen_tope():
    reloj = [0.0]
    intentos = limites.IntentosFallidos(maximo=2, segundos=60, reloj=lambda: reloj[0], tope_claves=10)
    intentos.fallo("r1")
    assert not intentos.bloqueada("r1")
    intentos.fallo("r1")
    assert intentos.bloqueada("r1") and not intentos.bloqueada("r2")
    reloj[0] = 61
    assert not intentos.bloqueada("r1")
    for n in range(50):
        intentos.fallo(f"otra-{n}")
    assert len(intentos._fallos) == 10


def test_una_reserva_trabada_no_se_olvida_por_el_tope_de_claves():
    """Si el tope sacara a la trabada, alcanzaría con equivocarse en muchas reservas propias para destrabarla."""
    reloj = [0.0]
    intentos = limites.IntentosFallidos(maximo=2, segundos=60, reloj=lambda: reloj[0], tope_claves=10,
                                        tope_trabadas=3)
    intentos.fallo("victima")
    intentos.fallo("victima")
    for n in range(500):
        intentos.fallo(f"basura-{n}")
    assert intentos.bloqueada("victima")
    assert len(intentos._fallos) <= 10
    reloj[0] = 61  # pasada la ventana se destraba sola y vuelve a la fila común
    assert not intentos.bloqueada("victima") and "victima" not in intentos._trabadas
    # Las trabadas también tienen tope (más alto), para que la memoria no crezca sin fin: sale la más vieja.
    for n in range(4):
        intentos.fallo(f"t{n}")
        intentos.fallo(f"t{n}")
    assert list(intentos._trabadas) == ["t1", "t2", "t3"]


def test_el_tope_de_claves_no_le_devuelve_intentos_a_una_reserva_que_va_por_menos_de_5():
    """Con los números de producción: 4 teléfonos equivocados para una reserva ajena, uno en cada una de 20.000
    reservas propias y otro más para la ajena. Si el tope olvidara a la más vieja, ese quinto contaría como el primero
    y quien ataca tendría 4 intentos más por vuelta."""
    reloj = [0.0]
    intentos = limites.IntentosFallidos(reloj=lambda: reloj[0])
    for _ in range(4):
        reloj[0] += 1
        intentos.fallo("victima")
    for n in range(20_000):
        intentos.fallo(f"propia-{n}")
    reloj[0] += 3600
    intentos.fallo("victima")
    assert intentos.bloqueada("victima")
    assert len(intentos._fallos) <= 20_000  # el tope de memoria sigue


def test_la_que_no_entra_en_el_tope_queda_trabada_hasta_que_vencen_sus_fallos():
    """Falla hacia cerrado: la que el tope saca de la fila no se olvida, deja de verse con el teléfono mientras tenga
    fallos sin vencer (la dueña sigue entrando con el código). Después arranca de cero."""
    reloj = [0.0]
    intentos = limites.IntentosFallidos(maximo=5, segundos=60, reloj=lambda: reloj[0], tope_claves=3)
    intentos.fallo("victima")
    reloj[0] = 10
    intentos.fallo("victima")
    for clave in ("a", "b", "c"):
        assert not intentos.bloqueada("victima")
        intentos.fallo(clave)
    assert intentos.bloqueada("victima") and len(intentos._fallos) == 3
    assert not any(intentos.bloqueada(clave) for clave in ("a", "b", "c"))  # las que entran siguen como siempre
    reloj[0] = 65  # venció el primero de sus dos fallos: sigue trabada por el otro
    assert intentos.bloqueada("victima")
    reloj[0] = 71  # vencieron los dos: se destraba sola y no queda nada anotado
    assert not intentos.bloqueada("victima")
    assert "victima" not in intentos._sin_lugar and "victima" not in intentos._fallos


def test_un_fallo_nuevo_no_destraba_a_la_que_no_entro_ni_la_deja_trabada_de_mas():
    reloj = [0.0]
    intentos = limites.IntentosFallidos(maximo=5, segundos=60, reloj=lambda: reloj[0], tope_claves=1)
    intentos.fallo("victima")
    intentos.fallo("otra")  # la víctima ya no entra: queda apartada con su fallo
    reloj[0] = 30
    intentos.fallo("victima")  # sumar otro fallo no la devuelve a la fila común
    assert intentos.bloqueada("victima") and list(intentos._fallos) == ["otra"]
    reloj[0] = 95  # vencieron sus dos fallos; el que llega ahora es el primero de una cuenta nueva
    intentos.fallo("victima")
    assert not intentos.bloqueada("victima") and "victima" in intentos._fallos


def test_al_pasar_el_tope_primero_se_van_las_que_ya_vencieron():
    reloj = [0.0]
    intentos = limites.IntentosFallidos(maximo=5, segundos=60, reloj=lambda: reloj[0], tope_claves=3)
    intentos.fallo("vencida-1")
    intentos.fallo("vencida-2")
    reloj[0] = 30
    intentos.fallo("vigente")
    reloj[0] = 61  # las dos primeras ya no tienen fallos vigentes
    intentos.fallo("nueva-1")
    intentos.fallo("nueva-2")
    assert list(intentos._fallos) == ["vigente", "nueva-1", "nueva-2"]
    assert not intentos._sin_lugar  # había lugar: nadie quedó trabada de más
    assert not any(intentos.bloqueada(clave) for clave in ("vencida-1", "vencida-2", "vigente"))


def test_las_que_no_entran_tambien_tienen_tope_y_no_sacan_a_las_trabadas():
    reloj = [0.0]
    intentos = limites.IntentosFallidos(maximo=2, segundos=60, reloj=lambda: reloj[0], tope_claves=2,
                                        tope_trabadas=3)
    intentos.fallo("trabada")
    intentos.fallo("trabada")
    for n in range(100):
        intentos.fallo(f"propia-{n}")
    assert intentos.bloqueada("trabada")  # las que desbordan van a otra lista: no empujan a las de 5 equivocados
    assert len(intentos._fallos) == 2 and len(intentos._sin_lugar) == 3 and len(intentos._trabadas) == 1
    assert list(intentos._sin_lugar) == ["propia-95", "propia-96", "propia-97"]  # se olvidan las más viejas


def test_los_intentos_fallidos_alcanzan_para_que_no_se_adivine_el_telefono():
    """5 por día y por reserva, de cualquier conexión: con la máscara «+549******1234» y característica 11 quedan 9.000
    números posibles. A 5 por día, en los 30 días que se puede reservar adelante se prueban 150."""
    intentos = limites.IntentosFallidos()
    assert (intentos.maximo, intentos.segundos) == (5, 24 * 3600)
