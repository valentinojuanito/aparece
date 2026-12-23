"""Con qué se entra a la agenda externa de un negocio: guardado cifrado, como los tokens de Mercado Pago (regla 8), y qué
es allá cada servicio (res_agenda_vinculos)."""

import json

from sqlalchemy import select

from app.reservas.agendas.base import Conexion, Vinculo
from app.reservas.cifrado import cifrar, descifrar
from app.reservas.modelos import Negocio, VinculoDeAgenda

_PARA = "agendas"  # otra subclave que la de los tokens de Mercado Pago


def cifrada(datos: dict[str, str]) -> str:
    """Levanta SinClave si falta RESERVAS_CLAVE_CIFRADO: nunca se guarda en claro."""
    return cifrar(json.dumps(datos, ensure_ascii=False, sort_keys=True), para=_PARA)


def vinculos(s, negocio_id: str) -> tuple[Vinculo, ...]:
    filas = s.scalars(select(VinculoDeAgenda).where(VinculoDeAgenda.negocio_id == negocio_id)
                      .order_by(VinculoDeAgenda.creado, VinculoDeAgenda.id)).all()
    return tuple(Vinculo(servicio_id=f.servicio_id, recurso_id=f.recurso_id, id_externo=f.id_externo) for f in filas)


def leer(s, negocio: Negocio) -> Conexion:
    """Levanta SinClave o ClaveDistinta si no se puede descifrar."""
    datos = json.loads(descifrar(negocio.agenda_conexion_cifrada, para=_PARA)) \
        if negocio.agenda_conexion_cifrada else {}
    return Conexion(negocio_id=negocio.id, datos=datos, vinculos=vinculos(s, negocio.id))
