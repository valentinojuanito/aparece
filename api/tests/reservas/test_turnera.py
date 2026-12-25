"""La turnera (turnera.py, turnera_base.py y las rutas de «Mis horarios»).

Nadie la carga mes a mes: la semana se repite sola y la ventana avanza con el reloj. Cambiar el horario nunca cancela ni
mueve un turno dado. La primera turnera de un negocio no ofrece nada hasta que Aparecé la aprueba; después el dueño
cambia solo. Cada cambio queda en el historial y el último se deshace.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import bloqueos, disponibilidad, feriados, llave_agenda, turnera, turnera_base
from app.reservas.disponibilidad import horarios_libres
from app.reservas.modelos import Bloqueo, CambioDeTurnera, DiaSuelto, Negocio, Regla, Reserva

from . import ayudas as A
from .ayudas import DOMINGO, JUEVES, LUNES, MARTES, MIERCOLES, SABADO, VIERNES, bsas

AHORA = A.AHORA
CLAVE = "clave-larga-del-panel-de-reservas-0001"
PANEL = {"X-Clave": CLAVE}
MANANA_Y_TARDE = [{"dia": dia, "desde": desde, "hasta": hasta} for dia in range(5)
                  for desde, hasta in (("09:00", "13:00"), ("15:00", "19:00"))]


def _semana(*tramos) -> dict:
    return {"horario": [{"dia": dia, "desde": desde, "hasta": hasta} for dia, desde, hasta in tramos]}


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
    datos["base"] = f"/api/reservas/negocios/{datos['id']}/agenda/horarios"
    datos["cliente"] = cliente
    return datos


def _libres(negocio, dia: date, hasta: date | None = None, *, recurso: str | None = None, ahora=AHORA) -> list[str]:
    with sesion() as s:
        from app.reservas.modelos import Servicio
        libres = horarios_libres(s, s.get(Servicio, negocio["servicio"]), dia, hasta or dia, ahora=ahora)
    return [h.inicio.astimezone(A.ZONA_HORARIA).strftime("%H:%M") for h in libres
            if recurso is None or h.recurso_id == negocio[recurso]]


def _poner(negocio, recurso: str, cuerpo: dict, *, quien: str = "dueno", **esperado):
    r = negocio["cliente"].put(f"{negocio['base']}/profesionales/{negocio[recurso]}/semana", json=cuerpo,
                               headers=negocio["dueno"] if quien == "dueno" else PANEL)
    assert r.status_code == esperado.get("estado", 200), r.text
    return r.json()


# --- La ventana avanza sola ---


def test_la_turnera_no_se_carga_mes_a_mes_con_la_fecha_corrida_60_dias_sigue_habiendo_turnos(negocio):
    for dias in (0, 60, 400):
        momento = AHORA + timedelta(days=dias)
        hoy = momento.astimezone(A.ZONA_HORARIA).date()
        con_turnos = {d for d in (hoy + timedelta(days=n) for n in range(31)) if _libres(negocio, d, ahora=momento)}
        assert len(con_turnos) >= 18, dias  # todos los días de semana de la ventana, menos algún feriado
        assert all(d.weekday() < 5 for d in con_turnos)
        assert max(con_turnos) > hoy + timedelta(days=24), "la ventana de 30 días llega hasta el final"
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Regla)) == 10  # las mismas reglas de siempre: nadie cargó nada


# --- La semana, con «vale desde» ---


def test_cambiar_la_semana_vale_desde_hoy_y_solo_para_ese_profesional(negocio):
    respuesta = _poner(negocio, "uno", _semana((0, "14:00", "16:00")))
    assert _libres(negocio, LUNES, recurso="uno") == ["14:00", "14:30", "15:00", "15:30"]
    assert _libres(negocio, MARTES, recurso="uno") == []
    assert _libres(negocio, LUNES, recurso="dos")[0] == "09:00"
    uno = respuesta["profesionales"][0]
    assert uno["horario"] == [{"dia": 0, "desde": "14:00", "hasta": "16:00"}] and uno["proximas"] == []
    assert respuesta["historial"][0]["resumen"] == "Dra. Uno: lunes de 14 a 16."
    assert respuesta["historial"][0]["quien"] == "dueno" and respuesta["se_puede_deshacer"]


def test_vale_desde_una_fecha_la_semana_de_hoy_sigue_hasta_el_dia_anterior(negocio):
    respuesta = _poner(negocio, "uno", _semana((0, "15:00", "17:00"), (3, "15:00", "17:00")) | {
        "vale_desde": JUEVES.isoformat()})
    assert _libres(negocio, LUNES, recurso="uno")[0] == "09:00"
    assert _libres(negocio, MIERCOLES, recurso="uno")[0] == "09:00"
    assert _libres(negocio, JUEVES, recurso="uno") == ["15:00", "15:30", "16:00", "16:30"]
    assert _libres(negocio, VIERNES, recurso="uno") == []
    assert _libres(negocio, LUNES + timedelta(days=7), recurso="uno") == ["15:00", "15:30", "16:00", "16:30"]
    uno = respuesta["profesionales"][0]
    assert len(uno["horario"]) == 5 and uno["proximas"] == [{"vale_desde": JUEVES.isoformat(), "horario": [
        {"dia": 0, "desde": "15:00", "hasta": "17:00"}, {"dia": 3, "desde": "15:00", "hasta": "17:00"}]}]
    assert respuesta["historial"][0]["resumen"] == "Dra. Uno: lunes de 15 a 17; jueves de 15 a 17, desde el jueves 17/12/2026."


def test_un_cambio_para_mas_adelante_reemplaza_lo_que_estaba_cargado_para_despues(negocio):
    _poner(negocio, "uno", _semana((0, "15:00", "17:00")) | {"vale_desde": (LUNES + timedelta(days=14)).isoformat()})
    _poner(negocio, "uno", _semana((1, "10:00", "11:00")) | {"vale_desde": JUEVES.isoformat()})
    assert _libres(negocio, LUNES + timedelta(days=14), recurso="uno") == []  # vale lo último que se dijo
    assert _libres(negocio, MARTES + timedelta(days=14), recurso="uno") == ["10:00", "10:30"]
    assert _libres(negocio, MARTES, recurso="uno")[0] == "09:00"


@pytest.mark.parametrize("cuerpo", [
    _semana((0, "09:00", "13:00"), (0, "12:00", "15:00")),  # se pisan
    _semana((0, "13:00", "09:00")),  # al revés
    _semana((0, "09:07", "13:00")),  # no es múltiplo de 5
    _semana((7, "09:00", "13:00")),
    _semana((0, "09:00", "13:00")) | {"vale_desde": "2026-12-01"},  # ya pasó
    _semana((0, "09:00", "13:00")) | {"vale_desde": "2029-01-01"},
    _semana((0, "09:00", "13:00")) | {"nota": "Juan Pérez, dolor de muela"},
])
def test_un_horario_mal_armado_no_entra_y_no_cambia_nada(negocio, cuerpo):
    r = negocio["cliente"].put(f"{negocio['base']}/profesionales/{negocio['uno']}/semana", json=cuerpo,
                               headers=negocio["dueno"])
    assert r.status_code == 422, r.text
    assert "muela" not in r.text
    assert _libres(negocio, LUNES, recurso="uno")[0] == "09:00"
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(CambioDeTurnera)) == 0


def test_cambiar_el_horario_no_cancela_ni_mueve_un_turno_ya_dado(negocio):
    with sesion() as s:
        from app.reservas.modelos import Recurso, Servicio
        sv, rec = s.get(Servicio, negocio["servicio"]), s.get(Recurso, negocio["uno"])
        reserva = A.reservar(s, sv, rec, bsas(LUNES, "9:00"))
        otra = A.reservar(s, sv, rec, bsas(LUNES + timedelta(days=7), "10:00"))
        ids = (reserva.id, otra.id)
    respuesta = _poner(negocio, "uno", _semana((0, "14:00", "18:00")))
    assert respuesta["avisos"] == ["2 turnos ya dados quedaron fuera del horario nuevo: siguen en pie. Si no se atienden, "
                                   "hay que moverlos o cancelarlos desde la agenda."]
    with sesion() as s:
        for reserva_id, hora in zip(ids, ("9:00", "10:00")):
            reserva = s.get(Reserva, reserva_id)
            assert reserva.estado == "confirmada" and reserva.inicio.astimezone(A.ZONA_HORARIA).strftime("%-H:%M") == hora
    # Y el horario viejo ya no se ofrece, tampoco al lado del turno que quedó.
    assert _libres(negocio, LUNES, recurso="uno")[0] == "14:00"
    # Deshacer tampoco los toca, y deja de avisar: volvieron a quedar adentro.
    r = negocio["cliente"].post(f"{negocio['base']}/deshacer", headers=negocio["dueno"])
    assert r.status_code == 200 and r.json()["avisos"] == []
    assert _libres(negocio, LUNES, recurso="uno")[:2] == ["09:30", "10:00"]  # las 9:00 siguen tomadas


# --- Un día suelto ---


def test_un_dia_suelto_con_otro_horario_vale_solo_ese_dia(negocio):
    url = f"{negocio['base']}/profesionales/{negocio['uno']}/dias/{MARTES.isoformat()}"
    r = negocio["cliente"].put(url, json={"horario": [{"desde": "16:00", "hasta": "17:00"}]}, headers=negocio["dueno"])
    assert r.status_code == 200, r.text
    assert _libres(negocio, MARTES, recurso="uno") == ["16:00", "16:30"]
    assert _libres(negocio, MARTES, recurso="dos")[0] == "09:00"
    assert _libres(negocio, MARTES + timedelta(days=7), recurso="uno")[0] == "09:00"
    uno = r.json()["profesionales"][0]
    assert uno["dias_sueltos"] == [{"dia": MARTES.isoformat(), "dia_semana": "martes",
                                    "horario": [{"desde": "16:00", "hasta": "17:00"}]}]
    assert r.json()["historial"][0]["resumen"] == "Dra. Uno: el martes 15/12/2026 atiende de 16 a 17."
    # Ponerlo de nuevo lo reemplaza; sacarlo vuelve al horario de siempre.
    negocio["cliente"].put(url, json={"horario": [{"desde": "10:00", "hasta": "11:00"}]}, headers=negocio["dueno"])
    assert _libres(negocio, MARTES, recurso="uno") == ["10:00", "10:30"]
    r = negocio["cliente"].post(url + "/baja", headers=negocio["dueno"])
    assert r.status_code == 200 and r.json()["profesionales"][0]["dias_sueltos"] == []
    assert _libres(negocio, MARTES, recurso="uno")[0] == "09:00"
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(DiaSuelto)) == 0


def test_abrir_un_dia_que_normalmente_no_atiende(negocio):
    assert _libres(negocio, SABADO) == []
    r = negocio["cliente"].put(f"{negocio['base']}/profesionales/{negocio['dos']}/dias/{SABADO.isoformat()}",
                               json={"horario": [{"desde": "09:00", "hasta": "10:00"}]}, headers=negocio["dueno"])
    assert r.status_code == 200, r.text
    assert _libres(negocio, SABADO) == ["09:00", "09:30"] == _libres(negocio, SABADO, recurso="dos")
    assert _libres(negocio, SABADO + timedelta(days=7)) == []


def test_un_dia_suelto_en_un_feriado_lo_abre_solo_para_ese_profesional(negocio):
    navidad = date(2026, 12, 25)  # viernes
    assert feriados.nombre(navidad) and _libres(negocio, navidad) == []
    negocio["cliente"].put(f"{negocio['base']}/profesionales/{negocio['uno']}/dias/{navidad.isoformat()}",
                           json={"horario": [{"desde": "10:00", "hasta": "11:00"}]}, headers=negocio["dueno"])
    assert _libres(negocio, navidad) == ["10:00", "10:30"] == _libres(negocio, navidad, recurso="uno")


def test_una_ausencia_gana_sobre_un_dia_suelto(negocio):
    negocio["cliente"].put(f"{negocio['base']}/profesionales/{negocio['uno']}/dias/{SABADO.isoformat()}",
                           json={"horario": [{"desde": "09:00", "hasta": "10:00"}]}, headers=negocio["dueno"])
    bloqueos.cerrar(negocio["id"], desde=SABADO, recurso_id=negocio["uno"], ahora=AHORA)
    assert _libres(negocio, SABADO) == []


@pytest.mark.parametrize("cuerpo", [{"horario": []}, {"horario": [{"desde": "10:00", "hasta": "09:00"}]},
                                    {"horario": [{"desde": "09:00", "hasta": "11:00"}, {"desde": "10:00", "hasta": "12:00"}]},
                                    {"horario": [{"desde": "09:00", "hasta": "11:00"}], "motivo": "congreso"}])
def test_un_dia_suelto_mal_armado_no_entra(negocio, cuerpo):
    r = negocio["cliente"].put(f"{negocio['base']}/profesionales/{negocio['uno']}/dias/{MARTES.isoformat()}",
                               json=cuerpo, headers=negocio["dueno"])
    assert r.status_code == 422, r.text


# --- El historial y «Deshacer» ---


def test_deshacer_vuelve_al_horario_de_antes_solo_el_ultimo_y_una_vez(negocio):
    _poner(negocio, "uno", _semana((0, "14:00", "16:00")))
    _poner(negocio, "uno", _semana((2, "08:00", "09:00")), quien="aparece")
    r = negocio["cliente"].post(f"{negocio['base']}/deshacer", headers=negocio["dueno"])
    assert r.status_code == 200, r.text
    datos = r.json()
    assert _libres(negocio, LUNES, recurso="uno") == ["14:00", "14:30", "15:00", "15:30"]  # el cambio anterior queda
    assert [(c["tipo"], c["quien"], c["deshecho"]) for c in datos["historial"]] == [
        ("deshizo", "dueno", False), ("semana", "aparece", True), ("semana", "dueno", False)]
    assert datos["historial"][0]["resumen"] == "Se deshizo: Dra. Uno: miércoles de 8 a 9."
    assert not datos["se_puede_deshacer"]
    r = negocio["cliente"].post(f"{negocio['base']}/deshacer", headers=negocio["dueno"])
    assert r.status_code == 422 and "deshacer" in r.json()["detail"]
    assert _libres(negocio, LUNES, recurso="uno")[0] == "14:00"


def test_deshacer_un_dia_suelto_y_un_cambio_para_mas_adelante(negocio):
    _poner(negocio, "uno", _semana((0, "15:00", "17:00")) | {"vale_desde": JUEVES.isoformat()})
    negocio["cliente"].put(f"{negocio['base']}/profesionales/{negocio['uno']}/dias/{SABADO.isoformat()}",
                           json={"horario": [{"desde": "09:00", "hasta": "10:00"}]}, headers=negocio["dueno"])
    negocio["cliente"].post(f"{negocio['base']}/deshacer", headers=negocio["dueno"])
    assert _libres(negocio, SABADO) == []
    # El cambio de antes sigue cargado, con su «vale desde».
    assert _libres(negocio, LUNES, recurso="uno")[0] == "09:00"
    assert _libres(negocio, LUNES + timedelta(days=7), recurso="uno") == ["15:00", "15:30", "16:00", "16:30"]


def test_lo_raro_se_marca_y_no_frena_nada(negocio):
    de_noche = _poner(negocio, "uno", _semana((0, "20:00", "23:00")))
    assert de_noche["historial"][0]["raros"] == ["Abre de noche (antes de las 6 o después de las 22)."]
    domingo = _poner(negocio, "uno", _semana((6, "10:00", "12:00")))
    assert domingo["historial"][0]["raros"] == ["Abre un domingo, y antes no."]
    assert _libres(negocio, DOMINGO, recurso="uno") == ["10:00", "10:30", "11:00", "11:30"]  # entró igual
    otra_vez = _poner(negocio, "uno", _semana((6, "10:00", "13:00")))
    assert otra_vez["historial"][0]["raros"] == []  # el domingo ya lo atendía
    _poner(negocio, "dos", _semana())
    sin_nada = _poner(negocio, "uno", _semana())
    assert sin_nada["historial"][0]["raros"] == ["Queda sin horarios en los próximos 30 días."]
    assert sin_nada["historial"][0]["resumen"] == "Dra. Uno: no atiende."


# --- Quién puede ---


def test_sin_la_llave_o_con_la_de_otro_negocio_no_se_ve_ni_se_cambia(negocio):
    with sesion() as s:
        otro = A.negocio(s, id="otro-consultorio")
        A.recurso(s, otro)
        s.commit()
    de_otro = {"X-Agenda": llave_agenda.generar("otro-consultorio").llave}
    c, base, uno = negocio["cliente"], negocio["base"], negocio["uno"]
    cuerpo = _semana((0, "14:00", "16:00"))
    for cabeceras in ({}, de_otro, {"X-Agenda": "x" * 43}, {"X-Clave": "no-es-la-clave-del-panel-de-reservas"}):
        assert c.get(base, headers=cabeceras).status_code == 401
        assert c.put(f"{base}/profesionales/{uno}/semana", json=cuerpo, headers=cabeceras).status_code == 401
        assert c.put(f"{base}/profesionales/{uno}/dias/{MARTES}", json={"horario": [{"desde": "09:00", "hasta": "10:00"}]},
                     headers=cabeceras).status_code == 401
        assert c.post(f"{base}/profesionales/{uno}/dias/{MARTES}/baja", headers=cabeceras).status_code == 401
        assert c.post(f"{base}/deshacer", headers=cabeceras).status_code == 401
        assert c.post(f"{base}/confirmacion", headers=cabeceras).status_code == 401
        assert c.post(f"{base}/borrador", json={"texto": "lunes de 9 a 12"}, headers=cabeceras).status_code == 401
        assert c.post(f"/api/reservas/negocios/{negocio['id']}/agenda/bloqueos/varios", headers=cabeceras, json={
            "turnos": [{"dia": LUNES.isoformat(), "hora": "09:00", "duracion_minutos": 30, "recurso_id": uno}]}
        ).status_code == 401
    assert _libres(negocio, LUNES, recurso="uno")[0] == "09:00"
    # Con la llave propia, el profesional de otro negocio no existe.
    r = c.put(f"{base}/profesionales/{uno}/semana", json=cuerpo, headers=de_otro | {})
    assert r.status_code == 401
    with sesion() as s:
        from app.reservas.modelos import Recurso
        ajeno = s.scalar(select(Recurso.id).where(Recurso.negocio_id == "otro-consultorio"))
    r = c.put(f"{base}/profesionales/{ajeno}/semana", json=cuerpo, headers=negocio["dueno"])
    assert r.status_code == 404


def test_con_la_clave_del_panel_se_puede_lo_mismo_y_queda_anotado_quien(negocio):
    c, base = negocio["cliente"], negocio["base"]
    assert c.get(base, headers=PANEL).status_code == 200
    datos = _poner(negocio, "uno", _semana((0, "14:00", "16:00")), quien="aparece")
    assert datos["historial"][0]["quien"] == "aparece"
    assert c.post(f"{base}/deshacer", headers=PANEL).json()["historial"][0]["quien"] == "aparece"


# --- La primera turnera la aprueba Aparecé ---


def test_una_turnera_sin_aprobar_no_ofrece_nada_en_ningun_lado(negocio):
    with sesion() as s:
        s.get(Negocio, negocio["id"]).turnera_estado = "borrador"
        s.commit()
    c = negocio["cliente"]
    assert _libres(negocio, LUNES, LUNES + timedelta(days=30)) == []
    r = c.get(f"/api/reservas/negocios/{negocio['id']}/horarios", params={"servicio_id": negocio["servicio"]})
    assert r.status_code == 200 and r.json()["horarios"] == []
    # Reservar con un horario_id armado a mano tampoco entra.
    horario_id = disponibilidad.armar_horario_id(negocio["servicio"], negocio["uno"], bsas(LUNES, "9:00"))
    r = c.post("/api/reservas/reservas", json={"horario_id": horario_id, "nombre": "Ana Prueba", "telefono": "11 5555-0000"})
    assert r.status_code == 409, r.text
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva)) == 0


def test_el_dueno_confirma_queda_para_revisar_y_recien_con_la_clave_se_ofrece(negocio):
    with sesion() as s:
        s.get(Negocio, negocio["id"]).turnera_estado = "borrador"
        s.commit()
    c, base = negocio["cliente"], negocio["base"]
    assert c.get(base, headers=negocio["dueno"]).json()["estado"] == "borrador"
    # Mientras es un borrador el dueño la corrige igual.
    assert _poner(negocio, "uno", _semana((0, "10:00", "12:00")))["estado"] == "borrador"
    r = c.post(f"{base}/confirmacion", headers=negocio["dueno"])
    assert r.status_code == 200 and r.json()["estado"] == "para_revisar"
    assert r.json()["historial"][0]["tipo"] == "confirmo" and not r.json()["se_puede_deshacer"] is False
    assert _libres(negocio, LUNES) == []
    # El dueño no la puede aprobar: esa ruta es solo del panel.
    aprobar = f"/api/reservas/admin/negocios/{negocio['id']}/turnera/aprobacion"
    assert c.post(aprobar, headers=negocio["dueno"]).status_code == 401
    assert _libres(negocio, LUNES) == []
    r = c.post(aprobar, headers=PANEL)
    assert r.status_code == 200 and r.json()["estado"] == "aprobada"
    assert r.json()["historial"][0]["quien"] == "aparece"
    assert _libres(negocio, LUNES, recurso="uno") == ["10:00", "10:30", "11:00", "11:30"]
    # Aprobada no vuelve atrás: confirmar de nuevo no cambia nada, y el dueño cambia solo y vale al instante.
    assert c.post(f"{base}/confirmacion", headers=negocio["dueno"]).json()["estado"] == "aprobada"
    assert _poner(negocio, "uno", _semana((0, "16:00", "17:00")))["estado"] == "aprobada"
    assert _libres(negocio, LUNES, recurso="uno") == ["16:00", "16:30"]
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(CambioDeTurnera).where(CambioDeTurnera.tipo == "aprobo")) == 1


def test_cambios_de_los_negocios_lo_raro_arriba_y_los_que_esperan_aprobacion(negocio):
    with sesion() as s:
        otro = A.negocio(s, id="otro-consultorio", nombre="Otro consultorio", turnera_estado="para_revisar")
        A.recurso(s, otro)
        demo = A.negocio(s, id="un-demo", nombre="Un demo", demo=True, turnera_estado="borrador")
        rec_demo = A.recurso(s, demo)
        s.commit()
        demo_recurso = rec_demo.id
    turnera.poner_semana("un-demo", demo_recurso, turnera.SemanaNueva(horario=[]), quien="dueno", ahora=AHORA)
    _poner(negocio, "uno", _semana((6, "10:00", "12:00")))  # raro
    _poner(negocio, "dos", _semana((0, "10:00", "12:00")), quien="aparece")
    c = negocio["cliente"]
    assert c.get("/api/reservas/admin/turnera/cambios", headers=negocio["dueno"]).status_code == 401
    datos = c.get("/api/reservas/admin/turnera/cambios", headers=PANEL).json()
    assert datos["para_revisar"] == [{"negocio_id": "otro-consultorio", "negocio": "Otro consultorio",
                                      "estado": "para_revisar"}]
    assert [(x["negocio_id"], x["quien"], bool(x["raros"]), x["se_puede_deshacer"]) for x in datos["cambios"]] == [
        ("consultorio-uno", "dueno", True, False), ("consultorio-uno", "aparece", False, True)]  # sin el demo
    assert datos["cambios"][0]["resumen"] == "Dra. Uno: domingo de 10 a 12."
    # «Deshacer» desde el panel va por /admin (la clave no viaja a otro lado) y queda anotado como de Aparecé.
    ruta = "/api/reservas/admin/negocios/consultorio-uno/turnera/deshacer"
    assert c.post(ruta, headers=negocio["dueno"]).status_code == 401
    hecho = c.post(ruta, headers=PANEL)
    assert hecho.status_code == 200 and (hecho.json()["historial"][0]["quien"], hecho.json()["historial"][0]["tipo"]) \
        == ("aparece", "deshizo")
    assert _libres(negocio, LUNES, recurso="dos") == ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30"]
    assert c.post(ruta, headers=PANEL).status_code == 422  # solo el último y una vez
    assert c.post("/api/reservas/admin/negocios/no-existe/turnera/deshacer", headers=PANEL).status_code == 404


# --- Las turneras de base ---


def test_las_turneras_de_base_son_de_ejemplo_y_sin_precios(negocio):
    c = negocio["cliente"]
    assert c.get("/api/reservas/admin/turnera/bases").status_code == 401
    bases = c.get("/api/reservas/admin/turnera/bases", headers=PANEL).json()["turneras"]
    assert [b["rubro"] for b in bases] == ["odontologia", "estetica", "peluqueria", "kinesiologia"]
    for base in bases:
        assert base["de_ejemplo"] and "de ejemplo" in base["aviso"]
        assert all(sv["precio"] is None and sv["sena"] == 0 and sv["duracion_minutos"] % 5 == 0 for sv in base["servicios"])
        assert len(base["servicios"]) >= 4
        por_dia = {}
        for tramo in base["horario"]:
            por_dia.setdefault(tramo["dia"], []).append((tramo["desde"], tramo["hasta"]))
        assert any(len(ratos) == 2 for ratos in por_dia.values()), "con corte al mediodía"
        turnera.sin_pisarse([(t["dia"], turnera._minutos(t["desde"]), turnera._minutos(t["hasta"])) for t in base["horario"]])
    assert turnera_base.de_base().turneras[0].grilla_minutos == 30


def test_el_alta_con_la_turnera_de_ejemplo_nace_en_borrador_y_no_ofrece_nada(negocio):
    from .test_alta import BASE, datos
    c = negocio["cliente"]
    base = c.get("/api/reservas/admin/turnera/bases", headers=PANEL).json()["turneras"][0]
    cuerpo = datos(nombre="Consultorio de ejemplo", turnera_de_ejemplo=True, grilla_minutos=base["grilla_minutos"],
                   profesionales=[{"nombre": "Dra. Paz", "horario": base["horario"]}],
                   servicios=[{"nombre": sv["nombre"], "duracion_minutos": sv["duracion_minutos"], "precio": None,
                               "sena": 0} for sv in base["servicios"]])
    r = c.post(BASE, json=cuerpo, headers=PANEL)
    assert r.status_code == 201, r.text
    ficha = r.json()
    assert ficha["turnera_estado"] == "borrador" and ficha["grilla_minutos"] == 30
    servicio = ficha["servicios"][0]["id"]
    ver = lambda: c.get(f"/api/reservas/negocios/{ficha['negocio_id']}/horarios",  # noqa: E731
                        params={"servicio_id": servicio}).json()["horarios"]
    assert ver() == []
    # Repetir el mismo pedido (se perdió la respuesta) devuelve el mismo negocio, no un error ni otro.
    assert c.post(BASE, json=cuerpo | {"id": ficha["negocio_id"]}, headers=PANEL).status_code in (201, 409)
    # Editar otro dato sin decir nada de la turnera no la aprueba de costado.
    editado = {k: ficha[k] for k in ("nombre", "rubro", "zona", "direccion", "direccion_publica", "telefono", "email",
                                     "profesionales", "servicios")} | {"zona": "Tolosa"}
    r = c.put(f"{BASE}/{ficha['negocio_id']}", json=editado, headers=PANEL)
    assert r.status_code == 200 and r.json()["turnera_estado"] == "borrador" and ver() == []
    assert c.post(f"{BASE}/{ficha['negocio_id']}/turnera/aprobacion", headers=PANEL).json()["estado"] == "aprobada"
    assert ver() != []
    # Una aprobada no vuelve a borrador porque el formulario lo mande.
    r = c.put(f"{BASE}/{ficha['negocio_id']}", json=editado | {"turnera_de_ejemplo": True}, headers=PANEL)
    assert r.json()["turnera_estado"] == "aprobada" and ver() != []


def test_un_alta_sin_decir_nada_nace_aprobada_como_siempre(negocio):
    from .test_alta import BASE, datos
    r = negocio["cliente"].post(BASE, json=datos(), headers=PANEL)
    assert r.status_code == 201 and r.json()["turnera_estado"] == "aprobada" and r.json()["grilla_minutos"] == 30


def test_editar_el_negocio_en_el_panel_no_pisa_un_horario_cargado_para_mas_adelante(negocio):
    from .test_alta import BASE
    c = negocio["cliente"]
    _poner(negocio, "uno", _semana((0, "15:00", "17:00")) | {"vale_desde": JUEVES.isoformat()})
    ficha = c.get(f"{BASE}/{negocio['id']}", headers=PANEL).json()
    assert len(ficha["profesionales"][0]["horario"]) == 5  # la de hoy, no la que viene
    cuerpo = {k: ficha[k] for k in ("nombre", "rubro", "zona", "direccion", "direccion_publica", "telefono",
                                    "profesionales", "servicios")} | {"email": "turnos@ejemplo.com.ar", "zona": "Tolosa"}
    r = c.put(f"{BASE}/{negocio['id']}", json=cuerpo, headers=PANEL)
    assert r.status_code == 200, r.text
    assert _libres(negocio, LUNES + timedelta(days=7), recurso="uno") == ["15:00", "15:30", "16:00", "16:30"]
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(CambioDeTurnera)) == 1  # no anotó un cambio que no hubo
    # Y si en el panel sí se cambia la semana, queda en el historial como un cambio de Aparecé.
    cuerpo["profesionales"][0]["horario"] = [{"dia": 2, "desde": "08:00", "hasta": "09:00"}]
    assert c.put(f"{BASE}/{negocio['id']}", json=cuerpo, headers=PANEL).status_code == 200
    historial = c.get(negocio["base"], headers=PANEL).json()["historial"]
    assert (historial[0]["quien"], historial[0]["resumen"]) == ("aparece", "Dra. Uno: miércoles de 8 a 9.")
    assert _libres(negocio, MIERCOLES, recurso="uno") == ["08:00", "08:30"]
    # Corregir la semana de hoy en el panel no borra lo que el dueño dejó para más adelante: sigue valiendo desde el
    # jueves, y la semana corregida termina el miércoles.
    assert _libres(negocio, LUNES + timedelta(days=7), recurso="uno") == ["15:00", "15:30", "16:00", "16:30"]
    assert _libres(negocio, MIERCOLES + timedelta(days=7), recurso="uno") == []
    proximas = c.get(negocio["base"], headers=PANEL).json()["profesionales"][0]["proximas"]
    assert [x["vale_desde"] for x in proximas] == [JUEVES.isoformat()]


def test_destildar_de_ejemplo_en_el_panel_aprueba_como_aprobar_y_una_confirmada_no_vuelve_a_borrador(negocio):
    from .test_alta import BASE
    c = negocio["cliente"]
    with sesion() as s:
        s.get(Negocio, negocio["id"]).turnera_estado = "para_revisar"
        s.commit()
    ficha = c.get(f"{BASE}/{negocio['id']}", headers=PANEL).json()
    cuerpo = {k: ficha[k] for k in ("nombre", "rubro", "zona", "direccion", "direccion_publica", "telefono",
                                    "profesionales", "servicios")} | {"email": "turnos@ejemplo.com.ar"}
    # Con la casilla tildada, la que el dueño ya confirmó sigue esperando la aprobación: no vuelve a borrador.
    r = c.put(f"{BASE}/{negocio['id']}", json=cuerpo | {"turnera_de_ejemplo": True}, headers=PANEL)
    assert r.status_code == 200 and r.json()["turnera_estado"] == "para_revisar"
    assert [x["negocio_id"] for x in c.get("/api/reservas/admin/turnera/cambios", headers=PANEL).json()["para_revisar"]] \
        == [negocio["id"]]
    assert _libres(negocio, LUNES) == []
    # Destildarla la aprueba, y queda en el historial igual que «Aprobar».
    r = c.put(f"{BASE}/{negocio['id']}", json=cuerpo | {"turnera_de_ejemplo": False}, headers=PANEL)
    assert r.status_code == 200 and r.json()["turnera_estado"] == "aprobada"
    historial = c.get(negocio["base"], headers=PANEL).json()["historial"]
    assert [(x["quien"], x["tipo"]) for x in historial] == [("aparece", "aprobo")]
    assert _libres(negocio, LUNES) != []
    # Guardar de nuevo no anota otra aprobación.
    c.put(f"{BASE}/{negocio['id']}", json=cuerpo | {"turnera_de_ejemplo": False}, headers=PANEL)
    assert len(c.get(negocio["base"], headers=PANEL).json()["historial"]) == 1


def test_sin_la_turnera_aprobada_la_ficha_publica_no_muestra_un_horario_de_atencion(negocio):
    c = negocio["cliente"]
    ruta = f"/api/reservas/negocios/{negocio['id']}/ficha"
    assert len(c.get(ruta).json()["horario_de_atencion"]) == 5
    with sesion() as s:
        s.get(Negocio, negocio["id"]).turnera_estado = "borrador"
        s.commit()
    assert c.get(ruta).json()["horario_de_atencion"] == []  # una turnera de ejemplo no es el horario de nadie


def test_programar_para_mas_adelante_una_semana_que_repite_franjas_de_la_de_hoy(negocio):
    """«Igual que ahora pero sin el viernes, desde el lunes que viene»: las reglas de hoy y las nuevas tienen el mismo
    día y la misma franja, y la foto para deshacer las tiene que poder ordenar."""
    lunes_que_viene = LUNES + timedelta(days=7)
    cuerpo = {"horario": [{"dia": d, "desde": "09:00", "hasta": "12:00"} for d in range(4)],
              "vale_desde": lunes_que_viene.isoformat()}
    datos = _poner(negocio, "uno", cuerpo)
    assert [x["vale_desde"] for x in datos["profesionales"][0]["proximas"]] == [lunes_que_viene.isoformat()]
    assert _libres(negocio, VIERNES, recurso="uno") != [] and _libres(negocio, VIERNES + timedelta(days=7), recurso="uno") == []
    # Y encima, otro cambio y un día suelto: todos sacan la misma foto.
    _poner(negocio, "uno", cuerpo | {"vale_desde": (lunes_que_viene + timedelta(days=7)).isoformat()})
    r = negocio["cliente"].post(f"{negocio['base']}/deshacer", headers=negocio["dueno"])
    assert r.status_code == 200, r.text
    assert [x["vale_desde"] for x in r.json()["profesionales"][0]["proximas"]] == [lunes_que_viene.isoformat()]


def test_dejar_de_atender_desde_una_fecha_se_ve_en_mis_horarios(negocio):
    lunes_que_viene = LUNES + timedelta(days=7)
    datos = _poner(negocio, "uno", {"horario": [], "vale_desde": lunes_que_viene.isoformat()})
    uno = datos["profesionales"][0]
    assert len(uno["horario"]) == 5  # hoy sigue atendiendo
    assert uno["proximas"] == [{"vale_desde": lunes_que_viene.isoformat(), "horario": []}]
    assert _libres(negocio, VIERNES, recurso="uno") != [] and _libres(negocio, lunes_que_viene, recurso="uno") == []
    # Pasada la fecha, ya es la semana de hoy (vacía) y no queda nada pendiente.
    despues = turnera.ver(negocio["id"], ahora=AHORA + timedelta(days=10)).profesionales[0]
    assert despues.horario == [] and despues.proximas == []


# --- Los turnos que ya tenía dados ---


def _varios(negocio, turnos, **cabeceras):
    return negocio["cliente"].post(f"/api/reservas/negocios/{negocio['id']}/agenda/bloqueos/varios",
                                   json={"turnos": turnos}, headers=cabeceras or negocio["dueno"])


def test_los_turnos_ya_dados_entran_como_horarios_ocupados_y_dejan_de_ofrecerse(negocio):
    fila = lambda dia, hora, minutos=30, recurso="uno": {  # noqa: E731
        "dia": dia.isoformat(), "hora": hora, "duracion_minutos": minutos, "recurso_id": negocio[recurso]}
    r = _varios(negocio, [fila(LUNES, "09:00"), fila(LUNES, "10:00", 60), fila(MARTES, "09:30", recurso="dos"),
                          fila(LUNES, "09:00"),  # repetida en la misma carga
                          fila(LUNES - timedelta(days=3), "09:00"),  # ya pasó
                          fila(LUNES, "09:07")])
    assert r.status_code == 200, r.text
    datos = r.json()
    assert (datos["cargados"], datos["ya_estaban"], datos["con_problemas"]) == (3, 1, 2)
    assert [(f["fila"], f["ok"], f["ya_estaba"]) for f in datos["filas"]] == [
        (1, True, False), (2, True, False), (3, True, False), (4, False, True), (5, False, False), (6, False, False)]
    assert "múltiplos de 5" in datos["filas"][5]["motivo"]
    assert _libres(negocio, LUNES, recurso="uno") == ["09:30", "11:00", "11:30"]
    assert "09:30" not in _libres(negocio, MARTES, recurso="dos")
    # Cargar la misma planilla otra vez no duplica nada.
    datos = _varios(negocio, [fila(LUNES, "09:00"), fila(LUNES, "10:00", 60)]).json()
    assert (datos["cargados"], datos["ya_estaban"]) == (0, 2)
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Bloqueo)) == 3
        assert {b.rotulo for b in s.scalars(select(Bloqueo))} == {""}


def test_un_turno_ya_dado_que_pisa_a_otro_a_medias_es_un_problema_y_no_un_ya_estaba(negocio):
    fila = lambda hora, minutos: {"dia": MARTES.isoformat(), "hora": hora, "duracion_minutos": minutos,  # noqa: E731
                                  "recurso_id": negocio["uno"]}
    datos = _varios(negocio, [fila("10:00", 30), fila("10:00", 60), fila("09:30", 60), fila("10:00", 30)]).json()
    assert (datos["cargados"], datos["ya_estaban"], datos["con_problemas"]) == (1, 1, 2)
    assert [(f["ok"], f["ya_estaba"]) for f in datos["filas"]] == [(True, False), (False, False), (False, False),
                                                                  (False, True)]
    assert "no es el mismo" in datos["filas"][1]["motivo"] and "no es el mismo" in datos["filas"][2]["motivo"]
    # El mismo horario con otro profesional no «ya estaba»: es otro turno, y entra.
    otro = _varios(negocio, [fila("10:00", 30) | {"recurso_id": negocio["dos"]}]).json()
    assert (otro["cargados"], otro["ya_estaban"]) == (1, 0)


def test_un_turno_ya_dado_no_pisa_una_reserva_del_puente(negocio):
    with sesion() as s:
        from app.reservas.modelos import Recurso, Servicio
        A.reservar(s, s.get(Servicio, negocio["servicio"]), s.get(Recurso, negocio["uno"]), bsas(LUNES, "9:00"))
    datos = _varios(negocio, [{"dia": LUNES.isoformat(), "hora": "09:00", "duracion_minutos": 30,
                               "recurso_id": negocio["uno"]}]).json()
    assert (datos["cargados"], datos["con_problemas"]) == (0, 1)
    assert datos["filas"][0]["motivo"] == "Ya hay una reserva a esa hora."


@pytest.mark.parametrize("de_mas", [{"nombre": "Juan Pérez"}, {"telefono": "11 5555-0000"}, {"paciente": "J. P."},
                                    {"motivo": "dolor de muela"}, {"rotulo": "whatsapp"}, {"servicio_id": "x"}])
def test_un_turno_ya_dado_no_acepta_nombre_ni_telefono_ni_ningun_campo_de_mas(negocio, de_mas):
    r = _varios(negocio, [{"dia": LUNES.isoformat(), "hora": "09:00", "duracion_minutos": 30,
                           "recurso_id": negocio["uno"]} | de_mas])
    assert r.status_code == 422, r.text
    assert "Juan" not in r.text and "5555" not in r.text and "muela" not in r.text
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Bloqueo)) == 0
    r = negocio["cliente"].post(f"/api/reservas/negocios/{negocio['id']}/agenda/bloqueos/varios", headers=negocio["dueno"],
                                json={"turnos": [], "comentario": "los de Juan"})
    assert r.status_code == 422


def test_la_carga_tiene_tope(negocio):
    turno = {"dia": LUNES.isoformat(), "hora": "09:00", "duracion_minutos": 30, "recurso_id": negocio["uno"]}
    assert _varios(negocio, [turno] * (bloqueos.TOPE_DE_UNA_CARGA + 1)).status_code == 422
    # Y el tope entra en un pedido: la página manda de a 100.
    assert _varios(negocio, [turno] * bloqueos.TOPE_DE_UNA_CARGA).status_code == 200


# --- «Pasame tu horario» por la API ---


def test_el_borrador_no_guarda_nada_ni_el_texto(negocio):
    c = negocio["cliente"]
    texto = "lunes a viernes de 9 a 13 y de 15 a 19, sábados de 9 a 12, cada 30, la Dra. Paz solo martes y jueves"
    r = c.post(f"{negocio['base']}/borrador", json={"texto": texto}, headers=negocio["dueno"])
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    datos = r.json()
    assert datos["grilla_minutos"] == 30 and [p["nombre"] for p in datos["profesionales"]] == ["Dra. Paz", None]
    assert _libres(negocio, LUNES, recurso="uno")[0] == "09:00"  # no publicó nada
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(CambioDeTurnera)) == 0
        assert s.scalar(select(func.count()).select_from(Regla)) == 10
    r = c.post("/api/reservas/admin/turnera/borrador", json={"texto": texto}, headers=PANEL)
    assert r.status_code == 200 and r.json() == datos
    assert c.post("/api/reservas/admin/turnera/borrador", json={"texto": texto}).status_code == 401


def test_pegar_turnera_valida_el_json_con_formato_fijo(negocio):
    c, url = negocio["cliente"], f"{negocio['base']}/borrador"
    pegada = {"grilla_minutos": 20, "profesionales": [
        {"nombre": "Dra. Paz", "horario": [{"dia": 1, "desde": "09:00", "hasta": "13:00"}]},
        {"nombre": None, "horario": [{"dia": 0, "desde": "09:00", "hasta": "13:00"}]}]}
    r = c.post(url, json={"turnera": pegada}, headers=negocio["dueno"])
    assert r.status_code == 200, r.text
    assert r.json() == pegada | {"preguntas": [], "sin_entender": []}
    malas = [
        pegada | {"aprobar": True},  # un campo de más
        pegada | {"grilla_minutos": 7},
        {"profesionales": []},
        {"profesionales": [{"nombre": "Dra. Paz", "horario": [{"dia": 1, "desde": "13:00", "hasta": "09:00"}]}]},
        {"profesionales": [{"nombre": "Dra. Paz", "horario": [{"dia": 1, "desde": "09:00", "hasta": "13:00"},
                                                               {"dia": 1, "desde": "12:00", "hasta": "15:00"}]}]},
        {"profesionales": [{"nombre": "Dra. Paz", "horario": [], "precio": 0}]},
        {"profesionales": [{"nombre": "Dra. Paz", "horario": []}, {"nombre": "dra. paz", "horario": []}]},
    ]
    for mala in malas:
        assert c.post(url, json={"turnera": mala}, headers=negocio["dueno"]).status_code == 422, mala
    assert c.post(url, json={}, headers=negocio["dueno"]).status_code == 422
    assert c.post(url, json={"texto": "lunes de 9 a 12", "turnera": pegada}, headers=negocio["dueno"]).status_code == 422
    assert c.post(url, json={"texto": "x" * 2001}, headers=negocio["dueno"]).status_code == 422



def test_el_historial_guarda_una_sola_foto_y_hay_un_tope_de_semanas_para_mas_adelante(negocio):
    """Cada cambio guardaba la foto entera del profesional (todas sus semanas) y las semanas «desde tal día» se
    apilaban sin tope: con la llave de una agenda se hacía crecer el historial, y cada cambio costaba más."""
    def fotos() -> int:
        with sesion() as s:
            return s.scalar(select(func.count()).select_from(CambioDeTurnera).where(CambioDeTurnera.antes.is_not(None)))

    def proximas(recurso: str = "uno") -> int:
        datos = negocio["cliente"].get(negocio["base"], headers=negocio["dueno"]).json()
        return len(next(p for p in datos["profesionales"] if p["id"] == negocio[recurso])["proximas"])

    lunes = LUNES + timedelta(days=7)
    for n in range(turnera.SEMANAS_POR_DELANTE):
        _poner(negocio, "uno", _semana((0, "14:00", "16:00")) | {"vale_desde": (lunes + timedelta(days=7 * n)).isoformat()})
    assert fotos() == 1  # solo la del último cambio, que es el único que se deshace
    assert proximas() == turnera.SEMANAS_POR_DELANTE
    una_mas = _semana((0, "14:00", "16:00")) | {
        "vale_desde": (lunes + timedelta(days=7 * turnera.SEMANAS_POR_DELANTE)).isoformat()}
    r = _poner(negocio, "uno", una_mas, estado=422)
    assert "máximo" in r["detail"]
    assert proximas() == turnera.SEMANAS_POR_DELANTE
    # Lo que dice el mensaje es cierto: desde una fecha anterior entra, porque reemplaza a las que le siguen.
    _poner(negocio, "uno", _semana((1, "10:00", "11:00")) | {"vale_desde": (lunes + timedelta(days=14)).isoformat()})
    assert proximas() == 3 and fotos() == 1
    # Y el otro profesional tiene su propio tope.
    _poner(negocio, "dos", una_mas)
    # Deshacer sigue andando con la única foto que queda.
    assert negocio["cliente"].post(f"{negocio['base']}/deshacer", headers=negocio["dueno"]).status_code == 200


def test_una_carga_de_muchos_turnos_cuenta_como_varios_pedidos_para_el_limite(negocio, monkeypatch):
    """Cada fila es un alta en su propia transacción: 150 filas no pueden pesar lo mismo que un pedido solo."""
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "4")
    from fastapi.testclient import TestClient

    from app.main import app
    from app.reservas import rutas

    fila = {"recurso_id": negocio["uno"], "dia": LUNES.isoformat(), "hora": "09:00", "duracion_minutos": 30}
    ruta = f"/api/reservas/negocios/{negocio['id']}/agenda/bloqueos/varios"
    with TestClient(app) as web:  # un arranque nuevo, ya con el límite en 4
        chica = web.post(ruta, json={"turnos": [fila] * rutas.FILAS_POR_PEDIDO}, headers=negocio["dueno"])
        assert chica.status_code == 200  # gastó un pedido
        grande = web.post(ruta, json={"turnos": [fila] * (rutas.FILAS_POR_PEDIDO * 3)}, headers=negocio["dueno"])
        assert grande.status_code == 200  # gastó tres
        assert web.post(ruta, json={"turnos": [fila]}, headers=negocio["dueno"]).status_code == 429


def test_una_carga_que_no_entra_en_el_limite_no_se_lleva_los_lugares_que_quedaban(negocio, monkeypatch):
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "4")
    from fastapi.testclient import TestClient

    from app.main import app
    from app.reservas import rutas

    fila = {"recurso_id": negocio["uno"], "dia": LUNES.isoformat(), "hora": "09:00", "duracion_minutos": 30}
    ruta = f"/api/reservas/negocios/{negocio['id']}/agenda/bloqueos/varios"
    with TestClient(app) as web:
        assert web.post(ruta, json={"turnos": [fila] * (rutas.FILAS_POR_PEDIDO * 2)}, headers=negocio["dueno"]).status_code == 200
        no_entra = web.post(ruta, json={"turnos": [fila] * (rutas.FILAS_POR_PEDIDO * 3)}, headers=negocio["dueno"])
        assert no_entra.status_code == 429 and int(no_entra.headers["retry-after"]) >= 1
        # Los dos lugares que quedaban siguen ahí.
        assert [web.post(ruta, json={"turnos": [fila]}, headers=negocio["dueno"]).status_code for _ in range(3)] == [200, 200, 429]
