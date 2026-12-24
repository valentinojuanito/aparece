"""Puntos C y D del día 3: los avisos (webhooks) de Mercado Pago confirman la reserva sola, sin confiar en el aviso.

- POST /api/reservas/mp/avisos valida x-signature (con data.id, x-request-id y ts, y rechaza un ts viejo); si falla,
  401 y no guarda nada. Guarda el aviso en res_eventos_mp con id único y responde enseguida.
- Después consulta el pago con el token del negocio dueño de la reserva y confirma solo si está aprobado, es de esa
  reserva, el monto y la moneda coinciden y el cobrador es la cuenta de ese negocio.
- Pago tardío y pago doble: se anotan y se avisa al negocio. Aparecé nunca devuelve plata.

Mercado Pago está simulado (mp_falso.py). La guardia de la regla 1 de test_mp_sena.py corre también acá.
"""

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx
import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import mp_api, pagos_mp, reservas
from app.reservas.modelos import Aviso, Bloque, EventoMP, Negocio, Pago

from . import ayudas as A
from .ayudas import AHORA, LUNES, bsas
from .mp_falso import CONFIG, conectar, firma
from .test_mp_sena import (  # noqa: F401  (c es la fixture, con la guardia de la regla 1)
    OTRO_USUARIO, TEL, USUARIO, c, en_base, hid, libres, reservar, token_del_negocio,
)


def mas(minutos: float):
    return AHORA + timedelta(minutes=minutos)


def armar_aviso(pago_id: str, *, momento, user_id: str | None = USUARIO, request_id: str | None = None,
                aviso_id: object = None, secreto: str | None = None, ts: str | None = None, tipo: str = "payment",
                accion: str = "payment.created", firmar_id: str | None = None):
    """Un aviso como los manda Mercado Pago: query con data.id y type, x-signature y x-request-id, y el cuerpo."""
    request_id = request_id or str(uuid.uuid4())
    ts = ts or str(int(momento.timestamp()))
    query = {"data.id": pago_id, "type": tipo}
    cuerpo = {"action": accion, "api_version": "v1", "data": {"id": pago_id}, "date_created": momento.isoformat(),
              "id": aviso_id if aviso_id is not None else int(uuid.uuid4().int % 10**11), "live_mode": True,
              "type": tipo}
    if user_id is not None:
        cuerpo["user_id"] = int(user_id)
    encabezados = {"x-signature": firma(firmar_id or pago_id, request_id, ts, secreto), "x-request-id": request_id,
                   "content-type": "application/json"}
    return query, encabezados, json.dumps(cuerpo).encode()


def avisar(pago_id: str, momento, **cambios) -> tuple[int, str | None]:
    """Llega el aviso y se procesa (lo que la ruta hace en segundo plano). Devuelve (código HTTP, resultado)."""
    query, encabezados, cuerpo = armar_aviso(pago_id, momento=momento, **cambios)
    estado, evento = pagos_mp.recibir_aviso(query=query, encabezados=encabezados, cuerpo=cuerpo, ahora=momento)
    return estado, (pagos_mp.procesar_evento(evento, ahora=momento) if evento else None)


def eventos() -> list[EventoMP]:
    with sesion() as s:
        return s.scalars(select(EventoMP).order_by(EventoMP.recibido, EventoMP.id)).all()


def pagos_de(reserva_id) -> list[tuple[str, str | None]]:
    with sesion() as s:
        return [(p.estado, p.mp_payment_id) for p in s.scalars(
            select(Pago).where(Pago.reserva_id == reserva_id).order_by(Pago.creado, Pago.id))]


def avisos_al_negocio() -> list[tuple[str, str | None]]:
    with sesion() as s:
        return [(a.tipo, a.mp_payment_id) for a in s.scalars(select(Aviso).where(Aviso.tipo != "mp_conectado")
                                                              .order_by(Aviso.creado))]


def consultas_de_pagos(c) -> list[httpx.Request]:
    return c.mp.pedidos_a("GET", "/v1/payments/")


def bloques_de(reserva_id) -> int:
    with sesion() as s:
        return s.scalar(select(func.count()).select_from(Bloque).where(Bloque.reserva_id == reserva_id))


# --- C: aviso válido ---


def test_aviso_valido_confirma_la_reserva(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)

    assert avisar(pago, mas(4)) == (200, "confirmada")

    assert en_base(publica.reserva_id).estado == "confirmada"
    assert pagos_de(publica.reserva_id) == [("aprobado", pago)]
    [consulta] = consultas_de_pagos(c)
    assert consulta.url.path == f"/v1/payments/{pago}"
    assert consulta.headers["authorization"] == f"Bearer {token_del_negocio(c.negocio)}"  # el token del negocio
    [evento] = eventos()
    assert (evento.tipo, evento.recurso_mp_id, evento.mp_user_id, evento.resultado) == (
        "payment", pago, USUARIO, "confirmada")
    assert evento.procesado is not None and evento.evento_id.startswith("payment:")
    visto = reservas.ver_reserva(publica.reserva_id, TEL, ahora=mas(5))
    assert visto.sena_pagada is True and visto.estado == "confirmada" and visto.link_pago is None


def test_aviso_por_la_api(c, cliente):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    query, encabezados, cuerpo = armar_aviso(pago, momento=AHORA)

    respuesta = cliente.post("/api/reservas/mp/avisos?" + urlencode(query), content=cuerpo, headers=encabezados)

    assert respuesta.status_code == 200 and respuesta.content == b""
    assert en_base(publica.reserva_id).estado == "confirmada"  # el TestClient corre la tarea de fondo antes de volver


