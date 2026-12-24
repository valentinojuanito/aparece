"""Mide, con un modelo de verdad, si la descripción de buscar_turnos alcanza para que un asistente la llame bien.

ESTE SCRIPT GASTA PLATA cuando se lo lanza con --gastar: cada pedido es una llamada a la API de Anthropic. No corre en
CI, no lo llama ningún test contra la red y, sin --gastar, no llama a nadie: solo dice cuántas llamadas haría.

Qué hace: le muestra al modelo la tool buscar_turnos tal como la publica el servidor MCP (misma descripción y mismos
campos) y las instrucciones del servidor, le pasa cada pedido del dataset como el mensaje de una persona, y mira con
qué argumentos la llama. Esos argumentos se le pasan al buscador de verdad, contra el catálogo inventado, y se cuenta
con la misma vara que la parte determinística (tests/reservas/precision.py): acierto, equivocado o vacío. Si el modelo
pregunta en vez de buscar (la descripción le pide la zona cuando no se dijo), se cuenta aparte, como «preguntó».

Uso, desde api/:

    python scripts/medir_precision_ia.py                         # no gasta: dice qué haría
    python scripts/medir_precision_ia.py --gastar --tope 20      # 20 pedidos del 70 % de ajuste
    python scripts/medir_precision_ia.py --gastar --parte tanda2 --tope 61 --detalle

Credenciales: las de la computadora de quien lo lanza (`ant auth login`, o ANTHROPIC_API_KEY). No lee ni guarda claves.
Modelo: claude-opus-5-6 salvo --modelo. No se pide un modelo de reemplazo si el elegido se niega a contestar: acá se
mide un modelo, y una negativa se cuenta como que no llamó a la tool.
"""
import argparse
import asyncio
import importlib.util
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

API = Path(__file__).resolve().parent.parent
MODELO = "claude-opus-5-6"
TOPE = 20
PARTES = {"ajuste": (False, 1), "apartado": (True, 1), "tanda2": (True, 2)}
CAMPOS = ("que", "categoria", "barrio", "desde", "hasta", "franja", "precio_maximo")  # sin lat ni lng: no hay mapa


def _medidor():
    """El medidor de la parte determinística, cargado por su ruta (no es un paquete instalado)."""
    if "precision" not in sys.modules:
        origen = importlib.util.spec_from_file_location("precision", API / "tests" / "reservas" / "precision.py")
        modulo = importlib.util.module_from_spec(origen)
        sys.modules["precision"] = modulo
        origen.loader.exec_module(modulo)
    return sys.modules["precision"]


def la_tool() -> tuple[dict, str]:
    """buscar_turnos como la ve un asistente (nombre, descripción y campos) y las instrucciones del servidor."""
    from app.reservas import mcp_server

    publicada = next(t for t in asyncio.run(mcp_server.servidor.list_tools()) if t.name == "buscar_turnos")
    tool = {"name": publicada.name, "description": publicada.description, "input_schema": publicada.input_schema}
    return tool, mcp_server.servidor.instructions or ""


def sistema(instrucciones: str) -> str:
    precision = _medidor()
    hoy = precision.HOY
    return (f"{instrucciones}\n\nHoy es miércoles {hoy.day:02d}/{hoy.month:02d}/{hoy.year}, 10:30, hora de Buenos Aires. "
            "Atendés por chat a una persona que quiere un turno.")


def preguntarle(cliente, modelo: str, tool: dict, instrucciones: str, texto: str) -> dict | None:
    """Los argumentos con los que el modelo llama a buscar_turnos para ese mensaje. None si no la llama (pregunta,
    contesta con texto o se niega)."""
    respuesta = cliente.messages.create(
        model=modelo, max_tokens=8000, system=sistema(instrucciones), tools=[tool],
        output_config={"effort": "medium"},
        cache_control={"type": "ephemeral"},  # la tool y las instrucciones son iguales en todas las llamadas
        messages=[{"role": "user", "content": texto}],
    )
    if respuesta.stop_reason != "tool_use":  # end_turn (preguntó), refusal, max_tokens…: no hay llamada que correr
        return None
    for bloque in respuesta.content:
        if bloque.type == "tool_use" and bloque.name == "buscar_turnos" and isinstance(bloque.input, dict):
            return {campo: bloque.input[campo] for campo in CAMPOS if bloque.input.get(campo) is not None}
    return None


