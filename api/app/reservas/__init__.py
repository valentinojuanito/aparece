"""Puente de reservas: turnos y señas («te encuentran y te reservan»).

Antes de tocarlo, leé el CLAUDE.md de esta carpeta.

El resto de Aparecé lo toca en dos puntos: main.py (registrar y ciclo) y db.py (las tablas res_*).
"""

from contextlib import asynccontextmanager


def registrar(app) -> None:
    """Suma a la app las rutas /api/reservas y el servidor MCP en /mcp (solo POST: Streamable HTTP, sin SSE)."""
    from .mcp_server import montaje
    from .rutas import router

    app.include_router(router)
    app.add_route("/mcp", montaje, methods=["POST"])


@asynccontextmanager
async def ciclo():
    """Para el lifespan de la app: deja andando el servidor MCP (entra a session_manager.run()) mientras la app vive."""
    from .mcp_server import montaje

    async with montaje.ciclo():
        yield