def test_responde_antes_de_consultar_a_mercado_pago(c, monkeypatch):
    """La ruta devuelve 200 sin esperar a Mercado Pago: la consulta del pago va después, en segundo plano."""
    from app.main import app

    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    orden, anterior = [], mp_api.transporte

    def lento(pedido):
        orden.append(("mercado_pago", pedido.url.path))
        time.sleep(0.3)
        return anterior.handle_request(pedido)

    monkeypatch.setattr(mp_api, "transporte", httpx.MockTransport(lento))
    query, encabezados, cuerpo = armar_aviso(pago, momento=AHORA)

    async def correr():
        leido = False

        async def recibir():
            nonlocal leido
            if not leido:
                leido = True
                return {"type": "http.request", "body": cuerpo, "more_body": False}
            return {"type": "http.disconnect"}

        async def enviar(mensaje):
            if mensaje["type"] == "http.response.start":
                orden.append(("respuesta", mensaje["status"]))

        alcance = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
                   "scheme": "https", "path": "/api/reservas/mp/avisos", "raw_path": b"/api/reservas/mp/avisos",
                   "query_string": urlencode(query).encode(), "root_path": "", "client": ("203.0.113.9", 4321),
                   "server": ("reservas.aparece.test", 443),
                   "headers": [(k.encode(), v.encode()) for k, v in encabezados.items()]}
        await app(alcance, recibir, enviar)

    asyncio.run(correr())
    assert orden[0] == ("respuesta", 200)
    assert ("mercado_pago", f"/v1/payments/{pago}") in orden[1:]
    assert en_base(publica.reserva_id).estado == "confirmada"


# --- C: firma y ts ---


@pytest.mark.parametrize("cambio", [
    {"secreto": "otra-clave"},  # firmado con otra clave
    {"firmar_id": "99999"},  # la firma es de otro pago
    {"request_id": "abc", "x-request-id": "otro"},  # la firma es de otro pedido
    {"x-signature": None},
    {"x-signature": "ts=1781009491"},  # sin v1
    {"x-signature": "v1=" + "a" * 64},  # sin ts
    {"x-signature": "ts=abc,v1=" + "a" * 64},
    {"x-signature": "ts=1781009491,v1=zz"},
    {"x-signature": "cualquier cosa"},
])
def test_firma_invalida_401_y_no_guarda_nada(c, cliente, caplog, cambio):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    opciones = {k: v for k, v in cambio.items() if not k.startswith("x-")}
    query, encabezados, cuerpo = armar_aviso(pago, momento=AHORA, **opciones)
    for clave in ("x-signature", "x-request-id"):
        if clave in cambio:
            if cambio[clave] is None:
                del encabezados[clave]
            else:
                encabezados[clave] = cambio[clave]
    antes = len(c.mp.pedidos)

    respuesta = cliente.post("/api/reservas/mp/avisos?" + urlencode(query), content=cuerpo, headers=encabezados)

    assert respuesta.status_code == 401
    assert eventos() == [] and len(c.mp.pedidos) == antes and en_base(publica.reserva_id).estado == "retenida"
    assert "firma inválida" in caplog.text


@pytest.mark.parametrize("segundos", [-301, 301, -3600, 86400])
def test_ts_viejo_o_del_futuro_401(c, segundos):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    ts = str(int(AHORA.timestamp()) + segundos)
    assert avisar(pago, AHORA, ts=ts) == (401, None)
    assert eventos() == [] and en_base(publica.reserva_id).estado == "retenida"


@pytest.mark.parametrize("ts", ["{s}", "{ms}", "{s_menos_299}"])
def test_ts_dentro_de_la_ventana_en_segundos_o_milisegundos(c, ts):
    """La doc dice milisegundos; los ejemplos y los SDK oficiales usan segundos: valen los dos."""
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    segundos = int(AHORA.timestamp())
    valor = ts.format(s=segundos, ms=segundos * 1000 + 683, s_menos_299=segundos - 299)
    assert avisar(pago, AHORA, ts=valor) == (200, "confirmada")


def test_la_ventana_se_puede_ajustar(c, monkeypatch):
    monkeypatch.setenv("RESERVAS_MP_SEGUNDOS_AVISO", "60")
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, AHORA, ts=str(int(AHORA.timestamp()) - 61))[0] == 401


def test_sin_clave_de_avisos_503_y_mercado_pago_reintenta(c, monkeypatch):
    monkeypatch.delenv("MP_RESERVAS_WEBHOOK_SECRET")
    assert avisar("123", AHORA) == (503, None)
    assert eventos() == []


def test_con_la_clave_anterior_mientras_se_cambia(c, monkeypatch):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    monkeypatch.setenv("MP_RESERVAS_WEBHOOK_SECRET_ANTERIOR", CONFIG["MP_RESERVAS_WEBHOOK_SECRET"])
    monkeypatch.setenv("MP_RESERVAS_WEBHOOK_SECRET", "clave-nueva-de-los-avisos-0002")
    assert avisar(pago, AHORA, secreto="otra-cualquiera")[0] == 401
    assert avisar(pago, AHORA) == (200, "confirmada")  # firmado con la anterior
    assert avisar(pago, AHORA, secreto="clave-nueva-de-los-avisos-0002") == (200, "ya_registrado")


