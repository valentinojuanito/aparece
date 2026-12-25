"""API REST del puente de reservas (/api/reservas/...): lo mismo que las tools MCP, para la web.

Mismo motor y mismas reglas que las tools: los mismos datos, los mismos errores (con su código HTTP) y los mismos
límites por IP, en baldes propios: uno para lo que escribe (RESERVAS_MCP_LLAMADAS_POR_MINUTO) y otro para lo que lee
(RESERVAS_MCP_LECTURAS_POR_MINUTO). El canal de origen de una reserva hecha desde acá es «web».
El teléfono viaja siempre en el cuerpo de un POST, nunca en la dirección: así no queda en logs ni en el historial.

Además, en routers aparte:
- /api/reservas/mp/...: lo que llama Mercado Pago (los avisos de pago) y adonde vuelve el dueño de un negocio después
  de conectar su cuenta. Sin _Ruta: Mercado Pago manda sus propios parámetros en la dirección.
- /api/reservas/admin/...: el panel (conectar y desconectar el Mercado Pago de un negocio, ver los avisos y los envíos
  de mail, cancelar un turno a pedido del negocio). Con la misma ADMIN_CLAVE del panel de Aparecé, en el encabezado
  X-Clave. Si ADMIN_CLAVE no está configurada, o tiene menos de 32 caracteres, responde 503: nunca queda abierto (con
  el link de conexión, alguien podría conectar SU cuenta a un negocio ajeno y quedarse con las señas).
"""

import html
import logging
import math
from datetime import date
from typing import Literal
from urllib.parse import parse_qs

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import (
    agenda, alta, ausencias, avisos, bloqueos, buscador, catalogo, demo_nueva, espera, ficha, limites, listas,
    llave_agenda, metricas, pagina, recordar, reprogramar, reservas, resumen, salud, turnera, turnera_base, turnera_texto,
    ver_telefono,
)
from .agendas import flujo as agendas, google_conexion, panel as panel_de_agendas
from .agendas.base import AgendaCaida, AgendaEnUso
from .agendas.base import FaltaConfigurar as FaltaConfigurarLaAgenda
from .ajustes import LARGO_MINIMO_CLAVE_ADMIN, clave_admin
from .catalogo import NegociosEncontrados, ServiciosDelNegocio
from .clientes import nombres_de_mas
from .disponibilidad import (
    DatoInvalido, ErrorDeConsulta, HorarioPasado, HorariosLibres, NoExiste, consultar_horarios,
)
from .pagos import flujo
from .pagos.base import ErrorDePago, FaltaConfigurar, SinCobro, Vuelta
from .pagos.mercadopago import EstadoDeCobro, LinkDeConexion, estado_de_cobro
from .pagos.proveedores import el as proveedor
from .reservas import (
    BaseOcupada, CodigoVencido, ErrorInterno, HorarioOcupado, LimiteDeRetenidas, LimiteSinSena, PoliticaCambio,
    ReservaPublica, TransicionInvalida,
)
from .reprogramar import LinkInvalido
from .textos import limpiar

registro = logging.getLogger(__name__)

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
        elif tipo == "value_error" and error.get("ctx", {}).get("error"):
            # Textos fijos de los modelos del alta y de la ficha. Va antes de mirar el campo: el error de un validador
            # del modelo entero (un barrio de otra localidad, una respuesta con un link) no trae el nombre de un campo.
            partes.append(str(error["ctx"]["error"]).rstrip("."))
        elif not campo:
            partes.append("el cuerpo tiene que ser un objeto JSON con los campos del pedido")
        elif tipo == "extra_forbidden":  # el nombre no se repite: podría ser lo que alguien quiso anotar
            partes.append("hay un campo que esta ruta no acepta")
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


LARGO_MAXIMO_PEDIDO = 16 * 1024


def _muy_grande() -> JSONResponse:
    return JSONResponse({"detail": "El pedido es demasiado grande: puede tener hasta 16 KB."}, status_code=413)


class _Ruta(APIRoute):
    """Las rutas del módulo no aceptan parámetros de más en la dirección ni devuelven lo que se mandó en un error, y no
    leen un pedido de más de LARGO_MAXIMO_PEDIDO.

    Sin esto, «?motivo=dolor de muela» en un POST se descartaría sin avisar (y alguien creería que quedó anotado), y
    el 422 de FastAPI copia el cuerpo entero en «input», con el motivo o el teléfono que vinieran.
    Ojo: lo que va en la dirección igual queda en el registro de accesos del servidor. Por eso el teléfono y los datos
    de la persona van siempre en el cuerpo, y de la dirección se rechaza todo lo que no se declara.
    """

    def get_route_handler(self):
        atender = super().get_route_handler()
        permitidos = _de_la_direccion(self.dependant)

        async def sin_eco(request: Request) -> Response:
            # Antes de todo (FastAPI lee y parsea el cuerpo antes de las dependencias, también del límite por IP): un
            # pedido de más de LARGO_MAXIMO_PEDIDO no se lee entero. Lo más largo que se manda es un email de 200.
            largo = request.headers.get("content-length", "")
            if largo.isdigit() and int(largo) > LARGO_MAXIMO_PEDIDO:
                return _muy_grande()
            cuerpo = b""
            async for parte in request.stream():
                cuerpo += parte
                if len(cuerpo) > LARGO_MAXIMO_PEDIDO:
                    return _muy_grande()
            request._body = cuerpo  # lo que lee FastAPI después: el stream ya se consumió
            de_mas = set(request.query_params) - permitidos
            if de_mas:
                nombres = nombres_de_mas(de_mas)
                que = f"No se acepta {nombres}" if nombres else "No se aceptan parámetros de más"
                acepta = f"solo {', '.join(sorted(permitidos))}" if permitidos else "esta ruta no lleva parámetros"
                return JSONResponse({"detail": f"{que} en la dirección: {acepta}. {_SIN_SALUD}"}, status_code=422)
            try:
                return await atender(request)
            except RequestValidationError as error:
                return JSONResponse({"detail": _explicar(list(error.errors()))}, status_code=422)

        return sin_eco


router = APIRouter(prefix="/api/reservas", tags=["reservas"], route_class=_Ruta)


def _http(error: ErrorDeConsulta) -> HTTPException:
    """El error del motor, con su código HTTP y el mismo texto que recibe un agente por MCP."""
    if isinstance(error, CodigoVencido):
        # Aparte del 404: solo lo recibe quien tiene el código de esa reserva, y así la página distingue «terminó el
        # turno» de «no existe» sin comparar textos (y no manda a buscar con el teléfono, que tampoco sirve ya).
        return HTTPException(410, str(error))
    if isinstance(error, LinkInvalido):
        return HTTPException(401, str(error))
    if isinstance(error, NoExiste):
        return HTTPException(404, str(error))
    if isinstance(error, demo_nueva.NoEsDemo):
        return HTTPException(403, str(error))
    if isinstance(error, HorarioPasado):
        # Antes que DatoInvalido: no hay nada mal escrito. Con 409, la página ofrece «Elegir otro horario», como cuando
        # se ocupó; con 422 la persona quedaba con una lista de horarios vieja y sin salida.
        return HTTPException(409, str(error))
    if isinstance(error, DatoInvalido):
        return HTTPException(422, str(error))
    if isinstance(error, (HorarioOcupado, TransicionInvalida, LimiteDeRetenidas, LimiteSinSena, SinCobro, alta.IdOcupado,
                          PoliticaCambio, espera.SinListaDeEspera, espera.HayHorarios, espera.LimiteDeEsperas)):
        return HTTPException(409, str(error))
    if isinstance(error, BaseOcupada):
        return HTTPException(503, str(error), headers={"Retry-After": "2"})
    if isinstance(error, AgendaCaida):
        return HTTPException(503, str(error), headers={"Retry-After": "5" if isinstance(error, AgendaEnUso) else "60"})
    if isinstance(error, ErrorDePago):
        return HTTPException(503, str(error), headers={"Retry-After": "60"})
    if isinstance(error, ErrorInterno):
        return HTTPException(500, str(error))
    return HTTPException(400, str(error))


def _limite_escritura(request: Request) -> None:
    """El límite por IP de las tools de /mcp que escriben (RESERVAS_MCP_LLAMADAS_POR_MINUTO), en un balde aparte, para
    lo que escribe: reservar, cancelar y el panel."""
    _pasar(limites.actuales().rest, request)


def _limite_lectura(request: Request) -> None:
    """El límite por IP de las tools de /mcp que leen (RESERVAS_MCP_LECTURAS_POR_MINUTO), en un balde aparte, para lo
    que solo lee: negocios, servicios, horarios y ver una reserva."""
    _pasar(limites.actuales().lectura, request)


def _pasar(balde: limites.PorMinuto, request: Request, cuantos: int = 1) -> None:
    espera = balde.pasar(limites.ip_del_pedido(request.scope), cuantos)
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
        nombres = nombres_de_mas(cuerpo.model_extra)
        que = f"No se acepta {nombres}" if nombres else "No se aceptan campos de más"
        permitidos = ", ".join(type(cuerpo).model_fields)
        raise HTTPException(422, f"{que}: solo {permitidos}. {_SIN_SALUD}")


_CODIGO = ("El código para ver y cancelar: 32 letras, números, «-» o «_». Lo genera el navegador al reservar (la API "
           "guarda solo su huella y nunca lo devuelve) o llega por mail cuando el turno queda confirmado.")


class PedidoDeReserva(_Cuerpo):
    horario_id: str = Field(description="El horario_id que devolvió la lista de horarios, tal cual.")
    nombre: str = Field(description="Nombre y apellido de la persona que va al turno.")
    telefono: str = Field(description="Teléfono de Argentina, con característica.")
    email: str | None = Field(None, description="Opcional.")
    codigo: str | None = Field(None, description="Opcional. " + _CODIGO + " Mandá el mismo en los reintentos del "
                                                 "mismo pedido: un pedido repetido no registra un código nuevo.")
    via: str | None = Field(None, description="Opcional. De qué link llegó la persona: qr, instagram, google, "
                                              "whatsapp_link, link u otro (lo que no es de la lista se guarda como «otro»; sin "
                                              "via, «link»). La página lo saca del parámetro «via» de su dirección. "
                                              "Sirve solo para contar: no cambia nada de la reserva.")
    politica_version: int | None = Field(None, strict=True, description="Opcional. La versión de la política de "
                                         "cancelación que la página le mostró a la persona (politica.version de los "
                                         "servicios). Si ya no es la vigente, 409 y no reserva: hay que mostrarle la "
                                         "nueva.")


