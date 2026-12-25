"""La puerta de pagos: la misma batería contra cada proveedor (Mercado Pago, con el servidor de mentira que contesta como
el de verdad, y el simulado de los tests), más lo propio del adaptador, del registro y de la migración.

Los tests de cobro de antes (test_mp_*.py) siguen iguales: son los que dicen que el comportamiento no cambió.
"""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect, select, text

from app import db
from app.db import sesion
from app.reservas import avisos, catalogo, disponibilidad, mp_api, pagos_mp, reservas
from app.reservas.disponibilidad import armar_horario_id
from app.reservas.modelos import ConexionMP, EventoMP, Negocio, Pago, Reserva
from app.reservas.pagos import base, flujo, mercadopago, proveedores
from app.reservas.pagos.base import Capacidades, Cobro, ComisionNoPermitida, ErrorDelProveedor, Estado, FirmaInvalida

from . import ayudas as A
from .ayudas import AHORA, LUN, LUNES, MAR, bsas
from .mp_falso import conectar
from .pagos_simulado import Simulado, firmar
from .test_espera import anotar, cancelar, estado, llenar, ofertas, tomar
from .test_mp_avisos import armar_aviso

CUENTA = "123456789"
OTRA_CUENTA = "987654321"
# Los estados de Mercado Pago (doc de Pagos) que da la batería para cada estado de la interfaz.
CRUDOS = {Estado.APROBADO: "approved", Estado.RECHAZADO: "rejected", Estado.PENDIENTE: "in_process",
          Estado.DEVUELTO: "refunded"}


def _consultorio() -> SimpleNamespace:
    """El de test_espera.py (lunes de 9 a 10 y martes de 9 a 9:30; «Consulta» pide $5.000 de seña), sin conectar."""
    with sesion() as s:
        neg = A.negocio(s, "Consultorio Sonrisas", email="turnos@sonrisas.com.ar", telefono="221 555-0000")
        dra = A.recurso(s, neg, "Dra. Ana", horario=((LUN, "9:00", "10:00"), (MAR, "9:00", "9:30")))
        control = A.servicio(s, neg, "Control", 30, precio=10000)
        consulta = A.servicio(s, neg, "Consulta", 30, sena=5000, precio=20000)
        s.commit()
        return SimpleNamespace(id=neg.id, dra=dra.id, control=control.id, consulta=consulta.id)


class _BancoMP:
    """Lo que la batería necesita hacer «del lado» de Mercado Pago."""
    nombre = "mercadopago"

    def __init__(self, mp) -> None:
        self.mp, self.proveedor = mp, proveedores.PROVEEDORES["mercadopago"]

    def conectar(self, negocio_id, cuenta=CUENTA) -> None:
        conectar(self.mp, negocio_id, cuenta, ahora=AHORA)

    def creados(self) -> int:
        return len(self.mp.pedidos_a("POST", "/checkout/preferences"))

    def consultas(self) -> int:
        return len(self.mp.pedidos_a("GET", "/v1/payments"))

    def pago(self, reserva_id, estado=Estado.APROBADO, cobrador=CUENTA, **datos) -> str:
        return self.mp.nuevo_pago(cobrador=cobrador, referencia=reserva_id, estado=CRUDOS[estado],
                                  visible_para=CUENTA, **datos)

    def aviso(self, pago_id, momento, mala=False) -> dict:
        query, encabezados, cuerpo = armar_aviso(pago_id, momento=momento, secreto="otra-clave" if mala else None)
        return {"query": query, "encabezados": encabezados, "cuerpo": cuerpo}

    def caer(self) -> None:
        self.mp.fallas.update({("GET", "/v1/payments"): "red", ("POST", "/checkout/preferences"): 503})