def test_la_clave_de_la_firma_se_lee_sin_importar_mayusculas_ni_versiones_nuevas(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    query, encabezados, cuerpo = armar_aviso(pago, momento=AHORA)
    ts, v1 = (parte.split("=", 1)[1] for parte in encabezados["x-signature"].split(","))
    encabezados["x-signature"] = f"TS={ts}, V1={v1.upper()}, v2=algo-nuevo"
    estado, evento = pagos_mp.recibir_aviso(query=query, encabezados=encabezados, cuerpo=cuerpo, ahora=AHORA)
    assert estado == 200 and evento


def test_ipn_se_responde_200_y_no_se_usa(c, cliente):
    """El formato viejo (IPN: ?topic=payment&id=…) no se puede validar (su firma no valida con la clave): no se usa."""
    respuesta = cliente.post("/api/reservas/mp/avisos?topic=payment&id=123456",
                             headers={"x-signature": "ts=1,v1=" + "0" * 64})
    assert respuesta.status_code == 200 and eventos() == [] and c.mp.pedidos_a("GET", "/v1/payments") == []


def test_aviso_demasiado_grande(c, cliente):
    respuesta = cliente.post("/api/reservas/mp/avisos?data.id=1&type=payment", content=b"x" * (64 * 1024 + 1))
    assert respuesta.status_code == 413 and eventos() == []


# --- C: aviso repetido ---


def test_aviso_repetido_200_y_nada_mas(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(2), aviso_id=555, request_id="r-1") == (200, "confirmada")
    # El mismo aviso otra vez (Mercado Pago reintenta): 200 y nada más.
    assert avisar(pago, mas(3), aviso_id=555, request_id="r-2") == (200, None)
    assert len(eventos()) == 1 and len(consultas_de_pagos(c)) == 1

    # Otro aviso del mismo pago (payment.updated): se guarda, se consulta y no cambia nada.
    assert avisar(pago, mas(4), aviso_id=556, accion="payment.updated") == (200, "ya_registrado")
    assert len(eventos()) == 2 and pagos_de(publica.reserva_id) == [("aprobado", pago)]
    assert avisos_al_negocio() == []


def test_procesar_el_mismo_aviso_dos_veces_no_cambia_nada(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    query, encabezados, cuerpo = armar_aviso(pago, momento=AHORA)
    _, evento = pagos_mp.recibir_aviso(query=query, encabezados=encabezados, cuerpo=cuerpo, ahora=AHORA)
    assert pagos_mp.procesar_evento(evento, ahora=AHORA) == "confirmada"
    assert pagos_mp.procesar_evento(evento, ahora=AHORA) is None  # ya estaba procesado
    assert reservas.registrar_pago(publica.reserva_id, pago, monto=5000, pagado=AHORA, ahora=AHORA) == "ya_registrado"
    assert pagos_de(publica.reserva_id) == [("aprobado", pago)]


def test_aviso_sin_cuerpo_se_guarda_por_su_pedido(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    query, encabezados, _ = armar_aviso(pago, momento=AHORA, request_id="pedido-77")
    estado, evento = pagos_mp.recibir_aviso(query=query, encabezados=encabezados, cuerpo=b"no es json", ahora=AHORA)
    assert estado == 200
    [guardado] = eventos()
    assert guardado.evento_id == "pedido:pedido-77"
    # Sin user_id no se sabe de qué negocio es: lo encuentra la búsqueda periódica.
    assert pagos_mp.procesar_evento(evento, ahora=AHORA) == "negocio_desconocido"
    assert pagos_mp.tarea_periodica(ahora=mas(2))["conciliados"] == 1
    assert en_base(publica.reserva_id).estado == "confirmada"


# --- C: no se confía en el aviso ---


@pytest.mark.parametrize("monto", [4999, "4999.99", 5000.01, 50000, None, "cinco mil", True])
def test_monto_distinto_no_confirma(c, monto):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id, monto=monto)
    assert avisar(pago, mas(2)) == (200, "monto_distinto")
    assert en_base(publica.reserva_id).estado == "retenida" and pagos_de(publica.reserva_id) == [("pendiente", None)]
    assert avisos_al_negocio() == [("pago_no_coincide", pago)]
    avisar(pago, mas(3))  # el aviso del mismo pago otra vez: no se avisa dos veces
    assert avisos_al_negocio() == [("pago_no_coincide", pago)]


@pytest.mark.parametrize("monto", [5000, 5000.0, "5000", "5000.00"])
def test_el_monto_se_compara_como_numero(c, monto):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id, monto=monto)
    assert avisar(pago, mas(2)) == (200, "confirmada")


@pytest.mark.parametrize("moneda", ["USD", "BRL", "ars", None])
def test_moneda_distinta_no_confirma(c, moneda):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id, moneda=moneda)
    assert avisar(pago, mas(2)) == (200, "moneda_distinta")
    assert en_base(publica.reserva_id).estado == "retenida"
    assert avisos_al_negocio() == [("pago_no_coincide", pago)]


def test_cobrador_distinto_no_confirma(c):
    """Un pago que el negocio ve (por ejemplo, porque lo pagó él) pero que cobró otra cuenta: la plata no está en la
    cuenta del negocio, así que no confirma."""
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=OTRO_USUARIO, referencia=publica.reserva_id, visible_para=USUARIO)
    assert avisar(pago, mas(2)) == (200, "cobrador_distinto")
    assert en_base(publica.reserva_id).estado == "retenida" and avisos_al_negocio() == []


