"""Punto B del día 4: los avisos por mail (avisos.py, mail.py, mensajes.py).

- Al negocio: el turno confirmado o cancelado (acá) y lo de la plata y Mercado Pago (test_avisos_mail_mp.py). A la
  persona, si dejó su email: el turno confirmado, con el código para ver y cancelar, y la cancelación.
- Cada aviso sale una sola vez por evento; se manda después del commit, nunca adentro; si el mail falla, la reserva
  queda como estaba y el envío se reintenta con espera.
- Sin RESERVAS_MAIL_* no sale nada: los envíos quedan guardados y salen cuando se configura.
- Lo que viene de afuera (el nombre, lo que carga el negocio) llega como texto: escapado y sin links.

Resend está simulado (mail_falso.py): ningún test le manda un mail de verdad a nadie.
"""

import asyncio
import html
import logging
import re
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select, update

from app.db import sesion
from app.reservas import avisos, disponibilidad, mail, mcp_server, mensajes, reservas
from app.reservas.canales import FallaDeEnvio
from app.reservas.disponibilidad import DatoInvalido, NoExiste, armar_horario_id
from app.reservas.modelos import Acceso, Aviso, Envio, Negocio, Reserva, Servicio

from . import ayudas as A
from .ayudas import AHORA, LUN, LUNES, bsas
from .mail_falso import CLAVE

NEGOCIO_EMAIL = "turnos@sonrisas.com.ar"
PERSONA = "ana.perez@correo.com.ar"
DEMO = "probador@ejemplo.com.ar"
TEL = "11 5555-0001"
TEL_GUARDADO = "+5491155550001"
DOMINGO = LUNES - timedelta(days=1)
_CODIGO_EN_EL_MAIL = re.compile(r"Código para ver y cancelar: ([A-Za-z0-9_-]{32})")


def mas(minutos: float) -> datetime:
    return AHORA + timedelta(minutes=minutos)


@pytest.fixture()
def c(resend, monkeypatch):
    """Un consultorio con email que atiende los lunes de 9 a 12, con «Control» sin seña (queda confirmada al
    reservar). Resend simulado y el reloj quieto el domingo 13/12/2026 a las 20:00."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    with sesion() as s:
        neg = A.negocio(s, "Consultorio Sonrisas", email=NEGOCIO_EMAIL, telefono="221 555-0000")
        ana = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "12:00"),))
        control = A.servicio(s, neg, "Control", 30, precio=10000)
        s.commit()
    return SimpleNamespace(resend=resend, negocio=neg.id, ana=ana.id, control=control.id)


def reservar(c, hora="9:00", *, email=PERSONA, nombre="Ana Pérez", telefono=TEL, codigo=None, ahora=AHORA):
    horario = armar_horario_id(c.control, c.ana, bsas(LUNES, hora))
    return reservas.retener(horario, nombre, telefono, email, canal="web", ahora=ahora, codigo=codigo)


def envios() -> list[Envio]:
    with sesion() as s:
        return s.scalars(select(Envio).order_by(Envio.tipo, Envio.destinatario, Envio.creado)).all()


def estados() -> Counter:
    return Counter((e.tipo, e.destinatario, e.estado) for e in envios())


def codigo_del_mail(entregado) -> str:
    [codigo] = _CODIGO_EN_EL_MAIL.findall(entregado.texto)
    return codigo


def en_base(reserva_id) -> Reserva:
    with sesion() as s:
        return s.get(Reserva, reserva_id)


def aviso_al_negocio(c, tipo="pago_doble", **datos):
    with sesion() as s:
        aviso = avisos.anotar(s, c.negocio, tipo, ahora=AHORA, **datos)
        s.commit()
        return aviso.id


# --- Sin proveedor no sale nada ---


def test_sin_las_variables_no_sale_nada_y_los_envios_quedan_guardados(c, monkeypatch):
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")
    publica = reservar(c)

    assert publica.estado == "confirmada"
    assert publica.recibe_codigo is False  # no le promete al agente ni a la web un mail que no va a salir
    assert avisos.despachar(ahora=mas(1)) == {}
    assert c.resend.pedidos == []
    assert estados() == Counter({("reserva_confirmada", "negocio", "pendiente"): 1,
                                 ("reserva_confirmada", "persona", "pendiente"): 1})
    panel = avisos.estado()
    assert panel.mail_configurado is False and panel.faltan_variables == ["RESERVAS_MAIL_CLAVE"]
    assert "falta configurar RESERVAS_MAIL_CLAVE" in panel.aviso

    # Cuando se configura, salen (el turno todavía no empezó).
    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", CLAVE)
    assert avisos.despachar(ahora=mas(60)) == {"enviado": 2}
    assert sorted(e.para for e in c.resend.entregados) == sorted([NEGOCIO_EMAIL, PERSONA])


def test_sin_proveedor_la_api_arranca_y_nunca_llama_a_la_red(base, cliente, monkeypatch):
    """Sin ninguna variable de mail: la app arranca y despachar no manda nada, aunque haya mails esperando (el
    transporte de conftest anota cualquier intento de llamar a Resend)."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    with sesion() as s:
        neg = A.negocio(s, "Consultorio Sonrisas", email=NEGOCIO_EMAIL, telefono="221 555-0000")
        ana = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "12:00"),))
        control = A.servicio(s, neg, "Control", 30, precio=10000)
        s.commit()
    reservas.retener(armar_horario_id(control.id, ana.id, bsas(LUNES, "9:00")), "Ana Pérez", TEL, PERSONA,
                     canal="web", ahora=AHORA)
    assert estados() == Counter({("reserva_confirmada", "negocio", "pendiente"): 1,
                                 ("reserva_confirmada", "persona", "pendiente"): 1})
    monkeypatch.setenv("ADMIN_CLAVE", "clave-larga-del-panel-de-reservas-0001")
    panel = cliente.get("/api/reservas/admin/envios", headers={"X-Clave": "clave-larga-del-panel-de-reservas-0001"})
    assert panel.status_code == 200
    assert panel.json()["mail_configurado"] is False
    assert panel.json()["faltan_variables"] == ["RESERVAS_MAIL_PROVEEDOR", "RESERVAS_MAIL_CLAVE",
                                                "RESERVAS_MAIL_REMITENTE"]
    assert avisos.despachar(ahora=mas(1)) == {}
    assert base == []  # nadie intentó llamar a Resend
    assert estados() == Counter({("reserva_confirmada", "negocio", "pendiente"): 1,
                                 ("reserva_confirmada", "persona", "pendiente"): 1})


