"""Cifrado de los tokens de Mercado Pago de cada negocio y firmas internas (regla 8).

Todo sale de una sola variable, RESERVAS_CLAVE_CIFRADO: un texto al azar de 32 caracteres o más (por ejemplo, el que
da `python -c "import secrets; print(secrets.token_urlsafe(48))"`). De ella se derivan claves distintas con HKDF:
una para cifrar los tokens (Fernet: AES con autenticación), otra para firmar el state de OAuth y otra para el
code_verifier de PKCE. Así, si alguna vez se filtrara una firma, no dice nada de la clave que cifra.

Si la variable falta o es corta, el módulo arranca igual: lo que necesita cifrar o firmar levanta SinClave, con un
texto que dice qué variable falta (nunca su valor). Si la variable cambia, los tokens guardados no se pueden
descifrar (ClaveDistinta): no se borran, por si se vuelve a poner la clave de antes.
"""

import base64
import hashlib
import hmac
import os

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

VARIABLE = "RESERVAS_CLAVE_CIFRADO"
LARGO_MINIMO = 32


class SinClave(Exception):
    """Falta RESERVAS_CLAVE_CIFRADO (o es demasiado corta)."""


class ClaveDistinta(Exception):
    """Un texto cifrado con otra clave (cambió RESERVAS_CLAVE_CIFRADO) o dañado."""


def _secreto() -> bytes:
    valor = (os.getenv(VARIABLE) or "").strip()
    if not valor:
        raise SinClave(f"Falta la variable {VARIABLE}: sin ella no se pueden guardar ni leer los tokens de Mercado Pago.")
    if len(valor) < LARGO_MINIMO:
        raise SinClave(f"La variable {VARIABLE} tiene que tener al menos {LARGO_MINIMO} caracteres al azar.")
    return valor.encode()


def hay_clave() -> bool:
    try:
        _secreto()
    except SinClave:
        return False
    return True


def _subclave(para: str) -> bytes:
    """32 bytes derivados de la clave para un solo uso («tokens», «firmas:oauth», «pkce»)."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=f"aparece-reservas:{para}".encode()).derive(_secreto())


def cifrar(texto: str, *, para: str = "tokens") -> str:
    """«para»: los tokens de Mercado Pago o, con otra subclave, las conexiones de agenda (agendas/conexion.py)."""
    return Fernet(base64.urlsafe_b64encode(_subclave(para))).encrypt(texto.encode()).decode()


def descifrar(guardado: str, *, para: str = "tokens") -> str:
    try:
        return Fernet(base64.urlsafe_b64encode(_subclave(para))).decrypt(guardado.encode()).decode()
    except (InvalidToken, ValueError):
        raise ClaveDistinta("No se pudo descifrar un token guardado: ¿cambió RESERVAS_CLAVE_CIFRADO?") from None


def _mensaje(datos: tuple[str, ...]) -> bytes:
    # Cada dato con su largo adelante: «a|b» + «c» y «a» + «b|c» no dan el mismo mensaje.
    return b"".join(f"{len(d.encode())}:".encode() + d.encode() for d in datos)


def firmar(para: str, *datos: str) -> str:
    """HMAC-SHA256 de los datos, con la subclave de «para». En base64 para URL, sin relleno."""
    firma = hmac.new(_subclave(f"firmas:{para}"), _mensaje(datos), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(firma).decode().rstrip("=")


def firma_valida(firma: str, para: str, *datos: str) -> bool:
    if not firma:
        return False
    try:
        esperada = firmar(para, *datos)
    except SinClave:
        return False
    return hmac.compare_digest(esperada.encode(), firma.encode())


def verificador_pkce(nonce: str) -> str:
    """El code_verifier de PKCE de un intento de conexión: sale del nonce y de la clave, así no se guarda en la base.

    43 caracteres de base64 para URL (32 bytes), lo que pide el RFC 7636.
    """
    crudo = hmac.new(_subclave("pkce"), nonce.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(crudo).decode().rstrip("=")


def desafio_pkce(verificador: str) -> str:
    """code_challenge con el método S256: BASE64URL(SHA256(code_verifier)), sin relleno."""
    return base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).decode().rstrip("=")