def test_cobrador_como_texto_o_dentro_de_collector(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c.mp.pagos[pago]["collector_id"] = None
    c.mp.pagos[pago]["collector"] = {"id": USUARIO}
    assert avisar(pago, mas(2)) == (200, "confirmada")


def test_referencia_de_una_reserva_de_otro_negocio(c):
    with sesion() as s:
        otro = A.negocio(s, "Estética Luna")
        lola = A.recurso(s, otro, "Lola")
        facial = A.servicio(s, otro, "Limpieza facial", 30, sena=5000)
        s.commit()
    conectar(c.mp, otro.id, OTRO_USUARIO, ahora=AHORA)
    ajena = pagos_mp.reservar(hid(c, servicio=facial.id, recurso=lola.id), "Ana Pérez", TEL, canal="web", ahora=AHORA)
    # Un pago cobrado por el primer negocio con la referencia de la reserva del otro: no es la seña de esa reserva.
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=ajena.reserva_id)

    assert avisar(pago, mas(2)) == (200, "pago_no_encontrado")
    assert en_base(ajena.reserva_id).estado == "retenida"
    # Se consultó primero con el token del negocio del aviso y después con el del dueño de la reserva.
    assert len(consultas_de_pagos(c)) == 2


def test_referencia_desconocida(c):
    reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia="no-es-una-reserva")
    assert avisar(pago, mas(2)) == (200, "referencia_desconocida")
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=None)
    assert avisar(pago, mas(2)) == (200, "referencia_desconocida")


def test_el_pago_confirma_la_reserva_de_su_referencia_y_no_otra(c):
    primera = reservar(c)
    segunda = reservar(c, hora="10:00", telefono="11 5555-0002", nombre="Otra Persona")
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=segunda.reserva_id)
    assert avisar(pago, mas(2)) == (200, "confirmada")
    assert en_base(segunda.reserva_id).estado == "confirmada" and en_base(primera.reserva_id).estado == "retenida"


@pytest.mark.parametrize("estado", ["rejected", "in_process", "pending", "cancelled", "refunded", "charged_back"])
def test_pago_no_aprobado_no_confirma(c, estado):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id, estado=estado)
    assert avisar(pago, mas(2)) == (200, f"no_aprobado:{estado}")
    assert en_base(publica.reserva_id).estado == "retenida" and pagos_de(publica.reserva_id) == [("pendiente", None)]
    # Rechazado, se puede pagar de nuevo con el mismo link.
    otro = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(otro, mas(3)) == (200, "confirmada")


def test_aviso_de_una_cuenta_que_no_es_de_ningun_negocio(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(2), user_id="424242") == (200, "negocio_desconocido")
    assert consultas_de_pagos(c) == [] and en_base(publica.reserva_id).estado == "retenida"


def test_aviso_con_el_user_id_de_otro_negocio(c):
    """El user_id del cuerpo no está firmado: solo dice con qué token consultar. Con el de otro negocio, Mercado Pago
    no muestra el pago y no se confirma nada."""
    with sesion() as s:
        otro = A.negocio(s, "Estética Luna")
        s.commit()
    conectar(c.mp, otro.id, OTRO_USUARIO, ahora=AHORA)
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(2), user_id=OTRO_USUARIO) == (200, "pago_no_encontrado")
    assert en_base(publica.reserva_id).estado == "retenida"


def test_el_id_del_pago_es_el_del_query_firmado(c):
    """Se consulta el data.id del query (firmado), no el del cuerpo."""
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    query, encabezados, cuerpo = armar_aviso(pago, momento=AHORA)
    datos = json.loads(cuerpo)
    datos["data"]["id"] = "1"
    _, evento = pagos_mp.recibir_aviso(query=query, encabezados=encabezados, cuerpo=json.dumps(datos).encode(),
                                       ahora=AHORA)
    assert pagos_mp.procesar_evento(evento, ahora=AHORA) == "confirmada"
    assert [p.url.path for p in consultas_de_pagos(c)] == [f"/v1/payments/{pago}"]


def test_pago_de_prueba_no_confirma_en_produccion(c, monkeypatch):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c.mp.pagos[pago]["live_mode"] = False
    assert avisar(pago, mas(2)) == (200, "pago_de_prueba")
    # Con la variable del ensayo prendida tampoco: en un negocio real no vale nunca (test_seguridad.py).
    monkeypatch.setenv("MP_RESERVAS_TOKENS_DE_PRUEBA", "1")
    assert avisar(pago, mas(3)) == (200, "pago_de_prueba")
    with sesion() as s:  # probando con cuentas de prueba en el de demostración, sí
        s.get(Negocio, c.negocio).demo = True
        s.commit()
    assert avisar(pago, mas(4)) == (200, "confirmada")


