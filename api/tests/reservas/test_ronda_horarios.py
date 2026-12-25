"""Ronda de romper y arreglar del 25/12/2026, horarios y ausencias: lo que se encontró guardando dos veces, con
feriados y con «Hoy no llego», ya arreglado (docs/reservas/decisiones.md, «Ronda del 25/12»)."""

from datetime import date

import pytest

from app.db import sesion
from app.reservas import disponibilidad, llave_agenda, reservas
from app.reservas.disponibilidad import horarios_libres
from app.reservas.modelos import Recurso, Servicio

from . import ayudas as A
from .ayudas import LUNES, MARTES, SABADO, bsas

AHORA = A.AHORA
NAVIDAD = date(2026, 12, 25)  # viernes
DE_9_A_12 = ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"]


@pytest.fixture()
def reloj(monkeypatch):
    ahora = {"es": AHORA}
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: ahora["es"])
    return lambda momento: ahora.update(es=momento)


@pytest.fixture()
def n(cliente, reloj):
    """Un consultorio real con dos profesionales (lunes a viernes de 9 a 12) y un servicio de 30 minutos, con su link."""
    with sesion() as s:
        neg = A.negocio(s, id="consultorio-uno")
        uno = A.recurso(s, neg, "Dra. Uno", horario=((range(5), "9:00", "12:00"),), orden=1)
        dos = A.recurso(s, neg, "Dr. Dos", horario=((range(5), "9:00", "12:00"),), orden=2)
        sv = A.servicio(s, neg)
        s.commit()
        datos = {"id": neg.id, "uno": uno.id, "dos": dos.id, "servicio": sv.id}
    datos["dueno"] = {"X-Agenda": llave_agenda.generar(datos["id"]).llave}
    datos["agenda"] = f"/api/reservas/negocios/{datos['id']}/agenda"
    datos["cliente"] = cliente
    return datos


def _pedir(n, metodo: str, ruta: str, cuerpo: dict | None = None, esperado: int = 200) -> dict:
    con_cuerpo = {} if metodo == "get" else {"json": cuerpo or {}}
    r = getattr(n["cliente"], metodo)(n["agenda"] + ruta, headers=n["dueno"], **con_cuerpo)
    assert r.status_code == esperado, r.text
    return r.json()


def _semana(n, *tramos, desde: date | None = None, recurso="uno") -> dict:
    cuerpo = {"horario": [{"dia": d, "desde": a, "hasta": b} for d, a, b in tramos]}
    return _pedir(n, "put", f"/horarios/profesionales/{n[recurso]}/semana",
                  cuerpo | ({"vale_desde": desde.isoformat()} if desde else {}))


def _dia_suelto(n, dia: date, desde="09:00", hasta="12:00", recurso="uno") -> dict:
    return _pedir(n, "put", f"/horarios/profesionales/{n[recurso]}/dias/{dia}",
                  {"horario": [{"desde": desde, "hasta": hasta}]})


def _ausencia(n, desde: date, hasta: date | None = None, *, recurso="uno", esperado=201, **mas) -> dict:
    cuerpo = {"desde": desde, **({"hasta": hasta} if hasta else {}), **mas}
    if recurso:
        cuerpo["recurso_id"] = n[recurso]
    return _pedir(n, "post", "/ausencias", {k: str(v) if isinstance(v, date) else v for k, v in cuerpo.items()}, esperado)


def _libres(n, dia: date, hasta: date | None = None, *, recurso="uno", servicio=None) -> list[str]:
    with sesion() as s:
        libres = horarios_libres(s, s.get(Servicio, servicio or n["servicio"]), dia, hasta or dia,
                                 ahora=disponibilidad._ahora())
    return [f"{h.inicio.astimezone(A.ZONA_HORARIA):%H:%M}" for h in libres if h.recurso_id == n[recurso]]


def _turno(n, dia: date, hora: str, recurso="uno") -> str:
    with sesion() as s:
        r = A.reserva(s.get(Servicio, n["servicio"]), s.get(Recurso, n[recurso]), bsas(dia, hora))
        reservas.ocupar_bloques(s, r, ahora=disponibilidad._ahora())
        s.commit()
        return r.id


def test_guardar_dos_veces_la_misma_semana_no_arruina_deshacer(n):
    """La foto para deshacer es la del último cambio: si se guarda de nuevo lo mismo, «Deshacer» no hacía nada y la
    semana de antes se perdía."""
    for _ in range(2):  # se perdió la respuesta y el dueño vuelve a tocar «Guardar»
        _semana(n, (0, "14:00", "16:00"))
    _pedir(n, "post", "/horarios/deshacer")
    assert _libres(n, LUNES) == DE_9_A_12


def test_guardar_dos_veces_el_mismo_dia_suelto_no_arruina_deshacer(n):
    """Como la semana: el segundo «Guardar» no cambió nada, así que no es el cambio que se deshace."""
    for _ in range(2):
        _dia_suelto(n, SABADO)
    _pedir(n, "post", "/horarios/deshacer")
    assert _libres(n, SABADO) == []


