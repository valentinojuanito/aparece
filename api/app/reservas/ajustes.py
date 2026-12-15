"""Ajustes del puente de reservas, leídos del entorno en cada llamada."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

# El servidor MCP solo atiende pedidos que llegan con uno de estos Host. «host:*» acepta cualquier puerto.
HOSTS_LOCALES = "localhost:*,127.0.0.1:*,[::1]:*"


def _entero(nombre: str, defecto: int, minimo: int, maximo: int) -> int:
    try:
        valor = int(os.getenv(nombre, "") or defecto)
    except ValueError:
        return defecto
    return min(max(valor, minimo), maximo)


def _lista(valor: str) -> list[str]:
    return [v.strip() for v in valor.split(",") if v.strip()]


@dataclass(frozen=True)
class AjustesReservas:
    # Con cuántos minutos de anticipación, como mínimo, se puede reservar un turno.
    anticipacion_minutos: int
    # Hasta cuántos días hacia adelante se ofrecen turnos (el último día entra entero).
    dias_adelante: int
    # Hosts permitidos para el servidor MCP (protección contra DNS rebinding). En producción, el dominio de la API.
    mcp_hosts: list[str]
    # Cuántos minutos se guarda el lugar de una reserva que espera el pago de la seña.
    minutos_retencion: int
    # Cuántos pedidos por minuto acepta /mcp de una misma IP.
    mcp_llamadas_por_minuto: int


def ajustes() -> AjustesReservas:
    return AjustesReservas(
        anticipacion_minutos=_entero("RESERVAS_ANTICIPACION_MINUTOS", 60, 0, 60 * 24 * 30),
        dias_adelante=_entero("RESERVAS_DIAS_ADELANTE", 30, 0, 365),
        mcp_hosts=_lista(os.getenv("RESERVAS_MCP_HOSTS", "") or HOSTS_LOCALES),
        minutos_retencion=_entero("RESERVAS_MINUTOS_RETENCION", 15, 1, 24 * 60),
        mcp_llamadas_por_minuto=_entero("RESERVAS_MCP_LLAMADAS_POR_MINUTO", 30, 1, 100_000),
    )
