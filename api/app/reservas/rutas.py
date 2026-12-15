"""API REST del puente de reservas (/api/reservas/...). Hoy: los horarios libres, con el mismo motor que la tool MCP."""

from fastapi import APIRouter, HTTPException

from .disponibilidad import DatoInvalido, HorariosLibres, NoExiste, consultar_horarios

router = APIRouter(prefix="/api/reservas", tags=["reservas"])


@router.get("/negocios/{negocio_id}/horarios", response_model=HorariosLibres)
def horarios(negocio_id: str, servicio_id: str, desde: str | None = None, hasta: str | None = None):
    """Horarios libres de un servicio. Público, como la tool: es lo mismo que va a mostrar la web para reservar.

    «desde» y «hasta» son días de Argentina (AAAA-MM-DD), los dos incluidos. Sin fechas, los próximos 7 días.
    """
    try:
        return consultar_horarios(negocio_id, servicio_id, desde, hasta)
    except NoExiste as error:
        raise HTTPException(404, str(error)) from None
    except DatoInvalido as error:
        raise HTTPException(422, str(error)) from None
