"""El alta de un negocio real (alta.py y /api/reservas/admin/negocios): lo hace Aparecé con ADMIN_CLAVE.

El id sale legible del nombre y no cambia nunca; el negocio nace activo, sin demo ni prueba y sin Mercado Pago; editar
no borra nada ni cambia una reserva ya hecha; desactivar lo saca de lo público y sus turnos siguen en su agenda.
"""

import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import alta, bloqueos, catalogo, disponibilidad, llave_agenda, mensajes, reservas, semilla
from app.reservas.disponibilidad import armar_horario_id
from app.reservas.modelos import Excepcion, Negocio, Recurso, Regla, Reserva, Servicio

from . import ayudas as A
from .ayudas import JUEVES, LUNES, MARTES, MIERCOLES, VIERNES, bsas

AHORA = A.AHORA
CLAVE = "clave-larga-del-panel-de-reservas-0001"
PANEL = {"X-Clave": CLAVE}
BASE = "/api/reservas/admin/negocios"
SEMANA = [{"dia": dia, "desde": desde, "hasta": hasta} for dia in range(5)
          for desde, hasta in (("09:00", "13:00"), ("15:00", "18:00"))]


def datos(**cambios) -> dict:
    return {"nombre": "Consultorio Dra. Pérez", "rubro": "odontologia", "zona": "La Plata",
            "direccion": "Calle 7 N.º 1234", "direccion_publica": True, "telefono": "221 555-1234",
            "email": "turnos@ejemplo.com.ar",
            "profesionales": [{"nombre": "Dra. Pérez", "horario": SEMANA}],
            "servicios": [{"nombre": "Limpieza", "duracion_minutos": 30, "precio": 20000, "sena": 0},
                          {"nombre": "Consulta", "duracion_minutos": 45, "precio": None, "sena": 5000}],
            "cierres": []} | cambios


@pytest.fixture()
def panel(cliente, monkeypatch):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    return cliente


def _crear(panel, **cambios) -> dict:
    r = panel.post(BASE, json=datos(**cambios), headers=PANEL)
    assert r.status_code == 201, r.text
    return r.json()


def _para_editar(ficha: dict, **cambios) -> dict:
    campos = ("nombre", "rubro", "zona", "direccion", "direccion_publica", "telefono", "email", "profesionales",
              "servicios")
    return {c: ficha[c] for c in campos} | cambios


def _horas(panel, negocio, servicio, dia) -> list[str]:
    r = panel.get(f"/api/reservas/negocios/{negocio}/horarios",
                  params={"servicio_id": servicio, "desde": dia.isoformat(), "hasta": dia.isoformat()})
    assert r.status_code == 200, r.text
    return [h["inicio"][11:16] for h in r.json()["horarios"]]


def _con_telefono(s, reserva):
    reserva.cliente_telefono = "+5491155550000"  # como lo guarda la app: así se puede ver con el teléfono
    s.commit()
    return reserva


# --- El id ---


@pytest.mark.parametrize(("nombre", "esperado"), [
    ("Consultorio Dra. Pérez", "consultorio-dra-perez"),
    ("  Ñandú & Asociados — Estética  ", "nandu-asociados-estetica"),
    ("KINESIOLOGÍA  güemes 24", "kinesiologia-guemes-24"),
    ("Centro de Kinesiología y Rehabilitación Integral", "centro-de-kinesiologia"),  # corta en una palabra, sin el «y» del final
    ("Supercalifragilisticoespialidoso Odontología", "supercalifragilisticoespialidoso"),
    ("¡¡!!", "negocio"), ("東京", "negocio")])
def test_el_id_se_arma_legible_desde_el_nombre(nombre, esperado):
    assert alta.id_desde_nombre(nombre) == esperado
    assert disponibilidad.es_id(esperado)


def test_el_id_repetido_lleva_sufijo(panel):
    assert _crear(panel)["negocio_id"] == "consultorio-dra-perez"
    libre = panel.get("/api/reservas/admin/id-de-negocio", params={"nombre": "Consultorio Dra Perez"}, headers=PANEL)
    assert libre.json() == {"negocio_id": "consultorio-dra-perez-2"}
    assert _crear(panel)["negocio_id"] == "consultorio-dra-perez-2"
    assert _crear(panel)["negocio_id"] == "consultorio-dra-perez-3"


