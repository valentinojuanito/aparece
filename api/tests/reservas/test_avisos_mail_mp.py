"""Punto B del día 4, la parte de Mercado Pago: los mails que salen por un pago o por el permiso de cobro.

- El aviso de pago repetido o en paralelo confirma una vez y manda un mail por destinatario.
- Al negocio: la seña sin turno y el pago doble para devolver (con el número de operación), y la fecha de corte
  cuando Mercado Pago no deja renovar el permiso (una vez por corte, y no si ya volvió a conectar).

Mercado Pago (mp_falso.py) y Resend (mail_falso.py) están simulados. La guardia de la regla 1 de test_mp_sena.py corre
también acá.
"""

import threading
from collections import Counter
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db import sesion
from app.reservas import avisos, catalogo, pagos_mp, reservas
from app.reservas.modelos import Aviso, Envio, Negocio

from .ayudas import AHORA
from .mp_falso import conectar
from .test_mp_avisos import avisar, avisos_al_negocio, mas, pagos_de
from .test_mp_sena import USUARIO, c, en_base, hid  # noqa: F401  (c es la fixture, con la guardia de la regla 1)

NEGOCIO_EMAIL = "turnos@sonrisas.com.ar"
PERSONA = "ana.perez@correo.com.ar"
TEL = "11 5555-0001"


@pytest.fixture()
def cm(c, resend):
    """El consultorio de test_mp_sena (con Mercado Pago conectado), con email y Resend simulado. El mail de «Mercado
    Pago conectado» ya salió."""
    with sesion() as s:
        s.get(Negocio, c.negocio).email = NEGOCIO_EMAIL
        s.commit()
    assert avisos.despachar(ahora=AHORA) == {"enviado": 1}
    resend.entregados.clear()
    c.resend = resend
    return c


def reservar(c, hora="9:00", *, email=PERSONA, telefono=TEL, nombre="Ana Pérez", servicio=None, ahora=AHORA):
    return pagos_mp.reservar(hid(c, hora, servicio), nombre, telefono, email, canal="web", ahora=ahora)


def envios_de(tipo: str) -> list[Envio]:
    with sesion() as s:
        return s.scalars(select(Envio).where(Envio.tipo == tipo).order_by(Envio.destinatario)).all()


# --- El aviso de pago, repetido o a la vez ---


def test_el_aviso_repetido_confirma_una_vez_y_manda_un_mail_a_cada_uno(cm):
    publica = reservar(cm)
    assert publica.estado == "retenida" and publica.recibe_codigo is True
    assert "Cuando el turno quede confirmado te llega un mail con el código" in publica.proximo_paso
    assert avisos.despachar(ahora=mas(1)) == {}  # retenida: todavía no hay turno, no sale nada
    pago = cm.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)

    assert avisar(pago, mas(3)) == (200, "confirmada")
    assert avisar(pago, mas(3)) == (200, "ya_registrado")  # el mismo pago, otra vez (otro aviso, mismo pago)
    assert avisar(pago, mas(4)) == (200, "ya_registrado")

    assert avisos.despachar(ahora=mas(5)) == {"enviado": 2}
    assert avisos.despachar(ahora=mas(6)) == {}
    assert sorted(e.para for e in cm.resend.entregados) == sorted([NEGOCIO_EMAIL, PERSONA])
    [a_ella] = cm.resend.a(PERSONA)
    assert "Seña: $5.000 (pagada)" in a_ella.texto and "Servicio: Consulta" in a_ella.texto
    [al_negocio] = cm.resend.a(NEGOCIO_EMAIL)
    assert "Seña: $5.000 (pagada, en tu Mercado Pago)" in al_negocio.texto


