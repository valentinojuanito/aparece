"""Día 7: la agenda del negocio (GET /api/reservas/negocios/{id}/agenda).

Hoy y mañana en hora de Argentina, sin datos personales (solo la inicial), el demo sin clave y un negocio real solo con
ADMIN_CLAVE. Solo lee: nada de esto confirma, retiene ni cancela.
"""

import csv
import io
import secrets
import sqlite3
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.db import sesion
from app.reservas import agenda, disponibilidad, semilla
from app.reservas.disponibilidad import armar_horario_id
from app.reservas.modelos import Pago, Reserva

from . import ayudas as A
from .ayudas import MARTES, MIERCOLES, bsas

AHORA = bsas(MARTES, "10:00")
CLAVE = "clave-larga-del-panel-de-reservas-0001"
PANEL = {"X-Clave": CLAVE}
TEL = "11 5555-1234"
EMAIL = "juana.prueba@example.com"
DEMO = "consultorio-demo"


@pytest.fixture()
def demo(cliente, monkeypatch):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    return cliente


def _reservar(cliente, servicio="demo-limpieza", recurso="demo-dra-ana", dia=MIERCOLES, hora="9:00", **cambios):
    pedido = {"horario_id": armar_horario_id(servicio, recurso, bsas(dia, hora)), "nombre": "Juana Prueba",
              "telefono": TEL, "email": EMAIL, "via": "qr"} | cambios
    respuesta = cliente.post("/api/reservas/reservas", json=pedido)
    assert respuesta.status_code == 201, respuesta.text
    return respuesta.json()


def _agenda(cliente, negocio=DEMO, headers=None, **params):
    return cliente.get(f"/api/reservas/negocios/{negocio}/agenda", params=params, headers=headers or {})


def _turnos(datos):
    return [t for dia in datos["dias"] for t in dia["turnos"]]


def _real(s, id_="estetica-real"):
    n = A.negocio(s, nombre="Estética Real", id=id_)
    rec = A.recurso(s, n, nombre="Sofía", horario=[(tuple(range(7)), "0:00", "23:55")], id=f"{id_}-rec")
    sv = A.servicio(s, n, nombre="Limpieza facial", duracion=30, id=f"{id_}-sv")
    s.commit()
    return n, rec, sv


def _a_mano(s, sv, rec, inicio, nombre="Juana Prueba", **datos):
    r = A.reserva(sv, rec, inicio, **datos)
    r.cliente_nombre = nombre
    r.origen, r.via = datos.pop("origen", "web"), "qr"
    s.add(r)
    s.flush()
    return r


# --- Qué se ve ---


def test_el_demo_se_ve_sin_clave_con_la_reserva_de_la_web(demo):
    hecha = _reservar(demo)
    respuesta = _agenda(demo)
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.headers["cache-control"] == "no-store"
    datos = respuesta.json()
    assert datos["demo"] is True and datos["con_clave"] is False
    assert any("demostración" in aviso for aviso in datos["avisos"])
    assert [d["nombre"] for d in datos["dias"]] == ["Hoy, martes 15 de diciembre", "Mañana, miércoles 16 de diciembre"]
    [turno] = _turnos(datos)
    assert turno == {
        "reserva_id": None, "dia": "2026-12-16", "hora": "09:00", "hora_fin": "09:45", "servicio": "Limpieza",
        "profesional": turno["profesional"], "estado": "confirmada", "sena": 0, "sena_pagada": False, "canal": "web",
        "via": "qr", "inicial": "J.", "termino": False,
        "se_puede_deshacer": False, "se_puede_recordar": False, "se_puede_llamar": False,
        "recordatorio_abierto": None,
        "de_la_lista_de_espera": False, "para_revisar": False, "es_feriado": False,
        "ejemplo_de_recordatorio": turno["ejemplo_de_recordatorio"]}
    assert turno["ejemplo_de_recordatorio"].startswith("https://wa.me/?text=%28Ejemplo%20")
    assert turno["profesional"].startswith("Dra. Ana")
    assert hecha["reserva_id"] not in respuesta.text


def test_la_agenda_no_tiene_datos_personales_ni_el_codigo(demo):
    codigo = secrets.token_urlsafe(24)
    hecha = _reservar(demo, codigo=codigo)
    for headers in ({}, PANEL):
        # Sin el número de reserva: es hexadecimal al azar y alguna vez trae un «5555» o un «1234» propio.
        texto = _agenda(demo, headers=headers).text.replace(hecha["reserva_id"], "")
        for dato in ("Juana", "Prueba", "5555", "1234", "juana", "example.com", "telefono", "email",
                     codigo, "codigo"):
            assert dato not in texto, dato
    con_clave = _agenda(demo, headers=PANEL).json()
    assert _turnos(con_clave)[0]["reserva_id"] == hecha["reserva_id"]
    for formato in ("csv", "csv_ar"):
        planilla = _agenda(demo, headers=PANEL, formato=formato).text
        for dato in ("Juana", "5555", "example.com", codigo, hecha["reserva_id"]):
            assert dato not in planilla, dato