def test_un_id_largo_repetido_entra_en_32(panel):
    primero = _crear(panel, nombre="Supercalifragilisticoespialidoso")["negocio_id"]
    segundo = _crear(panel, nombre="Supercalifragilisticoespialidoso")["negocio_id"]
    assert primero != segundo and segundo.endswith("-2") and len(segundo) <= 32


def test_el_id_se_puede_corregir_antes_de_guardar_y_despues_no(panel):
    ficha = _crear(panel, id="dra-perez")
    assert ficha["negocio_id"] == "dra-perez"
    repetido = panel.post(BASE, json=datos(id="dra-perez", nombre="Otra Dra. Pérez"), headers=PANEL)
    assert repetido.status_code == 409 and "dra-perez" in repetido.json()["detail"]
    cambio = panel.put(f"{BASE}/dra-perez", json=_para_editar(ficha, id="otro-id"), headers=PANEL)
    assert cambio.status_code == 422
    assert panel.get(f"{BASE}/dra-perez", headers=PANEL).status_code == 200


@pytest.mark.parametrize("malo", ["ab", "Dra-Perez", "dra perez", "-dra", "dra--perez", "drá-perez", "x" * 33,
                                  "consultorio-demo", "estetica-demo"])
def test_un_id_mal_escrito_o_del_demo_no_entra(panel, malo):
    assert panel.post(BASE, json=datos(id=malo), headers=PANEL).status_code == 422


# --- La clave ---


def test_sin_la_clave_no_se_ve_ni_se_crea_nada(panel, monkeypatch):
    pedidos = [("GET", BASE, None), ("POST", BASE, datos()), ("GET", f"{BASE}/x", None),
               ("PUT", f"{BASE}/x", datos()), ("POST", f"{BASE}/x/estado", {"activo": False}),
               ("GET", "/api/reservas/admin/id-de-negocio?nombre=x", None)]
    for metodo, ruta, cuerpo in pedidos:
        assert panel.request(metodo, ruta, json=cuerpo).status_code == 401, ruta
        assert panel.request(metodo, ruta, json=cuerpo, headers={"X-Clave": "otra" * 10}).status_code == 401, ruta
    monkeypatch.delenv("ADMIN_CLAVE")
    for metodo, ruta, cuerpo in pedidos:
        assert panel.request(metodo, ruta, json=cuerpo, headers=PANEL).status_code == 503, ruta
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Negocio)) == 0


# --- Cómo nace ---


def test_un_negocio_nuevo_nace_activo_real_y_sin_mercado_pago(panel):
    ficha = _crear(panel)
    with sesion() as s:
        n = s.get(Negocio, ficha["negocio_id"])
        assert (n.activo, n.demo, n.prueba, n.mp_user_id, n.agenda_huella) == (True, False, False, None, None)
        assert n.email == "turnos@ejemplo.com.ar"
        assert s.scalar(select(func.count()).select_from(Regla)) == 10
    assert ficha["activo"] is True and ficha["mp_conectado"] is False and ficha["tiene_link"] is False


def test_se_marca_de_prueba_y_solo_cambia_si_se_manda(panel):
    """Lo marca Aparecé desde el alta, para probar «Recordar» antes de abrir los negocios reales."""
    ficha = _crear(panel, id="mi-prueba", prueba=True)
    nid = ficha["negocio_id"]
    assert ficha["prueba"] is True
    assert _crear(panel, id="mi-prueba", prueba=True)["negocio_id"] == nid  # el mismo pedido otra vez
    assert panel.post(BASE, json=datos(id="mi-prueba", prueba=False), headers=PANEL).status_code == 409
    for cambio, queda in (({}, True), ({"prueba": False}, False), ({}, False), ({"prueba": True}, True)):
        r = panel.put(f"{BASE}/{nid}", json=_para_editar(ficha, **cambio), headers=PANEL)
        assert r.status_code == 200 and r.json()["prueba"] is queda, r.text


