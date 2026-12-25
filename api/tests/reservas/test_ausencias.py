"""«No atiendo» y «Hoy no llego» (ausencias.py y sus rutas).

Una ausencia cierra horarios y nada más: nunca cancela ni mueve un turno dado. Los turnos que caen adentro se ven antes
de guardar y el dueño elige por cada uno; los que hay que mover quedan pendientes arriba de la agenda. El rótulo es solo
del dueño.
"""

import json
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import ausencias, bloqueos, disponibilidad, espera, limites, llave_agenda, reservas, turnera
from app.reservas.disponibilidad import horarios_libres
from app.reservas.modelos import Bloque, CambioDeTurnera, Excepcion, Negocio, Recurso, Reserva, Servicio

from . import ayudas as A
from .ayudas import JUEVES, LUNES, MARTES, MIERCOLES, VIERNES, bsas
from .test_espera import anotar, c, cancelar, estado, ofertas  # noqa: F401  («c» es el consultorio de test_espera)
from .test_mcp_reservas import llamar

AHORA = A.AHORA
CLAVE = "clave-larga-del-panel-de-reservas-0001"
NAVIDAD = date(2026, 12, 25)


@pytest.fixture()
def negocio(cliente, monkeypatch):
    """Un consultorio real con dos profesionales (lunes a viernes de 9 a 12) y un servicio de 30 minutos, con su link."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    with sesion() as s:
        n = A.negocio(s, id="consultorio-uno")
        uno = A.recurso(s, n, "Dra. Uno", horario=((range(5), "9:00", "12:00"),), orden=1)
        dos = A.recurso(s, n, "Dr. Dos", horario=((range(5), "9:00", "12:00"),), orden=2)
        sv = A.servicio(s, n)
        s.commit()
        datos = {"id": n.id, "uno": uno.id, "dos": dos.id, "servicio": sv.id}
    datos["llave"] = llave_agenda.generar(datos["id"]).llave
    datos["dueno"] = {"X-Agenda": datos["llave"]}
    datos["base"] = f"/api/reservas/negocios/{datos['id']}/agenda/ausencias"
    datos["cliente"] = cliente
    return datos


def _huella(negocio, ausencia: str) -> str:
    """La huella de esa ausencia hoy: la que tiene una pantalla recién abierta."""
    leidas = negocio["cliente"].get(negocio["base"], headers=negocio["dueno"]).json()["ausencias"]
    return next(a["huella"] for a in leidas if a["id"] == ausencia)


def _libres(negocio, dia: date, hasta: date | None = None, *, recurso: str | None = None, ahora=AHORA) -> list[str]:
    with sesion() as s:
        libres = horarios_libres(s, s.get(Servicio, negocio["servicio"]), dia, hasta or dia, ahora=ahora)
    return [h.inicio.astimezone(A.ZONA_HORARIA).strftime("%H:%M") for h in libres
            if recurso is None or h.recurso_id == negocio[recurso]]


def _dias_con_horarios(negocio, desde: date, hasta: date, recurso: str, ahora=AHORA) -> set[date]:
    with sesion() as s:
        libres = horarios_libres(s, s.get(Servicio, negocio["servicio"]), desde, hasta, ahora=ahora)
    return {h.inicio.astimezone(A.ZONA_HORARIA).date() for h in libres if h.recurso_id == negocio[recurso]}


def _cuerpo(negocio, desde: date, hasta: date | None = None, *, recurso: str | None = "uno", **mas) -> dict:
    cuerpo = {"desde": desde.isoformat(), **mas}
    if recurso:
        cuerpo["recurso_id"] = negocio[recurso]
    if hasta:
        cuerpo["hasta"] = hasta.isoformat()
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in cuerpo.items()}


def _cargar(negocio, desde: date, hasta: date | None = None, *, esperado: int = 201, **mas) -> dict:
    r = negocio["cliente"].post(negocio["base"], json=_cuerpo(negocio, desde, hasta, **mas), headers=negocio["dueno"])
    assert r.status_code == esperado, r.text
    return r.json()


def _turno(negocio, recurso: str, dia: date, hora: str, nombre: str = "Juana Molina", **datos) -> str:
    with sesion() as s:
        r = A.reserva(s.get(Servicio, negocio["servicio"]), s.get(Recurso, negocio[recurso]), bsas(dia, hora), **datos)
        r.cliente_nombre = nombre
        reservas.ocupar_bloques(s, r, ahora=AHORA)
        s.commit()
        return r.id


def _reserva(reserva_id: str) -> Reserva:
    with sesion() as s:
        return s.get(Reserva, reserva_id)


# --- El motor ---


def test_un_profesional_ausente_y_otro_atendiendo_a_la_misma_hora(negocio):
    _cargar(negocio, MARTES)
    assert _libres(negocio, MARTES, recurso="uno") == []
    assert _libres(negocio, MARTES, recurso="dos") == ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"]
    assert _libres(negocio, MIERCOLES, recurso="uno") != []  # y al otro día vuelve


def test_todos_ausentes_no_queda_nadie(negocio):
    respuesta = _cargar(negocio, MARTES, MIERCOLES, recurso=None)
    assert _libres(negocio, MARTES, MIERCOLES) == []
    [ausencia] = respuesta["ausencias"]
    assert ausencia["profesional"] is None and ausencia["resumen"] == "No se atiende del 15 al 16 de diciembre."


def test_unas_horas_de_un_dia(negocio):
    respuesta = _cargar(negocio, MARTES, hora_desde="10:00", hora_hasta="11:00")
    assert _libres(negocio, MARTES, recurso="uno") == ["09:00", "09:30", "11:00", "11:30"]
    [ausencia] = respuesta["ausencias"]
    assert ausencia["resumen"] == "Dra. Uno no atiende el martes 15 de diciembre, de 10:00 a 11:00."
    assert (ausencia["hora_desde"], ausencia["hora_hasta"], ausencia["se_puede_acortar"]) == ("10:00", "11:00", False)


def test_ausencias_que_se_pisan_y_se_borra_una(negocio):
    primera = _cargar(negocio, MARTES, JUEVES)["ausencias"][0]["id"]
    _cargar(negocio, MIERCOLES, VIERNES)
    assert _dias_con_horarios(negocio, LUNES, VIERNES, "uno") == {LUNES}
    r = negocio["cliente"].post(f"{negocio['base']}/{primera}/baja", headers=negocio["dueno"])
    assert r.status_code == 200 and len(r.json()["ausencias"]) == 1
    # El martes vuelve; miércoles y jueves siguen cerrados por la otra.
    assert _dias_con_horarios(negocio, LUNES, VIERNES, "uno") == {LUNES, MARTES}
    # Borrarla de nuevo no cambia nada.
    assert negocio["cliente"].post(f"{negocio['base']}/{primera}/baja", headers=negocio["dueno"]).status_code == 200


def test_una_repeticion_sin_fin_sigue_cerrando_aunque_pasen_meses(negocio):
    respuesta = _cargar(negocio, MIERCOLES, repite_cada_dias=7)
    assert respuesta["ausencias"][0]["resumen"] == ("Dra. Uno no atiende el miércoles 16 de diciembre, y se repite "
                                                    "todas las semanas, sin fecha de fin.")
    dias = _dias_con_horarios(negocio, LUNES, LUNES + timedelta(days=27), "uno")
    assert dias and not [d for d in dias if d.weekday() == 2]
    assert [d for d in _dias_con_horarios(negocio, LUNES, LUNES + timedelta(days=27), "dos") if d.weekday() == 2]
    # Nadie la carga mes a mes: 60 días después sigue igual, y la ausencia sigue en la lista.
    despues = AHORA + timedelta(days=60)
    desde = despues.date() + timedelta(days=1)
    dias = _dias_con_horarios(negocio, desde, desde + timedelta(days=20), "uno", ahora=despues)
    assert dias and not [d for d in dias if d.weekday() == 2]
    assert len(ausencias.ver(negocio["id"], ahora=despues).ausencias) == 1


def test_una_repeticion_con_fin_deja_de_cerrar_despues(negocio):
    fin = MIERCOLES + timedelta(days=7)
    respuesta = _cargar(negocio, MIERCOLES, repite_cada_dias=7, repite_hasta=fin)
    assert respuesta["ausencias"][0]["resumen"].endswith("y se repite todas las semanas hasta el 23 de diciembre.")
    miercoles = [MIERCOLES + timedelta(days=7 * n) for n in range(4)]
    abiertos = _dias_con_horarios(negocio, LUNES, miercoles[-1], "uno")
    assert [d in abiertos for d in miercoles] == [False, False, True, True]
    # Pasado el último día ya no figura entre las que vienen.
    assert ausencias.ver(negocio["id"], ahora=bsas(fin + timedelta(days=1), "8:00")).ausencias == []


def test_semana_por_medio(negocio):
    _cargar(negocio, MIERCOLES, repite_cada_dias=14, hora_desde="09:00", hora_hasta="10:00")
    por_semana = [_libres(negocio, MIERCOLES + timedelta(days=7 * n), recurso="uno")[0] for n in range(4)]
    assert por_semana == ["10:00", "09:00", "10:00", "09:00"]


def test_las_veces_de_una_repeticion_respetan_los_bordes():
    e = Excepcion(desde=bsas(MIERCOLES, "9:00"), hasta=bsas(MIERCOLES, "10:00"), repite_cada=7,
                  repite_hasta=MIERCOLES + timedelta(days=14))
    veces = lambda desde, hasta: [i for i, _ in disponibilidad.veces(e, desde, hasta)]  # noqa: E731
    semana = timedelta(days=7)
    assert veces(bsas(LUNES), bsas(LUNES) + 5 * semana) == [bsas(MIERCOLES, "9:00") + semana * n for n in range(3)]
    # Un rango que termina justo cuando empieza no la toca; uno que empieza justo cuando termina, tampoco.
    assert veces(bsas(MIERCOLES, "8:00"), bsas(MIERCOLES, "9:00")) == []
    assert veces(bsas(MIERCOLES, "10:00"), bsas(MIERCOLES, "11:00")) == []
    assert veces(bsas(MIERCOLES, "9:55"), bsas(MIERCOLES, "11:00")) == [bsas(MIERCOLES, "9:00")]
    # Antes de la primera vez no hay ninguna.
    assert veces(bsas(LUNES - semana), bsas(LUNES)) == []


def test_un_feriado_abierto_a_mano_dentro_de_las_vacaciones_sigue_cerrado_gana_la_ausencia(negocio):
    assert _libres(negocio, NAVIDAD) == []  # no atiende los feriados
    bloqueos.abrir_feriado(negocio["id"], NAVIDAD, ahora=AHORA)
    assert _libres(negocio, NAVIDAD, recurso="uno") != []
    _cargar(negocio, NAVIDAD - timedelta(days=4), NAVIDAD + timedelta(days=6), recurso=None)
    assert _libres(negocio, NAVIDAD) == []
    # Y con las vacaciones cargadas, el feriado no se puede abrir por arriba: primero hay que borrar la ausencia.
    with sesion() as s:
        n = s.get(Negocio, negocio["id"])
        [feriado] = [f for f in bloqueos.feriados_proximos(s, n, AHORA) if f.dia == NAVIDAD.isoformat()]
    assert feriado.atiende is False


def test_un_dia_suelto_dentro_de_una_ausencia_sigue_cerrado(negocio):
    turnera.poner_dia(negocio["id"], negocio["uno"], MARTES,
                      turnera.DiaNuevo(horario=[{"desde": "14:00", "hasta": "16:00"}]), quien="dueno", ahora=AHORA)
    assert _libres(negocio, MARTES, recurso="uno") == ["14:00", "14:30", "15:00", "15:30"]
    _cargar(negocio, MARTES)
    assert _libres(negocio, MARTES, recurso="uno") == []


def test_la_ausencia_se_ve_igual_en_la_tool_y_en_la_web_y_nadie_dice_por_que(negocio):
    _cargar(negocio, MARTES, recurso=None, rotulo="tramite")
    tool = llamar("ver_horarios", {"negocio_id": negocio["id"], "servicio_id": negocio["servicio"],
                                   "desde": MARTES.isoformat(), "hasta": MARTES.isoformat()})
    assert not tool.is_error and tool.structured_content["horarios"] == []
    web = negocio["cliente"].get(f"/api/reservas/negocios/{negocio['id']}/horarios", params={
        "servicio_id": negocio["servicio"], "desde": MARTES.isoformat(), "hasta": MARTES.isoformat()})
    assert web.status_code == 200 and web.json()["horarios"] == []
    for texto in (json.dumps(tool.structured_content, ensure_ascii=False), web.text):
        assert "tramite" not in texto.lower() and "ausencia" not in texto.lower() and "vacaciones" not in texto.lower()


# --- Los turnos ya dados ---


def test_cargar_una_ausencia_no_cancela_ni_mueve_ningun_turno(negocio):
    turnos = [_turno(negocio, "uno", MARTES, hora) for hora in ("9:00", "10:00", "11:00")]
    with sesion() as s:
        antes = s.scalar(select(func.count()).select_from(Bloque))
    respuesta = _cargar(negocio, MARTES)
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Bloque)) == antes
    for turno in turnos:
        reserva = _reserva(turno)
        assert (reserva.estado, reserva.recurso_id) == ("confirmada", negocio["uno"])
    # Sin decir nada, los tres quedan para mover, en orden.
    assert [(t["hora"], t["eleccion"]) for t in respuesta["pendientes"]] == [
        ("09:00", "mover"), ("10:00", "mover"), ("11:00", "mover")]


def test_antes_de_guardar_se_ven_los_turnos_con_hora_servicio_e_inicial_y_nada_mas(negocio):
    _turno(negocio, "uno", MARTES, "9:00", nombre="Juana Molina")
    _turno(negocio, "dos", MARTES, "9:00", nombre="Pedro Paz")  # el otro profesional atiende: no es un turno afectado
    _turno(negocio, "uno", MIERCOLES, "9:00")  # otro día: tampoco
    r = negocio["cliente"].post(f"{negocio['base']}/vista", json=_cuerpo(negocio, MARTES), headers=negocio["dueno"])
    assert r.status_code == 200, r.text
    vista = r.json()
    assert vista["resumen"] == "Dra. Uno no atiende el martes 15 de diciembre."
    [turno] = vista["turnos"]
    assert {k: turno[k] for k in ("dia", "hora", "hora_fin", "servicio", "profesional", "inicial", "estado", "eleccion")} \
        == {"dia": MARTES.isoformat(), "hora": "09:00", "hora_fin": "09:30", "servicio": "Consulta",
            "profesional": "Dra. Uno", "inicial": "J.", "estado": "confirmada", "eleccion": "mover"}
    assert turno["otros"] == []  # el Dr. Dos tiene un turno a esa hora
    assert "Juana" not in r.text and "Molina" not in r.text and "1155550000" not in r.text
    # Mirar no guarda nada.
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Excepcion)) == 0


def test_se_elige_por_turno_atenderlo_igual_pasarlo_a_otro_o_moverlo(negocio):
    igual, a_otro, mover = (_turno(negocio, "uno", MARTES, hora) for hora in ("9:00", "10:00", "11:00"))
    vista = negocio["cliente"].post(f"{negocio['base']}/vista", json=_cuerpo(negocio, MARTES),
                                    headers=negocio["dueno"]).json()
    assert [[o["nombre"] for o in t["otros"]] for t in vista["turnos"]] == [["Dr. Dos"]] * 3
    respuesta = _cargar(negocio, MARTES, turnos=[
        {"reserva_id": igual, "eleccion": "atiendo"},
        {"reserva_id": a_otro, "eleccion": "otro", "recurso_id": negocio["dos"]},
        {"reserva_id": mover, "eleccion": "mover"}])
    assert respuesta["avisos"] == []
    assert [t["reserva_id"] for t in respuesta["pendientes"]] == [mover]
    assert _reserva(igual).se_atiende_igual is not None and _reserva(igual).recurso_id == negocio["uno"]
    # El que pasó al otro profesional sigue confirmado, a la misma hora, y ocupa la agenda del otro y no la suya.
    pasado = _reserva(a_otro)
    assert (pasado.estado, pasado.recurso_id, pasado.inicio) == ("confirmada", negocio["dos"], bsas(MARTES, "10:00"))
    with sesion() as s:
        de_quien = set(s.scalars(select(Bloque.recurso_id).where(Bloque.reserva_id == a_otro)))
    assert de_quien == {negocio["dos"]}
    assert "10:00" not in _libres(negocio, MARTES, recurso="dos")
    # Arriba de todo en la agenda del dueño queda solo el que hay que mover.
    agenda = negocio["cliente"].get(f"/api/reservas/negocios/{negocio['id']}/agenda", headers=negocio["dueno"]).json()
    assert [(t["reserva_id"], t["hora"], t["inicial"]) for t in agenda["por_mover"]] == [(mover, "11:00", "J.")]


def test_otro_profesional_solo_si_a_esa_hora_atiende_y_esta_libre(negocio):
    turno = _turno(negocio, "uno", MARTES, "9:00")
    ocupado = _turno(negocio, "dos", MARTES, "9:00")
    r = negocio["cliente"].post(f"/api/reservas/negocios/{negocio['id']}/agenda/reservas/{turno}/ausencia",
                                json={"reserva_id": turno, "eleccion": "otro", "recurso_id": negocio["dos"]},
                                headers=negocio["dueno"])
    assert r.status_code == 422 and "no puede tomar el turno" in r.json()["detail"]
    assert _reserva(turno).recurso_id == negocio["uno"] and _reserva(ocupado).recurso_id == negocio["dos"]
    # Tampoco si el otro ese día no atiende a esa hora, ni si también está ausente.
    tarde = _turno(negocio, "uno", MIERCOLES, "9:00")
    turnera.poner_dia(negocio["id"], negocio["dos"], MIERCOLES,
                      turnera.DiaNuevo(horario=[{"desde": "10:00", "hasta": "12:00"}]), quien="dueno", ahora=AHORA)
    jueves = _turno(negocio, "uno", JUEVES, "9:00")
    _cargar(negocio, JUEVES, recurso="dos")
    vista = _cargar(negocio, MIERCOLES, JUEVES)["pendientes"]
    assert {t["reserva_id"]: t["otros"] for t in vista} == {tarde: [], jueves: []}


def test_dos_turnos_no_pasan_al_mismo_profesional_a_la_misma_hora(negocio):
    with sesion() as s:
        tres = A.recurso(s, s.get(Negocio, negocio["id"]), "Lic. Tres", horario=((range(5), "9:00", "12:00"),), orden=3)
        s.commit()
        negocio["tres"] = tres.id
    de_uno, de_tres = _turno(negocio, "uno", MARTES, "9:00"), _turno(negocio, "tres", MARTES, "9:00")
    respuesta = _cargar(negocio, MARTES, recurso=None, turnos=[
        {"reserva_id": de_uno, "eleccion": "otro", "recurso_id": negocio["dos"]},
        {"reserva_id": de_tres, "eleccion": "otro", "recurso_id": negocio["dos"]}])
    # Todos ausentes: nadie puede tomar nada. Los dos siguen donde estaban y quedan para mover, con su aviso.
    assert len(respuesta["avisos"]) == 2 and {t["reserva_id"] for t in respuesta["pendientes"]} == {de_uno, de_tres}
    ausencia = respuesta["ausencias"][0]["id"]
    negocio["cliente"].post(f"{negocio['base']}/{ausencia}/baja", headers=negocio["dueno"])
    # Ahora faltan solo Uno y Tres: los dos quieren pasar su turno de las 9 al Dr. Dos, y entra uno solo.
    _cargar(negocio, MARTES, recurso="uno")
    respuesta = _cargar(negocio, MARTES, recurso="tres", turnos=[
        {"reserva_id": de_uno, "eleccion": "otro", "recurso_id": negocio["dos"]},
        {"reserva_id": de_tres, "eleccion": "otro", "recurso_id": negocio["dos"]}])
    # El de Uno no cae en la ausencia de Tres: no se toca. El de Tres pasa.
    assert respuesta["avisos"] == [] and _reserva(de_tres).recurso_id == negocio["dos"]
    r = negocio["cliente"].post(f"/api/reservas/negocios/{negocio['id']}/agenda/reservas/{de_uno}/ausencia",
                                json={"reserva_id": de_uno, "eleccion": "otro", "recurso_id": negocio["dos"]},
                                headers=negocio["dueno"])
    assert r.status_code == 422 and _reserva(de_uno).recurso_id == negocio["uno"]
    with sesion() as s:  # nunca dos en el mismo horario del mismo profesional
        repetidos = s.execute(select(Bloque.recurso_id, Bloque.inicio, func.count()).group_by(
            Bloque.recurso_id, Bloque.inicio).having(func.count() > 1)).all()
    assert repetidos == []


def test_desde_los_pendientes_se_cambia_la_eleccion_y_borrar_la_ausencia_los_saca(negocio):
    turno = _turno(negocio, "uno", MARTES, "9:00")
    ausencia = _cargar(negocio, MARTES)["ausencias"][0]["id"]
    ruta = f"/api/reservas/negocios/{negocio['id']}/agenda/reservas/{turno}/ausencia"
    r = negocio["cliente"].post(ruta, json={"reserva_id": turno, "eleccion": "atiendo"}, headers=negocio["dueno"])
    assert r.status_code == 200 and r.json()["pendientes"] == []
    r = negocio["cliente"].post(ruta, json={"reserva_id": turno, "eleccion": "mover"}, headers=negocio["dueno"])
    assert [t["reserva_id"] for t in r.json()["pendientes"]] == [turno]
    r = negocio["cliente"].post(f"{negocio['base']}/{ausencia}/baja", headers=negocio["dueno"])
    assert r.json()["pendientes"] == [] and _reserva(turno).estado == "confirmada"


def test_quien_esta_pagando_la_sena_gana_su_retencion_y_queda_entre_los_pendientes(negocio):
    pagando = _turno(negocio, "uno", MARTES, "9:00", estado="retenida", vence=AHORA + timedelta(minutes=10))
    respuesta = _cargar(negocio, MARTES)
    assert [(t["reserva_id"], t["estado"]) for t in respuesta["pendientes"]] == [(pagando, "retenida")]
    # Su lugar sigue guardado: nadie más lo ve libre, y cuando paga queda confirmada (y pendiente de mover).
    reservas.confirmar(pagando, ahora=AHORA + timedelta(minutes=5))
    assert _reserva(pagando).estado == "confirmada"
    assert [t.estado for t in ausencias.ver(negocio["id"], ahora=AHORA + timedelta(minutes=6)).pendientes] \
        == ["confirmada"]


def test_un_pago_que_llega_tarde_no_recupera_un_horario_que_se_cerro_despues_ni_con_una_repeticion(negocio):
    proximo = MIERCOLES + timedelta(days=7)
    vencida = _turno(negocio, "uno", proximo, "9:00", estado="retenida", vence=AHORA + timedelta(minutes=10))
    # La retención venció y recién después el dueño cargó que no atiende los miércoles.
    negocio["cliente"].post(negocio["base"], json=_cuerpo(negocio, MIERCOLES, repite_cada_dias=7),
                            headers=negocio["dueno"])
    with sesion() as s:
        s.get(Excepcion, s.scalars(select(Excepcion.id)).one()).creado = AHORA + timedelta(hours=1)
        s.commit()
    with pytest.raises(reservas.HorarioOcupado):
        reservas.confirmar(vencida, ahora=AHORA + timedelta(hours=2))


# --- «Hoy no llego» ---


def test_hoy_no_llego_con_un_turno_en_curso(negocio, monkeypatch):
    ahora = bsas(LUNES, "10:12")
    en_curso = _turno(negocio, "uno", LUNES, "10:00", nombre="Ema Sosa")
    once, once_y_media = _turno(negocio, "uno", LUNES, "11:30", nombre="Bruno Díaz"), None
    once_y_media, once = once, _turno(negocio, "uno", LUNES, "11:00", nombre="Carla Ruiz")
    del_otro = _turno(negocio, "dos", LUNES, "11:00")
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: ahora)
    r = negocio["cliente"].post(f"{negocio['base']}/hoy", json={"recurso_id": negocio["uno"]}, headers=negocio["dueno"])
    assert r.status_code == 200, r.text
    hecho = r.json()
    # Los turnos de hoy por hora, para avisarle primero al que viene antes. El que está en curso no figura.
    assert [(t["reserva_id"], t["hora"], t["inicial"]) for t in hecho["turnos_de_hoy"]] == [
        (once, "11:00", "C."), (once_y_media, "11:30", "B.")]
    assert hecho["ausencia"]["resumen"] == "Dra. Uno no atiende el lunes 14 de diciembre, desde las 10:10."
    # Nada se canceló ni se movió: tampoco el que se está atendiendo.
    for turno in (en_curso, once, once_y_media, del_otro):
        assert _reserva(turno).estado == "confirmada"
    # Hoy ya no se ofrece nada de ella; el otro profesional sigue, y mañana vuelve.
    assert _libres(negocio, LUNES, recurso="uno", ahora=ahora) == []
    assert _libres(negocio, LUNES, recurso="dos", ahora=ahora) == ["11:30"]
    assert _libres(negocio, MARTES, recurso="uno", ahora=ahora) != []
    # Tocarlo de nuevo no carga otra ausencia.
    r = negocio["cliente"].post(f"{negocio['base']}/hoy", json={"recurso_id": negocio["uno"]}, headers=negocio["dueno"])
    assert r.status_code == 200 and len(r.json()["ausencias"]) == 1


def test_hoy_no_llega_nadie(negocio, monkeypatch):
    ahora = bsas(LUNES, "9:00")
    turnos = [_turno(negocio, "dos", LUNES, "11:00"), _turno(negocio, "uno", LUNES, "11:30")]
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: ahora)
    hecho = negocio["cliente"].post(f"{negocio['base']}/hoy", json={}, headers=negocio["dueno"]).json()
    assert [t["reserva_id"] for t in hecho["turnos_de_hoy"]] == turnos
    assert hecho["ausencia"]["profesional"] is None and _libres(negocio, LUNES, ahora=ahora) == []
    assert _libres(negocio, MARTES, ahora=ahora) != []


# --- Editar, acortar y el historial ---


def test_editar_una_ausencia_vale_entera_y_abre_lo_que_deja(negocio):
    ausencia = _cargar(negocio, MARTES, JUEVES)["ausencias"][0]["id"]
    r = negocio["cliente"].put(f"{negocio['base']}/{ausencia}",
                               json=_cuerpo(negocio, MIERCOLES, recurso="dos", huella=_huella(negocio, ausencia)),
                               headers=negocio["dueno"])
    assert r.status_code == 200, r.text
    [editada] = r.json()["ausencias"]
    assert (editada["id"], editada["profesional"], editada["desde"], editada["hasta"]) == (
        ausencia, "Dr. Dos", MIERCOLES.isoformat(), MIERCOLES.isoformat())
    assert _dias_con_horarios(negocio, LUNES, VIERNES, "uno") == {LUNES, MARTES, MIERCOLES, JUEVES, VIERNES}
    assert MIERCOLES not in _dias_con_horarios(negocio, LUNES, VIERNES, "dos")


def test_acortar_vuelvo_antes(negocio):
    ausencia = _cargar(negocio, MARTES, VIERNES)["ausencias"][0]
    assert ausencia["se_puede_acortar"] is True
    ruta = f"{negocio['base']}/{ausencia['id']}/acortar"
    r = negocio["cliente"].post(ruta, json={"hasta": MIERCOLES.isoformat(), "huella": ausencia["huella"]},
                                headers=negocio["dueno"])
    assert r.status_code == 200 and r.json()["ausencias"][0]["hasta"] == MIERCOLES.isoformat()
    assert _dias_con_horarios(negocio, LUNES, VIERNES, "uno") == {LUNES, JUEVES, VIERNES}
    # No se «acorta» para más tarde ni para antes de empezar.
    for dia in (JUEVES, LUNES):
        r = negocio["cliente"].post(ruta, json={"hasta": dia.isoformat(), "huella": _huella(negocio, ausencia["id"])},
                                    headers=negocio["dueno"])
        assert r.status_code == 422, r.text


def test_editar_o_acortar_con_una_pantalla_vieja_avisa_y_no_pisa_lo_que_cambio_otra_persona(negocio):
    vieja = _cargar(negocio, MARTES, VIERNES, rotulo="curso")["ausencias"][0]
    ruta, dueno = f"{negocio['base']}/{vieja['id']}", negocio["dueno"]
    # En el celular la acortan; la computadora sigue con la pantalla de antes.
    r = negocio["cliente"].post(f"{ruta}/acortar", headers=dueno, json={"hasta": MIERCOLES.isoformat(),
                                                                        "huella": vieja["huella"]})
    [hoy] = r.json()["ausencias"]
    assert r.status_code == 200 and hoy["huella"] != vieja["huella"]
    editada = _cuerpo(negocio, MARTES, VIERNES, rotulo="tramite")
    # Tampoco vale sin huella: es una pantalla abierta desde antes de este cambio.
    for huella in ({"huella": vieja["huella"]}, {}):
        for r in (negocio["cliente"].put(ruta, json=editada | huella, headers=dueno),
                  negocio["cliente"].post(f"{ruta}/acortar", json={"hasta": MARTES.isoformat()} | huella, headers=dueno)):
            assert r.status_code == 409 and r.json()["detail"] == ausencias.LA_CAMBIARON
    assert negocio["cliente"].get(negocio["base"], headers=dueno).json()["ausencias"] == [hoy]
    assert _dias_con_horarios(negocio, LUNES, VIERNES, "uno") == {LUNES, JUEVES, VIERNES}
    # Con la pantalla al día, sí. Y cada dato que se ve cambia la huella.
    huellas = {vieja["huella"], hoy["huella"]}
    for cambio in ({}, {"rotulo": "personal"}, {"recurso": "dos"}, {"repite_cada_dias": 7},
                   {"repite_cada_dias": 7, "repite_hasta": VIERNES + timedelta(days=30)}):
        r = negocio["cliente"].put(ruta, headers=dueno, json=_cuerpo(
            negocio, MARTES, JUEVES, huella=_huella(negocio, vieja["id"]), **cambio))
        assert r.status_code == 200, r.text
        huellas.add(r.json()["ausencias"][0]["huella"])
    assert len(huellas) == 7


def test_acortar_una_que_se_repite_le_pone_fin_y_una_de_un_dia_no_se_acorta(negocio):
    repetida = _cargar(negocio, MIERCOLES, repite_cada_dias=7)["ausencias"][0]["id"]
    r = negocio["cliente"].post(f"{negocio['base']}/{repetida}/acortar",
                                json={"hasta": MIERCOLES.isoformat(), "huella": _huella(negocio, repetida)},
                                headers=negocio["dueno"])
    assert r.status_code == 200 and r.json()["ausencias"][0]["repite_hasta"] == MIERCOLES.isoformat()
    assert MIERCOLES + timedelta(days=7) in _dias_con_horarios(negocio, LUNES, LUNES + timedelta(days=13), "uno")
    de_un_dia = [a for a in _cargar(negocio, VIERNES)["ausencias"] if a["desde"] == VIERNES.isoformat()][0]
    r = negocio["cliente"].post(f"{negocio['base']}/{de_un_dia['id']}/acortar",
                                json={"hasta": VIERNES.isoformat(), "huella": de_un_dia["huella"]},
                                headers=negocio["dueno"])
    assert r.status_code == 422


def test_cada_ausencia_queda_en_el_historial_sin_el_rotulo_y_lo_raro_va_al_panel(negocio):
    ausencia = _cargar(negocio, MARTES, rotulo="tramite")["ausencias"][0]["id"]
    # Nadie atiende por 40 días: queda sin horarios, y eso se marca sin frenar nada.
    _cargar(negocio, LUNES, LUNES + timedelta(days=40), recurso=None, rotulo="vacaciones")
    negocio["cliente"].post(f"{negocio['base']}/{ausencia}/baja", headers=negocio["dueno"])
    with sesion() as s:
        cambios = s.scalars(select(CambioDeTurnera).order_by(CambioDeTurnera.creado)).all()
        vistos = [(c.quien, c.tipo, c.resumen, c.raro) for c in cambios]
    assert vistos == [
        ("dueno", "ausencia", "Dra. Uno no atiende el martes 15 de diciembre.", ""),
        ("dueno", "ausencia", "No se atiende del 14 de diciembre al 23 de enero de 2027.", "sin_horarios"),
        ("dueno", "ausencia_baja", "Borró una ausencia: Dra. Uno no atiende el martes 15 de diciembre.", "")]
    panel = negocio["cliente"].get("/api/reservas/admin/turnera/cambios", headers={"X-Clave": CLAVE})
    assert panel.status_code == 200
    assert panel.json()["cambios"][0]["raros"] == [turnera.RAROS["sin_horarios"]]
    assert "tramite" not in panel.text and "Trámite" not in panel.text and "acaciones" not in panel.text
    # Una ausencia no se deshace con «Deshacer» (eso es de los horarios): se borra.
    assert not any(c["se_puede_deshacer"] for c in panel.json()["cambios"])


# --- Quién puede, y qué no se acepta ---


def test_el_rotulo_lo_ve_solo_el_dueno(negocio):
    _turno(negocio, "uno", MARTES, "9:00")
    _cargar(negocio, MARTES, rotulo="tramite")
    suya = negocio["cliente"].get(negocio["base"], headers=negocio["dueno"]).json()
    assert suya["ausencias"][0]["rotulo"] == "tramite"
    assert {"id": "tramite", "nombre": "Trámite"} in suya["rotulos"]
    nid, sv = negocio["id"], negocio["servicio"]
    dias = {"desde": LUNES.isoformat(), "hasta": VIERNES.isoformat()}
    publicas = [
        negocio["cliente"].get(f"/api/reservas/negocios/{nid}/servicios").text,
        negocio["cliente"].get(f"/api/reservas/negocios/{nid}/horarios", params={"servicio_id": sv, **dias}).text,
        negocio["cliente"].get(f"/api/reservas/negocios/{nid}/ficha").text,
        negocio["cliente"].get(f"/api/reservas/negocios/{nid}/agenda", headers={"X-Clave": CLAVE}).text,
        negocio["cliente"].get(f"/api/reservas/negocios/{nid}/agenda/horarios", headers={"X-Clave": CLAVE}).text,
        negocio["cliente"].get("/api/reservas/admin/turnera/cambios", headers={"X-Clave": CLAVE}).text,
        negocio["cliente"].get(f"/api/reservas/admin/negocios/{nid}", headers={"X-Clave": CLAVE}).text,
    ]
    for tool, argumentos in (("ver_servicios", {"negocio_id": nid}), ("ver_negocio", {"negocio_id": nid}),
                             ("ver_horarios", {"negocio_id": nid, "servicio_id": sv, **dias}),
                             ("buscar_turnos", {"que": "consulta", **dias})):
        resultado = llamar(tool, argumentos)
        assert not resultado.is_error, (tool, resultado)
        publicas.append(json.dumps(resultado.structured_content, ensure_ascii=False))
    for texto in publicas:
        assert texto and "tramite" not in texto.lower() and "trámite" not in texto.lower(), texto[:300]


def test_sin_la_llave_de_ese_negocio_no_se_ve_ni_se_toca_nada(negocio, monkeypatch):
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "200")  # son muchos pedidos seguidos desde la misma IP
    limites.arrancar()
    with sesion() as s:
        otro = A.negocio(s, id="consultorio-dos")
        A.recurso(s, otro, "Dra. Otra")
        s.commit()
    otra_llave = {"X-Agenda": llave_agenda.generar("consultorio-dos").llave}
    ausencia = _cargar(negocio, MARTES)["ausencias"][0]["id"]
    turno = _turno(negocio, "uno", MIERCOLES, "9:00")
    cuerpo = _cuerpo(negocio, JUEVES)
    pedidos = [("get", negocio["base"], None), ("post", negocio["base"], cuerpo),
               ("post", f"{negocio['base']}/vista", cuerpo), ("post", f"{negocio['base']}/hoy", {}),
               ("put", f"{negocio['base']}/{ausencia}", cuerpo),
               ("post", f"{negocio['base']}/{ausencia}/acortar", {"hasta": MARTES.isoformat()}),
               ("post", f"{negocio['base']}/{ausencia}/baja", None),
               ("post", f"/api/reservas/negocios/{negocio['id']}/agenda/reservas/{turno}/ausencia",
                {"reserva_id": turno, "eleccion": "atiendo"})]
    for cabeceras in ({}, otra_llave, {"X-Clave": CLAVE}, {"X-Agenda": "x" * 43}):
        for metodo, ruta, json_ in pedidos:
            r = negocio["cliente"].request(metodo, ruta, json=json_, headers=cabeceras)
            assert r.status_code == 401, (metodo, ruta, cabeceras, r.status_code)
    # Con su propia llave, el otro negocio no llega a la ausencia ni al turno de este.
    base_otro = "/api/reservas/negocios/consultorio-dos/agenda"
    assert negocio["cliente"].post(f"{base_otro}/ausencias/{ausencia}/acortar", json={"hasta": MARTES.isoformat()},
                                   headers=otra_llave).status_code == 404
    assert negocio["cliente"].put(f"{base_otro}/ausencias/{ausencia}", json={"desde": JUEVES.isoformat()},
                                  headers=otra_llave).status_code == 404
    assert negocio["cliente"].post(f"{base_otro}/ausencias/{ausencia}/baja", headers=otra_llave).status_code == 404
    assert negocio["cliente"].post(f"{base_otro}/reservas/{turno}/ausencia", headers=otra_llave,
                                   json={"reserva_id": turno, "eleccion": "atiendo"}).status_code == 404
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Excepcion)) == 1 and s.get(Reserva, turno).se_atiende_igual is None


@pytest.mark.parametrize("mas", [
    {"motivo": "me operan de la rodilla"}, {"rotulo": "me operan de la rodilla"}, {"nota": "x"},
    {"hora_desde": "10:00"}, {"hora_desde": "11:00", "hora_hasta": "10:00"}, {"hora_desde": "10:03", "hora_hasta": "11:00"},
    {"repite_cada_dias": 3}, {"repite_hasta": "2027-01-10"}, {"turnos": [{"reserva_id": "x", "eleccion": "otro"}]},
    {"turnos": [{"reserva_id": "x", "eleccion": "atiendo", "recurso_id": "y"}]},
])
def test_no_hay_campos_libres_ni_datos_mal_armados(negocio, mas):
    r = negocio["cliente"].post(negocio["base"], json={**_cuerpo(negocio, MARTES), **mas}, headers=negocio["dueno"])
    assert r.status_code == 422, r.text
    assert "rodilla" not in r.text  # lo que se mandó de más no vuelve en el error
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Excepcion)) == 0


def test_las_fechas_que_no_van(negocio):
    ayer, lejos = AHORA.date() - timedelta(days=1), AHORA.date() + timedelta(days=400)
    for cuerpo in (_cuerpo(negocio, ayer), _cuerpo(negocio, MARTES, lejos), _cuerpo(negocio, JUEVES, MARTES),
                   _cuerpo(negocio, MARTES, MIERCOLES, hora_desde="10:00", hora_hasta="11:00"),
                   _cuerpo(negocio, MARTES, MARTES + timedelta(days=7), repite_cada_dias=7),
                   _cuerpo(negocio, MARTES, repite_cada_dias=7, repite_hasta=LUNES),
                   {**_cuerpo(negocio, MARTES), "recurso_id": "no-es-de-aca"}):
        r = negocio["cliente"].post(negocio["base"], json=cuerpo, headers=negocio["dueno"])
        assert r.status_code in (404, 422), (cuerpo, r.text)
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Excepcion)) == 0


def test_los_dias_cerrados_de_siempre_son_ausencias_y_se_ven_en_la_misma_lista(negocio):
    """Un solo camino: lo que se cerró con «Cerrar días» es la misma fila, y sus turnos también quedan para mover."""
    turno = _turno(negocio, "uno", MARTES, "9:00")
    bloqueos.cerrar(negocio_id=negocio["id"], desde=MARTES, hasta=MIERCOLES, ahora=AHORA)
    todo = ausencias.ver(negocio["id"], ahora=AHORA)
    assert [a.resumen for a in todo.ausencias] == ["No se atiende del 15 al 16 de diciembre."]
    assert [t.reserva_id for t in todo.pendientes] == [turno]
    agenda = negocio["cliente"].get(f"/api/reservas/negocios/{negocio['id']}/agenda", headers=negocio["dueno"]).json()
    assert len(agenda["cierres"]) == 1 and [t["reserva_id"] for t in agenda["por_mover"]] == [turno]
    # Sin la llave ni la clave no se ve nada de esto.
    assert negocio["cliente"].get(f"/api/reservas/negocios/{negocio['id']}/agenda").status_code == 401


# --- La lista de espera ---


def test_una_ausencia_no_le_ofrece_sus_huecos_a_la_lista_de_espera_y_al_borrarla_si(c):  # noqa: F811
    """Ana espera un «Control» el lunes, que está lleno. El dueño carga que el lunes no atiende y después cancela un
    turno de ese lunes: el hueco no es de nadie. Recién cuando borra la ausencia, es de Ana."""
    ana = anotar(c)
    ausencia = ausencias.cargar(c.id, ausencias.AusenciaConTurnos(desde=LUNES), ahora=AHORA).ausencias[0].id
    assert ofertas() == []
    cancelar(c, c.nueve, ahora=AHORA + timedelta(minutes=5))
    espera.tarea_periodica(ahora=AHORA + timedelta(minutes=6))  # la que encuentra lo que no avisa nadie, tampoco
    assert ofertas() == [] and estado(ana.espera_id) == "activa"
    ausencias.borrar(c.id, ausencia, ahora=AHORA + timedelta(minutes=10))
    [oferta] = ofertas()
    assert oferta.espera_id == ana.espera_id and oferta.inicio == bsas(LUNES, "9:00") and oferta.estado == "retenida"


def test_acortar_una_ausencia_le_ofrece_a_la_lista_lo_que_se_abre(c):  # noqa: F811
    ausencia = ausencias.cargar(c.id, ausencias.AusenciaConTurnos(desde=LUNES, hasta=MARTES), ahora=AHORA).ausencias[0]
    bea = anotar(c, ("Bea Gómez", "bea.gomez@correo.com.ar", None), desde=MARTES, hasta=MARTES)  # el martes no hay nada
    assert ofertas() == []
    ausencias.acortar(c.id, ausencia.id, LUNES, ausencia.huella, ahora=AHORA + timedelta(minutes=5))
    [oferta] = ofertas()
    assert oferta.espera_id == bea.espera_id and oferta.inicio == bsas(MARTES, "9:00")


# --- Lo que encontró la revisión (PR 36) ---


def test_si_no_atiende_nadie_la_vista_previa_no_ofrece_a_otro_profesional(negocio):
    turno = _turno(negocio, "uno", MARTES, "9:00")
    c, vista = negocio["cliente"], f"{negocio['base']}/vista"
    de_todos = c.post(vista, json=_cuerpo(negocio, MARTES, recurso=None), headers=negocio["dueno"]).json()
    assert [(t["reserva_id"], t["otros"]) for t in de_todos["turnos"]] == [(turno, [])]
    # Si la ausencia es solo de ella, el otro sí puede.
    de_ella = c.post(vista, json=_cuerpo(negocio, MARTES), headers=negocio["dueno"]).json()
    assert [[o["nombre"] for o in t["otros"]] for t in de_ella["turnos"]] == [["Dr. Dos"]]
    # Editar una ausencia de todos para que sea solo de ella: la que está guardada no cuenta, vale lo que se está viendo.
    ausencia = _cargar(negocio, MARTES, recurso=None)["ausencias"][0]["id"]
    al_editar = c.post(f"{negocio['base']}/{ausencia}/vista", json=_cuerpo(negocio, MARTES),
                       headers=negocio["dueno"]).json()
    assert [[o["nombre"] for o in t["otros"]] for t in al_editar["turnos"]] == [["Dr. Dos"]]
    # Y al revés: editar la de ella para que sea de todos no ofrece a nadie.
    negocio["cliente"].post(f"{negocio['base']}/{ausencia}/baja", headers=negocio["dueno"])
    de_ella = _cargar(negocio, MARTES)["ausencias"][0]["id"]
    al_editar = c.post(f"{negocio['base']}/{de_ella}/vista", json=_cuerpo(negocio, MARTES, recurso=None),
                       headers=negocio["dueno"]).json()
    assert [t["otros"] for t in al_editar["turnos"]] == [[]]


def test_lo_atiendo_igual_vale_para_las_ausencias_que_ya_estaban_y_no_para_una_que_llega_despues(negocio, monkeypatch):
    turno = _turno(negocio, "uno", LUNES, "11:00")
    de_antes = _cargar(negocio, LUNES, hora_desde="10:00", hora_hasta="12:00",
                       turnos=[{"reserva_id": turno, "eleccion": "atiendo"}])
    assert de_antes["pendientes"] == []
    # Ese lunes se le complica y toca «Hoy no llego»: el turno que iba a atender igual vuelve a estar para mover.
    ahora = bsas(LUNES, "9:02")
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: ahora)
    hecho = negocio["cliente"].post(f"{negocio['base']}/hoy", json={"recurso_id": negocio["uno"]},
                                    headers=negocio["dueno"]).json()
    assert [(t["reserva_id"], t["eleccion"]) for t in hecho["turnos_de_hoy"]] == [(turno, "mover")]
    assert [t["reserva_id"] for t in hecho["pendientes"]] == [turno]
    agenda = negocio["cliente"].get(f"/api/reservas/negocios/{negocio['id']}/agenda", headers=negocio["dueno"]).json()
    assert [t["reserva_id"] for t in agenda["por_mover"]] == [turno]
    # Si borra lo de hoy, vuelve a valer lo que había elegido para la ausencia de antes.
    de_hoy = hecho["ausencia"]["id"]
    quedo = negocio["cliente"].post(f"{negocio['base']}/{de_hoy}/baja", headers=negocio["dueno"]).json()
    assert quedo["pendientes"] == [] and len(quedo["ausencias"]) == 1
    # Otra ausencia nueva encima: en la vista previa sale para mover, y si elige atenderlo igual, vale para las dos.
    vista = negocio["cliente"].post(f"{negocio['base']}/vista", json=_cuerpo(negocio, LUNES, recurso=None),
                                    headers=negocio["dueno"]).json()
    assert [(t["reserva_id"], t["eleccion"]) for t in vista["turnos"]] == [(turno, "mover")]
    con_las_dos = _cargar(negocio, LUNES, recurso=None, turnos=[{"reserva_id": turno, "eleccion": "atiendo"}])
    assert con_las_dos["pendientes"] == [] and len(con_las_dos["ausencias"]) == 2


def test_las_elecciones_se_anotan_con_la_ausencia_ya_guardada_y_sin_el_negocio_tomado(negocio, monkeypatch):
    """Quien confirma un pago toma la reserva y después espera al negocio. Si cargar una ausencia tocara la reserva con
    el negocio tomado para cambiar, en Postgres se quedarían esperándose uno al otro."""
    turno = _turno(negocio, "uno", MARTES, "9:00")
    anotar_de_verdad, vistas = ausencias._anotar_eleccion, []

    def anotar(negocio_id, reserva_id, atiendo, momento):
        with sesion() as s:  # otra conexión: ve solo lo que ya se guardó
            reserva = s.get(Reserva, reserva_id) if disponibilidad.es_id(reserva_id) else None
            vistas.append((s.scalar(select(func.count()).select_from(Excepcion)),
                           reserva.se_atiende_igual if reserva else "no está"))
        return anotar_de_verdad(negocio_id, reserva_id, atiendo, momento)

    monkeypatch.setattr(ausencias, "_anotar_eleccion", anotar)
    _cargar(negocio, MARTES, turnos=[{"reserva_id": turno, "eleccion": "atiendo"}])
    assert vistas == [(1, None)] and _reserva(turno).se_atiende_igual is not None
    # Lo mismo al editarla y desde los pendientes de la agenda.
    ausencia = ausencias.ver(negocio["id"], ahora=AHORA).ausencias[0]
    r = negocio["cliente"].put(f"{negocio['base']}/{ausencia.id}", headers=negocio["dueno"],
                               json=_cuerpo(negocio, MARTES, huella=ausencia.huella) | {"turnos": [{"reserva_id": turno, "eleccion": "mover"}]})
    assert r.status_code == 200 and [t["reserva_id"] for t in r.json()["pendientes"]] == [turno]
    r = negocio["cliente"].post(f"/api/reservas/negocios/{negocio['id']}/agenda/reservas/{turno}/ausencia",
                                json={"reserva_id": turno, "eleccion": "atiendo"}, headers=negocio["dueno"])
    assert r.status_code == 200 and r.json()["pendientes"] == [] and len(vistas) == 3
    # Un turno de otro negocio, o que no existe, no se toca.
    for otro in ("f" * 32, "no-es-un-id"):
        r = negocio["cliente"].post(f"/api/reservas/negocios/{negocio['id']}/agenda/reservas/{otro}/ausencia",
                                    json={"reserva_id": otro, "eleccion": "atiendo"}, headers=negocio["dueno"])
        assert r.status_code in (404, 422), r.text


def test_la_lista_de_ausencias_no_se_guarda_en_ningun_cache(negocio):
    _cargar(negocio, MARTES, rotulo="vacaciones")
    r = negocio["cliente"].get(negocio["base"], headers=negocio["dueno"])
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.json()["ausencias"][0]["rotulo"] == "vacaciones"


def test_hay_un_tope_de_ausencias_y_dias_cerrados_por_negocio(negocio):
    """Cada ausencia se vuelve a abrir en cada consulta de horarios, también las públicas: sin tope, quien tiene la
    llave de una agenda (la del demo se muestra en las charlas) podría cargar miles."""
    def guardadas() -> int:
        with sesion() as s:
            return s.scalar(select(func.count()).select_from(Excepcion).where(Excepcion.negocio_id == negocio["id"]))

    de_antes = guardadas()
    with sesion() as s:
        # Una que ya pasó y una que se repetía y terminó no cuentan: no les queda nada por delante.
        s.add(Excepcion(negocio_id=negocio["id"], tipo="cierre", desde=ausencias._instante(LUNES - timedelta(days=14), 0),
                        hasta=ausencias._instante(LUNES - timedelta(days=13), 0)))
        s.add(Excepcion(negocio_id=negocio["id"], tipo="cierre", desde=ausencias._instante(LUNES - timedelta(days=56), 180),
                        hasta=ausencias._instante(LUNES - timedelta(days=56), 185), repite_cada=7,
                        repite_hasta=LUNES - timedelta(days=28)))
        s.add_all(Excepcion(negocio_id=negocio["id"], tipo="cierre", desde=ausencias._instante(MARTES, 180),
                            hasta=ausencias._instante(MARTES, 185), repite_cada=7)
                  for _ in range(bloqueos.TOPE_DE_CIERRES - 1))
        s.commit()
    _cargar(negocio, MARTES, hora_desde="03:00", hora_hasta="03:05", repite_cada_dias=7)  # la número 200 entra
    lleno = guardadas()
    assert lleno == de_antes + 2 + bloqueos.TOPE_DE_CIERRES
    otra = negocio["cliente"].post(negocio["base"], headers=negocio["dueno"], json={
        "desde": MIERCOLES.isoformat(), "hora_desde": "03:00", "hora_hasta": "03:05", "repite_cada_dias": 7})
    assert otra.status_code == 409 and "máximo" in otra.json()["detail"]
    hoy = negocio["cliente"].post(f"{negocio['base']}/hoy", json={}, headers=negocio["dueno"])
    assert hoy.status_code == 409
    with pytest.raises(reservas.TransicionInvalida):
        bloqueos.cerrar(negocio["id"], desde=JUEVES, ahora=A.AHORA)
    assert guardadas() == lleno
    # Editar tampoco es una puerta: la que ya pasó no contaba, y no se puede volver una de más adelante.
    with sesion() as s:
        pasada = s.scalars(select(Excepcion).where(Excepcion.negocio_id == negocio["id"],
                                                   Excepcion.hasta < A.AHORA, Excepcion.repite_cada == 0)).one()
        vieja, huella = pasada.id, ausencias._huella(pasada)
    corrida = negocio["cliente"].put(f"{negocio['base']}/{vieja}", headers=negocio["dueno"], json={
        "desde": JUEVES.isoformat(), "hora_desde": "03:00", "hora_hasta": "03:05", "repite_cada_dias": 7,
        "huella": huella})
    assert corrida.status_code == 409 and "máximo" in corrida.json()["detail"]
    # Las que cuentan son las que lee una consulta de horarios: ni una más.
    with sesion() as s:
        leidas = {e.id for e, _, _ in disponibilidad.cierres_entre(
            s, negocio["id"], A.AHORA, A.AHORA + timedelta(days=60))}
    assert len(leidas) == bloqueos.TOPE_DE_CIERRES
    # Borrando una vuelve a haber lugar.
    una = negocio["cliente"].get(negocio["base"], headers=negocio["dueno"]).json()["ausencias"][0]["id"]
    assert negocio["cliente"].post(f"{negocio['base']}/{una}/baja", headers=negocio["dueno"]).status_code == 200
    _cargar(negocio, MIERCOLES, hora_desde="03:00", hora_hasta="03:05")


def test_una_ausencia_que_ya_empezo_no_se_corre_para_atras(negocio, monkeypatch):
    """Al editar una ausencia en curso se aceptaba cualquier «desde» pasado, hasta el año 1."""
    ausencia = _cargar(negocio, LUNES, MIERCOLES)["ausencias"][0]
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(MARTES, "10:00"))
    editar = lambda desde: negocio["cliente"].put(  # noqa: E731
        f"{negocio['base']}/{ausencia['id']}", headers=negocio["dueno"],
        json=_cuerpo(negocio, desde, MIERCOLES, recurso=None, huella=ausencia["huella"]))
    for desde in (date(1, 1, 1), LUNES - timedelta(days=1)):
        r = editar(desde)
        assert r.status_code == 422 and "ya empezó" in r.json()["detail"], r.text
    assert editar(LUNES).status_code == 200  # el día en que empezó sí



def test_una_ausencia_de_hoy_con_las_horas_ya_pasadas_no_se_carga(negocio, monkeypatch):
    """A las 15 alguien carga «hoy de 8 a 9» (quiso poner 20 a 21): respondía «quedó cargada» y no aparecía en la
    lista, porque ya no cerraba nada. Tampoco contaba para el tope."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: bsas(LUNES, "15:00"))
    cuerpo = _cuerpo(negocio, LUNES, hora_desde="08:00", hora_hasta="09:00")
    for ruta in (negocio["base"], f"{negocio['base']}/vista"):
        r = negocio["cliente"].post(ruta, headers=negocio["dueno"], json=cuerpo)
        assert r.status_code == 422 and "ya pasó" in r.json()["detail"], r.text
    # La que todavía no terminó, y la que se repite, sí.
    _cargar(negocio, LUNES, hora_desde="14:00", hora_hasta="16:00")
    _cargar(negocio, LUNES, hora_desde="08:00", hora_hasta="09:00", repite_cada_dias=7)
