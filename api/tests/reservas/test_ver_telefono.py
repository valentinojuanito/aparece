"""«Ver teléfono»: el dueño ve el teléfono de UN turno de su negocio, desde su agenda y con la llave de su link.

El teléfono ya no va en ningún mail al negocio (decisiones.md, «El teléfono sale del mail»). Sale solo acá: de a un
turno, nunca en la lista general ni en la planilla, nunca en un demo y nunca con la clave del panel. Nada de esto
confirma, cobra ni cancela.
"""

import logging
from datetime import timedelta

import pytest

from app.db import sesion
from app.reservas import disponibilidad, mensajes, ver_telefono
from app.reservas.modelos import Negocio, Pago, Recurso, Reserva, Servicio

from .test_faltas import PANEL, agenda, llave_del_dueno
from .test_recordar import HOY, MANANA, TELEFONO, turno
from .test_recordar import c as c  # noqa: F401  la API con «ahora» en el sábado 9/1 a las 10 y la web cargada
from .test_recordar import panel as panel  # noqa: F401

GUARDADO = "+" + TELEFONO


def ver(c, id_, llave=None, negocio_id="consultorio-real", **mas):
    encabezados = llave if llave is not None else llave_del_dueno(c, negocio_id)
    return c.post(f"/api/reservas/negocios/{negocio_id}/agenda/reservas/{id_}/telefono", headers=encabezados, **mas)


def cambiar(id_, **datos):
    with sesion() as s:
        r = s.get(Reserva, id_)
        for campo, valor in datos.items():
            setattr(r, campo, valor)
        s.commit()


def test_el_dueno_ve_el_telefono_de_un_turno_y_nada_mas(c):
    id_ = turno()
    respuesta = ver(c, id_)
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json() == {"reserva_id": id_, "telefono": GUARDADO}  # ni el nombre ni el email
    assert respuesta.headers["cache-control"] == "no-store"
    with sesion() as s:  # mirar no cambia nada
        r = s.get(Reserva, id_)
        assert (r.estado, r.recordatorio_abierto) == ("confirmada", None)


def test_pide_la_llave_del_link_y_es_solo_de_su_negocio(c):
    mio, ajeno = turno(), turno(id_="otro-real")
    del_otro = llave_del_dueno(c, "otro-real")
    for encabezados in (del_otro, {}, {"X-Agenda": ""}, {"X-Agenda": "x" * 43}, PANEL):
        respuesta = ver(c, mio, encabezados)
        assert respuesta.status_code == 401 and TELEFONO not in respuesta.text, encabezados
    # Con su llave, el turno de otro negocio no existe: no dice si el número es de alguien.
    respuesta = ver(c, ajeno)
    assert respuesta.status_code == 404 and TELEFONO not in respuesta.text
    assert ver(c, "no-existe").status_code == 404
    # La clave del panel no suma nada a una llave ajena.
    assert ver(c, mio, {**PANEL, **del_otro}).status_code == 401


def test_nunca_en_un_demo_ni_con_su_llave(c):
    """En un demo reserva cualquiera, con su teléfono de verdad, y la llave de esa agenda se muestra en las charlas."""
    id_ = turno(id_="demo-x", negocio={"demo": True})
    respuesta = ver(c, id_, negocio_id="demo-x")
    assert respuesta.status_code == 409 and TELEFONO not in respuesta.text
    assert "demostración" in respuesta.json()["detail"]
    datos = agenda(c, llave_del_dueno(c, "demo-x"), "demo-x")
    assert datos["se_puede_llamar"] is False
    assert all(t["se_puede_llamar"] is False for d in datos["dias"] for t in d["turnos"])


def test_tampoco_en_un_demo_que_ademas_es_de_prueba(c):
    id_ = turno(id_="demo-y", negocio={"demo": True, "prueba": True})
    assert ver(c, id_, negocio_id="demo-y").status_code == 409


def test_anda_con_reservas_solo_demo_cerrado(c, monkeypatch):
    """No es una acción hacia afuera: no manda nada. Con el candado puesto un negocio real igual no toma reservas."""
    id_ = turno()
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    assert ver(c, id_).json()["telefono"] == GUARDADO