def test_un_negocio_real_pide_la_clave(demo, monkeypatch):
    with sesion() as s:
        _real(s)
    assert _agenda(demo, "estetica-real").status_code == 401
    assert _agenda(demo, "estetica-real", headers={"X-Clave": "otra" * 10}).status_code == 401
    datos = _agenda(demo, "estetica-real", headers=PANEL).json()
    assert datos["demo"] is False and datos["con_clave"] is True and datos["avisos"] == []
    # Sin clave, un negocio que no existe da lo mismo que uno real: no se puede averiguar qué ids existen.
    assert _agenda(demo, "no-existe").status_code == 401
    assert _agenda(demo, "no-existe", headers=PANEL).status_code == 404
    monkeypatch.setenv("ADMIN_CLAVE", "corta")
    assert _agenda(demo, "estetica-real", headers=PANEL).status_code == 503
    # El demo se sigue viendo sin clave aunque ADMIN_CLAVE no sirva.
    assert _agenda(demo).status_code == 200
    monkeypatch.delenv("ADMIN_CLAVE")
    assert _agenda(demo, "estetica-real").status_code == 503
    assert _agenda(demo).status_code == 200


def test_con_una_clave_equivocada_tampoco_se_ve_el_demo(demo):
    assert _agenda(demo, headers={"X-Clave": "otra" * 10}).status_code == 401


def test_el_csv_pide_la_clave_aunque_sea_el_demo(demo):
    _reservar(demo)
    assert _agenda(demo, formato="csv").status_code == 401
    respuesta = _agenda(demo, headers=PANEL, formato="csv")
    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"].startswith("text/csv")
    assert 'filename="agenda-2026-12-15.csv"' in respuesta.headers["content-disposition"]
    filas = list(csv.DictReader(io.StringIO(respuesta.text)))
    assert filas == [{"dia": "2026-12-16", "hora": "09:00", "hora_fin": "09:45", "servicio": "Limpieza",
                      "profesional": filas[0]["profesional"], "estado": "confirmada", "sena": "0",
                      "sena_pagada": "no", "canal": "web", "via": "qr", "inicial": "J."}]
    excel = _agenda(demo, headers=PANEL, formato="csv_ar").content.decode("utf-8")
    assert excel.startswith("\ufeffdia;hora;")
    assert "2026-12-16;09:00;09:45;Limpieza;" in excel


def test_parametros_de_mas_dan_422(demo):
    respuesta = _agenda(demo, telefono="1155551234")
    assert respuesta.status_code == 422
    assert "1155551234" not in respuesta.text
    assert _agenda(demo, formato="pdf").status_code == 422


def test_la_estetica_demo_tambien_se_ve_sin_clave(demo):
    datos = _agenda(demo, "estetica-demo").json()
    assert datos["negocio"] == "Estética Demo" and datos["demo"] is True


# --- Estados ---


def test_estados_sena_paga_y_vencidas(demo):
    with sesion() as s:
        n, rec, sv = _real(s)
        manana = bsas(MIERCOLES, "10:00")
        pagada = _a_mano(s, sv, rec, manana, estado="confirmada")
        pagada.sena = 3000
        s.add(Pago(reserva_id=pagada.id, negocio_id=n.id, monto=3000, estado="aprobado", mp_payment_id="1"))
        _a_mano(s, sv, rec, manana + timedelta(hours=1), estado="retenida", vence=AHORA + timedelta(minutes=10))
        # Una retenida cuyo plazo ya pasó se ve vencida: no se muestra, igual que una vencida.
        _a_mano(s, sv, rec, manana + timedelta(hours=2), estado="retenida", vence=AHORA - timedelta(minutes=1))
        _a_mano(s, sv, rec, manana + timedelta(hours=3), estado="vencida", vence=AHORA - timedelta(hours=1))
        _a_mano(s, sv, rec, manana + timedelta(hours=4), estado="cancelada")
        _a_mano(s, sv, rec, bsas(MARTES, "8:00"), estado="asistio")
        s.commit()
    turnos = _turnos(_agenda(demo, "estetica-real", headers=PANEL).json())
    assert [(t["hora"], t["estado"], t["sena_pagada"], t["termino"]) for t in turnos] == [
        ("08:00", "asistio", False, True), ("10:00", "confirmada", True, False), ("11:00", "retenida", False, False),
        ("14:00", "cancelada", False, False)]


