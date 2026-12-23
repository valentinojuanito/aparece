"""Día 6, punto A.3: scripts/chequeo_render.py, contra la API en memoria.

El script solo lee: ninguna fila de la base cambia, no se crea ningún link de pago y no sale ningún mail. Las tools que
espera salen del código (mcp_server.py), no de una lista escrita a mano.
"""

import asyncio
import importlib.util
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app import db
from app.db import sesion
from app.reservas import pagos_mp, semilla
from app.reservas.mcp_server import servidor

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "chequeo_render.py"
API = "http://testserver"
WEB = "https://reservas.aparece.test"


def _script():
    spec = importlib.util.spec_from_file_location("chequeo_render", SCRIPT)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


chequeo = _script()


def _origen_permitido() -> str:
    """Un origen que la API en memoria deja pasar (CORS_ORIGINS se lee una vez, al importar la app)."""
    from app.main import app

    [cors] = [m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware"]
    return cors.kwargs["allow_origins"][0]


def _web(estado: int = 200) -> httpx.Client:
    paginas = {"/reservar/", "/turnos/", "/reservar/compartir/", "/reservar/agenda/", "/reservar/buscar/"}

    def atender(pedido: httpx.Request) -> httpx.Response:
        if pedido.method == "GET" and pedido.url.path in paginas:
            return httpx.Response(estado, html="<!DOCTYPE html><title>Reservar</title>")
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(atender))


def _filas() -> dict[str, int]:
    with sesion() as s:
        return {t.name: s.scalar(select(func.count()).select_from(t))
                for t in db.Base.metadata.sorted_tables if t.name.startswith("res_")}


@pytest.fixture()
def publicada(mp, resend, monkeypatch):
    """La API como quedaría en Render: con el demo, Mercado Pago y Resend (simulados), el commit, el dominio en
    RESERVAS_MCP_HOSTS (se lee al arrancar), el interruptor cerrado y la búsqueda de pagos recién corrida."""
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setenv("RENDER_GIT_COMMIT", "abcdef0123456789abcdef0123456789abcdef01")
    monkeypatch.setenv("RESERVAS_MCP_HOSTS", "testserver")
    monkeypatch.delenv("RESERVAS_SOLO_DEMO")
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    with TestClient(app) as cliente:
        pagos_mp.tarea_periodica()
        yield cliente


def textos(resultados, marca) -> list[str]:
    """Sin la lista de habilitación, que tiene sus tests en test_habilitacion.py."""
    return [r.texto for r in resultados if r.marca == marca and not r.punto]


def test_las_tools_esperadas_salen_del_codigo():
    assert chequeo.tools_de_este_codigo() == sorted(t.name for t in asyncio.run(servidor.list_tools()))


def test_con_todo_bien_no_hay_ninguna_cruz_y_no_cambia_nada(publicada, mp, resend):
    antes = _filas()
    resultados = chequeo.chequear(API, _origen_permitido(), cliente_api=publicada,
                                  cliente_web=_web())

    assert textos(resultados, "✘") == []
    bien = "\n".join(textos(resultados, "✔"))
    for esperado in ("La base responde", "Commit publicado: abcdef0", "Los mails están configurados",
                     "Mercado Pago está configurado", "La búsqueda de pagos corrió hace 0 minutos",
                     "/mcp responde", "Las 9 tools son las de este código", "encuentra el Consultorio Demo",
                     "buscar_turnos compara los consultorios de demostración",
                     "ver_servicios del demo trae la política de cancelación",
                     "ver_servicios del demo tiene lista de espera (anotar_espera)", "anotar_espera, buscar_negocios",
                     "anotar_espera no devuelve el link de baja ni si la persona ya estaba",
                     "La lista de espera pide confirmar el email (y no se confirma con solo abrir el link)",
                     "ver_negocio del demo: la ficha, con su política y su asistencia",
                     "encuentra la Estética Demo", "La agenda del demo se ve sin clave, sin datos de las personas",
                     "La web carga /reservar/agenda/?n=consultorio-demo",
                     "ver_servicios del demo: 3 servicios", "El panel de reservas no abre sin clave (401)",
                     "La web carga /turnos/", "La web carga /reservar/buscar/", "La API deja llamar a la web"):
        assert esperado in bien, esperado
    assert "RESERVAS_SOLO_DEMO cerrado" in "\n".join(textos(resultados, "·"))
    # Solo leyó: ninguna fila nueva (tampoco una visita), ningún link de pago, ningún mail.
    assert _filas() == antes
    assert mp.pedidos_a("POST", "/checkout/preferences") == [] and resend.entregados == []


