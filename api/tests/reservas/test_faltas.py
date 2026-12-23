"""La tasa de faltas del negocio, lo que dijo el dueño antes de empezar, los turnos sin marcar y deshacer una marca.

Todo sale de la asistencia que ya se marcaba («vino» o «faltó»). Nada de esto confirma una reserva nueva ni la cobra.
"""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db import sesion
from app.reservas import disponibilidad, faltas, semilla
from app.reservas.modelos import Negocio, Reserva

from . import ayudas as A
from .ayudas import LUNES, bsas

CLAVE = "clave-larga-del-panel-de-reservas-0001"
PANEL = {"X-Clave": CLAVE}
# Alta el lunes 14/12: la semana 1 va del 14 al 20 y la 4, del 4 al 10 de enero. «Ahora» es el sábado 9/1.
ALTA = bsas(LUNES, "11:00")
AHORA = bsas(LUNES + timedelta(days=26), "10:00")


@pytest.fixture()
def panel(cliente, monkeypatch):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setattr("app.reservas.reservas._ahora", lambda: AHORA)
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    return cliente


def armar(s, id_="consultorio-real", **datos):
    n = A.negocio(s, id=id_, creado=ALTA, **datos)
    rec = A.recurso(s, n, id=f"{id_}-rec")
    sv = A.servicio(s, n, id=f"{id_}-sv")
    s.commit()
    return n, rec, sv


def turnos(s, sv, rec, dia, vino=0, falto=0, confirmada=0, hora="9:00"):
    """Turnos de ese día, uno atrás del otro. Devuelve los ids."""
    ids = []
    for numero, estado in enumerate(["asistio"] * vino + ["ausente"] * falto + ["confirmada"] * confirmada):
        r = A.reserva(sv, rec, bsas(dia, hora) + timedelta(minutes=30 * numero), estado=estado)
        r.origen = "web"
        s.add(r)
        s.flush()
        ids.append(r.id)
    s.commit()
    return ids


def llave_del_dueno(cliente, negocio_id):
    respuesta = cliente.post(f"/api/reservas/admin/negocios/{negocio_id}/agenda/link", headers=PANEL)
    assert respuesta.status_code in (200, 201), respuesta.text
    return {"X-Agenda": respuesta.json()["llave"]}


def agenda(cliente, headers, negocio_id="consultorio-real"):
    respuesta = cliente.get(f"/api/reservas/negocios/{negocio_id}/agenda", headers=headers)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()


# --- La tasa ---


def test_con_9_turnos_marcados_no_hay_tasa_y_con_10_si(panel):
    with sesion() as s:
        _, rec, sv = armar(s)
        turnos(s, sv, rec, LUNES, vino=6, falto=3, confirmada=4)
    headers = llave_del_dueno(panel, "consultorio-real")
    primera = agenda(panel, headers)["faltas"]["semanas"][0]
    assert (primera["marcados"], primera["ausente"], primera["porcentaje"]) == (9, 3, None)
    with sesion() as s:
        sv, rec = s.get(type(sv), sv.id), s.get(type(rec), rec.id)
        turnos(s, sv, rec, LUNES + timedelta(days=6), vino=1)
    primera = agenda(panel, headers)["faltas"]["semanas"][0]
    assert (primera["marcados"], primera["ausente"], primera["porcentaje"]) == (10, 3, 30.0)
    assert faltas.MINIMO_MARCADOS == 10


def test_las_semanas_se_cuentan_desde_el_alta_por_el_dia_del_turno(panel):
    with sesion() as s:
        n, rec, sv = armar(s, faltas_de_cada_10=3)
        turnos(s, sv, rec, LUNES + timedelta(days=6), vino=5, falto=5)  # último día de la semana 1
        turnos(s, sv, rec, LUNES + timedelta(days=7), vino=2)           # primero de la semana 2
        turnos(s, sv, rec, LUNES + timedelta(days=21), vino=9, falto=1)  # primero de la semana 4
        cuenta = faltas.calcular(s, [s.get(Negocio, n.id)], AHORA)[n.id]
    assert [(x.semana, x.desde, x.hasta, x.marcados, x.porcentaje, x.en_curso) for x in cuenta.semanas] == [
        (1, "2026-12-14", "2026-12-20", 10, 50.0, False), (2, "2026-12-21", "2026-12-27", 2, None, False),
        (3, "2026-12-28", "2027-01-03", 0, None, False), (4, "2027-01-04", "2027-01-10", 10, 10.0, True)]
    assert cuenta.semana_del_alta == cuenta.semanas[0] and cuenta.semana_4 == cuenta.semanas[3]
    assert cuenta.segun_el_negocio == 3 and cuenta.minimo == 10