def test_avisos_a_la_vez_mandan_un_solo_mail_a_cada_uno(cm):
    publica = reservar(cm)
    pago = cm.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    barrera, resultados = threading.Barrier(4), []

    def llega():
        barrera.wait()
        resultados.append(avisar(pago, mas(3))[1])

    hilos = [threading.Thread(target=llega) for _ in range(4)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()

    assert sorted(resultados) == ["confirmada", "ya_registrado", "ya_registrado", "ya_registrado"]
    assert [(e.destinatario, e.estado) for e in envios_de("reserva_confirmada")] == [
        ("negocio", "pendiente"), ("persona", "pendiente")]
    assert avisos.despachar(ahora=mas(5)) == {"enviado": 2}
    assert len(cm.resend.entregados) == 2


def test_dos_pagos_a_la_vez_dan_un_turno_y_un_aviso_de_pago_doble(cm):
    publica = reservar(cm)
    pagos = [cm.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id) for _ in range(2)]
    barrera, resultados = threading.Barrier(2), []

    def procesar(pago):
        barrera.wait()
        resultados.append(pagos_mp.procesar_pago(pago, USUARIO, ahora=mas(2)))

    hilos = [threading.Thread(target=procesar, args=(p,)) for p in pagos]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()

    assert sorted(resultados) == ["confirmada", "pago_doble"]
    assert avisos.despachar(ahora=mas(3)) == {"enviado": 3}
    asuntos = Counter(e.asunto for e in cm.resend.a(NEGOCIO_EMAIL))
    assert asuntos == Counter({"Turno confirmado: lunes 14/12 a las 9:00": 1,
                               "Entró una seña dos veces: hay que devolver una (Consultorio Sonrisas)": 1})
    [doble] = [e for e in cm.resend.a(NEGOCIO_EMAIL) if "dos veces" in e.asunto]
    with sesion() as s:
        [aviso] = s.scalars(select(Aviso).where(Aviso.tipo == "pago_doble")).all()
    assert f"Operación en Mercado Pago: {aviso.mp_payment_id}" in doble.texto
    # Vale una seña y se devuelve la otra, cualquiera de las dos: en Mercado Pago se ven iguales, y si el negocio
    # devuelve la primera, la segunda pasa a ser la que vale.
    assert "Vale una sola seña: la otra devolvela desde tu cuenta de Mercado Pago" in doble.texto
    assert "Da lo mismo cuál de las dos devuelvas" in doble.texto
    assert "el segundo devolvelo" not in doble.texto and "con el primero" not in doble.texto
    [en_el_panel] = [a for a in avisos.ultimos(cm.negocio) if a.tipo == "pago_doble"]
    assert "Da lo mismo cuál de las dos" in en_el_panel.texto and "el segundo hay que" not in en_el_panel.texto
    assert aviso.enviado is not None  # el panel muestra que el mail salió
    assert len(cm.resend.a(PERSONA)) == 1  # a la persona, solo su turno confirmado


# --- Seña sin turno ---


def test_la_sena_sin_turno_le_llega_al_negocio_y_no_a_la_persona(cm):
    publica = reservar(cm)
    # Vence la retención y otra persona (sin email) toma el horario; después entra el pago de la primera.
    otra = reservar(cm, telefono="11 5555-0002", nombre="Beto Gómez", email=None, servicio=cm.control, ahora=mas(18))
    assert otra.estado == "confirmada"
    assert avisos.despachar(ahora=mas(19)) == {"enviado": 1, "sin_destino": 1}  # el turno de Beto, al negocio
    cm.resend.entregados.clear()
    pago = cm.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(25)) == (200, "pago_sin_turno")
    assert en_base(publica.reserva_id).estado == "vencida"

    assert avisos.despachar(ahora=mas(26)) == {"enviado": 1}
    [al_negocio] = cm.resend.entregados
    assert al_negocio.para == NEGOCIO_EMAIL
    assert al_negocio.asunto == "Entró una seña sin turno: hay que devolverla (Consultorio Sonrisas)"
    for dato in (f"Operación en Mercado Pago: {pago}", "Nombre: Ana Pérez", f"Email: {PERSONA}", "Seña: $5.000",
                 f"Número de reserva: {publica.reserva_id}", "devolvésela a la persona desde ahí"):
        assert dato in al_negocio.texto, dato
    with sesion() as s:
        [aviso] = s.scalars(select(Aviso).where(Aviso.tipo == "pago_sin_turno")).all()
    assert aviso.enviado is not None
    assert avisos.ultimos(cm.negocio)[0].enviado is not None


# --- La fecha de corte de Mercado Pago ---