class ConsultaDeReserva(_Cuerpo):
    codigo: str | None = Field(None, description=_CODIGO + " Si viene, vale el código y no se mira el teléfono.")
    telefono: str | None = Field(None, description="El teléfono con el que se reservó, si no se tiene el código. "
                                                   "Sirve solo para ver, y solo hasta que termina el turno.")


class CodigoDeLaReserva(_Cuerpo):
    codigo: str = Field(description=_CODIGO)


@router.get("/salud", response_model=salud.Salud, dependencies=[Depends(_limite_lectura)])
def ver_salud(response: Response):
    """Cómo está el servicio: solo sí o no, el commit corto y los minutos desde la última búsqueda de pagos. Público y
    sin secretos (ver salud.py)."""
    response.headers["Cache-Control"] = "no-store"
    return salud.salud()


@router.get("/negocios", response_model=NegociosEncontrados, dependencies=[Depends(_limite_lectura)])
def negocios(rubro: str | None = None, zona: str | None = None, texto: str | None = None):
    """Negocios activos, como la tool buscar_negocios. Todos los filtros son opcionales."""
    try:
        with reservas.errores_de_la_base():
            return catalogo.buscar_negocios(rubro, zona, texto)
    except ErrorDeConsulta as error:
        raise _http(error) from None


class Busqueda(_Cuerpo):
    """Los filtros de buscar_turnos, para mandarlos en el cuerpo: lo que escribe la persona y su ubicación no van en la
    dirección, que queda en el registro de accesos (decisiones.md, día 2). Es lo que usa /reservar/buscar."""
    que: str | None = Field(None, description="Qué servicio busca: «limpieza dental». Con «demo», solo los de demostración.")
    categoria: str | None = Field(None, description="odontologia, estetica, kinesiologia, nutricion, peluqueria, "
                                                    "barberia, veterinaria u otro.")
    barrio: str | None = Field(None, description="Un barrio o una localidad de las listas fijas. No va con lat y lng.")
    lat: float | None = None
    lng: float | None = None
    radio_km: float | None = Field(None, description="Solo con lat y lng. 5 si no viene; máximo 15.")
    desde: str | None = Field(None, description="AAAA-MM-DD (Argentina). Sin fechas, los próximos 7 días.")
    hasta: str | None = Field(None, description="AAAA-MM-DD, incluido. Como mucho 14 días por búsqueda.")
    franja: str | None = Field(None, description="manana, tarde o noche; «cualquiera»: sin mirar la hora.")
    precio_maximo: int | None = Field(None, strict=True, description="En pesos.")
    limite: int | None = Field(None, strict=True, description="De 1 a 10. 5 si no viene.")
    via: str | None = Field(None, description="De qué link llegó la persona a la página. Solo para contar.")


def _buscar(via: object, **filtros) -> buscador.TurnosEncontrados:
    try:
        with reservas.errores_de_la_base():
            encontrados = buscador.buscar_turnos(filtros.pop("que"), **filtros)
    except ErrorDeConsulta as error:
        raise _http(error) from None
    # Solo números: una «busqueda_red» por cada negocio que salió como opción. Nada de lo que se escribió. Como en
    # los servicios, cuenta solo con via (la manda la página): sin via no cuenta nada (chequeo_render.py, un curl).
    if via is not None:
        metricas.contar_varios("busqueda_red", [opcion.negocio_id for opcion in encontrados.opciones], "web",
                               metricas.via_para("web", via))
    return encontrados


@router.get("/buscar", response_model=buscador.TurnosEncontrados, dependencies=[Depends(_limite_lectura)])
def buscar(que: str | None = None, categoria: str | None = None, barrio: str | None = None, lat: float | None = None,
           lng: float | None = None, radio_km: float | None = None, desde: str | None = None, hasta: str | None = None,
           franja: str | None = None, precio_maximo: int | None = None, limite: int | None = None,
           via: str | None = None):
    """Turnos libres en varios negocios, como la tool buscar_turnos (devuelve exactamente lo mismo). No retiene ni
    reserva nada. Con «via» (la de la página: qr, instagram, google…) cuenta una «busqueda_red» por cada negocio que
    salió como opción: solo números, nada de lo que se escribió. Sin via no cuenta nada. No cambia el resultado.

    Ojo: los filtros van en la dirección. El log de accesos de la API los tapa (SinCodigoEnElLog), pero la página usa el
    POST de abajo, que no los pone ahí.
    Errores: 422 si un filtro no se entiende y 503 si la base no contesta.
    """
    return _buscar(via, que=que, categoria=categoria, barrio=barrio, lat=lat, lng=lng, radio_km=radio_km, desde=desde,
                   hasta=hasta, franja=franja, precio_maximo=precio_maximo, limite=limite)


@router.post("/buscar", response_model=buscador.TurnosEncontrados, dependencies=[Depends(_limite_lectura)])
def buscar_desde_la_pagina(cuerpo: Busqueda):
    """Lo mismo que el GET, con los filtros en el cuerpo. Tampoco escribe nada más que el contador: es una lectura, y
    va con el límite de las lecturas."""
    _sin_campos_de_mas(cuerpo)
    return _buscar(**cuerpo.model_dump())


@router.get("/buscar/filtros", response_model=buscador.FiltrosDelBuscador, dependencies=[Depends(_limite_lectura)])
def filtros_del_buscador():
    """Las listas fijas para armar la página /reservar/buscar sin copiarlas en la web: categorías, localidades con sus
    barrios, franjas y los máximos. No lee la base."""
    return buscador.filtros()


@router.get("/negocios/{negocio_id}/servicios", response_model=ServiciosDelNegocio,
            dependencies=[Depends(_limite_lectura)])
def servicios(negocio_id: str, via: str | None = None):
    """Los servicios que se pueden reservar en un negocio, como la tool ver_servicios.

    «via» (opcional) la manda la página para reservar, con el parámetro de su dirección: con via, cuenta una visita al
    negocio (solo el número, por día y via; ver metricas.py). Sin via no cuenta nada. No cambia la respuesta.
    """
    try:
        with reservas.errores_de_la_base():
            ficha = catalogo.ver_servicios(negocio_id)
    except ErrorDeConsulta as error:
        raise _http(error) from None
    if via is not None:
        metricas.contar("visita", ficha.negocio.id, "web", metricas.via_para("web", via))
    return ficha


@router.get("/negocios/{negocio_id}/ficha", response_model=ficha.FichaPublica, dependencies=[Depends(_limite_lectura)])
def ver_ficha(negocio_id: str):
    """La ficha de un negocio, como la tool ver_negocio: barrio, matrícula verificada o no, política de cancelación,
    asistencia, antigüedad, si toma señas y el primer horario libre de hoy y de mañana de cada servicio."""
    try:
        with reservas.errores_de_la_base():
            return ficha.ver_negocio(negocio_id)
    except ErrorDeConsulta as error:
        raise _http(error) from None


@router.get("/negocios/{negocio_id}/pagina", response_model=pagina.PaginaDelNegocio,
            dependencies=[Depends(_limite_lectura)])
def ver_pagina(negocio_id: str, url: str | None = None):
    """Lo que necesita la página pública del negocio (/reservar?n=…): su ficha, el título y la descripción, si se
    indexa y sus datos estructurados (JSON-LD), que son null en un negocio de demostración o de prueba. Solo para la
    web: no hay una tool igual. «url» (opcional) es la dirección pública de esa página, que la web sabe y la API no: va
    en los datos estructurados solo si es exactamente la de ese negocio (si no, 422)."""
    try:
        with reservas.errores_de_la_base():
            return pagina.de(negocio_id, url)
    except ErrorDeConsulta as error:
        raise _http(error) from None


@router.get("/negocios/{negocio_id}/horarios", response_model=HorariosLibres, dependencies=[Depends(_limite_lectura)])
def horarios(negocio_id: str, servicio_id: str, desde: str | None = None, hasta: str | None = None):
    """Horarios libres de un servicio. Público, como la tool: es lo mismo que va a mostrar la web para reservar.

    «desde» y «hasta» son días de Argentina (AAAA-MM-DD), los dos incluidos. Sin fechas, los próximos 7 días.
    """
    try:
        with reservas.errores_de_la_base():
            return consultar_horarios(negocio_id, servicio_id, desde, hasta)
    except ErrorDeConsulta as error:
        raise _http(error) from None


class ReservaDeLaWeb(ReservaPublica):
    codigo_vale: bool | None = Field(description="Si vino un código: true si sirve para ver y cancelar esta reserva. "
                                                 "Puede ser false si la reserva ya existía (ya_existia) y se hizo "
                                                 "con otro código o por un agente: el código solo se registra al "
                                                 "crearla. null si no vino código.")


@router.get("/negocios/{negocio_id}/agenda", response_model=agenda.Agenda, dependencies=[Depends(_limite_lectura)])
def ver_agenda(request: Request, negocio_id: str, response: Response, formato: Literal["json", "csv", "csv_ar"] = "json",
               x_clave: str | None = Header(None, alias="X-Clave"),
               x_agenda: str | None = Header(None, alias="X-Agenda")):
    """Los turnos de hoy y mañana (Argentina) y los números del día, para la página /reservar/agenda (ver agenda.py).

    De cada turno: hora, servicio, profesional, estado, seña paga, canal, via y la inicial del nombre; nunca teléfono,
    email ni código. Un negocio real, con la llave de su link privado en X-Agenda (la del dueño: ver llave_agenda.py) o
    con ADMIN_CLAVE en X-Clave (la de Aparecé: no se le da al negocio); el demo, también sin nada. Con la llave o la
    clave sale el número de reserva (para marcar la asistencia o cancelar) y se puede bajar en CSV (formato=csv o
    csv_ar). Una llave que no es la de este negocio da 401, aunque sea el demo.
    """
    con_clave = x_clave is not None or x_agenda is not None
    try:
        # Mirar si es el demo ya es una consulta: con la base ocupada, 503 como cualquier lectura (no un 500).
        with reservas.errores_de_la_base():
            sin_clave_alcanza = not con_clave and formato == "json" and agenda.es_demo(negocio_id)
        if x_agenda is not None:
            _solo_el_dueno(negocio_id, x_agenda)
        elif not sin_clave_alcanza:
            _solo_admin(request, x_clave)
            con_clave = True
        with reservas.errores_de_la_base():
            datos = agenda.ver(negocio_id, con_clave=con_clave, del_dueno=x_agenda is not None)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None
    if formato in ("csv", "csv_ar"):
        planilla = agenda.a_csv(datos, para_excel_en_castellano=formato == "csv_ar")
        nombre = f"agenda-{datos.dias[0].fecha}.csv"
        return Response(planilla, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{nombre}"',
                                 "Cache-Control": "no-store"})
    response.headers["Cache-Control"] = "no-store"
    return datos


