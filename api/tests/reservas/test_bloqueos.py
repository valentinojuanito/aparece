"""Lo que el dueño hace desde su link privado: ocupar horarios que dio por fuera, liberarlos, cerrar días y cambiar su link.

Lo central: ocupar usa los mismos bloques que una reserva, así que nunca pisa una ni una seña se cobra sobre un horario
ocupado; y la carrera entre los dos la decide la base.
"""

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import agenda, bloqueos, disponibilidad, llave_agenda, metricas, reservas, semilla
from app.reservas.disponibilidad import DatoInvalido, armar_horario_id, consultar_horarios
from app.reservas.modelos import Bloque, Bloqueo, Contador, Excepcion, Negocio, Recurso, Reserva, Servicio
from app.reservas.reservas import HorarioOcupado

from . import ayudas as A
from .ayudas import JUEVES, MARTES, MIERCOLES, VIERNES, bsas

AHORA = bsas(MARTES, "10:00")
CLAVE = "clave-larga-del-panel-de-reservas-0001"
PANEL = {"X-Clave": CLAVE}
REAL, OTRO, DEMO = "estetica-real", "otro-real", "consultorio-demo"


@pytest.fixture()
def reloj(monkeypatch):
    """El reloj del módulo, que se puede adelantar."""
    ahora = {"es": AHORA}
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: ahora["es"])
    return lambda minutos: ahora.update(es=AHORA + timedelta(minutes=minutos))


@pytest.fixture()
def base(cliente, reloj, monkeypatch):
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    with sesion() as s:
        semilla.sembrar(s)
        for id_ in (REAL, OTRO):
            n = A.negocio(s, nombre=f"Negocio {id_}", id=id_)
            A.recurso(s, n, nombre="Sofía", horario=[(tuple(range(7)), "9:00", "18:00")], id=f"{id_}-rec")
            A.servicio(s, n, nombre="Limpieza facial", duracion=30, id=f"{id_}-sv", orden=0)
            A.servicio(s, n, nombre="Con seña", duracion=60, buffer=10, sena=5000, id=f"{id_}-sena", orden=1)
        s.commit()
    return cliente


def _llave(negocio=REAL):
    return {"X-Agenda": llave_agenda.generar(negocio).llave}


def _post(cliente, resto, llave, cuerpo=None, negocio=REAL):
    return cliente.post(f"/api/reservas/negocios/{negocio}/agenda/{resto}", json=cuerpo, headers=llave)


def _ocupar(cliente, llave, dia=MIERCOLES, hora="10:00", negocio=REAL, **datos):
    datos = datos or {"duracion_minutos": 30}
    return _post(cliente, "bloqueos", llave, {"dia": dia.isoformat(), "hora": hora, **datos}, negocio)


def _agenda(cliente, llave=None, negocio=REAL):
    r = cliente.get(f"/api/reservas/negocios/{negocio}/agenda", headers=llave or {})
    assert r.status_code == 200, r.text
    return r.json()


def _horas(dia=MIERCOLES, negocio=REAL, servicio="sv", hasta=None):
    libres = consultar_horarios(negocio, f"{negocio}-{servicio}", dia, hasta or dia).horarios
    return [h.inicio.strftime("%H:%M") for h in libres]


def _pedido(dia, hora, servicio="sv", telefono="11 5555-1234"):
    return {"horario_id": armar_horario_id(f"{REAL}-{servicio}", f"{REAL}-rec", bsas(dia, hora)),
            "nombre": "Juana Prueba", "telefono": telefono}


def _retener(hora="10:00", dia=MIERCOLES, telefono="11 5555-1234"):
    """Una retenida que espera la seña, sin pasar por Mercado Pago."""
    p = _pedido(dia, hora, "sena", telefono)
    r = reservas.retener(p["horario_id"], p["nombre"], p["telefono"], canal="web")
    assert r.estado == "retenida"
    return r.reserva_id


def _bloques():
    with sesion() as s:
        return s.scalar(select(func.count()).select_from(Bloque))


# --- Ocupar y liberar ---