def test_atiende_los_feriados_nace_en_no_y_solo_cambia_si_se_manda(panel):
    ficha = _crear(panel, id="sin-feriados")
    assert ficha["atiende_feriados"] is False
    for cambio, queda in (({}, False), ({"atiende_feriados": True}, True), ({}, True), ({"atiende_feriados": False}, False)):
        r = panel.put(f"{BASE}/sin-feriados", json=_para_editar(ficha, **cambio), headers=PANEL)
        assert r.status_code == 200 and r.json()["atiende_feriados"] is queda, r.text
    assert _crear(panel, id="con-feriados", atiende_feriados=True)["atiende_feriados"] is True
    # Mandar el mismo id con la casilla cambiada no es un reintento: es otro pedido.
    assert panel.post(BASE, json=datos(id="con-feriados", atiende_feriados=False), headers=PANEL).status_code == 409


def test_de_prueba_no_abre_los_cobros(panel, monkeypatch):
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    rutas = [f"{BASE}/{_crear(panel, id=i, prueba=p)['negocio_id']}/mercadopago/conexion"
             for i, p in (("real-uno", False), ("prueba-uno", True))]
    real, prueba = (panel.post(ruta, headers=PANEL) for ruta in rutas)
    assert real.status_code == prueba.status_code >= 400 and real.json() == prueba.json()


def test_sin_mercado_pago_el_servicio_con_sena_no_se_reserva_y_el_otro_si(panel):
    ficha = _crear(panel)
    nid = ficha["negocio_id"]
    publico = panel.get(f"/api/reservas/negocios/{nid}/servicios").json()
    assert {sv["nombre"]: sv["se_puede_reservar"] for sv in publico["servicios"]} == {
        "Limpieza": True, "Consulta": False}
    por_nombre = {sv["nombre"]: sv["id"] for sv in ficha["servicios"]}
    rec = ficha["profesionales"][0]["id"]

    def reservar(servicio):
        return panel.post("/api/reservas/reservas", json={
            "horario_id": armar_horario_id(por_nombre[servicio], rec, bsas(LUNES, "9:00")),
            "nombre": "Juana Prueba", "telefono": "11 5555-1234"})

    assert reservar("Consulta").status_code == 409
    hecha = reservar("Limpieza")
    assert hecha.status_code == 201 and hecha.json()["estado"] == "confirmada"


def test_el_horario_cortado_y_los_dias_cerrados(panel):
    ficha = _crear(panel, cierres=[{"desde": MIERCOLES.isoformat(), "hasta": JUEVES.isoformat()}])
    nid, limpieza = ficha["negocio_id"], ficha["servicios"][0]["id"]
    assert _horas(panel, nid, limpieza, LUNES) == [
        "09:00", "09:30", "10:00", "10:30", "11:00", "11:30", "12:00", "12:30",
        "15:00", "15:30", "16:00", "16:30", "17:00", "17:30"]
    assert _horas(panel, nid, limpieza, MIERCOLES) == [] and _horas(panel, nid, limpieza, JUEVES) == []
    assert _horas(panel, nid, limpieza, VIERNES) != []
    assert _horas(panel, nid, limpieza, A.SABADO) == []


def test_cada_profesional_con_su_horario(panel):
    ficha = _crear(panel, profesionales=[
        {"nombre": "Ana", "horario": [{"dia": 0, "desde": "09:00", "hasta": "10:00"}]},
        {"nombre": "Beto", "horario": [{"dia": 0, "desde": "10:00", "hasta": "11:00"}]}])
    r = panel.get(f"/api/reservas/negocios/{ficha['negocio_id']}/horarios",
                  params={"servicio_id": ficha["servicios"][0]["id"], "desde": LUNES.isoformat(),
                          "hasta": LUNES.isoformat()}).json()
    assert [(h["recurso"]["nombre"], h["inicio"][11:16]) for h in r["horarios"]] == [
        ("Ana", "09:00"), ("Ana", "09:30"), ("Beto", "10:00"), ("Beto", "10:30")]