def test_si_mercado_pago_no_responde_el_aviso_se_reintenta(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c.mp.fallas[("GET", "/v1/payments/")] = 503
    assert avisar(pago, mas(2)) == (200, None)
    [evento] = eventos()
    assert evento.procesado is None and en_base(publica.reserva_id).estado == "retenida"

    del c.mp.fallas[("GET", "/v1/payments/")]
    assert pagos_mp.tarea_periodica(ahora=mas(4))["avisos"] == 1
    assert en_base(publica.reserva_id).estado == "confirmada" and eventos()[0].resultado == "confirmada"


def test_si_mercado_pago_rechaza_el_token_al_consultar_se_renueva(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c.mp.tokens.clear()  # 401 con el token guardado; el refresh sigue valiendo
    assert avisar(pago, mas(2)) == (200, "confirmada")


def test_negocio_sin_cobro_no_puede_consultar_y_queda_registrado(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    pagos_mp.desconectar(c.negocio)
    assert avisar(pago, mas(2)) == (200, "sin_token")
    assert eventos()[0].resultado == "sin_token" and en_base(publica.reserva_id).estado == "retenida"


# --- D: pago tardío y pago doble ---


def test_pago_tardio_con_el_horario_libre_se_confirma(c):
    publica = reservar(c)
    assert reservas.vencer_retenidas(ahora=mas(16)) == 1
    assert en_base(publica.reserva_id).estado == "vencida" and "09:00" in libres(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)

    assert avisar(pago, mas(25)) == (200, "confirmada")

    assert en_base(publica.reserva_id).estado == "confirmada" and bloques_de(publica.reserva_id) == 6
    assert "09:00" not in libres(c) and avisos_al_negocio() == []


def test_pago_tardio_antes_de_que_corra_el_vencimiento(c):
    publica = reservar(c)  # retenida, con el plazo ya pasado pero todavía sin marcar vencida
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(20)) == (200, "confirmada")
    assert en_base(publica.reserva_id).estado == "confirmada" and bloques_de(publica.reserva_id) == 6


def test_pago_tardio_con_el_horario_ocupado_queda_sin_turno(c):
    publica = reservar(c)
    # Venció la retención y otra persona tomó el horario.
    otra = reservar(c, telefono="11 5555-0002", nombre="Otra Persona", servicio=c.control, ahora=mas(18))
    assert otra.estado == "confirmada" and en_base(publica.reserva_id).estado == "vencida"
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)

    assert avisar(pago, mas(25)) == (200, "pago_sin_turno")

    assert en_base(publica.reserva_id).estado == "vencida" and bloques_de(publica.reserva_id) == 0
    assert en_base(otra.reserva_id).estado == "confirmada" and bloques_de(otra.reserva_id) == 6
    assert pagos_de(publica.reserva_id) == [("pago_sin_turno", pago)]
    assert avisos_al_negocio() == [("pago_sin_turno", pago)]
    visto = reservas.ver_reserva(publica.reserva_id, TEL, ahora=mas(26))
    assert visto.sena_pagada is False and "el negocio, que ya fue avisado para devolverla" in visto.proximo_paso
    # El mismo aviso otra vez no anota ni avisa de nuevo.
    assert avisar(pago, mas(26))[1] == "ya_registrado" and len(avisos_al_negocio()) == 1


def test_pago_de_una_reserva_cancelada_queda_sin_turno(c):
    publica = reservar(c)
    reservas.cancelar_por_el_negocio(publica.reserva_id, ahora=mas(2))
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert avisar(pago, mas(5)) == (200, "pago_sin_turno")
    assert en_base(publica.reserva_id).estado == "cancelada" and avisos_al_negocio() == [("pago_sin_turno", pago)]


def test_pago_que_llega_cuando_el_turno_ya_empezo(c):
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    momento = bsas(LUNES, "9:10")
    c.mp.pagos[pago]["date_approved"] = momento.isoformat()  # pagado con el turno empezado, no solo avisado
    assert avisar(pago, momento) == (200, "pago_sin_turno")
    assert en_base(publica.reserva_id).estado != "confirmada"


def _reservar_las_nueve_sin_anticipacion(c, monkeypatch):
    """Lunes 8:50, con RESERVAS_ANTICIPACION_MINUTOS=0 (turnos «ya») y la retención de fábrica (15): se pide el turno
    de las 9:00."""
    monkeypatch.setenv("RESERVAS_ANTICIPACION_MINUTOS", "0")
    publica = pagos_mp.reservar(hid(c, "9:00"), "Ana Pérez", TEL, canal="claude", ahora=bsas(LUNES, "8:50"))
    assert publica.estado == "retenida" and publica.link_pago and publica.inicio == bsas(LUNES, "9:00")
    return publica


def test_la_retencion_y_el_link_no_pasan_el_inicio_del_turno(c, monkeypatch):
    """Un pago después del inicio nunca confirma, así que ni la retención ni el link prometen más allá del inicio."""
    publica = _reservar_las_nueve_sin_anticipacion(c, monkeypatch)

    [pedido] = c.mp.pedidos_a("POST", "/checkout/preferences")
    cobra_hasta = datetime.fromisoformat(json.loads(pedido.content)["expiration_date_to"])
    assert publica.vence == bsas(LUNES, "9:00")  # y no 9:05
    assert publica.pago_hasta == cobra_hasta == bsas(LUNES, "8:58")  # 2 minutos antes, como siempre
    assert "El turno queda retenido 10 minutos, hasta las 09:00" in publica.proximo_paso
    assert "El link cobra hasta las 08:58" in publica.proximo_paso
    assert en_base(publica.reserva_id).vence.astimezone(A.ZONA_HORARIA) == bsas(LUNES, "9:00")


def test_la_sena_pagada_dentro_del_plazo_del_link_no_queda_sin_turno(c, monkeypatch):
    publica = _reservar_las_nueve_sin_anticipacion(c, monkeypatch)
    a_tiempo = publica.pago_hasta - timedelta(minutes=1)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)

    assert avisar(pago, a_tiempo) == (200, "confirmada")

    assert en_base(publica.reserva_id).estado == "confirmada"
    assert pagos_de(publica.reserva_id) == [("aprobado", pago)] and avisos_al_negocio() == []