class Asistencia(_Cuerpo):
    estado: Literal["asistio", "ausente"] = Field(description="asistio (vino) o ausente (faltó). Nada más: sin notas.")


class TurnoDeLaAgenda(BaseModel):
    """Lo que responden las acciones del dueño (cancelar, «vino», «faltó», deshacer): cómo quedó el turno y nada más.

    No es ReservaPublica a propósito: con la llave de la agenda no sale el nombre entero, el teléfono ni el email de
    nadie (decisiones.md, «La agenda del dueño»), y la llave de la agenda del demo se muestra en las charlas. La agenda
    se vuelve a leer después de cada acción: ahí va la inicial."""
    reserva_id: str
    estado: str = Field(description="confirmada, cancelada, asistio o ausente.")


def _como_quedo(reserva: ReservaPublica) -> TurnoDeLaAgenda:
    return TurnoDeLaAgenda(reserva_id=reserva.reserva_id, estado=reserva.estado)


_LINK_VIEJO = "Ese link de la agenda no anda: puede que lo hayan cambiado. Pedile el nuevo a Aparecé."


def _solo_el_dueno(negocio_id: str, x_agenda: str | None) -> None:
    """La llave del link privado de la agenda de ESTE negocio (ver llave_agenda.py). Si no es, 401: no dice si el
    negocio existe ni si tiene link."""
    with reservas.errores_de_la_base():
        if llave_agenda.vale(negocio_id, x_agenda):
            return
    raise HTTPException(401, _LINK_VIEJO)


@router.post("/negocios/{negocio_id}/agenda/reservas/{reserva_id}/cancelacion", response_model=TurnoDeLaAgenda,
             dependencies=[Depends(_limite_escritura)])
def cancelar_desde_la_agenda(negocio_id: str, reserva_id: str, x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño cancela un turno de SU negocio desde su agenda, con la llave de su link en X-Agenda. Lo mismo que la
    cancelación del panel: le avisa a la persona por mail, si dejó el suyo. Una reserva de otro negocio da 404."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return _como_quedo(reservas.cancelar_por_el_negocio(reserva_id, negocio_id=negocio_id))
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/reservas/{reserva_id}/asistencia", response_model=TurnoDeLaAgenda,
             dependencies=[Depends(_limite_escritura)])
def marcar_asistencia_desde_la_agenda(negocio_id: str, reserva_id: str, cuerpo: Asistencia,
                                      x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño marca si la persona vino o faltó, en un turno de SU negocio, con la llave de su link en X-Agenda. Las
    mismas reglas que en el panel. Una reserva de otro negocio da 404."""
    _sin_campos_de_mas(cuerpo)
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return _como_quedo(reservas.marcar_asistencia(reserva_id, cuerpo.estado, negocio_id=negocio_id))
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/reservas/{reserva_id}/asistencia/deshacer",
             response_model=TurnoDeLaAgenda,
             dependencies=[Depends(_limite_escritura)])
def deshacer_asistencia_desde_la_agenda(negocio_id: str, reserva_id: str,
                                        x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño saca un «vino» o «faltó» que puso por error en un turno de SU negocio, hasta 24 horas después."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return _como_quedo(reservas.deshacer_asistencia(reserva_id, negocio_id=negocio_id))
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/reservas/{reserva_id}/telefono",
             response_model=ver_telefono.TelefonoDelTurno, dependencies=[Depends(_limite_escritura)])
def ver_telefono_desde_la_agenda(negocio_id: str, reserva_id: str, response: Response,
                                 x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño ve el teléfono de la persona de UN turno de SU negocio, con la llave de su link en X-Agenda.

    Es el único lugar donde sale el teléfono: no va en la lista de la agenda, en la planilla ni en ningún mail. La clave
    del panel no alcanza. En un demo, 409 aunque traiga su llave. Una reserva de otro negocio da 404, y una que no llegó a
    ser un turno (nunca se confirmó ni entró un pago), 409. Es un POST para que nada lo guarde ni lo pida solo: no cambia
    nada."""
    response.headers["Cache-Control"] = "no-store"
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        with reservas.errores_de_la_base():
            return ver_telefono.ver(reserva_id, negocio_id=negocio_id)
    except (reservas.ErrorDeConsulta, HTTPException) as falla:
        # Los errores tampoco se guardan: FastAPI no les pone lo que se cargó en «response».
        error = falla if isinstance(falla, HTTPException) else _http(falla)
        raise HTTPException(error.status_code, error.detail,
                            headers={**(error.headers or {}), "Cache-Control": "no-store"}) from None


async def _llave_del_formulario(request: Request) -> str:
    """El campo «llave» del formulario, que es lo único que lleva. Vacía si no vino así."""
    try:
        campos = parse_qs((await request.body()).decode("ascii"), strict_parsing=True, max_num_fields=1)
    except ValueError:
        return ""
    return campos.get("llave", [""])[0]


@router.post("/negocios/{negocio_id}/agenda/reservas/{reserva_id}/recordatorio", status_code=303,
             response_class=RedirectResponse)
def recordar_desde_la_agenda(negocio_id: str, reserva_id: str, request: Request,
                             llave: str = Depends(_llave_del_formulario)) -> Response:
    """El dueño abre WhatsApp con el recordatorio de un turno de SU negocio ya escrito. No manda nada.

    Es un formulario (`application/x-www-form-urlencoded`, con la llave de su link en `llave`) que se abre en una pestaña
    nueva: responde 303 a wa.me. Así el teléfono y el nombre van solo en esa redirección y ninguna página los lee, y la
    llave no queda en la dirección. Si no se puede, una página corta que lo explica."""
    sin_guardar = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    try:
        _limite_escritura(request)
        _solo_el_dueno(negocio_id, llave)
        return RedirectResponse(recordar.preparar(reserva_id, negocio_id=negocio_id), 303, headers=sin_guardar)
    except (reservas.ErrorDeConsulta, HTTPException) as falla:
        error = falla if isinstance(falla, HTTPException) else _http(falla)
    pagina = _PAGINA.format(titulo="No abrimos WhatsApp", texto=html.escape(f"{error.detail} Cerrá esta pestaña para "
                                                                            "volver a tu agenda."))
    return HTMLResponse(pagina, error.status_code, headers={**(error.headers or {}), **sin_guardar})


@router.post("/negocios/{negocio_id}/agenda/reservas/{reserva_id}/aviso-de-cambio", status_code=303,
             response_class=RedirectResponse)
def avisar_un_cambio_desde_la_agenda(negocio_id: str, reserva_id: str, request: Request,
                                     llave: str = Depends(_llave_del_formulario)) -> Response:
    """«Avisar por WhatsApp»: el dueño abre WhatsApp con el aviso de que no va a poder atender UN turno de SU negocio,
    ya escrito, con un link para que la persona lo pase a otro horario o lo cancele. No manda nada: lo manda él.

    El mismo mecanismo que el recordatorio: un formulario con la llave de su link en `llave`, que responde 303 a wa.me.
    El link del mensaje es de ese turno solo, de un solo uso, vence cuando empieza el turno y acá queda solo su huella;
    pedir el aviso otra vez arma uno nuevo y deja sin efecto el anterior. De a un turno: no hay aviso masivo."""
    sin_guardar = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    try:
        _limite_escritura(request)
        _solo_el_dueno(negocio_id, llave)
        with reservas.errores_de_la_base():
            return RedirectResponse(reprogramar.avisar(negocio_id, reserva_id), 303, headers=sin_guardar)
    except (reservas.ErrorDeConsulta, HTTPException) as falla:
        error = falla if isinstance(falla, HTTPException) else _http(falla)
    pagina = _PAGINA.format(titulo="No abrimos WhatsApp", texto=html.escape(f"{error.detail} Cerrá esta pestaña para "
                                                                            "volver a tu agenda."))
    return HTMLResponse(pagina, error.status_code, headers={**(error.headers or {}), **sin_guardar})


@router.post("/negocios/{negocio_id}/agenda/devoluciones/{pago_id}/hecha", response_model=reprogramar.Devoluciones,
             dependencies=[Depends(_limite_escritura)])
def marcar_una_devolucion_hecha(negocio_id: str, pago_id: str, x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño marca que ya devolvió, desde su Mercado Pago, la seña de un turno que no pudo atender y la persona
    canceló. Aparecé no mueve plata: solo deja de mostrarla como pendiente. Devuelve las que quedan."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        with reservas.errores_de_la_base():
            return reprogramar.devolucion_hecha(negocio_id, pago_id)
    except ErrorDeConsulta as falla:
        raise _http(falla) from None


class HorarioNuevo(_Cuerpo):
    horario_id: str = Field(max_length=200)
    codigo: str = Field(max_length=64, description="El código para ver y cancelar que la página arma para el turno "
                                                   "nuevo, como al reservar.")


@router.get("/negocios/{negocio_id}/cambios/{reserva_id}", response_model=reprogramar.TurnoParaCambiar,
            dependencies=[Depends(_limite_lectura)])
def ver_el_turno_a_cambiar(negocio_id: str, reserva_id: str, response: Response,
                           x_cambio: str | None = Header(None, alias="X-Cambio")):
    """El turno que el negocio le pidió mover a la persona, con la llave del link que recibió en X-Cambio (no viaja en
    la dirección). 401 si la llave no es de ese negocio y ese turno, ya se usó o venció: no dice si el turno existe."""
    response.headers["Cache-Control"] = "no-store"
    try:
        with reservas.errores_de_la_base():
            return reprogramar.ver_con_el_link(negocio_id, reserva_id, x_cambio)
    except ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/cambios/{reserva_id}", response_model=reprogramar.TurnoCambiado,
             dependencies=[Depends(_limite_escritura)])
def cambiar_con_el_link(negocio_id: str, reserva_id: str, cuerpo: HorarioNuevo,
                        x_cambio: str | None = Header(None, alias="X-Cambio")):
    """La persona pasa ese turno a otro horario del mismo servicio, con su seña si la había pagado. Una sola operación:
    si el horario nuevo ya no está (409), el turno queda como estaba y el link sigue sirviendo."""
    _sin_campos_de_mas(cuerpo)
    try:
        with reservas.errores_de_la_base():
            return reprogramar.con_el_link(negocio_id, reserva_id, x_cambio, cuerpo.horario_id, codigo=cuerpo.codigo)
    except ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/cambios/{reserva_id}/cancelacion", response_model=reprogramar.TurnoPorElLink,
             dependencies=[Depends(_limite_escritura)])