def test_ocupar_saca_el_horario_de_ver_horarios_y_de_reservar_y_liberar_lo_devuelve(base):
    llave = _llave()
    assert "10:00" in _horas()
    r = _ocupar(base, llave, duracion_minutos=45, rotulo="whatsapp")
    assert r.status_code == 201, r.text
    hecho = r.json()
    assert (hecho["dia"], hecho["hora"], hecho["hora_fin"], hecho["rotulo"]) == ("2026-12-16", "10:00", "10:45", "whatsapp")
    # 9:30 termina justo a las 10: sigue libre. Las 10:00 y las 10:30 no.
    assert [h for h in _horas() if "09:30" <= h <= "11:00"] == ["09:30", "11:00"]
    de_la_web = base.get(f"/api/reservas/negocios/{REAL}/horarios", params={
        "servicio_id": f"{REAL}-sv", "desde": "2026-12-16", "hasta": "2026-12-16"}).json()
    assert not [h for h in de_la_web["horarios"] if "T10:" in h["inicio"]]
    rechazo = base.post("/api/reservas/reservas", json=_pedido(MIERCOLES, "10:00"))
    assert rechazo.status_code == 409

    assert _post(base, f"bloqueos/{hecho['id']}/liberacion", llave).json() == {"ok": True}
    assert _bloques() == 0 and "10:00" in _horas()
    assert base.post("/api/reservas/reservas", json=_pedido(MIERCOLES, "10:00")).status_code == 201
    # Tocar «Liberar» dos veces: la segunda lo dice y no toca la reserva que entró.
    assert _post(base, f"bloqueos/{hecho['id']}/liberacion", llave).status_code == 404
    assert "10:00" not in _horas()


def test_ocupar_con_un_servicio_dura_lo_que_dura_con_su_tiempo_despues(base):
    hecho = _ocupar(base, _llave(), servicio_id=f"{REAL}-sena").json()
    assert (hecho["hora"], hecho["hora_fin"]) == ("10:00", "11:10")


def test_ocupar_fuera_del_horario_de_atencion_y_un_turno_que_ya_empezo(base):
    llave = _llave()
    assert _ocupar(base, llave, hora="20:00").status_code == 201
    assert _ocupar(base, llave, dia=MARTES, hora="09:45").status_code == 201  # son las 10:00: sigue hasta 10:15
    r = _ocupar(base, llave, dia=MARTES, hora="09:00")
    assert r.status_code == 422 and "ya pasó" in r.json()["detail"]


def test_ocupar_sobre_una_reserva_confirmada_no_la_pisa(base):
    llave = _llave()
    reserva = base.post("/api/reservas/reservas", json=_pedido(MIERCOLES, "10:00")).json()["reserva_id"]
    antes = _bloques()
    for hora in ("10:00", "09:45", "10:25"):
        r = _ocupar(base, llave, hora=hora)
        assert (r.status_code, r.json()["detail"]) == (409, "Ya hay una reserva a esa hora."), hora
    with sesion() as s:
        assert s.get(Reserva, reserva).estado == "confirmada"
        assert s.scalar(select(func.count()).select_from(Bloqueo)) == 0
    assert _bloques() == antes


def test_ocupar_mientras_alguien_paga_la_sena_gana_la_retencion_y_el_dueno_lo_ve(base, reloj):
    llave, reserva = _llave(), _retener()
    r = _ocupar(base, llave)
    assert r.status_code == 409 and r.json()["detail"].startswith("Ya hay una reserva a esa hora: está esperando")
    # La persona paga y se confirma como siempre.
    assert reservas.registrar_pago(reserva, "123", monto=5000, pagado=AHORA) == "confirmada"
    assert _ocupar(base, llave).json()["detail"] == "Ya hay una reserva a esa hora."


def test_si_la_retencion_vencio_el_dueno_ocupa_y_un_pago_tardio_no_le_saca_el_horario(base, reloj):
    llave, reserva = _llave(), _retener()
    reloj(120)
    assert _ocupar(base, llave).status_code == 201
    assert reservas.registrar_pago(reserva, "123", monto=5000, pagado=AHORA + timedelta(minutes=119)) == "pago_sin_turno"
    with sesion() as s:
        assert s.get(Reserva, reserva).estado == "vencida"
        assert s.scalar(select(func.count()).select_from(Bloqueo)) == 1


