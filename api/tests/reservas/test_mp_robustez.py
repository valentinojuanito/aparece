"""Día 3, después de la revisión: la seña sigue andando cuando algo sale mal a mitad de camino.

- Renovar el permiso: si se pierde la respuesta o la base no guarda el token nuevo, el negocio no queda sin cobro.
- La base que falla: nunca un error crudo (su texto traería el UPDATE con los tokens cifrados) ni un 500.
- La búsqueda periódica de pagos: mira las reservas cuyo link pudo cobrar hace poco, en cualquier estado, primero las
  que esperan su seña; encuentra el pago de una reserva cancelada y el segundo pago; una renovación por negocio.
- La tarea periódica: una parte que falla no corta las otras, y cada reserva se decide con la hora de ese momento.

Mercado Pago está simulado (mp_falso.py). La guardia de la regla 1 de test_mp_sena.py corre también acá.
"""

import logging
import random
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import event, select, update
from sqlalchemy.exc import DBAPIError, OperationalError

from app import db
from app.db import sesion
from app.reservas import catalogo, cifrado, disponibilidad, mp_api, pagos_mp, reservas
from app.reservas.modelos import ZONA_HORARIA, Aviso, ConexionMP, EventoMP, Negocio, Reserva
from app.reservas.pagos_mp import ErrorDePago, SinCobro

from .ayudas import AHORA
from .mp_falso import CLAVE_CIFRADO, CONFIG, conectar
from .test_mp_avisos import avisar, avisos_al_negocio, mas, pagos_de
from .test_mp_sena import (  # noqa: F401  (c es la fixture, con la guardia de la regla 1)
    OTRO_USUARIO, TEL, USUARIO, c, cuantas, en_base, hid, libres, preferencias, reservar, token_del_negocio,
)

POR_VENCER = AHORA + timedelta(days=151)  # al token le quedan 29 días: se renueva al usarlo


def negocio(c) -> Negocio:
    with sesion() as s:
        return s.get(Negocio, c.negocio)


def avisos_del_negocio(c) -> list[str]:
    with sesion() as s:
        return list(s.scalars(select(Aviso.tipo).where(Aviso.negocio_id == c.negocio).order_by(Aviso.creado)))


def renovaciones(c) -> list[httpx.Request]:
    return [p for p in c.mp.pedidos_a("POST", "/oauth/token") if b'"refresh_token"' in p.content]


@contextmanager
def base_que_no_guarda_tokens(veces: int):
    """Las próximas `veces` escrituras de tokens en res_negocios fallan como una base ocupada, con el texto que trae
    un error de verdad: el UPDATE y sus parámetros (los tokens cifrados)."""
    quedan = {"veces": veces}

    def antes(_conexion, _cursor, sentencia, parametros, _contexto, _varias):
        if quedan["veces"] > 0 and sentencia.lstrip().upper().startswith("UPDATE RES_NEGOCIOS") and \
                "mp_access_token_cifrado" in sentencia:
            quedan["veces"] -= 1
            original = sqlite3.OperationalError("database is locked")
            original.sqlite_errorcode = 5  # SQLITE_BUSY
            raise OperationalError(sentencia, parametros, original)

    event.listen(db._engine, "before_cursor_execute", antes)
    try:
        yield quedan
    finally:
        event.remove(db._engine, "before_cursor_execute", antes)


@contextmanager
def base_ocupada_al_leer_pagos(veces: int):
    """Las próximas `veces` lecturas de res_pagos.mp_payment_id (la de la búsqueda de pagos) fallan como base ocupada."""
    quedan = {"veces": veces}

    def antes(_conexion, _cursor, sentencia, parametros, _contexto, _varias):
        if quedan["veces"] > 0 and sentencia.lstrip().upper().startswith("SELECT RES_PAGOS.MP_PAYMENT_ID"):
            quedan["veces"] -= 1
            original = sqlite3.OperationalError("database is locked")
            original.sqlite_errorcode = 5  # SQLITE_BUSY
            raise OperationalError(sentencia, parametros, original)

    event.listen(db._engine, "before_cursor_execute", antes)
    try:
        yield quedan
    finally:
        event.remove(db._engine, "before_cursor_execute", antes)


# --- Renovar el permiso ---


def test_si_se_pierde_la_respuesta_de_la_renovacion_sigue_cobrando(c, monkeypatch):
    """Mercado Pago renovó (y gastó el refresh token) pero la respuesta no llegó. La renovación siguiente da
    invalid_grant: antes eso borraba un access token que todavía valía y dejaba al negocio sin cobro."""
    vigente = token_del_negocio(c.negocio)
    atender, perder = c.mp.atender, {"una_vez": True}

    def renovar_y_perder(pedido):
        respuesta = atender(pedido)
        if pedido.url.path == "/oauth/token" and b'"refresh_token"' in pedido.content and perder["una_vez"]:
            perder["una_vez"] = False
            raise httpx.ReadTimeout("se cortó", request=pedido)
        return respuesta

    monkeypatch.setattr(mp_api, "transporte", httpx.MockTransport(renovar_y_perder))
    assert pagos_mp.token_para_cobrar(c.negocio, ahora=POR_VENCER).valor == vigente  # el de ahora todavía vale
    pagos_mp.tarea_periodica(ahora=POR_VENCER + timedelta(minutes=2))  # invalid_grant

    assert catalogo.cobra_de_verdad(negocio(c)) and token_del_negocio(c.negocio) == vigente
    assert avisos_del_negocio(c) == ["mp_conectado", "mp_reconectar"]
    assert pagos_mp.token_para_cobrar(c.negocio, ahora=POR_VENCER + timedelta(minutes=4)).valor == vigente


def test_permiso_quitado_queda_sin_cobro_en_el_primer_uso(c):
    """El dueño quitó la aplicación desde su cuenta: el refresh da invalid_grant y el access token ya no vale. Se
    sigue con el token hasta que Mercado Pago lo rechaza; ahí queda sin cobro y el horario no queda retenido."""
    c.mp.quitar_permiso(USUARIO)
    with sesion() as s:
        s.get(Negocio, c.negocio).mp_token_vence = AHORA + timedelta(days=10)
        s.commit()

    with pytest.raises(SinCobro) as error:
        reservar(c)

    assert str(error.value) == pagos_mp.SIN_COBRO
    assert "09:00" in libres(c) and c.mp.preferencias == {}  # Mercado Pago rechazó el token: no se creó nada
    assert not catalogo.mp_conectado(negocio(c)) and catalogo.ver_servicios(c.negocio).toma_senas is False
    assert avisos_del_negocio(c) == ["mp_conectado", "mp_reconectar", "mp_sin_cobro"]


def test_si_la_base_falla_al_guardar_el_token_renovado_se_reintenta(c):
    viejo = token_del_negocio(c.negocio)
    with base_que_no_guarda_tokens(1) as falla:
        token = pagos_mp.token_para_cobrar(c.negocio, ahora=POR_VENCER)
    assert falla["veces"] == 0  # falló una vez y se guardó al reintentar
    assert token.valor != viejo and token.valor == token_del_negocio(c.negocio)
    assert negocio(c).mp_token_vence > POR_VENCER + timedelta(days=170)
    # El refresh guardado es el nuevo: la renovación siguiente anda.
    assert pagos_mp.renovar_token(c.negocio, forzar=True, ahora=POR_VENCER + timedelta(days=1))
    assert avisos_del_negocio(c) == ["mp_conectado"]


def test_si_la_base_no_guarda_el_token_renovado_no_hay_error_crudo_ni_queda_sin_cobro(c, caplog):
    viejo = token_del_negocio(c.negocio)
    with caplog.at_level(logging.WARNING), base_que_no_guarda_tokens(10):
        with pytest.raises(reservas.ErrorDeConsulta) as error:
            pagos_mp.renovar_token(c.negocio, ahora=POR_VENCER)
    assert not isinstance(error.value, DBAPIError) and error.value.__cause__ is None
    assert "gAAAA" not in str(error.value) and "gAAAA" not in caplog.text and "UPDATE" not in caplog.text
    assert "se perdió" in caplog.text
    # El refresh guardado ya está gastado en Mercado Pago: la renovación siguiente da invalid_grant, pero el token de
    # ahora sigue valiendo y el negocio sigue cobrando (le pide que vuelva a conectar).
    assert pagos_mp.token_para_cobrar(c.negocio, ahora=POR_VENCER + timedelta(minutes=2)).valor == viejo
    assert catalogo.cobra_de_verdad(negocio(c)) and avisos_del_negocio(c) == ["mp_conectado", "mp_reconectar"]
    publica = reservar(c, ahora=AHORA)
    assert publica.link_pago


@contextmanager
def otro_proceso_antes_de_guardar_el_token(monkeypatch, valores: dict):
    """Día 5, ronda 4. El commit del token renovado falla como una base ocupada; con el rollback se suelta la fila del
    negocio y, antes del reintento de _guardar_renovacion, otro proceso (otra conexión) cambia el negocio y hace
    commit. Así en SQLite y en Postgres: el otro proceso escribe cuando la fila ya está libre, como en la realidad."""
    quedan = {"veces": 1}
    original = pagos_mp._guardar_renovacion

    def antes(_conexion, _cursor, sentencia, parametros, _contexto, _varias):
        if quedan["veces"] > 0 and sentencia.lstrip().upper().startswith("UPDATE RES_NEGOCIOS") \
                and "mp_access_token_cifrado" in sentencia:
            quedan["veces"] -= 1
            error = sqlite3.OperationalError("database is locked")
            error.sqlite_errorcode = 5
            raise OperationalError(sentencia, parametros, error)

    def otro_proceso_y_despues_guardar(*args, **kwargs):
        with db._engine.connect() as otra:
            otra.execute(update(Negocio).where(Negocio.id == valores["_id"])
                         .values(**{k: v for k, v in valores.items() if k != "_id"}))
            otra.commit()
        return original(*args, **kwargs)

    monkeypatch.setattr(pagos_mp, "_guardar_renovacion", otro_proceso_y_despues_guardar)
    event.listen(db._engine, "before_cursor_execute", antes)
    try:
        yield quedan
    finally:
        event.remove(db._engine, "before_cursor_execute", antes)