def test_los_textos_se_limpian_y_la_descripcion_no_se_inventa(panel):
    ficha = _crear(panel, nombre="  Estética <b>Luz</b>\n ", zona="La  Plata")
    assert (ficha["nombre"], ficha["zona"]) == ("Estética bLuz/b", "La Plata")


@pytest.mark.parametrize("cambio", [
    {"nombre": "   "}, {"nombre": "x" * 121}, {"rubro": "astrologia"}, {"zona": ""}, {"email": None}, {"email": "no"},
    {"telefono": "llamame"}, {"servicios": []}, {"profesionales": []},
    {"servicios": [{"nombre": "A", "duracion_minutos": 7, "precio": None, "sena": 0}]},
    {"servicios": [{"nombre": "A", "duracion_minutos": 0, "precio": None, "sena": 0}]},
    {"servicios": [{"nombre": "A", "duracion_minutos": 30, "precio": -1, "sena": 0}]},
    {"servicios": [{"nombre": "A", "duracion_minutos": 30, "precio": 1000, "sena": 2000}]},
    {"servicios": [{"nombre": "A", "duracion_minutos": 30, "precio": None, "sena": 0},
                   {"nombre": "á", "duracion_minutos": 30, "precio": None, "sena": 0}]},
    {"servicios": [{"nombre": "A", "duracion_minutos": 30, "precio": None, "sena": 0, "motivo": "dolor"}]},
    {"profesionales": [{"nombre": "Ana", "horario": []}]},
    {"profesionales": [{"nombre": "Ana", "horario": [{"dia": 7, "desde": "09:00", "hasta": "10:00"}]}]},
    {"profesionales": [{"nombre": "Ana", "horario": [{"dia": 0, "desde": "10:00", "hasta": "09:00"}]}]},
    {"profesionales": [{"nombre": "Ana", "horario": [{"dia": 0, "desde": "09:03", "hasta": "10:00"}]}]},
    {"profesionales": [{"nombre": "Ana", "horario": [{"dia": 0, "desde": "09:00", "hasta": "11:00"},
                                                     {"dia": 0, "desde": "10:00", "hasta": "12:00"}]}]},
    {"cierres": [{"desde": "2026-12-20", "hasta": "2026-12-19"}]}, {"motivo": "dolor de muela"}, {"demo": True}])
def test_lo_que_no_vale_da_422_y_no_guarda_nada(panel, cambio):
    r = panel.post(BASE, json=datos(**cambio), headers=PANEL)
    assert r.status_code == 422, r.text
    assert "dolor" not in r.text
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Negocio)) == 0


# --- La dirección que no es pública ---


def test_la_direccion_no_publica_no_sale_en_ningun_lado(panel):
    ficha = _crear(panel, direccion="Diagonal 74 N.º 999", direccion_publica=False)
    nid = ficha["negocio_id"]
    assert ficha["direccion"] == "Diagonal 74 N.º 999" and ficha["direccion_publica"] is False
    assert "999" not in panel.get(f"/api/reservas/negocios/{nid}/servicios").text
    assert "999" not in panel.get("/api/reservas/negocios", params={"texto": "perez"}).text
    # Tampoco se averigua buscándola.
    assert catalogo.buscar_negocios(zona="diagonal").negocios == []
    assert catalogo.buscar_negocios(texto="999").negocios == []
    with sesion() as s:
        sv, rec = s.get(Servicio, ficha["servicios"][0]["id"]), s.get(Recurso, ficha["profesionales"][0]["id"])
        r = _con_telefono(s, A.reservar(s, sv, rec, bsas(LUNES, "9:00")))
        turno = mensajes.turno(reserva=r, negocio=s.get(Negocio, nid), servicio=sv, recurso=rec, sena_pagada=False)
    assert turno.negocio_direccion is None
    assert "999" not in reservas.ver_reserva(r.id, "11 5555-0000", ahora=AHORA).model_dump_json()


# --- Editar ---