@pytest.mark.parametrize("vuelta", range(4))
def test_carrera_ocupar_contra_retener_la_sena_gana_uno_solo(base, vuelta):
    """A la vez: el dueño ocupa las 10 y ocho personas las quieren con seña. Queda uno, con todos sus bloques."""
    barrera = threading.Barrier(9)

    def persona(n):
        barrera.wait()
        try:
            return "reserva", _retener(telefono=f"11 5555-10{n:02d}")
        except HorarioOcupado:
            return "no", None

    def dueno():
        barrera.wait()
        try:
            return "bloqueo", bloqueos.ocupar(REAL, dia=MIERCOLES, hora="10:00", duracion_minutos=70).id
        except HorarioOcupado as error:
            assert str(error).startswith("Ya hay una reserva a esa hora")
            return "no", None

    with ThreadPoolExecutor(9) as hilos:
        futuros = [hilos.submit(persona, n) for n in range(8)] + [hilos.submit(dueno)]
        resultados = [f.result(timeout=60) for f in futuros]
    ganadores = [r for r in resultados if r[0] != "no"]
    assert len(ganadores) == 1, resultados
    with sesion() as s:
        filas = s.execute(select(Bloque.reserva_id, Bloque.bloqueo_id)).all()
        assert len(filas) == 14  # 70 minutos
        assert {(r or b) for r, b in filas} == {ganadores[0][1]}
        assert s.scalar(select(func.count()).select_from(Reserva)) + s.scalar(
            select(func.count()).select_from(Bloqueo)) == 1


def test_ocupar_dos_veces_lo_mismo_no_lo_duplica(base):
    llave = _llave()
    assert _ocupar(base, llave).status_code == 201
    r = _ocupar(base, llave)
    assert (r.status_code, r.json()["detail"]) == (409, "Ese horario ya lo tenías ocupado.")


@pytest.mark.parametrize("cuerpo, texto", [
    ({"hora": "10:03", "duracion_minutos": 30}, "múltiplos de 5"),
    ({"hora": "25:00", "duracion_minutos": 30}, "múltiplos de 5"),
    ({"hora": "a las 10", "duracion_minutos": 30}, "HH:MM"),
    ({"hora": "10:00", "duracion_minutos": 7}, "múltiplos de 5"),
    ({"hora": "10:00", "duracion_minutos": 0}, "múltiplos de 5"),
    ({"hora": "10:00", "duracion_minutos": 725}, "12 horas"),
    ({"hora": "10:00"}, "Elegí un servicio o cuánto dura"),
    ({"hora": "10:00", "duracion_minutos": 30, "servicio_id": f"{REAL}-sv"}, "Elegí un servicio o cuánto dura"),
    ({"hora": "10:00", "duracion_minutos": 30, "dia": "2026-12-14"}, "desde hoy"),
    ({"hora": "10:00", "duracion_minutos": 30, "dia": "2030-01-01"}, "desde hoy"),
    ({"hora": "10:00", "duracion_minutos": 30, "rotulo": "Ana, dolor de muela"}, "rotulo"),
    ({"hora": "10:00", "duracion_minutos": 30, "nombre": "Ana"}, "solo dia, hora"),
])
def test_lo_que_no_se_puede_ocupar(base, cuerpo, texto):
    r = _post(base, "bloqueos", _llave(), {"dia": "2026-12-16", **cuerpo})
    assert r.status_code == 422 and texto in r.json()["detail"], r.text
    assert "muela" not in r.text and _bloques() == 0