def sin_renovacion(c, vence):
    """Mercado Pago no dejó renovar el permiso: queda el access token hasta «vence», sin refresh token."""
    with sesion() as s:
        negocio = s.get(Negocio, c.negocio)
        negocio.mp_refresh_token_cifrado, negocio.mp_token_vence = None, vence
        s.commit()
    with sesion() as s:
        return catalogo.corte_sin_renovacion(s.get(Negocio, c.negocio))


def test_la_fecha_de_corte_se_avisa_una_vez(cm):
    corte = sin_renovacion(cm, AHORA + timedelta(hours=2))
    assert pagos_mp.tarea_periodica(ahora=corte - timedelta(minutes=1))["cortes"] == 0  # todavía no llegó
    assert pagos_mp.tarea_periodica(ahora=corte)["cortes"] == 1
    assert pagos_mp.tarea_periodica(ahora=corte + timedelta(minutes=2))["cortes"] == 0  # una vez por corte

    assert avisos.despachar(ahora=corte + timedelta(minutes=3)) == {"enviado": 1}
    [al_negocio] = cm.resend.entregados
    assert al_negocio.asunto == "Dejaste de tomar reservas con seña (Consultorio Sonrisas)"
    assert "Llegó la fecha de corte" in al_negocio.texto and "Las reservas sin seña siguen andando." in al_negocio.texto
    assert [a.tipo for a in avisos.ultimos(cm.negocio)][:1] == ["mp_corte"]


def test_despues_de_que_vence_el_permiso_no_se_avisa_el_corte(cm):
    vence = AHORA + timedelta(hours=1)
    sin_renovacion(cm, vence)
    assert pagos_mp.tarea_periodica(ahora=vence + timedelta(minutes=1))["cortes"] == 0
    assert envios_de("mp_corte") == []


def test_si_volvio_a_conectar_el_aviso_de_corte_atrasado_no_sale(cm, monkeypatch):
    corte = sin_renovacion(cm, AHORA + timedelta(hours=2))
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")  # el mail no anda justo ahora
    assert pagos_mp.tarea_periodica(ahora=corte)["cortes"] == 1
    assert avisos.despachar(ahora=corte) == {}
    conectar(cm.mp, cm.negocio, USUARIO, ahora=corte + timedelta(minutes=5))
    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", "re_clave_de_prueba_0001")

    assert avisos.despachar(ahora=corte + timedelta(minutes=6)) == {"sin_efecto": 1, "enviado": 1}
    [envio] = envios_de("mp_corte")
    assert envio.estado == "sin_efecto"
    assert [e.asunto for e in cm.resend.entregados] == ["Mercado Pago conectado (Consultorio Sonrisas)"]
    # Y el corte que venga (si otra vez no deja renovar) se avisa de nuevo.
    corte = sin_renovacion(cm, corte + timedelta(days=2))
    assert pagos_mp.tarea_periodica(ahora=corte)["cortes"] == 1


def test_si_volvio_a_conectar_el_aviso_de_sin_cobro_atrasado_no_sale(cm, monkeypatch):
    """«Dejaste de tomar reservas con seña… volvé a conectar» no sale si, mientras el mail no andaba, ya volvió a
    conectar: llegaría después de «Mercado Pago conectado»."""
    vence = AHORA + timedelta(hours=1)
    sin_renovacion(cm, vence)
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")  # el mail no anda justo ahora
    pagos_mp.tarea_periodica(ahora=vence + timedelta(minutes=1))
    assert [e.estado for e in envios_de("mp_sin_cobro")] == ["pendiente"]
    conectar(cm.mp, cm.negocio, USUARIO, ahora=vence + timedelta(minutes=5))
    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", "re_clave_de_prueba_0001")

    assert avisos.despachar(ahora=vence + timedelta(minutes=6)) == {"sin_efecto": 1, "enviado": 1}
    assert [e.estado for e in envios_de("mp_sin_cobro")] == ["sin_efecto"]
    assert [e.asunto for e in cm.resend.entregados] == ["Mercado Pago conectado (Consultorio Sonrisas)"]


