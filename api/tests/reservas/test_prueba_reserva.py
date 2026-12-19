"""scripts/prueba_reserva.py: el modo local de punta a punta, y el modo --url contra la API en memoria.

Lo que importa del modo --url: imprime el link de la seña y espera, pero nunca confirma nada por su cuenta. La reserva
se confirma solo si llega el aviso de Mercado Pago, firmado y verificado, como en producción.
"""

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode

import pytest

from app.db import sesion
from app.reservas import semilla
from app.reservas.modelos import Reserva

from .mp_falso import conectar, firma

API = Path(__file__).resolve().parents[2]
SCRIPT = API / "scripts" / "prueba_reserva.py"


def _script():
    spec = importlib.util.spec_from_file_location("prueba_reserva", SCRIPT)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _args(**cambios):
    return argparse.Namespace(**({"url": "https://reservas.aparece.test", "negocio": semilla.NEGOCIO_ID,
                                  "nombre": "Persona de Prueba", "telefono": "221 555-0101", "email": None,
                                  "web": "https://web.aparece.test", "minutos": 0.01} | cambios))


def test_el_modo_local_termina_ok():
    entorno = {k: v for k, v in os.environ.items() if not k.startswith(("RESERVAS_", "MP_"))}
    entorno["PYTHONDONTWRITEBYTECODE"] = "1"
    entorno["PYTHONIOENCODING"] = "utf-8"  # el script escribe en UTF-8 y se lee en UTF-8, también en Windows (cp1252)
    hecho = subprocess.run([sys.executable, str(SCRIPT), "--local"], cwd=API, env=entorno, capture_output=True,
                           text=True, encoding="utf-8", timeout=180)
    assert hecho.returncode == 0, hecho.stdout + hecho.stderr
    assert hecho.stdout.rstrip().endswith("OK (Mercado Pago y mail simulados)")
    assert "14/14  leer el mail de cancelación" in hecho.stdout


def test_sin_modo_no_arranca(capsys):
    with pytest.raises(SystemExit):
        _script().main([])


@pytest.fixture()
def demo_que_cobra(cliente, mp, monkeypatch):
    monkeypatch.setenv("RESERVAS_DEMO_COBRA", "1")
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    conectar(mp, semilla.NEGOCIO_ID, "777")
    return cliente


def test_url_imprime_el_link_espera_y_no_confirma_nada(demo_que_cobra, mp, capsys):
    assert _script().modo_url(_args(), cliente=demo_que_cobra) == 2
    salida = capsys.readouterr().out
    with sesion() as s:
        (reserva,) = s.query(Reserva).all()
        assert reserva.estado == "retenida"  # sin el aviso de Mercado Pago, sigue esperando
    assert f"Número de reserva: {reserva.id}" in salida
    assert f"https://web.aparece.test/turnos/#r={reserva.id}&c=" in salida
    assert "Pagá la seña de $5.000 desde el celular" in salida
    (pref_id,) = mp.preferencias
    assert f"https://www.mercadopago.com.ar/checkout/v1/redirect?pref_id={pref_id}" in salida
    assert "No se confirmó: la reserva está retenida." in salida


def test_url_se_confirma_solo_con_el_aviso_firmado_de_mercado_pago(demo_que_cobra, mp, capsys, monkeypatch):
    script = _script()
    pagado = []

    def pagar_en_vez_de_esperar(_segundos):
        # La persona paga desde el celular: Mercado Pago registra el pago y manda el aviso firmado.
        if pagado:
            return
        with sesion() as s:
            reserva = s.query(Reserva).one()
        pago = mp.nuevo_pago(cobrador="777", referencia=reserva.id, monto=reserva.sena)
        pedido, ts = str(uuid.uuid4()), str(int(time.time()))
        cuerpo = json.dumps({"action": "payment.created", "api_version": "v1", "data": {"id": pago}, "id": int(pago),
                             "live_mode": True, "type": "payment", "user_id": 777}).encode()
        r = demo_que_cobra.post("/api/reservas/mp/avisos?" + urlencode({"data.id": pago, "type": "payment"}),
                                content=cuerpo, headers={"x-signature": firma(pago, pedido, ts),
                                                         "x-request-id": pedido, "content-type": "application/json"})
        assert r.status_code == 200
        pagado.append(pago)

    monkeypatch.setattr(script.time, "sleep", pagar_en_vez_de_esperar)
    assert script.modo_url(_args(minutos=1), cliente=demo_que_cobra) == 0
    assert pagado
    assert "OK: el pago se verificó con Mercado Pago y el turno quedó confirmado." in capsys.readouterr().out


def test_url_con_un_aviso_mal_firmado_no_se_confirma(demo_que_cobra, mp, capsys, monkeypatch):
    script = _script()
    rechazos, ver = [], script.ver

    def aviso_trucho_y_ver(cliente, reserva_id, codigo):
        # Antes de la primera consulta llega el mismo aviso que en el test de arriba, pero firmado con otra clave:
        # la API lo rechaza y la reserva sigue esperando.
        if not rechazos:
            _aviso_mal_firmado()
        return ver(cliente, reserva_id, codigo)

    def _aviso_mal_firmado():
        with sesion() as s:
            reserva = s.query(Reserva).one()
        pago = mp.nuevo_pago(cobrador="777", referencia=reserva.id, monto=reserva.sena)
        pedido, ts = str(uuid.uuid4()), str(int(time.time()))
        cuerpo = json.dumps({"action": "payment.created", "api_version": "v1", "data": {"id": pago}, "id": int(pago),
                             "live_mode": True, "type": "payment", "user_id": 777}).encode()
        r = demo_que_cobra.post("/api/reservas/mp/avisos?" + urlencode({"data.id": pago, "type": "payment"}),
                                content=cuerpo, headers={"x-signature": firma(pago, pedido, ts, secreto="otra-clave"),
                                                         "x-request-id": pedido, "content-type": "application/json"})
        rechazos.append(r.status_code)

    monkeypatch.setattr(script, "ver", aviso_trucho_y_ver)
    monkeypatch.setattr(script.time, "sleep", lambda _segundos: None)
    assert script.modo_url(_args(minutos=0.002), cliente=demo_que_cobra) == 2
    assert rechazos == [401]
    with sesion() as s:
        assert s.query(Reserva).one().estado == "retenida"


def test_url_sin_link_de_pago_lo_dice_y_termina(cliente, capsys):
    # El demo sin RESERVAS_DEMO_COBRA: la seña es simulada y no hay link.
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    assert _script().modo_url(_args(), cliente=cliente) == 1
    salida = capsys.readouterr().out
    assert "No hay link de pago. Lo que dice la API:" in salida
    assert "negocio de demostración no se cobra" in salida


def test_url_tiene_que_ser_https(capsys):
    assert _script().modo_url(_args(url="http://localhost:8000")) == 1
    assert "tiene que ser la dirección https" in capsys.readouterr().out