def test_con_mas_de_un_profesional_hay_que_decir_de_quien_y_no_ocupa_al_otro(base):
    with sesion() as s:
        A.recurso(s, s.get(Negocio, REAL), nombre="Marta", horario=[(tuple(range(7)), "9:00", "18:00")], id="marta")
        s.commit()
    llave = _llave()
    assert "de quién es la agenda" in _ocupar(base, llave).json()["detail"]
    assert _ocupar(base, llave, duracion_minutos=30, recurso_id=f"{OTRO}-rec").status_code == 404
    assert _ocupar(base, llave, duracion_minutos=30, recurso_id="marta").status_code == 201
    libres = consultar_horarios(REAL, f"{REAL}-sv", MIERCOLES, MIERCOLES).horarios
    assert [h.recurso.nombre for h in libres if h.inicio == bsas(MIERCOLES, "10:00")] == ["Sofía"]


def test_no_cuenta_en_las_metricas_ni_guarda_nada_de_la_persona(base):
    llave = _llave()
    antes = metricas.calcular("2026-12-15", "2026-12-15", REAL)
    _ocupar(base, llave, duracion_minutos=30, rotulo="telefono")
    _post(base, "cierres", llave, {"desde": "2026-12-18"})
    assert metricas.calcular("2026-12-15", "2026-12-15", REAL) == antes
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Contador).where(Contador.negocio_id == REAL)) == 0
        assert {c.name for c in Bloqueo.__table__.columns} == {
            "id", "creado", "negocio_id", "recurso_id", "inicio", "fin", "rotulo"}
    csv = base.get(f"/api/reservas/negocios/{REAL}/agenda", params={"formato": "csv"}, headers=llave).text
    assert "telefono" not in csv and len(csv.splitlines()) == 1


# --- Cerrar y abrir días ---


def test_cerrar_un_dia_y_un_rango_y_volver_a_abrir(base):
    llave = _llave()
    un_dia = _post(base, "cierres", llave, {"desde": "2026-12-16"})
    assert un_dia.status_code == 201 and un_dia.json()["turnos_en_pie"] == 0
    assert _horas(MIERCOLES) == [] and _horas(JUEVES)
    rango = _post(base, "cierres", llave, {"desde": "2026-12-17", "hasta": "2026-12-31"}).json()["cierre"]
    assert (rango["desde"], rango["hasta"]) == ("2026-12-17", "2026-12-31")
    assert _horas(MIERCOLES, hasta=bsas(MIERCOLES).date() + timedelta(days=15)) == []
    r = base.post("/api/reservas/reservas", json=_pedido(JUEVES, "10:00"))
    assert r.status_code == 409
    assert _post(base, f"cierres/{rango['id']}/apertura", llave).json() == {"ok": True}
    assert _horas(JUEVES) and _horas(MIERCOLES) == []
    assert _post(base, f"cierres/{rango['id']}/apertura", llave).status_code == 404


def test_cerrar_un_dia_con_turnos_los_deja_en_pie_y_lo_dice(base):
    llave = _llave()
    reserva = base.post("/api/reservas/reservas", json=_pedido(MIERCOLES, "10:00")).json()["reserva_id"]
    _retener("12:00", telefono="11 5555-9999")
    assert _post(base, "cierres", llave, {"desde": "2026-12-16"}).json()["turnos_en_pie"] == 2
    with sesion() as s:
        assert s.get(Reserva, reserva).estado == "confirmada"


def test_cerrar_dos_veces_lo_mismo_no_lo_duplica(base):
    llave = _llave()
    primero, segundo = (_post(base, "cierres", llave, {"desde": "2026-12-16"}).json()["cierre"]["id"] for _ in range(2))
    assert primero == segundo


def test_cerrar_la_agenda_de_un_solo_profesional(base):
    with sesion() as s:
        A.recurso(s, s.get(Negocio, REAL), nombre="Marta", horario=[(tuple(range(7)), "9:00", "18:00")], id="marta")
        s.commit()
    cierre = _post(base, "cierres", _llave(), {"desde": "2026-12-16", "recurso_id": "marta"}).json()["cierre"]
    assert (cierre["profesional"], cierre["recurso_id"]) == ("Marta", "marta")
    assert {h.recurso.nombre for h in consultar_horarios(REAL, f"{REAL}-sv", MIERCOLES, MIERCOLES).horarios} == {"Sofía"}


