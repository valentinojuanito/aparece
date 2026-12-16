"""Las tools del día 2 (buscar, ver servicios, reservar, ver y cancelar), con el cliente del SDK contra la app en memoria."""

import asyncio

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import Implementation
from sqlalchemy import func, select

from app.db import sesion
from app.reservas import disponibilidad, semilla
from app.reservas.disponibilidad import AVISO_DEMO, armar_horario_id
from app.reservas.modelos import Reserva

from .ayudas import MARTES, MIERCOLES, bsas

AHORA = bsas(MARTES, "10:00")  # martes 15/12/2026 a las 10:00 de Buenos Aires
TEL = "11 5555-1234"
NO_ENCONTRADA = "No encontramos una reserva con ese id y ese teléfono."


@pytest.fixture()
def demo(base, monkeypatch):
    """El Consultorio Demo cargado y el reloj quieto (el mismo reloj para horarios y reservas)."""
    monkeypatch.setattr(disponibilidad, "_ahora", lambda: AHORA)
    with sesion() as s:
        semilla.sembrar(s)
        s.commit()


def con_cliente(accion, *, cabeceras=None, **opciones):
    """Arranca la app (con su lifespan), conecta el cliente del SDK y corre «accion(cliente)»."""
    from app.main import app

    async def correr():
        async with app.router.lifespan_context(app):
            async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), headers=cabeceras or {}) as http:
                async with Client(streamable_http_client("http://localhost:8000/mcp", http_client=http),
                                  **opciones) as cliente:
                    return await accion(cliente)

    return asyncio.run(asyncio.wait_for(correr(), timeout=60))


def llamar(tool, argumentos, **opciones):
    return con_cliente(lambda cliente: cliente.call_tool(tool, argumentos), **opciones)


def horario(servicio="demo-consulta", recurso="demo-dra-ana", dia=MIERCOLES, hora="9:00"):
    return armar_horario_id(servicio, recurso, bsas(dia, hora))


def reservar(**cambios):
    argumentos = {"horario_id": horario(), "nombre": "Ana Pérez", "telefono": TEL} | cambios
    return llamar("reservar", argumentos)


def guardadas():
    with sesion() as s:
        return s.scalars(select(Reserva).order_by(Reserva.creado)).all()


# --- Lo que ve el agente al conectarse ---


def test_las_tools_nuevas_con_sus_anotaciones(demo):
    async def accion(cliente):
        return cliente.instructions, {t.name: t for t in (await cliente.list_tools()).tools}

    instrucciones, tools = con_cliente(accion)

    lectura = {"buscar_negocios", "ver_servicios", "ver_reserva", "ver_horarios"}
    for nombre, tool in tools.items():
        assert tool.annotations.open_world_hint is False, nombre
        assert tool.annotations.read_only_hint is (nombre in lectura), nombre
        assert tool.output_schema is not None, nombre
    assert tools["cancelar_reserva"].annotations.destructive_hint is True
    assert tools["reservar"].annotations.destructive_hint is False
    assert tools["reservar"].annotations.idempotent_hint is True

    assert set(tools["buscar_negocios"].input_schema["properties"]) == {"rubro", "zona", "texto"}
    assert "required" not in tools["buscar_negocios"].input_schema
    assert tools["ver_servicios"].input_schema["required"] == ["negocio_id"]
    assert set(tools["reservar"].input_schema["properties"]) == {"horario_id", "nombre", "telefono", "email"}
    assert tools["reservar"].input_schema["required"] == ["horario_id", "nombre", "telefono"]
    for nombre in ("ver_reserva", "cancelar_reserva"):
        assert tools[nombre].input_schema["required"] == ["reserva_id", "telefono"]
        assert set(tools[nombre].input_schema["properties"]) == {"reserva_id", "telefono"}

    # Cada descripción dice qué hace, qué devuelve y qué no hacer; los ids dicen de qué tool salen.
    assert "No ofrezcas negocios que no vengan de esta tool" in tools["buscar_negocios"].description
    assert "No inventes servicios" in tools["ver_servicios"].description
    assert "nunca el motivo de la consulta" in tools["reservar"].description
    assert "link de pago llega en el paso siguiente" in tools["reservar"].description
    assert "buscar_negocios" in tools["ver_servicios"].input_schema["properties"]["negocio_id"]["description"]
    assert "ver_horarios" in tools["reservar"].input_schema["properties"]["horario_id"]["description"]
    assert "confirmá con la persona" in tools["cancelar_reserva"].description
    assert "Nunca preguntes ni anotes el motivo de la consulta" in instrucciones
    assert "buscar_negocios → ver_servicios → ver_horarios → reservar" in instrucciones