def test_un_test_que_manda_un_mail_sin_el_fixture_resend_lo_anota(base, monkeypatch):
    """La red de seguridad de conftest: con las variables de mail pero sin el Resend simulado, el intento queda anotado
    (y el test que lo haga falla al terminar) en vez de perderse en el reintento del envío."""
    from .mail_falso import CONFIG

    for nombre, valor in CONFIG.items():
        monkeypatch.setenv(nombre, valor)
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "0")  # un negocio que no es demo manda mails solo con el interruptor abierto
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    with sesion() as s:
        neg = A.negocio(s, "Consultorio Sonrisas", email=NEGOCIO_EMAIL, telefono="221 555-0000")
        ana = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "12:00"),))
        control = A.servicio(s, neg, "Control", 30, precio=10000)
        s.commit()
    reservas.retener(armar_horario_id(control.id, ana.id, bsas(LUNES, "9:00")), "Ana Pérez", TEL, None,
                     canal="web", ahora=AHORA)
    avisos.despachar(ahora=mas(1))
    assert base == ["api.resend.com"]
    base.clear()  # para que este test (que lo provoca a propósito) no falle al terminar


@pytest.mark.parametrize("remitente, valido, pedidos", [
    ("Aparecé Reservas <reservas@aparece.com.ar>", True, 2),
    ("reservas@aparece.com.ar", True, 2),
    ("onboarding@resend.dev", True, 0),  # el de prueba de Resend: solo a RESERVAS_DEMO_EMAIL, que acá no está
    ("Aparecé Reservas reservas@aparece.com.ar", False, 0),  # sin el «<>»: Resend lo rechazaría en cada mail
    ("Aparecé <reservas@aparece>", False, 0),
    ("", False, 0),
])
def test_un_remitente_mal_escrito_cuenta_como_que_falta(c, monkeypatch, remitente, valido, pedidos):
    monkeypatch.setenv("RESERVAS_MAIL_REMITENTE", remitente)
    assert mail.configurado() is valido
    assert ("RESERVAS_MAIL_REMITENTE" in avisos.estado().faltan_variables) is not valido
    reservar(c)
    avisos.despachar(ahora=mas(1))
    assert len(c.resend.pedidos) == pedidos


# --- El turno confirmado ---


def test_turno_confirmado_le_llega_al_negocio_y_a_la_persona(c):
    publica = reservar(c)
    assert publica.recibe_codigo is True
    assert publica.proximo_paso == ("Turno confirmado. Te llega un mail con el código para ver o cancelar el turno; "
                                    "guardá también el número de reserva.")
    assert c.resend.pedidos == []  # nada adentro de la transacción: sale con despachar, después del commit

    assert avisos.despachar(ahora=mas(1)) == {"enviado": 2}

    [al_negocio] = c.resend.a(NEGOCIO_EMAIL)
    assert al_negocio.asunto == "Turno confirmado: lunes 14/12 a las 9:00"
    assert al_negocio.responder_a is None
    for dato in ("Servicio: Control", "Con: Dra\u2024 Ana", "Día: lunes 14/12", "Hora: 9:00", "Nombre: Ana Pérez",
                 f"Email: {PERSONA}", "Reservó por: web", f"Número de reserva: {publica.reserva_id}",
                 "El teléfono no va por mail: lo ves en tu agenda de Aparecé, que abrís con tu link privado. Tocá "
                 "«Ver teléfono» en el turno o buscalo ahí con el número de reserva. Si no tenés tu link, pedíselo a "
                 "Aparecé."):
        assert dato in al_negocio.texto, dato
    # El teléfono no va en el mail al negocio, ni en el asunto ni en el cuerpo: lo ve en su agenda (ver_telefono.py).
    for parte in (al_negocio.asunto, al_negocio.texto, al_negocio.html):
        assert TEL_GUARDADO not in parte and "55550001" not in parte and "Teléfono:" not in parte
    assert "/reservar/agenda" not in al_negocio.html and "#k=" not in al_negocio.html  # sin el link privado

    # Lo que ve el negocio es lo que se le avisó a la persona antes de reservar: nombre, teléfono y, si lo dejó,
    # email (día 5: antes el aviso nombraba solo el nombre y el teléfono). El teléfono, en su agenda y no por mail.
    aviso = next(t.description for t in asyncio.run(mcp_server.servidor.list_tools()) if t.name == "reservar")
    assert "su nombre, su teléfono y, si lo deja, su email se le pasan al negocio" in aviso
    assert "tu dirección quedó solo en esta reserva" in c.resend.a(PERSONA)[0].texto

    [a_ella] = c.resend.a(PERSONA)
    assert a_ella.asunto == "Tu turno del lunes 14/12 a las 9:00 en Consultorio Sonrisas"
    assert "Control" not in a_ella.asunto  # el servicio no va en el asunto: se ve sin abrir el mail
    assert a_ella.responder_a == NEGOCIO_EMAIL  # si contesta, le llega al negocio
    for dato in ("Negocio: Consultorio Sonrisas", "Servicio: Control", "Con: Dra\u2024 Ana", "Día: lunes 14/12",
                 "Hora: 9:00 (hora de Argentina)", f"Número de reserva: {publica.reserva_id}",
                 "No reenvíes este mail: con este código se cancela el turno.",
                 "Si respondés este mail, la respuesta le llega al negocio."):
        assert dato in a_ella.texto, dato
    assert TEL_GUARDADO not in a_ella.texto  # su teléfono no hace falta en su mail

    # Los dos son el mismo mail en HTML y en texto, y el HTML no trae más que un documento.
    for entregado in (al_negocio, a_ella):
        assert entregado.html.startswith("<!doctype html>") and "<script" not in entregado.html
    # La clave de idempotencia es fija por envío: un reintento nunca manda un mail de más.
    assert {e.clave for e in c.resend.entregados} == {f"aparece-reservas/{e.id}" for e in envios()}
    assert {e.proveedor_id for e in envios()} == {"mail-1", "mail-2"}  # el id de Resend, para buscarlo en su panel