def medir_con_ia(casos: list[dict], cliente, modelo: str = MODELO) -> list[tuple[dict, str, dict | None]]:
    """Por caso: (caso, veredicto, argumentos). Veredictos: acierto, equivocado, vacio o pregunto."""
    from app.reservas import buscador

    precision = _medidor()
    tool, instrucciones = la_tool()
    resultados = []
    for caso in casos:
        argumentos = preguntarle(cliente, modelo, tool, instrucciones, caso["texto"])
        if argumentos is None:
            # No buscó. Si no había que ofrecer nada, está bien. Si faltaba la zona, preguntar es lo que pide la
            # descripción: se cuenta aparte. Si la zona estaba dicha, es un vacío de más.
            veredicto = "acierto" if caso["nada"] else "vacio" if caso["zona"] else "pregunto"
        else:
            resultado = precision.medir_uno(caso, lambda _texto, a=argumentos: buscador.buscar_turnos(
                a.get("que"), **{campo: valor for campo, valor in a.items() if campo != "que"},
                limite=3, ahora=precision.AHORA))
            veredicto = resultado.veredicto
        resultados.append((caso, veredicto, argumentos))
    return resultados


def tabla(resultados) -> str:
    por_tipo: dict[str, Counter] = {}
    for caso, veredicto, _ in resultados:
        por_tipo.setdefault(caso["tipo"], Counter())[veredicto] += 1
    por_tipo["total"] = Counter(veredicto for _, veredicto, _ in resultados)
    renglones = ["| Tipo | Casos | Aciertos | Equivocados | Vacíos de más | Preguntó |", "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for tipo, cuenta in por_tipo.items():
        renglones.append(f"| {tipo} | {sum(cuenta.values())} | {cuenta['acierto']} | {cuenta['equivocado']} | "
                         f"{cuenta['vacio']} | {cuenta['pregunto']} |")
    return "\n".join(renglones)


def _preparar_la_base() -> None:
    """Una base SQLite temporal con el catálogo inventado. Nada de la configuración de esta computadora."""
    os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/precision.db"
    for variable in [v for v in os.environ if v.startswith(("RESERVAS_", "MP_", "GOOGLE_"))]:
        del os.environ[variable]
    from app import db
    from app.reservas import modelos  # noqa: F401

    db.iniciar(os.environ["DATABASE_URL"])
    with db.sesion() as s:
        _medidor().sembrar_catalogo(s)
        s.commit()


def main(argumentos: list[str], cliente=None) -> int:
    opciones = argparse.ArgumentParser(description="Mide buscar_turnos con un modelo de verdad. Gasta solo con --gastar.")
    opciones.add_argument("--gastar", action="store_true", help="llamar de verdad a la API (cuesta plata)")
    opciones.add_argument("--parte", choices=list(PARTES), default="ajuste")
    opciones.add_argument("--tope", type=int, default=TOPE, help=f"cuántos pedidos como mucho ({TOPE} si no se pasa)")
    opciones.add_argument("--modelo", default=MODELO)
    opciones.add_argument("--detalle", action="store_true", help="mostrar cada caso que no acierta")
    elegido = opciones.parse_args(argumentos)
    sys.path.insert(0, str(API))
    apartado, tanda = PARTES[elegido.parte]
    casos = _medidor().pedidos(apartado, tanda)[:max(elegido.tope, 0)]
    if not elegido.gastar:
        tool, instrucciones = la_tool()
        letras = len(tool["description"]) + len(str(tool["input_schema"])) + len(sistema(instrucciones))
        print(f"Sin --gastar no se llama a nadie. Con --gastar serían {len(casos)} llamadas a {elegido.modelo}, una por "
              f"pedido de «{elegido.parte}».\nCada una manda la tool y las instrucciones: unas {letras:,} letras "
              "(a ojo, un tercio de eso en tokens), que después de la primera se leen de la caché, más la respuesta.\n"
              "El precio por token de cada modelo está en la página de precios de Anthropic: miralo antes de lanzarlo.")
        return 0
    import anthropic

    _preparar_la_base()
    try:
        resultados = medir_con_ia(casos, cliente or anthropic.Anthropic(), elegido.modelo)
    except anthropic.AuthenticationError:
        print("No hay credenciales que sirvan: `ant auth login`, o ANTHROPIC_API_KEY en esta terminal.")
        return 1
    except anthropic.RateLimitError:
        print("La API frenó por límite de uso: esperá un rato y probá con un --tope más chico.")
        return 1
    except anthropic.APIStatusError as error:
        print(f"La API contestó {error.status_code}: {error.message}")
        return 1
    except anthropic.APIConnectionError:
        print("No se pudo llegar a la API: revisá la conexión.")
        return 1
    print(f"\n{elegido.modelo}, «{elegido.parte}», {len(resultados)} pedidos\n\n{tabla(resultados)}")
    if elegido.detalle:
        print()
        for caso, veredicto, llamada in resultados:
            if veredicto != "acierto":
                print(f"- {caso['id']} ({caso['tipo']}, {veredicto}): «{caso['texto']}» → {llamada or 'no llamó a la tool'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
