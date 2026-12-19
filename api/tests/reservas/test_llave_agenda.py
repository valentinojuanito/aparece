"""El link privado de la agenda del dueño (llave_agenda.py): abre la agenda de SU negocio, con sus acciones, y nada más.

La llave se saca y se revoca desde el panel (ADMIN_CLAVE). En la base va solo su huella. Una llave no abre otro
negocio, ni /admin, ni cancela o marca turnos de otro negocio.
"""

import logging

import pytest
from sqlalchemy import select

from app.db import sesion
from app.reservas import disponibilidad, llave_agenda, semilla
from app.reservas.disponibilidad import armar_horario_id
from app.reservas.modelos import Negocio, Reserva

from . import ayudas as A
from .ayudas import MARTES, MIERCOLES, bsas

AHORA = bsas(MARTES, "10:00")
CLAVE = "clave-larga-del-panel-de-reservas-0001"
PANEL = {"X-Clave": CLAVE}
DEMO = "consultorio-demo"


@pytest.fixture()
def base(cliente, monkeypatch):
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    with sesion() as s:
        semilla.sembrar(s)
        for id_ in ("estetica-real", "otro-real"):
            n = A.negocio(s, nombre=f"Negocio {id_}", id=id_)
            A.recurso(s, n, nombre="Sofía", horario=[(tuple(range(7)), "0:00", "23:55")], id=f"{id_}-rec")
            A.servicio(s, n, nombre="Limpieza facial", duracion=30, id=f"{id_}-sv")
        s.commit()
    return cliente


def _link(cliente, negocio="estetica-real"):
    r = cliente.post(f"/api/reservas/admin/negocios/{negocio}/agenda/link", headers=PANEL)
    assert r.status_code == 200, r.text
    return r.json()


def _agenda(cliente, negocio, llave, **params):
    return cliente.get(f"/api/reservas/negocios/{negocio}/agenda", params=params, headers={"X-Agenda": llave})


def _reservar(cliente, negocio="estetica-real", dia=MIERCOLES, hora="9:00", telefono="11 5555-1234"):
    pedido = {"horario_id": armar_horario_id(f"{negocio}-sv", f"{negocio}-rec", bsas(dia, hora)),
              "nombre": "Juana Prueba", "telefono": telefono}
    r = cliente.post("/api/reservas/reservas", json=pedido)
    assert r.status_code == 201, r.text
    return r.json()["reserva_id"]


def test_sacar_el_link_pide_la_clave_del_panel(base):
    assert base.post("/api/reservas/admin/negocios/estetica-real/agenda/link").status_code == 401
    assert base.post("/api/reservas/admin/negocios/estetica-real/agenda/link",
                     headers={"X-Clave": "otra" * 10}).status_code == 401
    assert base.post("/api/reservas/admin/negocios/no-existe/agenda/link", headers=PANEL).status_code == 404


def test_el_link_lleva_la_llave_despues_del_numeral_y_la_base_guarda_solo_la_huella(base, monkeypatch):
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://aparece.com.ar")
    datos = _link(base)
    llave = datos["llave"]
    assert len(llave) == llave_agenda.LARGO
    assert datos["link"] == f"https://aparece.com.ar/reservar/agenda/?n=estetica-real#k={llave}"
    with sesion() as s:
        negocio = s.get(Negocio, "estetica-real")
        assert negocio.agenda_huella == llave_agenda.huella("estetica-real", llave)
        assert llave not in repr(vars(negocio))
    estado = base.get("/api/reservas/admin/negocios/estetica-real/agenda/link", headers=PANEL).json()
    assert estado["tiene_link"] is True and estado["desde"] and llave not in str(estado)


def test_sin_web_url_el_link_va_desde_reservar(base, monkeypatch):
    monkeypatch.delenv("RESERVAS_WEB_URL", raising=False)
    datos = _link(base)
    assert datos["link"] == f"/reservar/agenda/?n=estetica-real#k={datos['llave']}"


def test_con_la_llave_el_dueno_ve_su_agenda_con_numeros_y_csv(base):
    reserva = _reservar(base)
    llave = _link(base)["llave"]
    datos = _agenda(base, "estetica-real", llave).json()
    assert datos["con_clave"] is True
    assert [t["reserva_id"] for d in datos["dias"] for t in d["turnos"]] == [reserva]
    csv = _agenda(base, "estetica-real", llave, formato="csv")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")


def test_la_llave_no_abre_otro_negocio_ni_el_demo_ni_el_panel(base):
    llave = _link(base)["llave"]
    _link(base, "otro-real")
    assert _agenda(base, "otro-real", llave).status_code == 401
    # Con una llave que no es la suya, tampoco el demo (que sin nada se ve): una llave equivocada siempre es 401.
    assert _agenda(base, DEMO, llave).status_code == 401
    assert base.get("/api/reservas/admin/metricas", headers={"X-Agenda": llave}).status_code == 401
    assert base.get("/api/reservas/admin/metricas", headers={"X-Clave": llave}).status_code == 401
    # Un negocio que no existe da lo mismo que uno con otra llave: no se averigua qué ids existen.
    assert _agenda(base, "no-existe", llave).status_code == 401


