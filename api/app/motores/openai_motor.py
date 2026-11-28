"""ChatGPT por la API de OpenAI (Responses API) con búsqueda web obligatoria.

Los términos de OpenAI no permiten extraer respuestas de la app en forma automatizada:
por eso se usa la API. Las respuestas pueden diferir de las de la app.
El modelo por defecto (gpt-6-luna) admite la herramienta web_search en la Responses API:
https://developers.openai.com/api/docs/models/gpt-6-luna
"""

import httpx

from .base import Contexto, RespuestaMotor, ciudad_de

URL = "https://api.openai.com/v1/responses"


class OpenAIMotor:
    id = "chatgpt"

    def __init__(self, api_key: str, modelo: str):
        self.api_key = api_key
        self.modelo = modelo

    async def preguntar(self, consulta: str, ctx: Contexto) -> RespuestaMotor:
        ubicacion = {"type": "approximate", "country": ctx.pais, "timezone": "America/Argentina/Buenos_Aires"}
        ciudad = ctx.ciudad or ciudad_de(ctx.zona)
        if ciudad:
            ubicacion.update({"city": ciudad, "region": ctx.region})
        cuerpo = {
            "model": self.modelo,
            "input": consulta,
            "tools": [{"type": "web_search", "user_location": ubicacion}],
            # Siempre busca: las recomendaciones tienen que salir de la web de hoy, no de la memoria del modelo.
            "tool_choice": "required",
        }
        try:
            async with httpx.AsyncClient(timeout=120) as http:
                r = await http.post(URL, json=cuerpo, headers={"Authorization": f"Bearer {self.api_key}"})
            r.raise_for_status()
            datos = r.json()
        except httpx.HTTPStatusError as e:
            return RespuestaMotor(texto="", error=f"ChatGPT: {e.response.status_code} {e.response.text[:300]}")
        except httpx.HTTPError as e:
            return RespuestaMotor(texto="", error=f"ChatGPT: {e}")

        textos: list[str] = []
        fuentes: dict[str, dict] = {}
        for item in datos.get("output", []):
            if item.get("type") != "message":
                continue
            for parte in item.get("content", []):
                if parte.get("type") == "output_text":
                    textos.append(parte.get("text", ""))
                    for nota in parte.get("annotations", []):
                        if nota.get("type") == "url_citation" and nota.get("url"):
                            fuentes.setdefault(nota["url"], {"url": nota["url"], "titulo": nota.get("title", "")})
        return RespuestaMotor(texto="\n".join(textos).strip(), fuentes=list(fuentes.values()))