def test_sin_configurar_marca_cada_cosa_con_lo_que_hay_que_mirar(cliente):
    resultados = chequeo.chequear(API, cliente_api=cliente)
    malos = "\n".join(textos(resultados, "✘"))
    assert "No dice el commit" in malos
    assert "Los mails no están configurados" in malos
    assert "A Mercado Pago le falta una variable" in malos
    assert "La búsqueda de pagos todavía no corrió" in malos
    assert "RESERVAS_MCP_HOSTS no tiene el dominio de la API" in malos  # testserver no está en los hosts
    assert "no encuentra el Consultorio Demo" in malos and "no encuentra la Estética Demo" in malos
    assert "ADMIN_CLAVE falta o tiene menos de 32 caracteres" in malos


def test_si_las_tools_no_son_las_del_codigo_dice_cuales(publicada):
    esperadas = sorted([*chequeo.tools_de_este_codigo(), "reprogramar_reserva"])
    resultados = chequeo.chequear(API, cliente_api=publicada, esperadas=esperadas)
    [mal] = textos(resultados, "✘")
    assert "Las tools no son las de este código" in mal and "faltan: reprogramar_reserva" in mal


def test_si_anotar_espera_devuelve_el_link_de_baja_lo_marca(publicada, monkeypatch):
    """Lo que hacía antes: con el email de otra persona se la podía sacar de la lista."""
    de_verdad = chequeo._rpc

    def con_link(cliente, api, cuerpo):
        respuesta = de_verdad(cliente, api, cuerpo)
        for tool in respuesta.get("result", {}).get("tools", []):
            tool.get("outputSchema", {}).setdefault("properties", {})["link_baja"] = {"type": "string"}
        return respuesta

    monkeypatch.setattr(chequeo, "_rpc", con_link)
    [mal] = textos(chequeo.chequear(API, cliente_api=publicada), "✘")
    assert mal.startswith("anotar_espera devuelve link_baja")


def test_la_web_caida_y_un_origen_sin_cors_se_marcan(publicada):
    resultados = chequeo.chequear(API, WEB, cliente_api=publicada, cliente_web=_web(estado=503))
    malos = "\n".join(textos(resultados, "✘"))
    assert "La web no carga /reservar/?n=consultorio-demo (503)" in malos
    assert f"sumá {WEB} a CORS_ORIGINS" in malos