def test_sin_cobro_sale_si_todavia_no_volvio_a_conectar(cm):
    vence = AHORA + timedelta(hours=1)
    sin_renovacion(cm, vence)
    pagos_mp.tarea_periodica(ahora=vence + timedelta(minutes=1))
    assert avisos.despachar(ahora=vence + timedelta(minutes=2)) == {"enviado": 1}
    assert [e.asunto for e in cm.resend.entregados] == ["Dejaste de tomar reservas con seña (Consultorio Sonrisas)"]


# --- La seña devuelta ---


def confirmada_con_la_sena_paga(cm) -> tuple[str, str]:
    """Una reserva confirmada con su seña (los mails de «turno confirmado» ya salieron). Devuelve reserva y pago."""
    publica = reservar(cm)
    pago = cm.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(4)) == (200, "confirmada")
    avisos.despachar(ahora=mas(5))
    cm.resend.entregados.clear()
    return publica.reserva_id, pago


def devolver(cm, pago: str, estado: str, momento) -> None:
    """El negocio devuelve la seña desde su Mercado Pago (o hay un contracargo) y llega el aviso."""
    cm.mp.pagos[pago]["status"] = estado
    assert avisar(pago, momento, accion="payment.updated") == (200, "devuelto")


def test_devolver_la_sena_de_un_turno_confirmado_le_avisa_al_negocio(cm):
    reserva_id, pago = confirmada_con_la_sena_paga(cm)

    devolver(cm, pago, "refunded", mas(20))

    assert avisos_al_negocio() == [("sena_devuelta", pago)]
    assert avisos.despachar(ahora=mas(21)) == {"enviado": 1}
    [mail] = cm.resend.a(NEGOCIO_EMAIL)
    assert mail.asunto.startswith("Se devolvió una seña") and "El turno sigue confirmado" in mail.texto
    assert en_base(reserva_id).estado == "confirmada"


@pytest.mark.parametrize("estado", ["refunded", "charged_back"])
def test_devolver_la_sena_de_un_turno_cancelado_no_dice_que_sigue_confirmado(cm, estado):
    """El negocio cancela un turno con la seña paga y el mail de cancelación le dice que, si corresponde, la devuelva.
    La devuelve: es lo que se le pidió. No hay nada que avisarle, y menos que «el turno sigue confirmado»."""
    reserva_id, pago = confirmada_con_la_sena_paga(cm)
    reservas.cancelar_por_el_negocio(reserva_id, ahora=mas(10))
    avisos.despachar(ahora=mas(11))
    [cancelacion] = cm.resend.a(NEGOCIO_EMAIL)
    assert "devolverla" in cancelacion.texto
    cm.resend.entregados.clear()

    devolver(cm, pago, estado, mas(20))

    assert pagos_de(reserva_id) == [("devuelto", pago)] and en_base(reserva_id).estado == "cancelada"
    assert avisos_al_negocio() == [] and envios_de("sena_devuelta") == []
    assert avisos.despachar(ahora=mas(21)) == {} and cm.resend.entregados == []
    assert not any("sigue confirmada" in a.texto for a in avisos.ultimos(cm.negocio))


def test_devolver_la_sena_de_un_turno_que_ya_empezo_no_avisa(cm):
    """El turno (lunes 9:00) ya empezó: no hay nada que mantener ni cancelar. El pago pasa a «devuelto», sin aviso."""
    reserva_id, pago = confirmada_con_la_sena_paga(cm)
    empezo = en_base(reserva_id).inicio

    devolver(cm, pago, "charged_back", empezo)

    assert pagos_de(reserva_id) == [("devuelto", pago)] and en_base(reserva_id).estado == "confirmada"
    assert avisos_al_negocio() == [] and envios_de("sena_devuelta") == []
    assert avisos.despachar(ahora=empezo + timedelta(minutes=1)) == {} and cm.resend.entregados == []


def test_la_sena_devuelta_no_sale_si_el_turno_se_cancelo_antes_de_que_salga_el_mail(cm):
    """El aviso se anotó con el turno confirmado, pero el mail sale tarde (Resend caído, cuota del día) y en el medio
    el turno se canceló: ya no es cierto que «sigue confirmado»."""
    reserva_id, pago = confirmada_con_la_sena_paga(cm)
    devolver(cm, pago, "refunded", mas(20))
    assert [e.estado for e in envios_de("sena_devuelta")] == ["pendiente"]

    reservas.cancelar_por_el_negocio(reserva_id, ahora=mas(21))
    avisos.despachar(ahora=mas(22))

    assert [e.estado for e in envios_de("sena_devuelta")] == ["sin_efecto"]
    assert not any("sigue confirmado" in m.texto or "si preferís cancelarlo" in m.texto for m in cm.resend.entregados)