def test_cargar_dos_veces_la_misma_ausencia_no_la_duplica(n):
    """Con dos iguales, el dueño borra la que ve y ese día sigue cerrado. «Cerrar días» ya no la anota dos veces."""
    for _ in range(2):  # se perdió la respuesta y el dueño vuelve a tocar «Guardar»
        lista = _ausencia(n, MARTES, rotulo="tramite")["ausencias"]
    assert len(lista) == 1
    _pedir(n, "post", f"/ausencias/{lista[0]['id']}/baja")
    assert _libres(n, MARTES) == DE_9_A_12


def test_un_feriado_abierto_con_un_dia_suelto_no_figura_cerrado_en_la_agenda(n, reloj):
    """Un día suelto en un feriado lo abre para ese profesional (decisiones.md): la agenda decía «cerrado», y «Es
    feriado» en un turno que sí se atiende."""
    reloj(bsas(date(2026, 12, 23), "10:00"))
    _dia_suelto(n, NAVIDAD)
    assert _libres(n, NAVIDAD) == DE_9_A_12
    _turno(n, NAVIDAD, "10:00")
    agenda = _pedir(n, "get", "")
    [navidad] = [f for f in agenda["feriados"] if f["dia"] == str(NAVIDAD)]
    [turno] = agenda["despues"]
    assert (navidad["atiende"], turno["es_feriado"]) == (True, False)


def test_un_feriado_con_un_dia_suelto_y_una_ausencia_encima_sigue_figurando_cerrado(n, reloj):
    """La ausencia le gana al día suelto: ese día no se ofrece nada. (Cuida el arreglo del test de arriba.)"""
    reloj(bsas(date(2026, 12, 23), "10:00"))
    _dia_suelto(n, NAVIDAD)
    _ausencia(n, NAVIDAD)
    assert _libres(n, NAVIDAD) == []
    [navidad] = [f for f in _pedir(n, "get", "")["feriados"] if f["dia"] == str(NAVIDAD)]
    assert navidad["atiende"] is False


def test_una_ausencia_de_hoy_con_las_horas_ya_pasadas_no_se_acepta(n, reloj):
    reloj(bsas(LUNES, "15:00"))
    r = n["cliente"].post(f"{n['agenda']}/ausencias", headers=n["dueno"], json={
        "recurso_id": n["uno"], "desde": str(LUNES), "hora_desde": "08:00", "hora_hasta": "09:00"})
    assert r.status_code == 422 or len(r.json()["ausencias"]) == 1, "dice que quedó cargada y no está en la lista"


@pytest.mark.parametrize("cargada", [AHORA, bsas(LUNES, "7:00")], ids=["ayer", "hoy_temprano"])
def test_hoy_no_llego_deja_para_mover_lo_que_se_iba_a_atender_igual_en_un_dia_ya_cerrado(n, reloj, cargada):
    """El dueño cerró el día y dejó un turno en «Lo atiendo igual»; después toca «Hoy no llego»: ese turno tampoco se
    atiende. «Hoy no llego» llega después y vale como una ausencia nueva (decisiones.md, «No atiendo», arreglo 2)."""
    turno = _turno(n, LUNES, "11:00")
    reloj(cargada)
    assert _ausencia(n, LUNES, turnos=[{"reserva_id": turno, "eleccion": "atiendo"}])["pendientes"] == []
    reloj(bsas(LUNES, "8:00"))
    hecho = _pedir(n, "post", "/ausencias/hoy", {"recurso_id": n["uno"]})
    assert [t["eleccion"] for t in hecho["turnos_de_hoy"]] == ["mover"]
    assert [t["reserva_id"] for t in hecho["pendientes"]] == [turno]


def test_tocar_dos_veces_hoy_no_llego_respeta_lo_que_se_eligio_en_el_medio(n, reloj):
    """El segundo toque no carga otra ausencia ni vuelve a pedir que se mueva el turno que recién eligió atender."""
    turno = _turno(n, LUNES, "11:00")
    reloj(bsas(LUNES, "8:02"))
    _pedir(n, "post", "/ausencias/hoy", {"recurso_id": n["uno"]})
    _pedir(n, "post", f"/reservas/{turno}/ausencia", {"reserva_id": turno, "eleccion": "atiendo"})
    reloj(bsas(LUNES, "8:20"))
    hecho = _pedir(n, "post", "/ausencias/hoy", {"recurso_id": n["uno"]})
    assert len(hecho["ausencias"]) == 1 and hecho["pendientes"] == []


def test_hoy_no_llego_no_reusa_unas_horas_cargadas_a_mano(n, reloj):
    """A las 8:10 cargó «de 8 a 24» y dejó un turno en «Lo atiendo igual»; a las 9 toca «Hoy no llego». No es un toque
    repetido: es una ausencia nueva, y ese turno vuelve a quedar para mover."""
    turno = _turno(n, LUNES, "11:00")
    reloj(bsas(LUNES, "8:10"))
    _ausencia(n, LUNES, hora_desde="08:00", hora_hasta="24:00", turnos=[{"reserva_id": turno, "eleccion": "atiendo"}])
    reloj(bsas(LUNES, "9:00"))
    hecho = _pedir(n, "post", "/ausencias/hoy", {"recurso_id": n["uno"]})
    assert [t["reserva_id"] for t in hecho["pendientes"]] == [turno]