def test_el_reintento_del_token_renovado_no_reconecta_un_negocio_que_el_panel_desconecto(c, monkeypatch, caplog):
    desconectar = {"_id": c.negocio, "mp_access_token_cifrado": None, "mp_refresh_token_cifrado": None,
                   "mp_token_vence": None}
    with caplog.at_level(logging.WARNING), otro_proceso_antes_de_guardar_el_token(monkeypatch, desconectar) as falla:
        quedo = pagos_mp.renovar_token(c.negocio, ahora=POR_VENCER)
    assert falla["veces"] == 0  # el commit de la renovación falló y el otro proceso desconectó antes del reintento
    assert quedo is False and not catalogo.mp_conectado(negocio(c))
    assert "gAAAA" not in caplog.text


def test_el_reintento_del_token_renovado_no_mezcla_tokens_de_una_cuenta_con_otra(c, monkeypatch):
    otra_cuenta = {"_id": c.negocio, "mp_user_id": OTRO_USUARIO,
                   "mp_access_token_cifrado": cifrado.cifrar(f"APP_USR-otra-cuenta-{OTRO_USUARIO}"),
                   "mp_refresh_token_cifrado": cifrado.cifrar("TG-otra-cuenta")}
    with otro_proceso_antes_de_guardar_el_token(monkeypatch, otra_cuenta) as falla:
        pagos_mp.renovar_token(c.negocio, ahora=POR_VENCER)
    assert falla["veces"] == 0
    n = negocio(c)
    assert n.mp_user_id == OTRO_USUARIO
    assert cifrado.descifrar(n.mp_access_token_cifrado) == f"APP_USR-otra-cuenta-{OTRO_USUARIO}"
    assert cifrado.descifrar(n.mp_refresh_token_cifrado) == "TG-otra-cuenta"


def test_la_vuelta_del_oauth_con_la_base_caida_da_una_pagina_clara(c, caplog):
    link = pagos_mp.link_de_conexion(c.negocio, ahora=AHORA).link
    code, state = c.mp.autorizar(link, USUARIO)
    with caplog.at_level(logging.WARNING), base_que_no_guarda_tokens(1):
        vuelta = pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA)
    assert (vuelta.estado_http, vuelta.titulo) == (503, "No se pudo conectar") and "link nuevo" in vuelta.texto
    assert "gAAAA" not in caplog.text and "UPDATE" not in caplog.text


def test_la_vuelta_del_oauth_con_la_base_caida_por_la_api(c, cliente):
    link = pagos_mp.link_de_conexion(c.negocio, ahora=AHORA).link
    code, state = c.mp.autorizar(link, USUARIO)
    with base_que_no_guarda_tokens(1):
        pagina = cliente.get("/api/reservas/mp/oauth/vuelta", params={"code": code, "state": state})
    assert pagina.status_code == 503 and "No se pudo conectar" in pagina.text and "gAAAA" not in pagina.text


def test_reservar_con_la_base_caida_al_renovar_da_un_error_de_consulta(c, cliente):
    with sesion() as s:
        s.get(Negocio, c.negocio).mp_token_vence = AHORA + timedelta(days=10)
        s.commit()
    with base_que_no_guarda_tokens(10):
        respuesta = cliente.post("/api/reservas/reservas", json={
            "horario_id": reservar.__globals__["hid"](c), "nombre": "Ana Pérez", "telefono": TEL})
    assert respuesta.status_code == 503 and "gAAAA" not in respuesta.text
    assert cuantas(reservas.Reserva) == 0


def test_renovacion_que_vuelve_con_otra_cuenta_no_se_usa(c, monkeypatch, caplog):
    vigente = token_del_negocio(c.negocio)
    monkeypatch.setattr(mp_api, "renovar", lambda **_: c.mp.emitir_tokens("555555555"))
    with caplog.at_level(logging.ERROR):
        assert pagos_mp.token_para_cobrar(c.negocio, ahora=POR_VENCER).valor == vigente
    guardado = negocio(c)
    assert guardado.mp_user_id == USUARIO and token_del_negocio(c.negocio) == vigente
    assert guardado.mp_refresh_token_cifrado is None and avisos_del_negocio(c) == ["mp_conectado", "mp_reconectar"]
    assert "otra cuenta" in caplog.text


# --- La clave de cifrado cambió ---


def test_si_cambia_la_clave_de_cifrado_no_dice_que_toma_senas(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_CLAVE_CIFRADO", "otra-clave-larga-de-prueba-para-cifrar-tokens-98765")
    estado = pagos_mp.estado_de_cobro(c.negocio)
    assert estado.conectado is True and estado.toma_senas is False
    assert "RESERVAS_CLAVE_CIFRADO" in estado.aviso and "vuelva a conectar" in estado.aviso
    assert catalogo.ver_servicios(c.negocio).toma_senas is False
    with pytest.raises(SinCobro):
        reservar(c)
    assert cuantas(reservas.Reserva) == 0
    # Aunque el token ya haya vencido, el panel sigue diciendo que es la clave (no las credenciales de la aplicación).
    pagos_mp.tarea_periodica(ahora=AHORA + timedelta(days=181))
    with sesion() as s:
        s.get(Negocio, c.negocio).mp_token_vence = AHORA - timedelta(days=1)
        s.commit()
    vencido = pagos_mp.estado_de_cobro(c.negocio)
    assert vencido.toma_senas is False and "RESERVAS_CLAVE_CIFRADO" in vencido.aviso
    assert "MP_RESERVAS_CLIENT_ID" not in vencido.aviso
    # Con la clave de antes, todo vuelve.
    monkeypatch.setenv("RESERVAS_CLAVE_CIFRADO", CLAVE_CIFRADO)
    with sesion() as s:
        s.get(Negocio, c.negocio).mp_token_vence = AHORA + timedelta(days=100)
        s.commit()
    assert pagos_mp.estado_de_cobro(c.negocio).toma_senas is True


# --- PKCE y la preferencia ---


@pytest.mark.parametrize("al_pedir, al_volver", [("1", "0"), ("0", "1")])
def test_la_vuelta_usa_pkce_si_el_link_lo_llevo(c, monkeypatch, al_pedir, al_volver):
    """Si MP_RESERVAS_PKCE cambia entre que se pide el link y vuelve el dueño, manda lo que el link prometió."""
    monkeypatch.setenv("MP_RESERVAS_PKCE", al_pedir)
    link = pagos_mp.link_de_conexion(c.negocio, ahora=AHORA).link
    code, state = c.mp.autorizar(link, USUARIO)
    monkeypatch.setenv("MP_RESERVAS_PKCE", al_volver)
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).titulo == "Mercado Pago conectado"
    canje = c.mp.cuerpo(c.mp.pedidos_a("POST", "/oauth/token")[-1])
    assert ("code_verifier" in canje) is (al_pedir == "1")
    with sesion() as s:
        assert s.get(ConexionMP, state.split(".")[0]).pkce is (al_pedir == "1")


def test_preferencia_sin_cobrador_no_se_entrega(c, monkeypatch):
    """Si Mercado Pago no dice de qué cuenta es la preferencia, no se sabe adónde va la plata: no se entrega."""
    atender = c.mp.atender

    def sin_cobrador(pedido):
        respuesta = atender(pedido)
        if pedido.method == "POST" and pedido.url.path == "/checkout/preferences":
            datos = respuesta.json()
            del datos["collector_id"]
            return httpx.Response(201, json=datos)
        return respuesta

    monkeypatch.setattr(mp_api, "transporte", httpx.MockTransport(sin_cobrador))
    with pytest.raises(ErrorDePago):
        reservar(c)
    assert "09:00" in libres(c)


# --- La búsqueda periódica de pagos ---


def busquedas(c) -> list[str]:
    return [b.url.params["external_reference"] for b in c.mp.pedidos_a("GET", "/v1/payments/search")]


CINCO = [("9:00", "Ana Pérez"), ("9:30", "Bea Díaz"), ("10:00", "Carla Gómez"), ("10:30", "Dora Ruiz"),
         ("11:00", "Eva Sosa")]


def cinco_reservas(c, ahora=AHORA):
    """Cinco reservas con link, una cada 10 segundos (la última es la más nueva)."""
    return [reservar(c, hora=h, telefono=f"11 5555-00{i:02d}", nombre=nombre, ahora=ahora + timedelta(seconds=10 * i))
            for i, (h, nombre) in enumerate(CINCO)]


def test_un_pago_sin_aviso_se_encuentra_aunque_la_tarea_no_haya_corrido_en_horas(c):
    """El servicio gratis de Render se duerme: la búsqueda puede volver a correr horas después de que venció la
    reserva. Mientras la reserva siga esperando su seña (hasta 3 días), su pago se busca igual."""
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)  # pagó a tiempo; el aviso no llegó
    assert pagos_mp.tarea_periodica(ahora=mas(80))["conciliados"] == 1
    assert en_base(publica.reserva_id).estado == "confirmada"  # el horario seguía libre
    assert pagos_de(publica.reserva_id) == [("aprobado", pago)]


def test_un_pago_sin_aviso_encontrado_cuando_el_turno_ya_paso_queda_para_devolver(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert pagos_mp.tarea_periodica(ahora=mas(60 * 24))["conciliados"] == 1  # un día después: el turno ya pasó
    assert pagos_de(publica.reserva_id) == [("pago_sin_turno", pago)]
    assert avisos_al_negocio() == [("pago_sin_turno", pago)]


def test_pasados_3_dias_ya_no_se_busca(c):
    publica = reservar(c)
    c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert pagos_mp.tarea_periodica(ahora=mas(15 + 3 * 24 * 60 + 1))["conciliados"] == 0
    assert busquedas(c) == []


def test_las_viejas_sin_pagar_no_tapan_a_una_nueva(c, monkeypatch, caplog):
    """Muchas reservas que nadie pagó no tapan a una nueva: las recientes van primero y las viejas se miran por
    turnos, así ninguna queda sin mirar."""
    monkeypatch.setattr(pagos_mp, "TOPE_POR_VUELTA", 3)
    monkeypatch.setattr(pagos_mp, "CUPO_VIEJAS", 1)
    viejas = cinco_reservas(c)
    tarde = mas(15 + 61)  # vencieron hace más de una hora
    nueva = reservar(c, hora="11:30", telefono="11 5555-0099", nombre="Nueva Persona", ahora=tarde)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=nueva.reserva_id)
    with caplog.at_level(logging.WARNING):
        assert pagos_mp.tarea_periodica(ahora=tarde + timedelta(minutes=2))["conciliados"] == 1
    assert pagos_de(nueva.reserva_id) == [("aprobado", pago)]
    assert busquedas(c)[0] == nueva.reserva_id and len(busquedas(c)) == 3
    assert "van por turnos" in caplog.text

    # Las viejas se van mirando por turnos: en unas pocas vueltas, todas.
    vistas = set(busquedas(c))
    for n in range(2, 8):
        pagos_mp.tarea_periodica(ahora=tarde + timedelta(minutes=2 * n))
        vistas |= set(busquedas(c))
    assert {v.reserva_id for v in viejas} <= vistas