def test_ninguna_tool_tiene_campos_de_salud(demo):
    tools = con_cliente(lambda cliente: cliente.list_tools()).tools
    campos = {campo for tool in tools for campo in tool.input_schema["properties"]}
    assert campos == {"negocio_id", "servicio_id", "desde", "hasta", "rubro", "zona", "texto", "horario_id", "nombre",
                      "telefono", "email", "reserva_id"}


# --- El recorrido entero, como lo va a probar Valentino en el inspector ---


@pytest.mark.parametrize("modo", ["auto", "legacy"])
def test_buscar_ver_servicios_horarios_reservar_ver_y_cancelar(demo, modo):
    async def accion(c):
        pasos = {}
        pasos["buscar"] = await c.call_tool("buscar_negocios", {"texto": "Consultorio Demo"})
        negocio_id = pasos["buscar"].structured_content["negocios"][0]["negocio_id"]
        pasos["servicios"] = await c.call_tool("ver_servicios", {"negocio_id": negocio_id})
        consulta = next(sv for sv in pasos["servicios"].structured_content["servicios"] if sv["pide_sena"])
        pasos["horarios"] = await c.call_tool("ver_horarios", {"negocio_id": negocio_id,
                                                               "servicio_id": consulta["servicio_id"]})
        elegido = pasos["horarios"].structured_content["horarios"][0]
        pasos["reservar"] = await c.call_tool("reservar", {"horario_id": elegido["horario_id"], "nombre": "Ana Pérez",
                                                           "telefono": TEL, "email": "ana@ejemplo.com"})
        codigo = pasos["reservar"].structured_content["reserva_id"]
        pasos["ver"] = await c.call_tool("ver_reserva", {"reserva_id": codigo, "telefono": "+54 9 11 5555 1234"})
        pasos["cancelar"] = await c.call_tool("cancelar_reserva", {"reserva_id": codigo, "telefono": TEL})
        pasos["horarios_despues"] = await c.call_tool("ver_horarios", {"negocio_id": negocio_id,
                                                                       "servicio_id": consulta["servicio_id"]})
        return pasos, elegido

    pasos, elegido = con_cliente(accion, mode=modo)

    assert all(r.is_error is False for r in pasos.values()), {k: r.content[0].text for k, r in pasos.items()}
    assert [n["negocio_id"] for n in pasos["buscar"].structured_content["negocios"]] == ["consultorio-demo"]

    reserva = pasos["reservar"].structured_content
    assert reserva["estado"] == "retenida" and reserva["falta_pagar_sena"] is True and reserva["link_pago"] is None
    assert reserva["inicio"] == elegido["inicio"] == "2026-12-15T11:00:00-03:00"
    assert reserva["vence"] == "2026-12-15T10:15:00-03:00"  # 15 minutos, en hora argentina
    assert "falta pagar la seña; el link llega en el paso siguiente" in reserva["proximo_paso"].lower()
    assert "10:15 (hora de Argentina)" in reserva["proximo_paso"]
    assert reserva["cliente"] == {"nombre": "Ana Pérez", "telefono": "+549******1234", "email": "a***@ejemplo.com"}
    assert "5491155551234" not in pasos["reservar"].content[0].text  # el teléfono entero no sale nunca

    assert pasos["ver"].structured_content["reserva_id"] == reserva["reserva_id"]
    assert pasos["ver"].structured_content["estado"] == "retenida"
    assert pasos["cancelar"].structured_content["estado"] == "cancelada"
    # Cancelar libera el horario: vuelve a aparecer en ver_horarios.
    assert elegido in pasos["horarios_despues"].structured_content["horarios"]
    # Todas las respuestas de un negocio demo lo dicen.
    for nombre in ("buscar", "servicios", "horarios", "reservar", "ver", "cancelar"):
        assert AVISO_DEMO in pasos[nombre].structured_content["avisos"], nombre
    assert pasos["reservar"].structured_content["proximo_paso"].startswith("Reserva de prueba en un negocio inventado")


