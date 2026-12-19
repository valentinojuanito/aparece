"""Día 6, punto A.2: GET /api/reservas/salud.

Público y sin clave: dice solo sí o no, un commit corto y cuántos minutos pasaron desde la última búsqueda de pagos.
Nunca un secreto, un nombre de variable con su valor, un email ni un id de cuenta: sirve para mirar Render desde afuera
(scripts/chequeo_render.py) sin entrar al panel.
"""

from datetime import timedelta

import pytest

from app.reservas import pagos_mp, salud, semilla
from app.db import sesion

from .ayudas import AHORA
from .mail_falso import CONFIG as CONFIG_MAIL
from .mp_falso import CONFIG as CONFIG_MP
from .mp_falso import conectar

CAMPOS = {"commit", "base_responde", "solo_demo", "mails_configurados", "remitente_de_prueba", "mp_configurado",
          "demo_cobra", "demo_conectado", "minutos_desde_la_ultima_busqueda_de_pagos"}
COMMIT = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture(autouse=True)
def sin_busqueda(monkeypatch):
    monkeypatch.setattr(pagos_mp, "_ultima_busqueda", None)


def test_sin_nada_configurado_dice_que_no_a_todo_y_que_esta_cerrado(cliente):
    respuesta = cliente.get("/api/reservas/salud")
    assert respuesta.status_code == 200
    assert respuesta.headers["cache-control"] == "no-store"
    assert respuesta.json() == {
        "commit": None, "base_responde": True, "solo_demo": True, "mails_configurados": False,
        "remitente_de_prueba": None, "mp_configurado": False, "demo_cobra": False, "demo_conectado": False,
        "minutos_desde_la_ultima_busqueda_de_pagos": None}


def test_con_todo_configurado_dice_que_si_sin_mostrar_ningun_valor(cliente, mp, resend, monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", COMMIT)
    monkeypatch.setenv("RESERVAS_DEMO_COBRA", "1")
    monkeypatch.setenv("RESERVAS_DEMO_EMAIL", "probador@ejemplo.com.ar")
    monkeypatch.delenv("RESERVAS_SOLO_DEMO")  # cerrado, como va a estar en Render
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    conectar(mp, semilla.NEGOCIO_ID, "777123", ahora=AHORA)
    pagos_mp.tarea_periodica(ahora=AHORA)

    datos = salud.salud(ahora=AHORA + timedelta(minutes=7, seconds=40))
    respuesta = cliente.get("/api/reservas/salud")

    assert datos.model_dump() == {
        "commit": "0123456", "base_responde": True, "solo_demo": True, "mails_configurados": True,
        "remitente_de_prueba": False, "mp_configurado": True, "demo_cobra": True, "demo_conectado": True,
        "minutos_desde_la_ultima_busqueda_de_pagos": 7}
    assert set(respuesta.json()) == CAMPOS
    cuerpo = respuesta.text
    secretos = [v for v in {**CONFIG_MP, **CONFIG_MAIL}.values() if len(v) > 6]
    assert secretos and not [v for v in secretos if v in cuerpo]
    assert "777123" not in cuerpo and "probador" not in cuerpo and COMMIT not in cuerpo


def test_el_remitente_de_prueba_de_resend_se_nota(resend, monkeypatch):
    monkeypatch.setenv("RESERVAS_MAIL_REMITENTE", "Aparecé <onboarding@resend.dev>")
    assert salud.salud().remitente_de_prueba is True


@pytest.mark.parametrize(("valor", "cerrado"), [(None, True), ("1", True), ("0", False)])
def test_dice_como_esta_el_interruptor(base, monkeypatch, valor, cerrado):
    if valor is None:
        monkeypatch.delenv("RESERVAS_SOLO_DEMO", raising=False)
    else:
        monkeypatch.setenv("RESERVAS_SOLO_DEMO", valor)
    assert salud.salud().solo_demo is cerrado


@pytest.mark.parametrize("valor", ["", "main", "abc", "0123456789abcdef0123456789abcdef012345678", "<script>"])
def test_un_commit_que_no_tiene_forma_de_commit_no_se_muestra(base, monkeypatch, valor):
    monkeypatch.setenv("RENDER_GIT_COMMIT", valor)
    assert salud.salud().commit is None


def test_si_la_base_no_responde_lo_dice_sin_romper(base, monkeypatch):
    def rota():
        raise RuntimeError("la base no anda")

    monkeypatch.setattr(salud, "sesion", rota)
    datos = salud.salud()
    assert datos.base_responde is False and datos.demo_conectado is False


def test_una_busqueda_de_pagos_que_falla_no_cuenta_como_hecha(base, monkeypatch):
    def rota(_reloj):
        raise RuntimeError("Mercado Pago no anda")

    monkeypatch.setattr(pagos_mp, "_conciliar", rota)
    pagos_mp.tarea_periodica(ahora=AHORA)
    assert salud.salud(ahora=AHORA).minutos_desde_la_ultima_busqueda_de_pagos is None


def test_tiene_el_limite_de_lo_que_lee(cliente, monkeypatch):
    monkeypatch.setenv("RESERVAS_MCP_LECTURAS_POR_MINUTO", "2")
    from app.reservas import limites

    limites.arrancar()
    estados = [cliente.get("/api/reservas/salud").status_code for _ in range(3)]
    assert estados == [200, 200, 429]
