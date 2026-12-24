"""La página /docs (Swagger UI), con su JavaScript fijo.

En /docs se escribe la clave del panel (deploy.md y alta-negocio.md lo piden para varios pasos). La página de FastAPI
carga el JavaScript de Swagger UI desde un CDN con la versión «@5»: la que haya ese día, sin comprobar. Si ese archivo
cambia (una versión nueva con una falla, el CDN o el paquete en manos de otro), lo que se escribe en la página queda a
la vista de ese código: la clave del panel decide en qué cuenta se cobran las señas.

Acá la página pide una versión exacta y le dice al navegador la huella de cada archivo (integrity): si no coincide, no
lo ejecuta. Además, la página no puede cargar nada de otro sitio ni mandar datos afuera de esta API (Content-Security-
Policy), no se puede mostrar dentro de otra y no manda de dónde viene (Referrer-Policy). /redoc no se usa: no se sirve.

Para subir de versión: bajar swagger-ui-dist de registry.npmjs.org, comprobar la huella que publica el registro y
calcular la de cada archivo con `openssl dgst -sha384 -binary ARCHIVO | openssl base64 -A`. tests/reservas/
test_seguridad.py mira que la versión sea exacta y que las huellas estén.
"""

import base64
import hashlib

from fastapi.responses import HTMLResponse

VERSION = "5.36.0"
CDN = "https://cdn.jsdelivr.net"
_BASE = f"{CDN}/npm/swagger-ui-dist@{VERSION}"
# sha384 de los archivos del paquete swagger-ui-dist 5.36.0 de npm (24/12/2026).
HUELLA_JS = "sha384-fUpRgC19yPykTqzdrUbdAg8NTiu16NEKf9U12J+IJWCg8/1mEI8f2+PEIz60Wyd+"
HUELLA_CSS = "sha384-z/AtSaOHGn5MJ5auAHXUypohywlIWLBZo1jeGmhdpVIbCnFhxAH92cwdV41oyINc"

_ARRANQUE = """
const ui = SwaggerUIBundle({
    url: '/openapi.json',
    dom_id: '#swagger-ui',
    layout: 'BaseLayout',
    deepLinking: true,
    showExtensions: true,
    showCommonExtensions: true,
    presets: [SwaggerUIBundle.presets.apis, SwaggerUIBundle.SwaggerUIStandalonePreset],
})
"""
_HUELLA_DEL_ARRANQUE = "sha256-" + base64.b64encode(hashlib.sha256(_ARRANQUE.encode()).digest()).decode()

_PAGINA = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex">
<link type="text/css" rel="stylesheet" href="{_BASE}/swagger-ui.css" integrity="{HUELLA_CSS}" crossorigin="anonymous">
<title>Aparecé API - Swagger UI</title>
</head>
<body>
<div id="swagger-ui"></div>
<script src="{_BASE}/swagger-ui-bundle.js" integrity="{HUELLA_JS}" crossorigin="anonymous"></script>
<script>{_ARRANQUE}</script>
</body>
</html>
"""

_ENCABEZADOS = {
    "Content-Security-Policy": (
        f"default-src 'none'; script-src {CDN} '{_HUELLA_DEL_ARRANQUE}'; style-src {CDN} 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-store",
}


async def pagina(_pedido=None) -> HTMLResponse:
    return HTMLResponse(_PAGINA, headers=_ENCABEZADOS)


def fijar(app) -> None:
    """Cambia la página /docs de FastAPI por la de acá y saca /redoc (y la vuelta de OAuth de Swagger, que no se usa)."""
    de_fastapi = {"/docs", "/redoc", "/docs/oauth2-redirect"}
    app.router.routes[:] = [ruta for ruta in app.router.routes if getattr(ruta, "path", None) not in de_fastapi]
    # Y que FastAPI no las vuelva a armar, las registre cuando las registre: para la app, ya no tiene documentación propia.
    app.docs_url = app.redoc_url = app.swagger_ui_oauth2_redirect_url = None
    app.add_route("/docs", pagina, methods=["GET"], include_in_schema=False)
