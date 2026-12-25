"""El código aparte para ver y cancelar una reserva (día 4).

- Es un secreto de 32 caracteres (letras, números, «-» y «_»: 24 bytes al azar, 192 bits) que vale para una sola
  reserva de un solo negocio. Con él la persona ve y cancela su turno sin el teléfono.
- En la base va solo su huella (res_accesos), nunca el código: ni en la base, ni en el log, ni en una respuesta de la
  API. La huella es un sha256 de «res_acceso|negocio|reserva|código»: atada a esa reserva y ese negocio, un código no
  sirve para otra aunque alguien mueva filas. Va sin clave del servidor: con 192 bits no hay fuerza bruta posible, y
  así anda aunque falte RESERVAS_CLAVE_CIFRADO (un negocio sin seña no la necesita).
- Vence cuando termina el turno. Una reserva puede tener varios códigos vivos: el que generó la web al reservar y el
  de cada mail de confirmación.
- El link para confirmar una espera de la lista (espera.confirmar) usa un código igual, con su huella en
  res_espera_codigos: solo sirve para eso.
- Quién lo genera: el navegador de la persona, en la web (lo manda al reservar y la API guarda solo la huella), y el
  envío del mail de confirmación (lo arma, guarda la huella y recién después manda el mail). Nunca un agente por MCP.
"""

import hashlib
import hmac
import re
import secrets
from datetime import datetime

from sqlalchemy import select, update

from .disponibilidad import DatoInvalido
from .modelos import Acceso, CodigoDeEspera, Reserva

LARGO = 32
_FORMA = re.compile(r"[A-Za-z0-9_-]{%d}" % LARGO)
# «cambio» es el código que arma la página del link que manda el negocio para mover un turno (reprogramar.py): ese link
# sale de la agenda del dueño, así que lo que se abre con ese código va sin los datos de la persona.
ORIGENES = ("web", "mail", "cambio")
SIN_LA_PERSONA = "cambio"

MAL_FORMADO = (f"El código para ver y cancelar tiene {LARGO} letras, números, guiones o guiones bajos: copialo tal "
               "cual del link o del mail.")
# Para cancelar sin el código (arreglos del 18/12/2026): además de explicar el código, qué hacer sin él.
SIN_EL_CODIGO = ("Si la persona no tiene el código, no se puede cancelar desde acá: que se comunique con el negocio (su "
                 "teléfono viene en negocio.telefono, en ver_reserva o en ver_servicios), que cancela el turno desde su "
                 "panel. No se canceló nada.")
# No promete el mail: sale solo si la reserva tiene recibe_codigo (dejó su email y el negocio manda mails).
SIN_CODIGO_PARA_CANCELAR = ("Para cancelar hace falta el código para ver y cancelar: está en el link que le dio la "
                            "página web al reservar o, si la reserva tiene recibe_codigo en true (lo dice ver_reserva), "
                            "le llegó por mail cuando el turno quedó confirmado. " + SIN_EL_CODIGO)
# Un código al azar de 32 caracteres casi nunca tiene menos de 12 distintos (1 en 10^13). Por debajo es una constante o
# una secuencia: se adivina, y el camino por código no cuenta intentos fallidos.
MINIMO_DISTINTOS = 12
DEBIL = ("El código para ver y cancelar tiene que ser al azar (24 bytes del generador del sistema, en base64 para URL): "
         "este se adivina.")


def nuevo() -> str:
    """Un código nuevo: 24 bytes al azar del sistema, en base64 para URL (32 caracteres)."""
    return secrets.token_urlsafe(24)


def tiene_forma(codigo: object) -> bool:
    return isinstance(codigo, str) and _FORMA.fullmatch(codigo) is not None


def validar_formato(codigo: object) -> str:
    """El código tal cual, si tiene la forma de uno. Si no, DatoInvalido (no dice nada de ninguna reserva)."""
    if not tiene_forma(codigo):
        raise DatoInvalido(MAL_FORMADO)
    return codigo


