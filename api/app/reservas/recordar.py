"""«Recordar»: el WhatsApp con el recordatorio de un turno ya escrito, para que el dueño lo mande desde su celular.

- Aparecé no manda nada: arma un link de wa.me y el dueño lo lee, lo cambia si quiere y lo manda él.
- El teléfono y el nombre de pila salen solo en esa redirección, de a un turno por vez y con la llave del dueño. La
  agenda sigue mostrando la inicial (el teléfono solo, también con «Ver teléfono»: ver_telefono.py). Ni el teléfono ni el nombre van en un error o en el log.
- El link del mensaje deja VER el turno (con el teléfono), no cancelarlo: el código no se puede rearmar, porque de él se
  guarda solo la huella. Si no puede ir, la persona responde el mensaje.
- En un demo va sin número y con un nombre inventado: ahí puede haber reservado cualquiera, con su teléfono de verdad.
- Con RESERVAS_SOLO_DEMO cerrado anda solo en los negocios de prueba.

Se guarda cuándo se tocó (Reserva.recordatorio_abierto), no el texto ni si se mandó: eso no lo sabemos.
Nada de esto confirma, cobra ni cancela.
"""

from datetime import datetime, timedelta
from urllib.parse import quote

from . import reservas
from .ajustes import solo_demo
from .clientes import normalizar_telefono
from .disponibilidad import DatoInvalido, NoExiste
from .mensajes import _sin_links, link_para_ver
from .modelos import ZONA_HORARIA, Negocio, Reserva, Servicio

# Con menos que esto por delante ya no sirve recordarlo.
ANTES = timedelta(hours=1)
LARGO_NOMBRE = 40
# Con esto termina siempre el mensaje (lo eligió Valentino): no se cancela desde el link, se responde.
FINAL = "Si no podés venir, respondé este mensaje y lo pasamos a otro día."
_NO_SE_PUEDE = "Solo se recuerda un turno confirmado de hoy o de mañana, y si falta más de una hora."
_SIN_TELEFONO = ("No pudimos armar el WhatsApp: el teléfono que dejó la persona no es un celular de Argentina válido. "
                 "Miralo con «Ver teléfono» en ese turno.")


def cuando(reserva: Reserva, momento: datetime) -> str | None:
    """«hoy» o «mañana», en días de Argentina. None si el turno es de otro día."""
    dias = (reserva.inicio.astimezone(ZONA_HORARIA).date() - momento.astimezone(ZONA_HORARIA).date()).days
    return {0: "hoy", 1: "mañana"}.get(dias)


def _es_momento(reserva: Reserva, momento: datetime) -> bool:
    return (reserva.estado == "confirmada" and cuando(reserva, momento) is not None
            and reserva.inicio - momento > ANTES)


def se_puede(reserva: Reserva, negocio: Negocio, momento: datetime) -> bool:
    return (not negocio.demo and (bool(negocio.prueba) or not solo_demo()) and _es_momento(reserva, momento))


def _texto(nombre: str, servicio: str, negocio: str, reserva: Reserva, momento: datetime, ver: str | None = None) -> str:
    hora = reserva.inicio.astimezone(ZONA_HORARIA).strftime("%H:%M")
    link = f" Podés verlo acá, con el teléfono con el que reservaste: {ver}" if ver else ""
    return (f"Hola{' ' + nombre if nombre else ''}, te recordamos tu turno de {_sin_links(servicio)} en "
            f"{_sin_links(negocio)} {cuando(reserva, momento)} a las {hora}.{link} {FINAL}")


def ejemplo(reserva: Reserva, servicio: str, negocio: Negocio, momento: datetime) -> str | None:
    """Para la agenda de un demo: abre WhatsApp sin número y con un nombre inventado. None si no toca recordarlo."""
    if not negocio.demo or not _es_momento(reserva, momento):
        return None
    texto = _texto("Ana", servicio, negocio.nombre, reserva, momento)
    return "https://wa.me/?text=" + quote(
        f"(Ejemplo de un negocio de demostración, con datos inventados.) {texto}", safe="")


def preparar(reserva_id: object, *, negocio_id: str) -> str:
    """El link de wa.me para recordar ese turno, y anota que se tocó. Solo la llama la ruta de la agenda del dueño.

    Errores: NoExiste (también si es de otro negocio), TransicionInvalida (no toca recordarlo), DatoInvalido (el teléfono
    no sirve; sin repetirlo).
    """
    momento = reservas._ahora()
    with reservas._transaccion() as s:
        reserva = reservas._tomar(s, reserva_id)
        if reserva is None or reserva.negocio_id != negocio_id:
            raise NoExiste("No encontramos esa reserva en tu agenda.")
        negocio = s.get(Negocio, negocio_id)
        if negocio.demo:
            raise reservas.TransicionInvalida("En un negocio de demostración el recordatorio es solo un ejemplo.")
        if not se_puede(reserva, negocio, momento):
            raise reservas.TransicionInvalida(
                _NO_SE_PUEDE if negocio.prueba or not solo_demo() else "Los recordatorios todavía no están habilitados.")
        try:
            numero = normalizar_telefono(reserva.cliente_telefono).removeprefix("+")
        except DatoInvalido:
            raise DatoInvalido(_SIN_TELEFONO) from None
        nombre = next(iter(_sin_links(reserva.cliente_nombre).split()), "")[:LARGO_NOMBRE]
        texto = _texto(nombre, reserva.nombre_del(s.get(Servicio, reserva.servicio_id)), negocio.nombre, reserva,
                       momento, link_para_ver(reserva.id))
        reserva.recordatorio_abierto = momento
        s.commit()
    return f"https://wa.me/{numero}?text={quote(texto, safe='')}"