# --- Día 5, ronda 4: la seña pagada a tiempo cuyo aviso se procesa con el turno ya empezado ---


def test_la_sena_pagada_a_tiempo_con_el_aviso_procesado_despues_del_inicio_confirma(c, monkeypatch):
    """Lo que vale es cuándo se pagó, no cuándo se pudo consultar el pago: con anticipación de 10 minutos se reserva a
    las 8:45 el turno de las 9:00, se paga a las 8:57 (dentro del link) y Mercado Pago no contesta hasta las 9:01."""
    monkeypatch.setenv("RESERVAS_ANTICIPACION_MINUTOS", "10")
    publica = pagos_mp.reservar(hid(c, "9:00"), "Ana Pérez", TEL, canal="claude", ahora=bsas(LUNES, "8:45"))
    assert publica.estado == "retenida" and publica.pago_hasta == bsas(LUNES, "8:58")
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c.mp.pagos[pago]["date_approved"] = bsas(LUNES, "8:57").isoformat()

    c.mp.fallas[("GET", "/v1/payments/")] = 503
    assert avisar(pago, bsas(LUNES, "8:57")) == (200, None)
    del c.mp.fallas[("GET", "/v1/payments/")]
    assert pagos_mp.tarea_periodica(ahora=bsas(LUNES, "9:01"))["avisos"] == 1

    assert eventos()[0].resultado == "confirmada"
    assert en_base(publica.reserva_id).estado == "confirmada"
    assert pagos_de(publica.reserva_id) == [("aprobado", pago)]
    assert ("pago_sin_turno", pago) not in avisos_al_negocio()
    visto = reservas.ver_reserva(publica.reserva_id, TEL, ahora=bsas(LUNES, "9:02"))
    assert visto.estado == "confirmada" and "ya no estaba disponible" not in (visto.proximo_paso or "")


def test_la_sena_pagada_a_tiempo_no_confirma_si_otra_persona_tomo_el_horario(c):
    """Pagada antes de que venciera la retención, pero procesada cuando la reserva ya había vencido y otra persona
    había tomado el horario: no hay doble reserva, queda sin turno y se avisa al negocio (eso sí es cierto)."""
    publica = reservar(c)  # domingo 20:00, vence 20:15
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c.mp.pagos[pago]["date_approved"] = (AHORA + timedelta(minutes=10)).isoformat()
    otra = reservar(c, telefono="11 5555-0002", nombre="Beto Gómez", ahora=AHORA + timedelta(minutes=30))
    pago_de_otra = c.mp.nuevo_pago(cobrador=USUARIO, referencia=otra.reserva_id)
    assert avisar(pago_de_otra, AHORA + timedelta(minutes=31)) == (200, "confirmada")

    assert avisar(pago, bsas(LUNES, "9:05")) == (200, "pago_sin_turno")
    assert en_base(publica.reserva_id).estado != "confirmada"
    assert en_base(otra.reserva_id).estado == "confirmada"
    assert avisos_al_negocio() == [("pago_sin_turno", pago)]


def test_la_sena_pagada_a_tiempo_procesada_con_el_turno_ya_terminado_no_confirma(c):
    """Un turno que ya terminó no se confirma (el aviso llega después del fin): queda sin turno y decide el negocio."""
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c.mp.pagos[pago]["date_approved"] = (AHORA + timedelta(minutes=10)).isoformat()
    fin = en_base(publica.reserva_id).fin

    assert avisar(pago, fin + timedelta(minutes=1)) == (200, "pago_sin_turno")
    assert en_base(publica.reserva_id).estado != "confirmada"


# --- Día 5, ronda 5: la búsqueda periódica pasa por todas las páginas ---


@pytest.mark.parametrize("rechazados", [29, 31, 75])
def test_la_busqueda_periodica_encuentra_la_sena_aprobada_despues_de_muchos_rechazos(c, rechazados):
    """Con binary_mode cada intento rechazado queda como un pago con la misma referencia (un bot probando tarjetas,
    o errores de tipeo). Mercado Pago devuelve la búsqueda de a 30: la seña aprobada puede estar en otra página."""
    publica = reservar(c)
    for i in range(rechazados):
        rechazado = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id, estado="rejected")
        c.mp.pagos[rechazado]["date_created"] = f"2026-12-13T20:00:{i % 60:02d}.{i:03d}-03:00"
        c.mp.pagos[rechazado]["date_approved"] = None
    aprobado = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    c.mp.pagos[aprobado]["date_created"] = "2026-12-13T20:01:30.000-03:00"
    c.mp.pagos[aprobado]["date_approved"] = "2026-12-13T20:01:30.000-03:00"

    pagos_mp.tarea_periodica(ahora=mas(3))  # el aviso del pago aprobado no llegó

    assert en_base(publica.reserva_id).estado == "confirmada"
    assert pagos_de(publica.reserva_id) == [("aprobado", aprobado)]


def test_pago_doble_confirma_con_el_primero_y_anota_el_segundo(c):
    publica = reservar(c)
    primero = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    segundo = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)

    assert avisar(primero, mas(2)) == (200, "confirmada")
    assert avisar(segundo, mas(3)) == (200, "pago_doble")

    assert en_base(publica.reserva_id).estado == "confirmada"
    assert pagos_de(publica.reserva_id) == [("aprobado", primero), ("pago_doble", segundo)]
    assert avisos_al_negocio() == [("pago_doble", segundo)]
    assert avisar(segundo, mas(4))[1] == "ya_registrado" and len(avisos_al_negocio()) == 1
    # Aparecé no devuelve plata: nunca se le pide a Mercado Pago un reembolso ni un movimiento de dinero.
    assert all(p.method == "GET" or p.url.path in ("/oauth/token", "/checkout/preferences") for p in c.mp.pedidos)