def test_la_sena_devuelta_no_sale_si_el_turno_ya_empezo_cuando_sale_el_mail(cm, monkeypatch):
    """El aviso se anotó antes del turno, pero el mail no anda y sale recién cuando el turno ya empezó: ya no hay nada
    que mantener ni cancelar, así que «el turno sigue confirmado; si preferís cancelarlo…» no sale."""
    reserva_id, pago = confirmada_con_la_sena_paga(cm)
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")  # el mail no anda justo ahora
    devolver(cm, pago, "refunded", mas(20))
    assert avisos_al_negocio() == [("sena_devuelta", pago)]
    assert avisos.despachar(ahora=mas(21)) == {}
    assert [e.estado for e in envios_de("sena_devuelta")] == ["pendiente"]
    empezo = en_base(reserva_id).inicio

    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", "re_clave_de_prueba_0001")  # vuelve a andar a la hora del turno
    avisos.despachar(ahora=empezo)

    assert [e.estado for e in envios_de("sena_devuelta")] == ["sin_efecto"]
    assert cm.resend.a(NEGOCIO_EMAIL) == [] and en_base(reserva_id).estado == "confirmada"


def test_la_sena_devuelta_atrasada_sale_si_el_turno_todavia_no_empezo(cm, monkeypatch):
    reserva_id, pago = confirmada_con_la_sena_paga(cm)
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")
    devolver(cm, pago, "refunded", mas(20))
    avisos.despachar(ahora=mas(21))
    empezo = en_base(reserva_id).inicio

    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", "re_clave_de_prueba_0001")
    assert avisos.despachar(ahora=empezo - timedelta(minutes=1)) == {"enviado": 1}

    [mail] = cm.resend.a(NEGOCIO_EMAIL)
    assert mail.asunto.startswith("Se devolvió una seña") and "El turno sigue confirmado" in mail.texto


def test_la_sena_devuelta_atrasada_no_sale_si_entretanto_entro_otra_sena(cm, monkeypatch):
    """Dos pagos de la misma seña, y el aviso del segundo llega tarde: primero se confirma con uno, el negocio lo
    devuelve (se anota «se devolvió la seña», porque todavía no se sabe del otro) y recién después llega el aviso del
    segundo, que pasa a ser la seña que vale. El mail atrasado diría «esa plata ya no está en tu cuenta» con la seña
    paga: no sale."""
    reserva_id, primero = confirmada_con_la_sena_paga(cm)
    segundo = cm.mp.nuevo_pago(cobrador=USUARIO, referencia=reserva_id)  # pagó dos veces; este aviso se atrasa
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")  # el mail no anda justo ahora
    devolver(cm, primero, "refunded", mas(20))
    assert avisos_al_negocio() == [("sena_devuelta", primero)]
    assert avisos.despachar(ahora=mas(21)) == {}
    assert avisar(segundo, mas(22)) == (200, "confirmada")
    assert sorted(pagos_de(reserva_id)) == sorted([("devuelto", primero), ("aprobado", segundo)])

    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", "re_clave_de_prueba_0001")  # vuelve a andar
    avisos.despachar(ahora=mas(23))

    assert [e.estado for e in envios_de("sena_devuelta")] == ["sin_efecto"]
    assert not any("ya no está en tu cuenta" in m.texto for m in cm.resend.entregados)