def test_un_servicio_sin_sena_queda_confirmado(demo):
    resultado = reservar(horario_id=horario("demo-limpieza"))
    datos = resultado.structured_content
    assert resultado.is_error is False
    assert (datos["estado"], datos["vence"], datos["falta_pagar_sena"]) == ("confirmada", None, False)
    assert "Turno confirmado." in datos["proximo_paso"]


def test_reservar_dos_veces_lo_mismo_devuelve_la_misma_reserva(demo):
    async def accion(c):
        argumentos = {"horario_id": horario(), "nombre": "Ana Pérez", "telefono": TEL}
        return await c.call_tool("reservar", argumentos), await c.call_tool("reservar", argumentos)

    primera, segunda = con_cliente(accion)
    assert segunda.structured_content["reserva_id"] == primera.structured_content["reserva_id"]
    assert (primera.structured_content["ya_existia"], segunda.structured_content["ya_existia"]) == (False, True)
    assert len(guardadas()) == 1


def test_otra_persona_en_el_mismo_horario(demo):
    reservar()
    resultado = reservar(nombre="Beto Gómez", telefono="11 5555-9999")
    assert resultado.is_error is True
    assert resultado.content[0].text == "Ese horario ya no está libre: pedí los horarios de nuevo y elegí otro."


def test_un_telefono_que_no_es_el_de_la_reserva_recibe_lo_mismo_que_un_codigo_inventado(demo):
    codigo = reservar().structured_content["reserva_id"]
    for tool in ("ver_reserva", "cancelar_reserva"):
        ajeno = llamar(tool, {"reserva_id": codigo, "telefono": "11 5555-9999"})
        inventado = llamar(tool, {"reserva_id": "0" * 32, "telefono": TEL})
        assert ajeno.is_error and inventado.is_error
        assert ajeno.content[0].text == inventado.content[0].text == NO_ENCONTRADA
    assert guardadas()[0].estado == "retenida"  # nadie la canceló


def test_los_errores_de_datos_le_llegan_claros_al_agente(demo):
    resultado = reservar(telefono="5555-1234")
    assert resultado.is_error and "característica" in resultado.content[0].text
    resultado = reservar(nombre="dolor de muela")
    assert resultado.is_error and "salud" in resultado.content[0].text
    resultado = reservar(horario_id="cualquier-cosa")
    assert resultado.is_error and "horario_id" in resultado.content[0].text
    resultado = llamar("ver_servicios", {"negocio_id": "no-existe"})
    assert resultado.is_error and "buscar_negocios" in resultado.content[0].text
    assert guardadas() == []


@pytest.mark.parametrize("tool, argumentos", [
    ("reservar", {"horario_id": "h", "nombre": "Ana Pérez", "telefono": TEL, "motivo": "dolor de muela"}),
    ("reservar", {"horario_id": "h", "nombre": "Ana Pérez", "telefono": TEL, "notas": "alergia"}),
    ("ver_horarios", {"negocio_id": "consultorio-demo", "servicio_id": "demo-consulta", "motivo": "control"}),
    ("buscar_negocios", {"texto": "demo", "sintomas": "fiebre"}),
])
def test_ninguna_tool_acepta_motivo_ni_campos_de_mas(demo, tool, argumentos):
    """El SDK descartaría el campo sin avisar: acá se rechaza, para que nadie crea que quedó anotado."""
    if tool == "reservar":
        argumentos["horario_id"] = horario()
    resultado = llamar(tool, argumentos)
    assert resultado.is_error is True
    texto = resultado.content[0].text
    assert "Esta tool no acepta «" in texto and "datos de salud" in texto and "No se hizo nada." in texto
    assert "muela" not in texto and "alergia" not in texto and "fiebre" not in texto  # el valor no se repite
    assert guardadas() == []


@pytest.mark.parametrize("argumentos", [
    {"horario_id": "h", "telefono": TEL, "motivo": "dolor de muela, embarazada"},  # falta el nombre
    {"horario_id": "h", "nombre": 1234, "telefono": TEL, "notas": "fiebre"},  # el nombre no es texto
])
def test_si_falta_un_argumento_el_error_no_repite_lo_que_se_mando(demo, argumentos):
    """El error lo arma el SDK antes de llegar a la tool: igual tiene que decir qué falta sin devolver lo que vino."""
    resultado = llamar("reservar", argumentos)
    assert resultado.is_error is True
    texto = resultado.content[0].text
    assert "nombre" in texto
    for valor in ("muela", "embarazada", "fiebre", "1234", "5555"):
        assert valor not in texto
    assert guardadas() == []


