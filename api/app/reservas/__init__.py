"""Puente de reservas: turnos y señas («te encuentran y te reservan»).

Antes de tocarlo, leé el CLAUDE.md de esta carpeta.

El resto de Aparecé lo toca en dos puntos: main.py (registrar, ciclo y el origen de la web para CORS) y db.py (las tablas
res_*).
"""

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress

from fastapi import Request

from .direccion import VUELTA_GOOGLE, origenes_cors  # noqa: F401  main.py usa origenes_cors para CORS

_VUELTA = "/api/reservas/mp/oauth/vuelta"
# El buscador entre negocios por GET lleva en la query lo que escribió la persona y, a veces, su ubicación. La vuelta
# de Google trae el code y el state, como la de Mercado Pago.
_SIN_QUERY_EN_EL_LOG = (_VUELTA, VUELTA_GOOGLE, "/api/reservas/buscar")


class SinCodigoEnElLog(logging.Filter):
    """El log de accesos de uvicorn escribe cada dirección con su query: en la vuelta del OAuth trae el code de Mercado
    Pago o de Google y el state (regla 8), y en el buscador entre negocios, lo que buscó la persona. Se tapan. Solo cambian esas
    líneas: el resto del log queda igual."""

    def filter(self, record: logging.LogRecord) -> bool:
        datos = record.args
        if isinstance(datos, tuple) and len(datos) >= 3 and isinstance(datos[2], str) and "?" in datos[2]:
            # También con barras al final («…/vuelta/?code=…»): la app responde 307 a la dirección sin barra y las
            # dos líneas llegan al log.
            camino = datos[2].partition("?")[0]
            if camino.rstrip("/") in _SIN_QUERY_EN_EL_LOG:
                record.args = (*datos[:2], camino + "?(oculto)", *datos[3:])
        return True


def registrar(app, controlar_clave: Callable[[Request, str | None, str], None]) -> None:
    """Suma a la app las rutas /api/reservas (con los avisos de Mercado Pago y el panel) y el servidor MCP en /mcp
    (solo POST: Streamable HTTP, sin SSE). También cambia la página /docs por una que no depende de un archivo que
    pueda cambiar (documentacion.py): ahí se escribe la clave del panel.

    «controlar_clave(pedido, la que mandaron, la buena)» corta con 401 o 429 si no es la clave del panel. La pasa la app
    para que los intentos fallidos se cuenten una sola vez en todo Aparecé sin que el módulo importe nada de afuera
    (regla 6). Es obligatoria: sin ella el panel no abre."""
    from .mcp_server import montaje, presentarse
    from .pagos import proveedores
    from .rutas import admin_router, agendas_router, mp_router, router

    from . import documentacion

    app.state.controlar_clave = controlar_clave
    proveedores.comprobar()  # RESERVAS_PAGOS_PROVEEDOR desconocido: la app no arranca
    documentacion.fijar(app)  # /docs con una versión exacta de Swagger UI y su huella; sin /redoc
    presentarse(app.version)
    app.include_router(router)
    app.include_router(mp_router)
    app.include_router(agendas_router)
    app.include_router(admin_router)
    app.add_route("/mcp", montaje, methods=["POST"])
    accesos = logging.getLogger("uvicorn.access")
    if not any(isinstance(filtro, SinCodigoEnElLog) for filtro in accesos.filters):
        accesos.addFilter(SinCodigoEnElLog())


@asynccontextmanager
async def ciclo():
    """Para el lifespan de la app: deja andando el servidor MCP (entra a session_manager.run()), la tarea periódica
    de Mercado Pago (renovar tokens, reintentar avisos, buscar pagos sin aviso), el envío de los avisos por mail y,
    una vez por día, el borrado de los datos de las personas de hace más de 12 meses y los turnos ya tomados de los
    demos, mientras la app vive."""
    from . import avisos
    from .mcp_server import montaje

    async with montaje.ciclo():
        tarea = asyncio.create_task(_periodica())
        avisos.arrancar()  # el hilo que manda los avisos enseguida (los tests lo apagan)
        try:
            yield
        finally:
            tarea.cancel()
            with suppress(asyncio.CancelledError):
                await tarea
            await asyncio.to_thread(avisos.detener)


async def _periodica() -> None:
    from . import avisos, espera, retencion, semilla
    from .agendas import flujo as agendas
    from .agendas import google_conexion
    from .ajustes import ajustes_mp
    from .pagos import flujo

    while True:
        await asyncio.sleep(ajustes_mp().minutos_tarea * 60)
        try:
            await asyncio.to_thread(flujo.tarea_periodica)
        except Exception as error:  # noqa: BLE001  la tarea sigue la vuelta que viene; al log, solo el tipo
            logging.getLogger(__name__).warning("Reservas: falló la tarea periódica de Mercado Pago (%s)",
                                                type(error).__name__)
        # Los lunes a las 9, el resumen de la semana de cada negocio (resumen.py). Apagado salvo que se prenda.
        try:
            await asyncio.to_thread(avisos.anotar_resumenes)
        except Exception as error:  # noqa: BLE001
            logging.getLogger(__name__).warning("Reservas: falló el resumen semanal (%s)", type(error).__name__)
        # Cada 5 minutos, los negocios que usan una agenda externa (agendas/flujo.py). Con la propia no hay nada que hacer.
        try:
            await asyncio.to_thread(agendas.tarea_periodica)
        except Exception as error:  # noqa: BLE001
            logging.getLogger(__name__).warning("Reservas: falló la conciliación de agendas (%s)", type(error).__name__)
        # Google Calendar: pedir de nuevo los avisos que están por vencer. Sin sus variables no hace nada.
        try:
            await asyncio.to_thread(google_conexion.tarea_periodica)
        except Exception as error:  # noqa: BLE001
            logging.getLogger(__name__).warning("Reservas: falló la tarea de Google Calendar (%s)", type(error).__name__)
        # La lista de espera: las esperas y las ofertas que vencieron, y lo que quedó libre sin que nadie avise (una
        # retención que no se pagó). Antes de los avisos, así los de las ofertas nuevas salen en esta misma vuelta.
        try:
            await asyncio.to_thread(espera.tarea_periodica)
        except Exception as error:  # noqa: BLE001
            logging.getLogger(__name__).warning("Reservas: falló la lista de espera (%s)", type(error).__name__)
        # Los avisos que no salieron enseguida (el proveedor caído, la cuota del día, un reintento que tocaba).
        try:
            await asyncio.to_thread(avisos.despachar)
        except Exception as error:  # noqa: BLE001
            logging.getLogger(__name__).warning("Reservas: falló el envío periódico de avisos (%s)",
                                                type(error).__name__)
        # Una vez por día: los datos de las personas, 12 meses después del turno (retencion.py).
        try:
            await asyncio.to_thread(retencion.tarea_diaria)
        except Exception as error:  # noqa: BLE001
            logging.getLogger(__name__).warning("Reservas: falló el borrado de datos viejos (%s)",
                                                type(error).__name__)
        # Una vez por día: los turnos ya tomados de los negocios de demostración (semilla.py). A los reales no los toca.
        try:
            await asyncio.to_thread(semilla.tarea_diaria)
        except Exception as error:  # noqa: BLE001
            logging.getLogger(__name__).warning("Reservas: fallaron los turnos de los demos (%s)", type(error).__name__)