def test_editar_no_cambia_una_reserva_ya_hecha(panel):
    """Conserva el servicio (con su nombre), la duración, el precio y la seña que tenía."""
    ficha = _crear(panel)
    nid, sv, rec = ficha["negocio_id"], ficha["servicios"][0], ficha["profesionales"][0]
    hecha = panel.post("/api/reservas/reservas", json={
        "horario_id": armar_horario_id(sv["id"], rec["id"], bsas(LUNES, "9:00")), "nombre": "Juana Prueba",
        "telefono": "11 5555-1234"}).json()
    antes = {c: hecha["servicio"][c] for c in ("id", "nombre", "duracion_minutos", "precio", "sena")}

    servicios = [sv | {"nombre": "Limpieza profunda", "duracion_minutos": 60, "precio": 50000, "sena": 9000}]
    r = panel.put(f"{BASE}/{nid}", json=_para_editar(ficha, servicios=servicios), headers=PANEL)
    assert r.status_code == 200, r.text
    assert [s_["nombre"] for s_ in r.json()["servicios"]] == ["Limpieza profunda"]
    assert [s_["nombre"] for s_ in panel.get(f"/api/reservas/negocios/{nid}/servicios").json()["servicios"]] == [
        "Limpieza profunda"]

    vista = panel.post(f"/api/reservas/reservas/{hecha['reserva_id']}/consulta",
                       json={"telefono": "11 5555-1234"}).json()
    assert {c: vista["servicio"][c] for c in antes} == antes
    assert vista["fin"] == hecha["fin"]
    with sesion() as s:
        reserva = s.get(Reserva, hecha["reserva_id"])
        turno = mensajes.turno(reserva=reserva, negocio=s.get(Negocio, nid), servicio=s.get(Servicio, sv["id"]),
                               recurso=s.get(Recurso, rec["id"]), sena_pagada=False)
    assert turno.servicio == "Limpieza"
    agenda = panel.get(f"/api/reservas/negocios/{nid}/agenda", headers=PANEL).json()
    assert [t["servicio"] for d in agenda["dias"] for t in d["turnos"]] == ["Limpieza"]


def test_una_reserva_de_antes_sin_el_nombre_guardado_muestra_el_del_servicio(base):
    with sesion() as s:
        n = A.negocio(s)
        rec, sv = A.recurso(s, n), A.servicio(s, n, nombre="Consulta")
        r = _con_telefono(s, A.reservar(s, sv, rec, bsas(LUNES, "9:00")))
        assert r.servicio_nombre == ""
    assert reservas.ver_reserva(r.id, "11 5555-0000", ahora=AHORA).servicio.nombre == "Consulta"


def test_editar_saca_y_suma_sin_borrar(panel):
    ficha = _crear(panel)
    nid = ficha["negocio_id"]
    consulta, ana = ficha["servicios"][1], ficha["profesionales"][0]
    with sesion() as s:
        A.reservar(s, s.get(Servicio, ficha["servicios"][0]["id"]), s.get(Recurso, ana["id"]), bsas(LUNES, "9:00"))
    nueva = {"nombre": "Dr. Nuevo", "horario": [{"dia": 1, "desde": "10:00", "hasta": "11:00"}]}
    r = panel.put(f"{BASE}/{nid}", headers=PANEL, json=_para_editar(
        ficha, servicios=[consulta, {"nombre": "Blanqueamiento", "duracion_minutos": 60, "precio": None, "sena": 0}],
        profesionales=[nueva], cierres=[{"desde": MARTES.isoformat(), "hasta": MARTES.isoformat()}]))
    assert r.status_code == 200, r.text
    editada = r.json()
    assert [(x["nombre"], x["id"] == consulta["id"]) for x in editada["servicios"]] == [
        ("Consulta", True), ("Blanqueamiento", False)]
    assert [x["nombre"] for x in editada["profesionales"]] == ["Dr. Nuevo"]
    assert [(c["desde"], c["hasta"]) for c in editada["cierres"]] == [(MARTES.isoformat(), MARTES.isoformat())]
    # Avisa del turno que queda con quien ya no atiende, y no lo toca.
    assert any("Dra. Pérez" in aviso and "1 turno" in aviso for aviso in editada["avisos"])
    with sesion() as s:
        assert s.get(Recurso, ana["id"]).activo is False
        assert s.get(Servicio, ficha["servicios"][0]["id"]).activo is False
        assert s.scalar(select(Reserva.estado)) == "confirmada"
    sin_cierre = panel.put(f"{BASE}/{nid}", headers=PANEL, json=_para_editar(
        editada, quitar_cierres=[editada["cierres"][0]["id"]])).json()
    assert sin_cierre["cierres"] == []