def test_pago_doble_aunque_lleguen_a_la_vez(c):
    import threading

    publica = reservar(c)
    pagos = [c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id) for _ in range(3)]
    barrera, resultados = threading.Barrier(3), []

    def procesar(pago):
        barrera.wait()
        resultados.append(pagos_mp.procesar_pago(pago, USUARIO, ahora=mas(2)))

    hilos = [threading.Thread(target=procesar, args=(p,)) for p in pagos]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert sorted(resultados) == ["confirmada", "pago_doble", "pago_doble"]
    assert sorted(estado for estado, _ in pagos_de(publica.reserva_id)) == ["aprobado", "pago_doble", "pago_doble"]


# --- La búsqueda periódica: pagos cuyo aviso no llegó ---


def test_pago_sin_aviso_se_encuentra_con_la_busqueda(c):
    """Los pagos de prueba no avisan a la notification_url, y un aviso se puede perder (la API dormida, una firma que
    no valida): cada RESERVAS_MP_MINUTOS_TAREA minutos se buscan los pagos de las reservas que esperan su seña."""
    publica = reservar(c)
    sin_pagar = reservar(c, hora="10:00", telefono="11 5555-0002", nombre="Otra Persona")
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)

    assert pagos_mp.tarea_periodica(ahora=mas(3)) == {"renovados": 0, "cortes": 0, "avisos": 0, "conciliados": 1}

    assert en_base(publica.reserva_id).estado == "confirmada" and en_base(sin_pagar.reserva_id).estado == "retenida"
    busquedas = c.mp.pedidos_a("GET", "/v1/payments/search")
    assert sorted(b.url.params["external_reference"] for b in busquedas) == sorted(
        [publica.reserva_id, sin_pagar.reserva_id])
    assert pagos_de(publica.reserva_id) == [("aprobado", pago)]
    # La vuelta siguiente busca las dos (en la confirmada puede entrar un segundo pago con el mismo link), primero la
    # que espera su seña, pero no vuelve a consultar el pago que ya está anotado.
    consultas = len(c.mp.pedidos_a("GET", "/v1/payments/9"))
    assert pagos_mp.tarea_periodica(ahora=mas(5))["conciliados"] == 0
    assert [b.url.params["external_reference"] for b in c.mp.pedidos_a("GET", "/v1/payments/search")[2:]] == [
        sin_pagar.reserva_id, publica.reserva_id]
    assert len(c.mp.pedidos_a("GET", "/v1/payments/9")) == consultas


def test_la_busqueda_no_confirma_con_un_pago_de_otra_referencia(c, monkeypatch):
    publica = reservar(c)
    otra = reservar(c, hora="10:00", telefono="11 5555-0002", nombre="Otra Persona")
    pago_de_otra = c.mp.nuevo_pago(cobrador=USUARIO, referencia=otra.reserva_id)
    # Una búsqueda que devolviera un pago de otra referencia (no se confía en el filtro).
    monkeypatch.setattr(mp_api, "buscar_pagos", lambda token, referencia: [c.mp.pagos[pago_de_otra]])
    pagos_mp.tarea_periodica(ahora=mas(3))
    assert en_base(publica.reserva_id).estado == "retenida"
    assert en_base(otra.reserva_id).estado == "confirmada"  # el pago es de esa, y esa se confirma


def test_la_busqueda_encuentra_un_pago_tardio_sin_turno(c):
    publica = reservar(c)
    reservar(c, telefono="11 5555-0002", nombre="Otra Persona", servicio=c.control, ahora=mas(18))
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    assert pagos_mp.tarea_periodica(ahora=mas(20))["conciliados"] == 1
    assert pagos_de(publica.reserva_id) == [("pago_sin_turno", pago)]


# --- Regla 8: nada secreto en los logs ---