def test_una_api_que_no_responde_no_corta_el_chequeo():
    def caida(pedido: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sin red", request=pedido)

    resultados = chequeo.chequear("https://api.caida.test", cliente_api=httpx.Client(
        transport=httpx.MockTransport(caida)), esperadas=["reservar"])
    assert resultados and all(r.marca == "✘" for r in resultados)
    assert "no respondió (ConnectError)" in resultados[0].texto


@pytest.mark.parametrize(("marcas", "codigo"), [(["✔", "·"], 0), (["✔", "✘"], 1)])
def test_termina_con_1_si_hubo_alguna_cruz(monkeypatch, capsys, marcas, codigo):
    monkeypatch.setattr(chequeo, "chequear", lambda *_a, **_k: [chequeo.Resultado(m, "algo") for m in marcas])
    assert chequeo.main(["--url", "https://api.aparece.test"]) == codigo
    salida = capsys.readouterr().out
    assert ("Todo bien." in salida) is (codigo == 0)
    assert salida.strip().splitlines()[-1].startswith("Se puede habilitar: no")


# --- La misma dirección pública en la API y en la web ---


def _web_armada_con(publica: str) -> httpx.Client:
    meta = f'<meta name="direccion-publica" content="{publica}"/>' if publica else ""
    return httpx.Client(transport=httpx.MockTransport(lambda _p: httpx.Response(200, html=f"<head>{meta}</head>")))


class _Api:
    """La API en memoria, y al lado su dirección nueva, que responde lo que se le diga."""

    def __init__(self, cliente, nueva: int | None):
        self.cliente, self.nueva, self.pedidas = cliente, nueva, []

    def request(self, metodo, url, **opciones):
        if url.startswith(API):
            return self.cliente.request(metodo, url, **opciones)
        self.pedidas.append(url)
        if self.nueva is None:
            raise httpx.ConnectError("no existe")
        return httpx.Response(self.nueva)


def _comparar(cliente, publica, nueva=200, web=WEB):
    api = _Api(cliente, nueva)
    resultados = chequeo._misma_direccion(_web_armada_con(publica), api, API, web)
    return [(r.marca, r.texto) for r in resultados], api.pedidas


def test_la_api_y_la_web_tienen_que_tener_la_misma_direccion(publicada, monkeypatch):
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://aparece-reservas-web.onrender.com")
    # Hoy: la web sin la variable, o con la de onrender.com. No se busca ninguna dirección nueva de la API.
    [(marca, texto)], pedidas = _comparar(publicada, "", web="https://aparece-reservas-web.onrender.com")
    assert marca == "·" and "no tiene RESERVAS_WEB_URL" in texto and not pedidas
    [(marca, _)], pedidas = _comparar(publicada, "https://aparece-reservas-web.onrender.com")
    assert marca == "✔" and not pedidas
    # Se cambió en la API y no en la web: se ve con la dirección vieja y con la nueva.
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://reservas.aparece.com.ar")
    [(marca, texto)], _ = _comparar(publicada, "", web="https://aparece-reservas-web.onrender.com")
    assert marca == "✘" and "la web no la tiene" in texto
    resultados, pedidas = _comparar(publicada, "", web="https://reservas.aparece.com.ar")
    assert [m for m, _ in resultados] == ["✘", "✔"] and "La web no tiene RESERVAS_WEB_URL" in resultados[0][1]
    assert pedidas  # los avisos de pago ya van a la dirección nueva de la API: se mira igual
    # Se cambió en la web y no en la API.
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://aparece-reservas-web.onrender.com")
    resultados, _ = _comparar(publicada, "https://reservas.aparece.com.ar")
    assert resultados[0][0] == "✘" and "cargá la misma en los dos servicios" in resultados[0][1]


@pytest.mark.parametrize(("nueva", "marca"), [(200, "✔"), (404, "✘"), (None, "✘")])
def test_con_dominio_propio_mira_que_la_direccion_nueva_de_la_api_responda(publicada, monkeypatch, nueva, marca):
    """Ahí van los avisos de pago de Mercado Pago: si no responde, se sabe antes de cobrar la primera seña."""
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://reservas.aparece.com.ar")
    resultados, pedidas = _comparar(publicada, "https://reservas.aparece.com.ar", nueva)
    assert [m for m, _ in resultados] == ["✔", marca]
    assert pedidas == ["https://api.reservas.aparece.com.ar/api/reservas/salud"]


def test_el_chequeo_no_lee_el_env():
    """Lo dice su encabezado: no necesita ninguna clave. Importarlo no puede cargar api/.env."""
    codigo = "import sys; import chequeo_render; print('dotenv' in sys.modules)"
    corrida = subprocess.run([sys.executable, "-c", codigo], cwd=Path(chequeo.__file__).parent, capture_output=True, text=True,
                             encoding="utf-8", timeout=60)
    assert corrida.stdout.strip() == "False", corrida.stderr