def test_antes_de_la_semana_4_no_hay_con_que_comparar(panel):
    with sesion() as s:
        n, _, _ = armar(s)
        cuenta = faltas.calcular(s, [s.get(Negocio, n.id)], ALTA + timedelta(days=20))[n.id]
        recien = faltas.calcular(s, [s.get(Negocio, n.id)], ALTA)[n.id]
    assert len(cuenta.semanas) == 3 and cuenta.semana_4 is None
    assert len(recien.semanas) == 1 and recien.segun_el_negocio is None


def test_la_semana_cambia_a_la_medianoche_de_argentina(panel):
    with sesion() as s:
        n, rec, sv = armar(s)
        turnos(s, sv, rec, LUNES + timedelta(days=6), vino=1, hora="23:30")  # en UTC ya es el día siguiente
        cuenta = faltas.calcular(s, [s.get(Negocio, n.id)], AHORA)[n.id]
    assert [x.marcados for x in cuenta.semanas] == [1, 0, 0, 0]


def test_en_las_metricas_van_los_reales_y_no_el_demo_ni_los_de_prueba(panel):
    with sesion() as s:
        semilla.sembrar(s)
        _, rec, sv = armar(s, faltas_de_cada_10=4)
        turnos(s, sv, rec, LUNES, vino=8, falto=2)
        _, rec, sv = armar(s, "de-prueba", prueba=True)
        turnos(s, sv, rec, LUNES, vino=10)
    datos = panel.get("/api/reservas/admin/metricas", headers=PANEL).json()
    assert [(f["negocio_id"], f["de_prueba"], f["segun_el_negocio"]) for f in datos["faltas"]] == [
        ("consultorio-real", False, 4)]
    # Son desde el alta, no del rango que se pidió para lo demás.
    datos = panel.get("/api/reservas/admin/metricas", headers=PANEL,
                      params={"desde": "2027-01-08", "hasta": "2027-01-08"}).json()
    assert datos["faltas"][0]["semana_del_alta"]["porcentaje"] == 20.0
    con_demo = panel.get("/api/reservas/admin/metricas", headers=PANEL, params={"incluir_demo": "1"}).json()
    assert {f["negocio_id"]: f["de_prueba"] for f in con_demo["faltas"]} == {
        "consultorio-real": False, "de-prueba": True, "consultorio-demo": True, "estetica-demo": True, "dental-demo": True,
        "sonrisas-demo": True}


def test_la_tasa_no_sale_sin_llave_ni_en_la_planilla(panel):
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    sin_clave = agenda(panel, {}, "consultorio-demo")
    assert (sin_clave["faltas"], sin_clave["ayer_sin_marcar"], sin_clave["anteriores"]) == (None, None, [])
    planilla = panel.get("/api/reservas/admin/metricas", headers=PANEL, params={"formato": "csv"}).text
    assert "segun_el_negocio" not in planilla and "faltas" not in planilla


# --- Lo que quedó sin marcar ---


def test_los_turnos_de_ayer_sin_marcar_y_los_de_la_semana(panel):
    ayer, hoy = LUNES + timedelta(days=25), LUNES + timedelta(days=26)
    with sesion() as s:
        _, rec, sv = armar(s)
        turnos(s, sv, rec, ayer, vino=1, confirmada=2)
        cancelada, = turnos(s, sv, rec, ayer, confirmada=1, hora="15:00")
        s.get(Reserva, cancelada).estado = "cancelada"
        s.commit()
        turnos(s, sv, rec, hoy, confirmada=1, hora="9:00")   # hoy, ya terminó: se marca abajo, no cuenta como ayer
        turnos(s, sv, rec, hoy - timedelta(days=7), confirmada=1)
        turnos(s, sv, rec, hoy - timedelta(days=8), confirmada=1)  # más vieja: ya no se muestra
    datos = agenda(panel, llave_del_dueno(panel, "consultorio-real"))
    assert datos["ayer_sin_marcar"] == 2
    assert [(t["dia"], t["estado"]) for t in datos["anteriores"]] == [
        ("2027-01-02", "confirmada"), ("2027-01-08", "confirmada"), ("2027-01-08", "confirmada")]
    assert all(t["termino"] and t["reserva_id"] for t in datos["anteriores"])