def test_el_codigo_del_mail_sirve_para_ver_y_cancelar_y_solo_se_guarda_su_huella(c):
    publica = reservar(c)
    otra = reservar(c, "10:00", nombre="Beto Gómez", telefono="11 5555-0002", email=None)
    avisos.despachar(ahora=mas(1))
    [a_ella] = c.resend.a(PERSONA)
    codigo = codigo_del_mail(a_ella)

    assert reservas.ver_reserva(publica.reserva_id, codigo=codigo, ahora=mas(2)).estado == "confirmada"
    with pytest.raises(NoExiste):  # el código es de esa reserva y de ninguna otra
        reservas.ver_reserva(otra.reserva_id, codigo=codigo, ahora=mas(2))
    with sesion() as s:
        [acceso] = s.scalars(select(Acceso)).all()
    assert (acceso.reserva_id, acceso.origen, acceso.vence) == (publica.reserva_id, "mail", bsas(LUNES, "9:30"))
    assert codigo not in acceso.huella

    assert reservas.cancelar(publica.reserva_id, codigo=codigo, ahora=mas(3)).estado == "cancelada"
    assert avisos.despachar(ahora=mas(4)) == {"enviado": 2}
    nuevos = c.resend.entregados[3:]  # 2 de la confirmada de Ana y 1 al negocio por la de Beto
    assert sorted(e.asunto for e in nuevos) == sorted([
        "Turno cancelado: lunes 14/12 a las 9:00",
        "Se canceló tu turno del lunes 14/12 a las 9:00 en Consultorio Sonrisas"])
    [cancelada] = [e for e in nuevos if e.para == PERSONA]
    assert "Tu turno quedó cancelado y el horario se liberó." in cancelada.texto
    assert not _CODIGO_EN_EL_MAIL.search(cancelada.texto)

    # Cancelar de nuevo no es otro evento: no sale nada más.
    reservas.cancelar(publica.reserva_id, codigo=codigo, ahora=mas(5))
    assert avisos.despachar(ahora=mas(6)) == {}


def test_sin_email_a_la_persona_no_le_llega_nada_y_al_negocio_si(c):
    publica = reservar(c, email=None)
    assert publica.recibe_codigo is False and "comunicate con el negocio" in publica.proximo_paso
    assert avisos.despachar(ahora=mas(1)) == {"enviado": 1, "sin_destino": 1}
    assert [e.para for e in c.resend.entregados] == [NEGOCIO_EMAIL]


def test_un_negocio_sin_email_no_recibe_y_la_persona_si(c):
    with sesion() as s:
        s.get(Negocio, c.negocio).email = "esto no es un email"
        s.commit()
    reservar(c)
    assert avisos.despachar(ahora=mas(1)) == {"enviado": 1, "sin_destino": 1}
    [a_ella] = c.resend.entregados
    assert a_ella.para == PERSONA and a_ella.responder_a is None
    assert "Este mail no recibe respuestas: para hablar con el negocio, llamá o escribí al 221 555-0000." in a_ella.texto


@pytest.mark.parametrize("web, base_del_link", [
    ("https://aparece.com.ar/", "https://aparece.com.ar"),
    ("http://localhost:3000", "http://localhost:3000"),  # para probar en la compu
    ("http://aparece.com.ar", None),  # sin https el link no va: con él se cancela el turno
    ("https://aparece.com.ar/?x=1", None),
    ("", None),
])
def test_el_link_del_mail_lleva_el_codigo_despues_del_numeral(c, monkeypatch, web, base_del_link):
    monkeypatch.setenv("RESERVAS_WEB_URL", web)
    publica = reservar(c)
    avisos.despachar(ahora=mas(1))
    [a_ella] = c.resend.a(PERSONA)
    [al_negocio] = c.resend.a(NEGOCIO_EMAIL)
    codigo = codigo_del_mail(a_ella)
    if base_del_link is None:
        assert "<a " not in a_ella.html and "<a " not in al_negocio.html
        assert "/turnos/" not in a_ella.texto and "/reservar/" not in al_negocio.texto
        assert "vas a necesitar el número de reserva y el código para ver y cancelar" in a_ella.texto
        assert avisos.estado().link_en_los_mails is False
        return
    # El código va después del «#»: el navegador no se lo manda a ningún servidor.
    link = f"{base_del_link}/turnos/#r={publica.reserva_id}&c={codigo}"
    assert f"Ver o cancelar el turno: {link}" in a_ella.texto
    assert f'href="{html.escape(link)}"' in a_ella.html
    assert a_ella.html.count("<a ") == 1  # el único link es el que arma Aparecé
    assert f"Tu página de reservas: {base_del_link}/reservar/?n={c.negocio}" in al_negocio.texto
    assert avisos.estado().link_en_los_mails is True


