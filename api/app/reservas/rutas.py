"""API REST del puente de reservas (/api/reservas/...): lo mismo que las tools MCP, para la web.

Mismo motor y mismas reglas que las tools: los mismos datos, los mismos errores (con su código HTTP) y el mismo
límite por IP para lo que escribe. El canal de origen de una reserva hecha desde acá es «web».
El teléfono viaja siempre en el cuerpo de un POST, nunca en la dirección: así no queda en logs ni en el historial.
"""

import math

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from . import catalogo, limites, reservas
from .catalogo import NegociosEncontrados, ServiciosDelNegocio
from .disponibilidad import DatoInvalido, ErrorDeConsulta, HorariosLibres, NoExiste, consultar_horarios
from .reservas import (
    BaseOcupada, ErrorInterno, HorarioOcupado, LimiteDeRetenidas, ReservaPublica, TransicionInvalida,
)
from .textos import limpiar

_SIN_SALUD = "No se guardan motivos de consulta, síntomas ni otros datos de salud."


def _explicar(errores: list[dict]) -> str:
    """Qué está mal en el pedido, en castellano, sin copiar lo que se mandó (podría ser un motivo o un teléfono)."""
    partes = []
    for error in errores[:5]:
        tipo = str(error.get("type", ""))
        ubicacion = [str(parte) for parte in error.get("loc", ()) if parte not in ("body", "query", "path")]
        campo = limpiar(ubicacion[-1], 40) if ubicacion and not ubicacion[-1].isdigit() else ""
        if tipo == "json_invalid":
            partes.append("el cuerpo no es un JSON válido")
        elif not campo:
            partes.append("el cuerpo tiene que ser un objeto JSON con los campos del pedido")
        elif tipo == "missing":
            partes.append(f"falta «{campo}»")
        elif tipo == "string_type":
            partes.append(f"«{campo}» tiene que ser un texto")
        elif tipo == "string_too_long":
            partes.append(f"«{campo}» es demasiado largo")
        else:
            partes.append(f"«{campo}» no tiene el formato esperado")
    return "El pedido no es válido: " + "; ".join(dict.fromkeys(partes)) + "."


def _de_la_direccion(dependiente) -> set[str]:
    """Los parámetros de query que declara la ruta (y sus dependencias)."""
    nombres = {parametro.alias for parametro in dependiente.query_params}
    for otro in dependiente.dependencies:
        nombres |= _de_la_direccion(otro)
    return nombres


class _Ruta(APIRoute):
    """Las rutas del módulo no aceptan parámetros de más en la dirección ni devuelven lo que se mandó en un error.

    Sin esto, «?motivo=dolor de muela» en un POST se descartaría sin avisar (y alguien creería que quedó anotado), y
    el 422 de FastAPI copia el cuerpo entero en «input», con el motivo o el teléfono que vinieran.
    Ojo: lo que va en la dirección igual queda en el registro de accesos del servidor. Por eso el teléfono y los datos
    de la persona van siempre en el cuerpo, y de la dirección se rechaza todo lo que no se declara.
    """

    def get_route_handler(self):
        atender = super().get_route_handler()
        permitidos = _de_la_direccion(self.dependant)

        async def sin_eco(request: Request) -> Response:
            de_mas = sorted(set(request.query_params) - permitidos)
            if de_mas:
                nombres = ", ".join(f"«{limpiar(nombre, 40)}»" for nombre in de_mas[:5])
                acepta = f"solo {', '.join(sorted(permitidos))}" if permitidos else "esta ruta no lleva parámetros"
                return JSONResponse({"detail": f"No se acepta {nombres} en la dirección: {acepta}. {_SIN_SALUD}"},
                                    status_code=422)
            try:
                return await atender(request)
            except RequestValidationError as error:
                return JSONResponse({"detail": _explicar(list(error.errors()))}, status_code=422)

        return sin_eco


router = APIRouter(prefix="/api/reservas", tags=["reservas"], route_class=_Ruta)


def _http(error: ErrorDeConsulta) -> HTTPException:
    """El error del motor, con su código HTTP y el mismo texto que recibe un agente por MCP."""
    if isinstance(error, NoExiste):
        return HTTPException(404, str(error))
    if isinstance(error, DatoInvalido):
        return HTTPException(422, str(error))
    if isinstance(error, (HorarioOcupado, TransicionInvalida, LimiteDeRetenidas)):
        return HTTPException(409, str(error))
    if isinstance(error, BaseOcupada):
        return HTTPException(503, str(error), headers={"Retry-After": "2"})
    if isinstance(error, ErrorInterno):
        return HTTPException(500, str(error))
    return HTTPException(400, str(error))


def _limite(request: Request) -> None:
    """El mismo límite por IP que /mcp, en un balde aparte, para los POST (reservar, consultar, cancelar)."""
    espera = limites.actuales().rest.pasar(limites.ip_del_pedido(request.scope))
    if espera:
        segundos = math.ceil(espera)
        raise HTTPException(429, f"Llegaron muchos pedidos seguidos: esperá {segundos} segundos y probá de nuevo.",
                            headers={"Retry-After": str(segundos)})