def test_cuando_hay_mas_de_las_que_entran_se_miran_por_turnos_sin_olvidar_ninguna(c, monkeypatch, caplog):
    """La mitad del cupo va siempre a las primeras (las que esperan su seña, las más nuevas); la otra mitad, por
    turnos entre las demás. Una que se pagó sin aviso se encuentra aunque no esté entre las primeras."""
    monkeypatch.setattr(pagos_mp, "TOPE_POR_VUELTA", 2)
    reservas_ = cinco_reservas(c)
    mas_vieja = reservas_[0]
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=mas_vieja.reserva_id)
    with caplog.at_level(logging.WARNING):
        for n in range(5):
            pagos_mp.tarea_periodica(ahora=mas(3 + 2 * n))
    assert "van por turnos" in caplog.text
    assert pagos_de(mas_vieja.reserva_id) == [("aprobado", pago)]
    assert en_base(mas_vieja.reserva_id).estado == "confirmada"
    # Cada vuelta mira 2: la más nueva siempre, y una de las demás por turno.
    por_vuelta = [busquedas(c)[i:i + 2] for i in range(0, len(busquedas(c)), 2)]
    assert all(vuelta[0] == reservas_[-1].reserva_id for vuelta in por_vuelta)


def test_la_busqueda_encuentra_el_pago_de_una_reserva_cancelada(c):
    """Cancelada, pero el link seguía vivo y la persona pagó; el aviso no llegó. El negocio tiene que saberlo."""
    publica = reservar(c)
    reservas.cancelar_por_el_negocio(publica.reserva_id, ahora=mas(2))
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)

    assert pagos_mp.tarea_periodica(ahora=mas(4))["conciliados"] == 1

    assert en_base(publica.reserva_id).estado == "cancelada"
    assert pagos_de(publica.reserva_id) == [("pago_sin_turno", pago)]
    assert avisos_al_negocio() == [("pago_sin_turno", pago)]


def test_la_busqueda_encuentra_un_segundo_pago(c):
    publica = reservar(c)
    primero = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert pagos_mp.tarea_periodica(ahora=mas(3))["conciliados"] == 1
    segundo = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)  # con el mismo link, sin aviso

    assert pagos_mp.tarea_periodica(ahora=mas(5))["conciliados"] == 1
    assert pagos_mp.tarea_periodica(ahora=mas(7))["conciliados"] == 0  # ya anotado: no se consulta de nuevo

    assert sorted(pagos_de(publica.reserva_id)) == [("aprobado", primero), ("pago_doble", segundo)]
    assert avisos_al_negocio() == [("pago_doble", segundo)]
    assert len(c.mp.pedidos_a("GET", f"/v1/payments/{segundo}")) == 1


def test_una_renovacion_por_negocio_en_cada_vuelta(c):
    """Con Mercado Pago fallando en /oauth/token, cada reserva no dispara otra renovación."""
    for i, (hora, nombre) in enumerate([("9:00", "Ana Pérez"), ("9:30", "Bea Díaz"), ("10:00", "Carla Gómez")]):
        reservar(c, hora=hora, telefono=f"11 5555-00{i:02d}", nombre=nombre)
    with sesion() as s:
        s.get(Negocio, c.negocio).mp_token_vence = AHORA + timedelta(days=10)
        s.commit()
    c.mp.fallas[("POST", "/oauth/token")] = 500
    antes = len(renovaciones(c))
    pagos_mp.tarea_periodica(ahora=mas(3))
    assert len(renovaciones(c)) - antes == 2  # una de _renovar_los_que_vencen y una de la búsqueda
    assert len(busquedas(c)) == 3


def test_una_renovacion_por_negocio_aunque_mercado_pago_rechace_el_token(c):
    """Mercado Pago rechaza el token (401) y no deja renovar (500): la primera búsqueda intenta renovar, y las
    demás reservas de ese negocio se saltean en esa vuelta."""
    for i, (hora, nombre) in enumerate(CINCO[:4]):
        reservar(c, hora=hora, telefono=f"11 5555-00{i:02d}", nombre=nombre)
    c.mp.tokens.clear()  # ningún token vale
    c.mp.fallas[("POST", "/oauth/token")] = 500
    antes = len(renovaciones(c))
    pagos_mp.tarea_periodica(ahora=mas(3))
    assert len(renovaciones(c)) - antes == 1 and len(busquedas(c)) == 1
    assert catalogo.mp_conectado(negocio(c))  # un Mercado Pago caído no borra nada


def test_un_error_de_la_base_en_una_reserva_no_saltea_al_negocio(c, caplog):
    """La base ocupada un instante al buscar una reserva: va al log y se siguen buscando las demás del negocio (no es
    un problema del token)."""
    cinco = cinco_reservas(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=cinco[0].reserva_id)  # la más vieja; el aviso no llegó
    with caplog.at_level(logging.WARNING), base_ocupada_al_leer_pagos(1) as falla:
        assert pagos_mp.tarea_periodica(ahora=mas(3))["conciliados"] == 1
    assert falla["veces"] == 0 and len(busquedas(c)) == 5
    assert "no se buscaron los pagos de la reserva" in caplog.text and "BaseOcupada" in caplog.text
    assert pagos_de(cinco[0].reserva_id) == [("aprobado", pago)]


@pytest.mark.parametrize("cada", [2, 4, 6])
def test_los_turnos_no_dependen_de_cuanto_tarde_cada_vuelta(c, monkeypatch, cada):
    """Si una vuelta tarda (Mercado Pago lento), la siguiente arranca más tarde: los turnos siguen la cuenta de vueltas,
    no la hora, así ninguna reserva queda afuera para siempre."""
    monkeypatch.setattr(pagos_mp, "TOPE_POR_VUELTA", 2)
    cinco = cinco_reservas(c)
    ids = [r.reserva_id for r in cinco]
    c.mp.nuevo_pago(cobrador=USUARIO, referencia=ids[0])
    tarde = mas(15 + 61)  # todas viejas
    for k in range(6):
        pagos_mp.tarea_periodica(ahora=tarde + timedelta(minutes=cada * k))
    assert set(ids) <= set(busquedas(c))
    assert en_base(ids[0]).estado == "confirmada"


# --- La tarea periódica no se corta ---


def test_una_parte_que_falla_no_corta_la_tarea(c, monkeypatch, caplog):
    publica = reservar(c)
    c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)

    def rota(_reloj):
        raise RuntimeError("algo con un token APP_USR-que-no-va-al-log")

    monkeypatch.setattr(pagos_mp, "_renovar_los_que_vencen", rota)
    with caplog.at_level(logging.WARNING):
        assert pagos_mp.tarea_periodica(ahora=mas(3)) == {"renovados": 0, "cortes": 0, "avisos": 0, "conciliados": 1}
    assert "RuntimeError" in caplog.text and "APP_USR" not in caplog.text


def test_procesar_un_aviso_nunca_levanta_y_se_reintenta(c, monkeypatch, caplog):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    procesar = pagos_mp.procesar_pago

    def rota(*_args, **_kwargs):
        raise DBAPIError("UPDATE res_reservas SET telefono=?", ("+5491155550001",), Exception("se cortó"))

    monkeypatch.setattr(pagos_mp, "procesar_pago", rota)
    with caplog.at_level(logging.WARNING):
        assert avisar(pago, mas(2)) == (200, None)
    assert "+5491155550001" not in caplog.text and "UPDATE" not in caplog.text
    [evento] = cuantos_eventos()
    assert evento.procesado is None

    monkeypatch.setattr(pagos_mp, "procesar_pago", procesar)
    assert pagos_mp.tarea_periodica(ahora=mas(4))["avisos"] == 1
    assert en_base(publica.reserva_id).estado == "confirmada"


def cuantos_eventos() -> list[EventoMP]:
    with sesion() as s:
        return s.scalars(select(EventoMP)).all()