def test_un_negocio_cargado_con_sql_se_puede_abrir_aunque_le_falten_datos(panel):
    with sesion() as s:
        n = A.negocio(s, id="cargado-a-mano", rubro="canchas", zona="")
        A.recurso(s, n, horario=())
        for _ in range(2):
            A.servicio(s, n, nombre="Consulta")
        s.commit()
    r = panel.get(f"{BASE}/cargado-a-mano", headers=PANEL)
    assert r.status_code == 200, r.text
    assert (r.json()["email"], r.json()["rubro"], r.json()["profesionales"][0]["horario"]) == (None, "canchas", [])


def test_cambiar_el_horario_cambia_lo_que_se_ofrece(panel):
    ficha = _crear(panel)
    pro = ficha["profesionales"][0] | {"horario": [{"dia": 0, "desde": "10:00", "hasta": "11:00"}]}
    panel.put(f"{BASE}/{ficha['negocio_id']}", json=_para_editar(ficha, profesionales=[pro]), headers=PANEL)
    assert _horas(panel, ficha["negocio_id"], ficha["servicios"][0]["id"], LUNES) == ["10:00", "10:30"]


def test_editar_sin_mandar_la_categoria_no_la_borra(panel):
    """El panel no muestra la categoría de los servicios: los manda sin ese campo, y la que estaba cargada queda."""
    ficha = _crear(panel, servicios=[
        {"nombre": "Corte", "duracion_minutos": 30, "precio": 9000, "sena": 0, "categoria": "peluqueria"},
        {"nombre": "Limpieza", "duracion_minutos": 30, "precio": None, "sena": 0}])
    nid = ficha["negocio_id"]
    assert [x["categoria"] for x in ficha["servicios"]] == ["peluqueria", None]
    como_el_panel = [{campo: valor for campo, valor in x.items() if campo != "categoria"} for x in ficha["servicios"]]
    r = panel.put(f"{BASE}/{nid}", headers=PANEL,
                  json=_para_editar(ficha, telefono="221 555-0000", servicios=como_el_panel))
    assert r.status_code == 200, r.text
    assert [x["categoria"] for x in r.json()["servicios"]] == ["peluqueria", None]
    # Con un null a propósito se vacía (vuelve a valer el rubro del negocio) y con otra de la lista se cambia.
    r = panel.put(f"{BASE}/{nid}", headers=PANEL, json=_para_editar(ficha, servicios=[
        {**como_el_panel[0], "categoria": None}, {**como_el_panel[1], "categoria": "estetica"}]))
    assert r.status_code == 200, r.text
    assert [x["categoria"] for x in r.json()["servicios"]] == [None, "estetica"]
    # Un servicio nuevo sin categoría nace con la del rubro.
    r = panel.put(f"{BASE}/{nid}", headers=PANEL, json=_para_editar(ficha, servicios=[
        *como_el_panel, {"nombre": "Consulta", "duracion_minutos": 30, "precio": None, "sena": 0}]))
    assert r.status_code == 200, r.text
    assert [x["categoria"] for x in r.json()["servicios"]] == [None, "estetica", None]


def test_no_se_editan_cosas_de_otro_negocio(panel):
    una, otra = _crear(panel), _crear(panel, cierres=[{"desde": MARTES.isoformat(), "hasta": MARTES.isoformat()}])
    ruta = f"{BASE}/{una['negocio_id']}"
    for cambio in ({"servicios": otra["servicios"]}, {"profesionales": otra["profesionales"]},
                   {"quitar_cierres": [otra["cierres"][0]["id"]]}):
        assert panel.put(ruta, json=_para_editar(una, **cambio), headers=PANEL).status_code == 404
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Excepcion)) == 1
    assert panel.put(f"{BASE}/no-existe", json=_para_editar(una), headers=PANEL).status_code == 404