def test_lo_que_se_agrego_a_la_agenda_no_trae_datos_de_la_persona(panel):
    with sesion() as s:
        _, rec, sv = armar(s)
        hoy = LUNES + timedelta(days=26)
        ids = turnos(s, sv, rec, hoy - timedelta(days=1), vino=1, confirmada=1) + turnos(s, sv, rec, hoy, confirmada=1)
        for id_ in ids:
            r = s.get(Reserva, id_)
            r.cliente_nombre, r.cliente_telefono = "Juana Prueba", "+5491155551234"
            r.cliente_email = "juana@example.com"
        s.commit()
    for headers in (llave_del_dueno(panel, "consultorio-real"), PANEL):
        texto = panel.get("/api/reservas/negocios/consultorio-real/agenda", headers=headers).text
        for id_ in ids:  # hexadecimal al azar: alguna vez trae un «5555» propio
            texto = texto.replace(id_, "")
        for dato in ("Juana", "Prueba", "5555", "1234", "juana", "example.com", "telefono", "email", "codigo"):
            assert dato not in texto, dato


def test_la_agenda_hace_la_cuenta_una_sola_vez_y_sin_llave_ninguna(panel, monkeypatch):
    """Se pide cada 15 segundos y lee todo lo marcado desde el alta."""
    from app.reservas import faltas, semilla

    with sesion() as s:
        semilla.sembrar(s)
        armar(s)
        s.commit()
    de_verdad, veces = faltas.calcular, []
    monkeypatch.setattr(faltas, "calcular", lambda *a, **k: veces.append(1) or de_verdad(*a, **k))
    assert agenda(panel, llave_del_dueno(panel, "consultorio-real"))["faltas"] is not None and len(veces) == 1
    assert agenda(panel, {}, "consultorio-demo")["faltas"] is None and len(veces) == 1


# --- Deshacer ---


def _mover(monkeypatch, cuando):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: cuando)
    monkeypatch.setattr("app.reservas.reservas._ahora", lambda: cuando)


@pytest.fixture()
def turno_pasado(panel):
    with sesion() as s:
        _, rec, sv = armar(s)
        id_, = turnos(s, sv, rec, LUNES + timedelta(days=25), confirmada=1)
    return id_


def _ruta(id_, que="", negocio_id="consultorio-real"):
    return f"/api/reservas/negocios/{negocio_id}/agenda/reservas/{id_}/asistencia{que}"


def test_el_dueno_deshace_una_marca_y_la_corrige(panel, turno_pasado, monkeypatch):
    headers = llave_del_dueno(panel, "consultorio-real")
    assert panel.post(_ruta(turno_pasado), headers=headers, json={"estado": "ausente"}).status_code == 200
    marcado, = agenda(panel, headers)["anteriores"]
    assert (marcado["estado"], marcado["se_puede_deshacer"]) == ("ausente", True)
    _mover(monkeypatch, AHORA + timedelta(minutes=5))
    respuesta = panel.post(_ruta(turno_pasado, "/deshacer"), headers=headers)
    assert respuesta.status_code == 200 and respuesta.json()["estado"] == "confirmada", respuesta.text
    with sesion() as s:
        r = s.get(Reserva, turno_pasado)
        assert (r.asistencia_marcada, r.asistencia_deshecha) == (AHORA, AHORA + timedelta(minutes=5))
    # Otra vez es un reintento: no cambia nada, tampoco la hora.
    _mover(monkeypatch, AHORA + timedelta(minutes=9))
    assert panel.post(_ruta(turno_pasado, "/deshacer"), headers=headers).json()["estado"] == "confirmada"
    assert panel.post(_ruta(turno_pasado), headers=headers, json={"estado": "asistio"}).json()["estado"] == "asistio"
    with sesion() as s:
        r = s.get(Reserva, turno_pasado)
        assert (r.asistencia_marcada, r.asistencia_deshecha) == (AHORA + timedelta(minutes=9), AHORA + timedelta(minutes=5))


