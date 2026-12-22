"""«Recordar»: el dueño abre WhatsApp con el recordatorio de un turno escrito, y lo manda él desde su celular.

El teléfono y el nombre de pila salen solo en esa redirección: nunca en la agenda, en un error ni en el log. No manda
nada, no cancela y no confirma.
"""

import logging
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from app.db import sesion
from app.reservas import disponibilidad, recordar
from app.reservas.modelos import Negocio, Reserva

from .ayudas import LUNES, bsas
from .test_faltas import PANEL, agenda, armar, llave_del_dueno, turnos
from .test_faltas import panel as panel  # noqa: F401  la API con «ahora» en el sábado 9/1 a las 10

HOY = LUNES + timedelta(days=26)
MANANA = HOY + timedelta(days=1)
TELEFONO = "5491155551234"
# Lo eligió Valentino: con esto termina siempre el mensaje.
FINAL = "Si no podés venir, respondé este mensaje y lo pasamos a otro día."


@pytest.fixture()
def c(panel, monkeypatch):  # noqa: F811
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "0")
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://web.ejemplo.com")
    return panel


def turno(dia=MANANA, hora="15:00", id_="consultorio-real", nombre="Juana Prueba", telefono="+" + TELEFONO,
          estado="confirmada", negocio=None, servicio="Limpieza"):
    with sesion() as s:
        n = s.get(Negocio, id_)
        if n is None:
            n, rec, sv = armar(s, id_, **{"nombre": "Consultorio Real", **(negocio or {})})
        else:
            from app.reservas.modelos import Recurso, Servicio
            rec, sv = s.get(Recurso, f"{id_}-rec"), s.get(Servicio, f"{id_}-sv")
        r = s.get(Reserva, turnos(s, sv, rec, dia, confirmada=1, hora=hora)[0])
        r.cliente_nombre, r.cliente_telefono, r.cliente_email = nombre, telefono, "juana@example.com"
        r.estado, r.servicio_nombre = estado, servicio
        s.commit()
        return r.id


def tocar(c, id_, llave=None, negocio_id="consultorio-real", **mas):
    llave = llave if llave is not None else llave_del_dueno(c, negocio_id)["X-Agenda"]
    return c.post(f"/api/reservas/negocios/{negocio_id}/agenda/reservas/{id_}/recordatorio",
                  data={"llave": llave}, follow_redirects=False, **mas)


def abierto(id_):
    with sesion() as s:
        return s.get(Reserva, id_).recordatorio_abierto


def partes(respuesta):
    assert respuesta.status_code == 303, respuesta.text
    url = urlsplit(respuesta.headers["location"])
    assert (url.scheme, url.netloc, url.fragment) == ("https", "wa.me", "")
    datos = parse_qs(url.query, strict_parsing=True)
    assert set(datos) == {"text"}
    return url.path.strip("/"), datos["text"][0]


def test_abre_whatsapp_con_el_turno_y_guarda_solo_cuando(c):
    id_ = turno()
    respuesta = tocar(c, id_)
    assert partes(respuesta) == (TELEFONO, (
        "Hola Juana, te recordamos tu turno de Limpieza en Consultorio Real mañana a las 15:00. Podés verlo acá, con el "
        f"teléfono con el que reservaste: https://web.ejemplo.com/turnos/?r={id_} {FINAL}"))
    assert respuesta.headers["cache-control"] == "no-store" and respuesta.headers["referrer-policy"] == "no-referrer"
    assert not respuesta.content  # el teléfono va solo en la redirección
    assert abierto(id_) == disponibilidad._ahora()
    with sesion() as s:
        assert s.get(Reserva, id_).estado == "confirmada"


def test_el_de_hoy_dice_hoy_y_vale_solo_si_falta_mas_de_una_hora(c):
    assert "Consultorio Real hoy a las 11:30." in partes(tocar(c, turno(HOY, "11:30")))[1]
    justo = turno(HOY, "11:00")
    respuesta = tocar(c, justo)
    assert respuesta.status_code == 409 and "location" not in respuesta.headers and abierto(justo) is None


def test_el_mensaje_no_ofrece_cancelar_desde_el_link(c):
    """El link no lleva el código (de la base sale solo su huella): con el teléfono el turno se ve y no se cancela."""
    texto = partes(tocar(c, turno()))[1]
    assert "cancel" not in texto.lower() and "c=" not in texto and "#" not in texto


def test_sin_la_direccion_de_la_web_va_sin_link(c, monkeypatch):
    monkeypatch.delenv("RESERVAS_WEB_URL")
    assert partes(tocar(c, turno()))[1].endswith(f"mañana a las 15:00. {FINAL}")


