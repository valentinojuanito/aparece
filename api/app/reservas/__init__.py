"""Puente de reservas: turnos y señas («te encuentran y te reservan»).

Antes de tocarlo, leé el CLAUDE.md de esta carpeta.

El resto de Aparecé lo toca en dos puntos: main.py (registrar y ciclo) y db.py (las tablas res_*).
"""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress


def registrar(app) -> None:
    """Suma a la app las rutas /api/reservas (con los avisos de Mercado Pago y el panel) y el servidor MCP en /mcp
    (solo POST: Streamable HTTP, sin SSE)."""
    from .mcp_server import montaje
    from .rutas import admin_router, mp_router, router

    app.include_router(router)
    app.include_router(mp_router)
    app.include_router(admin_router)
    app.add_route("/mcp", montaje, methods=["POST"])


@asynccontextmanager
async def ciclo():
    """Para el lifespan de la app: deja andando el servidor MCP (entra a session_manager.run()) y la tarea periódica
    de Mercado Pago (renovar tokens, reintentar avisos, buscar pagos sin aviso) mientras la app vive."""
    from .mcp_server import montaje

    async with montaje.ciclo():
        tarea = asyncio.create_task(_periodica())
        try:
            yield
        finally:
            tarea.cancel()
            with suppress(asyncio.CancelledError):
                await tarea


async def _periodica() -> None:
    from . import pagos_mp
    from .ajustes import ajustes_mp

    while True:
        await asyncio.sleep(ajustes_mp().minutos_tarea * 60)
        try:
            await asyncio.to_thread(pagos_mp.tarea_periodica)
        except Exception as error:  # noqa: BLE001  la tarea sigue la vuelta que viene; al log, solo el tipo
            logging.getLogger(__name__).warning("Reservas: falló la tarea periódica de Mercado Pago (%s)",
                                                type(error).__name__)
