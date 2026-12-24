"""Punto A del día 3: el negocio conecta SU Mercado Pago por OAuth (con PKCE). Sus tokens se guardan cifrados, se
renuevan antes de vencer, y si no se pueden renovar el negocio queda «sin cobro» en vez de romper.

Mercado Pago está simulado (mp_falso.py): ningún test lo llama de verdad.
"""

import base64
import hashlib
import json
import threading
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import catalogo, cifrado, disponibilidad, mp_api, pagos_mp
from app.reservas.disponibilidad import NoExiste
from app.reservas.modelos import ZONA_HORARIA, Aviso, ConexionMP, Negocio
from app.reservas.pagos_mp import FaltaConfigurar, SinCobro

from . import ayudas as A
from .ayudas import AHORA
from .mp_falso import CONFIG, conectar

USUARIO = "123456789"
OTRO_USUARIO = "987654321"
SEIS_MESES = timedelta(seconds=15552000)
CLAVE = {"X-Clave": CONFIG["ADMIN_CLAVE"]}


@pytest.fixture()
def n(mp, monkeypatch):
    """Dos negocios sin Mercado Pago, el simulado listo y el reloj quieto el domingo 13/12/2026 a las 20:00."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    with sesion() as s:
        uno = A.negocio(s, "Consultorio Sonrisas")
        otro = A.negocio(s, "Estética Luna")
        A.servicio(s, uno, "Consulta", 30, sena=5000)
        s.commit()
    return SimpleNamespace(mp=mp, uno=uno.id, otro=otro.id)


def negocio(negocio_id) -> Negocio:
    with sesion() as s:
        return s.get(Negocio, negocio_id)


def avisos_de(negocio_id) -> list[str]:
    with sesion() as s:
        return list(s.scalars(select(Aviso.tipo).where(Aviso.negocio_id == negocio_id).order_by(Aviso.creado)))


def pedidos_de_token(mp) -> list[dict]:
    return [mp.cuerpo(p) for p in mp.pedidos_a("POST", "/oauth/token")]


def parametros(link: str) -> dict[str, str]:
    return {clave: valores[0] for clave, valores in parse_qs(urlparse(link).query).items()}


# --- Conectar ---


def test_conexion_completa_con_pkce(n):
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA)
    assert link.negocio_id == n.uno and link.vence == (AHORA + timedelta(minutes=60)).astimezone(ZONA_HORARIA)
    assert link.link.startswith("https://auth.mercadopago.com/authorization?")
    datos = parametros(link.link)
    assert {clave: datos[clave] for clave in ("client_id", "response_type", "platform_id", "redirect_uri",
                                               "code_challenge_method")} == {
        "client_id": CONFIG["MP_RESERVAS_CLIENT_ID"], "response_type": "code", "platform_id": "mp",
        "redirect_uri": CONFIG["MP_RESERVAS_REDIRECT_URI"], "code_challenge_method": "S256"}
    assert len(datos["code_challenge"]) == 43 and datos["state"].count(".") == 2
    assert CONFIG["MP_RESERVAS_CLIENT_SECRET"] not in link.link

    code, state = n.mp.autorizar(link.link, USUARIO)
    vuelta = pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA + timedelta(minutes=5))

    assert (vuelta.estado_http, vuelta.titulo) == (200, "Mercado Pago conectado")
    assert USUARIO in vuelta.texto and "Consultorio Sonrisas" in vuelta.texto and "offline_access" not in vuelta.texto
    [canje] = pedidos_de_token(n.mp)
    assert set(canje) == {"client_id", "client_secret", "grant_type", "code", "redirect_uri", "code_verifier"}
    assert canje["grant_type"] == "authorization_code" and canje["code"] == code
    assert canje["redirect_uri"] == CONFIG["MP_RESERVAS_REDIRECT_URI"]
    desafio = base64.urlsafe_b64encode(hashlib.sha256(canje["code_verifier"].encode()).digest()).decode().rstrip("=")
    assert desafio == datos["code_challenge"]
    assert canje["code_verifier"] not in link.link  # el verificador nunca viaja en el link

    guardado = negocio(n.uno)
    [token] = list(n.mp.tokens)
    assert guardado.mp_user_id == USUARIO
    assert guardado.mp_token_vence == AHORA + timedelta(minutes=5) + SEIS_MESES
    # Cifrados: en la base no está el token, pero se lee con la clave.
    assert token not in guardado.mp_access_token_cifrado and cifrado.descifrar(guardado.mp_access_token_cifrado) == token
    assert cifrado.descifrar(guardado.mp_refresh_token_cifrado).startswith("TG-")
    with sesion() as s:
        assert s.scalars(select(ConexionMP.resultado)).all() == ["conectada"]
    assert avisos_de(n.uno) == ["mp_conectado"] and avisos_de(n.otro) == []

    estado = pagos_mp.estado_de_cobro(n.uno)
    assert (estado.conectado, estado.toma_senas, estado.mp_user_id, estado.faltan_variables) == (True, True, USUARIO, [])
    assert estado.aviso == "Toma señas con su Mercado Pago."
    assert not negocio(n.otro).mp_user_id  # el otro negocio no se tocó


def test_sin_pkce_si_se_apaga_y_tokens_de_prueba(n, monkeypatch):
    monkeypatch.setenv("MP_RESERVAS_PKCE", "0")
    monkeypatch.setenv("MP_RESERVAS_TOKENS_DE_PRUEBA", "1")
    with sesion() as s:  # las credenciales de prueba son solo para el de demostración
        s.get(Negocio, n.uno).demo = True
        s.commit()
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    assert "code_challenge" not in parametros(link)
    code, state = n.mp.autorizar(link, USUARIO)
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 200
    [canje] = pedidos_de_token(n.mp)
    assert "code_verifier" not in canje and canje["test_token"] == "true"


def test_un_negocio_real_nunca_se_conecta_con_credenciales_de_prueba(n, monkeypatch):
    """Si MP_RESERVAS_TOKENS_DE_PRUEBA queda prendida después del ensayo, un negocio real se conecta igual con
    credenciales de verdad: con las de prueba, sus turnos se confirmaban con tarjetas de prueba, que son públicas."""
    monkeypatch.setenv("MP_RESERVAS_TOKENS_DE_PRUEBA", "1")
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(link, USUARIO)
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 200
    [canje] = pedidos_de_token(n.mp)
    assert "test_token" not in canje
    assert negocio(n.uno).mp_user_id == USUARIO


def test_la_direccion_de_autorizacion_se_puede_cambiar_solo_por_una_de_mercado_pago(n, monkeypatch):
    monkeypatch.setenv("MP_RESERVAS_AUTORIZACION", "https://auth.mercadopago.com.ar/authorization")
    assert pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link.startswith("https://auth.mercadopago.com.ar/authorization?")
    monkeypatch.setenv("MP_RESERVAS_AUTORIZACION", "https://otro-sitio.example/authorization")
    assert pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link.startswith("https://auth.mercadopago.com/authorization?")


@pytest.mark.parametrize("cambiar", [
    lambda state: None,
    lambda state: "",
    lambda state: "cualquier-cosa",
    lambda state: state + "x",
    lambda state: state[:-1] + ("A" if state[-1] != "A" else "B"),  # firma tocada
    lambda state: "0" * 32 + state[32:],  # otro id
    lambda state: state.split(".")[0] + "." + str(int(state.split(".")[1]) + 3600) + "." + state.split(".")[2],  # más plazo
])
def test_state_invalido(n, cambiar):
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(link, USUARIO)
    vuelta = pagos_mp.recibir_vuelta(code=code, state=cambiar(state), ahora=AHORA)
    assert (vuelta.estado_http, vuelta.titulo) == (400, "Este link no es válido")
    assert pedidos_de_token(n.mp) == [] and not negocio(n.uno).mp_user_id
    # El link de verdad sigue sirviendo: un state inventado no lo gasta.
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 200


def test_el_state_de_un_negocio_no_conecta_la_cuenta_a_otro(n):
    """El state no lleva el negocio: lo saca de la base, y la firma lo ata a ese negocio. Firmado para otro, no vale."""
    link_otro = pagos_mp.link_de_conexion(n.otro, ahora=AHORA).link
    code, state = n.mp.autorizar(link_otro, USUARIO)
    nonce, epoch, _firma = state.split(".")
    falsificado = f"{nonce}.{epoch}.{cifrado.firmar('oauth', nonce, n.uno, epoch)}"
    assert pagos_mp.recibir_vuelta(code=code, state=falsificado, ahora=AHORA).titulo == "Este link no es válido"

    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 200
    assert negocio(n.otro).mp_user_id == USUARIO and negocio(n.uno).mp_user_id is None


def test_state_firmado_con_otra_clave_no_vale(n, monkeypatch):
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(link, USUARIO)
    monkeypatch.setenv("RESERVAS_CLAVE_CIFRADO", "otra-clave-larga-de-prueba-para-cifrar-tokens-98765")
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).titulo == "Este link no es válido"


def test_state_vencido(n):
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(link, USUARIO)
    vuelta = pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA + timedelta(minutes=60))
    assert (vuelta.estado_http, vuelta.titulo) == (400, "Este link venció")
    assert pedidos_de_token(n.mp) == [] and not negocio(n.uno).mp_user_id


def test_state_reusado(n):
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(link, USUARIO)
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 200
    otra = pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA + timedelta(minutes=1))
    assert (otra.estado_http, otra.titulo) == (400, "Este link ya se usó")
    # Ni con un code nuevo de otra cuenta: el state ya se gastó.
    code_ajeno, _ = n.mp.autorizar(link, OTRO_USUARIO)
    assert pagos_mp.recibir_vuelta(code=code_ajeno, state=state, ahora=AHORA).titulo == "Este link ya se usó"
    assert len(pedidos_de_token(n.mp)) == 1 and negocio(n.uno).mp_user_id == USUARIO


def test_dos_vueltas_a_la_vez_canjean_una_sola(n):
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(link, USUARIO)
    barrera, resultados = threading.Barrier(4), []

    def volver():
        barrera.wait()
        resultados.append(pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).titulo)

    hilos = [threading.Thread(target=volver) for _ in range(4)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert sorted(resultados) == ["Este link ya se usó"] * 3 + ["Mercado Pago conectado"]
    assert len(pedidos_de_token(n.mp)) == 1


def test_pedir_un_link_nuevo_anula_el_anterior(n):
    viejo = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    nuevo = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(viejo, USUARIO)
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).titulo == "Este link ya se usó"
    code, state = n.mp.autorizar(nuevo, USUARIO)
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 200


def test_el_duenio_no_da_el_permiso(n):
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    _code, state = n.mp.autorizar(link, USUARIO)
    vuelta = pagos_mp.recibir_vuelta(code=None, state=state, error="access_denied", ahora=AHORA)
    assert (vuelta.estado_http, vuelta.titulo) == (200, "No se conectó Mercado Pago")
    assert pedidos_de_token(n.mp) == [] and not negocio(n.uno).mp_user_id
    with sesion() as s:
        assert s.scalars(select(ConexionMP.resultado)).all() == ["rechazada"]


@pytest.mark.parametrize("falla", [(400, "invalid_grant"), (400, "invalid_client"), 500, "red"])
def test_mercado_pago_no_canjea_el_code(n, falla):
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(link, USUARIO)
    n.mp.fallas[("POST", "/oauth/token")] = falla
    vuelta = pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA)
    assert (vuelta.estado_http, vuelta.titulo) == (502, "No se pudo conectar")
    assert not negocio(n.uno).mp_user_id and avisos_de(n.uno) == []
    with sesion() as s:
        assert s.scalars(select(ConexionMP.resultado)).all() == ["error"]


@pytest.mark.parametrize("respuesta", [
    {"access_token": "APP_USR-1", "refresh_token": "TG-1", "expires_in": 15552000},  # sin user_id
    {"access_token": "APP_USR-1", "user_id": 123, "expires_in": 15552000},  # sin refresh token
    {"access_token": "APP_USR-1", "refresh_token": "TG-1", "user_id": "12a", "expires_in": 15552000},
    {"access_token": "APP_USR-1", "refresh_token": "TG-1", "user_id": 123, "expires_in": "mucho"},
])
def test_respuesta_incompleta_al_canjear(n, monkeypatch, respuesta):
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(link, USUARIO)
    monkeypatch.setattr(mp_api, "canjear_code", lambda **_: respuesta)
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).estado_http == 502
    assert not negocio(n.uno).mp_user_id


def test_avisa_si_falta_el_permiso_para_renovar(n):
    n.mp.scope = "read write"
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(link, USUARIO)
    vuelta = pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA)
    assert vuelta.estado_http == 200 and "offline_access" in vuelta.texto


@pytest.mark.parametrize("variable", ["MP_RESERVAS_CLIENT_ID", "MP_RESERVAS_CLIENT_SECRET", "MP_RESERVAS_REDIRECT_URI",
                                      "RESERVAS_CLAVE_CIFRADO"])
def test_sin_una_variable_no_hay_link_y_el_error_la_nombra(n, monkeypatch, variable):
    monkeypatch.delenv(variable)
    with pytest.raises(FaltaConfigurar) as error:
        pagos_mp.link_de_conexion(n.uno, ahora=AHORA)
    assert variable in str(error.value)
    assert not any(valor in str(error.value) for valor in CONFIG.values())


def test_la_vuelta_tiene_que_ser_https(n, monkeypatch):
    monkeypatch.setenv("MP_RESERVAS_REDIRECT_URI", "http://reservas.aparece.test/api/reservas/mp/oauth/vuelta")
    with pytest.raises(FaltaConfigurar, match="MP_RESERVAS_REDIRECT_URI"):
        pagos_mp.link_de_conexion(n.uno, ahora=AHORA)


def test_link_para_un_negocio_que_no_existe(n):
    with pytest.raises(NoExiste):
        pagos_mp.link_de_conexion("no-existe", ahora=AHORA)


def test_sin_variables_el_modulo_arranca_y_el_estado_dice_que_falta(n, monkeypatch):
    for variable in ("MP_RESERVAS_CLIENT_ID", "MP_RESERVAS_CLIENT_SECRET", "MP_RESERVAS_REDIRECT_URI",
                     "MP_RESERVAS_WEBHOOK_SECRET", "RESERVAS_CLAVE_CIFRADO"):
        monkeypatch.delenv(variable)
    estado = pagos_mp.estado_de_cobro(n.uno)
    assert estado.conectado is False and estado.toma_senas is False
    assert estado.faltan_variables == ["MP_RESERVAS_CLIENT_ID", "MP_RESERVAS_CLIENT_SECRET", "MP_RESERVAS_REDIRECT_URI",
                                       "MP_RESERVAS_WEBHOOK_SECRET", "RESERVAS_CLAVE_CIFRADO"]
    assert estado.aviso.startswith("No toma señas: falta configurar MP_RESERVAS_CLIENT_ID")


# --- Renovar el token ---


def token_guardado(negocio_id) -> str:
    return cifrado.descifrar(negocio(negocio_id).mp_access_token_cifrado)


def test_lejos_de_vencer_no_se_renueva(n):
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    token = pagos_mp.token_para_cobrar(n.uno, ahora=AHORA + timedelta(days=140))
    assert token.valor == token_guardado(n.uno) and token.mp_user_id == USUARIO
    assert len(pedidos_de_token(n.mp)) == 1  # solo el canje del code
    assert "valor" not in repr(token) and token.valor not in repr(token)


def test_se_renueva_antes_de_vencer_y_el_refresh_se_usa_una_vez(n):
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    viejo, refresh_viejo = token_guardado(n.uno), cifrado.descifrar(negocio(n.uno).mp_refresh_token_cifrado)
    momento = AHORA + timedelta(days=151)  # le quedan 29 días

    token = pagos_mp.token_para_cobrar(n.uno, ahora=momento)

    renovacion = pedidos_de_token(n.mp)[-1]
    assert renovacion == {"client_id": CONFIG["MP_RESERVAS_CLIENT_ID"], "client_secret": CONFIG["MP_RESERVAS_CLIENT_SECRET"],
                          "grant_type": "refresh_token", "refresh_token": refresh_viejo}
    assert token.valor != viejo and token.valor == token_guardado(n.uno)
    assert cifrado.descifrar(negocio(n.uno).mp_refresh_token_cifrado) != refresh_viejo
    assert negocio(n.uno).mp_token_vence == momento + SEIS_MESES
    # Ya renovado, no se vuelve a renovar.
    pagos_mp.token_para_cobrar(n.uno, ahora=momento + timedelta(days=1))
    assert len(pedidos_de_token(n.mp)) == 2


def test_token_vencido_se_renueva_al_usarlo(n):
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    viejo = token_guardado(n.uno)
    token = pagos_mp.token_para_cobrar(n.uno, ahora=AHORA + timedelta(days=200))
    assert token.valor != viejo and catalogo.mp_conectado(negocio(n.uno))


@pytest.mark.parametrize("permiso", ["invalid_grant", "expired_grant"])
def test_token_vencido_y_renovacion_fallida_deja_al_negocio_sin_cobro(n, permiso):
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    n.mp.fallas[("POST", "/oauth/token")] = (400, permiso)

    with pytest.raises(SinCobro) as error:
        pagos_mp.token_para_cobrar(n.uno, ahora=AHORA + timedelta(days=181))

    assert str(error.value) == pagos_mp.SIN_COBRO
    guardado = negocio(n.uno)
    assert guardado.mp_access_token_cifrado is None and guardado.mp_refresh_token_cifrado is None
    assert guardado.mp_user_id == USUARIO  # para reconocer sus avisos de pagos viejos
    assert avisos_de(n.uno) == ["mp_conectado", "mp_sin_cobro"]
    assert catalogo.ver_servicios(n.uno).toma_senas is False
    assert pagos_mp.estado_de_cobro(n.uno).aviso == "No toma señas: el negocio todavía no conectó su Mercado Pago."


def test_si_no_deja_renovar_pero_el_token_vale_sigue_cobrando_y_pide_reconectar(n):
    """invalid_grant con el access token todavía vigente: puede ser que la respuesta de una renovación anterior se
    perdió (Mercado Pago ya gastó el refresh token). Se sigue con el token de ahora hasta que vence y se le pide al
    negocio que vuelva a conectar; si el permiso de verdad se quitó, Mercado Pago rechaza ese token en el primer uso
    y ahí queda sin cobro (test_mp_sena: test_permiso_quitado_queda_sin_cobro_en_el_primer_uso)."""
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    vigente = token_guardado(n.uno)
    n.mp.fallas[("POST", "/oauth/token")] = (400, "invalid_grant")

    assert pagos_mp.token_para_cobrar(n.uno, ahora=AHORA + timedelta(days=160)).valor == vigente

    guardado = negocio(n.uno)
    assert guardado.mp_refresh_token_cifrado is None and catalogo.mp_conectado(guardado)
    assert avisos_de(n.uno) == ["mp_conectado", "mp_reconectar"]
    estado = pagos_mp.estado_de_cobro(n.uno)
    assert estado.toma_senas is True and estado.aviso == (
        "Toma señas, pero Mercado Pago no dejó renovar el permiso: el negocio tiene que volver a conectar su Mercado "
        "Pago antes del 11/06/2027 a las 19:15 o deja de tomar señas.")  # vence a las 20:00; corta 15 + 30 minutos antes
    # Ya sin refresh, no se vuelve a pedir a Mercado Pago (ni se repite el aviso) mientras vale.
    pedidos = len(pedidos_de_token(n.mp))
    assert pagos_mp.token_para_cobrar(n.uno, ahora=AHORA + timedelta(days=170)).valor == vigente
    assert len(pedidos_de_token(n.mp)) == pedidos and avisos_de(n.uno) == ["mp_conectado", "mp_reconectar"]
    # Cuando vence, la tarea periódica lo deja sin cobro y avisa.
    pagos_mp.tarea_periodica(ahora=AHORA + timedelta(days=181))
    assert not catalogo.mp_conectado(negocio(n.uno))
    assert avisos_de(n.uno) == ["mp_conectado", "mp_reconectar", "mp_sin_cobro"]
    with pytest.raises(SinCobro):
        pagos_mp.token_para_cobrar(n.uno, ahora=AHORA + timedelta(days=181))
    # Volver a conectar lo deja como nuevo.
    del n.mp.fallas[("POST", "/oauth/token")]
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA + timedelta(days=182))
    assert negocio(n.uno).mp_refresh_token_cifrado and pagos_mp.estado_de_cobro(n.uno).aviso == (
        "Toma señas con su Mercado Pago.")


@pytest.mark.parametrize("falla", [500, 429, "red", (400, "invalid_client"), (401, "unauthorized_client")])
def test_renovacion_fallida_por_un_problema_pasajero_o_nuestro_no_borra_nada(n, falla):
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    vigente = token_guardado(n.uno)
    n.mp.fallas[("POST", "/oauth/token")] = falla

    # Todavía vale: se sigue usando.
    assert pagos_mp.token_para_cobrar(n.uno, ahora=AHORA + timedelta(days=160)).valor == vigente
    # Ya vencido: no se cobra, pero tampoco se borra el permiso.
    with pytest.raises(SinCobro):
        pagos_mp.token_para_cobrar(n.uno, ahora=AHORA + timedelta(days=181))
    assert catalogo.mp_conectado(negocio(n.uno)) and avisos_de(n.uno) == ["mp_conectado"]

    del n.mp.fallas[("POST", "/oauth/token")]
    assert pagos_mp.token_para_cobrar(n.uno, ahora=AHORA + timedelta(days=181)).valor != vigente


def test_respuesta_incompleta_al_renovar_no_borra_nada(n, monkeypatch):
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    monkeypatch.setattr(mp_api, "renovar", lambda **_: {"access_token": "APP_USR-nuevo"})
    assert pagos_mp.token_para_cobrar(n.uno, ahora=AHORA + timedelta(days=160)).valor == token_guardado(n.uno)
    assert catalogo.mp_conectado(negocio(n.uno))


def test_renovaciones_a_la_vez_usan_el_refresh_una_sola_vez(n):
    """El refresh token es de un solo uso: si dos lo usaran a la vez, el segundo fallaría y dejaría sin cobro."""
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    momento = AHORA + timedelta(days=151)
    barrera, tokens = threading.Barrier(5), []

    def pedir():
        barrera.wait()
        tokens.append(pagos_mp.token_para_cobrar(n.uno, ahora=momento).valor)

    hilos = [threading.Thread(target=pedir) for _ in range(5)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert len(pedidos_de_token(n.mp)) == 2  # el canje y UNA renovación
    assert len(tokens) == 5 and set(tokens) == {token_guardado(n.uno)}
    assert avisos_de(n.uno) == ["mp_conectado"]


def test_la_tarea_periodica_renueva_los_que_vencen_pronto(n):
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    conectar(n.mp, n.otro, OTRO_USUARIO, ahora=AHORA + timedelta(days=60))
    assert pagos_mp.tarea_periodica(ahora=AHORA + timedelta(days=100))["renovados"] == 0
    assert pagos_mp.tarea_periodica(ahora=AHORA + timedelta(days=155))["renovados"] == 1  # solo el primero
    assert negocio(n.uno).mp_token_vence == AHORA + timedelta(days=155) + SEIS_MESES


# --- Desconectar ---


def test_desconectar_borra_los_tokens(n):
    conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    pendiente = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link

    estado = pagos_mp.desconectar(n.uno)

    assert (estado.conectado, estado.toma_senas, estado.mp_user_id) == (False, False, USUARIO)
    guardado = negocio(n.uno)
    assert (guardado.mp_access_token_cifrado, guardado.mp_refresh_token_cifrado, guardado.mp_token_vence) == (None,) * 3
    with pytest.raises(SinCobro):
        pagos_mp.token_para_cobrar(n.uno, ahora=AHORA)
    # Un link pedido antes de desconectar ya no sirve.
    code, state = n.mp.autorizar(pendiente, USUARIO)
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA).titulo == "Este link ya se usó"
    with pytest.raises(NoExiste):
        pagos_mp.desconectar("no-existe")


# Día 5, ronda 5: lo que pasa en el panel mientras la vuelta del OAuth está canjeando el code (fuera de la base).


def _vuelta_con_algo_en_el_medio(n, monkeypatch, en_el_medio, *, ya_conectado=False):
    if ya_conectado:
        conectar(n.mp, n.uno, USUARIO, ahora=AHORA)
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA)
    code, state = n.mp.autorizar(link.link, USUARIO)
    original = mp_api.canjear_code

    def canje_lento(**kwargs):
        datos = original(**kwargs)
        monkeypatch.setattr(mp_api, "canjear_code", original)  # una sola vez
        en_el_medio()  # mientras Mercado Pago responde
        return datos

    monkeypatch.setattr(mp_api, "canjear_code", canje_lento)
    return pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA + timedelta(minutes=5))


@pytest.mark.parametrize("ya_conectado", [False, True])
def test_desconectar_mientras_se_canjea_el_code_corta_la_conexion(n, monkeypatch, ya_conectado):
    estados = []
    vuelta = _vuelta_con_algo_en_el_medio(
        n, monkeypatch, lambda: estados.append(pagos_mp.desconectar(n.uno, ahora=AHORA + timedelta(minutes=5))),
        ya_conectado=ya_conectado)

    assert not estados[0].conectado  # el panel dijo que el permiso se cortó: queda cortado
    assert not catalogo.mp_conectado(negocio(n.uno))
    assert vuelta.titulo == "No se conectó Mercado Pago" and "link nuevo" in vuelta.texto
    with sesion() as s:
        assert s.scalars(select(ConexionMP.resultado)).all().count("reemplazada") == 1


def test_un_link_nuevo_pedido_mientras_se_canjea_el_code_anula_la_vuelta_vieja(n, monkeypatch):
    nuevos = []
    vuelta = _vuelta_con_algo_en_el_medio(
        n, monkeypatch, lambda: nuevos.append(pagos_mp.link_de_conexion(n.uno, ahora=AHORA + timedelta(minutes=5))))

    assert vuelta.titulo == "No se conectó Mercado Pago" and not catalogo.mp_conectado(negocio(n.uno))
    # El link nuevo sí sirve.
    code, state = n.mp.autorizar(nuevos[0].link, USUARIO)
    assert pagos_mp.recibir_vuelta(code=code, state=state, ahora=AHORA + timedelta(minutes=6)).titulo == \
        "Mercado Pago conectado"
    assert catalogo.mp_conectado(negocio(n.uno))


def test_sin_nada_en_el_medio_la_vuelta_conecta_igual(n, monkeypatch):
    vuelta = _vuelta_con_algo_en_el_medio(n, monkeypatch, lambda: None)
    assert vuelta.titulo == "Mercado Pago conectado" and catalogo.mp_conectado(negocio(n.uno))


# --- Por la API: la vuelta y el panel ---


def test_conectar_ver_y_desconectar_por_la_api(n, cliente):
    respuesta = cliente.post(f"/api/reservas/admin/negocios/{n.uno}/mercadopago/conexion", headers=CLAVE)
    assert respuesta.status_code == 200
    link = respuesta.json()["link"]
    assert respuesta.json()["vence"] == "2026-12-13T21:00:00-03:00"

    code, state = n.mp.autorizar(link, USUARIO)
    pagina = cliente.get("/api/reservas/mp/oauth/vuelta", params={"code": code, "state": state})
    assert pagina.status_code == 200 and "Mercado Pago conectado" in pagina.text
    assert pagina.headers["cache-control"] == "no-store" and pagina.headers["referrer-policy"] == "no-referrer"
    assert pagina.headers["content-type"].startswith("text/html")
    otra = cliente.get("/api/reservas/mp/oauth/vuelta", params={"code": code, "state": state})
    assert otra.status_code == 400 and "Este link ya se usó" in otra.text

    estado = cliente.get(f"/api/reservas/admin/negocios/{n.uno}/mercadopago", headers=CLAVE).json()
    assert estado["conectado"] is True and estado["mp_user_id"] == USUARIO
    assert estado["token_vence"] == "2027-06-11T20:00:00-03:00"

    avisos = cliente.get("/api/reservas/admin/avisos", params={"negocio_id": n.uno}, headers=CLAVE).json()
    assert [a["tipo"] for a in avisos] == ["mp_conectado"] and "Mercado Pago" in avisos[0]["texto"]

    borrado = cliente.delete(f"/api/reservas/admin/negocios/{n.uno}/mercadopago", headers=CLAVE)
    assert borrado.status_code == 200 and borrado.json()["conectado"] is False

    # Ninguna respuesta lleva un token ni una clave.
    for texto in (respuesta.text, pagina.text, json.dumps(estado), json.dumps(avisos), borrado.text):
        assert not any(secreto in texto for secreto in [*n.mp.tokens, CONFIG["MP_RESERVAS_CLIENT_SECRET"],
                                                        CONFIG["RESERVAS_CLAVE_CIFRADO"]])


def test_el_panel_pide_la_clave(n, cliente, monkeypatch):
    ruta = f"/api/reservas/admin/negocios/{n.uno}/mercadopago"
    assert cliente.get(ruta).status_code == 401
    assert cliente.get(ruta, headers={"X-Clave": "otra"}).status_code == 401
    assert cliente.post(ruta + "/conexion").status_code == 401
    assert cliente.delete(ruta).status_code == 401
    assert cliente.get("/api/reservas/admin/avisos").status_code == 401
    monkeypatch.delenv("ADMIN_CLAVE")
    respuesta = cliente.get(ruta, headers={"X-Clave": ""})
    assert respuesta.status_code == 503 and "ADMIN_CLAVE" in respuesta.json()["detail"]


@pytest.mark.parametrize("clave", ["verano2026", "x" * 31])
def test_con_una_admin_clave_corta_el_panel_de_reservas_no_abre(n, cliente, monkeypatch, clave):
    """Ronda 3 de la revisión del día 5: la misma ADMIN_CLAVE se prueba sin tope en /api/acceso (el panel de
    siempre), así que una clave elegida a mano se puede adivinar ahí y usar acá, donde decide en qué cuenta se cobran
    las señas. Con menos de 32 caracteres el panel de reservas no abre ni con la clave correcta. Dice que hay que
    revisar ADMIN_CLAVE, sin decir si falta o si es corta (revisión de seguridad del 24/12): eso queda en el log."""
    monkeypatch.setenv("ADMIN_CLAVE", clave)
    ruta = f"/api/reservas/admin/negocios/{n.uno}/mercadopago"
    for respuesta in (cliente.post(ruta + "/conexion", headers={"X-Clave": clave}),
                      cliente.get(ruta, headers={"X-Clave": clave}),
                      cliente.delete(ruta, headers={"X-Clave": clave}),
                      cliente.get("/api/reservas/admin/avisos", headers={"X-Clave": clave}),
                      cliente.get("/api/reservas/admin/envios", headers={"X-Clave": clave}),
                      cliente.post("/api/reservas/admin/reservas/r_no_existe/cancelacion", headers={"X-Clave": clave})):
        assert respuesta.status_code == 503
        assert "ADMIN_CLAVE" in respuesta.json()["detail"] and "32" not in respuesta.json()["detail"]
        assert clave not in respuesta.text
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(ConexionMP)) == 0  # no se pidió ningún link de conexión


def test_con_una_admin_clave_de_32_caracteres_el_panel_abre(n, cliente, monkeypatch):
    clave = "y" * 32
    monkeypatch.setenv("ADMIN_CLAVE", clave)
    assert cliente.get("/api/reservas/admin/avisos", headers={"X-Clave": clave}).status_code == 200
    assert cliente.get("/api/reservas/admin/avisos", headers={"X-Clave": "y" * 31}).status_code == 401


def test_el_panel_dice_que_variable_falta_y_que_negocio_no_existe(n, cliente, monkeypatch):
    assert cliente.post("/api/reservas/admin/negocios/no-existe/mercadopago/conexion", headers=CLAVE).status_code == 404
    assert cliente.get("/api/reservas/admin/negocios/no-existe/mercadopago", headers=CLAVE).status_code == 404
    monkeypatch.delenv("MP_RESERVAS_CLIENT_SECRET")
    respuesta = cliente.post(f"/api/reservas/admin/negocios/{n.uno}/mercadopago/conexion", headers=CLAVE)
    assert respuesta.status_code == 503 and "MP_RESERVAS_CLIENT_SECRET" in respuesta.json()["detail"]


def test_la_pagina_de_vuelta_escapa_lo_que_carga_el_negocio(n, cliente):
    with sesion() as s:
        s.get(Negocio, n.uno).nombre = "<script>alert(1)</script> & Cía"
        s.commit()
    link = pagos_mp.link_de_conexion(n.uno, ahora=AHORA).link
    code, state = n.mp.autorizar(link, USUARIO)
    pagina = cliente.get("/api/reservas/mp/oauth/vuelta", params={"code": code, "state": state})
    assert pagina.status_code == 200
    # limpiar() saca los < > del nombre y la página escapa el resto (&).
    assert "<script>" not in pagina.text and "«scriptalert(1)/script &amp; Cía»" in pagina.text


def test_la_vuelta_con_un_state_inventado_por_la_api(n, cliente):
    pagina = cliente.get("/api/reservas/mp/oauth/vuelta", params={"code": "TG-x", "state": "a.b.c"})
    assert pagina.status_code == 400 and "Este link no es válido" in pagina.text
    assert pedidos_de_token(n.mp) == []