def test_lo_que_viene_de_afuera_llega_como_texto_sin_etiquetas_ni_links(c):
    """La validación no deja guardar un nombre con HTML (por la web es un 422). Igual, si uno llegara a la base, y con lo
    que carga el negocio (que no pasa por esa validación), el mail lo lleva escapado y sin links: ni etiquetas ni
    dominios o direcciones que el programa de mail convierta en link."""
    with pytest.raises(DatoInvalido):
        reservar(c, nombre="<b>Ana</b>")
    publica = reservar(c)
    feo = '<img src=x onerror="alert(1)"> Ana & <a href="https://malo.com">clic</a> www.malo.com'
    with sesion() as s:
        s.execute(update(Reserva).where(Reserva.id == publica.reserva_id).values(cliente_nombre=feo))
        s.get(Negocio, c.negocio).nombre = 'Sonrisas <script>alert(1)</script> "& Co" sonrisas.com'
        s.get(Servicio, c.control).nombre = "Control <i>gratis</i> en http://malo.com/x"
        s.commit()

    assert avisos.despachar(ahora=mas(1)) == {"enviado": 2}
    for entregado in c.resend.entregados:
        for parte in (entregado.html, entregado.texto, entregado.asunto):
            for prohibido in ("<img", "<script", "<i>", "<a href", "malo.com", "sonrisas.com", "http://malo"):
                assert prohibido not in parte, (prohibido, parte)
        assert 'onerror="' not in entregado.html  # en el texto plano no es HTML; en el HTML va escapado
        assert "<a " not in entregado.html  # sin RESERVAS_WEB_URL no hay ningún link
    [a_ella] = c.resend.a(PERSONA)
    nombre = mensajes._sin_links(feo, 80)
    assert nombre == "img src=x onerror=\"alert(1)\" Ana & a href=\"https:⁄⁄malo․com\"clic⁄a www․malo․com"
    assert html.escape(f"Hola, {nombre}. Tu turno quedó confirmado.") in a_ella.html
    assert f"Hola, {nombre}. Tu turno quedó confirmado." in a_ella.texto
    assert "Sonrisas scriptalert(1)⁄script &quot;&amp; Co&quot; sonrisas․com" in a_ella.html


# --- Si el mail falla, la reserva queda igual ---


def test_si_el_mail_falla_la_reserva_queda_igual_y_se_reintenta_con_espera(c):
    c.resend.siempre = "500"
    publica = reservar(c)  # quien reserva no se entera: el mail sale después
    assert publica.estado == "confirmada"

    assert avisos.despachar(ahora=mas(1)) == {"reintento": 2}
    assert en_base(publica.reserva_id).estado == "confirmada"
    assert [(e.estado, e.intentos, e.error, e.proximo) for e in envios()] == [("pendiente", 1, "http_500", mas(2))] * 2
    assert avisos.despachar(ahora=mas(1.5)) == {}  # todavía no es la hora del reintento

    c.resend.siempre = None
    assert avisos.despachar(ahora=mas(2)) == {"enviado": 2}
    assert [(e.estado, e.intentos, e.error) for e in envios()] == [("enviado", 2, None)] * 2
    assert len(c.resend.entregados) == 2


def test_un_error_inesperado_del_canal_no_rompe_nada(c, monkeypatch, caplog):
    def roto(*_args, **_datos):
        raise RuntimeError(f"algo raro con {PERSONA}")

    monkeypatch.setattr(mail.CanalMail, "mandar", roto)
    with caplog.at_level(logging.WARNING):
        publica = reservar(c)
        assert avisos.despachar(ahora=mas(1)) == {"reintento": 2}
    assert en_base(publica.reserva_id).estado == "confirmada"
    assert {(e.estado, e.error) for e in envios()} == {("pendiente", "interno")}
    assert "RuntimeError" in caplog.text and PERSONA not in caplog.text


def test_un_error_al_armar_el_mail_se_reintenta_con_espera_y_no_deja_codigos(c, monkeypatch):
    def roto(*_args, **_datos):
        raise ValueError("dato raro")

    monkeypatch.setattr(mensajes, "a_la_persona_confirmada", roto)
    reservar(c)
    assert avisos.despachar(ahora=mas(1)) == {"enviado": 1, "error": 1}
    [persona] = [e for e in envios() if e.destinatario == "persona"]
    assert (persona.estado, persona.intentos, persona.error, persona.proximo) == ("pendiente", 1, "interno", mas(2))
    with sesion() as s:  # la transacción que armaba el mail se deshizo: su código no quedó
        assert s.scalar(select(func.count()).select_from(Acceso)) == 0
    assert avisos.despachar(ahora=mas(1.5)) == {}  # con espera, no en un bucle


def test_un_pedido_que_resend_rechaza_no_se_reintenta(c):
    c.resend.siempre = "422"
    reservar(c)
    assert avisos.despachar(ahora=mas(1)) == {"fallido": 2}
    assert {(e.estado, e.error) for e in envios()} == {("fallido", "http_422")}
    assert avisos.despachar(ahora=mas(600)) == {}