def test_los_cierres_que_no_son_de_dias_enteros_ni_de_todo_el_negocio_no_se_tocan(panel):
    ficha = _crear(panel)
    nid = ficha["negocio_id"]
    with sesion() as s:
        s.add(Excepcion(negocio_id=nid, tipo="cierre", desde=bsas(LUNES, "10:00"), hasta=bsas(LUNES, "11:00")))
        A.excepcion(s, s.get(Negocio, nid), MARTES, rec=s.get(Recurso, ficha["profesionales"][0]["id"]))
        s.commit()
    assert panel.put(f"{BASE}/{nid}", json=_para_editar(ficha), headers=PANEL).json()["cierres"] == []
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Excepcion)) == 2


# --- La lista, desactivar y el demo ---


def test_desactivar_lo_saca_de_lo_publico_y_no_borra_nada(panel):
    ficha = _crear(panel)
    nid = ficha["negocio_id"]
    with sesion() as s:
        r = A.reservar(s, s.get(Servicio, ficha["servicios"][0]["id"]),
                       s.get(Recurso, ficha["profesionales"][0]["id"]), bsas(LUNES, "9:00"))
    apagado = panel.post(f"{BASE}/{nid}/estado", json={"activo": False}, headers=PANEL)
    assert apagado.status_code == 200 and apagado.json()["activo"] is False
    assert catalogo.buscar_negocios(texto="perez").negocios == []
    assert panel.get(f"/api/reservas/negocios/{nid}/servicios").status_code == 404
    agenda = panel.get(f"/api/reservas/negocios/{nid}/agenda", headers=PANEL).json()
    assert [t["reserva_id"] for d in agenda["dias"] for t in d["turnos"]] == [r.id]
    assert [(n["negocio_id"], n["activo"]) for n in panel.get(BASE, headers=PANEL).json()["negocios"]] == [(nid, False)]
    assert panel.post(f"{BASE}/{nid}/estado", json={"activo": True}, headers=PANEL).json()["activo"] is True
    assert [n.negocio_id for n in catalogo.buscar_negocios(texto="perez").negocios] == [nid]


def test_los_demos_no_salen_en_la_lista_ni_se_tocan_desde_aca(panel):
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    assert panel.get(BASE, headers=PANEL).json() == {"negocios": []}
    ficha = _crear(panel)
    for metodo, ruta, cuerpo in (("GET", semilla.NEGOCIO_ID, None), ("PUT", semilla.NEGOCIO_ID, _para_editar(ficha)),
                                 ("POST", f"{semilla.NEGOCIO_ID}/estado", {"activo": False})):
        assert panel.request(metodo, f"{BASE}/{ruta}", json=cuerpo, headers=PANEL).status_code == 404
    with sesion() as s:
        assert s.get(Negocio, semilla.NEGOCIO_ID).activo is True


def test_el_link_de_mercado_pago_de_un_negocio_nuevo_respeta_el_interruptor(panel, mp, monkeypatch):
    nid = _crear(panel)["negocio_id"]
    ruta = f"{BASE}/{nid}/mercadopago/conexion"
    monkeypatch.delenv("RESERVAS_SOLO_DEMO")
    cerrado = panel.post(ruta, headers=PANEL)
    assert cerrado.status_code == 409 and "RESERVAS_SOLO_DEMO" in cerrado.json()["detail"]
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "0")
    assert panel.post(ruta, headers=PANEL).status_code == 200


def test_dos_altas_a_la_vez_con_el_mismo_id_dejan_una(panel):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(6) as hilos:
        estados = list(hilos.map(lambda n: panel.post(BASE, json=datos(id="dra-perez", nombre=f"Dra. Pérez {n}"),
                                                      headers=PANEL).status_code, range(6)))
    assert sorted(estados) == [201] + [409] * 5
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Servicio)) == 2