@pytest.mark.parametrize("estado", ["confirmada", "asistio", "ausente", "conflicto"])
def test_se_ve_en_un_turno_que_llego_a_ser_del_negocio(c, estado):
    assert ver(c, turno(estado=estado)).json()["telefono"] == GUARDADO


def test_se_ve_en_uno_cancelado_si_habia_quedado_confirmado(c):
    """Al negocio le llega el mail de la cancelación con el número de reserva: tiene que poder llamar a la persona."""
    id_ = turno(estado="cancelada")
    cambiar(id_, confirmada_en=disponibilidad._ahora() - timedelta(days=1))
    assert ver(c, id_).json()["telefono"] == GUARDADO


@pytest.mark.parametrize("estado", ["retenida", "vencida", "cancelada"])
def test_no_se_ve_si_nunca_hubo_turno_ni_pago(c, estado):
    """Una reserva que no llegó a confirmarse (ni la oferta de la lista de espera que nadie tomó): el negocio nunca
    recibió nada de esa persona, y sigue así."""
    id_ = turno()
    cambiar(id_, estado=estado, confirmada_en=None,
            vence=disponibilidad._ahora() + timedelta(minutes=10) if estado == "retenida" else None)
    respuesta = ver(c, id_)
    assert respuesta.status_code == 409 and TELEFONO not in respuesta.text
    assert "todavía no es un turno" in respuesta.json()["detail"] or "no llegó a ser un turno" in respuesta.json()["detail"]


@pytest.mark.parametrize("estado, del_pago, se_ve", [
    ("vencida", "pago_sin_turno", True), ("cancelada", "pago_sin_turno", True), ("retenida", "aprobado", True),
    ("vencida", "devuelto", True), ("retenida", "pendiente", False), ("vencida", "pendiente", False)])
def test_con_un_pago_que_entro_se_ve_aunque_no_haya_turno(c, estado, del_pago, se_ve):
    """El aviso de «entró una seña sin turno» pide devolverla o acordar otro horario: hace falta poder llamar. Un link de
    pago que nadie pagó no cuenta."""
    id_ = turno()
    cambiar(id_, estado=estado, confirmada_en=None,
            vence=disponibilidad._ahora() + timedelta(minutes=10) if estado == "retenida" else None)
    with sesion() as s:
        s.add(Pago(reserva_id=id_, negocio_id="consultorio-real", monto=5000, estado=del_pago,
                   mp_payment_id=None if del_pago == "pendiente" else "900001"))
        s.commit()
    respuesta = ver(c, id_)
    assert (respuesta.status_code == 200) is se_ve, respuesta.text
    assert (TELEFONO in respuesta.text) is se_ve


@pytest.mark.parametrize("estado", ["retenida", "vencida"])
def test_si_al_negocio_le_llego_un_aviso_por_esa_reserva_se_ve(c, estado):
    """«Entró un pago que no coincide con la seña» no anota un pago, pero el mail lleva el número de reserva y dice que
    el teléfono se busca en la agenda: tiene que estar."""
    from app.reservas import avisos

    id_, otro = turno(), turno(hora="16:00")
    for cual in (id_, otro):
        cambiar(cual, estado=estado, confirmada_en=None,
                vence=disponibilidad._ahora() + timedelta(minutes=10) if estado == "retenida" else None)
    assert ver(c, id_).status_code == 409
    with sesion() as s:
        avisos.anotar(s, "consultorio-real", "pago_no_coincide", reserva_id=id_, mp_payment_id="900002")
        s.commit()
    assert ver(c, id_).json()["telefono"] == GUARDADO
    assert ver(c, otro).status_code == 409  # el aviso es de una reserva, no del negocio
    en_la_lista = {t["reserva_id"]: t["se_puede_llamar"]
                   for d in agenda(c, llave_del_dueno(c, "consultorio-real"))["dias"] for t in d["turnos"]}
    if estado == "retenida":  # las vencidas no salen en la lista: se buscan por el número de reserva
        assert en_la_lista == {id_: True, otro: False}


def test_con_la_sena_ya_vista_y_la_agenda_del_negocio_sin_contestar_se_ve(c):
    """Pagó y falta que conteste la agenda externa: en la agenda del dueño dice «Falta confirmar»."""
    id_ = turno()
    cambiar(id_, estado="retenida", confirmada_en=None, vence=disponibilidad._ahora() + timedelta(minutes=10),
            sena_vista=disponibilidad._ahora())
    assert ver(c, id_).json()["telefono"] == GUARDADO


