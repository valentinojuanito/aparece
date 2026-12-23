"""Qué agenda usa un negocio, con qué se entra y qué es allá cada servicio: lo carga Aparecé con X-Clave (regla 8: lo que
se guarda de la conexión no vuelve nunca en una respuesta, ni siquiera en un error)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import delete, func, select, update

from app.reservas import disponibilidad, reservas
from app.reservas.agendas import conexion, flujo, fuentes
from app.reservas.cifrado import SinClave
from app.reservas.disponibilidad import DatoInvalido, NoExiste, es_id
from app.reservas.modelos import Negocio, Recurso, Reserva, Servicio, VinculoDeAgenda
from app.reservas.textos import limpiar

LARGO_CAMPO, LARGO_ID = 2000, 200


class _Datos(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DatosDeVinculo(_Datos):
    servicio_id: str = Field(max_length=64)
    recurso_id: str | None = Field(None, max_length=64, description="Solo si ese profesional tiene allá uno propio. null: "
                                                                    "vale para todos los que no tengan uno.")
    id_externo: str = Field(min_length=1, max_length=LARGO_ID, description="El id del servicio o del calendario, allá.")


class DatosDeAgenda(_Datos):
    fuente: str = Field(max_length=20, description="«propia» o el nombre de una agenda externa.")
    conexion: dict[str, SecretStr] | None = Field(None, description="Con qué se entra. null: la que ya estaba guardada.")
    vinculos: list[DatosDeVinculo] = Field(default_factory=list, max_length=500,
                                           description="Todos: los que no vienen se sacan.")


class VinculoDelPanel(BaseModel):
    servicio_id: str
    recurso_id: str | None
    id_externo: str


class SinVincular(BaseModel):
    servicio_id: str
    nombre: str


class AgendaDelPanel(BaseModel):
    fuente: str
    fuentes: list[str] = Field(description="Las agendas que hay.")
    en_uso: bool = Field(description="true si sus horarios ya dependen de la agenda externa. Con RESERVAS_SOLO_DEMO "
                                     "cerrado, un negocio real sigue con la propia aunque tenga otra cargada.")
    conectada: bool = Field(description="true si hay una conexión guardada. Lo que se guardó no se muestra nunca.")
    campos_de_conexion: list[str] = Field(description="Lo que pide esa agenda para entrar.")
    vinculos: list[VinculoDelPanel]
    servicios_sin_vincular: list[SinVincular] = Field(description="Con una agenda externa, estos no se pueden reservar.")
    por_revisar: int = Field(description="Turnos confirmados que en la agenda externa ya no están o se movieron.")


_NO_EXISTE = "No existe ese negocio."


def _negocio(s, negocio_id: object, *, para_cambiar: bool = False) -> Negocio:
    if not es_id(negocio_id):
        raise NoExiste(_NO_EXISTE)
    consulta = select(Negocio).where(Negocio.id == negocio_id)
    negocio = s.scalars(consulta.with_for_update() if para_cambiar else consulta).first()
    if negocio is None:
        raise NoExiste(_NO_EXISTE)
    return negocio


def _publicar(s, negocio: Negocio, momento: datetime) -> AgendaDelPanel:
    vinculos = conexion.vinculos(s, negocio.id)
    vinculados = {v.servicio_id for v in vinculos}
    propia = negocio.fuente_agenda == fuentes.POR_DEFECTO
    servicios = [] if propia else s.scalars(select(Servicio).where(
        Servicio.negocio_id == negocio.id, Servicio.activo.is_(True)).order_by(Servicio.orden, Servicio.id)).all()
    agenda = fuentes.FUENTES.get(negocio.fuente_agenda)
    por_revisar = s.scalar(select(func.count()).select_from(Reserva).where(
        *flujo._confirmadas_por_venir(negocio.id, momento), Reserva.agenda_revisar.is_not(None)))
    return AgendaDelPanel(
        fuente=negocio.fuente_agenda, fuentes=list(fuentes.FUENTES), en_uso=fuentes.externa(negocio),
        conectada=negocio.agenda_conexion_cifrada is not None,
        campos_de_conexion=list(agenda.campos_de_conexion) if agenda else [],
        vinculos=[VinculoDelPanel(servicio_id=v.servicio_id, recurso_id=v.recurso_id, id_externo=v.id_externo)
                  for v in vinculos],
        servicios_sin_vincular=[SinVincular(servicio_id=sv.id, nombre=limpiar(sv.nombre)) for sv in servicios
                                if sv.id not in vinculados], por_revisar=por_revisar)


def ver(negocio_id: object, *, ahora: datetime | None = None) -> AgendaDelPanel:
    with reservas._transaccion(escribe=False) as s:
        return _publicar(s, _negocio(s, negocio_id), ahora or disponibilidad._ahora())


def guardar(negocio_id: object, datos: DatosDeAgenda, *, ahora: datetime | None = None) -> AgendaDelPanel:
    """Deja la agenda del negocio como dicen los datos. Errores: NoExiste; DatoInvalido (sin repetir lo que se mandó);
    TransicionInvalida si pasa a otra externa con turnos por venir anotados en la de ahora, o si justo se está anotando uno.

    - Volver a la propia se puede siempre: es la salida si la externa dejó de andar. Los turnos siguen en pie acá, y lo que
      quedó anotado allá no se toca.
    - Con una conexión nueva, las reservas dejan de tener el id de allá (puede ser otra cuenta). La conciliación reconoce
      cada turno por su número de reserva si es la misma cuenta, o lo anota en la nueva."""
    momento = ahora or disponibilidad._ahora()
    if datos.fuente not in fuentes.FUENTES:
        raise DatoInvalido(f"No hay ninguna agenda con ese nombre. Las que hay: {', '.join(fuentes.FUENTES)}.")
    propia = datos.fuente == fuentes.POR_DEFECTO
    campos = fuentes.la(datos.fuente).campos_de_conexion
    nueva = None
    if datos.conexion is not None:
        en_claro = {campo: valor.get_secret_value().strip() for campo, valor in datos.conexion.items()}
        if propia or set(en_claro) != set(campos) or not all(0 < len(v) <= LARGO_CAMPO for v in en_claro.values()):
            raise DatoInvalido("La conexión tiene que traer estos campos, y ninguno vacío: " + ", ".join(campos) + "."
                               if campos else "Esa agenda no lleva conexión.")
        try:
            nueva = conexion.cifrada(en_claro)
        except SinClave as error:
            raise DatoInvalido(str(error)) from None
    if propia and datos.vinculos:
        raise DatoInvalido("La agenda propia no lleva vínculos: los servicios ya son los del puente.")
    pares = [(v.servicio_id, v.recurso_id) for v in datos.vinculos]
    if len(set(pares)) != len(pares):
        raise DatoInvalido("Hay dos vínculos para el mismo servicio y el mismo profesional.")
    with reservas._transaccion() as s:
        negocio = _negocio(s, negocio_id, para_cambiar=True)
        cambia = datos.fuente != negocio.fuente_agenda
        if not propia and campos and nueva is None and (cambia or negocio.agenda_conexion_cifrada is None):
            raise DatoInvalido("Falta la conexión: " + ", ".join(campos) + ".")
        if (cambia or nueva is not None) and s.scalar(select(Reserva.id).where(
                Reserva.negocio_id == negocio.id, Reserva.agenda_en_uso > momento).limit(1)) is not None:
            raise reservas.TransicionInvalida("En este momento se está anotando un turno en la agenda de ahora: probá de "
                                              "nuevo en un par de minutos.")
        if cambia and not propia and s.scalar(select(Reserva.id).where(
                Reserva.negocio_id == negocio.id, Reserva.id_externo_agenda.is_not(None),
                Reserva.fin > momento).limit(1)) is not None:
            raise reservas.TransicionInvalida("Hay turnos por venir anotados en la agenda de ahora: para pasar a otra, "
                                              "primero volvé a la propia.")
        servicios = set(s.scalars(select(Servicio.id).where(Servicio.negocio_id == negocio.id)))
        recursos = set(s.scalars(select(Recurso.id).where(Recurso.negocio_id == negocio.id)))
        if any(sv not in servicios or (rec is not None and rec not in recursos) for sv, rec in pares):
            raise DatoInvalido("Un vínculo nombra un servicio o un profesional que no es de ese negocio.")
        if cambia or nueva is not None:
            negocio.agenda_cursor = None  # el de otra agenda, o de otra cuenta, no sirve
            # Los ids tampoco. Con otra cuenta, la que ya estaba para revisar queda como está: la decide el negocio.
            suyas = update(Reserva).where(Reserva.negocio_id == negocio.id, Reserva.id_externo_agenda.is_not(None))
            s.execute((suyas if propia else suyas.where(Reserva.agenda_revisar.is_(None))).values(id_externo_agenda=None)
                      .execution_options(synchronize_session=False))
            if propia:
                s.execute(update(Reserva).where(Reserva.negocio_id == negocio.id, Reserva.agenda_revisar.is_not(None))
                          .values(agenda_revisar=None).execution_options(synchronize_session=False))
        negocio.fuente_agenda = datos.fuente
        negocio.agenda_conexion_cifrada = None if propia else nueva or (
            None if cambia else negocio.agenda_conexion_cifrada)
        s.execute(delete(VinculoDeAgenda).where(VinculoDeAgenda.negocio_id == negocio.id))
        for v in datos.vinculos:
            s.add(VinculoDeAgenda(negocio_id=negocio.id, servicio_id=v.servicio_id, recurso_id=v.recurso_id,
                                  id_externo=v.id_externo))
        s.flush()
        publica = _publicar(s, negocio, momento)
        s.commit()
    flujo.olvidar(negocio.id)
    return publica