class _BancoSimulado:
    nombre = "simulado"

    def __init__(self) -> None:
        self.proveedor = Simulado()

    def conectar(self, negocio_id, cuenta=CUENTA) -> None:
        assert self.proveedor.completar_conexion(cuenta, state=negocio_id).estado_http == 200

    def creados(self) -> int:
        return len(self.proveedor.creados)

    def consultas(self) -> int:
        return len(self.proveedor.consultados)

    def pago(self, reserva_id, estado=Estado.APROBADO, cobrador=CUENTA, **datos) -> str:
        return self.proveedor.nuevo_pago(reserva_id, estado=estado, crudo=CRUDOS[estado], cobrador=cobrador, **datos)

    def aviso(self, pago_id, momento, mala=False) -> dict:
        cuerpo = json.dumps({"id": pago_id, "pago": pago_id, "cuenta": CUENTA}).encode()
        return {"query": {}, "encabezados": {"x-firma": "0" * 64 if mala else firmar(cuerpo)}, "cuerpo": cuerpo}

    def caer(self) -> None:
        self.proveedor.caido = True


@pytest.fixture(params=["mercadopago", "simulado"])
def p(request, mp, resend, monkeypatch):
    """Un consultorio que cobra con cada proveedor. El reloj, quieto el domingo 13/12/2026 a las 20:00."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    monkeypatch.setenv("RESERVAS_WEB_URL", "https://aparece.com.ar")
    c = _consultorio()
    if request.param == "simulado":
        c.banco = _BancoSimulado()
        monkeypatch.setitem(proveedores.PROVEEDORES, "simulado", c.banco.proveedor)
        monkeypatch.setenv("RESERVAS_PAGOS_PROVEEDOR", "simulado")
    else:
        c.banco = _BancoMP(mp)
    c.banco.conectar(c.id)
    c.mp, c.resend, c.proveedor, c.nombre = mp, resend, c.banco.proveedor, request.param
    yield c
    if request.param == "simulado":
        assert mp.pedidos == []  # con otro proveedor no se habla con Mercado Pago


def reservar(p, hora="9:00", ahora=AHORA):
    horario = armar_horario_id(p.consulta, p.dra, bsas(LUNES, hora))
    return flujo.reservar(horario, "Ana Pérez", "11 5555-0001", canal="claude", ahora=ahora)


def fila(reserva_id) -> Reserva:
    with sesion() as s:
        return s.get(Reserva, reserva_id)


def avisar(p, pago_id, momento, mala=False) -> tuple[int, str | None]:
    codigo, evento = flujo.recibir_aviso(**p.banco.aviso(pago_id, momento, mala), ahora=momento, proveedor=p.nombre)
    return codigo, flujo.procesar_evento(evento, ahora=momento) if evento else None


def crear(p, reserva_id, **cambios) -> Cobro:
    reserva = fila(reserva_id)
    datos = {"monto": reserva.sena, "comision_plataforma": 0, "vence_en": reserva.vence,
             "clave_idempotencia": reservas.clave_de_cobro(reserva.id)} | cambios
    return p.proveedor.crear_cobro(reserva, **datos, permiso=p.proveedor.permiso_guardado(p.id), ahora=AHORA)


def retener(p) -> str:
    """Una reserva con seña retenida, todavía sin cobro."""
    return reservas.retener(armar_horario_id(p.consulta, p.dra, bsas(LUNES, "9:00")), "Ana Pérez", "11 5555-0001",
                            canal="claude", ahora=AHORA).reserva_id


# --- La batería: vale para cualquier proveedor ---


def test_dice_quien_es_y_lo_que_puede(p):
    puede = p.proveedor.capacidades()
    assert isinstance(puede, Capacidades) and p.proveedor.nombre == p.nombre
    assert set(puede.tipos) <= {"link", "qr", "referencia"} and "ARS" in puede.monedas
    assert not puede.comision_plataforma  # regla 1
    permiso = p.proveedor.permiso_guardado(p.id)
    for anda, pedir in ((puede.cancela, lambda: p.proveedor.cancelar("x", permiso=permiso)),
                        (puede.devuelve, lambda: p.proveedor.devolver("x", 1, permiso=permiso))):
        if anda:
            pedir()
        else:
            with pytest.raises(base.NoSoportado):
                pedir()


def test_reservar_crea_el_cobro_y_queda_anotado_en_la_reserva(p):
    publica = reservar(p)
    assert publica.estado == "retenida" and publica.link_pago and p.banco.creados() == 1
    guardada = fila(publica.reserva_id)
    assert guardada.proveedor_pago == p.nombre and guardada.id_externo
    assert guardada.clave_idempotencia == f"sena-{guardada.id}"
    with sesion() as s:
        [pago] = s.scalars(select(Pago)).all()
    assert (pago.estado, pago.link_pago, pago.mp_preference_id) == ("pendiente", publica.link_pago, guardada.id_externo)


def test_la_misma_clave_devuelve_el_mismo_cobro(p):
    reserva_id = retener(p)
    primero, segundo = crear(p, reserva_id), crear(p, reserva_id)
    assert primero == segundo and p.banco.creados() == 1
    assert primero.proveedor == p.nombre and primero.id_externo and primero.url_pago
    # Y reservar de nuevo lo mismo da el mismo link.
    assert reservar(p).link_pago == primero.url_pago and p.banco.creados() == 1


def test_un_cobro_con_comision_no_se_crea(p):
    """Regla 1: la seña entera es del negocio."""
    reserva_id = retener(p)
    with pytest.raises(ComisionNoPermitida):
        crear(p, reserva_id, comision_plataforma=1)
    assert p.banco.creados() == 0 and fila(reserva_id).id_externo is None


def test_solo_el_pago_consultado_confirma(p):
    reserva_id = reservar(p).reserva_id
    pago_id = p.banco.pago(reserva_id)
    assert fila(reserva_id).estado == "retenida"
    momento, consultas = AHORA + timedelta(minutes=2), p.banco.consultas()
    codigo, evento = flujo.recibir_aviso(**p.banco.aviso(pago_id, momento), ahora=momento, proveedor=p.nombre)
    assert codigo == 200 and fila(reserva_id).estado == "retenida" and p.banco.consultas() == consultas
    assert flujo.procesar_evento(evento, ahora=momento) == "confirmada"
    assert fila(reserva_id).estado == "confirmada" and p.banco.consultas() > consultas
    with sesion() as s:
        assert s.get(EventoMP, evento).proveedor == p.nombre
    # El mismo aviso otra vez: 200 y nada.
    assert avisar(p, pago_id, momento)[0] == 200 and fila(reserva_id).estado == "confirmada"


def test_un_aviso_con_firma_invalida_no_consulta_ni_guarda_nada(p):
    reserva_id = reservar(p).reserva_id
    pago_id = p.banco.pago(reserva_id)
    consultas = p.banco.consultas()
    with pytest.raises(FirmaInvalida):
        p.proveedor.leer_aviso(**p.banco.aviso(pago_id, AHORA, mala=True), ahora=AHORA)
    assert avisar(p, pago_id, AHORA, mala=True) == (401, None)
    assert p.banco.consultas() == consultas and fila(reserva_id).estado == "retenida"
    with sesion() as s:
        assert s.scalars(select(EventoMP)).all() == []


@pytest.mark.parametrize("estado_del_pago", [Estado.RECHAZADO, Estado.PENDIENTE, Estado.DEVUELTO])
def test_un_aviso_valido_de_un_pago_que_no_esta_aprobado_no_confirma(p, estado_del_pago):
    reserva_id = reservar(p).reserva_id
    pago_id = p.banco.pago(reserva_id, estado_del_pago)
    # El estado crudo queda en el resultado del aviso, para auditar.
    assert avisar(p, pago_id, AHORA) == (200, f"no_aprobado:{CRUDOS[estado_del_pago]}")
    assert fila(reserva_id).estado == "retenida"
    visto = p.proveedor.consultar(pago_id, permiso=p.proveedor.permiso_guardado(p.id), ahora=AHORA)
    assert (visto.estado, visto.crudo) == (estado_del_pago, CRUDOS[estado_del_pago])


@pytest.mark.parametrize("cambio, resultado", [
    ({"monto": 4999}, "monto_distinto"), ({"moneda": "USD"}, "moneda_distinta"),
    ({"cobrador": OTRA_CUENTA}, "cobrador_distinto"),
])
def test_un_pago_aprobado_que_no_coincide_no_confirma(p, cambio, resultado):
    reserva_id = reservar(p).reserva_id
    assert avisar(p, p.banco.pago(reserva_id, **cambio), AHORA) == (200, resultado)
    assert fila(reserva_id).estado == "retenida"


def test_la_busqueda_encuentra_el_pago_cuyo_aviso_no_llego(p):
    reserva_id = reservar(p).reserva_id
    p.banco.pago(reserva_id, Estado.RECHAZADO)
    p.banco.pago(reserva_id)
    hechos = flujo.tarea_periodica(ahora=AHORA + timedelta(minutes=3))
    assert hechos["conciliados"] == 1 and fila(reserva_id).estado == "confirmada"


def test_con_el_proveedor_caido_se_suelta_el_horario_o_el_aviso_espera(p):
    reserva_id = reservar(p).reserva_id
    pago_id = p.banco.pago(reserva_id)
    p.banco.caer()
    with pytest.raises(base.ErrorDePago) as error:
        reservar(p, "9:30")
    assert str(error.value) == p.proveedor.textos.sin_link
    assert avisar(p, pago_id, AHORA) == (200, None)
    with sesion() as s:
        assert s.scalars(select(EventoMP)).one().procesado is None  # lo reintenta la tarea periódica
        assert {r.estado for r in s.scalars(select(Reserva).where(Reserva.id != reserva_id))} <= {"cancelada"}
    assert fila(reserva_id).estado == "retenida"


def test_sin_conectar_no_se_retiene_nada(p):
    p.proveedor.desconectar(p.id, ahora=AHORA)
    with sesion() as s:
        assert not p.proveedor.conectado(s.get(Negocio, p.id)) and not catalogo.cobra_de_verdad(s.get(Negocio, p.id))
    with pytest.raises(base.SinCobro, match=p.proveedor.textos.sin_cobro[:20]):
        reservar(p)
    with sesion() as s:
        assert s.scalars(select(Reserva)).all() == [] and p.banco.creados() == 0


def test_solo_demo_manda_sobre_cualquier_proveedor(p, monkeypatch):
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "1")
    with pytest.raises(base.SinCobro):
        reservar(p)
    assert p.banco.creados() == 0


def test_la_sena_de_una_oferta_de_la_lista_de_espera_se_paga_por_la_interfaz(p):
    nueve = llenar(p, "9:00", "Uno Primero", "11 4444-0001")
    llenar(p, "9:30", "Dos Segundo", "11 4444-0002")
    ana = anotar(p, servicio="consulta")
    cancelar(p, nueve)
    avisos.despachar(ahora=AHORA)
    momento = AHORA + timedelta(minutes=2)
    tomada, reserva_id, _ = tomar(p, ahora=momento)
    [oferta] = ofertas()
    assert tomada.estado == "retenida" and tomada.link_pago and p.banco.creados() == 1
    assert (oferta.id, oferta.proveedor_pago) == (reserva_id, p.nombre) and oferta.id_externo
    assert estado(ana.espera_id) == "ofrecida"
    # Tomarla otra vez da el mismo cobro.
    assert tomar(p, ahora=momento)[0].link_pago == tomada.link_pago and p.banco.creados() == 1

    assert avisar(p, p.banco.pago(reserva_id, Estado.RECHAZADO), momento)[1] == "no_aprobado:rejected"
    assert estado(ana.espera_id) == "ofrecida"
    assert avisar(p, p.banco.pago(reserva_id), momento)[1] == "confirmada"
    assert fila(reserva_id).estado == "confirmada" and estado(ana.espera_id) == "reservo"


# --- El adaptador de Mercado Pago ---


@pytest.mark.parametrize("status, detalle, esperado", [
    ("approved", "accredited", Estado.APROBADO), ("rejected", "cc_rejected_other_reason", Estado.RECHAZADO),
    ("cancelled", "expired", Estado.VENCIDO), ("cancelled", "by_collector", Estado.RECHAZADO),
    ("refunded", "refunded", Estado.DEVUELTO), ("charged_back", "settled", Estado.DEVUELTO),
    ("pending", "pending_waiting_payment", Estado.PENDIENTE), ("in_process", "pending_contingency", Estado.PENDIENTE),
    ("authorized", "pending_capture", Estado.PENDIENTE), ("in_mediation", "pending", Estado.PENDIENTE),
    ("un_estado_nuevo", None, Estado.PENDIENTE), (None, None, Estado.PENDIENTE), (["approved"], None, Estado.PENDIENTE),
])
def test_los_estados_de_mercado_pago(status, detalle, esperado, base):
    visto = mercadopago._estado_del_pago({"id": 1, "status": status, "status_detail": detalle})
    assert visto.estado is esperado
    assert visto.crudo == (status if isinstance(status, str) else "?")


@pytest.mark.parametrize("monto", [None, True, "nada", "NaN", "Infinity", [5000], {"a": 1}])
def test_un_monto_raro_no_es_un_monto(monto, base):
    assert mercadopago._estado_del_pago({"id": 1, "transaction_amount": monto}).monto is None


def test_si_mercado_pago_no_responde_es_un_error_del_proveedor():
    assert issubclass(mp_api.ErrorMercadoPago, ErrorDelProveedor)
    assert mp_api.ErrorMercadoPago(401, "x").rechazo_el_permiso and not mp_api.ErrorMercadoPago(404, "x").pasajero


def test_un_permiso_rechazado_se_renueva_una_vez_y_se_sigue_con_el_nuevo(mp, monkeypatch):
    """El permiso que se pasó a buscar() queda con el token renovado: consultar() no lo vuelve a renovar."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    c = _consultorio()
    conectar(mp, c.id, CUENTA, ahora=AHORA)
    quien = proveedores.el("mercadopago")
    permiso = quien.permiso_guardado(c.id)
    viejo = permiso.valor
    mp.tokens.pop(viejo)  # Mercado Pago ya no lo acepta
    renovaciones = len(mp.pedidos_a("POST", "/oauth/token"))
    assert quien.buscar("una-reserva", permiso=permiso, ahora=AHORA) == []
    assert permiso.valor != viejo and permiso.valor in mp.tokens
    with pytest.raises(ErrorDelProveedor):
        quien.consultar("123", permiso=permiso, ahora=AHORA)
    assert len(mp.pedidos_a("POST", "/oauth/token")) == renovaciones + 1