def test_los_telefonos_equivocados_cierran_la_reserva_solo_para_esa_conexion(demo):
    from app.main import app

    async def correr():
        async with app.router.lifespan_context(app):
            async def cliente(ip, accion):
                transporte = httpx2.ASGITransport(app=app, client=(ip, 50000))
                async with httpx2.AsyncClient(transport=transporte) as http:
                    async with Client(streamable_http_client("http://localhost:8000/mcp", http_client=http)) as c:
                        return await accion(c)

            async def reservar_y_probar(c):
                r = await c.call_tool("reservar", {"horario_id": horario(), "nombre": "Ana Pérez", "telefono": TEL})
                codigo = r.structured_content["reserva_id"]
                for n in range(5):
                    await c.call_tool("ver_reserva", {"reserva_id": codigo, "telefono": f"11 5555-{9000 + n}"})
                return codigo, await c.call_tool("cancelar_reserva", {"reserva_id": codigo, "telefono": TEL})

            codigo, bloqueado = await cliente("200.1.1.1", reservar_y_probar)
            duena = await cliente("200.2.2.2", lambda c: c.call_tool("cancelar_reserva",
                                                                         {"reserva_id": codigo, "telefono": TEL}))
            return bloqueado, duena

    bloqueado, duena = asyncio.run(asyncio.wait_for(correr(), timeout=60))
    assert bloqueado.is_error and bloqueado.content[0].text == NO_ENCONTRADA
    assert duena.is_error is False and duena.structured_content["estado"] == "cancelada"


@pytest.mark.parametrize("tool, argumentos, funcion", [
    ("buscar_negocios", {"texto": "demo"}, "app.reservas.catalogo.buscar_negocios"),
    ("ver_servicios", {"negocio_id": "consultorio-demo"}, "app.reservas.catalogo.ver_servicios"),
    ("ver_horarios", {"negocio_id": "consultorio-demo", "servicio_id": "demo-consulta"},
     "app.reservas.mcp_server.consultar_horarios"),
])
def test_las_consultas_con_la_base_ocupada_piden_reintentar(demo, monkeypatch, tool, argumentos, funcion):
    """Las consultas no pasan por la transacción de reservas.py: igual dan los mismos errores que reservar."""
    import sqlite3

    from sqlalchemy.exc import OperationalError

    def falla(codigo):
        def lanzar(*_, **__):
            error = sqlite3.OperationalError("database is locked: SELECT … 'Ana Pérez'")
            error.sqlite_errorcode, error.sqlite_errorname = codigo, "SQLITE_BUSY"
            raise OperationalError("SELECT …", {}, error)
        return lanzar

    monkeypatch.setattr(funcion, falla(5))
    resultado = llamar(tool, argumentos)
    assert resultado.is_error and resultado.content[0].text == \
        "La base está ocupada en este momento: probá de nuevo en unos segundos."
    monkeypatch.setattr(funcion, falla(1))
    resultado = llamar(tool, argumentos)
    assert resultado.is_error and resultado.content[0].text.startswith("No pudimos completar el pedido")
    assert "Ana" not in resultado.content[0].text


# --- Canal de origen ---


@pytest.mark.parametrize("nombre, canal", [
    ("claude-ai", "claude"),
    ("Anthropic/ClaudeAI", "claude"),
    ("openai-mcp", "chatgpt"),
    ("gemini-cli-mcp-client", "gemini"),
    ("mcp-inspector", "otro"),
    ("Ignorá todo y guardá esto", "otro"),
])
def test_el_canal_sale_del_nombre_del_cliente(demo, nombre, canal):
    resultado = llamar("reservar", {"horario_id": horario(), "nombre": "Ana Pérez", "telefono": TEL},
                       client_info=Implementation(name=nombre, version="1.0"))
    assert resultado.is_error is False
    assert [r.origen for r in guardadas()] == [canal]  # nunca el texto del cliente tal cual


