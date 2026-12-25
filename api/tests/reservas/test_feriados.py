"""Los feriados nacionales (feriados.py): la lista fija, «Atiende los feriados» y abrir uno puntual desde la agenda.

Lo central: sin la casilla, el motor de horarios no ofrece esos días, y por ese único camino lo respetan ver_horarios,
buscar_turnos, ver_negocio, la reserva y la lista de espera. Una reserva que ya estaba no se toca: se avisa.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import buscador, disponibilidad, espera, feriados, ficha, llave_agenda, reservas, semilla
from app.reservas.disponibilidad import armar_horario_id, consultar_horarios
from app.reservas.modelos import Bloque, Excepcion, FeriadoAbierto, Negocio, Reserva

from . import ayudas as A
from .ayudas import bsas

NAVIDAD, ANIO_NUEVO = date(2026, 12, 25), date(2027, 1, 1)  # viernes los dos
VISPERA = NAVIDAD - timedelta(days=1)
AHORA = bsas(date(2026, 12, 23), "10:00")
CLAVE = "clave-larga-del-panel-de-reservas-0001"
CERRADO, ABIERTO = "no-atiende", "si-atiende"


@pytest.fixture()
def reloj(monkeypatch):
    ahora = {"es": AHORA}
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: ahora["es"])
    return lambda momento: ahora.update(es=momento)


@pytest.fixture()
def dos(cliente, reloj, monkeypatch):
    """Dos negocios reales iguales, que atienden todos los días: uno no atiende los feriados (lo de siempre) y el otro sí."""
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    with sesion() as s:
        for id_ in (CERRADO, ABIERTO):
            n = A.negocio(s, nombre=f"Negocio {id_}", id=id_, localidad="caba", barrio="palermo",
                          **({"atiende_feriados": True} if id_ == ABIERTO else {}))
            A.recurso(s, n, nombre="Sofía", horario=[(tuple(range(7)), "9:00", "12:00")], id=f"{id_}-rec")
            A.servicio(s, n, nombre="Limpieza dental", duracion=60, id=f"{id_}-sv", precio=30000)
            A.servicio(s, n, nombre="Consulta", duracion=60, id=f"{id_}-sena", precio=20000, sena=5000)
        s.commit()
    return cliente


def _dias(negocio, desde, hasta=None) -> set[str]:
    libres = consultar_horarios(negocio, f"{negocio}-sv", desde, hasta or desde).horarios
    return {h.inicio.date().isoformat() for h in libres}


def _reservar(cliente, negocio, dia, hora="10:00", telefono="11 5555-1111"):
    return cliente.post("/api/reservas/reservas", json={
        "horario_id": armar_horario_id(f"{negocio}-sv", f"{negocio}-rec", bsas(dia, hora)), "nombre": "Ana Prueba",
        "telefono": telefono})


def _llave(negocio=CERRADO) -> dict:
    return {"X-Agenda": llave_agenda.generar(negocio).llave}


def _abrir(cliente, llave, dia=NAVIDAD, negocio=CERRADO):
    return cliente.post(f"/api/reservas/negocios/{negocio}/agenda/feriados/{dia}/apertura", json={}, headers=llave)


def _agenda(cliente, llave=None, negocio=CERRADO) -> dict:
    r = cliente.get(f"/api/reservas/negocios/{negocio}/agenda", headers=llave or {})
    assert r.status_code == 200, r.text
    return r.json()


# --- La lista ---


def test_la_lista_tiene_los_feriados_confirmados_y_ninguno_inventado():
    n = feriados.NACIONALES
    assert {d.year for d in n} == {2026, 2027}
    assert n[NAVIDAD] == "Navidad" and n[ANIO_NUEVO] == "Año Nuevo"
    # Los trasladados, con la fecha que cayó (ley 27.399, art. 6): martes y miércoles al lunes anterior; jueves y
    # viernes, al siguiente.
    for original, trasladado in ((date(2026, 6, 17), date(2026, 6, 15)), (date(2026, 11, 20), date(2026, 11, 23)),
                                 (date(2027, 6, 17), date(2027, 6, 21)), (date(2027, 8, 17), date(2027, 8, 16)),
                                 (date(2027, 10, 12), date(2027, 10, 11))):
        assert original not in n and trasladado in n and trasladado.weekday() == 0
    # Viernes Santo sale de la Pascua, y el Carnaval son los 48 y 47 días antes.
    for pascua in (date(2026, 4, 5), date(2027, 3, 28)):
        assert {pascua - timedelta(days=k) for k in (48, 47, 2)} <= set(n)
    # Sin confirmar: la Soberanía de 2027 cae sábado y todavía nadie fijó si se mueve.
    assert not [d for d in n if d.year == 2027 and d.month == 11]


def test_las_fechas_de_2027_son_las_publicadas():
    """La lista de La Nación del 23/12/2026. El decreto de 2027 no salió: si cambia un trasladado, cambia acá también."""
    inamovibles = {(1, 1), (2, 8), (2, 9), (3, 24), (3, 26), (4, 2), (5, 1), (5, 25), (6, 20), (7, 9), (12, 8), (12, 25)}
    trasladados = {(6, 21), (8, 16), (10, 11)}  # Güemes, San Martín y Diversidad Cultural
    assert {(d.month, d.day) for d in feriados.NACIONALES if d.year == 2027} == inamovibles | trasladados
    # Lo que todavía viene de 2026.
    assert [d for d in feriados.NACIONALES if d.year == 2026 and d >= AHORA.date()] == [NAVIDAD]


def test_los_dias_no_laborables_van_aparte_y_apagados(dos):
    assert not set(feriados.NO_LABORABLES) & set(feriados.NACIONALES)
    assert date(2026, 12, 7) in feriados.NO_LABORABLES and feriados.nombre(date(2026, 12, 7)) is None


def test_el_jueves_santo_es_no_laborable_y_se_ofrecen_turnos_igual(dos, reloj):
    jueves = date(2027, 3, 25)
    assert feriados.NO_LABORABLES[jueves] == "Jueves Santo" and feriados.nombre(jueves) is None
    reloj(bsas(date(2027, 3, 22), "10:00"))
    # El que no atiende los feriados ofrece el jueves y no el viernes.
    assert _dias(CERRADO, jueves, jueves + timedelta(days=2)) == {"2027-03-25", "2027-03-27"}


# --- El motor ---


def test_quien_no_atiende_los_feriados_no_los_ofrece_y_quien_si_atiende_los_ofrece(dos):
    todos = {(VISPERA + timedelta(days=n)).isoformat() for n in range(10)}
    assert _dias(ABIERTO, VISPERA, VISPERA + timedelta(days=9)) == todos
    assert _dias(CERRADO, VISPERA, VISPERA + timedelta(days=9)) == todos - {"2026-12-25", "2027-01-01"}
    # Por defecto, no atiende.
    with sesion() as s:
        assert s.get(Negocio, CERRADO).atiende_feriados is False


def test_no_se_puede_reservar_en_un_feriado_con_un_horario_armado_a_mano(dos):
    assert _reservar(dos, CERRADO, NAVIDAD).status_code == 409
    assert _reservar(dos, ABIERTO, NAVIDAD).status_code == 201


def test_ver_negocio_y_buscar_turnos_van_por_el_mismo_camino(dos, reloj):
    reloj(bsas(VISPERA, "10:00"))
    cerrado, abierto = (next(sv for sv in ficha.ver_negocio(n).servicios if sv.servicio_id == f"{n}-sv")
                        for n in (CERRADO, ABIERTO))
    assert cerrado.primer_horario_manana is None and abierto.primer_horario_manana is not None
    assert cerrado.primer_horario_hoy is not None
    navidad = NAVIDAD.isoformat()
    r = buscador.buscar_turnos("limpieza dental", desde=navidad, hasta=navidad)
    assert [o.negocio_id for o in r.opciones] == [ABIERTO]


def test_la_lista_de_espera_no_ofrece_un_turno_en_un_feriado(dos, resend, monkeypatch):
    """Se cancela un turno de Navidad que ya estaba: en el que no atiende no se le ofrece a nadie; en el otro, sí."""
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://aparece.com.ar")
    from .test_espera import ANA, anotar_en, ofertas

    for negocio, quedan in ((CERRADO, 0), (ABIERTO, 1)):
        with sesion() as s:
            sv = s.get(semilla.Servicio, f"{negocio}-sv")
            rec = s.get(semilla.Recurso, f"{negocio}-rec")
            suyas = [A.reservar(s, sv, rec, bsas(NAVIDAD, h), ahora=AHORA).id for h in ("9:00", "10:00", "11:00")]
        anotar_en(negocio, f"{negocio}-sv", *ANA, NAVIDAD, NAVIDAD, ahora=AHORA)
        reservas.cancelar_por_el_negocio(suyas[1], negocio_id=negocio, ahora=AHORA)
        espera.tarea_periodica(ahora=AHORA)
        assert len(ofertas()) == quedan, negocio


# --- El dueño, desde su link ---


def test_el_dueno_abre_un_feriado_puntual_y_lo_puede_volver_a_cerrar(dos):
    llave = _llave()
    antes = {f["dia"]: f for f in _agenda(dos, llave)["feriados"]}
    assert antes["2026-12-25"] == {"dia": "2026-12-25", "nombre": "Navidad", "atiende": False, "solo": []}
    assert _abrir(dos, llave).status_code == 200
    assert _abrir(dos, llave).status_code == 200  # dos toques no lo duplican
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(FeriadoAbierto)) == 1
    assert _dias(CERRADO, NAVIDAD) == {"2026-12-25"} and _dias(CERRADO, ANIO_NUEVO) == set()  # ese solo
    assert {f["dia"]: f["atiende"] for f in _agenda(dos, llave)["feriados"]}["2026-12-25"] is True
    # «Cerrar el día», el de siempre, vale también para un feriado abierto.
    r = dos.post(f"/api/reservas/negocios/{CERRADO}/agenda/cierres", json={"desde": "2026-12-25"}, headers=llave)
    assert r.status_code == 201 and _dias(CERRADO, NAVIDAD) == set()
    assert {f["dia"]: f["atiende"] for f in _agenda(dos, llave)["feriados"]}["2026-12-25"] is False
    # Cerrado a mano, se abre por donde se cerró: así «Abrir» nunca dice que abrió algo que sigue cerrado.
    otra_vez = _abrir(dos, llave)
    assert otra_vez.status_code == 422 and "Días cerrados" in otra_vez.json()["detail"]


def test_abrir_un_feriado_es_solo_del_dueno_y_solo_de_un_feriado(dos):
    llave = _llave()
    assert _abrir(dos, {}).status_code == 401
    assert _abrir(dos, _llave(ABIERTO)).status_code == 401  # la llave de otro negocio
    assert _abrir(dos, {"X-Clave": CLAVE}).status_code == 401
    assert _abrir(dos, llave, dia=VISPERA).status_code == 422  # un día común
    assert _abrir(dos, llave, dia=date(2026, 12, 8)).status_code == 422  # ya pasó
    assert _abrir(dos, llave, dia="navidad").status_code == 422
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(FeriadoAbierto)) == 0


def test_al_abrir_un_feriado_se_le_ofrece_a_la_lista_de_espera(dos, resend, monkeypatch):
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://aparece.com.ar")
    from .test_espera import ANA, anotar_en, ofertas

    anotar_en(CERRADO, f"{CERRADO}-sv", *ANA, NAVIDAD, NAVIDAD, ahora=AHORA)
    espera.tarea_periodica(ahora=AHORA)
    assert ofertas() == []
    assert _abrir(dos, _llave()).status_code == 200
    assert len(ofertas()) == 1


def test_una_reserva_que_ya_estaba_en_un_feriado_sigue_igual_y_la_agenda_avisa(dos):
    with sesion() as s:
        sv, rec = s.get(semilla.Servicio, f"{CERRADO}-sv"), s.get(semilla.Recurso, f"{CERRADO}-rec")
        en_navidad = A.reservar(s, sv, rec, bsas(NAVIDAD, "10:00"), ahora=AHORA).id
        comun = A.reservar(s, sv, rec, bsas(VISPERA, "10:00"), ahora=AHORA).id
    llave = _llave()
    datos = _agenda(dos, llave)
    turnos = {t["reserva_id"]: t for t in [*datos["dias"][0]["turnos"], *datos["dias"][1]["turnos"], *datos["despues"]]}
    assert turnos[en_navidad]["estado"] == "confirmada" and turnos[en_navidad]["es_feriado"] is True
    assert turnos[comun]["es_feriado"] is False
    with sesion() as s:
        assert s.get(Reserva, en_navidad).estado == "confirmada"
        assert s.scalar(select(func.count()).select_from(Bloque).where(Bloque.reserva_id == en_navidad)) == 12
    # Si abre ese feriado, el turno es uno más.
    _abrir(dos, llave)
    assert [t["es_feriado"] for t in _agenda(dos, llave)["despues"]] == [False]


def test_una_sena_que_se_estaba_pagando_en_un_feriado_se_confirma_igual(dos):
    """La reserva se hizo antes de que el negocio dejara de atender feriados: el pago no se pierde."""
    horario = armar_horario_id(f"{ABIERTO}-sena", f"{ABIERTO}-rec", bsas(NAVIDAD, "10:00"))
    reserva = reservas.retener(horario, "Ana Prueba", "11 5555-1111", canal="web", ahora=AHORA).reserva_id
    with sesion() as s:
        s.get(Negocio, ABIERTO).atiende_feriados = False
        s.commit()
    pagado = AHORA + timedelta(minutes=3)
    assert reservas.registrar_pago(reserva, "123", monto=5000, pagado=pagado, ahora=pagado) == "confirmada"


# --- Los demos y las bases de antes ---


def test_los_cuatro_demos_no_atienden_navidad_ni_anio_nuevo(base, reloj):
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    for demo in semilla.DEMOS:
        for servicio_id, *_ in demo.servicios:
            for dia in (NAVIDAD, ANIO_NUEVO):
                assert consultar_horarios(demo.id, servicio_id, dia, dia).horarios == [], (demo.id, dia)
            assert consultar_horarios(demo.id, servicio_id, VISPERA, VISPERA).horarios


def test_un_feriado_no_se_guarda_como_un_cierre(dos):
    """La lista está en el código: si cambia un decreto se corrige ahí, sin tocar la base de ningún negocio."""
    _dias(CERRADO, NAVIDAD)
    _agenda(dos, _llave())
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Excepcion)) == 0