def test_la_tarea_no_reintenta_un_aviso_que_se_esta_procesando(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    from .test_mp_avisos import armar_aviso

    query, encabezados, cuerpo = armar_aviso(pago, momento=mas(2))
    assert pagos_mp.recibir_aviso(query=query, encabezados=encabezados, cuerpo=cuerpo, ahora=mas(2))[0] == 200
    # Recién llegado (la ruta lo procesa en segundo plano): la tarea no lo toma.
    assert pagos_mp.tarea_periodica(ahora=mas(2) + timedelta(seconds=30))["avisos"] == 0
    assert pagos_mp.tarea_periodica(ahora=mas(4))["avisos"] == 1


def test_cada_reserva_se_decide_con_la_hora_de_ese_momento(c, monkeypatch):
    """Una vuelta con Mercado Pago lento: la búsqueda empieza 20:33 y llega a la reserva pagada 20:38. A esa hora la
    retención que tapaba el horario (vence 20:35) ya venció: el pago tardío confirma, no queda pago_sin_turno."""
    primera = reservar(c)  # vence 20:15
    c.mp.nuevo_pago(cobrador=USUARIO, referencia=primera.reserva_id)  # pagó, y el aviso no llegó
    c.mp.fallas[("GET", "/v1/payments/search")] = 503  # Mercado Pago caído un rato
    pagos_mp.tarea_periodica(ahora=mas(12))
    segunda = reservar(c, telefono="11 5555-0002", nombre="Otra Persona", ahora=mas(20))  # vence 20:35, no paga
    del c.mp.fallas[("GET", "/v1/payments/search")]

    reloj = {"ahora": mas(33)}
    atender = c.mp.atender

    def lento(pedido):
        if pedido.url.path == "/v1/payments/search" and pedido.url.params["external_reference"] == primera.reserva_id:
            reloj["ahora"] = mas(38)  # la búsqueda tardó
        return atender(pedido)

    monkeypatch.setattr(mp_api, "transporte", httpx.MockTransport(lento))
    monkeypatch.setattr(pagos_mp, "_ahora", lambda: reloj["ahora"])
    pagos_mp.tarea_periodica()

    assert en_base(primera.reserva_id).estado == "confirmada"
    assert en_base(segunda.reserva_id).estado == "vencida"  # venció 20:35 y soltó el horario
    assert [estado for estado, _ in pagos_de(primera.reserva_id)] == ["aprobado"]


def test_un_solo_aviso_por_pago_aunque_lleguen_dos_a_la_vez(c):
    publica = reservar(c)
    reserva = en_base(publica.reserva_id)
    barrera, errores = threading.Barrier(4), []

    def avisar_a_la_vez():
        barrera.wait()
        try:
            pagos_mp._avisar_una_vez(reserva, "pago_no_coincide", "90000000777")
        except Exception as error:  # noqa: BLE001
            errores.append(error)

    hilos = [threading.Thread(target=avisar_a_la_vez) for _ in range(4)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert errores == [] or all(isinstance(e, reservas.BaseOcupada) for e in errores)
    assert avisos_al_negocio() == [("pago_no_coincide", "90000000777")]


def test_reservar_nunca_deja_salir_un_error_crudo_de_la_base(c, monkeypatch):
    def rota(_negocio, **_opciones):
        raise OperationalError("SELECT res_negocios.mp_access_token_cifrado", ("gAAAA-secreto",),
                               Exception("se cortó"))

    monkeypatch.setattr(pagos_mp, "cobra_de_verdad", rota)
    with pytest.raises(reservas.ErrorDeConsulta) as error:
        reservar(c)
    assert not isinstance(error.value, DBAPIError) and "gAAAA" not in str(error.value)


def test_el_token_en_el_log_de_la_renovacion_nunca(c, caplog):
    """Los caminos nuevos (reconectar, reintentar el guardado) tampoco escriben tokens ni claves en el log."""
    with caplog.at_level(logging.DEBUG):
        with base_que_no_guarda_tokens(1):
            pagos_mp.token_para_cobrar(c.negocio, ahora=POR_VENCER)
        c.mp.fallas[("POST", "/oauth/token")] = (400, "invalid_grant")
        pagos_mp.renovar_token(c.negocio, forzar=False, ahora=POR_VENCER + timedelta(days=150))
    for secreto in [*c.mp.emitidos, cifrado.cifrar("x")[:10]]:
        assert secreto not in caplog.text


# --- Devoluciones y contracargos ---


@pytest.mark.parametrize("estado", ["refunded", "charged_back"])
def test_una_devolucion_despues_de_confirmar_ya_no_dice_que_la_sena_esta_paga(c, estado):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(2)) == (200, "confirmada")
    assert reservas.publicar_por_id(publica.reserva_id, ahora=mas(3)).sena_pagada is True

    c.mp.pagos[pago]["status"] = estado  # el negocio la devolvió desde su cuenta, o hubo un contracargo
    assert avisar(pago, mas(30), accion="payment.updated") == (200, "devuelto")
    assert avisar(pago, mas(31), accion="payment.updated") == (200, f"no_aprobado:{estado}")  # otra vez: nada

    vista = reservas.publicar_por_id(publica.reserva_id, ahora=mas(32))
    assert vista.estado == "confirmada" and vista.sena_pagada is False  # la reserva la decide el negocio
    assert vista.proximo_paso.startswith("Turno confirmado.") and "seña está paga" not in vista.proximo_paso
    assert pagos_de(publica.reserva_id) == [("devuelto", pago)]
    assert avisos_al_negocio() == [("sena_devuelta", pago)]


def test_devolver_el_pago_doble_no_genera_otro_aviso(c):
    publica = reservar(c)
    primero = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    segundo = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(primero, mas(2))[1] == "confirmada" and avisar(segundo, mas(3))[1] == "pago_doble"

    c.mp.pagos[segundo]["status"] = "refunded"  # el negocio hizo lo que se le pidió
    assert avisar(segundo, mas(30), accion="payment.updated") == (200, "devuelto")

    assert sorted(pagos_de(publica.reserva_id)) == [("aprobado", primero), ("devuelto", segundo)]
    assert avisos_al_negocio() == [("pago_doble", segundo)]
    assert reservas.publicar_por_id(publica.reserva_id, ahora=mas(31)).sena_pagada is True


@pytest.mark.parametrize("estado", ["refunded", "charged_back"])
def test_devolver_el_primero_de_un_pago_doble_no_deja_la_reserva_sin_sena(c, estado):
    """Los dos pagos se ven iguales en Mercado Pago, y un contracargo no lo elige el negocio: se devuelve el primero
    y no el segundo. El negocio sigue teniendo una seña de esa reserva: el otro pago pasa a ser el que vale, y no se
    avisa «seña devuelta: la plata ya no está en la cuenta»."""
    publica = reservar(c)
    primero = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    segundo = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(primero, mas(2))[1] == "confirmada" and avisar(segundo, mas(3))[1] == "pago_doble"

    c.mp.pagos[primero]["status"] = estado
    assert avisar(primero, mas(30), accion="payment.updated") == (200, "devuelto")
    assert avisar(primero, mas(31), accion="payment.updated") == (200, f"no_aprobado:{estado}")  # otra vez: nada

    assert pagos_de(publica.reserva_id) == [("devuelto", primero), ("aprobado", segundo)]
    assert avisos_al_negocio() == [("pago_doble", segundo)]  # sin «sena_devuelta»
    vista = reservas.publicar_por_id(publica.reserva_id, ahora=mas(32))
    assert vista.estado == "confirmada" and vista.sena_pagada is True

    # Ya no queda otra seña: si ahora se devuelve la que vale, es una seña devuelta como cualquiera.
    c.mp.pagos[segundo]["status"] = "refunded"
    assert avisar(segundo, mas(40), accion="payment.updated") == (200, "devuelto")
    assert pagos_de(publica.reserva_id) == [("devuelto", primero), ("devuelto", segundo)]
    assert avisos_al_negocio() == [("pago_doble", segundo), ("sena_devuelta", segundo)]
    assert reservas.publicar_por_id(publica.reserva_id, ahora=mas(41)).sena_pagada is False


def test_con_tres_pagos_devolver_el_que_vale_promueve_uno_solo(c):
    publica = reservar(c)
    primero, segundo, tercero = (c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id) for _ in range(3))
    assert [avisar(pago, mas(2 + i))[1] for i, pago in enumerate((primero, segundo, tercero))] == [
        "confirmada", "pago_doble", "pago_doble"]

    c.mp.pagos[primero]["status"] = "charged_back"
    assert avisar(primero, mas(30), accion="payment.updated") == (200, "devuelto")

    # Vale el más viejo de los que sobraban; el otro sigue para devolver.
    assert pagos_de(publica.reserva_id) == [("devuelto", primero), ("aprobado", segundo), ("pago_doble", tercero)]
    assert avisos_al_negocio() == [("pago_doble", segundo), ("pago_doble", tercero)]
    assert reservas.publicar_por_id(publica.reserva_id, ahora=mas(31)).sena_pagada is True


def test_devolver_el_primero_de_un_pago_doble_de_un_turno_cancelado_tampoco_avisa(c):
    """Con el turno cancelado tampoco se avisa nada, y la cuenta sigue siendo cierta: de los dos pagos el negocio
    todavía tiene uno, que queda como la seña de esa reserva (el mail de la cancelación le pidió devolverla si
    corresponde)."""
    publica = reservar(c)
    primero = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    segundo = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(primero, mas(2))[1] == "confirmada" and avisar(segundo, mas(3))[1] == "pago_doble"
    reservas.cancelar_por_el_negocio(publica.reserva_id, ahora=mas(10))

    c.mp.pagos[primero]["status"] = "refunded"
    assert avisar(primero, mas(30), accion="payment.updated") == (200, "devuelto")

    assert pagos_de(publica.reserva_id) == [("devuelto", primero), ("aprobado", segundo)]
    assert avisos_al_negocio() == [("pago_doble", segundo)]
    vista = reservas.publicar_por_id(publica.reserva_id, ahora=mas(31))
    assert vista.estado == "cancelada" and vista.sena_pagada is True


def test_una_devolucion_de_un_pago_que_no_se_anoto_no_cambia_nada(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id, estado="refunded")
    assert avisar(pago, mas(2)) == (200, "no_aprobado:refunded")
    assert pagos_de(publica.reserva_id) == [("pendiente", None)] and avisos_al_negocio() == []


# --- Lo que dice el contrato ---


def test_el_mismo_pedido_repetido_devuelve_la_reserva_aunque_el_negocio_haya_dejado_de_cobrar(c):
    """La idempotencia va antes que «no toma señas»: si la reserva ya existe, se devuelve, no «no se reservó nada»."""
    retenida = reservar(c)
    confirmada = reservar(c, hora="10:00", telefono="11 5555-0002", nombre="Otra Persona")
    assert avisar(c.mp.nuevo_pago(cobrador=USUARIO, referencia=confirmada.reserva_id), mas(2))[1] == "confirmada"
    pagos_mp.desconectar(c.negocio)

    otra_vez = reservar(c, ahora=mas(3))
    assert otra_vez.ya_existia and otra_vez.reserva_id == retenida.reserva_id and otra_vez.estado == "retenida"
    # Pero el link ya no se entrega: un pago ahí no se podría comprobar, y el turno no se confirmaría.
    assert otra_vez.link_pago is None and otra_vez.pago_hasta is None
    assert (otra_vez.sin_cobro, retenida.sin_cobro, confirmada.sin_cobro) == (True, False, False)
    assert otra_vez.proximo_paso.startswith(
        "El negocio dejó de tomar señas con Mercado Pago, así que esta reserva ya no se puede confirmar: no pagues "
        "el link de la seña.")
    assert reservas.ver_reserva(retenida.reserva_id, TEL, ahora=mas(3)).link_pago is None
    paga = reservar(c, hora="10:00", telefono="11 5555-0002", nombre="Otra Persona", ahora=mas(3))
    assert paga.ya_existia and paga.estado == "confirmada" and paga.sena_pagada
    # Un pedido nuevo, en cambio, no retiene nada.
    with pytest.raises(SinCobro):
        reservar(c, hora="11:00", telefono="11 5555-0003", nombre="Tercera Persona", ahora=mas(3))
    assert cuantas(reservas.Reserva) == 2