@pytest.mark.parametrize("cuerpo", [
    {"desde": "2026-12-14"}, {"desde": "2026-12-18", "hasta": "2026-12-17"}, {"desde": "2026-12-16", "hasta": "2029-01-01"},
    {"desde": "mañana"}, {}, {"desde": "2026-12-16", "motivo": "operación"}])
def test_lo_que_no_se_puede_cerrar(base, cuerpo):
    r = _post(base, "cierres", _llave(), cuerpo)
    assert r.status_code == 422 and "operación" not in r.text
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Excepcion).where(Excepcion.negocio_id == REAL)) == 0


def test_cerrar_el_dia_mientras_alguien_paga_gana_la_retencion(base, reloj):
    llave, reserva = _llave(), _retener()
    reloj(2)
    assert _post(base, "cierres", llave, {"desde": "2026-12-16"}).json()["turnos_en_pie"] == 1
    assert reservas.registrar_pago(reserva, "123", monto=5000, pagado=AHORA + timedelta(minutes=3)) == "confirmada"


def test_si_cerro_con_la_retencion_ya_vencida_un_pago_tardio_no_confirma(base, reloj):
    llave, reserva, otra = _llave(), _retener(), _retener("10:00", VIERNES, "11 5555-2222")
    reloj(120)
    assert _post(base, "cierres", llave, {"desde": "2026-12-16"}).json()["turnos_en_pie"] == 0
    pagado = AHORA + timedelta(minutes=121)
    assert reservas.registrar_pago(reserva, "123", monto=5000, pagado=pagado) == "pago_sin_turno"
    # El pago tardío de otro día, que sigue abierto, confirma como siempre.
    assert reservas.registrar_pago(otra, "124", monto=5000, pagado=pagado) == "confirmada"


def test_carrera_cerrar_el_dia_contra_reservar_ninguna_entra_sin_que_el_dueno_la_vea(base):
    """Las reservas que quedan ese día son exactamente las que el cierre contó."""
    barrera = threading.Barrier(9)

    def persona(n):
        barrera.wait()
        try:
            return bool(_retener(hora=f"{9 + n}:00", telefono=f"11 5555-20{n:02d}"))
        except (HorarioOcupado, DatoInvalido):
            return False

    def dueno():
        barrera.wait()
        return bloqueos.cerrar(REAL, desde=MIERCOLES).turnos_en_pie

    with ThreadPoolExecutor(9) as hilos:
        personas = [hilos.submit(persona, n) for n in range(8)]
        contados = hilos.submit(dueno).result(timeout=60)
        entraron = sum(p.result(timeout=60) for p in personas)
    assert contados == entraron


# --- La agenda ---


def test_los_bloqueos_y_cierres_se_ven_en_la_agenda_con_lo_que_hace_falta_para_ocupar(base):
    llave = _llave()
    _ocupar(base, llave, duracion_minutos=30, rotulo="whatsapp")
    _ocupar(base, llave, dia=VIERNES, duracion_minutos=30)
    _post(base, "cierres", llave, {"desde": "2026-12-24", "hasta": "2026-12-25"})
    base.post("/api/reservas/reservas", json=_pedido(VIERNES, "12:00"))
    datos = _agenda(base, llave)
    assert [(b["dia"], b["hora"], b["rotulo"]) for b in datos["bloqueos"]] == [
        ("2026-12-16", "10:00", "whatsapp"), ("2026-12-18", "10:00", None)]
    assert all(b["id"] for b in datos["bloqueos"])
    assert [(c["desde"], c["hasta"]) for c in datos["cierres"]] == [("2026-12-24", "2026-12-25")]
    assert [(t["dia"], t["hora"], t["inicial"]) for t in datos["despues"]] == [("2026-12-18", "12:00", "J.")]
    para = datos["para_ocupar"]
    assert [(s["nombre"], s["duracion_minutos"]) for s in para["servicios"]] == [("Limpieza facial", 30), ("Con seña", 70)]
    assert para["profesionales"][0]["atencion"][0] == {"dia": 0, "desde": 540, "hasta": 1080}


