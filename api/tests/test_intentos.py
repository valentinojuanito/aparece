"""El límite de claves equivocadas del panel: qué cuenta, a quién frena y a quién no."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

from app import intentos
from app.intentos import MAXIMO, ClavesEquivocadas
from app.ip_cliente import ip_del_pedido

CLAVE = "la-clave-de-prueba"
BORDE = "104.16.0.10"  # una IP del borde de Cloudflare


@pytest.fixture()
def cliente(tmp_path, monkeypatch):
    for clave in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(clave, "")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    monkeypatch.setenv("RENDER", "true")
    from app import db
    from app.main import app

    db.iniciar(f"sqlite:///{tmp_path / 'test.db'}")
    with TestClient(app) as c:
        yield c


def entrar(cliente, clave=None, ip="200.10.10.10", ruta="/api/acceso", metodo="GET", **mas):
    cabeceras = {"CF-Connecting-IP": ip, **mas}
    if clave is not None:
        cabeceras["X-Clave"] = clave.encode("latin-1")
    return cliente.request(metodo, ruta, headers=cabeceras)


def frenar(cliente, ip="200.10.10.10"):
    for n in range(MAXIMO):
        assert entrar(cliente, f"mala-{n}", ip).status_code == 401


def test_pasado_el_limite_responde_429_con_un_mensaje_claro(cliente):
    frenar(cliente)
    r = entrar(cliente, "otra-mala")
    assert r.status_code == 429
    assert r.json()["detail"] == "Hubo demasiados intentos con una clave equivocada. Esperá 15 minutos y probá de nuevo."
    assert 0 < int(r.headers["Retry-After"]) <= 15 * 60
    assert r.headers[intentos.FRENADA] == "1"


def test_frenado_la_clave_correcta_responde_lo_mismo_que_una_mala(cliente):
    frenar(cliente)
    buena, mala = entrar(cliente, CLAVE), entrar(cliente, "mala")
    assert buena.status_code == mala.status_code == 429 and buena.json() == mala.json()


def test_todas_las_rutas_con_clave_comparten_la_cuenta(cliente):
    from app.main import app, requiere_clave

    con_clave = [(ruta.path, metodo) for ruta in app.routes if hasattr(ruta, "dependant")
                 for metodo in ruta.methods if requiere_clave in [d.call for d in ruta.dependant.dependencies]]
    assert len(con_clave) >= 13
    for n in range(MAXIMO):
        ruta, metodo = con_clave[n % len(con_clave)]
        assert entrar(cliente, "mala", ruta=ruta, metodo=metodo).status_code == 401, ruta
    for ruta, metodo in con_clave:
        assert entrar(cliente, CLAVE, ruta=ruta, metodo=metodo).status_code == 429, ruta


def test_las_unicas_rutas_sin_clave_son_las_publicas():
    from app.main import app, requiere_clave

    abiertas = {(ruta.path, metodo) for ruta in app.routes if hasattr(ruta, "dependant") for metodo in ruta.methods
                if ruta.path.startswith("/api/") and not ruta.path.startswith("/api/reservas")
                and requiere_clave not in [d.call for d in ruta.dependant.dependencies]}
    assert abiertas == {("/api/salud", "GET"), ("/api/diagnosticos/{diag_id}", "GET")}


def test_la_clave_correcta_no_gasta_intentos(cliente):
    for _ in range(MAXIMO * 3):
        assert entrar(cliente, CLAVE).status_code == 200
    for n in range(MAXIMO - 1):
        assert entrar(cliente, f"mala-{n}").status_code == 401
    for _ in range(MAXIMO):
        assert entrar(cliente, CLAVE).status_code == 200


def test_sin_clave_no_gasta_intentos_y_sigue_en_401(cliente):
    for _ in range(MAXIMO * 2):
        assert entrar(cliente).status_code == 401
        assert entrar(cliente, "").status_code == 401
    assert entrar(cliente, CLAVE).status_code == 200


def test_quien_prueba_desde_otra_conexion_no_deja_afuera_a_nadie(cliente):
    for n in range(30):  # muchas conexiones, todas frenadas
        frenar(cliente, f"190.1.1.{n}")
    assert entrar(cliente, "mala", "190.1.1.7").status_code == 429
    assert entrar(cliente, CLAVE, "200.10.10.10").status_code == 200


def test_un_encabezado_inventado_no_da_mas_intentos_ni_le_gasta_a_otro(cliente):
    for n in range(MAXIMO):
        assert entrar(cliente, "mala", "190.5.5.5", **{"X-Forwarded-For": f"200.10.10.{n}"}).status_code == 401
    assert entrar(cliente, "mala", "190.5.5.5", **{"X-Forwarded-For": "8.8.8.8"}).status_code == 429
    assert entrar(cliente, CLAVE, "200.10.10.1").status_code == 200


def test_el_informe_publico_y_la_salud_siguen_andando_frenado(cliente):
    frenar(cliente)
    assert entrar(cliente, "mala", ruta="/api/salud").status_code == 200
    assert entrar(cliente, "mala", ruta="/api/diagnosticos/no-existe").status_code == 404


def test_una_clave_con_enie_o_acentos_no_rompe(cliente):
    """El navegador la manda en latin-1 y el servidor la lee igual; el cliente de pruebas no, por eso va directo."""
    assert entrar(cliente, "ñandú").status_code == 401
    pedido_http = Request(pedido("200.1.1.1"))
    intentos.controlar_clave(pedido_http, "ñandú azul", "ñandú azul")
    with pytest.raises(HTTPException) as falla:
        intentos.controlar_clave(pedido_http, "nandu azul", "ñandú azul")
    assert falla.value.status_code == 401


def test_un_espacio_de_mas_en_admin_clave_no_deja_afuera(cliente, monkeypatch):
    monkeypatch.setenv("ADMIN_CLAVE", f" {CLAVE}\n")
    assert entrar(cliente, CLAVE).status_code == 200


def test_la_web_puede_leer_que_esta_frenada(cliente):
    """Sin esto, el navegador no le muestra el encabezado a una web que está en otra dirección que la API."""
    r = cliente.get("/api/salud", headers={"Origin": "http://localhost:3000"})
    assert intentos.FRENADA in r.headers["Access-Control-Expose-Headers"]


def test_sin_admin_clave_el_panel_local_sigue_abierto(cliente, monkeypatch):
    monkeypatch.setenv("ADMIN_CLAVE", "")
    for _ in range(MAXIMO + 5):
        assert entrar(cliente, "cualquiera").status_code == 200


def test_el_registro_no_lleva_la_clave_ni_la_conexion(cliente, caplog):
    with caplog.at_level("WARNING"):
        frenar(cliente)
    propios = [r.getMessage() for r in caplog.records if r.name == intentos.__name__]
    assert len(propios) == 1 and "mala-" not in propios[0] and "200.10" not in propios[0]


# --- La cuenta, sin la API ---


class Reloj:
    ahora = 1000.0

    def __call__(self):
        return self.ahora


def test_la_espera_corre_desde_el_intento_mas_viejo_y_no_se_estira_por_insistir():
    reloj = Reloj()
    cuenta = ClavesEquivocadas(3, 900, reloj=reloj)
    for _ in range(3):
        assert cuenta.probar("a", False) == 0
        reloj.ahora += 100
    assert cuenta.probar("a", False) == 600
    for _ in range(50):
        cuenta.probar("a", False)
    reloj.ahora += 599
    assert cuenta.probar("a", True) == 1
    reloj.ahora += 1
    assert cuenta.probar("a", True) == 0


def test_muchos_intentos_a_la_vez_no_pasan_del_limite():
    cuenta = ClavesEquivocadas(10, 900)
    with ThreadPoolExecutor(32) as hilos:
        esperas = list(hilos.map(lambda _: cuenta.probar("a", False), range(500)))
    assert sum(e == 0 for e in esperas) == 10


def test_cambiar_de_ipv6_dentro_de_la_misma_red_no_da_intentos_sin_fin():
    cuenta = ClavesEquivocadas(10, 900)
    entraron = sum(cuenta.probar(f"2001:db8:1:{n:x}::/64", False) == 0 for n in range(200))
    assert entraron == 40
    assert cuenta.probar("2001:db8:2::/64", True) == 0


def test_la_memoria_tiene_tope():
    cuenta = ClavesEquivocadas(10, 900, tope_claves=5)
    for n in range(50):
        cuenta.probar(f"2001:db8:{n:x}::/64", False)
    assert len(cuenta._fallos) == 5 and len(cuenta._redes) == 5


# --- La IP de quien llama ---


def pedido(conexion, *cabeceras):
    return {"type": "http", "client": (conexion, 50000), "headers": [(n.encode(), v.encode()) for n, v in cabeceras]}


@pytest.mark.parametrize("cf, esperada", [
    ("200.10.10.10", "200.10.10.10"), ("2800:810:1234:5678:aaaa::1", "2800:810:1234:5678::/64"),
    ("::ffff:200.10.10.10", "200.10.10.10"),
])
def test_en_render_vale_la_ip_que_anota_el_proxy(monkeypatch, cf, esperada):
    monkeypatch.setenv("RENDER", "true")
    assert ip_del_pedido(pedido("1.2.3.4", ("x-forwarded-for", "1.2.3.4"), ("cf-connecting-ip", cf))) == esperada


def test_en_render_sin_ese_dato_vale_la_cadena_de_adentro(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    cadena = ("x-forwarded-for", f"9.9.9.9, 200.20.20.20, {BORDE}, 10.0.0.5")
    assert ip_del_pedido(pedido("10.0.0.5", cadena)) == "200.20.20.20"
    repetida = [("cf-connecting-ip", "200.1.1.1"), ("cf-connecting-ip", "9.9.9.9")]
    assert ip_del_pedido(pedido("10.0.0.5", cadena, *repetida)) == "200.20.20.20"


def test_fuera_de_render_no_se_mira_ningun_encabezado(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    assert ip_del_pedido(pedido("200.1.1.1", ("x-forwarded-for", "9.9.9.9"), ("cf-connecting-ip", "8.8.8.8"))) == "200.1.1.1"