def test_numeros_del_dia_son_los_de_las_metricas(demo):
    _reservar(demo)
    _reservar(demo, hora="10:00", telefono="11 5555-9999", via="instagram")
    datos = _agenda(demo).json()
    metricas = demo.get("/api/reservas/admin/metricas", headers=PANEL,
                        params={"desde": "2026-12-15", "hasta": "2026-12-15", "negocio_id": DEMO,
                                "incluir_demo": "1"}).json()
    total = next(f for f in metricas["totales"] if f["de_prueba"])
    assert datos["hoy"] == {clave: total[clave] for clave in datos["hoy"]}
    assert datos["hoy"]["reservas"] == 2 and datos["hoy"]["visitas"] == 0


# --- Medianoche en Argentina ---


@pytest.mark.parametrize("ahora, hoy, manana", [
    # 23:59 de Argentina es 02:59 UTC del día siguiente: sigue siendo «hoy» el martes.
    (bsas(MARTES, "23:59"), "2026-12-15", "2026-12-16"),
    (bsas(MIERCOLES, "0:00"), "2026-12-16", "2026-12-17"),
])
def test_hoy_y_manana_son_dias_de_argentina(demo, monkeypatch, ahora, hoy, manana):
    with sesion() as s:
        _, rec, sv = _real(s)
        for momento in ("23:30", "23:55"):
            _a_mano(s, sv, rec, bsas(MARTES, momento))
        for dia in (MIERCOLES, A.JUEVES, A.VIERNES):
            _a_mano(s, sv, rec, bsas(dia, "0:00"))
            _a_mano(s, sv, rec, bsas(dia, "23:30"))
        s.commit()
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: ahora)
    datos = _agenda(demo, "estetica-real", headers=PANEL).json()
    assert [d["fecha"] for d in datos["dias"]] == [hoy, manana]
    for dia in datos["dias"]:
        assert {t["dia"] for t in dia["turnos"]} <= {dia["fecha"]}
    vistos = [(t["dia"], t["hora"]) for t in _turnos(datos)]
    esperados = {"2026-12-15": [("2026-12-15", "23:30"), ("2026-12-15", "23:55")],
                 "2026-12-16": [("2026-12-16", "00:00"), ("2026-12-16", "23:30")],
                 "2026-12-17": [("2026-12-17", "00:00"), ("2026-12-17", "23:30")]}
    assert vistos == esperados[hoy] + esperados[manana]
    assert datos["ahora"] == ahora.strftime("%H:%M")


# --- Acciones (con la clave, en las rutas del panel) ---


def test_con_la_clave_se_marca_la_asistencia_y_se_cancela(demo, monkeypatch):
    hecha = _reservar(demo)
    otra = _reservar(demo, hora="11:00", telefono="11 5555-9999")
    [primero, segundo] = _turnos(_agenda(demo, headers=PANEL).json())
    assert (primero["reserva_id"], segundo["reserva_id"]) == (hecha["reserva_id"], otra["reserva_id"])
    cancelada = demo.post(f"/api/reservas/admin/reservas/{segundo['reserva_id']}/cancelacion", headers=PANEL)
    assert cancelada.status_code == 200 and cancelada.json()["estado"] == "cancelada"
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(MIERCOLES, "9:50"))
    [primero, segundo] = _turnos(_agenda(demo, headers=PANEL).json())
    assert primero["termino"] is True and segundo["estado"] == "cancelada"
    marcada = demo.post(f"/api/reservas/admin/reservas/{primero['reserva_id']}/asistencia", headers=PANEL,
                        json={"estado": "asistio"})
    assert marcada.status_code == 200
    assert _turnos(_agenda(demo).json())[0]["estado"] == "asistio"


def test_ver_la_agenda_no_cambia_nada(demo):
    _reservar(demo, servicio="demo-consulta")
    with sesion() as s:
        antes = [(r.id, r.estado, r.actualizado) for r in s.scalars(select(Reserva))]
    for headers in ({}, PANEL):
        _agenda(demo, headers=headers)
    with sesion() as s:
        assert [(r.id, r.estado, r.actualizado) for r in s.scalars(select(Reserva))] == antes


@pytest.mark.parametrize("donde", ["es_demo", "ver"])
def test_con_la_base_ocupada_da_503_y_no_un_500(demo, monkeypatch, donde):
    """También al mirar si es el demo, antes de pedir la clave: la página reintenta sola a los 15 segundos."""
    def ocupada(*_, **__):
        error = sqlite3.OperationalError("database is locked")
        error.sqlite_errorcode, error.sqlite_errorname = 5, "SQLITE_BUSY"
        raise OperationalError("SELECT …", {}, error)

    monkeypatch.setattr(agenda, donde, ocupada)
    respuesta = _agenda(demo)
    assert respuesta.status_code == 503 and respuesta.headers["retry-after"] == "2"
    assert "SELECT" not in respuesta.text