@pytest.mark.parametrize("dia, estado", [
    (MANANA, "cancelada"), (MANANA, "retenida"), (HOY - timedelta(days=1), "confirmada"),
    (HOY - timedelta(days=1), "asistio"), (HOY + timedelta(days=2), "confirmada")])
def test_solo_uno_confirmado_de_hoy_o_manana(c, dia, estado):
    if estado == "retenida":
        id_ = turno(dia)
        with sesion() as s:
            r = s.get(Reserva, id_)
            r.vence, r.estado = disponibilidad._ahora() + timedelta(minutes=10), "retenida"
            s.commit()
    else:
        id_ = turno(dia, estado=estado)
    respuesta = tocar(c, id_)
    assert respuesta.status_code == 409 and "location" not in respuesta.headers
    assert TELEFONO not in respuesta.text and "Juana" not in respuesta.text
    assert abierto(id_) is None


def test_pide_la_llave_y_es_solo_de_su_negocio(c):
    mio, ajeno = turno(), turno(id_="otro-real")
    otra = llave_del_dueno(c, "otro-real")["X-Agenda"]
    for llave in (otra, "", "x" * 43):
        respuesta = tocar(c, mio, llave)
        assert respuesta.status_code == 401 and "location" not in respuesta.headers
        assert "<h1>" in respuesta.text  # se abre en una pestaña: tiene que poder leerse
    # La llave va en el cuerpo: ni la del encabezado ni la clave del panel alcanzan.
    assert tocar(c, mio, "", headers={**PANEL, "X-Agenda": llave_del_dueno(c, "consultorio-real")["X-Agenda"]}
                 ).status_code == 401
    respuesta = tocar(c, ajeno)
    assert respuesta.status_code == 404 and "location" not in respuesta.headers
    assert abierto(mio) is None and abierto(ajeno) is None


@pytest.mark.parametrize("cuerpo", [b"", b"llave", b"\xff\xfe=1", b"a=1&b=2&c=3&d=4&e=5&f=6&g=7", b"{}"])
def test_un_formulario_roto_es_como_no_tener_llave(c, cuerpo):
    id_ = turno()
    respuesta = c.post(f"/api/reservas/negocios/consultorio-real/agenda/reservas/{id_}/recordatorio", content=cuerpo,
                       headers={"Content-Type": "application/x-www-form-urlencoded"}, follow_redirects=False)
    assert respuesta.status_code == 401 and abierto(id_) is None


def test_no_se_puede_pedir_con_un_link(c):
    """Con GET, la llave tendría que ir en la dirección, que queda en el registro de accesos."""
    assert c.get(f"/api/reservas/negocios/consultorio-real/agenda/reservas/{turno()}/recordatorio").status_code == 405


@pytest.mark.parametrize("telefono", ["123", "", "+59899123456", "llamame", "+5491155551234 int 3"])
def test_un_telefono_que_no_sirve_lo_dice_y_no_redirige(c, telefono):
    id_ = turno(telefono=telefono)
    respuesta = tocar(c, id_)
    assert respuesta.status_code == 422 and "location" not in respuesta.headers
    assert "No pudimos armar el WhatsApp" in respuesta.text and (not telefono or telefono not in respuesta.text)
    assert abierto(id_) is None


@pytest.mark.parametrize("escrito", ["011 15-5555-1234", "11 5555 1234", "+54 9 11 5555-1234", "+54 11 5555-1234"])
def test_el_numero_va_con_54_y_9_y_sin_el_15(c, escrito):
    assert partes(tocar(c, turno(telefono=escrito)))[0] == TELEFONO


@pytest.mark.parametrize("nombre, saludo", [
    ("  juana  prueba ", "Hola juana, "), ("Ana&text=otra&phone=1 X", "Hola Ana&text=otra&phone=1, "),
    ("https://malo.example/x#y Juana", "Hola https:⁄⁄malo․example⁄x#y, "), ("Ñandú\n#1 😀", "Hola Ñandú, "),
    ("<b>Juana</b>", "Hola "), ("", "Hola, te recordamos"), ("\u202e\u200b", "Hola, te recordamos"),
    ("A" * 120, "Hola " + "A" * 40 + ", ")])
def test_un_nombre_raro_no_rompe_el_link_ni_agrega_otro(c, nombre, saludo):
    respuesta = tocar(c, turno(nombre=nombre))
    numero, texto = partes(respuesta)
    assert numero == TELEFONO and texto.startswith(saludo), texto
    assert texto.count("http") - saludo.count("http") == 1 and "malo.example" not in texto and "\n" not in texto
    respuesta.headers["location"].encode("ascii")