def test_el_pago_doble_atrasado_no_sale_si_ya_se_devolvio_una_de_las_dos(cm, monkeypatch):
    """El mail «entró una seña dos veces: hay que devolver una» se atrasa y, antes de que salga, el negocio ya devolvió
    una (la primera: la segunda pasó a ser la que vale). Si saliera, llevaría el número de operación de la única seña
    que queda, y quien lo siga la devuelve también."""
    reserva_id, primero = confirmada_con_la_sena_paga(cm)
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")
    segundo = cm.mp.nuevo_pago(cobrador=USUARIO, referencia=reserva_id)
    assert avisar(segundo, mas(6)) == (200, "pago_doble")
    assert avisos.despachar(ahora=mas(7)) == {}
    devolver(cm, primero, "refunded", mas(20))
    assert sorted(pagos_de(reserva_id)) == sorted([("devuelto", primero), ("aprobado", segundo)])

    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", "re_clave_de_prueba_0001")
    avisos.despachar(ahora=mas(21))

    assert [e.estado for e in envios_de("pago_doble")] == ["sin_efecto"]
    assert cm.resend.a(NEGOCIO_EMAIL) == []


def test_la_sena_sin_turno_atrasada_no_sale_si_ya_se_devolvio(cm, monkeypatch):
    """Ronda 3: el mail «Entró una seña sin turno: hay que devolverla» se atrasa y, antes de que salga, el negocio ya la
    devolvió desde su Mercado Pago (lo vio en el panel). Si saliera, le pediría devolver una plata que ya devolvió."""
    publica = reservar(cm)
    otra = reservar(cm, telefono="11 5555-0002", nombre="Beto Gómez", email=None, servicio=cm.control, ahora=mas(18))
    assert otra.estado == "confirmada"
    avisos.despachar(ahora=mas(19))
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")
    pago = cm.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(25)) == (200, "pago_sin_turno")
    assert avisos.despachar(ahora=mas(26)) == {}
    devolver(cm, pago, "refunded", mas(40))
    assert pagos_de(publica.reserva_id) == [("devuelto", pago)]
    cm.resend.entregados.clear()

    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", "re_clave_de_prueba_0001")
    avisos.despachar(ahora=mas(41))

    assert [e.estado for e in envios_de("pago_sin_turno")] == ["sin_efecto"]
    assert cm.resend.a(NEGOCIO_EMAIL) == []


def test_la_sena_sin_turno_atrasada_sale_si_todavia_no_se_devolvio(cm, monkeypatch):
    publica = reservar(cm)
    reservar(cm, telefono="11 5555-0002", nombre="Beto Gómez", email=None, servicio=cm.control, ahora=mas(18))
    avisos.despachar(ahora=mas(19))
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")
    pago = cm.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(25)) == (200, "pago_sin_turno")
    avisos.despachar(ahora=mas(26))
    cm.resend.entregados.clear()

    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", "re_clave_de_prueba_0001")
    assert avisos.despachar(ahora=mas(41)) == {"enviado": 1}
    [mail] = cm.resend.a(NEGOCIO_EMAIL)
    assert "sin turno" in mail.asunto and f"Operación en Mercado Pago: {pago}" in mail.texto


def test_el_pago_doble_atrasado_sale_si_siguen_cobradas_las_dos(cm, monkeypatch):
    reserva_id, primero = confirmada_con_la_sena_paga(cm)
    monkeypatch.delenv("RESERVAS_MAIL_CLAVE")
    segundo = cm.mp.nuevo_pago(cobrador=USUARIO, referencia=reserva_id)
    assert avisar(segundo, mas(6)) == (200, "pago_doble")
    avisos.despachar(ahora=mas(7))

    monkeypatch.setenv("RESERVAS_MAIL_CLAVE", "re_clave_de_prueba_0001")
    assert avisos.despachar(ahora=mas(21)) == {"enviado": 1}

    [mail] = cm.resend.a(NEGOCIO_EMAIL)
    assert "dos veces" in mail.asunto and f"Operación en Mercado Pago: {segundo}" in mail.texto


def test_el_aviso_de_la_sena_devuelta_se_anota_con_la_hora_del_aviso_de_mercado_pago(cm):
    """El envío se anota con el mismo reloj con el que se decidió que el turno no empezó (el del aviso de Mercado
    Pago), no con el del sistema: su primer intento y su vencimiento salen de ahí."""
    _reserva_id, pago = confirmada_con_la_sena_paga(cm)

    devolver(cm, pago, "refunded", mas(20))

    [envio] = envios_de("sena_devuelta")
    assert (envio.proximo, envio.caduca) == (mas(20), mas(20) + avisos.CADUCA_AVISO)