class _Cuerpo(BaseModel):
    # Los campos de más se rechazan a mano (ver _sin_campos_de_mas): así el error sale en castellano y no repite lo
    # que se mandó, que podría ser justo un dato de salud.
    model_config = ConfigDict(extra="allow", json_schema_extra={"additionalProperties": False})


def _sin_campos_de_mas(cuerpo: _Cuerpo) -> None:
    if cuerpo.model_extra:
        nombres = ", ".join(f"«{limpiar(nombre, 40)}»" for nombre in sorted(cuerpo.model_extra)[:5])
        permitidos = ", ".join(type(cuerpo).model_fields)
        raise HTTPException(422, f"No se acepta {nombres}: solo {permitidos}. {_SIN_SALUD}")


class PedidoDeReserva(_Cuerpo):
    horario_id: str = Field(description="El horario_id que devolvió la lista de horarios, tal cual.")
    nombre: str = Field(description="Nombre y apellido de la persona que va al turno.")
    telefono: str = Field(description="Teléfono de Argentina, con característica.")
    email: str | None = Field(None, description="Opcional.")


class TelefonoDeLaReserva(_Cuerpo):
    telefono: str = Field(description="El teléfono con el que se reservó.")


@router.get("/negocios", response_model=NegociosEncontrados)
def negocios(rubro: str | None = None, zona: str | None = None, texto: str | None = None):
    """Negocios activos, como la tool buscar_negocios. Todos los filtros son opcionales."""
    try:
        with reservas.errores_de_la_base():
            return catalogo.buscar_negocios(rubro, zona, texto)
    except ErrorDeConsulta as error:
        raise _http(error) from None


@router.get("/negocios/{negocio_id}/servicios", response_model=ServiciosDelNegocio)
def servicios(negocio_id: str):
    """Los servicios que se pueden reservar en un negocio, como la tool ver_servicios."""
    try:
        with reservas.errores_de_la_base():
            return catalogo.ver_servicios(negocio_id)
    except ErrorDeConsulta as error:
        raise _http(error) from None


@router.get("/negocios/{negocio_id}/horarios", response_model=HorariosLibres)
def horarios(negocio_id: str, servicio_id: str, desde: str | None = None, hasta: str | None = None):
    """Horarios libres de un servicio. Público, como la tool: es lo mismo que va a mostrar la web para reservar.

    «desde» y «hasta» son días de Argentina (AAAA-MM-DD), los dos incluidos. Sin fechas, los próximos 7 días.
    """
    try:
        with reservas.errores_de_la_base():
            return consultar_horarios(negocio_id, servicio_id, desde, hasta)
    except ErrorDeConsulta as error:
        raise _http(error) from None


@router.post("/reservas", response_model=ReservaPublica, status_code=201, dependencies=[Depends(_limite)])
def reservar(pedido: PedidoDeReserva, response: Response):
    """Reserva un horario, como la tool reservar. 201 si la creó; 200 si ya estaba (mismo pedido repetido enseguida).

    Con seña queda retenida hasta «vence»; sin seña, confirmada. Errores: 404, 409 (ocupado o tope de 3 retenidas
    por teléfono), 422 (datos), 429 (muchos pedidos), 503 (probá de nuevo).
    """
    _sin_campos_de_mas(pedido)
    try:
        publica = reservas.retener(pedido.horario_id, pedido.nombre, pedido.telefono, pedido.email, canal="web")
    except ErrorDeConsulta as error:
        raise _http(error) from None
    if publica.ya_existia:
        response.status_code = 200
    return publica


@router.post("/reservas/{reserva_id}/consulta", response_model=ReservaPublica, dependencies=[Depends(_limite)])
def ver_reserva(reserva_id: str, cuerpo: TelefonoDeLaReserva, request: Request):
    """Una reserva, como la tool ver_reserva: con el código y el teléfono. Si no coinciden, 404 (igual que si no
    existiera). Es POST para que el teléfono no viaje en la dirección."""
    _sin_campos_de_mas(cuerpo)
    try:
        return reservas.ver_reserva(reserva_id, cuerpo.telefono, quien=limites.ip_del_pedido(request.scope))
    except ErrorDeConsulta as error:
        raise _http(error) from None


@router.post("/reservas/{reserva_id}/cancelacion", response_model=ReservaPublica, dependencies=[Depends(_limite)])
def cancelar_reserva(reserva_id: str, cuerpo: TelefonoDeLaReserva, request: Request):
    """Cancela una reserva, como la tool cancelar_reserva: con el código y el teléfono. Cancelar de nuevo devuelve la
    reserva con un aviso. 404 si no coinciden; 409 si ya venció o el turno ya empezó."""
    _sin_campos_de_mas(cuerpo)
    try:
        return reservas.cancelar(reserva_id, telefono=cuerpo.telefono, quien=limites.ip_del_pedido(request.scope))
    except ErrorDeConsulta as error:
        raise _http(error) from None