def validar_para_registrar(codigo: object) -> str:
    """Lo mismo que validar_formato y, además, que no sea un código que se adivina (lo eligió quien reserva)."""
    codigo = validar_formato(codigo)
    if len(set(codigo)) < MINIMO_DISTINTOS:
        raise DatoInvalido(DEBIL)
    return codigo


def huella(negocio_id: str, reserva_id: str, codigo: str) -> str:
    return hashlib.sha256(f"res_acceso|{negocio_id}|{reserva_id}|{codigo}".encode()).hexdigest()


def guardar(s, reserva: Reserva, codigo: str, origen: str) -> None:
    """Anota la huella del código en la transacción de quien llama. Vence cuando termina el turno."""
    if origen not in ORIGENES:
        raise ValueError(f"origen desconocido: {origen!r}")
    validar_para_registrar(codigo)
    s.add(Acceso(reserva_id=reserva.id, negocio_id=reserva.negocio_id, huella=huella(reserva.negocio_id, reserva.id,
                                                                                    codigo),
                 origen=origen, vence=reserva.fin))


def extender(s, reserva_ids: list[str], vence: datetime) -> None:
    """Los códigos de esas reservas pasan a vencer en ese momento. Lo usa reprogramar.py: el código con el que se
    reservó sigue abriendo el turno, que ahora termina a otra hora, hasta que termina el turno nuevo."""
    if reserva_ids:
        s.execute(update(Acceso).where(Acceso.reserva_id.in_(reserva_ids)).values(vence=vence)
                  .execution_options(synchronize_session=False))


_ABIERTA_SIN_LA_PERSONA = "res_sin_la_persona"  # en Session.info


def verificar(s, reserva: Reserva, codigo: str, momento: datetime) -> str:
    """«ok» si el código es de esta reserva y no venció, «vencido» si es de esta reserva pero ya terminó el turno, «no»
    si no es de esta reserva. Se compara cada huella en tiempo constante.

    Si el código que vale es de los que no muestran a la persona (SIN_LA_PERSONA), la sesión queda marcada: todo lo
    que se responda en esa transacción va sin el nombre, el teléfono ni el email (sin_la_persona, que mira
    reservas._publicar). Se marca acá, donde se mira el código, para que ningún camino que lo acepte se lo saltee."""
    buscada = huella(reserva.negocio_id, reserva.id, codigo).encode()
    resultado = "no"
    for guardada, vence, origen in s.execute(select(Acceso.huella, Acceso.vence, Acceso.origen)
                                             .where(Acceso.reserva_id == reserva.id)):
        if hmac.compare_digest(guardada.encode(), buscada):
            if vence > momento:
                if origen == SIN_LA_PERSONA:
                    s.info[_ABIERTA_SIN_LA_PERSONA] = True
                return "ok"
            resultado = "vencido"
    return resultado


def sin_la_persona(s) -> bool:
    """¿En esta transacción se aceptó un código de los que no muestran los datos de la persona?"""
    return bool(s.info.get(_ABIERTA_SIN_LA_PERSONA))


# --- El código para confirmar una espera de la lista ---


def _huella_de_espera(espera_id: str, codigo: str) -> str:
    return hashlib.sha256(f"res_espera|{espera_id}|{codigo}".encode()).hexdigest()


def guardar_de_espera(s, espera_id: str, codigo: str, vence: datetime) -> None:
    """Anota la huella del código que lleva el mail para confirmar una espera, en la transacción de quien llama."""
    s.add(CodigoDeEspera(espera_id=espera_id, huella=_huella_de_espera(espera_id, codigo), vence=vence))


def verificar_de_espera(s, espera_id: str, codigo: str, momento: datetime) -> str:
    """Como verificar: «ok», «vencido» o «no», para el código de una espera."""
    buscada = _huella_de_espera(espera_id, codigo).encode()
    resultado = "no"
    for guardada, vence in s.execute(select(CodigoDeEspera.huella, CodigoDeEspera.vence)
                                     .where(CodigoDeEspera.espera_id == espera_id)):
        if hmac.compare_digest(guardada.encode(), buscada):
            if vence > momento:
                return "ok"
            resultado = "vencido"
    return resultado