def test_un_remitente_que_resend_rechaza_se_reintenta(c):
    c.resend.fallas = ["remitente"]
    aviso_al_negocio(c, mp_payment_id="123")
    assert avisos.despachar(ahora=AHORA) == {"reintento": 1}
    [envio] = envios()
    assert (envio.estado, envio.error) == ("pendiente", "remitente")
    assert avisos.despachar(ahora=mas(1)) == {"enviado": 1}


def test_despues_de_ocho_intentos_queda_fallido(c):
    c.resend.siempre = "500"
    aviso_al_negocio(c, mp_payment_id="123")
    momento, resultados = AHORA, []
    for _ in range(10):
        resultados.append(avisos.despachar(ahora=momento))
        momento += timedelta(hours=13)  # más que la espera más larga (12 horas)
    assert resultados == [{"reintento": 1}] * 7 + [{"fallido": 1}] + [{}] * 2
    [envio] = envios()
    assert (envio.estado, envio.intentos) == ("fallido", 8) and len(c.resend.pedidos) == 8


def test_el_aviso_de_un_turno_que_ya_empezo_no_sale(c):
    c.resend.siempre = "500"
    reservar(c)
    avisos.despachar(ahora=mas(1))
    c.resend.siempre = None
    assert avisos.despachar(ahora=bsas(LUNES, "9:00")) == {"caducado": 2}
    assert c.resend.entregados == []


def test_sin_cuota_espera_sin_gastar_intentos(c):
    c.resend.fallas = ["cuota"] * 12
    aviso_al_negocio(c, "pago_sin_turno", mp_payment_id="555")
    momento = AHORA
    for _ in range(12):
        assert avisos.despachar(ahora=momento) == {"pendiente": 1}
        [envio] = envios()
        assert (envio.estado, envio.intentos, envio.error, envio.proximo) == (
            "pendiente", 0, "cuota_diaria", momento + timedelta(hours=1))
        assert avisos.despachar(ahora=momento + timedelta(minutes=59)) == {}
        momento += timedelta(hours=1)
    # Doce respuestas «sin cuota» no lo dejan fallido: Resend nunca lo miró. Cuando vuelve la cuota, sale.
    assert avisos.despachar(ahora=momento) == {"enviado": 1}
    [envio] = envios()
    assert (envio.estado, envio.intentos) == ("enviado", 1)


def test_si_se_corta_despues_de_entregar_el_reintento_no_lo_manda_de_nuevo(c):
    c.resend.fallas = ["cortar", "cortar"]
    publica = reservar(c)
    assert avisos.despachar(ahora=mas(1)) == {"reintento": 2}
    assert len(c.resend.entregados) == 2  # salieron, aunque la respuesta no llegó

    assert avisos.despachar(ahora=mas(2)) == {"enviado": 2}
    assert len(c.resend.entregados) == 2  # la misma clave: Resend no los repite
    claves = [p.headers["idempotency-key"] for p in c.resend.pedidos]
    assert len(claves) == 4 and sorted(claves[:2]) == sorted(claves[2:])
    assert sorted(claves[:2]) == sorted(f"aparece-reservas/{e.id}" for e in envios())
    # El de la persona se rearmó con otro código (otro cuerpo: Resend contesta 409 y cuenta como enviado). El código
    # que le llegó sigue valiendo.
    [a_ella] = c.resend.a(PERSONA)
    assert reservas.ver_reserva(publica.reserva_id, codigo=codigo_del_mail(a_ella), ahora=mas(3)).estado == "confirmada"


def test_un_envio_que_quedo_a_medias_se_retoma_a_los_diez_minutos(c):
    reservar(c)
    with sesion() as s:  # como si el proceso se hubiera cortado después de tomarlos
        s.execute(update(Envio).values(estado="enviando", tomado=mas(1), intentos=1))
        s.commit()
    assert avisos.despachar(ahora=mas(10)) == {}
    assert avisos.despachar(ahora=mas(11)) == {"enviado": 2}
    assert {(e.estado, e.intentos) for e in envios()} == {("enviado", 2)}


def test_el_resultado_de_un_intento_viejo_no_pisa_al_nuevo(c):
    """Un intento tarda más de 10 minutos; otro lo retoma y lo manda. Cuando el primero anota su resultado (falla o
    éxito), no cambia nada: si pisara el «enviado», el mail saldría otra vez."""
    aviso_al_negocio(c, mp_payment_id="123")
    with sesion() as s:
        s.execute(update(Envio).values(estado="enviando", tomado=mas(1), intentos=1))
        s.commit()
    assert avisos.despachar(ahora=mas(12)) == {"enviado": 1}
    [envio] = envios()

    assert avisos._anotar_falla(envio.id, 1, mas(13), FallaDeEnvio("timeout", reintentar=True)) == "reintento"
    avisos._anotar_enviado(envio.id, 1, mas(13))
    [despues] = envios()
    assert (despues.estado, despues.intentos, despues.error, despues.enviado) == ("enviado", 2, None, mas(12))


