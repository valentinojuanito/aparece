"""Puntos B, E y G del día 3: la seña se cobra con el Mercado Pago DEL NEGOCIO.

Reservar un servicio con seña devuelve el link de pago de una preferencia creada con el token del negocio; si el negocio
no toma señas, no se retiene nada y el error lo dice. Mercado Pago está simulado (mp_falso.py).

Regla 1 (punto G): todos los tests de este archivo corren con una guardia en el Mercado Pago simulado que hace fallar el
test si alguna preferencia se crea con un token que no sea el del negocio dueño de la reserva (por ejemplo, el de
cobros de Aparecé, que Mercado Pago aceptaría porque es de una cuenta real).
"""

import json
import logging
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import catalogo, cifrado, disponibilidad, mp_api, pagos_mp, reservas, semilla
from app.reservas.disponibilidad import armar_horario_id, horarios_libres
from app.reservas.modelos import Aviso, Bloque, Negocio, Pago, Reserva, Servicio
from app.reservas.mp_api import CredencialDeAparece, TokenDelNegocio
from app.reservas.pagos_mp import ErrorDePago, SinCobro

from . import ayudas as A
from .ayudas import AHORA, LUNES, MIERCOLES, bsas
from .mp_falso import AVISOS_URL, CONFIG, MercadoPagoFalso, conectar
from .test_mcp_reservas import llamar

USUARIO = "123456789"
OTRO_USUARIO = "987654321"
CUENTA_DE_APARECE = "11111111"
TOKEN_DE_COBROS = "APP_USR-token-de-cobros-de-aparece-0001"
TEL = "11 5555-0001"


def _no_es_del_negocio(pedido: httpx.Request) -> str | None:
    """¿La preferencia se pide con el token del negocio dueño de la reserva? Si no, qué está mal."""
    usado = MercadoPagoFalso.token_de(pedido)
    referencia = json.loads(pedido.content).get("external_reference")
    with sesion() as s:
        reserva = s.get(Reserva, referencia) if isinstance(referencia, str) else None
        negocio = s.get(Negocio, reserva.negocio_id) if reserva else None
    if negocio is None or not negocio.mp_access_token_cifrado:
        return "preferencia de seña sin un negocio conectado dueño de la reserva"
    if usado != cifrado.descifrar(negocio.mp_access_token_cifrado):
        return "preferencia de seña creada con un token que no es el del negocio dueño de la reserva"
    return None