@pytest.mark.parametrize("variable", ["MP_RESERVAS_WEBHOOK_SECRET", "MP_RESERVAS_REDIRECT_URI",
                                      "MP_RESERVAS_CLIENT_SECRET"])
def test_si_falta_una_variable_el_link_que_ya_tenia_se_sigue_mostrando(c, monkeypatch, variable):
    """Esas variables hacen falta para tomar reservas nuevas, pero no para consultar un pago: el link de una reserva
    ya retenida se sigue mostrando, y si se paga, el turno se confirma."""
    publica = reservar(c)
    monkeypatch.delenv(variable)
    vista = reservas.ver_reserva(publica.reserva_id, TEL, ahora=mas(2))
    assert vista.link_pago == publica.link_pago and vista.proximo_paso.startswith("Para confirmar el turno")
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert pagos_mp.tarea_periodica(ahora=mas(4))["conciliados"] == 1
    assert pagos_de(publica.reserva_id) == [("aprobado", pago)]


def test_con_el_permiso_vencido_y_sin_con_que_renovarlo_el_link_no_se_muestra(c):
    publica = reservar(c)
    with sesion() as s:
        guardado = s.get(Negocio, c.negocio)
        guardado.mp_token_vence, guardado.mp_refresh_token_cifrado = mas(1), None  # mp_reconectar, y vence ya
        s.commit()
    vista = reservas.ver_reserva(publica.reserva_id, TEL, ahora=mas(2))
    assert vista.link_pago is None and "no pagues el link de la seña" in vista.proximo_paso
    # Con con qué renovarlo, en cambio, el link vale: el pago se consulta después de renovar.
    with sesion() as s:
        s.get(Negocio, c.negocio).mp_refresh_token_cifrado = cifrado.cifrar("TG-refresh-de-prueba")
        s.commit()
    assert reservas.ver_reserva(publica.reserva_id, TEL, ahora=mas(2)).link_pago == publica.link_pago


def test_cancelar_con_el_link_vivo_avisa_que_no_lo_pague(c):
    publica = reservar(c)
    cancelada = reservas.cancelar_por_el_negocio(publica.reserva_id, ahora=mas(2))
    assert cancelada.estado == "cancelada" and cancelada.link_pago is None
    assert "No pagues el link de la seña: sigue cobrando hasta las 20:13" in cancelada.proximo_paso
    # Pasado el horario del link, ya no hace falta decirlo.
    vista = reservas.publicar_por_id(publica.reserva_id, ahora=mas(14))
    assert vista.proximo_paso == "La reserva está cancelada y el horario quedó libre."


@pytest.mark.parametrize("minutos", ["1", "2", "4"])
def test_la_retencion_dura_al_menos_5_minutos(c, monkeypatch, minutos):
    """El link deja de cobrar 2 minutos antes de que venza la retención: con menos de 5, casi no habría tiempo."""
    monkeypatch.setenv("RESERVAS_MINUTOS_RETENCION", minutos)
    publica = reservar(c)
    assert publica.vence == AHORA + timedelta(minutes=5) and publica.pago_hasta == AHORA + timedelta(minutes=3)


def test_una_clave_de_cifrado_corta_no_se_informa_como_que_falta(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_CLAVE_CIFRADO", "corta-de-19-letras!")
    estado = pagos_mp.estado_de_cobro(c.negocio)
    assert estado.faltan_variables == ["RESERVAS_CLAVE_CIFRADO"]
    assert estado.aviso == ("No toma señas: falta configurar RESERVAS_CLAVE_CIFRADO (tiene que tener al menos 32 "
                            "caracteres).")
    with pytest.raises(pagos_mp.FaltaConfigurar, match="al menos 32 caracteres"):
        pagos_mp.link_de_conexion(c.negocio, ahora=AHORA)


def test_el_panel_del_demo_no_se_contradice(c, monkeypatch):
    with sesion() as s:
        s.get(Negocio, c.negocio).demo = True
        s.commit()
    pagos_mp.desconectar(c.negocio)
    monkeypatch.setenv("RESERVAS_DEMO_COBRA", "1")
    estado = pagos_mp.estado_de_cobro(c.negocio)
    assert estado.toma_senas is True and estado.aviso == (
        "Negocio de demostración: su seña sigue simulada (no hay link de pago) hasta que conecte su Mercado Pago.")
    publica = reservar(c)
    assert publica.estado == "retenida" and publica.link_pago is None


def test_el_demo_que_cobra_de_verdad_con_el_permiso_vencido_dice_que_no_toma_senas(c, monkeypatch):
    """Con RESERVAS_DEMO_COBRA=1 y su Mercado Pago conectado, el demo cobra como uno real: si el permiso venció y no se
    puede renovar, reservar con seña da error, así que ver_servicios y el panel no pueden decir que toma señas."""
    monkeypatch.setenv("RESERVAS_DEMO_COBRA", "1")
    with sesion() as s:
        guardado = s.get(Negocio, c.negocio)
        guardado.demo, guardado.mp_token_vence = True, AHORA - timedelta(days=1)
        s.commit()
    c.mp.fallas[("POST", "/oauth/token")] = 503
    with pytest.raises(SinCobro):
        reservar(c)
    assert catalogo.ver_servicios(c.negocio).toma_senas is False
    estado = pagos_mp.estado_de_cobro(c.negocio)
    assert estado.toma_senas is False and "venció y no se pudo renovar" in estado.aviso
    # Cuando Mercado Pago vuelve, cobra de verdad, con link.
    del c.mp.fallas[("POST", "/oauth/token")]
    assert reservar(c).link_pago and catalogo.ver_servicios(c.negocio).toma_senas is True
    assert pagos_mp.estado_de_cobro(c.negocio).toma_senas is True


# --- Cuarta revisión ---


def sin_con_que_renovar(c, vence):
    """mp_reconectar: Mercado Pago no dejó renovar, se borró el refresh y el token de ahora vale hasta `vence`."""
    with sesion() as s:
        guardado = s.get(Negocio, c.negocio)
        guardado.mp_token_vence, guardado.mp_refresh_token_cifrado = vence, None
        s.commit()


def test_sin_con_que_renovar_no_toma_una_sena_que_no_se_podria_comprobar(c):
    """El permiso vence a las 20:10 y no se puede renovar: una seña tomada a las 20:00 cobraría hasta las 20:13 y su
    pago ya no se podría consultar. No se retiene nada, y ver_servicios y el panel dicen que no toma señas."""
    sin_con_que_renovar(c, mas(10))
    antes = len(preferencias(c))
    with pytest.raises(SinCobro):
        reservar(c)
    assert cuantas(reservas.Reserva) == 0 and len(preferencias(c)) == antes
    assert catalogo.ver_servicios(c.negocio).toma_senas is False
    estado = pagos_mp.estado_de_cobro(c.negocio)
    assert estado.toma_senas is False
    assert estado.aviso.startswith("No toma señas: Mercado Pago no dejó renovar el permiso y vence el ")


def test_sin_con_que_renovar_toma_la_sena_si_el_permiso_alcanza_para_comprobarla(c):
    """Vence a las 20:50: alcanza para la retención (hasta las 20:15) y el margen para consultar el pago (30 minutos)."""
    sin_con_que_renovar(c, mas(50))
    assert catalogo.ver_servicios(c.negocio).toma_senas is True
    assert pagos_mp.estado_de_cobro(c.negocio).aviso.startswith("Toma señas, pero Mercado Pago no dejó renovar")
    publica = reservar(c)
    assert publica.link_pago and reservas.ver_reserva(publica.reserva_id, TEL, ahora=mas(5)).link_pago
    assert avisar(c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id), mas(11))[1] == "confirmada"


def test_si_pierde_con_que_renovar_y_vence_antes_de_poder_comprobar_el_pago_el_link_no_se_muestra(c):
    """La reserva se tomó con todo en orden; después Mercado Pago no dejó renovar y el permiso vence a las 20:20, antes
    de que se pueda comprobar un pago hecho al final del link (hasta las 20:13, más el margen)."""
    publica = reservar(c)
    sin_con_que_renovar(c, mas(20))
    vista = reservas.ver_reserva(publica.reserva_id, TEL, ahora=mas(2))
    assert vista.link_pago is None and "no pagues el link de la seña" in vista.proximo_paso
    sin_con_que_renovar(c, mas(60))  # si alcanza, el link se sigue mostrando
    assert reservas.ver_reserva(publica.reserva_id, TEL, ahora=mas(2)).link_pago == publica.link_pago


def test_los_turnos_siguen_aunque_el_proceso_se_reinicie_seguido(c, monkeypatch):
    """Render gratis se duerme y el proceso arranca de nuevo: la cuenta de vueltas no arranca siempre en el mismo
    número, así con reinicios seguidos no se miran siempre las mismas reservas."""
    monkeypatch.setattr(pagos_mp, "TOPE_POR_VUELTA", 2)
    ids = [r.reserva_id for r in cinco_reservas(c)]
    c.mp.nuevo_pago(cobrador=USUARIO, referencia=ids[0])  # la más vieja: la última de la lista de turnos
    tarde = mas(15 + 61)  # todas viejas
    for k in range(12):
        if k % 2 == 0:  # cada 2 vueltas, el proceso arranca de nuevo
            monkeypatch.setattr(pagos_mp, "_VUELTAS", pagos_mp._contador_de_vueltas(random.Random(k)))
        pagos_mp.tarea_periodica(ahora=tarde + timedelta(minutes=2 * k))
    assert set(ids) <= set(busquedas(c))
    assert en_base(ids[0]).estado == "confirmada"