@pytest.mark.parametrize("llave", ["", "corta", "x" * 43, "x" * 44, "a" * 42 + ".", "a" * 42 + "="])
def test_lo_que_no_es_la_llave_da_401(base, llave):
    _link(base)
    assert _agenda(base, "estetica-real", llave).status_code == 401


def test_un_negocio_sin_link_no_se_abre_con_ninguna_llave(base):
    llave = _link(base)["llave"]
    base.delete("/api/reservas/admin/negocios/estetica-real/agenda/link", headers=PANEL)
    assert _agenda(base, "estetica-real", llave).status_code == 401
    estado = base.get("/api/reservas/admin/negocios/estetica-real/agenda/link", headers=PANEL).json()
    assert estado == {"negocio_id": "estetica-real", "tiene_link": False, "desde": None}


def test_sacar_uno_nuevo_invalida_el_viejo(base):
    vieja = _link(base)["llave"]
    nueva = _link(base)["llave"]
    assert vieja != nueva
    assert _agenda(base, "estetica-real", vieja).status_code == 401
    assert _agenda(base, "estetica-real", nueva).status_code == 200


def test_la_clave_del_panel_sigue_abriendo_todo(base):
    _link(base)
    assert base.get("/api/reservas/negocios/estetica-real/agenda", headers=PANEL).json()["con_clave"] is True


def test_el_dueno_cancela_y_marca_solo_turnos_de_su_negocio(base, monkeypatch):
    mia = _reservar(base)
    para_marcar = _reservar(base, hora="10:00", telefono="11 5555-2222")
    ajena = _reservar(base, "otro-real", telefono="11 5555-3333")
    llave = _link(base)["llave"]
    encabezado = {"X-Agenda": llave}
    ruta = "/api/reservas/negocios/{n}/agenda/reservas/{r}/{accion}"

    # Una reserva de otro negocio no existe para él, ni pidiéndola por su negocio ni por el otro.
    assert base.post(ruta.format(n="estetica-real", r=ajena, accion="cancelacion"), headers=encabezado).status_code == 404
    assert base.post(ruta.format(n="otro-real", r=ajena, accion="cancelacion"), headers=encabezado).status_code == 401
    assert base.post(ruta.format(n="estetica-real", r=mia, accion="cancelacion")).status_code == 401
    with sesion() as s:
        assert s.get(Reserva, ajena).estado == "confirmada"

    cancelada = base.post(ruta.format(n="estetica-real", r=mia, accion="cancelacion"), headers=encabezado)
    assert cancelada.status_code == 200 and cancelada.json()["estado"] == "cancelada"

    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(MIERCOLES, "11:00"))
    marcar = ruta.format(n="estetica-real", r=para_marcar, accion="asistencia")
    assert base.post(marcar, headers=encabezado, json={"estado": "asistio", "nota": "x"}).status_code == 422
    assert base.post(marcar, headers=encabezado, json={"estado": "asistio"}).json()["estado"] == "asistio"
    ajena_marcar = ruta.format(n="estetica-real", r=ajena, accion="asistencia")
    assert base.post(ajena_marcar, headers=encabezado, json={"estado": "ausente"}).status_code == 404
    with sesion() as s:
        assert s.get(Reserva, ajena).estado == "confirmada"


def test_la_llave_no_sale_en_el_log(base, caplog):
    caplog.set_level(logging.DEBUG)
    llave = _link(base)["llave"]
    _agenda(base, "estetica-real", llave)
    _agenda(base, "estetica-real", "y" * 43)
    assert llave not in caplog.text


def test_vale_no_consulta_la_base_con_lo_que_no_tiene_forma(base, monkeypatch):
    def no_deberia(*_a, **_k):
        raise AssertionError("consultó la base")

    monkeypatch.setattr(llave_agenda, "sesion", no_deberia)
    assert llave_agenda.vale("estetica-real", "corta") is False
    assert llave_agenda.vale("no es un id", "a" * 43) is False
    assert llave_agenda.vale("estetica-real", None) is False


def test_huella_atada_al_negocio(base):
    llave = _link(base)["llave"]
    with sesion() as s:
        huella = s.scalar(select(Negocio.agenda_huella).where(Negocio.id == "estetica-real"))
        # Aunque alguien copie la huella al otro negocio, la llave no lo abre: la huella lleva el id.
        s.get(Negocio, "otro-real").agenda_huella = huella
        s.commit()
    assert _agenda(base, "otro-real", llave).status_code == 401