def test_la_agenda_no_muestra_nombre_entero_telefono_ni_email(base):
    pedido = _pedido(VIERNES, "12:00") | {"email": "juana@example.com"}
    assert base.post("/api/reservas/reservas", json=pedido).status_code == 201
    # Sin los números de reserva: son al azar y cada tanto traen «1234» o «5555» por casualidad.
    texto = re.sub(r"\b[0-9a-f]{32}\b", "", str(_agenda(base, _llave())))
    for dato in ("Juana", "Prueba", "5555", "1234", "juana@"):
        assert dato not in texto


def test_en_el_demo_los_bloqueos_se_ven_sin_rotulo_y_sin_nada_para_actuar(base):
    with sesion() as s:
        recurso = s.scalars(select(Recurso.id).where(Recurso.negocio_id == DEMO).order_by(Recurso.id)).first()
        assert s.scalar(select(Servicio.id).where(Servicio.negocio_id == DEMO).limit(1))
    llave = _llave(DEMO)
    for dia in (MIERCOLES, VIERNES):
        r = _ocupar(base, llave, negocio=DEMO, dia=dia, hora="06:00", duracion_minutos=30, recurso_id=recurso,
                    rotulo="whatsapp")
        assert r.status_code == 201 and r.json()["rotulo"] is None
    datos = _agenda(base, negocio=DEMO)
    assert [(b["dia"], b["id"], b["rotulo"], b["recurso_id"]) for b in datos["bloqueos"]] == [("2026-12-16", None, None, None)]
    assert (datos["despues"], datos["para_ocupar"]) == ([], None)
    assert [b["rotulo"] for b in _agenda(base, llave, DEMO)["bloqueos"]] == [None, None]


# --- El link es una llave ---


@pytest.mark.parametrize("resto, cuerpo", [
    ("bloqueos", {"dia": "2026-12-16", "hora": "10:00", "duracion_minutos": 30}),
    ("cierres", {"desde": "2026-12-16"}), ("link", None), ("bloqueos/abc/liberacion", None), ("cierres/abc/apertura", None)])
def test_sin_la_llave_de_ese_negocio_no_se_hace_nada(base, resto, cuerpo):
    mia, ajena = _llave(), _llave(OTRO)
    # Sin nada, con la del otro negocio, y con la clave del panel (el equipo de Aparecé no ocupa horarios por el dueño).
    for encabezados in ({}, ajena, PANEL, {"X-Agenda": "x" * 43}):
        assert _post(base, resto, encabezados, cuerpo).status_code == 401
    assert _bloques() == 0
    assert _agenda(base, mia)["cierres"] == []


def test_no_se_libera_ni_se_abre_lo_de_otro_negocio(base):
    mia, ajena = _llave(), _llave(OTRO)
    bloqueo = _ocupar(base, ajena, negocio=OTRO).json()["id"]
    cierre = _post(base, "cierres", ajena, {"desde": "2026-12-18"}, OTRO).json()["cierre"]["id"]
    assert _post(base, f"bloqueos/{bloqueo}/liberacion", mia).status_code == 404
    assert _post(base, f"cierres/{cierre}/apertura", mia).status_code == 404
    datos = _agenda(base, ajena, OTRO)
    assert len(datos["bloqueos"]) == len(datos["cierres"]) == 1


def test_un_bloqueo_no_libera_una_reserva(base):
    reserva = base.post("/api/reservas/reservas", json=_pedido(MIERCOLES, "10:00")).json()["reserva_id"]
    assert _post(base, f"bloqueos/{reserva}/liberacion", _llave()).status_code == 404
    assert "10:00" not in _horas()


def test_el_dueno_cambia_su_link_y_el_viejo_deja_de_andar_al_instante(base):
    vieja = _llave()
    r = _post(base, "link", vieja)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    nueva = {"X-Agenda": r.json()["llave"]}
    assert r.json()["link"].endswith(f"/reservar/agenda/?n={REAL}#k={nueva['X-Agenda']}")
    assert base.get(f"/api/reservas/negocios/{REAL}/agenda", headers=vieja).status_code == 401
    assert _ocupar(base, vieja).status_code == 401
    assert _post(base, "link", vieja).status_code == 401
    assert _ocupar(base, nueva).status_code == 201
    with sesion() as s:
        assert nueva["X-Agenda"] not in repr(vars(s.get(Negocio, REAL)))