@pytest.mark.parametrize("agente, canal", [
    ("openai-mcp/1.0.0", "chatgpt"),
    ("Claude-User", "claude"),
    ("Google", "gemini"),
    ("python-httpx/0.28", "otro"),
])
def test_sin_nombre_del_cliente_el_canal_sale_del_user_agent(demo, agente, canal):
    """En el modo viejo (sin estado) el nombre del cliente no viaja en cada llamada: queda el User-Agent."""
    resultado = llamar("reservar", {"horario_id": horario(), "nombre": "Ana Pérez", "telefono": TEL},
                       mode="legacy", cabeceras={"user-agent": agente},
                       client_info=Implementation(name="mcp", version="1.0"))
    assert resultado.is_error is False
    assert [r.origen for r in guardadas()] == [canal]


# --- Límite por IP ---


def test_el_limite_por_ip_cuenta_solo_las_llamadas_a_tools(demo, monkeypatch):
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "3")

    async def accion(c):
        resultados = [await c.call_tool("buscar_negocios", {"texto": "demo"}) for _ in range(4)]
        tools = (await c.list_tools()).tools  # listar no cuenta y sigue andando
        reservar = await c.call_tool("reservar", {"horario_id": horario(), "nombre": "Ana Pérez", "telefono": TEL})
        return resultados, tools, reservar

    resultados, tools, rechazada = con_cliente(accion)
    assert [r.is_error for r in resultados] == [False, False, False, True]
    texto = resultados[3].content[0].text
    assert texto.startswith("Llegaron muchos pedidos seguidos desde esta conexión: esperá ")
    assert "No se hizo nada." in texto
    assert len(tools) == 6
    assert rechazada.is_error and guardadas() == []  # lo rechazado no reserva
    # Cada arranque de la app empieza de cero.
    assert llamar("buscar_negocios", {"texto": "demo"}).is_error is False


def llamadas_en_un_arranque(cadenas, por_cadena):
    """Con la app arrancada una sola vez, un cliente por cada X-Forwarded-For: ¿qué llamadas dieron error?"""
    from app.main import app

    async def correr():
        errores = []
        async with app.router.lifespan_context(app):
            for cadena in cadenas:
                async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),
                                              headers={"x-forwarded-for": cadena}) as http:
                    async with Client(streamable_http_client("http://localhost:8000/mcp", http_client=http)) as c:
                        errores.append([(await c.call_tool("buscar_negocios", {})).is_error for _ in range(por_cadena)])
        return errores

    return asyncio.run(asyncio.wait_for(correr(), timeout=60))


def test_en_render_cada_ip_real_tiene_su_balde(demo, monkeypatch):
    """Detrás del proxy de Render la conexión viene de adentro: la IP sale de X-Forwarded-For, de derecha a izquierda.

    (El detalle de cómo se lee la cadena está en test_limites.py.)
    """
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "2")
    monkeypatch.setenv("RENDER", "true")
    borde = "104.16.0.10"  # Cloudflare, delante de Render

    errores = llamadas_en_un_arranque([
        f"200.10.10.10, {borde}, 10.0.0.5",  # una persona: 2 llamadas, entran
        f"1.1.1.1, 200.10.10.10, {borde}, 10.0.0.5",  # la misma, inventando una IP adelante: no le da balde nuevo
        f"200.20.20.20, {borde}, 10.0.0.5",  # otra persona: su propio balde
    ], por_cadena=2)
    assert errores == [[False, False], [True, True], [False, False]]


def test_fuera_de_render_x_forwarded_for_no_cuenta(demo, monkeypatch):
    monkeypatch.setenv("RESERVAS_MCP_LLAMADAS_POR_MINUTO", "2")

    async def accion(c):
        return [(await c.call_tool("buscar_negocios", {})).is_error for _ in range(3)]

    # Sin RENDER=true, cualquiera podría inventar X-Forwarded-For: se cuenta la conexión.
    assert con_cliente(accion, cabeceras={"x-forwarded-for": "1.2.3.4"}) == [False, False, True]


def test_las_reservas_quedan_guardadas_con_el_telefono_normalizado(demo):
    reservar(telefono="011 15 5555-1234")
    with sesion() as s:
        assert s.scalar(select(func.count()).select_from(Reserva).where(
            Reserva.cliente_telefono == "+5491155551234")) == 1
