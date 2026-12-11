# Aparecé

Producto de Oblicua Labs, el venture studio de Valentino. Aparecé mide y mejora si un negocio aparece en las respuestas de ChatGPT, Gemini, Claude, Copilot y el Modo IA de Google. Primeros clientes: gastronomía, odontología y estética en La Plata y CABA, y gastronomía en Pinamar. Planes: Medición ($45.000 por mes) y Gestión ($150.000 por mes), mes a mes y sin mínimo, con 50% de descuento el primer mes para los primeros 10 clientes en el plan mensual. Pagando el año, 12 meses por el precio de 10 y con el precio fijo. Gestión es ficha de Google, reseñas, preguntas frecuentes y directorios: no armamos webs ni manejamos redes.

## Sitio

- `/`: portada pública para clientes (se vende 100% online). Estática, sin llamadas a la API. Precios y condiciones en `web/lib/portada.ts`.
- `/admin`: panel interno con la clave (`ADMIN_CLAVE`).
- `/informe/?id=…`: informe público del dueño; esos links no se rompen nunca. `?id=ejemplo` lee `web/public/informe-ejemplo.json`.
- Si cambian precios o condiciones, cambian juntos `web/lib/portada.ts` (incluye `PRECIOS_AFUERA`, en dólares y euros), `planes()` en `web/lib/informe.ts`, la API (`PRECIO_*`, `PROMO`) y el kit. El precio anual lo calcula `precioAnual()` (10 meses). `/llms.txt` (`web/app/llms.txt/route.ts`) y la pregunta frecuente de precios se arman solos con `portada.ts`. La garantía de devolución es solo para Medición.
- Redes de Aparecé: `REDES` en `web/lib/portada.ts` (pie de la portada, JSON-LD y `/llms.txt`). En la bio de cada red va el link con `?r=`: `aparece.com.ar/?r=tiktok` (también `instagram`, `youtube`, `linkedin` o `tt`, `ig`, `yt`, `li`); así el WhatsApp de la portada dice «vengo de TikTok…» y se sabe de dónde llega cada consulta. Sin `?r=` queda el mensaje de siempre.
- Imagen para compartir: `web/public/compartir.png` (1200×630).

## Cobros

- Todo en `api/app/cobros/` y `docs/cobros.md`. Argentina: suscripción de Mercado Pago (preapproval) con alta automática y Factura C por Afip SDK. Afuera: Payoneer o transferencia con pedido mensual y Factura E a mano. Botón de baja y de arrepentimiento en `/baja/`.
- Mercado Pago es la fuente de verdad: el webhook y la tarea diaria solo disparan `sincronizar()`, que lee la suscripción y sus cobros de la API de Mercado Pago.
- Precios que se cobran en `api/app/cobros/planes.py`; los que se muestran en `web/lib/cobros.ts`. Cambian juntos.
- Los tests nunca llaman a Mercado Pago, ARCA ni Resend: usan `httpx.MockTransport`.

## Stack

- `api/`: FastAPI + SQLAlchemy 2 (SQLite en local; Postgres con `DATABASE_URL`). Python 3.11+.
- `web/`: Next.js 15 (App Router) + React 19 + Tailwind 4. TypeScript estricto.
- IA: SDK oficial de Anthropic; OpenAI y Gemini por HTTP con `httpx`.

## Comandos

- API: `cd api && uvicorn app.main:app --reload --port 8000`
- Tests: `cd api && pytest` (tienen que pasar antes de dar algo por terminado)
- Web: `cd web && npm run dev`; antes de terminar, `npm run build` (incluye lint y tipos)

## Reglas del producto

- **Solo APIs oficiales.** Nunca automatizar la app de ChatGPT, Gemini ni otro motor: los términos de uso lo prohíben.
- **El puntaje es el de la planilla.** Visibilidad 60, posición 20 (20, 10 o 5), exactitud 20 (20, 10 o 0); niveles rojo 0 a 30, amarillo 31 a 60, verde 61 a 100. Si cambia, cambian juntos `puntaje.py`, `tests/test_puntaje.py` y la planilla.
- **Lo simulado se dice.** El modo demo usa negocios inventados y lo aclara en cada respuesta y en el informe.
- **No prometer resultados.** Los textos para clientes dicen que se miden y mejoran señales; nunca que la IA va a nombrar al local.
- **Datos personales:** solo los comerciales que publica el negocio. Nunca pedir contraseñas: para la ficha de Google se pide acceso de administrador.

## Convenciones

- Textos de la interfaz en castellano rioplatense, con voseo, claros y cortos.
- Nombres de variables y funciones en castellano, como el código que ya existe.
- Cambios chicos, con tests. Nada de secretos en el repositorio: `.env` está en `.gitignore`.

## Qué sigue

Ver `docs/proximos-pasos.md`.
