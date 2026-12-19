"""Día 6, punto A.1: el interruptor RESERVAS_SOLO_DEMO.

Hasta la prueba real en Render solo el negocio de demostración cobra seña, conecta Mercado Pago y manda mails. Sin la
variable (o con cualquier valor que no sea 0) está cerrado: un negocio que no es demo, real o de prueba (`prueba`):
- no cobra seña: sus servicios con seña no se pueden reservar y no se crea ningún link de pago;
- no puede pedir el link de conexión de Mercado Pago (el panel responde 409), ni guardar la conexión con un link viejo;
- no manda mails: sus envíos quedan «sin_destino» y nada promete el código por mail.
Se abre solo con RESERVAS_SOLO_DEMO=0. Los fixtures «mp» y «resend» lo ponen en 0 a la vista: los tests que cobran o
mandan mails con negocios que no son demo lo dicen.
"""

from collections import Counter
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import avisos, catalogo, disponibilidad, pagos_mp, semilla
from app.reservas.ajustes import solo_demo
from app.reservas.disponibilidad import armar_horario_id
from app.reservas.modelos import ConexionMP, Envio, Negocio, Pago, Reserva
from app.reservas.pagos_mp import SinCobro, SoloDemo

from . import ayudas as A
from .ayudas import AHORA, LUN, LUNES, MIERCOLES, bsas
from .mp_falso import CONFIG, conectar

USUARIO = "123456789"
NEGOCIO_EMAIL = "turnos@sonrisas.com.ar"
PERSONA = "ana.perez@correo.com.ar"
DEMO_EMAIL = "probador@ejemplo.com.ar"
TEL = "11 5555-0001"

# Cómo puede estar la variable: (valor, ¿abierto?). None es sin la variable.
VALORES = [(None, False), ("1", False), ("0", True)]
OTROS_VALORES = ["", "si", "no", "false", "00", "abierto"]