def cancelar_con_el_link(negocio_id: str, reserva_id: str, x_cambio: str | None = Header(None, alias="X-Cambio")):
    """La persona cancela, con el link, el turno que el negocio le pidió mover. Si había pagado la seña, al dueño le
    queda como pendiente devolverla."""
    try:
        with reservas.errores_de_la_base():
            return reprogramar.cancelar_con_el_link(negocio_id, reserva_id, x_cambio)
    except ErrorDeConsulta as falla:
        raise _http(falla) from None


class ResumenPorMail(_Cuerpo):
    llave: str = Field(max_length=200, description="La que lleva el link del mail.")
    recibir: bool = Field(description="false: no recibirlo más. true: volver a recibirlo.")


@router.post("/negocios/{negocio_id}/resumen", response_model=resumen.Suscripcion,
             dependencies=[Depends(_limite_escritura)])
def cambiar_el_resumen(negocio_id: str, cuerpo: ResumenPorMail):
    """El dueño deja de recibir el resumen semanal, o lo vuelve a recibir, con el link que lleva cada mail. Es un POST y
    no alcanza con abrir el link: los antivirus de correo los abren solos."""
    _sin_campos_de_mas(cuerpo)
    try:
        with reservas.errores_de_la_base():
            return resumen.cambiar(negocio_id, cuerpo.llave, cuerpo.recibir, ahora=reservas._ahora())
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


class HorarioParaOcupar(_Cuerpo):
    dia: date = Field(description="AAAA-MM-DD, Argentina.")
    hora: str = Field(description="HH:MM de inicio, Argentina, en múltiplos de 5 minutos.")
    duracion_minutos: int | None = Field(None, description="Cuánto dura. O esto, o servicio_id.")
    servicio_id: str | None = Field(None, description="Dura lo que dura ese servicio.")
    recurso_id: str | None = Field(None, description="De quién es la agenda. Hace falta si atiende más de uno.")
    rotulo: Literal["whatsapp", "telefono", "mostrador"] | None = Field(None, description="Por dónde lo dio. Nada de "
                                                                                         "la persona: no hay notas.")


class DiasParaCerrar(_Cuerpo):
    desde: date = Field(description="El primer día cerrado, AAAA-MM-DD.")
    hasta: date | None = Field(None, description="El último día cerrado. Sin esto, uno solo.")
    recurso_id: str | None = Field(None, description="Solo la agenda de ese profesional. Sin esto, todo el negocio.")


@router.post("/negocios/{negocio_id}/agenda/bloqueos", response_model=bloqueos.BloqueoDeLaAgenda, status_code=201,
             dependencies=[Depends(_limite_escritura)])
def ocupar_desde_la_agenda(negocio_id: str, cuerpo: HorarioParaOcupar,
                           x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño ocupa un horario que dio por fuera (WhatsApp, teléfono, mostrador): deja de ofrecerse. No es una reserva
    y no lleva datos de la persona. Si ya hay una reserva o alguien está pagando la seña, 409 y no cambia nada."""
    _sin_campos_de_mas(cuerpo)
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return bloqueos.ocupar(negocio_id=negocio_id, dia=cuerpo.dia, hora=cuerpo.hora, servicio_id=cuerpo.servicio_id,
                               duracion_minutos=cuerpo.duracion_minutos, recurso_id=cuerpo.recurso_id,
                               rotulo=cuerpo.rotulo)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/bloqueos/{bloqueo_id}/liberacion", response_model=bloqueos.Hecho,
             dependencies=[Depends(_limite_escritura)])
def liberar_desde_la_agenda(negocio_id: str, bloqueo_id: str, x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño libera un horario que había ocupado. Una reserva no se libera por acá: se cancela."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return bloqueos.liberar(bloqueo_id, negocio_id=negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/cierres", response_model=bloqueos.CierreHecho, status_code=201,
             dependencies=[Depends(_limite_escritura)])
def cerrar_dias_desde_la_agenda(negocio_id: str, cuerpo: DiasParaCerrar,
                                x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño cierra un día o un rango (vacaciones). Los turnos que ya estaban siguen en pie: dice cuántos son."""
    _sin_campos_de_mas(cuerpo)
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return bloqueos.cerrar(negocio_id=negocio_id, desde=cuerpo.desde, hasta=cuerpo.hasta,
                               recurso_id=cuerpo.recurso_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/cierres/{cierre_id}/apertura", response_model=bloqueos.Hecho,
             dependencies=[Depends(_limite_escritura)])
def abrir_dias_desde_la_agenda(negocio_id: str, cierre_id: str, x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño vuelve a abrir días que estaban cerrados."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return bloqueos.abrir(cierre_id, negocio_id=negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


# --- «No atiendo» (ausencias.py): todo con la llave del dueño ---


@router.get("/negocios/{negocio_id}/agenda/ausencias", response_model=ausencias.Ausencias,
            dependencies=[Depends(_limite_lectura)])
def ver_ausencias(negocio_id: str, response: Response, x_agenda: str | None = Header(None, alias="X-Agenda")):
    """Las ausencias que vienen (del negocio o de un profesional) y los turnos que hay que mover."""
    response.headers["Cache-Control"] = "no-store"  # trae el rótulo, que es del dueño: no se guarda en ningún caché
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return ausencias.ver(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/ausencias/vista", response_model=ausencias.VistaPrevia,
             dependencies=[Depends(_limite_escritura)])
def ver_antes_de_guardar_una_ausencia(negocio_id: str, cuerpo: ausencias.AusenciaNueva,
                                      x_agenda: str | None = Header(None, alias="X-Agenda")):
    """Antes de guardar: el resumen («Dr. Luis no atiende del 11 al 22 de enero») y los turnos ya dados que caen
    adentro, con la hora, el servicio y la inicial. No cambia nada."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return ausencias.vista_previa(negocio_id, cuerpo)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/ausencias", response_model=ausencias.Ausencias, status_code=201,
             dependencies=[Depends(_limite_escritura)])
def cargar_una_ausencia(negocio_id: str, cuerpo: ausencias.AusenciaConTurnos,
                        x_agenda: str | None = Header(None, alias="X-Agenda")):
    """«No atiendo»: quién, desde, hasta, todo el día o unas horas, y si se repite. Ningún turno ya dado se cancela ni
    se mueve solo: con «turnos» se dice qué se hace con cada uno."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return ausencias.cargar(negocio_id, cuerpo)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/ausencias/hoy", response_model=ausencias.HoyNoLlego,
             dependencies=[Depends(_limite_escritura)])
def hoy_no_llego(negocio_id: str, cuerpo: ausencias.QuienNoLlega,
                 x_agenda: str | None = Header(None, alias="X-Agenda")):
    """«Hoy no llego»: cierra desde ahora hasta el fin del día, para un profesional o para todos, y devuelve los turnos
    de hoy por hora. No cancela ninguno ni le avisa a nadie: cada aviso lo manda el dueño."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return ausencias.hoy_no_llego(negocio_id, cuerpo.recurso_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.put("/negocios/{negocio_id}/agenda/ausencias/{ausencia_id}", response_model=ausencias.Ausencias,
            dependencies=[Depends(_limite_escritura)])
def cambiar_una_ausencia(negocio_id: str, ausencia_id: str, cuerpo: ausencias.AusenciaCambiada,
                         x_agenda: str | None = Header(None, alias="X-Agenda")):
    """Editar una ausencia: valen los datos nuevos enteros. Con la «huella» que se veía: si otra persona la cambió en el
    medio, 409 y no se pisa nada."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return ausencias.cambiar(negocio_id, ausencia_id, cuerpo)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/ausencias/{ausencia_id}/vista", response_model=ausencias.VistaPrevia,
             dependencies=[Depends(_limite_escritura)])
def ver_antes_de_cambiar_una_ausencia(negocio_id: str, ausencia_id: str, cuerpo: ausencias.AusenciaNueva,
                                      x_agenda: str | None = Header(None, alias="X-Agenda")):
    """Lo mismo que la vista de antes de guardar, para una ausencia que se está editando (puede haber empezado ya)."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return ausencias.vista_previa(negocio_id, cuerpo, ausencia_id=ausencia_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/ausencias/{ausencia_id}/acortar", response_model=ausencias.Ausencias,
             dependencies=[Depends(_limite_escritura)])
def acortar_una_ausencia(negocio_id: str, ausencia_id: str, cuerpo: ausencias.HastaCuando,
                         x_agenda: str | None = Header(None, alias="X-Agenda")):
    """«Vuelvo antes»: el nuevo último día. Lo que se abre se le ofrece a la lista de espera. Con la «huella» que se
    veía, como al editar."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return ausencias.acortar(negocio_id, ausencia_id, cuerpo.hasta, cuerpo.huella)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/ausencias/{ausencia_id}/baja", response_model=ausencias.Ausencias,
             dependencies=[Depends(_limite_escritura)])