def test_repetir_el_mismo_alta_devuelve_el_negocio_que_ya_entro(panel):
    """La respuesta se perdió y la pantalla manda lo mismo: no queda un segundo negocio ni un error que lleve a crearlo."""
    pedido = datos(id="dra-perez", cierres=[{"desde": MARTES.isoformat(), "hasta": MARTES.isoformat()}])
    primera, otra_vez = (panel.post(BASE, json=pedido, headers=PANEL) for _ in range(2))
    assert (primera.status_code, otra_vez.status_code) == (201, 201) and otra_vez.json() == primera.json()
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Servicio)) == 2
        assert s.scalar(select(func.count()).select_from(Excepcion)) == 1
    for cambio in ({"email": "otro@ejemplo.com.ar"}, {"zona": "City Bell"}, {"cierres": []},
                   {"servicios": pedido["servicios"][:1]}):
        distinto = panel.post(BASE, json=pedido | cambio, headers=PANEL)
        assert distinto.status_code == 409 and "dra-perez" in distinto.json()["detail"]
    # Con el link de la agenda ya entregado no es un reintento: devolverlo haría que «Listo» le cambie el link al dueño.
    llave_agenda.generar("dra-perez")
    assert panel.post(BASE, json=pedido, headers=PANEL).status_code == 409


def test_sacar_un_cierre_que_el_dueno_ya_abrio_no_frena_la_edicion(panel):
    ficha = _crear(panel, cierres=[{"desde": MARTES.isoformat(), "hasta": MARTES.isoformat()}])
    cierre = ficha["cierres"][0]["id"]
    bloqueos.abrir(cierre, negocio_id=ficha["negocio_id"])
    r = panel.put(f"{BASE}/{ficha['negocio_id']}", headers=PANEL,
                  json=_para_editar(ficha, zona="City Bell", quitar_cierres=[cierre]))
    assert r.status_code == 200 and (r.json()["zona"], r.json()["cierres"]) == ("City Bell", [])


@pytest.mark.parametrize("que", [Negocio, Servicio])
def test_una_reserva_que_espero_a_que_lo_desactiven_no_entra(panel, que):
    """Llegó antes de que se guardara el cambio y leyó «activo»: al tomar la fila del negocio lo mira de nuevo."""
    from concurrent.futures import ThreadPoolExecutor

    ficha = _crear(panel)
    servicio = ficha["servicios"][0]["id"]
    horario = armar_horario_id(servicio, ficha["profesionales"][0]["id"], bsas(LUNES, "9:00"))
    with ThreadPoolExecutor(1) as hilo:
        with reservas._transaccion() as s:
            s.scalar(select(Negocio.id).where(Negocio.id == ficha["negocio_id"]).with_for_update())
            s.get(que, ficha["negocio_id"] if que is Negocio else servicio).activo = False
            s.flush()
            pedido = hilo.submit(reservas.retener, horario, "Juana Prueba", "11 5555-1234", canal="web")
            time.sleep(0.5)
            assert not pedido.done()
            s.commit()
        with pytest.raises(disponibilidad.NoExiste):
            pedido.result(timeout=20)
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva)) == 0


def test_via_google_cuenta_en_las_metricas(panel):
    ficha = _crear(panel)
    nid = ficha["negocio_id"]
    panel.get(f"/api/reservas/negocios/{nid}/servicios", params={"via": "google"})
    r = panel.post("/api/reservas/reservas", json={
        "horario_id": armar_horario_id(ficha["servicios"][0]["id"], ficha["profesionales"][0]["id"],
                                       bsas(LUNES, "9:00")),
        "nombre": "Juana Prueba", "telefono": "11 5555-1234", "via": "google"})
    assert r.status_code == 201
    dia = (AHORA + timedelta(0)).date().isoformat()
    filas = panel.get("/api/reservas/admin/metricas", params={"desde": dia, "hasta": dia}, headers=PANEL).json()["filas"]
    [fila] = [f for f in filas if f["via"] == "google"]
    assert (fila["visitas"], fila["reservas"]) == (1, 1)
