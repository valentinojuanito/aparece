"""Un proveedor de pagos de mentira para los tests: prueba que lo común (pagos/flujo.py) anda sin Mercado Pago.

Vive en los tests y lo registra cada test que lo usa: la app no lo tiene. No es la seña simulada del demo, que no crea
ningún cobro (reservas.py). Tampoco confirma nada: guarda en memoria los cobros y los pagos que arma el test, y
contesta por la interfaz, como cualquier adaptador.
"""

import hashlib
import hmac
import itertools
import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel

from app.reservas import reservas
from app.reservas.pagos.base import (
    AvisoDePago, Capacidades, Cobro, ComisionNoPermitida, ErrorDelProveedor, EstadoCobro, FirmaInvalida, LinkParaConectar,
    PagoEncontrado, Proveedor, SinCobro, Textos, Vuelta,
)

CLAVE = b"clave-de-los-avisos-del-simulado"


class ErrorSimulado(ErrorDelProveedor):
    def __init__(self, pasajero: bool = False) -> None:
        super().__init__("simulado: error de prueba")
        self._pasajero = pasajero

    @property
    def pasajero(self) -> bool:
        return self._pasajero


@dataclass
class PermisoSimulado:
    negocio_id: str


class ComoQuedo(BaseModel):
    conectado: bool


def firmar(cuerpo: bytes) -> str:
    return hmac.new(CLAVE, cuerpo, hashlib.sha256).hexdigest()


class Simulado(Proveedor):
    nombre = "simulado"
    marca = "el proveedor simulado"
    textos = Textos(sin_cobro="Simulado: sin cobro.", sin_link="Simulado: sin link.",
                    sin_link_todavia="Simulado: sin link todavía.")
    tipo_de_pago = "pago"

    def __init__(self) -> None:
        self.cuentas: dict[str, str] = {}  # negocio_id → su cuenta
        self.creados: list[dict] = []
        self.pagos: dict[str, EstadoCobro] = {}
        self.consultados: list[str] = []
        self.caido = False
        self._numero = itertools.count(1)

    def capacidades(self) -> Capacidades:
        return Capacidades(paises=("AR",), monedas=("ARS",), tipos=("link",), cancela=True, devuelve=True)

    def crear_cobro(self, reserva, monto, comision_plataforma, vence_en, clave_idempotencia, *, permiso, ahora) -> Cobro:
        if comision_plataforma != 0:
            raise ComisionNoPermitida("sin comisión")
        guardado = reservas.cobro_guardado(clave_idempotencia)
        if guardado is None:
            if self.caido:
                raise ErrorSimulado(pasajero=True)
            cobro_id = f"cobro-{next(self._numero)}"
            guardado = cobro_id, f"https://pagos.simulado.test/{cobro_id}"
            self.creados.append({"id": cobro_id, "reserva": reserva.id, "monto": monto, "negocio": permiso.negocio_id,
                                 "clave": clave_idempotencia})
            reservas.guardar_link(reserva.id, preference_id=guardado[0], link=guardado[1], proveedor=self.nombre,
                                  clave=clave_idempotencia)
        return Cobro(proveedor=self.nombre, id_externo=guardado[0], url_pago=guardado[1], vence_en=vence_en)

    def consultar(self, id_externo, *, permiso, ahora) -> EstadoCobro:
        self.consultados.append(id_externo)
        if self.caido or id_externo not in self.pagos:
            raise ErrorSimulado(pasajero=self.caido)
        return self.pagos[id_externo]

    def buscar(self, reserva_id, *, permiso, ahora) -> list[PagoEncontrado]:
        return [PagoEncontrado(p.id_externo, p.estado) for p in self.pagos.values() if p.referencia == reserva_id]

    def leer_aviso(self, encabezados, cuerpo, *, query, ahora) -> AvisoDePago | None:
        if not hmac.compare_digest(encabezados.get("x-firma", ""), firmar(cuerpo)):
            raise FirmaInvalida()
        datos = json.loads(cuerpo)
        return AvisoDePago(evento_id=f"simulado:{datos['id']}", tipo="pago", accion=None, id_externo=datos["pago"],
                           cuenta=datos["cuenta"])

    def cancelar(self, id_externo, *, permiso) -> None:
        pass

    def devolver(self, id_externo, monto, *, permiso) -> None:
        pass

    def permiso_para_cobrar(self, negocio_id, *, ahora) -> PermisoSimulado:
        return self.permiso_guardado(negocio_id)

    def permiso_guardado(self, negocio_id) -> PermisoSimulado:
        if negocio_id not in self.cuentas:
            raise SinCobro(self.textos.sin_cobro)
        return PermisoSimulado(negocio_id)

    def conectado(self, negocio) -> bool:
        return negocio.id in self.cuentas

    def faltan(self) -> list[str]:
        return []

    def puede_cobrar(self, negocio, *, aunque_haya_vencido=False) -> bool:
        return self.conectado(negocio)

    def puede_consultar(self, negocio, *, ahora, hasta=None) -> bool:
        return self.conectado(negocio)

    def es_un_id(self, id_externo) -> bool:
        return bool(id_externo and id_externo.startswith("pago-"))

    def negocios_de(self, cuenta) -> list[str]:
        return [negocio for negocio, suya in self.cuentas.items() if suya == cuenta]

    def cobro_el_negocio(self, pago, negocio) -> bool:
        return pago.cobrador is not None and pago.cobrador == self.cuentas.get(negocio.id)

    def conectar_url(self, negocio_id, *, ahora: datetime) -> LinkParaConectar:
        return LinkParaConectar(negocio_id=negocio_id, link=f"https://pagos.simulado.test/conectar/{negocio_id}",
                                vence=ahora)

    def completar_conexion(self, codigo, *, state, error=None, ahora=None) -> Vuelta:
        if error or not codigo:
            return Vuelta(400, "No se conectó", "Simulado: no se conectó.")
        self.cuentas[state] = codigo
        return Vuelta(200, "Conectado", "Simulado: conectado.")

    def desconectar(self, negocio_id, *, ahora=None) -> ComoQuedo:
        self.cuentas.pop(negocio_id, None)
        return ComoQuedo(conectado=False)

    # Lo que arma el test

    def nuevo_pago(self, referencia, *, estado, crudo, cobrador, monto=5000, moneda="ARS") -> str:
        pago_id = f"pago-{next(self._numero)}"
        self.pagos[pago_id] = EstadoCobro(
            proveedor=self.nombre, id_externo=pago_id, estado=estado, crudo=crudo, referencia=referencia,
            monto=Decimal(monto), moneda=moneda, cobrador=cobrador, pagado=None)
        return pago_id