def test_dos_cambian_el_link_a_la_vez_con_la_misma_llave_y_vale_uno_solo(base):
    vieja = _llave()["X-Agenda"]
    barrera = threading.Barrier(4)

    def cambiar(_):
        barrera.wait()
        try:
            return llave_agenda.generar(REAL, con_la_llave=vieja).llave
        except llave_agenda.LlaveVencida:
            return None

    with ThreadPoolExecutor(4) as hilos:
        nuevas = [n for n in hilos.map(cambiar, range(4)) if n]
    assert len(nuevas) == 1 and llave_agenda.vale(REAL, nuevas[0])


def test_la_llave_no_queda_en_ningun_log(base, caplog):
    caplog.set_level("DEBUG")
    llave = _llave()
    nueva = _post(base, "link", llave).json()["llave"]
    _ocupar(base, {"X-Agenda": nueva})
    assert llave["X-Agenda"] not in caplog.text and nueva not in caplog.text


def test_un_negocio_desactivado_deja_de_ofrecerse_y_su_agenda_sigue(base):
    llave = _llave()
    base.post("/api/reservas/reservas", json=_pedido(VIERNES, "12:00"))
    r = base.post(f"/api/reservas/admin/negocios/{REAL}/estado", json={"activo": False}, headers=PANEL)
    assert r.status_code == 200
    assert base.get(f"/api/reservas/negocios/{REAL}/servicios").status_code == 404
    assert [t["hora"] for t in _agenda(base, llave)["despues"]] == ["12:00"]


def test_con_mas_de_200_horarios_ocupados_la_agenda_los_trae_y_si_no_entran_todos_lo_dice(base, monkeypatch):
    """Traía los primeros 200 sin avisar, y una carga de turnos ya dados llega a 1.000: el resto no se veía ni se podía
    liberar."""
    llave = _llave()
    with sesion() as s:
        s.add_all([Bloqueo(negocio_id=REAL, recurso_id=f"{REAL}-rec", inicio=bsas(MIERCOLES + timedelta(days=i), "9:00"),
                           fin=bsas(MIERCOLES + timedelta(days=i), "9:30")) for i in range(230)])
        s.commit()
    vista = _agenda(base, llave)
    assert len(vista["bloqueos"]) == 230 and vista["hay_mas"] is False
    ultimo = vista["bloqueos"][-1]
    assert ultimo["dia"] == (MIERCOLES + timedelta(days=229)).isoformat()
    assert _post(base, f"bloqueos/{ultimo['id']}/liberacion", llave).status_code == 200
    # Justo los que entran no es «hay más»; uno de más, sí, y vienen los primeros por fecha.
    monkeypatch.setattr(bloqueos, "TOPE_DE_LA_AGENDA", 229)
    assert _agenda(base, llave)["hay_mas"] is False
    monkeypatch.setattr(bloqueos, "TOPE_DE_LA_AGENDA", 100)
    vista = _agenda(base, llave)
    assert vista["hay_mas"] is True and len(vista["bloqueos"]) == 100
    assert vista["bloqueos"][-1]["dia"] == (MIERCOLES + timedelta(days=99)).isoformat()


def test_si_hay_mas_turnos_de_los_que_trae_la_agenda_tambien_lo_dice(base, monkeypatch):
    llave = _llave()
    for i, hora in enumerate(("9:00", "10:00", "11:00")):
        p = _pedido(VIERNES, hora)
        reservas.retener(p["horario_id"], "Juana Prueba", f"11 5555-000{i}", canal="web")
    monkeypatch.setattr(agenda, "TOPE_DESPUES", 3)
    assert _agenda(base, llave)["hay_mas"] is False
    monkeypatch.setattr(agenda, "TOPE_DESPUES", 2)
    vista = _agenda(base, llave)
    assert vista["hay_mas"] is True and [t["hora"] for t in vista["despues"]] == ["09:00", "10:00"]
