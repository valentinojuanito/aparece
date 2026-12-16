"""Cifrado de los tokens de Mercado Pago y firma del state de OAuth (regla 8)."""

import pytest

from app.reservas import cifrado

CLAVE = "una-clave-larga-de-prueba-para-cifrar-tokens-0123456789"


@pytest.fixture()
def con_clave(monkeypatch):
    monkeypatch.setenv("RESERVAS_CLAVE_CIFRADO", CLAVE)


def test_cifrar_y_descifrar_vuelve_al_mismo_texto_sin_que_se_vea_adentro(con_clave):
    token = "APP_USR-1234567890-121626-abcdef0123456789abcdef0123456789-241983636"
    guardado = cifrado.cifrar(token)
    assert token not in guardado and "APP_USR" not in guardado
    assert cifrado.descifrar(guardado) == token
    # Dos veces el mismo token dan textos distintos: no se puede saber si dos negocios tienen el mismo.
    assert cifrado.cifrar(token) != guardado


def test_sin_clave_no_se_cifra_y_el_error_lo_dice(monkeypatch):
    monkeypatch.delenv("RESERVAS_CLAVE_CIFRADO", raising=False)
    assert not cifrado.hay_clave()
    with pytest.raises(cifrado.SinClave, match="RESERVAS_CLAVE_CIFRADO"):
        cifrado.cifrar("algo")


def test_una_clave_corta_cuenta_como_que_no_hay(monkeypatch):
    monkeypatch.setenv("RESERVAS_CLAVE_CIFRADO", "corta")
    assert not cifrado.hay_clave()
    with pytest.raises(cifrado.SinClave, match="32 caracteres"):
        cifrado.cifrar("algo")


def test_con_otra_clave_no_se_puede_descifrar(con_clave, monkeypatch):
    guardado = cifrado.cifrar("APP_USR-secreto")
    monkeypatch.setenv("RESERVAS_CLAVE_CIFRADO", CLAVE + "-otra")
    with pytest.raises(cifrado.ClaveDistinta) as error:
        cifrado.descifrar(guardado)
    assert "APP_USR" not in str(error.value) and guardado not in str(error.value)


def test_la_firma_depende_de_cada_dato_y_de_la_clave(con_clave, monkeypatch):
    firma = cifrado.firmar("oauth", "negocio-1", "nonce", "1700000000")
    assert cifrado.firma_valida(firma, "oauth", "negocio-1", "nonce", "1700000000")
    assert not cifrado.firma_valida(firma, "oauth", "negocio-2", "nonce", "1700000000")
    assert not cifrado.firma_valida(firma, "oauth", "negocio-1", "nonce", "1700000001")
    # Los datos van separados sin ambigüedad: «a|b» + «c» no firma igual que «a» + «b|c».
    assert cifrado.firmar("oauth", "a|b", "c") != cifrado.firmar("oauth", "a", "b|c")
    assert not cifrado.firma_valida("", "oauth", "negocio-1", "nonce", "1700000000")
    monkeypatch.setenv("RESERVAS_CLAVE_CIFRADO", CLAVE + "-otra")
    assert not cifrado.firma_valida(firma, "oauth", "negocio-1", "nonce", "1700000000")


def test_las_subclaves_son_distintas_entre_si(con_clave):
    """La clave que firma el state no es la que cifra los tokens ni la que arma el code_verifier de PKCE."""
    assert cifrado.firmar("oauth", "x") != cifrado.firmar("pkce", "x")
    verificador = cifrado.verificador_pkce("nonce")
    assert verificador == cifrado.verificador_pkce("nonce")
    assert verificador != cifrado.verificador_pkce("otro")
    # RFC 7636: entre 43 y 128 caracteres de [A-Za-z0-9-._~].
    assert 43 <= len(verificador) <= 128
    assert all(c.isalnum() or c in "-._~" for c in verificador)