def test_ni_el_telefono_ni_el_nombre_ni_la_llave_van_al_log(c, caplog):
    caplog.set_level(logging.DEBUG)
    bien, mal = turno(), turno(hora="16:00", telefono="123987")
    llave = llave_del_dueno(c, "consultorio-real")["X-Agenda"]
    caplog.clear()
    assert tocar(c, bien, llave).status_code == 303 and tocar(c, mal, llave).status_code == 422
    # Lo que escribe la app (y httpx, que hace de navegador, solo la dirección que pidió).
    for dato in (TELEFONO, "55551234", "123987", "Juana", llave):
        assert dato not in caplog.text, dato


def test_la_agenda_sigue_sin_telefono_ni_nombre(c):
    manana, hoy, pronto = turno(), turno(HOY, "11:30"), turno(HOY, "10:30")
    despues = turno(HOY + timedelta(days=3))
    tocar(c, manana)
    respuesta = c.get("/api/reservas/negocios/consultorio-real/agenda", headers=llave_del_dueno(c, "consultorio-real"))
    datos = respuesta.json()
    todos = {t["reserva_id"]: t for t in [*datos["dias"][0]["turnos"], *datos["dias"][1]["turnos"], *datos["despues"]]}
    assert {i: t["se_puede_recordar"] for i, t in todos.items()} == {manana: True, hoy: True, pronto: False,
                                                                     despues: False}
    assert todos[manana]["recordatorio_abierto"] == "9/1 a las 10:00" and todos[hoy]["recordatorio_abierto"] is None
    assert all(t["ejemplo_de_recordatorio"] is None for t in todos.values())
    texto = respuesta.text
    for id_ in todos:  # hexadecimal al azar: alguna vez trae un «5555» propio
        texto = texto.replace(id_, "")
    for dato in ("Juana", "Prueba", "5555", "1234", "example.com", "wa.me", "telefono"):
        assert dato not in texto, dato


# --- Demo, prueba y RESERVAS_SOLO_DEMO ---


def test_en_el_demo_va_sin_numero_y_con_un_texto_de_ejemplo(c):
    """En el demo público puede haber reservado cualquiera, con su teléfono de verdad: nunca sale."""
    id_ = turno(id_="consultorio-demo", negocio={"demo": True, "nombre": "Consultorio Demo"})
    [t] = agenda(c, {}, "consultorio-demo")["dias"][1]["turnos"]
    assert t["se_puede_recordar"] is False and t["reserva_id"] is None
    ejemplo = urlsplit(t["ejemplo_de_recordatorio"])
    texto = parse_qs(ejemplo.query)["text"][0]
    assert (ejemplo.netloc, ejemplo.path) == ("wa.me", "/")
    assert texto == ("(Ejemplo de un negocio de demostración, con datos inventados.) Hola Ana, te recordamos tu turno de "
                     f"Limpieza en Consultorio Demo mañana a las 15:00. {FINAL}")
    assert id_ not in t["ejemplo_de_recordatorio"]
    respuesta = tocar(c, id_, negocio_id="consultorio-demo")
    assert respuesta.status_code == 409 and TELEFONO not in respuesta.text and abierto(id_) is None


def test_con_solo_demo_un_negocio_real_no_cambia_y_uno_de_prueba_si_anda(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    real, prueba = turno(), turno(id_="de-prueba", negocio={"prueba": True})
    [t] = agenda(c, llave_del_dueno(c, "consultorio-real"))["dias"][1]["turnos"]
    assert t["se_puede_recordar"] is False
    assert tocar(c, real).status_code == 409 and abierto(real) is None
    assert partes(tocar(c, prueba, negocio_id="de-prueba"))[0] == TELEFONO


def test_tocarlo_de_nuevo_vale_y_queda_la_ultima_vez(c, monkeypatch):
    id_ = turno()
    tocar(c, id_)
    luego = disponibilidad._ahora() + timedelta(hours=2)
    monkeypatch.setattr("app.reservas.reservas._ahora", lambda: luego)
    assert tocar(c, id_).status_code == 303 and abierto(id_) == luego


def test_el_dia_es_el_de_argentina():
    """A las 23:30 del sábado en Argentina ya es domingo en UTC: el turno del domingo sigue siendo «mañana»."""
    r = Reserva(estado="confirmada", inicio=bsas(MANANA, "9:00"), fin=bsas(MANANA, "9:30"))
    n = Negocio(prueba=True)
    assert recordar.cuando(r, bsas(HOY, "23:30")) == "mañana" and recordar.se_puede(r, n, bsas(HOY, "23:30"))
    assert recordar.cuando(r, bsas(MANANA, "0:10")) == "hoy" and recordar.se_puede(r, n, bsas(MANANA, "0:10"))
    assert recordar.cuando(r, bsas(HOY - timedelta(days=1), "23:59")) is None
