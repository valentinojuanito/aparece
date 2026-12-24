"""Revisión de seguridad del 24/12/2026 (rama puente-seguridad): un test por cada arreglo, que falla con el código de antes.

Qué se arregló y por qué está en docs/reservas/decisiones.md, «Revisión de seguridad». Acá, en el mismo orden:

1. Reservas sin seña: un tope por negocio (por hora y por día), para que nadie le llene la agenda desde una conexión.
2. Mails: los que salen gratis (lista de espera y reservas sin seña) no se llevan todo el tope del día.
3. Límite por IP: una IPv6 cuenta también por su /48.
4. La agenda del dueño: marcar y cancelar no devuelven los datos de la persona.
5. Mercado Pago: la plata de prueba vale solo en un negocio de demostración o de prueba.
6. La página /docs carga una versión exacta de Swagger, con su huella.
7. Lo de severidad baja que se arregló de paso.
"""

import ipaddress
import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.db import sesion
from app.reservas import avisos, disponibilidad, limites, reservas, rutas, semilla
from app.reservas.disponibilidad import armar_horario_id
from app.reservas.modelos import Envio, Negocio, Reserva

from . import ayudas as A
from .ayudas import MARTES, MIERCOLES, bsas

AHORA = bsas(MARTES, "10:00")
CLAVE = "clave-larga-del-panel-de-reservas-0001"
PANEL = {"X-Clave": CLAVE}
WEB = Path(__file__).resolve().parents[3] / "web"
TODO_EL_DIA = [(tuple(range(7)), "0:00", "23:55")]


def mas(**cuanto) -> object:
    return AHORA + timedelta(**cuanto)