def test_dos_despachos_a_la_vez_mandan_cada_mail_una_sola_vez(c, monkeypatch):
    """Dos procesos (dos instancias de la API) con los mismos envíos: la toma con UPDATE condicional deja uno solo."""
    reservar(c)
    reservar(c, "10:00", nombre="Beto Gómez", telefono="11 5555-0002", email="beto@correo.com.ar")
    ids = [e.id for e in envios()]
    atender = c.resend.atender

    def lento(pedido):
        time.sleep(0.05)
        return atender(pedido)

    monkeypatch.setattr(mail, "transporte", httpx.MockTransport(lento))
    barrera, resultados = threading.Barrier(3), []

    def proceso():
        barrera.wait()
        resultados.extend(avisos._despachar_uno(envio_id, mas(1)) for envio_id in ids)

    hilos = [threading.Thread(target=proceso) for _ in range(3)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()

    assert Counter(resultados)["enviado"] == 4 and len(c.resend.entregados) == 4
    assert len({e.clave for e in c.resend.entregados}) == 4
    assert {(e.estado, e.intentos) for e in envios()} == {("enviado", 1)}


def test_en_un_mismo_proceso_un_solo_despacho_a_la_vez(c, monkeypatch):
    reservar(c)
    atender, adentro = c.resend.atender, threading.Event()
    seguir = threading.Event()

    def frenado(pedido):
        adentro.set()
        seguir.wait(5)
        return atender(pedido)

    monkeypatch.setattr(mail, "transporte", httpx.MockTransport(frenado))
    primero = []
    hilo = threading.Thread(target=lambda: primero.append(avisos.despachar(ahora=mas(1))))
    hilo.start()
    assert adentro.wait(5)
    assert avisos.despachar(ahora=mas(1)) == {}  # la tarea periódica no se pisa con el hilo
    seguir.set()
    hilo.join()
    assert primero == [{"enviado": 2}] and len(c.resend.entregados) == 2


def test_lo_que_dejo_de_ser_cierto_no_sale(c, monkeypatch):
    """El proveedor caído: se confirma y se cancela. Cuando vuelve, sale solo la cancelación; el «confirmado» queda
    sin_efecto y no se genera su código."""
    monkeypatch.delenv("RESERVAS_MAIL_PROVEEDOR")
    publica = reservar(c, codigo="c0d1g0-de-la-WEB_para-ver-y-canc")
    reservas.cancelar(publica.reserva_id, codigo="c0d1g0-de-la-WEB_para-ver-y-canc", ahora=mas(2))
    monkeypatch.setenv("RESERVAS_MAIL_PROVEEDOR", "resend")

    assert avisos.despachar(ahora=mas(3)) == {"sin_efecto": 2, "enviado": 2}
    assert estados() == Counter({("reserva_confirmada", "negocio", "sin_efecto"): 1,
                                 ("reserva_confirmada", "persona", "sin_efecto"): 1,
                                 ("reserva_cancelada", "negocio", "enviado"): 1,
                                 ("reserva_cancelada", "persona", "enviado"): 1})
    with sesion() as s:
        assert s.scalars(select(Acceso.origen)).all() == ["web"]  # ningún código por mail


# --- Topes, demo y el remitente de prueba ---


def test_como_mucho_cinco_mails_por_dia_a_la_misma_direccion(c):
    for n, hora in enumerate(["9:00", "9:30", "10:00", "10:30", "11:00", "11:30"]):
        reservar(c, hora, telefono=f"11 5555-00{10 + n}")
    assert avisos.despachar(ahora=mas(1)) == {"enviado": 11, "limitado": 1}
    assert len(c.resend.a(PERSONA)) == 5 and len(c.resend.a(NEGOCIO_EMAIL)) == 6  # al negocio, sin tope
    # El que pasó el tope no se pierde: espera, sin gastar intentos, hasta que haya lugar o empiece el turno.
    [esperando] = [e for e in envios() if e.estado != "enviado"]
    assert (esperando.estado, esperando.error, esperando.intentos) == ("pendiente", "tope_direccion", 0)
    assert esperando.proximo == mas(61)
    assert avisos.despachar(ahora=mas(61)) == {"limitado": 1}
    assert avisos.despachar(ahora=bsas(LUNES, "12:00")) == {"caducado": 1}  # empezó su turno
    assert len(c.resend.a(PERSONA)) == 5


@pytest.mark.parametrize("variantes", [
    ["victima@gmail.com", "victima+1@gmail.com", "Vic.Ti.Ma+2@GMAIL.com", "victima@googlemail.com",
     "v.ictima+tres@gmail.com", "victima+4@gmail.com"],
    ["ana@correo.com.ar", "ana+1@correo.com.ar", "ANA+2@Correo.com.ar", "ana+3@correo.com.ar", "ana+4@correo.com.ar",
     "ana+5@correo.com.ar"],
])
def test_el_tope_por_direccion_cuenta_la_casilla_y_no_como_se_escribio(c, variantes):
    """Con «+algo» (y en Gmail, con puntos) llega a la misma casilla: no sirve para esquivar el tope."""
    for n, (hora, email) in enumerate(zip(["9:00", "9:30", "10:00", "10:30", "11:00", "11:30"], variantes)):
        reservar(c, hora, telefono=f"11 5555-00{10 + n}", email=email)
    assert avisos.despachar(ahora=mas(1)) == {"enviado": 11, "limitado": 1}


def test_otra_casilla_con_un_punto_de_mas_fuera_de_gmail_es_otra(c):
    for n, (hora, email) in enumerate(zip(["9:00", "9:30"], ["ana.perez@correo.com.ar", "anaperez@correo.com.ar"])):
        reservar(c, hora, telefono=f"11 5555-00{10 + n}", email=email)
    assert avisos.buzon("ana.perez@correo.com.ar") != avisos.buzon("anaperez@correo.com.ar")
    assert avisos.buzon("Ana.Perez+turnos@GMail.com") == avisos.buzon("anaperez@gmail.com")


def test_tope_del_dia_para_los_mails_a_personas(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_MAIL_TOPE_DIARIO", "2")
    for n, hora in enumerate(["9:00", "9:30", "10:00"]):
        reservar(c, hora, telefono=f"11 5555-00{10 + n}", email=f"persona{n}@correo.com.ar")
    assert avisos.despachar(ahora=mas(1)) == {"enviado": 5, "limitado": 1}
    assert len(c.resend.a(NEGOCIO_EMAIL)) == 3
    [esperando] = [e for e in envios() if e.estado != "enviado"]
    assert (esperando.estado, esperando.error) == ("pendiente", "tope_del_dia")
    # Si alguien gastó el tope del día, el mail con el código no se pierde: sale cuando hay lugar.
    monkeypatch.setenv("RESERVAS_MAIL_TOPE_DIARIO", "3")
    assert avisos.despachar(ahora=mas(61)) == {"enviado": 1}
    assert len(c.resend.a("persona2@correo.com.ar")) == 1


def test_el_negocio_de_demostracion_solo_le_escribe_a_reservas_demo_email(c, monkeypatch):
    """El demo lo puede usar cualquiera: no sirve para mandarle mails a otra persona, ni para llenarle la casilla al
    que lo prueba (ni gastar la cuota del día) con reservas ajenas."""
    with sesion() as s:
        s.get(Negocio, c.negocio).demo = True
        s.commit()
    assert reservar(c).recibe_codigo is False
    assert avisos.despachar(ahora=mas(1)) == {"sin_destino": 2}  # sin RESERVAS_DEMO_EMAIL, a nadie

    monkeypatch.setenv("RESERVAS_DEMO_EMAIL", DEMO)
    ajena = reservar(c, "9:30", nombre="Beto Gómez", telefono="11 5555-0002")  # con un email que no es el del demo
    propia = reservar(c, "10:00", nombre="Vale Prueba", telefono="11 5555-0003", email=DEMO.upper())
    # En el demo nunca se promete el mail: así la respuesta no dice cuál es RESERVAS_DEMO_EMAIL.
    assert (ajena.recibe_codigo, propia.recibe_codigo) == (False, False)
    assert avisos.despachar(ahora=mas(2)) == {"enviado": 2, "sin_destino": 2}
    assert {e.para.lower() for e in c.resend.entregados} == {DEMO}
    assert sorted(e.asunto.split(":")[0] for e in c.resend.entregados) == ["[Prueba] Tu turno del lunes 14/12 a las 10",
                                                                           "[Prueba] Turno confirmado"]
    assert all("Es una prueba con un negocio inventado: no hay ningún turno real." in e.texto
               for e in c.resend.entregados)
    assert not any("Beto" in e.texto for e in c.resend.entregados)
    [al_negocio] = [e for e in c.resend.entregados if e.asunto.startswith("[Prueba] Turno confirmado")]
    # Ni enmascarado: en un demo el teléfono de quien prueba no va por mail ni se muestra en la agenda.
    assert "0003" not in al_negocio.texto.replace(propia.reserva_id, "") and "Teléfono:" not in al_negocio.texto
    assert "En un negocio de demostración el teléfono de quien prueba no se muestra." in al_negocio.texto


def test_con_el_remitente_de_prueba_de_resend_solo_sale_a_reservas_demo_email(c, monkeypatch):
    """onboarding@resend.dev solo le entrega al dueño de la cuenta de Resend: a los demás no se intenta."""
    monkeypatch.setenv("RESERVAS_MAIL_REMITENTE", "Aparecé <onboarding@resend.dev>")
    monkeypatch.setenv("RESERVAS_DEMO_EMAIL", NEGOCIO_EMAIL)
    publica = reservar(c)
    assert publica.recibe_codigo is False
    assert avisos.despachar(ahora=mas(1)) == {"enviado": 1, "sin_destino": 1}
    assert [e.para for e in c.resend.entregados] == [NEGOCIO_EMAIL]


def test_la_ficha_dice_si_se_puede_prometer_el_mail(c, monkeypatch, cliente):
    """La página promete «te llega la confirmación por mail» solo si va a salir."""
    def avisa() -> bool:
        respuesta = cliente.get(f"/api/reservas/negocios/{c.negocio}/servicios")
        assert respuesta.status_code == 200
        return respuesta.json()["avisa_por_mail"]

    assert avisa() is True
    monkeypatch.setenv("RESERVAS_MAIL_REMITENTE", "Aparecé <onboarding@resend.dev>")
    assert avisa() is False
    monkeypatch.setenv("RESERVAS_MAIL_REMITENTE", "Aparecé <avisos@ejemplo.com.ar>")
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")
    assert avisa() is False
    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", "re_clave_de_prueba_0001")
    with sesion() as s:
        s.get(Negocio, c.negocio).demo = True
        s.commit()
    monkeypatch.setenv("RESERVAS_DEMO_EMAIL", DEMO)
    assert avisa() is False


# --- Después del commit, nunca adentro ---


def test_despierta_al_hilo_solo_despues_de_un_commit_que_anoto_envios(c, monkeypatch):
    llamadas = []
    monkeypatch.setattr(avisos, "despertar", lambda: llamadas.append(1))
    reservar(c)
    assert llamadas == [1]
    with sesion() as s:
        avisos.anotar(s, c.negocio, "pago_doble", ahora=AHORA)
        s.rollback()  # lo anotado se deshizo: no hay nada nuevo
        s.commit()
    with sesion() as s:
        s.commit()
    assert llamadas == [1]
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Aviso)) == 0

    def roto():
        raise RuntimeError("no se pudo despertar")

    monkeypatch.setattr(avisos, "despertar", roto)
    publica = reservar(c, "10:00", nombre="Beto Gómez", telefono="11 5555-0002")  # la reserva se guarda igual
    assert en_base(publica.reserva_id).estado == "confirmada"


