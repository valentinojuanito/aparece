"""La interfaz con la agenda de un negocio: qué está libre y dónde se anota el turno. Tipos propios: acá no hay nada de un
sistema en particular.

La regla de oro (decisiones.md, 23/12): el puente es el dueño de la reserva (seña, estados, códigos, mails, métricas) y
la agenda externa es la dueña de qué horarios están ocupados. Ninguna reserva se confirma sin pago verificado, venga de
donde venga el horario.

Lo que vale con cualquier agenda:
- Una agenda externa solo puede sacar horarios, nunca agregar: se ofrece lo que da el motor del puente (reglas, días
  cerrados, sus bloques) y además está libre afuera.
- Hacia afuera no va ningún dato de la persona: apartar y confirmar reciben un TurnoDelPuente, que no los tiene.
- De afuera se leen solo horarios, ids y si está ocupado. Nunca títulos, notas ni nombres (regla 3).
- Un aviso no cambia nada: solo dispara una lectura con cambios_desde().
- Ningún dato de la conexión sale en un error, un log o una respuesta (regla 8).

Un adaptador no toca reservas ni sus estados: quien decide es flujo.py. Nunca se lo llama con una transacción abierta.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum

from app.reservas.disponibilidad import ErrorDeConsulta, Horario
from app.reservas.modelos import Negocio, Reserva, Servicio

# Cuánto puede tardar como mucho una llamada de un adaptador, con sus reintentos. Mientras dura, la reserva queda tomada
# (flujo.EN_USO, bastante más largo) para que nadie más hable de ella con la agenda.
SEGUNDOS_MAXIMOS = 20


# --- Errores ---


class AgendaCaida(ErrorDeConsulta):
    """No se pudo consultar la agenda del negocio. El mensaje es para quien preguntó; se puede reintentar."""


class AgendaEnUso(AgendaCaida):
    """Otro pedido está hablando con la agenda por esa misma reserva: hay que esperar unos segundos."""


class AgendaSinPermiso(AgendaCaida):
    """La agenda ya no deja entrar con la conexión guardada (SinPermiso): reintentar no sirve, hay que conectarla de nuevo."""


class ErrorDeLaAgenda(Exception):
    """La agenda externa no respondió o respondió con error. El texto lleva solo códigos, nunca el cuerpo de la
    respuesta."""


class SinPermiso(ErrorDeLaAgenda):
    """La agenda ya no deja entrar con esa conexión: el permiso venció o lo quitaron, o lo que se había elegido allá (un
    calendario) ya no está. No se arregla solo: el negocio tiene que conectarla de nuevo."""


class HorarioTomado(Exception):
    """En la agenda externa ese horario lo ocupa otro turno. Lo que esté anotado con el número de la misma reserva no
    cuenta: es de ella."""


class CursorVencido(Exception):
    """La agenda externa ya no acepta ese cursor: hay que leer todo de nuevo (cambios_desde(None))."""


class NoSoportado(Exception):
    """El adaptador no tiene esa capacidad (ver Capacidades)."""


class FirmaInvalida(Exception):
    """El aviso no lo mandó la agenda, o es viejo: no se lee nada."""


class FaltaConfigurar(Exception):
    """Falta una variable de entorno (el texto dice cuál, nunca su valor)."""


# --- Tipos ---


@dataclass(frozen=True)
class Limites:
    """Los límites de uso del sistema. None: no tiene, o no lo dice."""
    dias_por_consulta: int | None = None  # flujo.py parte en tandas lo que se pasa
    pedidos_por_minuto: int | None = None  # el adaptador se frena solo: al llegar, ErrorDeLaAgenda


@dataclass(frozen=True)
class Capacidades:
    # ¿Se puede anotar un turno «esperando seña»? Si no, apartar() da NoSoportado, los horarios salen «sujetos a
    # confirmación» y confirmar() vuelve a mirar el horario antes de anotarlo.
    provisionales: bool
    avisos: bool  # ¿avisa sola cuando cambia algo? (leer_aviso). Si no, alcanza con la conciliación de cada 5 minutos
    profesionales: bool  # ¿distingue profesionales? Si no, cada servicio se vincula con un calendario por recurso
    limites: Limites = Limites()


@dataclass(frozen=True)
class Vinculo:
    """Qué es allá un servicio del puente: el id de un servicio o de un calendario externo."""
    servicio_id: str
    recurso_id: str | None  # None: vale para todos los profesionales que no tengan uno propio
    id_externo: str


@dataclass(frozen=True)
class Conexion:
    """Con qué se entra a la agenda de un negocio. La entiende solo su adaptador. No se muestra ni se registra."""
    negocio_id: str
    datos: Mapping[str, str] = field(repr=False)
    vinculos: tuple[Vinculo, ...] = ()

    def externo_de(self, servicio_id: str, recurso_id: str) -> str | None:
        """El id externo de ese servicio con ese profesional: el suyo o, si no tiene, el del servicio."""
        del_servicio = {v.recurso_id: v.id_externo for v in self.vinculos if v.servicio_id == servicio_id}
        return del_servicio.get(recurso_id, del_servicio.get(None))


@dataclass(frozen=True)
class TurnoDelPuente:
    """Una reserva, para anotarla afuera. Sin nada de la persona: quién es se ve en la agenda del dueño y en su mail."""
    reserva_id: str  # la referencia que se deja anotada allá: con el mismo número no se anota dos veces
    negocio_id: str
    servicio_id: str
    recurso_id: str
    inicio: datetime
    fin: datetime
    ocupa_hasta: datetime  # el fin más el rato libre que pide el servicio

    @classmethod
    def de(cls, reserva: Reserva) -> "TurnoDelPuente":
        return cls(reserva_id=reserva.id, negocio_id=reserva.negocio_id, servicio_id=reserva.servicio_id,
                   recurso_id=reserva.recurso_id, inicio=reserva.inicio, fin=reserva.fin,
                   ocupa_hasta=reserva.fin + timedelta(minutes=reserva.buffer_minutos or 0))


class QuePaso(StrEnum):
    CREADO = "creado"
    MOVIDO = "movido"
    BORRADO = "borrado"


@dataclass(frozen=True)
class TurnoAfuera:
    """Un cambio en la agenda del negocio. Solo cuándo y qué id: nunca el título ni las notas."""
    id_externo: str
    que_paso: QuePaso
    inicio: datetime | None = None  # None si se borró
    reserva_id: str | None = None  # si lo anotó el puente, la referencia que le dejó


@dataclass(frozen=True)
class Cambios:
    turnos: tuple[TurnoAfuera, ...]
    cursor: str | None  # desde dónde seguir la próxima vez
    # true: son todos los turnos que hay de ahora en adelante, no solo lo que cambió. Lo que no está, no existe.
    completo: bool = False
    # true: además cambió lo ocupado en algo que solo se lee (un calendario del dueño). No hay turnos que contar, pero los
    # horarios libres pueden ser otros.
    otros: bool = False


@dataclass(frozen=True)
class AvisoDeAgenda:
    """Lo que dice un aviso con la firma buena: de qué negocio hay que leer los cambios."""
    negocio_id: str


# --- La interfaz ---


class Agenda(ABC):
    """De dónde salen los horarios. Un adaptador no guarda nada en sí mismo: lo que haya que recordar va en la base."""

    nombre: str  # como se guarda en res_negocios.fuente_agenda
    marca: str  # como se la nombra en un texto
    campos_de_conexion: tuple[str, ...] = ()  # lo que hay que cargar para entrar (por ejemplo, usuario y clave)
    # true: el permiso lo da el dueño en el sitio de la agenda (OAuth) y la conexión la guarda su propio camino. El panel
    # general (panel.guardar) no la puede elegir a mano.
    se_conecta_aparte: bool = False

    def disponible(self) -> bool:
        """¿Se puede elegir hoy? false si le falta configuración (variables de entorno): no se ofrece en ningún lado."""
        return True

    @abstractmethod
    def capacidades(self) -> Capacidades: ...

    @abstractmethod
    def horarios_libres(self, negocio: Negocio, servicio: Servicio, desde: date, hasta: date, *, conexion: Conexion,
                        ahora: datetime) -> list[Horario]:
        """Los horarios libres del servicio entre dos días de Buenos Aires (los dos incluidos), con su profesional
        (recurso_id del puente). Si algo no se pudo leer, ErrorDeLaAgenda: nunca una lista a medias."""

    @abstractmethod
    def apartar(self, reserva: TurnoDelPuente, *, conexion: Conexion) -> str:
        """Ocupa el horario mientras se espera la seña (anotado «esperando seña») y devuelve su id allá. La misma reserva
        dos veces da el mismo. HorarioTomado si lo ocupa otro turno; NoSoportado sin Capacidades.provisionales."""

    @abstractmethod
    def confirmar(self, id_externo: str | None, reserva: TurnoDelPuente, *, conexion: Conexion) -> str:
        """Deja el turno firme, con el número de esta reserva, y devuelve su id allá (puede ser otro). La misma reserva dos
        veces no anota dos turnos.

        Con el id de uno apartado, lo pasa a firme. Si no hay (None) o ya no está, vuelve a mirar el horario y lo anota.
        HorarioTomado si lo ocupa otro turno: no anota nada."""

    @abstractmethod
    def liberar(self, id_externo: str, *, conexion: Conexion) -> None:
        """Saca el turno de la agenda (venció la seña, se canceló, nadie tomó la oferta). Si ya no está, no es un error."""

    @abstractmethod
    def cambios_desde(self, cursor: str | None, *, conexion: Conexion) -> Cambios:
        """Los turnos creados, movidos o borrados desde el cursor. Con None, todos los que hay de ahora en adelante
        (Cambios.completo). CursorVencido si ya no lo acepta."""

    def leer_aviso(self, encabezados: Mapping[str, str], cuerpo: bytes, *, query: Mapping[str, str],
                   ahora: datetime) -> AvisoDeAgenda | None:
        """Valida la firma de un aviso y dice de qué negocio leer los cambios. No habla con la agenda.

        FirmaInvalida si no vale; FaltaConfigurar si no hay con qué validarla. None: un aviso que no se usa. Opcional
        (Capacidades.avisos)."""
        raise NoSoportado(f"{self.marca}: no manda avisos.")