def test_si_la_base_falla_al_anotar_un_pago_encontrado_va_al_log_y_se_reintenta(c, monkeypatch, caplog):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)  # el aviso no llegó
    original, quedan = reservas.registrar_pago, {"veces": 1}

    def ocupada_una_vez(*args, **kwargs):
        if quedan["veces"]:
            quedan["veces"] -= 1
            raise reservas.BaseOcupada("La base está ocupada.")
        return original(*args, **kwargs)

    monkeypatch.setattr(reservas, "registrar_pago", ocupada_una_vez)
    with caplog.at_level(logging.WARNING):
        assert pagos_mp.tarea_periodica(ahora=mas(3))["conciliados"] == 0
    assert f"no se anotó el pago {pago} de la reserva {publica.reserva_id} (BaseOcupada)" in caplog.text
    assert pagos_mp.tarea_periodica(ahora=mas(5))["conciliados"] == 1
    assert pagos_de(publica.reserva_id) == [("aprobado", pago)]


def test_despues_de_renovar_en_la_busqueda_se_sigue_con_el_token_nuevo(c):
    """Mercado Pago rechaza el token guardado (401) y la renovación anda: la búsqueda renueva una vez y consulta los
    pagos con el token nuevo, sin volver a renovar por cada pago."""
    publica = reservar(c)
    primero = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    segundo = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c.mp.tokens.clear()
    antes = len(renovaciones(c))
    assert pagos_mp.tarea_periodica(ahora=mas(3))["conciliados"] == 2
    assert len(renovaciones(c)) - antes == 1
    assert sorted(pagos_de(publica.reserva_id)) == sorted([("aprobado", primero), ("pago_doble", segundo)])


def test_el_panel_da_la_fecha_en_que_deja_de_tomar_senas(c, monkeypatch):
    """Sin con qué renovar, el panel no da la fecha en que vence el permiso sino la de corte: desde ahí no se toman
    señas nuevas (una retención y 30 minutos antes)."""
    sin_con_que_renovar(c, mas(50))  # vence a las 20:50; corta a las 20:05
    corte = mas(5).astimezone(ZONA_HORARIA)
    assert f"antes del {corte:%d/%m/%Y a las %H:%M} o deja de tomar señas" in pagos_mp.estado_de_cobro(c.negocio).aviso
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: mas(4))
    assert catalogo.ver_servicios(c.negocio).toma_senas is True
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: mas(5))
    assert catalogo.ver_servicios(c.negocio).toma_senas is False
    assert pagos_mp.estado_de_cobro(c.negocio).aviso.startswith("No toma señas: Mercado Pago no dejó renovar")
    with pytest.raises(SinCobro):
        reservar(c, ahora=mas(5))
    assert reservar(c, ahora=mas(4)).link_pago  # un minuto antes del corte, sí


def test_si_el_permiso_se_quita_a_mitad_de_una_reserva_se_cuentan_los_pagos_ya_anotados(c, monkeypatch):
    """Dos pagos sin aviso; el dueño quita el permiso después de que se anotó el primero. El primero queda anotado (y
    contado), el segundo se busca en otra vuelta y el negocio se saltea en esta."""
    publica = reservar(c)
    primero = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    aplicar = pagos_mp._aplicar_pago

    def y_quita_el_permiso(*args, **kwargs):
        resultado = aplicar(*args, **kwargs)
        c.mp.quitar_permiso(USUARIO)
        return resultado

    monkeypatch.setattr(pagos_mp, "_aplicar_pago", y_quita_el_permiso)
    assert pagos_mp.tarea_periodica(ahora=mas(3))["conciliados"] == 1
    assert pagos_de(publica.reserva_id) == [("aprobado", primero)]


def test_el_panel_no_culpa_a_las_credenciales_si_el_permiso_sin_renovacion_vencio(c, monkeypatch):
    """Sin con qué renovar y ya vencido: no hay nada que reintentar ni credenciales que revisar; el negocio tiene que
    volver a conectar. En la vuelta siguiente de la tarea queda sin conectar."""
    sin_con_que_renovar(c, mas(50))
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: mas(51))
    assert pagos_mp.estado_de_cobro(c.negocio).aviso == (
        "No toma señas: Mercado Pago no dejó renovar el permiso y ya venció. El negocio tiene que volver a conectar su "
        "Mercado Pago.")
    pagos_mp.tarea_periodica(ahora=mas(52))
    assert pagos_mp.estado_de_cobro(c.negocio).aviso == "No toma señas: el negocio todavía no conectó su Mercado Pago."


def test_si_mercado_pago_rechaza_tambien_el_token_renovado_se_saltea_al_negocio(c):
    """La búsqueda da 401 con cualquier token y la renovación anda: se renueva una vez, se reintenta una vez y el
    negocio se saltea en esa vuelta (no una renovación por cada reserva)."""
    for i, (hora, nombre) in enumerate(CINCO[:4]):
        reservar(c, hora=hora, telefono=f"11 5555-00{i:02d}", nombre=nombre)
    c.mp.fallas[("GET", "/v1/payments/search")] = 401
    antes = len(renovaciones(c))
    pagos_mp.tarea_periodica(ahora=mas(3))
    assert len(renovaciones(c)) - antes == 1 and len(busquedas(c)) == 2
    assert catalogo.mp_conectado(negocio(c))  # no se borra nada: puede ser un problema de Mercado Pago


# --- Cambiar de cuenta de Mercado Pago con señas esperando el pago ---


def volver_de_mercado_pago(c, user_id: str, ahora) -> pagos_mp.Vuelta:
    """El dueño abre un link de conexión nuevo, entra a Mercado Pago con esa cuenta y acepta."""
    link = pagos_mp.link_de_conexion(c.negocio, ahora=ahora).link
    code, state = c.mp.autorizar(link, user_id)
    return pagos_mp.recibir_vuelta(code=code, state=state, ahora=ahora)


def test_no_se_conecta_otra_cuenta_mientras_hay_senas_esperando_el_pago(c):
    """El link de una retenida cobra en la cuenta conectada. Si el negocio pasara a otra cuenta, un pago a tiempo en
    ese link no se podría consultar: ni confirmaría el turno ni se le avisaría al negocio. Mientras ese link pueda
    cobrar o su aviso pueda llegar (la retención y MARGEN_PARA_CONSULTAR), no se conecta otra cuenta."""
    publica = reservar(c)  # 20:00: retenida hasta las 20:15, con el link de una preferencia de la cuenta USUARIO
    assert publica.estado == "retenida" and publica.link_pago
    antes = negocio(c)

    vuelta = volver_de_mercado_pago(c, OTRO_USUARIO, mas(2))

    assert (vuelta.estado_http, vuelta.titulo) == (409, "No se cambió la cuenta de Mercado Pago")
    assert "links de pago todavía pueden cobrar" in vuelta.texto
    assert "después de las 20:45 (hora de Argentina) del 13/12" in vuelta.texto and "link nuevo" in vuelta.texto
    despues = negocio(c)
    assert despues.mp_user_id == USUARIO  # sigue conectado a la cuenta anterior, con sus tokens intactos
    assert (despues.mp_access_token_cifrado, despues.mp_refresh_token_cifrado, despues.mp_token_vence) == (
        antes.mp_access_token_cifrado, antes.mp_refresh_token_cifrado, antes.mp_token_vence)
    assert avisos_del_negocio(c) == ["mp_conectado"]  # el de la primera conexión: no se anotó otra
    with sesion() as s:
        assert s.scalars(select(ConexionMP.resultado).order_by(ConexionMP.creado)).all() == ["conectada", "rechazada"]
    for secreto in c.mp.emitidos:
        assert secreto not in vuelta.texto

    # El link se sigue entregando y un pago a tiempo ahí confirma el turno, como siempre.
    assert reservas.ver_reserva(publica.reserva_id, TEL, ahora=mas(3)).link_pago == publica.link_pago
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(4)) == (200, "confirmada")
    assert en_base(publica.reserva_id).estado == "confirmada" and pagos_de(publica.reserva_id) == [("aprobado", pago)]

    # Con la seña paga el link sigue cobrando hasta que vence (un segundo pago ahí se anota como pago_doble): tampoco
    # se cambia de cuenta. Recién pasada la retención y el margen.
    assert volver_de_mercado_pago(c, OTRO_USUARIO, mas(5)).estado_http == 409 and negocio(c).mp_user_id == USUARIO
    conectar(c.mp, c.negocio, OTRO_USUARIO, ahora=mas(45))
    assert negocio(c).mp_user_id == OTRO_USUARIO


def test_no_se_conecta_otra_cuenta_mientras_el_link_de_una_sena_ya_paga_todavia_cobra(c):
    """Retenida a las 20:00 (el link cobra hasta las 20:13), paga a las 20:02 y queda confirmada. El link sigue abierto:
    un segundo pago ahí entra en la cuenta de siempre y se tiene que anotar como pago_doble, con su aviso. Si el
    negocio pasara a otra cuenta a las 20:03, ese pago no lo vería nadie."""
    publica = reservar(c)
    primero = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(primero, mas(2)) == (200, "confirmada")

    vuelta = volver_de_mercado_pago(c, OTRO_USUARIO, mas(3))

    assert vuelta.estado_http == 409 and "después de las 20:45 (hora de Argentina) del 13/12" in vuelta.texto
    assert negocio(c).mp_user_id == USUARIO
    segundo = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)  # el mismo link, a las 20:05
    assert avisar(segundo, mas(5)) == (200, "pago_doble")
    assert pagos_de(publica.reserva_id) == [("aprobado", primero), ("pago_doble", segundo)]
    assert avisos_al_negocio() == [("pago_doble", segundo)]


def test_un_link_que_quedo_en_pago_sin_turno_tambien_frena_el_cambio_de_cuenta(c):
    """La reserva se canceló y la persona pagó igual el link: queda pago_sin_turno. El link sigue abierto hasta las
    20:13 (otro pago ahí también hay que anotarlo), así que tampoco se cambia de cuenta."""
    publica = reservar(c)
    reservas.cancelar_por_el_negocio(publica.reserva_id, ahora=mas(1))
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(2)) == (200, "pago_sin_turno")

    assert volver_de_mercado_pago(c, OTRO_USUARIO, mas(3)).estado_http == 409
    assert negocio(c).mp_user_id == USUARIO