# --- El registro ---


def test_por_defecto_se_cobra_con_mercado_pago_y_el_simulado_no_esta(base, monkeypatch):
    assert list(proveedores.PROVEEDORES) == ["mercadopago"]
    for valor in (None, "", "  ", "mercadopago", " MercadoPago "):
        if valor is not None:
            monkeypatch.setenv("RESERVAS_PAGOS_PROVEEDOR", valor)
        proveedores.comprobar()
        assert proveedores.activo().nombre == "mercadopago"


@pytest.mark.parametrize("valor", ["stripe", "simulado"])
def test_un_proveedor_desconocido_corta_el_arranque(base, monkeypatch, valor):
    from fastapi import FastAPI

    from app.reservas import registrar

    monkeypatch.setenv("RESERVAS_PAGOS_PROVEEDOR", valor)
    with pytest.raises(proveedores.ProveedorDesconocido, match=f"RESERVAS_PAGOS_PROVEEDOR.*«{valor}».*mercadopago"):
        registrar(FastAPI(), lambda *_: None)


def test_cambiar_de_proveedor_no_deja_sin_consultar_lo_que_ya_se_cobro(mp, monkeypatch):
    """Una reserva con link de Mercado Pago se confirma con Mercado Pago aunque las nuevas se cobren con otro."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    c = _consultorio()
    c.banco = _BancoMP(mp)
    c.banco.conectar(c.id)
    publica = reservar(c)
    monkeypatch.setitem(proveedores.PROVEEDORES, "simulado", Simulado())
    monkeypatch.setenv("RESERVAS_PAGOS_PROVEEDOR", "simulado")
    assert reservas.publicar_por_id(publica.reserva_id, ahora=AHORA, ya_existia=True).link_pago == publica.link_pago
    c.banco.pago(publica.reserva_id)
    assert flujo.tarea_periodica(ahora=AHORA + timedelta(minutes=3))["conciliados"] == 1
    assert fila(publica.reserva_id).estado == "confirmada"


# --- La interfaz y el nombre de antes ---


def test_un_cobro_sin_forma_de_pagarlo_no_existe():
    with pytest.raises(ValueError):
        Cobro(proveedor="x", id_externo="1", vence_en=AHORA)
    assert Cobro(proveedor="x", id_externo="1", vence_en=AHORA, qr="000201").url_pago is None


def test_pagos_mp_sigue_siendo_el_mismo_codigo(monkeypatch):
    assert pagos_mp.reservar is flujo.reservar and pagos_mp.token_para_cobrar is mercadopago.token_para_cobrar
    original = mercadopago.cobra_de_verdad
    with monkeypatch.context() as m:
        m.setattr(pagos_mp, "cobra_de_verdad", None)
        assert mercadopago.cobra_de_verdad is None and flujo.cobra_de_verdad is None
    assert mercadopago.cobra_de_verdad is original and flujo.cobra_de_verdad is original


# --- La migración ---


def test_una_base_de_antes_queda_con_todo_de_mercado_pago_y_sigue_cobrando(mp, monkeypatch):
    """Una reserva retenida con su link, un aviso y una conexión de antes de la puerta de pagos: al arrancar quedan las
    columnas nuevas, no se pierde nada, y el pago la confirma igual."""
    import os

    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    c = _consultorio()
    c.banco, c.nombre = _BancoMP(mp), "mercadopago"
    c.banco.conectar(c.id)
    publica = reservar(c)
    flujo.recibir_aviso(**c.banco.aviso(c.banco.pago("otra"), AHORA), ahora=AHORA)
    nuevas = [("res_reservas", "proveedor_pago"), ("res_reservas", "id_externo"), ("res_reservas", "clave_idempotencia"),
              ("res_conexiones_mp", "proveedor"), ("res_eventos_mp", "proveedor")]
    with db._engine.begin() as con:
        for tabla, columna in nuevas:
            con.execute(text(f"ALTER TABLE {tabla} DROP COLUMN {columna}"))
    for _ in range(2):
        db.iniciar(os.environ["DATABASE_URL"])
        for tabla, columna in nuevas:
            assert columna in {col["name"] for col in inspect(db._engine).get_columns(tabla)}
    with sesion() as s:
        assert [e.proveedor for e in s.scalars(select(EventoMP))] == ["mercadopago"]
        assert [e.proveedor for e in s.scalars(select(ConexionMP))] == ["mercadopago"]
    vieja = fila(publica.reserva_id)
    assert (vieja.proveedor_pago, vieja.proveedor_del_cobro) == (None, "mercadopago")
    assert reservar(c).link_pago == publica.link_pago and c.banco.creados() == 1  # no crea otro
    assert avisar(c, c.banco.pago(publica.reserva_id), AHORA)[1] == "confirmada"