def test_los_errores_tampoco_se_guardan(c):
    id_, demo = turno(), turno(id_="demo-x", negocio={"demo": True})
    sin_llave = ver(c, id_, {})
    no_existe = ver(c, "no-existe")
    en_un_demo = ver(c, demo, negocio_id="demo-x")
    assert [r.status_code for r in (sin_llave, no_existe, en_un_demo)] == [401, 404, 409]
    assert all(r.headers["cache-control"] == "no-store" for r in (sin_llave, no_existe, en_un_demo))


def test_con_los_datos_ya_borrados_lo_dice(c):
    id_ = turno(HOY - timedelta(days=3), estado="asistio")
    cambiar(id_, cliente_nombre="", cliente_telefono="", cliente_email=None, datos_borrados=disponibilidad._ahora())
    respuesta = ver(c, id_)
    assert respuesta.status_code == 409 and "se borraron" in respuesta.json()["detail"]


def test_el_telefono_sale_como_se_guardo_y_sin_nada_raro(c):
    """Lo que escribió la persona pasa por el mismo filtro que cualquier texto que se muestra: sin links ni HTML."""
    assert ver(c, turno(telefono="11 5555-1234")).json()["telefono"] == "11 5555-1234"
    raro = ver(c, turno(hora="16:00", telefono="<b>llamame</b> a https://malo.example")).json()["telefono"]
    assert "<" not in raro and "malo.example" not in raro
    sin = ver(c, turno(hora="17:00", telefono=""))
    assert sin.status_code == 409 and "no dejó" in sin.json()["detail"]


def test_la_lista_general_no_trae_el_telefono_y_dice_en_cuales_se_puede_ver(c):
    confirmado, despues = turno(), turno(HOY + timedelta(days=3))
    retenido = turno(MANANA, "16:00")
    cambiar(retenido, estado="retenida", confirmada_en=None, vence=disponibilidad._ahora() + timedelta(minutes=10))
    assert ver(c, confirmado).status_code == 200  # haberlo mirado no lo deja en la lista
    llave = llave_del_dueno(c, "consultorio-real")
    respuesta = c.get("/api/reservas/negocios/consultorio-real/agenda", headers=llave)
    datos = respuesta.json()
    assert datos["se_puede_llamar"] is True
    todos = {t["reserva_id"]: t for t in [*datos["dias"][0]["turnos"], *datos["dias"][1]["turnos"], *datos["despues"]]}
    assert {i: t["se_puede_llamar"] for i, t in todos.items()} == {confirmado: True, despues: True,
                                                                         retenido: False}
    texto = respuesta.text
    for id_ in todos:  # hexadecimal al azar: alguna vez trae un «5555» propio
        texto = texto.replace(id_, "")
    for dato in ("Juana", "Prueba", "5555", "1234", "example.com"):
        assert dato not in texto, dato
    for formato in ("csv", "csv_ar"):
        planilla = c.get(f"/api/reservas/negocios/consultorio-real/agenda?formato={formato}", headers=llave).text
        assert "5555" not in planilla.replace(confirmado, "") and "telefono" not in planilla

    # Con la clave del panel la agenda no ofrece el teléfono (y sin nada, la de un negocio real ni se abre).
    del_panel = agenda(c, PANEL)
    assert del_panel["se_puede_llamar"] is False
    assert not any(t["se_puede_llamar"] for d in del_panel["dias"] for t in d["turnos"])
    assert not any(t["se_puede_llamar"] for t in del_panel["despues"])


def test_ni_el_telefono_ni_la_llave_van_al_log(c, caplog):
    caplog.set_level(logging.DEBUG)
    bien, demo = turno(), turno(id_="demo-x", negocio={"demo": True})
    llave, del_demo = llave_del_dueno(c, "consultorio-real"), llave_del_dueno(c, "demo-x")
    caplog.clear()
    assert ver(c, bien, llave).status_code == 200 and ver(c, demo, del_demo, negocio_id="demo-x").status_code == 409
    for dato in (TELEFONO, "55551234", "Juana", llave["X-Agenda"], del_demo["X-Agenda"]):
        assert dato not in caplog.text, dato


