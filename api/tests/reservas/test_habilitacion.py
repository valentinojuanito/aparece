"""Día 8, punto D: la lista de lo que tiene que estar antes de poner RESERVAS_SOLO_DEMO=0, en /salud y en
scripts/chequeo_render.py. Cada ✘ con su motivo, sin mostrar ningún valor, y la última línea dice si se puede."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.db import sesion
from app.reservas import habilitacion, semilla
from app.reservas.modelos import EventoMP, Negocio

from . import ayudas as A
from .mail_falso import CONFIG as CONFIG_MAIL
from .mp_falso import CONFIG as CONFIG_MP
from .mp_falso import conectar
from .test_chequeo_render import API, chequeo

WEB = "https://aparece.com.ar"


def _aviso():
    with sesion() as s:
        s.add(EventoMP(evento_id="payment:1", tipo="payment"))
        s.commit()


def _real(activo=True):
    with sesion() as s:
        A.negocio(s, nombre="Consultorio Real", activo=activo)
        s.commit()


@pytest.fixture()
def lista(mp, resend, monkeypatch):
    """Todo lo que se puede ver desde el servidor, bien (menos la política, que todavía no existe)."""
    monkeypatch.delenv("RESERVAS_SOLO_DEMO")
    monkeypatch.setenv("RESERVAS_WEB_URL", WEB)
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    _aviso()


def _puntos() -> dict:
    return {p.clave: p for p in habilitacion.puntos()}


def test_con_todo_puesto_queda_solo_lo_que_se_confirma_a_mano_y_la_politica(lista):
    assert {c: p.marca for c, p in _puntos().items()} == {
        "webhook": "✔", "remitente": "✔", "dominio": "✔", "plan_render": "a confirmar",
        "respaldo_reciente": "a confirmar", "respaldo_restaurado": "a confirmar", "politica": "✘", "demo_simulado": "✔"}


def test_sin_el_secreto_del_webhook(lista, monkeypatch):
    monkeypatch.delenv("MP_RESERVAS_WEBHOOK_SECRET")
    punto = _puntos()["webhook"]
    assert punto.marca == "✘" and "MP_RESERVAS_WEBHOOK_SECRET" in punto.texto


def test_con_el_secreto_pero_sin_ningun_aviso_firmado_falta_confirmarlo(mp):
    assert _puntos()["webhook"].marca == "a confirmar"


@pytest.mark.parametrize("con_real", [False, True])
def test_con_el_remitente_de_prueba(lista, monkeypatch, con_real):
    if con_real:
        _real()
    monkeypatch.setenv("RESERVAS_MAIL_REMITENTE", "Aparecé <onboarding@resend.dev>")
    punto = _puntos()["remitente"]
    assert punto.marca == "✘" and ("ya hay negocios reales activos" in punto.texto) is con_real


def test_sin_mails(base):
    assert _puntos()["remitente"].marca == "✘"


@pytest.mark.parametrize("url", ["", "https://aparece-reservas.onrender.com", "http://localhost:3000", "http://aparece.com.ar",
                                 "no es una dirección", "https://localhost"])
def test_sin_dominio_propio(lista, monkeypatch, url):
    monkeypatch.setenv("RESERVAS_WEB_URL", url)
    assert _puntos()["dominio"].marca == "✘"
    _real(activo=False)
    assert "ya hay negocios reales" not in _puntos()["dominio"].texto
    _real()
    assert "ya hay negocios reales activos" in _puntos()["dominio"].texto


@pytest.mark.parametrize(("cobra", "conecta", "marca"), [
    ("1", semilla.NEGOCIO_ID, "✘"), ("0", semilla.NEGOCIO_ID, "✔"), ("1", None, "✔"), ("1", "estetica-demo", "✔")])
def test_un_demo_con_sena_real_grita(lista, mp, monkeypatch, cobra, conecta, marca):
    """La Estética Demo simula siempre: conectada tampoco cobra."""
    monkeypatch.setenv("RESERVAS_DEMO_COBRA", cobra)
    if conecta:
        conectar(mp, conecta, "777123", ahora=A.AHORA)
    punto = _puntos()["demo_simulado"]
    assert punto.marca == marca and ("EL DEMO COBRA SEÑAS DE VERDAD" in punto.texto) is (marca == "✘")


def test_si_la_base_no_responde_no_da_nada_por_bueno(lista, monkeypatch):
    def rota():
        raise RuntimeError("la base no anda")

    monkeypatch.setattr(habilitacion, "sesion", rota)
    puntos = _puntos()
    assert puntos["webhook"].marca == puntos["demo_simulado"].marca == "a confirmar"


def test_salud_publica_la_lista_sin_ningun_valor(lista, mp, cliente):
    _real()
    conectar(mp, semilla.NEGOCIO_ID, "777123", ahora=A.AHORA)
    respuesta = cliente.get("/api/reservas/salud")
    assert [p["clave"] for p in respuesta.json()["habilitacion"]] == list(chequeo.PUNTOS)
    secretos = [v for v in {**CONFIG_MP, **CONFIG_MAIL}.values() if len(v) > 6]
    assert secretos and not [v for v in [*secretos, "777123", "Consultorio Real", WEB] if v in respuesta.text]


# --- El chequeo ---


def _web(direccion: str | None = "propia") -> httpx.Client:
    meta = f'<meta name="direccion-del-qr" content="{direccion}"/>' if direccion else ""
    return httpx.Client(transport=httpx.MockTransport(lambda _p: httpx.Response(200, html=f"<html><head>{meta}</head>")))


@pytest.fixture()
def respaldos(tmp_path):
    """Una carpeta con un respaldo de hace N días."""
    carpeta = tmp_path / "respaldos"
    carpeta.mkdir()

    def hace(dias: int):
        fecha = datetime.now(UTC) - timedelta(days=dias)
        (carpeta / "r.dump").write_bytes(b"x")
        (carpeta / "registro.json").write_text(json.dumps([{"archivo": "r.dump", "fecha": fecha.isoformat()}]))
        return carpeta

    return hace


def _chequear(cliente, carpeta, web=_web(), **a_mano):
    return chequeo.chequear_habilitacion(cliente, API, "https://web.test" if web else None, web, respaldos=carpeta,
                                         **a_mano)


def test_dice_que_no_se_puede_y_que_falta(lista, cliente, tmp_path):
    resultados = _chequear(cliente, tmp_path)
    assert chequeo.se_puede_habilitar(resultados) == (
        "Se puede habilitar: no, faltan: el plan de Render (a confirmar), un respaldo de menos de 7 días, restaurar un "
        "respaldo (a confirmar), la política de cancelación antes de pagar.")


def test_dice_que_si_solo_con_todo_en_verde(lista, cliente, respaldos, monkeypatch):
    monkeypatch.setattr(habilitacion, "_politica", lambda: habilitacion._punto("politica", "✔", "Se ve."))
    carpeta = respaldos(6)
    a_mano = {"plan_pago": True, "respaldo_restaurado": True}
    assert chequeo.se_puede_habilitar(_chequear(cliente, carpeta, **a_mano)) == "Se puede habilitar: sí."
    for uno in a_mano:
        assert "no, faltan" in chequeo.se_puede_habilitar(_chequear(cliente, carpeta, **{**a_mano, uno: False}))
    # Sin mirar la web no se sabe qué dirección va en el QR; si es de prueba, no se puede.
    assert "el dominio propio (a confirmar)" in chequeo.se_puede_habilitar(_chequear(cliente, carpeta, None, **a_mano))
    assert "el dominio propio (a confirmar)" in chequeo.se_puede_habilitar(
        _chequear(cliente, carpeta, _web(None), **a_mano))
    assert "faltan: el dominio propio." in chequeo.se_puede_habilitar(_chequear(cliente, carpeta, _web("prueba"), **a_mano))
    assert "un respaldo de menos de 7 días" in chequeo.se_puede_habilitar(_chequear(cliente, respaldos(8), **a_mano))


def test_un_respaldo_anotado_que_ya_no_esta_no_cuenta(lista, cliente, respaldos):
    carpeta = respaldos(1)
    (carpeta / "r.dump").unlink()
    assert "un respaldo de menos de 7 días" in chequeo.se_puede_habilitar(_chequear(cliente, carpeta))


def test_mientras_sigue_cerrado_lo_que_falta_no_hace_fallar_el_chequeo_salvo_el_demo_que_cobra(
        lista, mp, cliente, tmp_path, monkeypatch):
    def cuentan():
        return [r.punto for r in _chequear(cliente, tmp_path) if r.marca == "✘" and r.cuenta]

    assert cuentan() == []
    monkeypatch.setenv("RESERVAS_DEMO_COBRA", "1")
    conectar(mp, semilla.NEGOCIO_ID, "777123", ahora=A.AHORA)
    assert cuentan() == ["que el demo no cobre de verdad"]
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "0")  # abierto: cuenta todo lo que falta
    assert len(cuentan()) == 3


def test_un_deploy_viejo_sin_la_lista_no_se_da_por_bueno():
    viejo = httpx.Client(transport=httpx.MockTransport(lambda _p: httpx.Response(200, json={"solo_demo": True})))
    resultados = chequeo.chequear_habilitacion(viejo, API, None, None)
    assert [r.marca for r in resultados] == ["✘"]
    assert chequeo.se_puede_habilitar(resultados) == "Se puede habilitar: no, no se pudo leer la lista."


def test_la_lista_no_la_mira_nadie_para_cobrar():
    """Es informativa: el interruptor sigue siendo RESERVAS_SOLO_DEMO, que cambia Valentino."""
    from pathlib import Path

    carpeta = Path(habilitacion.__file__).parent
    assert [a.name for a in sorted(carpeta.glob("*.py")) if "habilitacion" in a.read_text(encoding="utf-8")
            and a.name != "habilitacion.py"] == ["salud.py"]


def test_un_negocio_real_se_cuenta_solo_activo(lista):
    with sesion() as s:
        assert s.get(Negocio, semilla.NEGOCIO_ID).demo
    assert habilitacion._mirar_la_base() == (True, False, False)
    _real()
    assert habilitacion._mirar_la_base() == (True, True, False)