def test_se_deshace_hasta_las_24_horas(panel, turno_pasado, monkeypatch):
    ruta = f"/api/reservas/admin/reservas/{turno_pasado}/asistencia"
    assert panel.post(ruta, headers=PANEL, json={"estado": "asistio"}).status_code == 200
    _mover(monkeypatch, AHORA + timedelta(hours=24, seconds=1))
    respuesta = panel.post(f"{ruta}/deshacer", headers=PANEL)
    assert respuesta.status_code == 409 and "24 horas" in respuesta.json()["detail"]
    assert agenda(panel, PANEL)["anteriores"] == []
    _mover(monkeypatch, AHORA + timedelta(hours=24))
    assert agenda(panel, PANEL)["anteriores"][0]["se_puede_deshacer"] is True
    assert panel.post(f"{ruta}/deshacer", headers=PANEL).json()["estado"] == "confirmada"


def test_una_marca_de_antes_de_guardar_la_hora_no_se_deshace(panel, turno_pasado):
    with sesion() as s:
        s.get(Reserva, turno_pasado).estado = "asistio"
        s.commit()
    assert panel.post(f"/api/reservas/admin/reservas/{turno_pasado}/asistencia/deshacer", headers=PANEL).status_code == 409


@pytest.mark.parametrize("estado", ["cancelada", "vencida", "retenida"])
def test_deshacer_no_confirma_lo_que_no_estaba_marcado(panel, turno_pasado, estado):
    with sesion() as s:
        r = s.get(Reserva, turno_pasado)
        r.estado, r.vence, r.asistencia_marcada = estado, AHORA + timedelta(minutes=5), AHORA
        s.commit()
    assert panel.post(f"/api/reservas/admin/reservas/{turno_pasado}/asistencia/deshacer", headers=PANEL).status_code == 409
    with sesion() as s:
        assert s.scalar(select(Reserva.estado)) == estado


def test_deshacer_pide_la_llave_y_es_solo_de_su_negocio(panel, turno_pasado):
    with sesion() as s:
        armar(s, "otro-negocio")
    otro = llave_del_dueno(panel, "otro-negocio")
    propia = llave_del_dueno(panel, "consultorio-real")
    panel.post(_ruta(turno_pasado), headers=propia, json={"estado": "asistio"})
    assert panel.post(_ruta(turno_pasado, "/deshacer")).status_code == 401
    assert panel.post(_ruta(turno_pasado, "/deshacer"), headers=otro).status_code == 401
    assert panel.post(_ruta(turno_pasado, "/deshacer", "otro-negocio"), headers=otro).status_code == 404
    assert panel.post(f"/api/reservas/admin/reservas/{turno_pasado}/asistencia/deshacer").status_code == 401
    with sesion() as s:
        assert s.get(Reserva, turno_pasado).estado == "asistio"


# --- Lo que dijo el dueño, en el alta ---


def test_lo_que_dijo_el_dueno_se_carga_en_el_alta_y_se_edita(panel):
    from .test_alta import BASE, _crear, _para_editar

    ficha = _crear(panel)
    assert ficha["faltas_de_cada_10"] is None
    r = panel.put(f"{BASE}/{ficha['negocio_id']}", json=_para_editar(ficha, faltas_de_cada_10=3), headers=PANEL)
    assert r.status_code == 200 and r.json()["faltas_de_cada_10"] == 3, r.text
    assert agenda(panel, PANEL, ficha["negocio_id"])["faltas"]["segun_el_negocio"] == 3
    assert _crear(panel, nombre="Otro consultorio", faltas_de_cada_10=0)["faltas_de_cada_10"] == 0


@pytest.mark.parametrize("valor", [-1, 11, 2.5, "3", "unos 3", True])
def test_lo_que_dijo_el_dueno_es_un_numero_de_0_a_10(panel, valor):
    from .test_alta import BASE, datos

    assert panel.post(BASE, json=datos(faltas_de_cada_10=valor), headers=PANEL).status_code == 422
