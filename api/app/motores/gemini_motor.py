"""Gemini por la API de Google, con búsqueda en Google (grounding) activada en cada consulta.

Es lo más parecido que hay por API al Modo IA de Google, que no tiene API oficial.
Revisá el nombre del modelo en la documentación de Google antes de usarlo a escala.
"""

import httpx

from .base import Contexto, RespuestaMotor

URL = "https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"


class GeminiMotor:
    id = "gemini"

    def __init__(self, api_key: str, modelo: str):
        self.api_key = api_key
        self.modelo = modelo

    async def preguntar(self, consulta: str, ctx: Contexto) -> RespuestaMotor:
        cuerpo = {
            "contents": [{"role": "user", "parts": [{"text": consulta}]}],
            "tools": [{"google_search": {}}],
        }
        try:
            async with httpx.AsyncClient(timeout=120) as http:
                r = await http.post(
                    URL.format(modelo=self.modelo), json=cuerpo, headers={"x-goog-api-key": self.api_key}
                )
            r.raise_for_status()
            datos = r.json()
        except httpx.HTTPStatusError as e:
            return RespuestaMotor(texto="", error=f"Gemini: {e.response.status_code} {e.response.text[:300]}")
        except httpx.HTTPError as e:
            return RespuestaMotor(texto="", error=f"Gemini: {e}")

        candidatos = datos.get("candidates") or []
        if not candidatos:
            return RespuestaMotor(texto="", error="Gemini: respuesta vacía")
        c = candidatos[0]
        texto = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts", []))
        fuentes = []
        for chunk in (c.get("groundingMetadata") or {}).get("groundingChunks", []):
            web = chunk.get("web") or {}
            if web.get("uri"):
                # Las URL de Gemini son redirecciones; el título suele traer el dominio real.
                fuentes.append({"url": web["uri"], "titulo": web.get("title", "")})
        return RespuestaMotor(texto=texto.strip(), fuentes=fuentes)