def test_no_se_puede_pedir_con_un_link_ni_con_cosas_de_mas(c):
    id_ = turno()
    ruta = f"/api/reservas/negocios/consultorio-real/agenda/reservas/{id_}/telefono"
    llave = llave_del_dueno(c, "consultorio-real")
    assert c.get(ruta, headers=llave).status_code == 405
    # La llave no va en la dirección (quedaría en el registro de accesos): un parámetro de más se rechaza.
    for de_mas in ("?k=" + llave["X-Agenda"], "?llave=x", "?telefono=1"):
        respuesta = c.post(ruta + de_mas, headers=llave)
        assert respuesta.status_code == 422 and TELEFONO not in respuesta.text, de_mas


def test_la_funcion_pide_el_negocio_y_no_lee_de_otro(c):
    """El motor también lo mira: quien la llame tiene que decir de qué negocio es la agenda."""
    id_ = turno()
    turno(id_="otro-real")
    with pytest.raises(disponibilidad.NoExiste):
        ver_telefono.ver(id_, negocio_id="otro-real")
    with pytest.raises(TypeError):
        ver_telefono.ver(id_)  # type: ignore[call-arg]
    assert ver_telefono.ver(id_, negocio_id="consultorio-real").telefono == GUARDADO


# --- Los mails al negocio ---


def _turno_del_mail(demo=False):
    id_ = turno(id_="demo-x" if demo else "consultorio-real", negocio={"demo": True} if demo else None)
    with sesion() as s:
        r = s.get(Reserva, id_)
        return mensajes.turno(reserva=r, negocio=s.get(Negocio, r.negocio_id), servicio=s.get(Servicio, r.servicio_id),
                              recurso=s.get(Recurso, r.recurso_id), sena_pagada=False), s.get(Negocio, r.negocio_id)


def _todo(mensaje) -> str:
    return "\n".join([mensaje.asunto, mensaje.texto, mensaje.html, *map(str, mensaje.datos.values())])


@pytest.mark.parametrize("demo", [False, True])
def test_ningun_mail_al_negocio_lleva_el_telefono(c, demo):
    t, negocio = _turno_del_mail(demo)
    assert not hasattr(t, "cliente_telefono")  # lo que arma los mails ni siquiera lo recibe
    mails = [mensajes.al_negocio_reserva(t, tipo) for tipo in ("reserva_confirmada", "reserva_cancelada")]
    mails += [mensajes.al_negocio_aviso(tipo, negocio=negocio, t=t, mp_payment_id="900001")
              for tipo in [*mensajes._ASUNTOS, "uno-que-no-existe"]]
    assert len(mails) >= 12
    for mensaje in mails:
        todo = _todo(mensaje)
        for dato in (TELEFONO, "55551234", "5555", "1234", "Teléfono:", "******"):
            assert dato not in todo.replace(t.reserva_id, ""), (mensaje.asunto, dato)
        assert "Nombre: Juana Prueba" in mensaje.texto and "Email: juana@example.com" in mensaje.texto
        # En su lugar dice dónde verlo, sin el link privado de la agenda ni la llave.
        assert "/reservar/agenda" not in todo and "#k=" not in todo
        if demo:
            assert "En un negocio de demostración el teléfono de quien prueba no se muestra." in mensaje.texto
            assert "Ver teléfono" not in todo
        else:
            assert ("El teléfono no va por mail: lo ves en tu agenda de Aparecé, que abrís con tu link privado. Tocá "
                    "«Ver teléfono» en el turno o buscalo ahí con el número de reserva. Si no tenés tu link, pedíselo "
                    "a Aparecé.") in mensaje.texto
            assert "«Ver teléfono»" in mensaje.html


def test_un_aviso_sin_turno_no_habla_del_telefono(c):
    _, negocio = _turno_del_mail()
    mensaje = mensajes.al_negocio_aviso("mp_conectado", negocio=negocio, t=None, mp_payment_id=None)
    assert "teléfono" not in mensaje.texto.lower()


def test_recordar_ya_no_manda_a_buscar_el_telefono_al_mail(c):
    from .test_recordar import tocar
    respuesta = tocar(c, turno(telefono="123"))
    assert respuesta.status_code == 422 and "mail" not in respuesta.text
    assert "«Ver teléfono»" in respuesta.text