def sin_la_guardia(c, monkeypatch, antes_de_responder=None):
    """El Mercado Pago simulado sin la guardia de la regla 1 del fixture: en estos tests el negocio cambia de cuenta en
    el medio, y la guardia (que compara con el token guardado en ese momento) lo confundiría con un token ajeno. Acá
    se comprueba lo que importa: que toda preferencia se cree con un token de una cuenta del negocio.
    antes_de_responder(pedido) corre con la respuesta de Mercado Pago ya armada y todavía en viaje."""
    def atender(pedido: httpx.Request) -> httpx.Response:
        if pedido.method == "POST" and pedido.url.path == "/checkout/preferences":
            assert c.mp.tokens.get(c.mp.token_de(pedido)) in (USUARIO, OTRO_USUARIO)
        respuesta = c.mp.atender(pedido)
        if antes_de_responder is not None:
            antes_de_responder(pedido)
        return respuesta

    monkeypatch.setattr(mp_api, "transporte", httpx.MockTransport(atender))


def cuenta_del_link(c, publica) -> str | None:
    """En qué cuenta de Mercado Pago cobra el link que se entregó (None si no se entregó ninguno)."""
    if publica is None or not publica.link_pago:
        return None
    return c.mp.preferencias[publica.link_pago.rsplit("pref_id=", 1)[1]]["usuario"]


def test_no_se_conecta_otra_cuenta_mientras_se_crea_el_link_de_una_sena(c, monkeypatch):
    """Un pedido de reservar ya retuvo el horario y le está pidiendo la preferencia a Mercado Pago con el permiso de la
    cuenta de siempre: su Pago todavía no existe. Justo ahí el dueño vuelve del OAuth con OTRA cuenta. La retenida que
    está creando su link cuenta como una seña en curso: no se cambia de cuenta, y el link que se entrega cobra en la
    cuenta que sigue conectada."""
    vueltas = []

    def vuelve_el_duenio(pedido: httpx.Request) -> None:
        if pedido.method == "POST" and pedido.url.path == "/checkout/preferences" and not vueltas:
            vueltas.append(None)  # una sola vez (la vuelta también le habla a Mercado Pago)
            vueltas[0] = volver_de_mercado_pago(c, OTRO_USUARIO, mas(0))

    sin_la_guardia(c, monkeypatch, vuelve_el_duenio)
    publica = reservar(c)

    [vuelta] = vueltas
    assert (vuelta.estado_http, vuelta.titulo) == (409, "No se cambió la cuenta de Mercado Pago")
    assert "después de las 20:45 (hora de Argentina) del 13/12" in vuelta.texto
    assert negocio(c).mp_user_id == USUARIO and cuenta_del_link(c, publica) == USUARIO
    # La persona paga a tiempo en el link que le dieron: confirma, como siempre.
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(4)) == (200, "confirmada")
    assert en_base(publica.reserva_id).estado == "confirmada" and pagos_de(publica.reserva_id) == [("aprobado", pago)]


def test_una_reserva_que_se_solto_sin_link_no_frena_el_cambio_de_cuenta(c):
    """Mercado Pago no pudo crear el link: el horario se soltó y la reserva quedó cancelada, sin Pago y con su vence a
    15 minutos. Nunca se entregó ningún link, así que no hay ninguna seña en curso: la otra cuenta se conecta."""
    c.mp.fallas[("POST", "/checkout/preferences")] = 500
    with pytest.raises(ErrorDePago):
        reservar(c)
    del c.mp.fallas[("POST", "/checkout/preferences")]
    with sesion() as s:
        [suelta] = s.scalars(select(Reserva)).all()
    assert suelta.estado == "cancelada" and suelta.vence > mas(1) and pagos_de(suelta.id) == []

    vuelta = volver_de_mercado_pago(c, OTRO_USUARIO, mas(1))

    assert vuelta.estado_http == 200 and negocio(c).mp_user_id == OTRO_USUARIO


def test_si_la_cuenta_cambio_antes_de_retener_no_se_entrega_un_link_de_la_cuenta_anterior(c, monkeypatch):
    """El orden inverso: el pedido de reservar ya leyó el permiso de la cuenta de siempre, pero todavía no retuvo nada
    (no hay ninguna seña en curso que frene el cambio), y en ese instante se conecta OTRA cuenta. La preferencia sale
    en la cuenta anterior: ese link no se guarda ni se entrega, y el horario se suelta."""
    token_para_cobrar = pagos_mp.token_para_cobrar
    cambios = []

    def leer_el_permiso_y_cambiar_de_cuenta(negocio_id, **resto):
        token = token_para_cobrar(negocio_id, **resto)
        if not cambios:
            cambios.append(token.mp_user_id)
            conectar(c.mp, c.negocio, OTRO_USUARIO, ahora=mas(0))
        return token

    sin_la_guardia(c, monkeypatch)
    monkeypatch.setattr(pagos_mp, "token_para_cobrar", leer_el_permiso_y_cambiar_de_cuenta)

    with pytest.raises(ErrorDePago) as error:
        reservar(c)

    assert cambios == [USUARIO] and negocio(c).mp_user_id == OTRO_USUARIO
    assert "no se reservó el horario" in str(error.value)
    [(_pref_id, preferencia)] = c.mp.preferencias.items()
    assert preferencia["usuario"] == USUARIO  # se llegó a crear en la cuenta anterior, pero no la recibe nadie
    assert cuantas(reservas.Pago) == 0 and "09:00" in libres(c)
    with sesion() as s:
        assert s.scalars(select(reservas.Reserva.estado)).all() == ["cancelada"]
    # El mismo pedido otra vez: ahora sale con el permiso de la cuenta conectada.
    otra_vez = reservar(c, ahora=mas(1))
    assert otra_vez.estado == "retenida" and cuenta_del_link(c, otra_vez) == OTRO_USUARIO


def test_un_reintento_no_guarda_un_link_de_la_cuenta_anterior_y_la_reserva_sigue_retenida(c, monkeypatch):
    """Lo mismo, cuando la reserva ya existía (el mismo pedido repetido): no se suelta el horario, porque el primer
    pedido puede estar creando su link; solo no se entrega el de la cuenta anterior."""
    sin_la_guardia(c, monkeypatch)
    token = pagos_mp.token_para_cobrar(c.negocio, ahora=mas(0))
    conectar(c.mp, c.negocio, OTRO_USUARIO, ahora=mas(0))  # todavía no hay nada retenido: se conecta
    publica = reservas.retener(hid(c), "Ana Pérez", TEL, None, canal="claude", ahora=mas(0))  # retenida, sin link

    repetido = publica.model_copy(update={"ya_existia": True})
    with pytest.raises(ErrorDePago) as error:
        pagos_mp._con_link(repetido, token, mas(1))

    assert "La reserva sigue retenida" in str(error.value)
    assert en_base(publica.reserva_id).estado == "retenida" and cuantas(reservas.Pago) == 0


def test_reservar_y_cambiar_de_cuenta_a_la_vez_nunca_deja_un_link_de_una_cuenta_que_no_es_la_conectada(c, monkeypatch):
    """Con hilos de verdad (y, en Postgres, con los candados de verdad): en cada ronda una persona reserva con seña
    mientras el dueño vuelve del OAuth con la otra cuenta. Gane quien gane, el link que se entrega cobra en la cuenta
    que queda conectada, o no se entrega ninguno; y nadie se queda esperando al otro."""
    def demora(pedido: httpx.Request) -> None:
        if pedido.method == "POST" and pedido.url.path == "/checkout/preferences":
            time.sleep(0.05)  # la ida y vuelta a Mercado Pago: el rato en que el pedido no tiene nada tomado

    sin_la_guardia(c, monkeypatch, demora)
    cuentas = [USUARIO, OTRO_USUARIO]
    for ronda in range(4):
        momento = mas(60 * ronda)  # las señas de la ronda anterior ya no frenan nada
        otra = cuentas[(ronda + 1) % 2]
        largada, hecho = threading.Barrier(2), {}

        def reserva_la_persona():
            largada.wait()
            try:
                hecho["publica"] = pagos_mp.reservar(hid(c, f"{9 + ronda // 2}:{30 * (ronda % 2):02d}"), "Ana Pérez",
                                                     f"11 5555-01{ronda:02d}", canal="claude", ahora=momento)
            except (ErrorDePago, SinCobro, reservas.BaseOcupada) as error:
                hecho["publica"], hecho["error"] = None, error

        def vuelve_el_duenio():
            largada.wait()
            hecho["vuelta"] = volver_de_mercado_pago(c, otra, momento)

        hilos = [threading.Thread(target=reserva_la_persona), threading.Thread(target=vuelve_el_duenio)]
        for hilo in hilos:
            hilo.start()
        for hilo in hilos:
            hilo.join(timeout=30)
        assert not any(hilo.is_alive() for hilo in hilos), "alguien quedó esperando un candado"
        assert "publica" in hecho and "vuelta" in hecho, hecho

        conectada, entregado = negocio(c).mp_user_id, cuenta_del_link(c, hecho["publica"])
        assert entregado is None or entregado == conectada, (
            f"ronda {ronda}: la vuelta dio {hecho['vuelta'].estado_http} «{hecho['vuelta'].titulo}», el negocio quedó "
            f"en la cuenta {conectada} y se entregó un link que cobra en la {entregado}")
        with sesion() as s:  # ni entregado ni guardado: ningún link de la ronda es de otra cuenta que la conectada
            guardados = s.scalars(select(reservas.Pago.mp_preference_id).join(
                reservas.Reserva, reservas.Reserva.id == reservas.Pago.reserva_id).where(
                reservas.Reserva.creado == momento)).all()
        assert all(c.mp.preferencias[pref]["usuario"] == conectada for pref in guardados), (ronda, guardados)
        if hecho["vuelta"].estado_http != 200:
            conectar(c.mp, c.negocio, otra, ahora=momento + timedelta(minutes=50))  # para que la ronda que sigue alterne


