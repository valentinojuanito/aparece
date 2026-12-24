"""La interfaz con la que se cobra una seña. Tipos propios: acá no hay nada de un proveedor en particular.

Lo que vale con cualquier proveedor:
- La plata va directo a la cuenta del negocio y sin comisión para Aparecé (regla 1). Se cobra con el permiso que dio el
  negocio, nunca con credenciales nuestras.
- Un aviso nunca confirma nada: dice qué pago hay que consultar. Lo que vale es lo que responde consultar().
- Ningún token ni dato de la cuenta sale en un error, un log o una respuesta (regla 8).

Un adaptador no confirma reservas ni toca sus estados: crea el cobro, lo consulta y lo cuenta en estos tipos. Quien
decide es flujo.py, con reservas.registrar_pago.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel

from app.reservas.disponibilidad import ErrorDeConsulta
from app.reservas.modelos import Negocio, Reserva

# Cuántos días hacia atrás se reintentan los avisos sin procesar y se buscan pagos de reservas sin confirmar.
DIAS_PARA_REINTENTAR = 3


# --- Errores ---


class SinCobro(ErrorDeConsulta):
    """El negocio no toma reservas con seña: no conectó su cuenta, se desconectó o el permiso no se pudo renovar."""


class ErrorDePago(ErrorDeConsulta):
    """El proveedor no pudo crear el cobro de la seña. Se puede reintentar."""


class FaltaConfigurar(Exception):
    """Falta una variable de entorno (el texto dice cuál, nunca su valor)."""


class FirmaInvalida(Exception):
    """El aviso no lo mandó el proveedor, o es viejo: no se guarda ni se consulta nada."""


class NoSoportado(Exception):
    """El adaptador no tiene esa capacidad (ver Capacidades)."""


class ComisionNoPermitida(ValueError):
    """Se pidió un cobro con comisión para Aparecé: no se crea (regla 1)."""


class ErrorDelProveedor(Exception):
    """El proveedor no respondió o respondió con error. El texto lleva solo códigos, nunca el cuerpo de la respuesta."""

    @property
    def pasajero(self) -> bool:
        """¿Conviene reintentar más tarde? (No respondió, o el error es de ellos.)"""
        return False

    @property
    def rechazo_el_permiso(self) -> bool:
        """¿Rechazó el permiso del negocio, aun renovado?"""
        return False


# --- Tipos ---


class Permiso(Protocol):
    """Con qué cobra y consulta un negocio. Lo arma y lo entiende solo su adaptador; el resto lo pasa tal cual. No se
    muestra ni se registra."""
    negocio_id: str


@dataclass(frozen=True)
class Capacidades:
    paises: tuple[str, ...]  # ISO 3166: "AR"
    monedas: tuple[str, ...]  # ISO 4217: "ARS"
    tipos: tuple[str, ...]  # cómo se paga: "link", "qr", "referencia" (transferencia)
    cancela: bool = False  # cancelar() anda
    devuelve: bool = False  # devolver() anda
    # ¿Puede quedarse la plataforma con una parte? Para la seña no se usa nunca (regla 1): crear_cobro solo acepta 0.
    comision_plataforma: bool = False


@dataclass(frozen=True)
class Cobro:
    """Un cobro creado: de alguna de estas tres formas lo paga la persona."""
    proveedor: str
    id_externo: str  # el id del cobro en el proveedor
    vence_en: datetime
    url_pago: str | None = None
    qr: str | None = None
    referencia: str | None = None

    def __post_init__(self) -> None:
        if not (self.url_pago or self.qr or self.referencia):
            raise ValueError("Un cobro necesita un link, un QR o una referencia para pagarlo.")


class Estado(StrEnum):
    PENDIENTE = "pendiente"  # todavía no se sabe (también cualquier estado que no se conoce: nunca confirma)
    APROBADO = "aprobado"
    RECHAZADO = "rechazado"
    VENCIDO = "vencido"
    DEVUELTO = "devuelto"  # la plata volvió a quien pagó: una devolución o un contracargo


@dataclass(frozen=True)
class EstadoCobro:
    """Un pago, recién consultado al proveedor. Sin datos de quien pagó."""
    proveedor: str
    id_externo: str  # el id que dice el proveedor que tiene (tiene que ser el que se consultó)
    estado: Estado
    crudo: str  # el estado con el nombre que le da el proveedor, para auditar: queda en el resultado del aviso
    referencia: str | None  # la reserva
    monto: Decimal | None
    moneda: str | None
    cobrador: str | None  # la cuenta que cobró
    pagado: datetime | None
    de_prueba: bool = False  # plata de mentira (una cuenta de prueba); si vale, lo dice vale_plata_de_prueba()


@dataclass(frozen=True)
class PagoEncontrado:
    """Un pago de una reserva que apareció al buscar. Antes de usarlo se lo consulta por su id."""
    id_externo: str
    estado: Estado


@dataclass(frozen=True)
class AvisoDePago:
    """Lo que dice un aviso con la firma buena. Son pistas: el pago se consulta después."""
    evento_id: str  # único: el mismo aviso dos veces da el mismo
    tipo: str
    accion: str | None
    id_externo: str | None  # el pago para consultar
    cuenta: str | None  # la cuenta del negocio en el proveedor


@dataclass(frozen=True)
class Textos:
    """Lo que se le dice a quien reserva cuando la seña no se puede cobrar."""
    sin_cobro: str
    sin_link: str
    sin_link_todavia: str


class LinkParaConectar(BaseModel):
    """El link para que el dueño conecte su cuenta (cada adaptador puede sumarle la descripción de sus campos)."""
    negocio_id: str
    link: str
    vence: datetime


@dataclass(frozen=True)
class Vuelta:
    """La página que ve el dueño del negocio al volver del proveedor (texto plano: la ruta lo escapa)."""
    estado_http: int
    titulo: str
    texto: str


# --- La interfaz ---


class Proveedor(ABC):
    """Un proveedor de pagos. Un adaptador no guarda nada en sí mismo: lo que haya que recordar va en la base."""

    nombre: str  # como se guarda en la base y se escribe en RESERVAS_PAGOS_PROVEEDOR
    marca: str  # como se lo nombra en un texto
    textos: Textos
    tipo_de_pago: str  # el AvisoDePago.tipo de los avisos que hablan de un pago; los demás se ignoran

    @abstractmethod
    def capacidades(self) -> Capacidades: ...

    # Cobrar y consultar

    @abstractmethod
    def crear_cobro(self, reserva: Reserva, monto: int, comision_plataforma: int, vence_en: datetime,
                    clave_idempotencia: str, *, permiso: Permiso, ahora: datetime) -> Cobro:
        """Crea el cobro de la seña en la cuenta del negocio y lo deja guardado en la reserva (reservas.guardar_link).
        Con la misma clave devuelve el que ya está guardado, sin pedir otro.

        comision_plataforma distinta de 0: ComisionNoPermitida, antes de hablar con el proveedor. Si no se pudo crear, o
        lo que volvió no cobra entero en la cuenta del negocio: ErrorDelProveedor o SinCobro, y no guarda nada."""

    @abstractmethod
    def consultar(self, id_externo: str, *, permiso: Permiso, ahora: datetime) -> EstadoCobro:
        """El pago, preguntado a la API del proveedor. id_externo es el que dio leer_aviso o buscar (en Mercado Pago, el
        del pago: no es el de la preferencia). ErrorDelProveedor si no existe o no respondió (pasajero)."""

    @abstractmethod
    def buscar(self, reserva_id: str, *, permiso: Permiso, ahora: datetime) -> list[PagoEncontrado]:
        """Los pagos que tiene esa reserva en la cuenta del negocio, por si un aviso no llegó."""

    @abstractmethod
    def leer_aviso(self, encabezados: dict, cuerpo: bytes, *, query: dict, ahora: datetime) -> AvisoDePago | None:
        """Valida la firma de un aviso y dice qué pago consultar. No habla con el proveedor.

        FirmaInvalida si no vale; FaltaConfigurar si no hay con qué validarla. None: un aviso que no se usa."""

    def cancelar(self, id_externo: str, *, permiso: Permiso) -> None:
        """Cierra un cobro que nadie pagó. Opcional (Capacidades.cancela)."""
        raise NoSoportado(f"{self.marca}: cancelar un cobro no está disponible.")

    def devolver(self, id_externo: str, monto: int, *, permiso: Permiso) -> None:
        """Devuelve un pago desde la cuenta del negocio. Opcional (Capacidades.devuelve). Hoy no lo usa nadie: la seña la
        devuelve el negocio."""
        raise NoSoportado(f"{self.marca}: devolver un pago no está disponible.")

    # El permiso y la cuenta del negocio

    @abstractmethod
    def permiso_para_cobrar(self, negocio_id: str, *, ahora: datetime) -> Permiso:
        """El permiso del negocio, renovado si hace falta. SinCobro si no hay."""

    @abstractmethod
    def permiso_guardado(self, negocio_id: str) -> Permiso:
        """El permiso que está guardado ahora, sin renovarlo. SinCobro si no hay."""

    @abstractmethod
    def conectado(self, negocio: Negocio) -> bool:
        """¿Tiene guardado un permiso? No pregunta al proveedor."""

    @abstractmethod
    def faltan(self) -> list[str]:
        """Las variables de entorno que faltan para cobrar (solo los nombres)."""

    @abstractmethod
    def puede_cobrar(self, negocio: Negocio, *, aunque_haya_vencido: bool = False) -> bool:
        """¿Está todo para cobrarle una seña? No mira RESERVAS_SOLO_DEMO ni si es demo: eso es de catalogo.py."""

    @abstractmethod
    def puede_consultar(self, negocio: Negocio, *, ahora: datetime, hasta: datetime | None = None) -> bool:
        """¿Se puede consultar un pago de este negocio ahora y hasta ese momento?"""

    @abstractmethod
    def es_un_id(self, id_externo: str | None) -> bool:
        """¿Tiene forma de id de pago de este proveedor?"""

    @abstractmethod
    def negocios_de(self, cuenta: str) -> list[str]:
        """Los ids de los negocios que tienen esa cuenta."""

    @abstractmethod
    def cobro_el_negocio(self, pago: EstadoCobro, negocio: Negocio) -> bool:
        """¿La plata entró en la cuenta de ese negocio?"""

    def vale_plata_de_prueba(self, negocio: Negocio) -> bool:
        """¿Un pago hecho con plata de mentira confirma un turno de este negocio? Nunca, salvo que el adaptador lo abra
        para un negocio de demostración: un turno real no se confirma sin plata de verdad, esté como esté configurado
        el servicio."""
        return False

    # La conexión (el panel y la página adonde vuelve el dueño)

    @abstractmethod
    def conectar_url(self, negocio_id: str, *, ahora: datetime | None = None) -> LinkParaConectar:
        """Un link de un solo uso para que el dueño conecte SU cuenta."""

    @abstractmethod
    def completar_conexion(self, codigo: str | None, *, state: str | None, error: str | None = None,
                           ahora: datetime | None = None) -> Vuelta:
        """El dueño volvió del proveedor. El state dice de qué negocio es y se valida; los tokens se guardan cifrados."""

    @abstractmethod
    def desconectar(self, negocio_id: str, *, ahora: datetime | None = None) -> BaseModel:
        """Borra el permiso guardado y devuelve cómo quedó, para el panel."""

    # La tarea periódica

    def tareas(self) -> tuple[tuple[str, Callable[[Callable[[], datetime]], int]], ...]:
        """Lo propio de este proveedor en cada vuelta (renovar permisos, por ejemplo): (nombre, función). La función
        recibe el reloj y devuelve cuántos hizo."""
        return ()