def test_los_tokens_y_claves_no_salen_en_logs_ni_en_errores(c, cliente, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    errores = []

    def anotar_error(funcion, *args, **kwargs):
        try:
            return funcion(*args, **kwargs)
        except Exception as error:  # noqa: BLE001
            errores.append(f"{type(error).__name__}: {error!r} {error}")
            return None

    # Una reserva con link, renovando el token en el medio (401), y su pago avisado.
    c.mp.tokens.clear()
    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    avisar(pago, mas(2))
    # Avisos con firma mala, ts viejo y montos que no coinciden.
    avisar(pago, mas(2), secreto="otra")
    avisar(pago, mas(2), ts="1")
    otra = reservar(c, hora="10:00", telefono="11 5555-0002", nombre="Otra Persona")
    avisar(c.mp.nuevo_pago(cobrador=USUARIO, referencia=otra.reserva_id, monto=1), mas(3))
    # Una conexión que falla, una renovación que falla y Mercado Pago caído al crear un link.
    link = cliente.post(f"/api/reservas/admin/negocios/{c.negocio}/mercadopago/conexion",
                        headers={"X-Clave": CONFIG["ADMIN_CLAVE"]}).json()["link"]
    code, state = c.mp.autorizar(link, USUARIO)
    c.mp.fallas[("POST", "/oauth/token")] = (400, "invalid_grant")
    cliente.get("/api/reservas/mp/oauth/vuelta", params={"code": code, "state": state})
    anotar_error(pagos_mp.token_para_cobrar, c.negocio, ahora=AHORA + timedelta(days=200))
    c.mp.fallas.clear()
    c.mp.fallas[("POST", "/checkout/preferences")] = "red"
    anotar_error(reservar, c, hora="11:00", telefono="11 5555-0003")
    anotar_error(mp_api.ver_pago, mp_api.TokenDelNegocio(c.negocio, USUARIO, "APP_USR-suelto"), "123")

    secretos = [*c.mp.emitidos, *(CONFIG[k] for k in ("MP_RESERVAS_CLIENT_SECRET", "MP_RESERVAS_WEBHOOK_SECRET",
                                                      "RESERVAS_CLAVE_CIFRADO", "ADMIN_CLAVE"))]
    verificadores = [json.loads(p.content).get("code_verifier") for p in c.mp.pedidos_a("POST", "/oauth/token")]
    secretos += [v for v in verificadores if v]
    assert len(secretos) > 8
    # Lo que escribe el cliente de prueba (hace de navegador y de Mercado Pago) no es log de la API: se deja afuera. El
    # log de accesos del servidor tapa el code (test_el_log_de_accesos_tapa_el_code).
    nuestros = [r for r in caplog.records if not (r.name.startswith("httpx") and "testserver" in r.getMessage())]
    texto = "\n".join(f"{r.getMessage()} {r.args}" for r in nuestros) + "\n".join(errores)
    filtrados = [s for s in secretos if s in texto]
    assert filtrados == []
    # Tampoco el cuerpo de un pago: solo ids y resultados.
    assert "transaction_amount" not in texto and "external_reference" not in texto and "payer" not in texto
    assert "Bearer" not in texto
    assert any("aviso de Mercado Pago con firma inválida" in r.getMessage() for r in caplog.records)  # sí hay logs


def test_el_log_de_accesos_tapa_el_code(c):
    import app.main  # noqa: F401  (registra el módulo y su filtro)
    from app.reservas import SinCodigoEnElLog

    acceso = logging.getLogger("uvicorn.access")
    assert any(isinstance(filtro, SinCodigoEnElLog) for filtro in acceso.filters)
    registro = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                                 ("203.0.113.9:1", "GET", "/api/reservas/mp/oauth/vuelta?code=TG-123&state=a.b.c",
                                  "1.1", 200), None)
    assert SinCodigoEnElLog().filter(registro)
    assert registro.getMessage() == '203.0.113.9:1 - "GET /api/reservas/mp/oauth/vuelta?(oculto) HTTP/1.1" 200'
    otro = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                             ("203.0.113.9:1", "GET", "/api/reservas/negocios?zona=CABA", "1.1", 200), None)
    SinCodigoEnElLog().filter(otro)
    assert "zona=CABA" in otro.getMessage()


@pytest.mark.parametrize("direccion", ["/api/reservas/mp/oauth/vuelta/?code=TG-123&state=a.b.c",
                                       "/api/reservas/mp/oauth/vuelta//?code=TG-123&state=a.b.c"])
def test_el_log_de_accesos_tapa_el_code_tambien_con_barra_final(direccion):
    """Ronda 3: con MP_RESERVAS_REDIRECT_URI cargada con «/» al final, Mercado Pago vuelve a «…/vuelta/?code=…»;
    la app responde 307 a la dirección sin barra y el log de accesos escribía la primera con el code y el state."""
    from app.reservas import SinCodigoEnElLog

    registro = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                                 ("203.0.113.9:1", "GET", direccion, "1.1", 307), None)
    assert SinCodigoEnElLog().filter(registro)
    assert "TG-123" not in registro.getMessage() and "a.b.c" not in registro.getMessage()
    assert "(oculto)" in registro.getMessage()


def test_dos_avisos_iguales_a_la_vez_se_guardan_una_vez(c):
    import threading

    publica = reservar(c)
    pago = c.mp.nuevo_pago(cobrador=USUARIO, referencia=publica.reserva_id)
    query, encabezados, cuerpo = armar_aviso(pago, momento=AHORA, aviso_id=777)
    barrera, resultados = threading.Barrier(3), []

    def recibir():
        barrera.wait()
        try:
            resultados.append(pagos_mp.recibir_aviso(query=query, encabezados=encabezados, cuerpo=cuerpo, ahora=AHORA))
        except reservas.BaseOcupada:
            resultados.append((503, None))  # SQLite ocupada: Mercado Pago reintenta (Postgres espera y no pasa)

    hilos = [threading.Thread(target=recibir) for _ in range(3)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    guardados = [evento for estado, evento in resultados if evento]
    assert len(guardados) == 1 and len(eventos()) == 1
    assert all(estado in (200, 503) for estado, _ in resultados)


def test_un_pago_repetido_que_choca_en_la_base_es_ya_registrado(c):
    """Si dos procesos anotan el mismo pago a la vez, el UNIQUE de mp_payment_id decide y el segundo ve «ya_registrado»
    (no un error interno)."""
    publica = reservar(c)
    with sesion() as s:
        s.add(Pago(reserva_id=publica.reserva_id, negocio_id=c.negocio, monto=5000, estado="aprobado",
                   mp_payment_id="4242"))
        s.commit()
    with sesion() as s:
        s.add(Pago(reserva_id=publica.reserva_id, negocio_id=c.negocio, monto=5000, estado="pago_doble",
                   mp_payment_id="4242"))
        with pytest.raises(reservas._PagoRepetido):
            reservas._guardar_pago(s)
