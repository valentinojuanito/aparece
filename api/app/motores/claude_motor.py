"""Claude por la API de Anthropic, con la herramienta de búsqueda web (disponible para todos los modelos).

Docs: https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool
Costo: USD 10 cada 1.000 búsquedas, más los tokens.
"""

import anthropic

from .base import Contexto, RespuestaMotor, ciudad_de

# La herramienta no se puede forzar: se le pide que busque cuando la pregunta es por lugares o profesionales.
SISTEMA = ("Respondés a personas de Argentina. Si te piden recomendaciones de lugares, negocios o profesionales, "
           "buscá en la web antes de responder.")


class ClaudeMotor:
    id = "claude"

    def __init__(self, api_key: str, modelo: str):
        self.cliente = anthropic.AsyncAnthropic(api_key=api_key)
        self.modelo = modelo

    async def preguntar(self, consulta: str, ctx: Contexto) -> RespuestaMotor:
        ubicacion = {"type": "approximate", "country": ctx.pais, "timezone": "America/Argentina/Buenos_Aires"}
        ciudad = ctx.ciudad or ciudad_de(ctx.zona)
        if ciudad:
            ubicacion["city"] = ciudad
            ubicacion["region"] = ctx.region
        herramienta = {"type": "web_search_20250305", "name": "web_search", "max_uses": 3, "user_location": ubicacion}
        mensajes = [{"role": "user", "content": consulta}]
        textos: list[str] = []
        fuentes: dict[str, dict] = {}
        try:
            # La API puede pausar un turno largo (pause_turn): se reenvía para que siga.
            for _ in range(3):
                r = await self.cliente.messages.create(
                    model=self.modelo, max_tokens=2048, system=SISTEMA, messages=mensajes, tools=[herramienta]
                )
                for bloque in r.content:
                    if bloque.type == "text":
                        textos.append(bloque.text)
                        for cita in getattr(bloque, "citations", None) or []:
                            url = getattr(cita, "url", None)
                            if url:
                                fuentes.setdefault(url, {"url": url, "titulo": getattr(cita, "title", "") or ""})
                    elif bloque.type == "web_search_tool_result" and isinstance(bloque.content, list):
                        for res in bloque.content:
                            url = getattr(res, "url", None)
                            if url:
                                fuentes.setdefault(url, {"url": url, "titulo": getattr(res, "title", "") or ""})
                if r.stop_reason != "pause_turn":
                    break
                mensajes = [*mensajes, {"role": "assistant", "content": r.content}]
        except anthropic.APIError as e:
            return RespuestaMotor(texto="", error=f"Claude: {e}")
        return RespuestaMotor(texto="".join(textos).strip(), fuentes=list(fuentes.values()))
