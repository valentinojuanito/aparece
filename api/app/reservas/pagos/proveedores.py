"""Qué proveedores de pago hay y con cuál se cobran las señas nuevas (RESERVAS_PAGOS_PROVEEDOR)."""

from app.reservas.ajustes import proveedor_de_pagos
from app.reservas.pagos.base import Proveedor
from app.reservas.pagos.mercadopago import MercadoPago

POR_DEFECTO = "mercadopago"

# Un proveedor nuevo se suma acá (docs/reservas/pagos.md). El simulado de los tests no está: vive en tests/reservas/.
PROVEEDORES: dict[str, Proveedor] = {POR_DEFECTO: MercadoPago()}


class ProveedorDesconocido(RuntimeError):
    """RESERVAS_PAGOS_PROVEEDOR tiene un nombre que no está en PROVEEDORES."""


def el(nombre: str) -> Proveedor:
    """El proveedor con ese nombre: con el que se creó un cobro, o el que mandó un aviso."""
    if nombre not in PROVEEDORES:
        raise ProveedorDesconocido(f"No hay ningún proveedor de pagos «{nombre}». Los que hay: {', '.join(PROVEEDORES)}.")
    return PROVEEDORES[nombre]


def activo() -> Proveedor:
    """Con el que se crean los cobros nuevos."""
    return el(proveedor_de_pagos() or POR_DEFECTO)


def todos() -> list[Proveedor]:
    return list(PROVEEDORES.values())


def comprobar() -> None:
    """Al arrancar: con un proveedor desconocido la app no levanta, en vez de fallar en la primera seña."""
    try:
        activo()
    except ProveedorDesconocido as error:
        raise ProveedorDesconocido(f"RESERVAS_PAGOS_PROVEEDOR está mal. {error} Sin la variable, "
                                   f"«{POR_DEFECTO}».") from None