@pytest.fixture()
def c(mp, resend, monkeypatch):
    """Un consultorio real con email y Mercado Pago conectado (con el interruptor abierto, como quedaría uno conectado
    antes de cerrarlo), uno de prueba igual, y el demo. «Consulta» pide $5.000 de seña; «Control» no pide. Mercado Pago
    y Resend simulados; el reloj quieto el domingo 13/12/2026 a las 20:00."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("RESERVAS_DEMO_EMAIL", DEMO_EMAIL)
    negocios = {}
    with sesion() as s:
        semilla.sembrar(s)
        for clave, nombre, prueba in (("real", "Consultorio Sonrisas", False), ("prueba", "Estética de un amigo", True)):
            neg = A.negocio(s, nombre, email=NEGOCIO_EMAIL, telefono="221 555-0000", prueba=prueba)
            ana = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "12:00"),))
            consulta = A.servicio(s, neg, "Consulta", 30, sena=5000, precio=20000)
            control = A.servicio(s, neg, "Control", 30, precio=10000)
            negocios[clave] = SimpleNamespace(id=neg.id, ana=ana.id, consulta=consulta.id, control=control.id)
        s.commit()
    assert not solo_demo()  # los fixtures lo abren a la vista
    conectar(mp, negocios["real"].id, USUARIO, ahora=AHORA)
    conectar(mp, negocios["prueba"].id, "222333444", ahora=AHORA)
    return SimpleNamespace(mp=mp, resend=resend, **negocios)


def poner(monkeypatch, valor):
    if valor is None:
        monkeypatch.delenv("RESERVAS_SOLO_DEMO", raising=False)
    else:
        monkeypatch.setenv("RESERVAS_SOLO_DEMO", valor)


def hid(neg, servicio="consulta", hora="9:00"):
    return armar_horario_id(getattr(neg, servicio), neg.ana, bsas(LUNES, hora))


def demo_hid(hora="9:00"):
    return armar_horario_id("demo-consulta", "demo-dra-ana", bsas(MIERCOLES, hora))


def cuantas(modelo) -> int:
    with sesion() as s:
        return s.scalar(select(func.count()).select_from(modelo))


def estados_de(negocio_id) -> Counter:
    with sesion() as s:
        return Counter(e.estado for e in s.scalars(select(Envio).where(Envio.negocio_id == negocio_id)))


# --- La variable ---


def test_sin_la_variable_esta_cerrado_y_se_abre_solo_con_cero(monkeypatch):
    for valor, abierto in VALORES:
        poner(monkeypatch, valor)
        assert solo_demo() is not abierto, valor
    for valor in OTROS_VALORES:  # falla hacia cerrado: un valor mal escrito no abre nada
        poner(monkeypatch, valor)
        assert solo_demo(), valor
    poner(monkeypatch, " 0 ")
    assert not solo_demo()


# --- La seña ---


@pytest.mark.parametrize(("valor", "abierto"), VALORES)
@pytest.mark.parametrize("clave", ["real", "prueba"])
def test_un_negocio_que_no_es_demo_cobra_sena_solo_con_cero(c, monkeypatch, valor, abierto, clave):
    neg = getattr(c, clave)
    poner(monkeypatch, valor)
    preferencias = len(c.mp.pedidos_a("POST", "/checkout/preferences"))

    servicios = catalogo.ver_servicios(neg.id)
    consulta = next(sv for sv in servicios.servicios if sv.pide_sena)
    assert servicios.toma_senas is abierto and consulta.se_puede_reservar is abierto

    if abierto:
        publica = pagos_mp.reservar(hid(neg), "Ana Pérez", TEL, canal="claude", ahora=AHORA)
        assert publica.estado == "retenida" and publica.link_pago
        assert len(c.mp.pedidos_a("POST", "/checkout/preferences")) == preferencias + 1
    else:
        with pytest.raises(SinCobro):
            pagos_mp.reservar(hid(neg), "Ana Pérez", TEL, canal="claude", ahora=AHORA)
        assert len(c.mp.pedidos_a("POST", "/checkout/preferences")) == preferencias  # ningún link de pago
        assert cuantas(Reserva) == 0 and cuantas(Pago) == 0  # y no se retuvo nada
        assert "RESERVAS_SOLO_DEMO" in pagos_mp.estado_de_cobro(neg.id).aviso
    # Lo que no pide seña se reserva igual: el interruptor no cierra los turnos, solo la plata y los mails.
    sin_sena = pagos_mp.reservar(hid(neg, "control", "10:00"), "Ana Pérez", TEL, canal="claude", ahora=AHORA)
    assert sin_sena.estado == "confirmada"


def test_por_rest_el_servicio_con_sena_da_409_con_el_interruptor_cerrado(c, cliente, monkeypatch):
    poner(monkeypatch, None)
    respuesta = cliente.post("/api/reservas/reservas", json={
        "horario_id": hid(c.real), "nombre": "Ana Pérez", "telefono": TEL})
    assert respuesta.status_code == 409, respuesta.text
    assert c.mp.pedidos_a("POST", "/checkout/preferences") == []


@pytest.mark.parametrize(("valor", "abierto"), VALORES)
def test_el_demo_cobra_igual_con_cualquier_valor(c, monkeypatch, valor, abierto):
    monkeypatch.setenv("RESERVAS_DEMO_COBRA", "1")
    conectar(c.mp, semilla.NEGOCIO_ID, "777", ahora=AHORA)  # el link de conexión del demo anda aunque esté cerrado
    poner(monkeypatch, valor)
    publica = pagos_mp.reservar(demo_hid(), "Ana Pérez", TEL, canal="claude", ahora=AHORA)
    assert publica.estado == "retenida" and publica.link_pago
    assert c.mp.preferencias[publica.link_pago.rsplit("=", 1)[1]]["usuario"] == "777"


def test_una_sena_tomada_antes_de_cerrar_se_confirma_igual(c, monkeypatch):
    """Cerrar no deja colgado un pago que ya se hizo: consultar un pago no cobra nada y confirma el turno."""
    publica = pagos_mp.reservar(hid(c.real), "Ana Pérez", TEL, canal="claude", ahora=AHORA)
    poner(monkeypatch, None)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    pagos_mp.procesar_pago(pago, USUARIO, ahora=AHORA)
    with sesion() as s:
        assert s.get(Reserva, publica.reserva_id).estado == "confirmada"


# --- La conexión de Mercado Pago ---


@pytest.mark.parametrize(("valor", "abierto"), VALORES)
@pytest.mark.parametrize("clave", ["real", "prueba"])
def test_el_link_de_conexion_de_un_negocio_que_no_es_demo_sale_solo_con_cero(c, cliente, monkeypatch, valor,
                                                                               abierto, clave):
    neg = getattr(c, clave)
    poner(monkeypatch, valor)
    conexiones = cuantas(ConexionMP)
    respuesta = cliente.post(f"/api/reservas/admin/negocios/{neg.id}/mercadopago/conexion",
                             headers={"X-Clave": CONFIG["ADMIN_CLAVE"]})
    if abierto:
        assert respuesta.status_code == 200 and respuesta.json()["link"]
    else:
        assert respuesta.status_code == 409, respuesta.text
        assert "RESERVAS_SOLO_DEMO" in respuesta.json()["detail"]
        assert cuantas(ConexionMP) == conexiones  # no se anotó ningún link
        with pytest.raises(SoloDemo):
            pagos_mp.link_de_conexion(neg.id, ahora=AHORA)


@pytest.mark.parametrize(("valor", "abierto"), VALORES)
def test_el_link_de_conexion_del_demo_sale_con_cualquier_valor(c, cliente, monkeypatch, valor, abierto):
    poner(monkeypatch, valor)
    respuesta = cliente.post(f"/api/reservas/admin/negocios/{semilla.NEGOCIO_ID}/mercadopago/conexion",
                             headers={"X-Clave": CONFIG["ADMIN_CLAVE"]})
    assert respuesta.status_code == 200, respuesta.text


def test_un_link_pedido_antes_de_cerrar_no_conecta_despues(c, monkeypatch):
    with sesion() as s:
        nuevo = A.negocio(s, "Kinesiología Norte")
        s.commit()
    link = pagos_mp.link_de_conexion(nuevo.id, ahora=AHORA).link
    code, state = c.mp.autorizar(link, "555666777")
    poner(monkeypatch, "1")

    vuelta = pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA)

    assert vuelta.estado_http == 409 and "no se guardó nada" in vuelta.texto
    with sesion() as s:
        assert s.get(Negocio, nuevo.id).mp_user_id is None
    assert c.mp.pedidos_a("POST", "/oauth/token")[-1:] != []  # (los de los otros negocios, de antes)
    poner(monkeypatch, "0")  # el mismo link vuelve a andar al abrir, dentro de su hora
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).titulo == "Mercado Pago conectado"


# --- Los mails ---


@pytest.mark.parametrize(("valor", "abierto"), VALORES)
@pytest.mark.parametrize("clave", ["real", "prueba"])
def test_un_negocio_que_no_es_demo_manda_mails_solo_con_cero(c, monkeypatch, valor, abierto, clave):
    neg = getattr(c, clave)
    poner(monkeypatch, valor)
    assert catalogo.ver_servicios(neg.id).avisa_por_mail is abierto

    publica = pagos_mp.reservar(hid(neg, "control"), "Ana Pérez", TEL, PERSONA, canal="web", ahora=AHORA)
    avisos.despachar(ahora=AHORA)

    assert publica.estado == "confirmada"
    assert publica.recibe_codigo is abierto and ("mail" in publica.proximo_paso) is abierto  # no promete un mail que no sale
    if abierto:
        assert c.resend.a(NEGOCIO_EMAIL) and c.resend.a(PERSONA)
    else:
        assert c.resend.entregados == []
        # Al negocio y a la persona, y el «Mercado Pago conectado» de antes: no salen nunca.
        assert estados_de(neg.id) == Counter(sin_destino=3)


def test_el_demo_manda_mails_con_el_interruptor_cerrado(c, monkeypatch):
    poner(monkeypatch, None)
    limpieza = armar_horario_id("demo-limpieza", "demo-dra-ana", bsas(MIERCOLES, "10:00"))  # sin seña
    publica = pagos_mp.reservar(limpieza, "Ana Pérez", TEL, DEMO_EMAIL, canal="web", ahora=AHORA)
    avisos.despachar(ahora=AHORA)
    assert publica.estado == "confirmada"
    assert c.resend.a(DEMO_EMAIL)  # el de quien prueba, como siempre


@pytest.mark.parametrize("tipo", ["pago_sin_turno", "pago_doble", "pago_no_coincide", "sena_devuelta"])
def test_los_avisos_de_plata_al_negocio_esperan_y_salen_al_abrir(c, monkeypatch, tipo):
    """Cerrado, un aviso que pide devolver o revisar plata no se pierde (sin_destino sería para siempre): espera sin
    gastar intentos y sale si se abre antes de que caduque. Solo hay plata si el negocio cobró con el interruptor abierto."""
    poner(monkeypatch, None)
    turno = pagos_mp.reservar(hid(c.real, "control", "11:00"), "Ana Pérez", TEL, canal="claude", ahora=AHORA)
    with sesion() as s:  # con un turno confirmado que no empezó: sena_devuelta solo vale así (avisos._vigente)
        aviso = avisos.anotar(s, c.real.id, tipo, ahora=AHORA, reserva_id=turno.reserva_id,
                              mp_payment_id="90000000123")
        s.commit()
        aviso_id = aviso.id
    avisos.despachar(ahora=AHORA)
    with sesion() as s:
        envio = s.scalars(select(Envio).where(Envio.aviso_id == aviso_id)).one()
    assert (envio.estado, envio.error, envio.intentos) == ("pendiente", "solo_demo", 0)
    assert c.resend.entregados == []

    poner(monkeypatch, "0")
    avisos.despachar(ahora=AHORA + timedelta(hours=2))
    assert [m.asunto for m in c.resend.a(NEGOCIO_EMAIL)]


def test_sin_codigo_para_cancelar_no_promete_un_mail_que_puede_no_salir():
    from app.reservas import accesos

    texto = accesos.SIN_CODIGO_PARA_CANCELAR
    assert "recibe_codigo" in texto and "si dejó su email" not in texto