def borrar_una_ausencia(negocio_id: str, ausencia_id: str, x_agenda: str | None = Header(None, alias="X-Agenda")):
    """Borra una ausencia: esos horarios vuelven a ofrecerse y sus turnos dejan de estar pendientes."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return ausencias.borrar(negocio_id, ausencia_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/reservas/{reserva_id}/ausencia", response_model=ausencias.Ausencias,
             dependencies=[Depends(_limite_escritura)])
def elegir_que_se_hace_con_un_turno(negocio_id: str, reserva_id: str, cuerpo: ausencias.Eleccion,
                                    x_agenda: str | None = Header(None, alias="X-Agenda")):
    """Desde los pendientes de la agenda: «Lo atiendo igual», «Lo atiende otro profesional» o «Hay que moverlo» para un
    turno de SU negocio que cae en una ausencia. Pasarlo a otro profesional no le avisa a la persona: eso lo hace el
    dueño."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        if cuerpo.reserva_id != reserva_id:
            raise HTTPException(422, "El turno del cuerpo no es el de la dirección.")
        return ausencias.elegir(negocio_id, reserva_id, cuerpo)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/demo/reinicio", response_model=demo_nueva.DemoNueva,
             dependencies=[Depends(_limite_escritura)])
def dejar_la_demo_como_nueva(negocio_id: str, x_agenda: str | None = Header(None, alias="X-Agenda")):
    """Entre una charla y otra: borra las reservas de prueba, la lista de espera y lo ocupado o cerrado a mano en un
    negocio de demostración. Con su llave en X-Agenda. Uno que no es de demostración da 403 y no se toca."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return demo_nueva.dejar_como_nueva(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/feriados/{dia}/apertura", response_model=bloqueos.Hecho,
             dependencies=[Depends(_limite_escritura)])
def abrir_feriado_desde_la_agenda(negocio_id: str, dia: date, x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño que no atiende los feriados abre uno puntual. Para volver a cerrarlo, cierra el día como cualquier otro."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        return bloqueos.abrir_feriado(negocio_id, dia)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/link", response_model=llave_agenda.LinkDeLaAgenda,
             dependencies=[Depends(_limite_escritura)])
def cambiar_mi_link(negocio_id: str, response: Response, x_agenda: str | None = Header(None, alias="X-Agenda")):
    """El dueño cambia su link: el nuevo sale una sola vez, en esta respuesta, y el viejo deja de andar al instante."""
    try:
        _solo_el_dueno(negocio_id, x_agenda)
        with reservas.errores_de_la_base():
            link = llave_agenda.generar(negocio_id=negocio_id, con_la_llave=x_agenda)
    except llave_agenda.LlaveVencida:
        raise HTTPException(401, _LINK_VIEJO) from None
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None
    response.headers["Cache-Control"] = "no-store"
    return link


# --- «Mis horarios»: la turnera, con la llave del dueño o con la clave del panel (turnera.py) ---


def _dueno_o_aparece(request: Request, negocio_id: str, x_agenda: str | None, x_clave: str | None) -> turnera.Quien:
    """Quién pide: el dueño (la llave de su link privado) o Aparecé (la clave del panel). Sin ninguna de las dos, 401."""
    if x_agenda is not None:
        _solo_el_dueno(negocio_id, x_agenda)
        return "dueno"
    _solo_admin(request, x_clave)
    return "aparece"


class TurnoYaDado(BaseModel):
    """Una fila de «turnos que ya tenía dados». Nada de la persona: un campo de más (un nombre, un teléfono) se rechaza
    entero. La página descarta esas columnas antes de mandar nada."""
    model_config = ConfigDict(extra="forbid")
    dia: date = Field(description="AAAA-MM-DD, Argentina.")
    hora: str = Field(max_length=5, description="HH:MM de inicio, en múltiplos de 5 minutos.")
    duracion_minutos: int = Field(description="Cuánto dura, en múltiplos de 5 minutos y hasta 12 horas.")
    recurso_id: str | None = Field(None, max_length=32, description="De quién es la agenda. Hace falta si atiende más de uno.")


FILAS_POR_PEDIDO = 50  # ver cargar_turnos_ya_dados


class TurnosYaDados(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turnos: list[TurnoYaDado] = Field(min_length=1, max_length=bloqueos.TOPE_DE_UNA_CARGA)


class TextoDelHorario(BaseModel):
    """O el texto como lo escribió el negocio, o el JSON de «Pegar turnera»: uno de los dos."""
    model_config = ConfigDict(extra="forbid")
    texto: str | None = Field(None, max_length=turnera_texto.LARGO_MAXIMO, description="El horario en palabras. Es un "
                              "dato: lo único que sale de ahí son días, horas y nombres. No se guarda.")
    turnera: turnera_texto.TurneraPegada | None = Field(None, description="La turnera con formato fijo.")


def _borrador(cuerpo: TextoDelHorario) -> turnera_texto.BorradorDeTurnera:
    if (cuerpo.texto is None) == (cuerpo.turnera is None):
        raise HTTPException(422, "Mandá el texto del horario o la turnera con formato fijo: uno de los dos.")
    try:
        return turnera_texto.interpretar(cuerpo.texto) if cuerpo.turnera is None else \
            turnera_texto.de_la_pegada(cuerpo.turnera)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None
    except ValidationError:
        # El intérprete armó algo que el borrador no acepta: es un texto que no se pudo leer, no una falla nuestra. Sin
        # repetir lo que decía el texto.
        raise HTTPException(422, "No pudimos armar un horario con ese texto. Escribilo más simple: los días y, por "
                                 "cada uno, de qué hora a qué hora.") from None


@router.get("/negocios/{negocio_id}/agenda/horarios", response_model=turnera.MisHorarios,
            dependencies=[Depends(_limite_lectura)])
def ver_mis_horarios(request: Request, negocio_id: str, response: Response, x_agenda: str | None = Header(None, alias="X-Agenda"),
                     x_clave: str | None = Header(None, alias="X-Clave")):
    """La turnera del negocio: la semana de cada profesional, lo que está cargado para más adelante, los días sueltos y
    el historial de cambios. Con la llave del dueño o la clave del panel."""
    try:
        _dueno_o_aparece(request, negocio_id, x_agenda, x_clave)
        response.headers["Cache-Control"] = "no-store"
        return turnera.ver(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.put("/negocios/{negocio_id}/agenda/horarios/profesionales/{recurso_id}/semana", response_model=turnera.MisHorarios,
            dependencies=[Depends(_limite_escritura)])
def cambiar_la_semana(request: Request, negocio_id: str, recurso_id: str, datos: turnera.SemanaNueva,
                      x_agenda: str | None = Header(None, alias="X-Agenda"),
                      x_clave: str | None = Header(None, alias="X-Clave")):
    """Cambia el horario semanal de un profesional, desde hoy o desde «vale_desde». No cancela ni mueve ningún turno ya
    dado: en «avisos» dice cuántos quedaron fuera del horario nuevo."""
    try:
        quien = _dueno_o_aparece(request, negocio_id, x_agenda, x_clave)
        return turnera.poner_semana(negocio_id, recurso_id, datos, quien=quien)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.put("/negocios/{negocio_id}/agenda/horarios/profesionales/{recurso_id}/dias/{dia}",
            response_model=turnera.MisHorarios, dependencies=[Depends(_limite_escritura)])
def poner_un_dia_suelto(request: Request, negocio_id: str, recurso_id: str, dia: date, datos: turnera.DiaNuevo,
                        x_agenda: str | None = Header(None, alias="X-Agenda"),
                        x_clave: str | None = Header(None, alias="X-Clave")):
    """Ese día puntual, ese profesional atiende en ese horario: un día con otro horario, o uno que normalmente no
    atiende. Para no atender un día está «cerrar el día»."""
    try:
        quien = _dueno_o_aparece(request, negocio_id, x_agenda, x_clave)
        return turnera.poner_dia(negocio_id, recurso_id, dia, datos, quien=quien)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/horarios/profesionales/{recurso_id}/dias/{dia}/baja",
             response_model=turnera.MisHorarios, dependencies=[Depends(_limite_escritura)])
def quitar_un_dia_suelto(request: Request, negocio_id: str, recurso_id: str, dia: date,
                         x_agenda: str | None = Header(None, alias="X-Agenda"),
                         x_clave: str | None = Header(None, alias="X-Clave")):
    """Saca el horario suelto de ese día: vuelve a valer el de la semana."""
    try:
        quien = _dueno_o_aparece(request, negocio_id, x_agenda, x_clave)
        return turnera.quitar_dia(negocio_id, recurso_id, dia, quien=quien)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/horarios/confirmacion", response_model=turnera.MisHorarios,
             dependencies=[Depends(_limite_escritura)])
def confirmar_la_turnera(request: Request, negocio_id: str, x_agenda: str | None = Header(None, alias="X-Agenda"),
                         x_clave: str | None = Header(None, alias="X-Clave")):
    """El dueño confirma su primera turnera: queda «para revisar» y no se ofrece nada hasta que Aparecé la apruebe."""
    try:
        quien = _dueno_o_aparece(request, negocio_id, x_agenda, x_clave)
        return turnera.dar_por_lista(negocio_id, quien=quien)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/horarios/deshacer", response_model=turnera.MisHorarios,
             dependencies=[Depends(_limite_escritura)])
def deshacer_el_ultimo_cambio(request: Request, negocio_id: str, x_agenda: str | None = Header(None, alias="X-Agenda"),
                              x_clave: str | None = Header(None, alias="X-Clave")):
    """Deshace el último cambio de horarios. Solo el último y una vez; 422 si no hay nada para deshacer."""
    try:
        quien = _dueno_o_aparece(request, negocio_id, x_agenda, x_clave)
        return turnera.deshacer(negocio_id, quien=quien)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@router.post("/negocios/{negocio_id}/agenda/horarios/borrador", response_model=turnera_texto.BorradorDeTurnera,
             dependencies=[Depends(_limite_escritura)])
def interpretar_un_horario(request: Request, negocio_id: str, cuerpo: TextoDelHorario, response: Response,
                           x_agenda: str | None = Header(None, alias="X-Agenda"),
                           x_clave: str | None = Header(None, alias="X-Clave")):
    """«Pasame tu horario»: arma un borrador de turnera con el texto del negocio (o valida el JSON de «Pegar turnera»).
    No guarda nada, ni el texto: el borrador se dibuja y se publica recién al confirmar."""
    _dueno_o_aparece(request, negocio_id, x_agenda, x_clave)
    response.headers["Cache-Control"] = "no-store"
    return _borrador(cuerpo)


@router.post("/negocios/{negocio_id}/agenda/bloqueos/varios", response_model=bloqueos.TurnosCargados)
def cargar_turnos_ya_dados(negocio_id: str, cuerpo: TurnosYaDados, request: Request,
                           x_agenda: str | None = Header(None, alias="X-Agenda"),
                           x_clave: str | None = Header(None, alias="X-Clave")):
    """Los turnos que el negocio ya tenía dados, de a varios: entran como horarios ocupados, sin nombre ni teléfono (un
    campo de más se rechaza). Dice fila por fila cuál entró y cuál no.

    Cada fila es un alta: para el límite de pedidos, una carga cuenta como un pedido por cada FILAS_POR_PEDIDO filas
    (un archivo de 1.000 filas, de a 100, entra en un minuto). Se cobra todo junto y antes de mirar nada: una carga que
    no entra no gasta lugares, y la espera que informa es la de la carga entera."""
    _pasar(limites.actuales().rest, request, 1 + (len(cuerpo.turnos) - 1) // FILAS_POR_PEDIDO)
    try:
        _dueno_o_aparece(request, negocio_id, x_agenda, x_clave)
        return bloqueos.ocupar_varios(negocio_id, [t.model_dump() for t in cuerpo.turnos])
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None



@router.post("/reservas", response_model=ReservaDeLaWeb, status_code=201,
             dependencies=[Depends(_limite_escritura)])
def reservar(pedido: PedidoDeReserva, response: Response):
    """Reserva un horario, como la tool reservar. 201 si la creó; 200 si ya estaba (mismo pedido repetido enseguida).

    Con seña queda retenida hasta «vence» y trae link_pago (Mercado Pago del negocio); sin seña, confirmada. Errores:
    404, 409 (ocupado, el horario ya pasó o quedó muy cerca, tope de 3 retenidas por teléfono, tope de 5 turnos sin
    seña a ese nombre y ese teléfono o el negocio no toma señas), 422 (datos), 429 (muchos pedidos), 503 (probá de
    nuevo: la base o Mercado Pago).
    """
    _sin_campos_de_mas(pedido)
    try:
        publica = flujo.reservar(pedido.horario_id, pedido.nombre, pedido.telefono, pedido.email, canal="web",
                                 codigo=pedido.codigo, via=pedido.via, politica_version=pedido.politica_version)
    except ErrorDeConsulta as error:
        raise _http(error) from None
    if publica.ya_existia:
        response.status_code = 200
    vale = None
    if pedido.codigo is not None:
        try:
            vale = True if not publica.ya_existia else reservas.codigo_vale(publica.reserva_id, pedido.codigo)
        except ErrorDeConsulta:
            vale = False  # la reserva está hecha: si no se pudo mirar, la página dice que use el mail o el número
    return ReservaDeLaWeb(**publica.model_dump(), codigo_vale=vale)


@router.post("/reservas/{reserva_id}/consulta", response_model=ReservaPublica,
             dependencies=[Depends(_limite_lectura)])
def ver_reserva(reserva_id: str, cuerpo: ConsultaDeReserva):
    """Una reserva, como la tool ver_reserva: con el número de reserva y el código para ver y cancelar, o el teléfono.
    Si no coinciden, 404 (igual que si no existiera); con el código de esa reserva y el turno ya terminado, 410. Es
    POST para que el código y el teléfono no viajen en la dirección."""
    _sin_campos_de_mas(cuerpo)
    try:
        return reservas.ver_reserva(reserva_id, cuerpo.telefono, codigo=cuerpo.codigo)
    except ErrorDeConsulta as error:
        raise _http(error) from None


@router.post("/reservas/{reserva_id}/cancelacion", response_model=ReservaPublica,
             dependencies=[Depends(_limite_escritura)])
def cancelar_reserva(reserva_id: str, cuerpo: CodigoDeLaReserva):
    """Cancela una reserva, como la tool cancelar_reserva: con el número de reserva y el código para ver y cancelar (el
    teléfono no alcanza). Cancelar de nuevo devuelve la reserva con un aviso. 404 si no coinciden; 410 si el código
    es de esa reserva pero el turno ya terminó; 409 si la reserva ya venció o el turno ya empezó."""
    _sin_campos_de_mas(cuerpo)
    try:
        return reservas.cancelar(reserva_id, codigo=cuerpo.codigo)
    except ErrorDeConsulta as error:
        raise _http(error) from None


class CambioDeHorario(_Cuerpo):
    codigo: str = Field(description=_CODIGO)
    horario_id: str = Field(max_length=200, description="El horario nuevo, de ver_horarios o buscar_turnos.")


@router.post("/reservas/{reserva_id}/cambio", response_model=ReservaPublica,
             dependencies=[Depends(_limite_escritura)])
def reprogramar_reserva(reserva_id: str, cuerpo: CambioDeHorario):
    """Pasa un turno confirmado a otro horario del mismo servicio, como la tool reprogramar_reserva: con el número de
    reserva y el código para ver y cancelar. Una vez por turno, hasta las horas de aviso de la política del negocio (24
    si no dice) y a un horario de los próximos 30 días. Devuelve la reserva nueva (otro número; el mismo código). 409
    si el horario ya no está (el turno queda como estaba), si ya se cambió una vez o si pasó el plazo."""
    _sin_campos_de_mas(cuerpo)
    try:
        with reservas.errores_de_la_base():
            return reprogramar.de_la_persona(reserva_id, cuerpo.horario_id, codigo=cuerpo.codigo)
    except ErrorDeConsulta as error:
        raise _http(error) from None


# --- La lista de espera ---


class PedidoDeEspera(_Cuerpo):
    servicio_id: str = Field(description="El servicio_id que devolvió la lista de servicios, tal cual.")
    desde: str = Field(description="Primer día que le sirve a la persona, AAAA-MM-DD (Argentina).")
    hasta: str = Field(description="Último día que le sirve, AAAA-MM-DD, incluido.")
    nombre: str = Field(description="Nombre y apellido de la persona que iría al turno.")
    email: str = Field(description="Obligatorio: ahí llega el mail para confirmar y el aviso cuando se libera un turno.")
    telefono: str | None = Field(None, description="Opcional. Teléfono de Argentina, con característica.")


class BajaDeEspera(_Cuerpo):
    llave: str = Field(max_length=200, description="La que lleva el link para salir de la lista (lo que sigue a «k=»).")


class ConfirmacionDeEspera(_Cuerpo):
    codigo: str = Field(max_length=200, description="El código del link del mail de confirmación (lo que sigue a «c=»).")


class OfertaDeEspera(_Cuerpo):
    codigo: str = Field(description="El código del link del mail de la oferta (lo que sigue a «c=»).")
    telefono: str | None = Field(None, description="El teléfono de la persona, si no lo dejó al anotarse: hace falta "
                                                   "para tomar el turno.")


@router.post("/negocios/{negocio_id}/espera", response_model=espera.EsperaPublica, status_code=201,
             dependencies=[Depends(_limite_escritura)])
def anotar_en_la_espera(negocio_id: str, pedido: PedidoDeEspera):
    """Anota a la persona en la lista de espera de un servicio, como la tool anotar_espera: solo si en esos días no hay
    horarios libres. Queda pendiente hasta que confirme con el link del mail. No es una reserva.

    Siempre 201 y la misma respuesta, también si ya estaba: lo que haya que decirle va por mail a su dirección.

    Errores: 404, 409 (el negocio no tiene lista de espera, hay horarios libres o esa persona ya está en 3 listas), 422
    (datos), 429 (muchos pedidos), 503 (probá de nuevo)."""
    _sin_campos_de_mas(pedido)
    try:
        return espera.anotar(negocio_id, pedido.servicio_id, pedido.desde, pedido.hasta, pedido.nombre, pedido.email,
                             pedido.telefono, canal="web")
    except ErrorDeConsulta as error:
        raise _http(error) from None


@router.post("/espera/{espera_id}/confirmacion", response_model=espera.Confirmada,
             dependencies=[Depends(_limite_escritura)])
def confirmar_la_espera(espera_id: str, cuerpo: ConfirmacionDeEspera):
    """La persona confirma que su email es suyo, con el link del mail, y entra en la lista de espera. Es un POST y no
    alcanza con abrir el link: los antivirus de correo los abren solos. 404, siempre igual, si el código no es el de esa
    espera; 410 si ya venció. Repetirlo no es un error."""
    _sin_campos_de_mas(cuerpo)
    try:
        return espera.confirmar_email(espera_id, cuerpo.codigo)
    except ErrorDeConsulta as error:
        raise _http(error) from None


@router.post("/espera/{espera_id}/baja", response_model=espera.Baja, dependencies=[Depends(_limite_escritura)])
def salir_de_la_espera(espera_id: str, cuerpo: BajaDeEspera):
    """La persona sale de la lista de espera con el link que lleva cada mail de la lista (no lo da ninguna respuesta). Es un POST y no
    alcanza con abrir el link: los antivirus de correo los abren solos. 404, siempre igual, si la llave no es la de
    esa espera. Repetirlo no es un error."""
    _sin_campos_de_mas(cuerpo)
    try:
        return espera.dar_de_baja(espera_id, cuerpo.llave)
    except ErrorDeConsulta as error:
        raise _http(error) from None


@router.post("/reservas/{reserva_id}/oferta", response_model=ReservaPublica,
             dependencies=[Depends(_limite_escritura)])
def tomar_la_oferta(reserva_id: str, cuerpo: OfertaDeEspera):
    """La persona toma el turno que se le ofreció por la lista de espera, con el número y el código del link del mail.

    Sin seña, queda confirmada por el camino de cualquier reserva sin seña (y la respuesta es esa reserva, con otro
    número). Con seña, devuelve la misma retenida con link_pago (Mercado Pago del negocio): se confirma solo cuando
    Mercado Pago avisa del pago, nunca acá. 404 si el número y el código no coinciden; 409 si la oferta ya venció, si
    ya no da el tiempo para pagar o si el negocio no cobra; 422 si falta el teléfono; 503 (probá de nuevo)."""
    _sin_campos_de_mas(cuerpo)
    try:
        return flujo.tomar_oferta(reserva_id, cuerpo.codigo, cuerpo.telefono)
    except ErrorDeConsulta as error:
        raise _http(error) from None


# --- Lo que llama Mercado Pago ---


mp_router = APIRouter(prefix="/api/reservas/mp", tags=["reservas"])


@mp_router.post("/avisos", include_in_schema=False)
async def aviso_de_mercado_pago(request: Request, tareas: BackgroundTasks) -> Response:
    """Aviso (webhook) de Mercado Pago. Valida la firma y guarda el aviso; responde enseguida y lo procesa después
    (consultar el pago a Mercado Pago puede tardar, y Mercado Pago espera la respuesta 22 segundos como mucho)."""
    largo = request.headers.get("content-length", "")
    if largo.isdigit() and int(largo) > flujo._LARGO_MAXIMO_AVISO:
        return Response(status_code=413)
    cuerpo = b""
    async for parte in request.stream():
        cuerpo += parte
        if len(cuerpo) > flujo._LARGO_MAXIMO_AVISO:
            return Response(status_code=413)
    try:
        estado, evento = await run_in_threadpool(
            lambda: flujo.recibir_aviso(query=dict(request.query_params), encabezados=dict(request.headers),
                                        cuerpo=cuerpo))
    except reservas.ErrorDeConsulta:
        return Response(status_code=503)  # la base no respondió: Mercado Pago reintenta
    if evento is not None:
        tareas.add_task(flujo.procesar_evento, evento)
    return Response(status_code=estado)


# --- Lo que llama la agenda externa de un negocio ---


agendas_router = APIRouter(prefix="/api/reservas/agendas", tags=["reservas"])


@agendas_router.post("/{fuente}/avisos", include_in_schema=False)
async def aviso_de_una_agenda(fuente: str, request: Request, tareas: BackgroundTasks) -> Response:
    """Algo cambió en la agenda externa de un negocio. Se valida la firma, se responde enseguida y después se leen los
    cambios. 404 con una agenda que no hay o que no manda avisos."""
    largo = request.headers.get("content-length", "")
    if largo.isdigit() and int(largo) > flujo._LARGO_MAXIMO_AVISO:
        return Response(status_code=413)
    cuerpo = b""
    async for parte in request.stream():
        cuerpo += parte
        if len(cuerpo) > flujo._LARGO_MAXIMO_AVISO:
            return Response(status_code=413)
    try:
        estado, negocio_id = await run_in_threadpool(
            lambda: agendas.recibir_aviso(fuente, query=dict(request.query_params), encabezados=dict(request.headers),
                                          cuerpo=cuerpo))
    except reservas.ErrorDeConsulta:
        return Response(status_code=503)
    if negocio_id is not None:
        tareas.add_task(agendas.conciliar, negocio_id)
    return Response(status_code=estado)


_PAGINA = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>{titulo} · Aparecé</title>
<style>body{{font-family:system-ui,sans-serif;max-width:36rem;margin:3rem auto;padding:0 1rem;line-height:1.5}}</style>
</head><body><h1>{titulo}</h1><p>{texto}</p></body></html>"""