@pytest.fixture()
def con_hilo(c, monkeypatch):
    """Como en producción: el hilo de los avisos andando (lo arranca el ciclo de la app)."""
    monkeypatch.setattr(avisos, "EN_SEGUNDO_PLANO", True)
    return c


def test_con_la_api_andando_el_mail_sale_solo_enseguida(con_hilo, cliente):
    c = con_hilo
    respuesta = cliente.post("/api/reservas/reservas", json={
        "horario_id": armar_horario_id(c.control, c.ana, bsas(LUNES, "9:00")), "nombre": "Ana Pérez",
        "telefono": TEL, "email": PERSONA})
    assert respuesta.status_code == 201 and respuesta.json()["recibe_codigo"] is True
    hasta = time.monotonic() + 10
    while len(c.resend.entregados) < 2 and time.monotonic() < hasta:
        time.sleep(0.02)
    assert sorted(e.para for e in c.resend.entregados) == sorted([NEGOCIO_EMAIL, PERSONA])
    assert avisos._hilo is not None and avisos._hilo.is_alive()


# --- El panel ---


def test_el_panel_muestra_los_envios_sin_direcciones_y_cancela_como_negocio(c, cliente, monkeypatch):
    publica = reservar(c)
    ruta = f"/api/reservas/admin/reservas/{publica.reserva_id}/cancelacion"
    assert cliente.get("/api/reservas/admin/envios").status_code == 503  # sin ADMIN_CLAVE, el panel no abre
    assert cliente.post(ruta).status_code == 503
    monkeypatch.setenv("ADMIN_CLAVE", "clave-larga-del-panel-de-reservas-0001")
    assert cliente.get("/api/reservas/admin/envios").status_code == 401
    assert cliente.post(ruta, headers={"X-Clave": "otra"}).status_code == 401
    assert en_base(publica.reserva_id).estado == "confirmada"

    clave = {"X-Clave": "clave-larga-del-panel-de-reservas-0001"}
    panel = cliente.get("/api/reservas/admin/envios", headers=clave)
    assert panel.status_code == 200 and panel.json()["mail_configurado"] is True
    assert {(e["tipo"], e["destinatario"], e["estado"]) for e in panel.json()["envios"]} == {
        ("reserva_confirmada", "negocio", "pendiente"), ("reserva_confirmada", "persona", "pendiente")}
    assert PERSONA not in panel.text and NEGOCIO_EMAIL not in panel.text and TEL_GUARDADO not in panel.text

    # El negocio cancela (alguien que llamó por teléfono): sin código, con la clave del panel.
    cancelada = cliente.post(ruta, headers=clave)
    assert cancelada.status_code == 200 and cancelada.json()["estado"] == "cancelada"
    avisos.despachar(ahora=mas(1))
    [a_ella] = [e for e in c.resend.a(PERSONA)]
    assert a_ella.asunto.startswith("Se canceló tu turno")
    envios_panel = cliente.get("/api/reservas/admin/envios", headers=clave).json()["envios"]
    assert {e["proveedor_id"] for e in envios_panel if e["estado"] == "enviado"} == {"mail-1", "mail-2"}