def test_dos_toques_de_hoy_no_llego_apenas_pasada_la_medianoche_cargan_una_sola(n, reloj):
    """A las 0:02 la ausencia empieza justo a las 0:00: el segundo toque la tiene que reconocer igual."""
    reloj(bsas(LUNES, "0:02"))
    _pedir(n, "post", "/ausencias/hoy", {"recurso_id": n["uno"]})
    assert len(_pedir(n, "post", "/ausencias/hoy", {"recurso_id": n["uno"]})["ausencias"]) == 1


def test_un_feriado_que_atiende_uno_solo_lo_dice_y_se_puede_abrir_para_todos(n, reloj):
    """El día suelto es de la Dra. Uno: el Dr. Dos sigue cerrado por el feriado, y la agenda tiene que decir quién
    atiende para que el dueño pueda abrirlo para todos."""
    reloj(bsas(date(2026, 12, 23), "10:00"))
    _dia_suelto(n, NAVIDAD)
    assert _libres(n, NAVIDAD, recurso="dos") == []
    [navidad] = [f for f in _pedir(n, "get", "")["feriados"] if f["dia"] == str(NAVIDAD)]
    assert (navidad["atiende"], navidad["solo"]) == (
        True, [{"recurso_id": n["uno"], "profesional": "Dra. Uno"}])
    _dia_suelto(n, NAVIDAD, recurso="dos")  # con los dos, ya no hay un «solo»
    [navidad] = [f for f in _pedir(n, "get", "")["feriados"] if f["dia"] == str(NAVIDAD)]
    assert (navidad["atiende"], navidad["solo"]) == (True, [])
    _pedir(n, "post", f"/feriados/{NAVIDAD}/apertura")
    [navidad] = [f for f in _pedir(n, "get", "")["feriados"] if f["dia"] == str(NAVIDAD)]
    assert (navidad["atiende"], navidad["solo"]) == (True, [])


def test_un_turno_fuera_del_horario_del_dia_suelto_sigue_marcado_como_feriado(n, reloj):
    """El día suelto es de 9 a 12: el turno de las 17 que ya estaba dado sigue en un rato en que nadie atiende."""
    reloj(bsas(date(2026, 12, 23), "10:00"))
    _turno(n, NAVIDAD, "17:00")
    _dia_suelto(n, NAVIDAD, "09:00", "12:00")
    adentro = _turno(n, NAVIDAD, "9:30")
    marcas = {t["reserva_id"]: t["es_feriado"] for t in _pedir(n, "get", "")["despues"]}
    assert marcas.pop(adentro) is False and list(marcas.values()) == [True]


@pytest.mark.parametrize("como", ["unas_horas", "hoy_no_llego"])
def test_un_feriado_con_el_dia_suelto_tapado_por_una_ausencia_de_horas_figura_cerrado(n, reloj, como):
    if como == "unas_horas":
        reloj(bsas(date(2026, 12, 23), "10:00"))
        _dia_suelto(n, NAVIDAD)
        _ausencia(n, NAVIDAD, hora_desde="09:00", hora_hasta="12:00")
    else:
        reloj(bsas(NAVIDAD, "8:00"))
        _dia_suelto(n, NAVIDAD)
        _pedir(n, "post", "/ausencias/hoy", {"recurso_id": n["uno"]})
    assert _libres(n, NAVIDAD) == []
    [navidad] = [f for f in _pedir(n, "get", "")["feriados"] if f["dia"] == str(NAVIDAD)]
    assert navidad["atiende"] is False


def test_hoy_no_llego_a_mitad_de_un_feriado_que_atendia_lo_deja_cerrado(n, reloj):
    """Atendía de 9 a 12 y a las 10:02 toca «Hoy no llego»: lo que queda del día está cerrado, a esa hora y después.
    Si nadie lo corta, el feriado que ya se atendió no pasa a «cerrado» cuando termina el horario."""
    def navidad() -> bool:
        return next(f["atiende"] for f in _pedir(n, "get", "")["feriados"] if f["dia"] == str(NAVIDAD))

    reloj(bsas(NAVIDAD, "8:00"))
    _dia_suelto(n, NAVIDAD)
    for hora in ("10:02", "15:00"):
        reloj(bsas(NAVIDAD, hora))
        assert navidad() is True
    reloj(bsas(NAVIDAD, "10:02"))
    _pedir(n, "post", "/ausencias/hoy", {"recurso_id": n["uno"]})
    assert _libres(n, NAVIDAD) == [] and navidad() is False
    reloj(bsas(NAVIDAD, "15:00"))
    assert navidad() is False