# Con el límite por IP de las lecturas, como las demás rutas sin clave que consultan la base.
@mp_router.get("/oauth/vuelta", include_in_schema=False, dependencies=[Depends(_limite_lectura)])
def vuelta_de_mercado_pago(code: str | None = None, state: str | None = None, error: str | None = None) -> HTMLResponse:
    """Adonde vuelve el dueño del negocio después de autorizar en Mercado Pago (MP_RESERVAS_REDIRECT_URI)."""
    try:
        vuelta = proveedor("mercadopago").completar_conexion(code, state=state, error=error)
    except reservas.ErrorDeConsulta as falla:
        vuelta = Vuelta(503, "Probá de nuevo", str(falla))
    pagina = _PAGINA.format(titulo=html.escape(vuelta.titulo), texto=html.escape(vuelta.texto))
    # Sin guardar en caché ni pasar la dirección (con el code) a otro sitio.
    return HTMLResponse(pagina, status_code=vuelta.estado_http,
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


# Antes que nada en el router, por las dudas: «google» nunca se toma por el nombre de otra agenda.
@agendas_router.get("/google/oauth/vuelta", include_in_schema=False, dependencies=[Depends(_limite_lectura)])
def vuelta_de_google(code: str | None = None, state: str | None = None, error: str | None = None) -> HTMLResponse:
    """Adonde vuelve el dueño del negocio después de dar el permiso en Google (GOOGLE_RESERVAS_REDIRECT_URI)."""
    try:
        vuelta = google_conexion.recibir_vuelta(code=code, state=state, error=error)
    except reservas.ErrorDeConsulta as falla:
        vuelta = google_conexion.Vuelta(503, "Probá de nuevo", str(falla))
    pagina = _PAGINA.format(titulo=html.escape(vuelta.titulo), texto=html.escape(vuelta.texto))
    # Sin guardar en caché ni pasar la dirección (con el code) a otro sitio.
    return HTMLResponse(pagina, status_code=vuelta.estado_http,
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


# --- Panel (con ADMIN_CLAVE) ---


PANEL_SIN_CONFIGURAR = ("El panel de reservas no abre: revisá ADMIN_CLAVE en el servicio (tiene que estar y ser larga: "
                        "docs/reservas/deploy.md).")


def _solo_admin(request: Request, x_clave: str | None = Header(None, alias="X-Clave")) -> None:
    clave = clave_admin()
    # Acá esta clave decide en qué cuenta se cobran las señas: tiene que ser larga y al azar. Los intentos fallidos se
    # cuentan junto con los del panel de siempre, que usa la misma clave: lo hace quien registra el módulo (main.py).
    # A quien pregunta sin clave no se le dice si falta o si es corta: «es corta» le avisaría que vale la pena probar.
    # Cuál de las dos es queda en el log, para quien configura.
    if not clave or len(clave) < LARGO_MINIMO_CLAVE_ADMIN:
        registro.warning("Reservas: el panel no abre porque ADMIN_CLAVE %s", "falta" if not clave else
                         f"tiene menos de {LARGO_MINIMO_CLAVE_ADMIN} caracteres")
        raise HTTPException(503, PANEL_SIN_CONFIGURAR)
    request.app.state.controlar_clave(request, x_clave, clave)


admin_router = APIRouter(prefix="/api/reservas/admin", tags=["reservas"], route_class=_Ruta,
                         dependencies=[Depends(_limite_escritura), Depends(_solo_admin)])


@admin_router.get("/negocios", response_model=alta.NegociosDelPanel)
def ver_negocios_del_panel():
    """Los negocios reales, activos o no, para la pantalla de alta (/admin/reservas/alta). Sin los demos."""
    try:
        return alta.listar()
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.get("/id-de-negocio", response_model=alta.IdPropuesto)
def proponer_id_de_negocio(nombre: str):
    """El id legible que le tocaría a un negocio con ese nombre («consultorio-dra-perez»), con -2 si ya está."""
    try:
        return alta.proponer_id(nombre)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.post("/negocios", response_model=alta.Ficha, status_code=201)
def dar_de_alta_un_negocio(datos: alta.NegocioNuevo):
    """Da de alta un negocio real, con sus servicios, profesionales y horario (ver alta.py). Nace activo y sin Mercado
    Pago: hasta que lo conecta, sus servicios con seña no se reservan. 409 si el id ya está."""
    try:
        return alta.crear(datos)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.get("/negocios/{negocio_id}", response_model=alta.Ficha)
def ver_ficha_de_un_negocio(negocio_id: str):
    """Todo lo cargado de un negocio real, para editarlo."""
    try:
        return alta.ver(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.put("/negocios/{negocio_id}", response_model=alta.Ficha)
def editar_un_negocio(negocio_id: str, datos: alta.NegocioEditado):
    """Cambia los datos de un negocio real (el id, nunca). Lo que no viene en la lista queda inactivo, no se borra; las
    reservas ya hechas conservan el servicio, el precio y la seña que tenían."""
    try:
        return alta.editar(negocio_id, datos)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.get("/listas-de-ficha", response_model=listas.Listas)
def ver_listas_de_ficha():
    """Las listas fijas de la ficha (localidades con sus barrios, y coberturas), para los desplegables del panel."""
    return listas.para_el_panel()


@admin_router.get("/negocios/{negocio_id}/ficha", response_model=ficha.FichaDelPanel)
def ver_ficha_del_panel(negocio_id: str):
    """La ficha de confianza como está cargada (barrio, ubicación, matrícula, coberturas, política y preguntas
    frecuentes). También la de un negocio de demostración: se carga para mostrar cómo queda."""
    try:
        return ficha.ver_del_panel(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.put("/negocios/{negocio_id}/ficha", response_model=ficha.FichaDelPanel)
def guardar_ficha(negocio_id: str, datos: ficha.DatosDeFicha):
    """Deja la ficha como dicen los datos. Si la política cambia, es una versión nueva (las reservas ya hechas conservan
    la que aceptaron); si cambia el número de matrícula, deja de estar verificada. «Verificada» no se cambia por acá."""
    try:
        return ficha.guardar(negocio_id, datos)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.post("/negocios/{negocio_id}/matricula-verificada", response_model=ficha.FichaDelPanel)
def marcar_matricula_verificada(negocio_id: str, datos: ficha.MatriculaVerificada):
    """Aparecé comprobó (o dejó de dar por comprobada) la matrícula del negocio. Solo con la clave del panel: el negocio
    no tiene forma de marcarla. 422 si no cargó un número o si es un negocio de demostración."""
    try:
        return ficha.verificar_matricula(negocio_id, datos.verificada)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.post("/negocios/{negocio_id}/estado", response_model=alta.Ficha)
def activar_o_desactivar_un_negocio(negocio_id: str, datos: alta.EstadoDelNegocio):
    """Inactivo, el negocio no se encuentra ni toma reservas. No borra nada: sus turnos siguen en su agenda."""
    try:
        return alta.cambiar_estado(negocio_id, datos.activo)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.post("/negocios/{negocio_id}/mercadopago/conexion", response_model=LinkDeConexion)
def conectar_mercado_pago(negocio_id: str):
    """Un link para que el dueño del negocio conecte SU Mercado Pago (vence en una hora, sirve una vez)."""
    try:
        return proveedor("mercadopago").conectar_url(negocio_id)
    except FaltaConfigurar as falla:
        raise HTTPException(503, str(falla)) from None
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.get("/negocios/{negocio_id}/mercadopago", response_model=EstadoDeCobro)
def ver_mercado_pago(negocio_id: str):
    """Si el negocio toma señas, con qué cuenta de Mercado Pago y qué falta configurar."""
    try:
        return estado_de_cobro(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.delete("/negocios/{negocio_id}/mercadopago", response_model=EstadoDeCobro)
def desconectar_mercado_pago(negocio_id: str):
    """Borra los tokens del negocio: deja de tomar señas. El permiso en Mercado Pago lo quita el dueño desde su cuenta."""
    try:
        return proveedor("mercadopago").desconectar(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.post("/negocios/{negocio_id}/agenda/link", response_model=llave_agenda.LinkDeLaAgenda)
def sacar_link_de_la_agenda(negocio_id: str, response: Response):
    """Un link privado nuevo para la agenda del dueño (ver llave_agenda.py). El anterior, si había, deja de andar. La
    llave sale solo en esta respuesta: no se guarda en ningún lado."""
    response.headers["Cache-Control"] = "no-store"
    try:
        with reservas.errores_de_la_base():
            return llave_agenda.generar(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.get("/negocios/{negocio_id}/agenda/link", response_model=llave_agenda.EstadoDelLink)
def ver_link_de_la_agenda(negocio_id: str):
    """Si el negocio tiene link de la agenda y desde cuándo. Nunca la llave: no se guarda."""
    try:
        with reservas.errores_de_la_base():
            return llave_agenda.estado(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.delete("/negocios/{negocio_id}/agenda/link", response_model=llave_agenda.EstadoDelLink)
def revocar_link_de_la_agenda(negocio_id: str):
    """Borra el link de la agenda del negocio: deja de andar y no queda ninguno hasta sacar otro."""
    try:
        with reservas.errores_de_la_base():
            return llave_agenda.revocar(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.get("/turnera/bases", response_model=turnera_base.TurnerasDeBase)
def ver_turneras_de_base():
    """Las turneras de ejemplo por rubro, para arrancar el alta con algo cargado. Sin precios."""
    return turnera_base.de_base()


@admin_router.post("/turnera/borrador", response_model=turnera_texto.BorradorDeTurnera)
def interpretar_un_horario_en_el_alta(cuerpo: TextoDelHorario, response: Response):
    """«Pasame tu horario» para un negocio que todavía no está cargado. No guarda nada."""
    response.headers["Cache-Control"] = "no-store"
    return _borrador(cuerpo)


@admin_router.get("/turnera/cambios", response_model=turnera.CambiosDeLosNegocios)
def ver_cambios_de_los_negocios():
    """«Cambios de los negocios»: qué turnera cambió, quién y cuándo, con lo raro arriba; y los que esperan aprobación."""
    try:
        return turnera.cambios_del_panel()
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.post("/negocios/{negocio_id}/turnera/aprobacion", response_model=turnera.MisHorarios)
def aprobar_la_turnera(negocio_id: str):
    """Aparecé aprueba la primera turnera de un negocio: desde acá se ofrecen sus horarios."""
    try:
        return turnera.aprobar(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.post("/negocios/{negocio_id}/turnera/deshacer", response_model=turnera.MisHorarios)
def deshacer_desde_el_panel(negocio_id: str):
    """Desde «Cambios de los negocios»: deshace el último cambio de horarios de ese negocio, como Aparecé. Es lo mismo que
    hace el dueño desde «Mis horarios»; va acá para que la clave del panel viaje solo a /admin."""
    try:
        return turnera.deshacer(negocio_id, quien="aparece")
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.get("/negocios/{negocio_id}/agenda/fuente", response_model=panel_de_agendas.AgendaDelPanel)
def ver_fuente_de_la_agenda(negocio_id: str):
    """De dónde salen los horarios de un negocio, y qué servicio es cuál allá. Nunca con qué se entra."""
    try:
        return panel_de_agendas.ver(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.put("/negocios/{negocio_id}/agenda/fuente", response_model=panel_de_agendas.AgendaDelPanel)
def guardar_fuente_de_la_agenda(negocio_id: str, datos: panel_de_agendas.DatosDeAgenda):
    """Deja la agenda de un negocio como dicen los datos. La conexión se guarda cifrada y no se vuelve a mostrar."""
    try:
        return panel_de_agendas.guardar(negocio_id, datos)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


def _con_google(hacer):
    """Las rutas de Google Calendar del panel. Sin las variables de Google, 503: no está disponible."""
    try:
        return hacer()
    except FaltaConfigurarLaAgenda as falla:
        raise HTTPException(503, str(falla)) from None
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.get("/negocios/{negocio_id}/agenda/google", response_model=google_conexion.EstadoDeGoogle)
def ver_google_calendar(negocio_id: str):
    """Si se puede conectar Google Calendar y cómo está la conexión de ese negocio. Sin las variables de Google,
    «disponible» viene en false y el panel no muestra nada. Nunca el permiso guardado."""
    return _con_google(lambda: google_conexion.estado(negocio_id))


@admin_router.post("/negocios/{negocio_id}/agenda/google/conexion", response_model=google_conexion.Link)
def link_para_conectar_google_calendar(negocio_id: str):
    """Un link para que el dueño le dé permiso a Aparecé en su Google Calendar. Vence en una hora y sirve una vez."""
    return _con_google(lambda: google_conexion.link_de_conexion(negocio_id))


@admin_router.get("/negocios/{negocio_id}/agenda/google/calendarios", response_model=google_conexion.Calendarios)
def ver_calendarios_de_google(negocio_id: str):
    """Los calendarios de la cuenta de Google del dueño, leídos en el momento, para elegir cuál se mira."""
    return _con_google(lambda: google_conexion.calendarios(negocio_id))


@admin_router.put("/negocios/{negocio_id}/agenda/google/calendarios", response_model=google_conexion.EstadoDeGoogle)
def elegir_calendarios_de_google(negocio_id: str, datos: google_conexion.Eleccion):
    """Qué calendario dice si el negocio está ocupado: uno para todos, o uno por profesional. Desde ahí, sus horarios
    dependen de Google Calendar."""
    return _con_google(lambda: google_conexion.elegir(negocio_id, datos))


@admin_router.delete("/negocios/{negocio_id}/agenda/google", response_model=google_conexion.EstadoDeGoogle)
def desconectar_google_calendar(negocio_id: str):
    """El negocio vuelve a la agenda propia y se borra el permiso. Se puede siempre, también sin las variables de
    Google."""
    return _con_google(lambda: google_conexion.desconectar(negocio_id))


@admin_router.get("/avisos", response_model=list[avisos.AvisoAlNegocio])
def ver_avisos(negocio_id: str | None = None):
    """Los últimos 100 avisos para los negocios (pagos para devolver, Mercado Pago desconectado…)."""
    try:
        with reservas.errores_de_la_base():
            return avisos.ultimos(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.get("/envios", response_model=avisos.EstadoDeLosAvisos)
def ver_envios(negocio_id: str | None = None):
    """Si los mails salen (y qué variable falta si no), y los últimos 100 envíos con su estado. Sin direcciones."""
    try:
        with reservas.errores_de_la_base():
            return avisos.estado(negocio_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.post("/reservas/{reserva_id}/cancelacion", response_model=ReservaPublica)
def cancelar_como_negocio(reserva_id: str):
    """Cancela un turno cuando el negocio lo pide (por ejemplo, alguien que reservó sin email y llamó al negocio). No
    pide código: la llave es ADMIN_CLAVE. Le avisa a la persona por mail, si dejó el suyo, y al negocio."""
    try:
        return reservas.cancelar_por_el_negocio(reserva_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.post("/reservas/{reserva_id}/asistencia", response_model=ReservaPublica)
def marcar_asistencia(reserva_id: str, cuerpo: Asistencia):
    """El negocio marca si la persona vino o faltó, cuando el turno ya terminó. Solo un turno confirmado; marcar lo
    mismo otra vez no cambia nada y para cambiar de idea primero se deshace. No confirma ni cancela nada: sirve para medir las faltas."""
    _sin_campos_de_mas(cuerpo)
    try:
        return reservas.marcar_asistencia(reserva_id, cuerpo.estado)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.post("/reservas/{reserva_id}/asistencia/deshacer", response_model=ReservaPublica)
def deshacer_asistencia(reserva_id: str):
    """Saca un «vino» o «faltó» puesto por error, hasta 24 horas después de marcarlo. El turno queda como antes de
    marcarlo; uno que no estaba marcado no cambia."""
    try:
        return reservas.deshacer_asistencia(reserva_id)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None


@admin_router.get("/metricas", response_model=metricas.Metricas)
def ver_metricas(desde: str | None = None, hasta: str | None = None, negocio_id: str | None = None,
                 incluir_demo: bool = False, formato: Literal["json", "csv", "csv_ar"] = "json"):
    """De dónde vienen las reservas y cuántas se concretan, por canal y via (ver metricas.py). Solo números.

    «desde» y «hasta»: días de Argentina (AAAA-MM-DD), incluidos; sin fechas, los últimos 30 días. El demo y los
    negocios marcados como prueba quedan afuera salvo con incluir_demo=1, y aun así van aparte (de_prueba). Con
    formato=csv, las mismas filas y totales en una planilla (coma entre columnas, punto decimal); con formato=csv_ar, la
    misma planilla para Excel en castellano (punto y coma, coma decimal y BOM UTF-8).
    """
    try:
        with reservas.errores_de_la_base():
            datos = metricas.calcular(desde, hasta, negocio_id, incluir_demo)
    except reservas.ErrorDeConsulta as falla:
        raise _http(falla) from None
    if formato in ("csv", "csv_ar"):
        nombre = f"metricas-reservas-{datos.desde}-a-{datos.hasta}.csv"
        planilla = metricas.a_csv(datos, para_excel_en_castellano=formato == "csv_ar")
        return Response(planilla, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{nombre}"'})
    return datos