# --- Lo que no va a los logs ---


def test_los_logs_no_llevan_direcciones_codigos_ni_la_clave(c, caplog):
    c.resend.fallas = ["500"]
    with caplog.at_level(logging.DEBUG):
        publica = reservar(c)
        avisos.despachar(ahora=mas(1))
        avisos.despachar(ahora=mas(3))
        codigo = codigo_del_mail(c.resend.a(PERSONA)[0])
        reservas.cancelar(publica.reserva_id, codigo=codigo, ahora=mas(4))
        avisos.despachar(ahora=mas(5))
    assert len(c.resend.entregados) == 4
    for secreto in (PERSONA, NEGOCIO_EMAIL, CLAVE, TEL_GUARDADO, codigo, "Ana Pérez"):
        assert secreto not in caplog.text, secreto
    assert "http_500" in caplog.text


# --- Lo que se le dice al agente ---


def test_por_mcp_reservar_dice_si_le_llega_el_codigo_por_mail(c):
    from .test_mcp_reservas import llamar

    horario = armar_horario_id(c.control, c.ana, bsas(LUNES, "9:00"))
    con_email = llamar("reservar", {"horario_id": horario, "nombre": "Ana Pérez", "telefono": TEL, "email": PERSONA})
    reserva = con_email.structured_content
    assert reserva["estado"] == "confirmada" and reserva["recibe_codigo"] is True
    assert "Te llega un mail con el código para ver o cancelar el turno" in reserva["proximo_paso"]

    horario = armar_horario_id(c.control, c.ana, bsas(LUNES, "9:30"))
    sin_email = llamar("reservar", {"horario_id": horario, "nombre": "Beto Gómez", "telefono": "11 5555-0002"})
    assert sin_email.structured_content["recibe_codigo"] is False
    assert "comunicate con el negocio" in sin_email.structured_content["proximo_paso"]

    avisos.despachar(ahora=mas(1))
    [a_ella] = c.resend.a(PERSONA)
    # El agente nunca ve el código: le llega solo a la persona.
    codigo = codigo_del_mail(a_ella)
    assert codigo not in con_email.content[0].text and codigo not in str(reserva)


@pytest.mark.parametrize("feo", ["evil\u3002com", "evil\uff0ecom", "evil\uff61com", "http:\uff0f\uff0fevil.com", "wa.me/123"])
def test_los_puntos_y_barras_anchos_tampoco_arman_un_link(feo):
    """Un navegador lee «。», «．», «｡» y «／» como punto y barra en una dirección: se desarman igual que los comunes."""
    limpio = mensajes._sin_links(feo)
    assert not any(c in limpio for c in "./\u3002\uff0e\uff61\uff0f")