@pytest.fixture()
def c(mp, monkeypatch):
    """Un consultorio con Mercado Pago conectado: la Dra. Ana atiende los lunes de 9 a 12; «Consulta» pide $5.000 de
    seña y «Control» no pide. El reloj, quieto el domingo 13/12/2026 a las 20:00. Con la guardia de la regla 1."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    # El token de cobros de Aparecé: Mercado Pago lo aceptaría (es de una cuenta real). Si el código lo usara para una
    # seña, la preferencia se crearía en la cuenta de Aparecé: la guardia lo frena y el test falla.
    monkeypatch.setenv("MP_ACCESS_TOKEN", TOKEN_DE_COBROS)
    mp.tokens[TOKEN_DE_COBROS] = CUENTA_DE_APARECE
    violaciones = []

    def con_guardia(pedido):
        if pedido.method == "POST" and pedido.url.path == "/checkout/preferences":
            problema = _no_es_del_negocio(pedido)
            if problema:
                violaciones.append(problema)
                raise AssertionError(problema)
        return mp.atender(pedido)

    monkeypatch.setattr(mp_api, "transporte", httpx.MockTransport(con_guardia))
    with sesion() as s:
        neg = A.negocio(s, "Consultorio Sonrisas")
        ana = A.recurso(s, neg, "Dra. Ana")
        consulta = A.servicio(s, neg, "Consulta", 30, sena=5000, precio=20000)
        control = A.servicio(s, neg, "Control", 30, precio=10000)
        s.commit()
    conectar(mp, neg.id, USUARIO, ahora=AHORA)
    datos = SimpleNamespace(mp=mp, negocio=neg.id, ana=ana.id, consulta=consulta.id, control=control.id,
                            violaciones=violaciones)
    yield datos
    assert violaciones == [], violaciones


def hid(c, hora="9:00", servicio=None, recurso=None, dia=LUNES):
    return armar_horario_id(servicio or c.consulta, recurso or c.ana, bsas(dia, hora))


def reservar(c, hora="9:00", telefono=TEL, nombre="Ana Pérez", servicio=None, ahora=AHORA):
    return pagos_mp.reservar(hid(c, hora, servicio), nombre, telefono, canal="claude", ahora=ahora)


def token_del_negocio(negocio_id) -> str:
    with sesion() as s:
        return cifrado.descifrar(s.get(Negocio, negocio_id).mp_access_token_cifrado)


def preferencias(c) -> list[httpx.Request]:
    return c.mp.pedidos_a("POST", "/checkout/preferences")


def cuantas(modelo) -> int:
    with sesion() as s:
        return s.scalar(select(func.count()).select_from(modelo))


def libres(c, servicio=None) -> list[str]:
    with sesion() as s:
        sv = s.get(Servicio, servicio or c.consulta)
        return A.horas(horarios_libres(s, sv, LUNES, LUNES, ahora=AHORA))


def en_base(reserva_id) -> Reserva:
    with sesion() as s:
        return s.get(Reserva, reserva_id)


# --- B: la preferencia ---


def test_reservar_con_sena_devuelve_el_link_de_la_cuenta_del_negocio(c):
    publica = reservar(c)

    [pedido] = preferencias(c)
    [(pref_id, preferencia)] = c.mp.preferencias.items()
    assert preferencia["usuario"] == USUARIO  # creada en la cuenta del negocio: la plata va a su cuenta
    assert MercadoPagoFalso.token_de(pedido) == token_del_negocio(c.negocio)
    assert MercadoPagoFalso.cuerpo(pedido) == {
        "items": [{"id": c.consulta, "title": "Seña: Consulta en Consultorio Sonrisas", "quantity": 1,
                   "unit_price": 5000, "currency_id": "ARS"}],
        "external_reference": publica.reserva_id,
        "marketplace_fee": 0,
        "notification_url": AVISOS_URL,
        "expires": True,
        "expiration_date_from": "2026-12-13T19:55:00.000-03:00",
        # El link deja de cobrar 2 minutos antes de que venza la retención (20:15): así un pago que entra al final
        # tiene tiempo de confirmarse antes de que el horario se libere.
        "expiration_date_to": "2026-12-13T20:13:00.000-03:00",
        "binary_mode": True,
        "payment_methods": {"excluded_payment_types": [{"id": "ticket"}]},
    }
    assert "Ana" not in pedido.content.decode() and "5555" not in pedido.content.decode()  # nada de la persona

    assert publica.estado == "retenida" and publica.falta_pagar_sena is True and publica.sena_pagada is False
    assert publica.link_pago == f"https://www.mercadopago.com.ar/checkout/v1/redirect?pref_id={pref_id}"
    assert publica.vence.isoformat() == "2026-12-13T20:15:00-03:00"
    assert publica.pago_hasta.isoformat() == "2026-12-13T20:13:00-03:00"
    assert publica.proximo_paso.startswith(
        "Para confirmar el turno hay que pagar la seña de $5.000 con el link de Mercado Pago (link_pago), que cobra en "
        "la cuenta del negocio. El turno queda retenido 15 minutos, hasta las 20:15 (hora de Argentina) del 13/12. El "
        "link cobra hasta las 20:13; si no se paga a tiempo, el horario se libera.")
    with sesion() as s:
        [pago] = s.scalars(select(Pago)).all()
    assert (pago.estado, pago.monto, pago.mp_preference_id, pago.link_pago, pago.mp_payment_id) == (
        "pendiente", 5000, pref_id, publica.link_pago, None)
    assert "09:00" not in libres(c)


def test_la_misma_reserva_pedida_dos_veces_devuelve_el_mismo_link(c):
    primera = reservar(c)
    segunda = reservar(c, ahora=AHORA + timedelta(minutes=3))
    assert segunda.reserva_id == primera.reserva_id and segunda.ya_existia is True
    assert segunda.link_pago == primera.link_pago and segunda.pago_hasta == primera.pago_hasta
    assert len(preferencias(c)) == 1 and cuantas(Pago) == 1


def test_otra_persona_no_recibe_el_link_de_una_reserva_ajena(c):
    reservar(c)
    with pytest.raises(reservas.HorarioOcupado):
        reservar(c, telefono="11 5555-0002", nombre="Otra Persona")
    assert len(preferencias(c)) == 1


def test_servicio_sin_sena_no_crea_preferencia(c):
    publica = reservar(c, servicio=c.control)
    assert publica.estado == "confirmada" and publica.link_pago is None and publica.sena_pagada is False
    assert publica.proximo_paso.startswith("Turno confirmado.")
    assert c.mp.pedidos == [] or all(p.url.path == "/oauth/token" for p in c.mp.pedidos)


def test_hasta_pago_hasta_el_link_se_sigue_entregando(c):
    """A los 12 minutos el link todavía cobra (hasta las 20:13): se entrega."""
    publica = reservar(c)
    visto = reservas.ver_reserva(publica.reserva_id, TEL, ahora=AHORA + timedelta(minutes=12))
    assert visto.estado == "retenida" and visto.link_pago == publica.link_pago
    assert visto.pago_hasta == AHORA + timedelta(minutes=13)
    assert "hay que pagar la seña" in visto.proximo_paso


def test_pasado_pago_hasta_no_se_entrega_un_link_que_ya_no_cobra(c):
    """Entre pago_hasta (20:13) y vence (20:15) la reserva sigue retenida, pero Mercado Pago ya no cobra ese link: ni
    se entrega ni se manda a pagarlo."""
    publica = reservar(c)
    [pedido] = preferencias(c)
    assert MercadoPagoFalso.cuerpo(pedido)["expiration_date_to"] == "2026-12-13T20:13:00.000-03:00"
    momento = AHORA + timedelta(minutes=14)

    visto = reservas.ver_reserva(publica.reserva_id, TEL, ahora=momento)

    assert visto.estado == "retenida" and visto.vence == AHORA + timedelta(minutes=15)
    assert visto.link_pago is None and visto.pago_hasta is None and visto.sin_cobro is False
    assert visto.proximo_paso == (
        "El link de la seña ya no cobra (cobraba hasta las 20:13), así que esta reserva ya no se puede confirmar. Se "
        "libera sola a las 20:15: después de esa hora podés reservar de nuevo. Si ya pagaste, la confirmación puede "
        "tardar un par de minutos.")
    # Justo a la hora límite ya no se entrega (la preferencia vence a esa hora).
    assert reservas.ver_reserva(publica.reserva_id, TEL, ahora=AHORA + timedelta(minutes=13)).link_pago is None


def test_pasado_pago_hasta_reservar_de_nuevo_tampoco_entrega_el_link_vencido(c):
    publica = reservar(c)

    otra_vez = reservar(c, ahora=AHORA + timedelta(minutes=14))  # el mismo pedido repetido: la misma reserva

    assert otra_vez.reserva_id == publica.reserva_id and otra_vez.estado == "retenida" and otra_vez.ya_existia
    assert len(preferencias(c)) == 1  # no se creó otra preferencia
    assert otra_vez.link_pago is None and otra_vez.pago_hasta is None
    assert "El link de la seña ya no cobra" in otra_vez.proximo_paso
    assert "hay que pagar la seña" not in otra_vez.proximo_paso


# --- B: negocio sin Mercado Pago ---


def test_sin_mercado_pago_no_se_retiene_el_horario_y_el_error_lo_dice(c):
    pagos_mp.desconectar(c.negocio)

    with pytest.raises(SinCobro) as error:
        reservar(c)

    assert str(error.value) == ("Este negocio todavía no toma reservas con seña: no tiene Mercado Pago conectado, así "
                                "que no se reservó nada. Los servicios sin seña se pueden reservar igual.")
    assert cuantas(Reserva) == 0 and cuantas(Bloque) == 0 and preferencias(c) == []
    assert "09:00" in libres(c)

    servicios = catalogo.ver_servicios(c.negocio)
    assert servicios.toma_senas is False
    puede = {sv.nombre: sv.se_puede_reservar for sv in servicios.servicios}
    assert puede == {"Consulta": False, "Control": True}
    assert catalogo.SIN_SENAS in servicios.avisos
    # Lo que no pide seña se reserva igual.
    assert reservar(c, servicio=c.control).estado == "confirmada"


def test_negocio_que_nunca_conecto(c):
    with sesion() as s:
        otro = A.negocio(s, "Estética Luna")
        rec = A.recurso(s, otro, "Lola")
        sv = A.servicio(s, otro, "Limpieza facial", 30, sena=3000)
        s.commit()
    with pytest.raises(SinCobro):
        pagos_mp.reservar(hid(c, servicio=sv.id, recurso=rec.id), "Ana Pérez", TEL, canal="web", ahora=AHORA)
    assert cuantas(Reserva) == 0 and catalogo.ver_servicios(otro.id).toma_senas is False


@pytest.mark.parametrize("variable", ["MP_RESERVAS_WEBHOOK_SECRET", "MP_RESERVAS_CLIENT_SECRET", "RESERVAS_CLAVE_CIFRADO"])
def test_conectado_pero_sin_configurar_no_toma_senas(c, monkeypatch, caplog, variable):
    monkeypatch.delenv(variable)
    with pytest.raises(SinCobro):
        reservar(c)
    assert cuantas(Reserva) == 0 and catalogo.ver_servicios(c.negocio).toma_senas is False
    assert variable in caplog.text  # en el log, el nombre de lo que falta (nunca su valor)


def test_token_vencido_y_renovacion_fallida_no_retiene(c):
    with sesion() as s:
        s.get(Negocio, c.negocio).mp_token_vence = AHORA - timedelta(days=1)
        s.commit()
    c.mp.fallas[("POST", "/oauth/token")] = (400, "invalid_grant")

    with pytest.raises(SinCobro):
        reservar(c)

    assert cuantas(Reserva) == 0 and preferencias(c) == []
    assert catalogo.ver_servicios(c.negocio).toma_senas is False  # quedó «sin cobro», sin romper
    with sesion() as s:
        assert s.scalars(select(Aviso.tipo).order_by(Aviso.creado)).all() == ["mp_conectado", "mp_sin_cobro"]


def test_token_vencido_y_mercado_pago_caido_no_retiene_pero_no_desconecta(c):
    with sesion() as s:
        s.get(Negocio, c.negocio).mp_token_vence = AHORA - timedelta(days=1)
        s.commit()
    c.mp.fallas[("POST", "/oauth/token")] = 503
    with pytest.raises(SinCobro):
        reservar(c)
    assert cuantas(Reserva) == 0 and catalogo.mp_conectado(negocio_guardado(c))
    # Mientras no se pueda renovar, no se ofrece la seña (reservar fallaría) y el panel dice por qué.
    assert catalogo.ver_servicios(c.negocio).toma_senas is False
    estado = pagos_mp.estado_de_cobro(c.negocio)
    assert estado.conectado is True and estado.toma_senas is False and "venció y no se pudo renovar" in estado.aviso
    # Cuando Mercado Pago vuelve, reservar renueva y cobra.
    del c.mp.fallas[("POST", "/oauth/token")]
    assert reservar(c).link_pago and catalogo.ver_servicios(c.negocio).toma_senas is True


def negocio_guardado(c) -> Negocio:
    with sesion() as s:
        return s.get(Negocio, c.negocio)


def test_token_por_vencer_se_renueva_antes_de_cobrar(c):
    viejo = token_del_negocio(c.negocio)
    with sesion() as s:
        s.get(Negocio, c.negocio).mp_token_vence = AHORA + timedelta(days=10)
        s.commit()
    reservar(c)
    rutas = [p.url.path for p in c.mp.pedidos]
    assert rutas[-2:] == ["/oauth/token", "/checkout/preferences"]
    nuevo = token_del_negocio(c.negocio)
    assert nuevo != viejo and MercadoPagoFalso.token_de(preferencias(c)[0]) == nuevo


# --- B: Mercado Pago no da el link ---


@pytest.mark.parametrize("falla", [500, 429, "red", (400, "invalid_items")])
def test_si_mercado_pago_no_crea_el_link_se_suelta_el_horario(c, falla):
    c.mp.fallas[("POST", "/checkout/preferences")] = falla

    with pytest.raises(ErrorDePago) as error:
        reservar(c)

    assert str(error.value) == ("No pudimos generar el link de pago de Mercado Pago, así que no se reservó el horario. "
                                "Probá de nuevo en unos minutos.")
    [reserva] = reservas_guardadas()
    assert reserva.estado == "cancelada" and cuantas(Bloque) == 0 and cuantas(Pago) == 0
    assert "09:00" in libres(c)

    del c.mp.fallas[("POST", "/checkout/preferences")]
    otra = reservar(c)
    assert otra.estado == "retenida" and otra.link_pago and otra.reserva_id != reserva.id


def reservas_guardadas() -> list[Reserva]:
    with sesion() as s:
        return s.scalars(select(Reserva).order_by(Reserva.creado)).all()


def test_si_falla_el_reintento_la_reserva_sigue_retenida(c):
    """El mismo pedido repetido mientras el primero espera su link: no suelta el horario (el primero puede estar
    guardando su link en ese momento); la reserva vence sola si nadie lo consigue."""
    primera = reservas.retener(hid(c), "Ana Pérez", TEL, canal="claude", ahora=AHORA)  # retenida sin link todavía
    c.mp.fallas[("POST", "/checkout/preferences")] = 500
    with pytest.raises(ErrorDePago) as error:
        reservar(c)
    assert "La reserva sigue retenida hasta que vence" in str(error.value)
    assert en_base(primera.reserva_id).estado == "retenida"


def test_preferencia_que_vuelve_con_otro_cobrador_no_se_entrega(c, caplog):
    c.mp.cobrador_de_la_preferencia = "555"
    with pytest.raises(ErrorDePago):
        reservar(c)
    assert reservas_guardadas()[0].estado == "cancelada" and cuantas(Pago) == 0
    assert "volvió con otro cobrador" in caplog.text


@pytest.mark.parametrize("respuesta", [
    {"id": "123-abc", "init_point": "https://otro-sitio.example/pagar", "collector_id": int(USUARIO)},
    {"id": "123-abc", "init_point": "http://www.mercadopago.com.ar/checkout", "collector_id": int(USUARIO)},
    {"id": "123 abc", "init_point": "https://www.mercadopago.com.ar/checkout", "collector_id": int(USUARIO)},
    {"init_point": "https://www.mercadopago.com.ar/checkout", "collector_id": int(USUARIO)},
])
def test_link_que_no_es_de_mercado_pago_no_se_entrega(c, monkeypatch, respuesta):
    monkeypatch.setattr(mp_api, "crear_preferencia", lambda token, cuerpo: respuesta)
    with pytest.raises(ErrorDePago):
        reservar(c)
    assert cuantas(Pago) == 0


def test_cobrador_como_texto_o_numero(c, monkeypatch):
    original = mp_api.crear_preferencia

    def con_texto(token, cuerpo):
        respuesta = original(token, cuerpo)
        return respuesta | {"collector_id": str(respuesta["collector_id"])}

    monkeypatch.setattr(mp_api, "crear_preferencia", con_texto)
    assert reservar(c).link_pago


def test_si_mercado_pago_rechaza_el_token_se_renueva_y_se_reintenta(c):
    viejo = token_del_negocio(c.negocio)
    del c.mp.tokens[viejo]  # Mercado Pago ya no lo acepta (401)

    publica = reservar(c)

    assert publica.link_pago
    primero, segundo = preferencias(c)
    nuevo = token_del_negocio(c.negocio)
    assert MercadoPagoFalso.token_de(primero) == viejo and MercadoPagoFalso.token_de(segundo) == nuevo != viejo


def test_si_el_permiso_ya_no_existe_queda_sin_cobro_y_suelta_el_horario(c):
    c.mp.tokens.clear()
    c.mp._refresh.clear()  # el dueño quitó el permiso en Mercado Pago

    with pytest.raises(SinCobro):
        reservar(c)

    assert reservas_guardadas()[0].estado == "cancelada" and "09:00" in libres(c)
    assert catalogo.ver_servicios(c.negocio).toma_senas is False


def test_si_mercado_pago_no_acepta_marketplace_fee_0_se_crea_sin_el_campo(c, monkeypatch):
    original = mp_api.crear_preferencia

    def exigente(token, cuerpo):
        if "marketplace_fee" in cuerpo:
            raise mp_api.ErrorMercadoPago(400, "invalid_marketplace_fee")
        return original(token, cuerpo)

    monkeypatch.setattr(mp_api, "crear_preferencia", exigente)
    publica = reservar(c)
    [pedido] = preferencias(c)
    assert publica.link_pago and "marketplace_fee" not in MercadoPagoFalso.cuerpo(pedido)
    assert "marketplace" not in MercadoPagoFalso.cuerpo(pedido)  # tampoco se inventa un marketplace


def con_comision(monkeypatch, comision, *, rechaza_el_campo: bool = False) -> None:
    """Mercado Pago devuelve la preferencia con ese marketplace_fee (lo que se queda la aplicación de cada pago)."""
    original = mp_api.crear_preferencia

    def crear(token, cuerpo):
        if rechaza_el_campo and "marketplace_fee" in cuerpo:
            raise mp_api.ErrorMercadoPago(400, "invalid_marketplace_fee")
        return original(token, cuerpo) | {"marketplace_fee": comision}

    monkeypatch.setattr(mp_api, "crear_preferencia", crear)


@pytest.mark.parametrize("comision", [None, 0, 0.0, "0", "0.00"])
def test_una_preferencia_que_vuelve_sin_comision_se_entrega(c, monkeypatch, comision):
    con_comision(monkeypatch, comision)
    assert reservar(c).link_pago


@pytest.mark.parametrize("comision", [500, 0.01, "500", "algo", True, [0]])
@pytest.mark.parametrize("rechaza_el_campo", [False, True])
def test_una_preferencia_que_vuelve_con_comision_no_se_entrega(c, monkeypatch, caplog, comision, rechaza_el_campo):
    """Regla 1: Aparecé no se queda con nada. Si la preferencia vuelve con una comisión para la aplicación (se mandó 0
    y volvió otra cosa, o Mercado Pago rechazó el campo, se creó sin él y el valor por defecto no era 0), ese link le
    sacaría plata al negocio: no se entrega y se suelta el horario, como cuando vuelve con otro cobrador."""
    con_comision(monkeypatch, comision, rechaza_el_campo=rechaza_el_campo)

    with caplog.at_level(logging.WARNING):
        with pytest.raises(ErrorDePago, match="no se reservó el horario"):
            reservar(c)

    [pedido] = preferencias(c)
    assert ("marketplace_fee" in MercadoPagoFalso.cuerpo(pedido)) is not rechaza_el_campo  # el reintento, como siempre
    assert reservas_guardadas()[0].estado == "cancelada" and "09:00" in libres(c) and cuantas(Pago) == 0
    errores = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errores) == 1 and "comisión" in errores[0] and c.negocio in errores[0]
    assert token_del_negocio(c.negocio) not in caplog.text


def test_otro_400_no_se_reintenta_sin_el_campo(c, monkeypatch):
    llamadas = []

    def rechaza(token, cuerpo):
        llamadas.append(cuerpo)
        raise mp_api.ErrorMercadoPago(400, "invalid_expiration_date_to")

    monkeypatch.setattr(mp_api, "crear_preferencia", rechaza)
    with pytest.raises(ErrorDePago):
        reservar(c)
    assert len(llamadas) == 1


# --- El demo ---


def test_el_demo_no_cobra_salvo_que_se_pida(c, monkeypatch):
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    demo = armar_horario_id("demo-consulta", "demo-dra-ana", bsas(MIERCOLES, "9:00"))
    antes = len(c.mp.pedidos)

    publica = pagos_mp.reservar(demo, "Ana Pérez", TEL, canal="claude", ahora=AHORA)
    assert publica.estado == "retenida" and publica.link_pago is None and len(c.mp.pedidos) == antes
    assert "en este negocio de demostración no se cobra" in publica.proximo_paso

    monkeypatch.setenv("RESERVAS_DEMO_COBRA", "1")
    conectar(c.mp, semilla.NEGOCIO_ID, "777", ahora=AHORA)
    cobrada = pagos_mp.reservar(armar_horario_id("demo-consulta", "demo-dra-ana", bsas(MIERCOLES, "9:30")),
                                "Ana Pérez", "11 5555-0003", canal="claude", ahora=AHORA)
    assert cobrada.link_pago and c.mp.preferencias[cobrada.link_pago.rsplit("=", 1)[1]]["usuario"] == "777"


def test_la_estetica_demo_simula_la_sena_aunque_el_consultorio_demo_cobre(c, monkeypatch):
    """Día 7: RESERVAS_DEMO_COBRA es para el Consultorio Demo. La Estética Demo simula siempre, aunque alguien le
    conecte un Mercado Pago: así el video de la seña paga sale del consultorio y la estética nunca cobra."""
    monkeypatch.setenv("RESERVAS_DEMO_COBRA", "1")
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()
    conectar(c.mp, semilla.NEGOCIO_ID, "777", ahora=AHORA)
    conectar(c.mp, semilla.ESTETICA_ID, "888", ahora=AHORA)  # ni así
    antes = len(preferencias(c))

    sabado = MIERCOLES + timedelta(days=3)
    publica = pagos_mp.reservar(armar_horario_id("estetica-depilacion", "estetica-sofia", bsas(sabado, "10:00")),
                                "Ana Pérez", TEL, canal="claude", ahora=AHORA)

    assert publica.estado == "retenida" and publica.link_pago is None and len(preferencias(c)) == antes
    assert "en este negocio de demostración no se cobra" in publica.proximo_paso
    estetica = catalogo.ver_servicios(semilla.ESTETICA_ID)
    assert estetica.toma_senas is True and estetica.sena_simulada is True  # simulada, como el demo de siempre
    # El consultorio conectado con RESERVAS_DEMO_COBRA=1 cobra: la página no puede decir que es simulada.
    assert catalogo.ver_servicios(semilla.NEGOCIO_ID).sena_simulada is False
    assert "siempre simulada" in pagos_mp.estado_de_cobro(semilla.ESTETICA_ID).aviso
    # El consultorio sigue cobrando de verdad.
    cobrada = pagos_mp.reservar(armar_horario_id("demo-consulta", "demo-dra-ana", bsas(MIERCOLES, "9:30")),
                                "Ana Pérez", "11 5555-0003", canal="claude", ahora=AHORA)
    assert cobrada.link_pago


# --- G: nunca con las credenciales de Aparecé ---


def test_cada_preferencia_se_crea_con_el_token_del_negocio_duenio(c):
    with sesion() as s:
        otro = A.negocio(s, "Estética Luna")
        lola = A.recurso(s, otro, "Lola")
        facial = A.servicio(s, otro, "Limpieza facial", 30, sena=3000)
        s.commit()
    conectar(c.mp, otro.id, OTRO_USUARIO, ahora=AHORA)

    a = reservar(c)
    b = pagos_mp.reservar(hid(c, servicio=facial.id, recurso=lola.id), "Ana Pérez", TEL, canal="web", ahora=AHORA)

    usados = {MercadoPagoFalso.cuerpo(p)["external_reference"]: MercadoPagoFalso.token_de(p) for p in preferencias(c)}
    assert usados == {a.reserva_id: token_del_negocio(c.negocio), b.reserva_id: token_del_negocio(otro.id)}
    assert TOKEN_DE_COBROS not in usados.values()
    cuentas = {p["cuerpo"]["external_reference"]: p["usuario"] for p in c.mp.preferencias.values()}
    assert cuentas == {a.reserva_id: USUARIO, b.reserva_id: OTRO_USUARIO}
    assert all(MercadoPagoFalso.cuerpo(p)["marketplace_fee"] == 0 for p in preferencias(c))


@pytest.mark.parametrize("variable", ["MP_ACCESS_TOKEN", "MP_WEBHOOK_SECRETO", "MP_RESERVAS_CLIENT_SECRET",
                                      "MP_RESERVAS_WEBHOOK_SECRET"])
def test_mp_api_no_cobra_con_una_credencial_de_aparece(c, monkeypatch, variable):
    valor = TOKEN_DE_COBROS if variable == "MP_ACCESS_TOKEN" else CONFIG.get(variable, "APP_USR-secreto-de-cobros")
    monkeypatch.setenv(variable, valor)
    token = TokenDelNegocio(negocio_id=c.negocio, mp_user_id=USUARIO, valor=valor)
    antes = len(c.mp.pedidos)
    for llamada in (lambda: mp_api.crear_preferencia(token, {"items": []}), lambda: mp_api.ver_pago(token, "123"),
                    lambda: mp_api.buscar_pagos(token, "abc")):
        with pytest.raises(CredencialDeAparece):
            llamada()
    assert len(c.mp.pedidos) == antes  # ni siquiera sale el pedido


@pytest.mark.parametrize("token", ["APP_USR-un-token-suelto", None, TokenDelNegocio("x", USUARIO, "")])
def test_mp_api_solo_acepta_un_token_del_negocio(c, token):
    with pytest.raises(TypeError):
        mp_api.crear_preferencia(token, {"items": []})


def test_si_el_token_guardado_es_el_de_cobros_no_se_cobra(c, caplog):
    with sesion() as s:
        s.get(Negocio, c.negocio).mp_access_token_cifrado = cifrado.cifrar(TOKEN_DE_COBROS)
        s.commit()

    with caplog.at_level(logging.ERROR):
        with pytest.raises(SinCobro):
            reservar(c)

    assert preferencias(c) == [] and reservas_guardadas()[0].estado == "cancelada"
    assert "credencial de Aparecé" in caplog.text and TOKEN_DE_COBROS not in caplog.text


def test_la_guardia_frena_una_preferencia_con_un_token_ajeno(c, monkeypatch):
    """La guardia de este archivo funciona sola: aunque mp_api no reconociera el token de cobros (sin la variable),
    una preferencia con ese token o con el de otro negocio hace fallar el test."""
    monkeypatch.delenv("MP_ACCESS_TOKEN")
    publica = reservar(c)
    cuerpo = {"items": [], "external_reference": publica.reserva_id}
    for ajeno in (TOKEN_DE_COBROS, "APP_USR-de-otro-negocio"):
        c.mp.tokens.setdefault(ajeno, OTRO_USUARIO)
        with pytest.raises(AssertionError, match="no es el del negocio"):
            mp_api.crear_preferencia(TokenDelNegocio(c.negocio, USUARIO, ajeno), cuerpo)
    assert len(c.violaciones) == 2
    c.violaciones.clear()


# --- G: tampoco en una cuenta de Mercado Pago de Aparecé (otro token, la misma cuenta) ---

# Con la forma de los tokens de producción de Mercado Pago: APP_USR-<aplicación>-<fecha>-<hash>-<user_id de la cuenta>.
TOKEN_DE_COBROS_REAL = f"APP_USR-4815162342-121320-0123456789abcdef0123456789abcdef-{CUENTA_DE_APARECE}"


@pytest.fixture(params=["sufijo_del_token", "variable"])
def aparece(c, monkeypatch, request):
    """El módulo sabe cuál es la cuenta de Mercado Pago de Aparecé: por el final de MP_ACCESS_TOKEN (el token de
    cobros), o porque está en MP_RESERVAS_CUENTAS_DE_APARECE."""
    if request.param == "sufijo_del_token":
        monkeypatch.setenv("MP_ACCESS_TOKEN", TOKEN_DE_COBROS_REAL)
        c.mp.tokens[TOKEN_DE_COBROS_REAL] = CUENTA_DE_APARECE
    else:
        monkeypatch.setenv("MP_RESERVAS_CUENTAS_DE_APARECE", f"22222222, {CUENTA_DE_APARECE}")
    return c


def volver_con_la_cuenta_de_aparece(c, negocio_id) -> pagos_mp.Vuelta:
    """Alguien abre el link de conexión con la sesión de Mercado Pago de Aparecé y acepta."""
    link = pagos_mp.link_de_conexion(negocio_id, ahora=AHORA).link
    code, state = c.mp.autorizar(link, CUENTA_DE_APARECE)
    return pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA)


def test_las_cuentas_de_aparece_salen_del_token_de_cobros_y_de_la_variable(monkeypatch):
    monkeypatch.delenv("MP_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("MP_RESERVAS_CUENTAS_DE_APARECE", raising=False)
    assert mp_api.cuentas_de_aparece() == frozenset()
    monkeypatch.setenv("MP_ACCESS_TOKEN", TOKEN_DE_COBROS_REAL)
    assert mp_api.cuentas_de_aparece() == {CUENTA_DE_APARECE}
    monkeypatch.setenv("MP_RESERVAS_CUENTAS_DE_APARECE", " 22222222 ,, 033333333, no-es-un-id ")
    assert mp_api.cuentas_de_aparece() == {CUENTA_DE_APARECE, "22222222", "33333333"}
    # Un token que no termina en «-<user_id>» no dice de qué cuenta es: para eso está la variable.
    monkeypatch.setenv("MP_ACCESS_TOKEN", TOKEN_DE_COBROS)
    assert mp_api.cuentas_de_aparece() == {"22222222", "33333333"}


def test_las_cuentas_de_aparece_son_el_user_id_y_no_el_client_id(monkeypatch):
    """deploy.md (corrección del 18/12): MP_RESERVAS_CUENTAS_DE_APARECE es el User ID, los números después del último
    guion del Access Token de producción. El número de la tarjeta de la aplicación es el Client ID: cargado por error,
    la guardia no reconoce la cuenta de Aparecé."""
    monkeypatch.delenv("MP_ACCESS_TOKEN", raising=False)
    client_id = TOKEN_DE_COBROS_REAL.split("-")[1]  # APP_USR-<Client ID>-<fecha>-<hash>-<User ID>
    user_id = TOKEN_DE_COBROS_REAL.rsplit("-", 1)[1]
    assert user_id == CUENTA_DE_APARECE and client_id != user_id
    monkeypatch.setenv("MP_RESERVAS_CUENTAS_DE_APARECE", client_id)
    assert not mp_api.es_cuenta_de_aparece(CUENTA_DE_APARECE)
    monkeypatch.setenv("MP_RESERVAS_CUENTAS_DE_APARECE", user_id)
    assert mp_api.es_cuenta_de_aparece(CUENTA_DE_APARECE)


def test_no_se_puede_conectar_la_cuenta_de_aparece_a_un_negocio(aparece, caplog):
    with sesion() as s:
        nuevo = A.negocio(s, "Estética Luna")  # real, todavía sin Mercado Pago
        s.commit()
        negocio_id = nuevo.id

    with caplog.at_level(logging.DEBUG):
        vuelta = volver_con_la_cuenta_de_aparece(aparece, negocio_id)

    assert (vuelta.estado_http, vuelta.titulo) == (409, "Esa cuenta no se puede conectar")
    assert "cuenta de Mercado Pago de Aparecé" in vuelta.texto and "con la cuenta del negocio" in vuelta.texto
    with sesion() as s:
        guardado = s.get(Negocio, negocio_id)
        assert (guardado.mp_user_id, guardado.mp_access_token_cifrado, guardado.mp_refresh_token_cifrado,
                guardado.mp_token_vence) == (None, None, None, None)
        assert s.scalars(select(Aviso.tipo).where(Aviso.negocio_id == negocio_id)).all() == []
    assert catalogo.ver_servicios(negocio_id).toma_senas is False
    assert "cuenta de Mercado Pago de Aparecé" in caplog.text
    for secreto in aparece.mp.emitidos:  # ni el code ni los tokens que Mercado Pago llegó a dar
        assert secreto not in caplog.text and secreto not in vuelta.texto


def test_la_cuenta_de_aparece_no_reemplaza_a_la_del_negocio(aparece):
    antes = token_del_negocio(aparece.negocio)

    vuelta = volver_con_la_cuenta_de_aparece(aparece, aparece.negocio)

    assert vuelta.estado_http == 409
    with sesion() as s:
        assert s.get(Negocio, aparece.negocio).mp_user_id == USUARIO
    assert token_del_negocio(aparece.negocio) == antes
    publica = reservar(aparece)  # sigue cobrando en la cuenta del negocio
    assert aparece.mp.preferencias[publica.link_pago.rsplit("pref_id=", 1)[1]]["usuario"] == USUARIO


def test_la_pagina_de_vuelta_dice_que_es_la_cuenta_de_aparece(aparece, cliente):
    link = pagos_mp.link_de_conexion(aparece.negocio).link
    code, state = aparece.mp.autorizar(link, CUENTA_DE_APARECE)
    pagina = cliente.get("/api/reservas/mp/oauth/vuelta", params={"code": code, "state": state})
    assert pagina.status_code == 409 and "Esa cuenta no se puede conectar" in pagina.text
    assert "Mercado Pago conectado" not in pagina.text
    assert all(secreto not in pagina.text for secreto in aparece.mp.emitidos)


def test_una_sena_no_se_cobra_en_la_cuenta_de_aparece(aparece, caplog):
    """La última barrera: aunque el negocio ya tenga guardado un permiso de OAuth de la cuenta de Aparecé (otro texto
    que MP_ACCESS_TOKEN, la misma cuenta), no se crea la preferencia en esa cuenta ni se consulta un pago ahí."""
    permiso = aparece.mp.emitir_tokens(CUENTA_DE_APARECE)  # lo que devuelve /oauth/token para esa cuenta
    with sesion() as s:
        guardado = s.get(Negocio, aparece.negocio)
        guardado.mp_access_token_cifrado = cifrado.cifrar(permiso["access_token"])
        guardado.mp_refresh_token_cifrado = cifrado.cifrar(permiso["refresh_token"])
        guardado.mp_user_id = CUENTA_DE_APARECE
        s.commit()
    antes = len(aparece.mp.pedidos)

    with caplog.at_level(logging.ERROR):
        with pytest.raises(SinCobro):
            reservar(aparece)

    assert preferencias(aparece) == [] and aparece.mp.preferencias == {}
    assert reservas_guardadas()[0].estado == "cancelada" and "09:00" in libres(aparece)
    assert "de Aparecé" in caplog.text and permiso["access_token"] not in caplog.text

    token = TokenDelNegocio(negocio_id=aparece.negocio, mp_user_id=CUENTA_DE_APARECE, valor=permiso["access_token"])
    for llamada in (lambda: mp_api.crear_preferencia(token, {"items": []}), lambda: mp_api.ver_pago(token, "123"),
                    lambda: mp_api.buscar_pagos(token, "abc")):
        with pytest.raises(CredencialDeAparece) as error:
            llamada()
        assert permiso["access_token"] not in str(error.value)
    assert len(aparece.mp.pedidos) == antes  # ni siquiera sale el pedido


def test_el_demo_que_cobra_tampoco_se_conecta_con_la_cuenta_de_aparece(aparece, monkeypatch):
    """Con RESERVAS_DEMO_COBRA=1 el demo cobra de verdad en la cuenta que se le conecte: nunca la de Aparecé."""
    monkeypatch.setenv("RESERVAS_DEMO_COBRA", "1")
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()

    vuelta = volver_con_la_cuenta_de_aparece(aparece, semilla.NEGOCIO_ID)

    assert vuelta.estado_http == 409
    with sesion() as s:
        assert s.get(Negocio, semilla.NEGOCIO_ID).mp_user_id is None
    antes = len(aparece.mp.pedidos)
    demo = armar_horario_id("demo-consulta", "demo-dra-ana", bsas(MIERCOLES, "9:00"))
    publica = pagos_mp.reservar(demo, "Ana Pérez", TEL, canal="claude", ahora=AHORA)
    assert publica.link_pago is None and len(aparece.mp.pedidos) == antes  # sigue con la seña simulada


# --- E: lo que ven el agente (MCP) y la web (REST) ---


def test_tool_reservar_devuelve_el_link_y_hasta_cuando_queda_retenido(c):
    resultado = llamar("reservar", {"horario_id": hid(c), "nombre": "Ana Pérez", "telefono": TEL})
    assert resultado.is_error is False, resultado.content[0].text
    reserva = resultado.structured_content
    assert reserva["estado"] == "retenida" and reserva["link_pago"].startswith("https://www.mercadopago.com.ar/")
    assert reserva["pago_hasta"] == "2026-12-13T20:13:00-03:00" and reserva["sena_pagada"] is False
    assert "El turno queda retenido 15 minutos, hasta las 20:15 (hora de Argentina)" in reserva["proximo_paso"]
    assert token_del_negocio(c.negocio) not in resultado.content[0].text

    # Mercado Pago avisa el pago (lo cubre test_mp_avisos.py) y ver_reserva muestra la seña paga.
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=reserva["reserva_id"])
    assert pagos_mp.procesar_pago(pago, USUARIO, ahora=AHORA + timedelta(minutes=4)) == "confirmada"
    visto = llamar("ver_reserva", {"reserva_id": reserva["reserva_id"], "telefono": TEL}).structured_content
    assert (visto["estado"], visto["sena_pagada"], visto["link_pago"], visto["falta_pagar_sena"]) == (
        "confirmada", True, None, False)
    assert visto["proximo_paso"].startswith("Turno confirmado: la seña está paga.")


def test_tool_reservar_sin_mercado_pago_da_un_error_claro(c):
    pagos_mp.desconectar(c.negocio)
    servicios = llamar("ver_servicios", {"negocio_id": c.negocio}).structured_content
    assert servicios["toma_senas"] is False
    assert [sv["se_puede_reservar"] for sv in servicios["servicios"]] == [False, True]

    resultado = llamar("reservar", {"horario_id": hid(c), "nombre": "Ana Pérez", "telefono": TEL})
    assert resultado.is_error is True
    assert "Este negocio todavía no toma reservas con seña" in resultado.content[0].text
    assert cuantas(Reserva) == 0


def test_rest_reservar_con_sena(c, cliente):
    pedido = {"horario_id": hid(c), "nombre": "Ana Pérez", "telefono": TEL}
    primera = cliente.post("/api/reservas/reservas", json=pedido)
    assert primera.status_code == 201 and primera.json()["link_pago"].startswith("https://www.mercadopago.com.ar/")
    segunda = cliente.post("/api/reservas/reservas", json=pedido)
    assert segunda.status_code == 200 and segunda.json()["link_pago"] == primera.json()["link_pago"]
    assert len(preferencias(c)) == 1


def test_rest_errores_de_cobro(c, cliente):
    c.mp.fallas[("POST", "/checkout/preferences")] = 500
    respuesta = cliente.post("/api/reservas/reservas", json={"horario_id": hid(c), "nombre": "Ana", "telefono": TEL})
    assert respuesta.status_code == 503 and respuesta.headers["retry-after"] == "60"
    assert "no se reservó el horario" in respuesta.json()["detail"]

    pagos_mp.desconectar(c.negocio)
    respuesta = cliente.post("/api/reservas/reservas", json={"horario_id": hid(c), "nombre": "Ana", "telefono": TEL})
    assert respuesta.status_code == 409 and "todavía no toma reservas con seña" in respuesta.json()["detail"]