def test_pasada_la_retencion_y_el_margen_se_puede_conectar_otra_cuenta(c):
    publica = reservar(c)  # nadie paga: vence a las 20:15; su aviso podría llegar hasta las 20:45
    reservas.vencer_retenidas(ahora=mas(16))
    assert en_base(publica.reserva_id).estado == "vencida"

    vuelta = volver_de_mercado_pago(c, OTRO_USUARIO, mas(44))  # 20:44: vencida, pero todavía dentro del margen
    assert vuelta.estado_http == 409 and "después de las 20:45 (hora de Argentina) del 13/12" in vuelta.texto
    assert negocio(c).mp_user_id == USUARIO

    conectar(c.mp, c.negocio, OTRO_USUARIO, ahora=mas(45))  # 20:45: ya pasó
    assert negocio(c).mp_user_id == OTRO_USUARIO
    assert avisos_del_negocio(c) == ["mp_conectado", "mp_conectado"]
    nueva = reservar(c, hora="10:00", telefono="11 5555-0002", nombre="Otra Persona", ahora=mas(46))
    assert c.mp.preferencias[nueva.link_pago.rsplit("pref_id=", 1)[1]]["usuario"] == OTRO_USUARIO


def test_reconectar_la_misma_cuenta_con_senas_esperando_el_pago_anda_como_siempre(c):
    publica = reservar(c)
    viejo = token_del_negocio(c.negocio)

    conectar(c.mp, c.negocio, USUARIO, ahora=mas(2))

    assert negocio(c).mp_user_id == USUARIO and token_del_negocio(c.negocio) != viejo
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(4)) == (200, "confirmada")


def test_desconectar_no_sirve_para_cambiar_de_cuenta_con_senas_esperando_el_pago(c):
    """Desconectar borra los tokens pero no el link que ya se entregó: si después se conectara otra cuenta, un pago en
    ese link tampoco se podría consultar. La misma cuenta sí se puede volver a conectar."""
    reservar(c)
    pagos_mp.desconectar(c.negocio)

    vuelta = volver_de_mercado_pago(c, OTRO_USUARIO, mas(2))
    assert vuelta.estado_http == 409 and not catalogo.mp_conectado(negocio(c))

    conectar(c.mp, c.negocio, USUARIO, ahora=mas(3))
    assert negocio(c).mp_user_id == USUARIO


# --- Desconectar con señas esperando el pago ---


SIN_CONECTAR = "No toma señas: el negocio todavía no conectó su Mercado Pago."


def test_desconectar_con_senas_en_curso_dice_cuantos_links_quedan_abiertos_y_hasta_cuando(c):
    """Desconectar no se frena (el panel tiene que poder cortar un permiso comprometido), pero los links que ya se
    entregaron siguen cobrando en la cuenta del negocio hasta su hora límite, y sin permiso esos pagos no se ven:
    la respuesta lo dice."""
    paga = reservar(c)  # 20:00: su link cobra hasta las 20:13
    assert avisar(c.mp.nuevo_pago(cobrador=USUARIO, referencia=paga.reserva_id), mas(2)) == (200, "confirmada")
    reservar(c, hora="10:00", telefono="11 5555-0002", nombre="Otra Persona", ahora=mas(5))  # hasta las 20:18

    estado = pagos_mp.desconectar(c.negocio, ahora=mas(6))

    assert (estado.conectado, estado.toma_senas, estado.mp_user_id) == (False, False, USUARIO)
    # La seña ya paga también cuenta: su link sigue abierto y un segundo pago ahí tampoco se vería.
    assert estado.aviso == (
        SIN_CONECTAR + " Ojo: quedaron 2 señas con el link de pago abierto, la última hasta las 20:18 (hora de "
        "Argentina) del 13/12. Si alguien paga, la plata entra en la cuenta de Mercado Pago del negocio y Aparecé no "
        "la va a ver (el turno no se confirma y al negocio no le llega ningún aviso), salvo que se vuelva a conectar "
        "la misma cuenta: dentro de los 3 días si esa seña todavía no estaba paga, o dentro de la hora si ya lo "
        "estaba.")
    for secreto in c.mp.emitidos:
        assert secreto not in estado.aviso
    # Es lo que quedó al desconectar: el estado de después no lo repite.
    assert pagos_mp.estado_de_cobro(c.negocio).aviso == SIN_CONECTAR


def test_desconectar_con_una_sola_sena_en_curso_lo_dice_en_singular(c):
    reservar(c)

    estado = pagos_mp.desconectar(c.negocio, ahora=mas(1))

    assert estado.aviso.startswith(SIN_CONECTAR + " Ojo: quedó 1 seña con el link de pago abierto hasta las 20:13 "
                                   "(hora de Argentina) del 13/12. Si alguien paga, la plata entra en la cuenta")


def test_desconectar_sin_links_que_puedan_cobrar_no_agrega_nada(c):
    reservar(c)  # su link deja de cobrar a las 20:13
    control = pagos_mp.reservar(hid(c, "10:00", c.control), "Otra Persona", "11 5555-0002", canal="claude", ahora=AHORA)
    assert control.estado == "confirmada"  # sin seña: no tiene link

    assert pagos_mp.desconectar(c.negocio, ahora=mas(13)).aviso == SIN_CONECTAR


def test_desconectar_por_la_api_avisa_de_los_links_abiertos(c, cliente):
    reservar(c)

    respuesta = cliente.delete(f"/api/reservas/admin/negocios/{c.negocio}/mercadopago",
                               headers={"X-Clave": CONFIG["ADMIN_CLAVE"]})

    assert respuesta.status_code == 200 and respuesta.json()["conectado"] is False
    assert "quedó 1 seña con el link de pago abierto hasta las 20:13" in respuesta.json()["aviso"]


@pytest.mark.parametrize("llega_el_aviso", [True, False], ids=["con_aviso", "sin_aviso"])
def test_lo_que_dice_el_aviso_de_desconectar_es_cierto(c, llega_el_aviso):
    """Pagan un link que quedó abierto: sin permiso no se ve (el aviso queda «sin_token»). Si se vuelve a conectar la
    misma cuenta dentro de los 3 días, se ve y se le avisa al negocio: el aviso de Mercado Pago se procesa de nuevo
    (ronda 3) o, si no llegó, lo encuentra la búsqueda periódica."""
    publica = reservar(c)
    assert "dentro de los 3 días" in pagos_mp.desconectar(c.negocio, ahora=mas(1)).aviso
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    if llega_el_aviso:
        assert avisar(pago, mas(4)) == (200, "sin_token")
    reservas.vencer_retenidas(ahora=mas(16))
    assert pagos_mp.tarea_periodica(ahora=mas(20))["conciliados"] == 0 and avisos_al_negocio() == []

    dos_dias = 2 * 24 * 60
    conectar(c.mp, c.negocio, USUARIO, ahora=mas(dos_dias))
    hecho = pagos_mp.tarea_periodica(ahora=mas(dos_dias + 5))
    assert (hecho["avisos"], hecho["conciliados"]) == ((1, 0) if llega_el_aviso else (0, 1))

    # El turno (lunes 9:00) ya pasó: queda como pago sin turno y el negocio se entera de que tiene esa plata.
    assert pagos_de(publica.reserva_id) == [("pago_sin_turno", pago)]
    assert avisos_al_negocio() == [("pago_sin_turno", pago)]


# --- Ronda 3: avisos que llegaron sin permiso ---


def _confirmada_con_su_sena(c) -> tuple[str, str]:
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(2)) == (200, "confirmada")
    return publica.reserva_id, pago


def _resultados_de(pago: str) -> list[tuple[str | None, bool]]:
    with sesion() as s:
        return [(e.resultado, e.procesado is not None) for e in s.scalars(
            select(EventoMP).where(EventoMP.recurso_mp_id == pago).order_by(EventoMP.recibido))]


@pytest.mark.parametrize("estado", ["refunded", "charged_back"])
def test_la_devolucion_que_llego_desconectado_se_anota_al_volver_a_conectar_la_misma_cuenta(c, estado):
    """El panel corta el permiso y lo vuelve a dar un rato después. En el medio, Mercado Pago avisa que la seña se
    devolvió (o hubo un contracargo): sin permiso no se puede consultar el pago y el aviso se cierra «sin_token».
    La búsqueda periódica solo busca pagos aprobados que no están anotados, así que nadie lo veía: la reserva seguía
    diciendo «la seña está paga». Al volver a conectar la misma cuenta, esos avisos se procesan de nuevo."""
    reserva_id, pago = _confirmada_con_su_sena(c)
    pagos_mp.desconectar(c.negocio, ahora=mas(20))
    c.mp.pagos[pago]["status"] = estado
    assert avisar(pago, mas(21), accion="payment.updated") == (200, "sin_token")
    pagos_mp.tarea_periodica(ahora=mas(23))
    assert pagos_de(reserva_id) == [("aprobado", pago)]

    conectar(c.mp, c.negocio, USUARIO, ahora=mas(25))
    pagos_mp.tarea_periodica(ahora=mas(27))

    assert pagos_de(reserva_id) == [("devuelto", pago)]
    assert reservas.ver_reserva(reserva_id, TEL, ahora=mas(28)).sena_pagada is False
    assert avisos_al_negocio() == [("sena_devuelta", pago)]
    assert _resultados_de(pago)[-1] == ("devuelto", True)


def test_volver_a_conectar_no_reabre_los_avisos_viejos_ni_los_de_otra_cuenta(c):
    """Solo se reabren los avisos «sin_token» de esa misma cuenta y de los últimos DIAS_PARA_REINTENTAR días: los
    demás quedan como estaban."""
    reserva_id, pago = _confirmada_con_su_sena(c)
    pagos_mp.desconectar(c.negocio, ahora=mas(20))
    c.mp.pagos[pago]["status"] = "refunded"
    assert avisar(pago, mas(21), accion="payment.updated") == (200, "sin_token")
    assert avisar(pago, mas(22), accion="payment.updated", user_id="999999") == (200, "negocio_desconocido")

    cuatro_dias = 4 * 24 * 60
    conectar(c.mp, c.negocio, USUARIO, ahora=mas(cuatro_dias))
    pagos_mp.tarea_periodica(ahora=mas(cuatro_dias + 2))

    assert pagos_de(reserva_id) == [("aprobado", pago)]
    assert _resultados_de(pago)[1:] == [("sin_token", True), ("negocio_desconocido", True)]