@pytest.fixture()
def c(cliente, monkeypatch):
    """Dos negocios reales que atienden todo el día, con «Limpieza facial» sin seña, y los de demostración."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("ADMIN_CLAVE", CLAVE)
    with sesion() as s:
        semilla.sembrar(s)
        for id_ in ("estetica-real", "otro-real"):
            n = A.negocio(s, nombre=f"Negocio {id_}", id=id_, email=f"turnos@{id_}.com.ar")
            A.recurso(s, n, nombre="Sofía", horario=TODO_EL_DIA, id=f"{id_}-rec")
            A.servicio(s, n, nombre="Limpieza facial", duracion=30, id=f"{id_}-sv")
        s.commit()
    return cliente


from .test_mp_sena import c as c_mp  # noqa: E402,F401  la fixture de Mercado Pago simulado, con su guardia de la regla 1


def _horario(negocio: str, n: int, dia=MIERCOLES) -> str:
    return armar_horario_id(f"{negocio}-sv", f"{negocio}-rec", bsas(dia, f"{n // 2}:{'30' if n % 2 else '00'}"))


def _pedido(negocio: str, n: int, **mas_datos) -> dict:
    """La reserva número n de ese negocio: cada una en otro horario y con otro teléfono (nadie los verifica)."""
    return {"horario_id": _horario(negocio, n), "nombre": "Juana Prueba", "telefono": f"11 5555-{1000 + n}", **mas_datos}


def _reservar(cliente, negocio: str, n: int, **mas_datos):
    return cliente.post("/api/reservas/reservas", json=_pedido(negocio, n, **mas_datos))


# --- 1. Reservas sin seña: tope por negocio ---


def test_una_conexion_no_llena_la_agenda_de_un_negocio_con_reservas_sin_sena(c):
    tope = reservas.tope_sin_sena_por_hora()
    assert 1 < tope <= 20
    for n in range(tope):
        assert _reservar(c, "estetica-real", n).status_code == 201
    frenada = _reservar(c, "estetica-real", tope)
    assert frenada.status_code == 409, frenada.text
    assert "comunicate con el negocio" in frenada.json()["detail"]
    with sesion() as s:
        assert len(s.scalars(select(Reserva).where(Reserva.negocio_id == "estetica-real")).all()) == tope
    # El tope es de ese negocio: otro sigue tomando reservas.
    assert _reservar(c, "otro-real", 0).status_code == 201


def test_el_tope_por_negocio_tambien_vale_por_mcp_y_se_cuenta_en_la_base(c):
    """Las tools y la web entran por la misma función: lo que cuenta son las reservas guardadas, no la conexión."""
    tope = reservas.tope_sin_sena_por_hora()
    for n in range(tope):
        canal = "claude" if n % 2 else "web"
        reservas.retener(_horario("estetica-real", n), "Juana Prueba", f"11 5555-{1000 + n}", canal=canal, ahora=AHORA)
    with pytest.raises(reservas.LimiteDelNegocio):
        reservas.retener(_horario("estetica-real", tope), "Otra Persona", "11 5555-9999", canal="claude", ahora=AHORA)


def test_el_tope_por_hora_afloja_solo_y_el_del_dia_frena_despues(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_SIN_SENA_POR_HORA", "2")
    monkeypatch.setenv("RESERVAS_SIN_SENA_POR_DIA", "3")
    assert [_reservar(c, "estetica-real", n).status_code for n in range(3)] == [201, 201, 409]
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: mas(minutes=61))
    assert _reservar(c, "estetica-real", 3).status_code == 201  # pasó la hora
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: mas(minutes=122))
    assert _reservar(c, "estetica-real", 4).status_code == 409  # ya son 3 en el día
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: mas(hours=24, minutes=1))
    assert _reservar(c, "estetica-real", 5, horario_id=_horario("estetica-real", 5, MIERCOLES + timedelta(days=1))
                     ).status_code == 201


def test_cancelar_no_devuelve_lugar_en_el_tope(c, monkeypatch):
    """Cuentan las reservas que se crearon, también las canceladas: quien reserva tiene el código para cancelar."""
    monkeypatch.setenv("RESERVAS_SIN_SENA_POR_HORA", "2")
    codigo = "Ab3dEf6hIj9kLm2nOp5qRs8tUv1wXy4z"
    primera = _reservar(c, "estetica-real", 0, codigo=codigo)
    assert primera.status_code == 201 and _reservar(c, "estetica-real", 1).status_code == 201
    cancelada = c.post(f"/api/reservas/reservas/{primera.json()['reserva_id']}/cancelacion", json={"codigo": codigo})
    assert cancelada.status_code == 200, cancelada.text
    assert _reservar(c, "estetica-real", 2).status_code == 409


def test_el_demo_no_tiene_tope_por_negocio(c, monkeypatch):
    """En una charla reservan muchas personas a la vez en el demo, y «Dejar la demo como nueva» borra todo."""
    monkeypatch.setenv("RESERVAS_SIN_SENA_POR_HORA", "1")
    with sesion() as s:
        s.get(Negocio, "estetica-real").demo = True
        s.commit()
    assert [_reservar(c, "estetica-real", n).status_code for n in range(3)] == [201, 201, 201]


# --- 2. Mails: lo que sale gratis no se lleva todo el tope del día ---


@pytest.fixture()
def con_mails(c, resend, monkeypatch):
    monkeypatch.setenv("RESERVAS_SIN_SENA_POR_HORA", "1000")
    monkeypatch.setenv("RESERVAS_SIN_SENA_POR_DIA", "1000")
    monkeypatch.setenv("RESERVAS_MAIL_TOPE_DIARIO", "12")
    return SimpleNamespace(cliente=c, resend=resend)


def test_las_reservas_sin_sena_no_gastan_todo_el_tope_de_mails_del_dia(con_mails):
    """Con 12 mails por día, 2 quedan para lo que no se puede fabricar gratis: el código de un turno con la seña paga y
    la oferta de un turno que se liberó."""
    assert avisos.tope_diario() == 12 and avisos.tope_diario_de_lo_gratis() == 10
    for n in range(12):
        assert _reservar(con_mails.cliente, "estetica-real", n, email=f"persona{n}@correo.com.ar").status_code == 201
    for _ in range(2):  # de a 20 por vuelta: 12 a las personas y 12 al negocio
        avisos.despachar(ahora=mas(minutes=1))
    assert len(con_mails.resend.a("turnos@estetica-real.com.ar")) == 12  # al negocio le llegan todos
    with sesion() as s:
        a_personas = s.scalars(select(Envio).where(Envio.destinatario == "persona")).all()
        assert sorted((e.estado, e.error) for e in a_personas) == \
            [("enviado", None)] * 10 + [("pendiente", "tope_del_dia")] * 2
        # A la lista de espera se le sigue pudiendo ofrecer un turno, y un mail de un turno con seña sale.
        assert avisos.con_cupo(s, mas(minutes=2))("alguien.real@correo.com.ar") is True
        assert avisos._tope_alcanzado(s, "alguien.real@correo.com.ar", mas(minutes=2), "reserva_confirmada") is None
        assert avisos._tope_alcanzado(s, "alguien.real@correo.com.ar", mas(minutes=2), "reserva_confirmada",
                                      gratis=True) == "tope_del_dia"


# --- 3. Límite por IP: una IPv6 cuenta también por su /48 ---


def _scope(ip: str) -> dict:
    return {"client": (ip, 5000), "headers": []}


def test_cambiar_de_red_64_dentro_de_un_48_no_da_un_balde_nuevo_cada_vez():
    """Un mismo cliente puede tener un /48 entero (65.536 redes /64): el límite también cuenta por /48."""
    balde = limites.PorMinuto(3)
    claves = [limites.ip_del_pedido(_scope(f"2001:db8:1:{n:x}::1")) for n in range(40)]
    assert len(set(claves)) == 40
    pasaron = sum(1 for clave in claves if balde.pasar(clave) == 0)
    assert pasaron == 3 * limites.VECES_POR_RED
    # Otra red /48 y una IPv4 tienen lo suyo.
    assert balde.pasar(limites.ip_del_pedido(_scope("2001:db8:2::1"))) == 0
    assert balde.pasar(limites.ip_del_pedido(_scope("190.3.4.5"))) == 0


def test_la_red_de_una_clave():
    assert limites.red_de("2001:db8:1:ab::/64") == str(ipaddress.ip_network("2001:db8:1::/48"))
    assert limites.red_de("190.3.4.5") is None and limites.red_de("sin-ip:testclient") is None


def test_dentro_del_mismo_64_sigue_valiendo_el_limite_de_siempre():
    balde = limites.PorMinuto(3)
    clave = limites.ip_del_pedido(_scope("2001:db8:1:7::1"))
    assert [balde.pasar(clave) == 0 for _ in range(4)] == [True, True, True, False]


# --- 4. La agenda del dueño: marcar y cancelar no devuelven los datos de la persona ---


def _llave(cliente, negocio: str) -> dict:
    r = cliente.post(f"/api/reservas/admin/negocios/{negocio}/agenda/link", headers=PANEL)
    assert r.status_code == 200, r.text
    return {"X-Agenda": r.json()["llave"]}


@pytest.mark.parametrize("negocio", ["estetica-real", "consultorio-demo"])
def test_las_acciones_de_la_agenda_no_devuelven_nombre_telefono_ni_email(c, monkeypatch, negocio):
    """El link de la agenda del demo se muestra en las charlas. Con él, la agenda da solo la inicial; marcar, deshacer y
    cancelar tampoco pueden dar más (decisiones.md: «ni el nombre entero ni el teléfono salen nunca de la agenda»)."""
    if negocio == "consultorio-demo":
        with sesion() as s:
            servicio = s.scalars(select(disponibilidad.Servicio).where(
                disponibilidad.Servicio.negocio_id == negocio, disponibilidad.Servicio.sena == 0)).first()
            libre = disponibilidad.horarios_libres(s, servicio, MIERCOLES, MIERCOLES + timedelta(days=6), ahora=AHORA)[0]
        horario = armar_horario_id(servicio.id, libre.recurso_id, libre.inicio)
        despues = libre.inicio + timedelta(hours=2)
    else:
        horario, despues = _horario(negocio, 18), bsas(MIERCOLES, "11:00")
    hecha = c.post("/api/reservas/reservas", json={"horario_id": horario, "nombre": "Ana María Pérez Gómez",
                                                   "telefono": "11 5555-1234", "email": "ana.perez@correo.com.ar"})
    assert hecha.status_code == 201, hecha.text
    id_ = hecha.json()["reserva_id"]
    llave = _llave(c, negocio)
    ruta = f"/api/reservas/negocios/{negocio}/agenda/reservas/{id_}"

    def sin_datos(respuesta, estado):
        assert respuesta.status_code == 200, respuesta.text
        assert respuesta.json() == {"reserva_id": id_, "estado": estado}
        for dato in ("Pérez", "Ana", "1234", "correo", "cliente"):
            assert dato not in respuesta.text

    sin_datos(c.post(f"{ruta}/asistencia/deshacer", headers=llave), "confirmada")  # no cambia nada y no cuenta nada
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: despues)
    sin_datos(c.post(f"{ruta}/asistencia", headers=llave, json={"estado": "asistio"}), "asistio")
    sin_datos(c.post(f"{ruta}/asistencia/deshacer", headers=llave), "confirmada")
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    sin_datos(c.post(f"{ruta}/cancelacion", headers=llave), "cancelada")


# --- 5. Mercado Pago: la plata de prueba vale solo en el negocio de demostración ---


def test_un_pago_de_prueba_no_confirma_un_turno_real_aunque_quede_prendida_la_variable_del_ensayo(c_mp, monkeypatch):
    """deploy.md prende MP_RESERVAS_TOKENS_DE_PRUEBA para el ensayo con cuentas de prueba y pide sacarla. Si queda
    prendida al abrir los cobros, un turno real no se puede confirmar con una tarjeta de prueba."""
    from .test_mp_avisos import avisar
    from .test_mp_sena import USUARIO, en_base, reservar

    monkeypatch.setenv("MP_RESERVAS_TOKENS_DE_PRUEBA", "1")
    publica = reservar(c_mp)
    pago = c_mp.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c_mp.mp.pagos[pago]["live_mode"] = False
    assert avisar(pago, A.AHORA + timedelta(minutes=2)) == (200, "pago_de_prueba")
    assert en_base(publica.reserva_id).estado == "retenida"
    c_mp.mp.pagos[pago]["live_mode"] = True  # el mismo pago, con plata de verdad
    assert avisar(pago, A.AHORA + timedelta(minutes=3)) == (200, "confirmada")


# --- 6. /docs ---


def test_la_pagina_docs_carga_una_version_exacta_de_swagger_con_su_huella(c):
    """En /docs se escribe la clave del panel. Su JavaScript viene de un CDN: tiene que ser un archivo que no pueda
    cambiar (versión exacta) y que el navegador compruebe (integrity). /redoc no se usa: no se sirve."""
    pagina = c.get("/docs")
    assert pagina.status_code == 200
    guiones = re.findall(r"<script[^>]*\bsrc=\"([^\"]+)\"[^>]*>", pagina.text)
    hojas = re.findall(r"<link[^>]*\bhref=\"([^\"]+)\"[^>]*>", pagina.text)
    de_afuera = [u for u in guiones + hojas if u.startswith("http")]
    assert de_afuera, pagina.text
    for url in de_afuera:
        assert re.search(r"/swagger-ui-dist@\d+\.\d+\.\d+/", url), url
    etiquetas = re.findall(r"<(?:script|link)[^>]*\b(?:src|href)=\"https?://[^>]*>", pagina.text)
    assert etiquetas and all('integrity="sha384-' in e and 'crossorigin="anonymous"' in e for e in etiquetas), etiquetas
    assert pagina.headers["referrer-policy"] == "no-referrer"
    assert c.get("/redoc").status_code == 404
    assert c.app.docs_url is None and c.app.redoc_url is None  # FastAPI no las vuelve a armar por su cuenta
    assert c.get("/openapi.json").status_code == 200  # /docs lo necesita


# --- 7. Lo de severidad baja que se arregló de paso ---


def test_la_vuelta_de_mercado_pago_tiene_limite_por_ip(c, monkeypatch):
    """Era la única ruta sin clave que consultaba la base sin límite por IP."""
    monkeypatch.setenv("RESERVAS_MCP_LECTURAS_POR_MINUTO", "3")
    limites.arrancar()
    ruta = "/api/reservas/mp/oauth/vuelta?state=" + "0" * 32 + ".1." + "A" * 43
    try:
        assert [c.get(ruta).status_code for _ in range(5)] == [400, 400, 400, 429, 429]
    finally:
        monkeypatch.delenv("RESERVAS_MCP_LECTURAS_POR_MINUTO")
        limites.arrancar()


@pytest.mark.parametrize("clave", ["", "corta"])
def test_el_panel_no_cuenta_por_que_no_abre(c, monkeypatch, clave):
    """Sin clave o con una corta el panel no abre. A quien pregunta sin clave no se le dice cuál de las dos es: «es
    corta» avisa que vale la pena probar claves en /api/acceso, que no tiene tope."""
    monkeypatch.setenv("ADMIN_CLAVE", clave)
    respuesta = c.get("/api/reservas/admin/negocios", headers={"X-Clave": "x" * 40})
    assert respuesta.status_code == 503
    detalle = respuesta.json()["detail"]
    assert detalle == rutas.PANEL_SIN_CONFIGURAR and "ADMIN_CLAVE" in detalle
    assert "corta" not in detalle and "32" not in detalle and "Falta" not in detalle


@pytest.mark.parametrize("url", ["https://usuario:clave@reservas.aparece.com.ar", "https://usuario@reservas.aparece.com.ar",
                                 "https://reservas.aparece.com.ar@otro.com"])
def test_la_direccion_publica_no_lleva_usuario_ni_clave(monkeypatch, url):
    """Con «algo@» adelante, el host de verdad es lo que sigue a la arroba: los links de los mails irían a otro sitio."""
    from app.reservas import direccion

    monkeypatch.setenv("RESERVAS_WEB_URL", url)
    assert direccion.web_url() is None


@pytest.mark.parametrize("respuesta", [
    "Reservá más barato en turnos-baratos.net", "Entrá a bit.ly/x9 y pagá ahí", "Escribinos a wa.me/5492215550000",
    "Avisá por t.me/pepe", "Pagá [acá](//otro.io/x)", "Mirá otro.io", "Transferí al alias dental.mp",
    "Buscanos como sitio .com", "Turnos en dental .com.ar", "Está todo en DENTAL.COM",  # lo que ya rechazaba el filtro viejo
])
def test_las_preguntas_frecuentes_no_llevan_links_de_ninguna_forma(respuesta):
    from pydantic import ValidationError

    from app.reservas import ficha

    with pytest.raises(ValidationError):
        ficha.PreguntaFrecuente(pregunta="¿Cómo pago la seña?", respuesta=respuesta)


@pytest.mark.parametrize("respuesta", [
    "Sí: efectivo, débito y transferencia.", "Atendemos de 9 a 18 hs. Los sábados, hasta las 13.",
    "Tenés que venir 10 min. antes. Traé tu D.N.I.", "Sale $35.000,50 con el 10% de descuento.",
    "Sí, atiende la Dra. Pérez (M.N. 12345).",
    # Un punto sin espacio antes de una oración nueva no es una dirección.
    "Se paga en el local.Es en efectivo.", "No.Me avisás por WhatsApp y listo.", "Atienden el Dr.García/Dra.López.",
    "Abrimos hasta las 18.Es con turno.", "Con obra social/prepaga o particular.",
])
def test_las_respuestas_comunes_siguen_entrando(respuesta):
    from app.reservas import ficha

    assert ficha.PreguntaFrecuente(pregunta="¿Cómo es?", respuesta=respuesta).respuesta


def test_la_web_tampoco_toma_una_direccion_publica_con_usuario():
    """La web lee la misma variable que la API (RESERVAS_WEB_URL) para el QR y para mudar los links viejos: tiene que
    descartar lo mismo. No hay tests de TypeScript: se mira que el control esté antes de usar la dirección."""
    texto = (WEB / "app" / "reservar" / "_lib" / "direccion.ts").read_text(encoding="utf-8")
    control, uso = texto.index("url.username || url.password"), texto.index("url.origin")
    assert control < uso


def test_la_pagina_de_privacidad_dice_que_el_negocio_recibe_los_datos_por_mail():
    """Cada reserva le manda al negocio un mail con el nombre y el email de la persona (mensajes._cliente), siempre por
    Resend. El teléfono no va por mail: el negocio lo ve en su agenda, de a un turno (ver_telefono.py). La página decía
    que el negocio veía solo la inicial y que Resend intervenía «si dejaste email»."""
    texto = " ".join((WEB / "app" / "reservar" / "privacidad" / "page.tsx").read_text(encoding="utf-8").split())
    assert "Al negocio le llega un mail con tu nombre y, si lo dejaste, tu email" in texto
    assert "tu nombre, tu teléfono y, si lo dejaste, tu email cuando" not in texto  # lo que decía antes
    assert "Tu teléfono no va en ningún mail al negocio." in texto
    assert ("Tu teléfono lo ve el negocio en su agenda privada de Aparecé, de a un turno por vez y solo cuando lo pide "
            "(«Ver teléfono»): desde que tu turno queda confirmado, o si pagaste una seña y el turno no se pudo dar.") in texto
    assert "se ve solo la inicial de tu nombre" in texto
    assert "desde ese momento el negocio tampoco puede ver tu teléfono en su agenda" in texto
    assert "(con tu nombre y, si lo dejaste, tu email; sin tu teléfono) queda en la casilla del negocio" in texto
    assert "Si dejaste email, los mails del turno los manda" not in texto
    assert "el que le avisa al negocio" in texto and "Resend" in texto
    assert "queda en la casilla del negocio" in texto
    for quien in ("Render", "Neon", "Cloudflare", "Estados Unidos"):
        assert quien in texto, quien
    assert "copias de respaldo" in texto
