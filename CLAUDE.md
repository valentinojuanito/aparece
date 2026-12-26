# Aparecé

Producto de Oblicua Labs, el venture studio de Valentino. Aparecé mide y mejora si un negocio aparece en las respuestas de ChatGPT, Gemini, Claude, Copilot y el Modo IA de Google. Primeros clientes: gastronomía, odontología y estética en La Plata y CABA, y gastronomía en Pinamar. Planes: Aparecer ($45.000 por mes; antes «Medición», que sigue siendo su nombre en el código) y Gestión ($150.000 por mes), mes a mes y sin mínimo, con 50% de descuento el primer mes para los primeros 10 clientes en el plan mensual. Pagando el año, 12 meses por el precio de 10 y con el precio fijo. Las reservas (link, QR o IA) están en beta: gratis hasta el 31/3/2027 y después incluidas en todos los planes; desde el cuarto profesional, $15.000 por mes cada uno. Gestión es ficha de Google, reseñas, preguntas frecuentes y directorios: no incluye armar webs ni manejar redes. En Aparecer la ficha de Google se ordena una sola vez, el primer mes (categoría, horario, teléfono, dirección y descripción); en Gestión se mantiene todos los meses. Los negocios que no dan turnos van a Aparecer. Hay un tercer plan, Personalizado, para los que quieren que les hagamos todo, den turnos o no: todo lo de Gestión, contenido nuevo cada mes para su web y, si hace falta, la página web. No tiene precio público («Lo armamos con vos»): se habla con cada cliente. El software a medida no es un plan: es un proyecto aparte de Oblicua Labs, con su propio presupuesto.

## Sitio

- `/`: portada pública para clientes (se vende 100% online). Estática, sin llamadas a la API. Precios y condiciones en `web/lib/portada.ts`.
- `/admin`: panel interno con la clave (`ADMIN_CLAVE`).
- `/informe/?id=…`: informe público del dueño; esos links no se rompen nunca. `?id=ejemplo` lee `web/public/informe-ejemplo.json`.
- Si cambian precios o condiciones, cambian juntos `web/lib/portada.ts` (incluye `PRECIOS_AFUERA`, en dólares y euros), `planes()` en `web/lib/informe.ts`, la API (`PRECIO_*`, `PROMO`) y el kit. El precio anual lo calcula `precioAnual()` (10 meses). `/llms.txt` (`web/app/llms.txt/route.ts`) y la pregunta frecuente de precios se arman solos con `portada.ts`. La garantía de devolución es solo para Aparecer.
- Personalizado es `PLAN_PERSONALIZADO` en `web/lib/informe.ts`: no es un `Plan` porque no tiene precio, y las cuentas del primer mes, del año y de afuera no se le aplican. Ningún importe de Personalizado va en la web, el repositorio, los tests ni los PR; `probar-portada.mjs` controla que su tarjeta no muestre ninguno.
- En Aparecer, los puntos de las reservas van aparte (`Plan.siDasTurnos`), debajo de «Y si das turnos:», en la portada, el informe, el PDF y `/llms.txt`. Los sistemas a medida (`SISTEMA_A_MEDIDA` en `web/lib/portada.ts`) son una franja discreta debajo de los planes, no una cuarta tarjeta: sin importes, plazos ni trabajos anteriores, y el informe y el PDF no los ofrecen.
- El plan de $45.000 se llama «Aparecer» en todo lo que ve un cliente (`Plan.nombre`). «Medición» queda solo como clave interna: `Plan.clave`, `PRECIOS_AFUERA`, `precio_medicion` y `PRECIO_MEDICION` no se renombran.
- La portada le habla a cualquier negocio («tu negocio», «tus clientes»), dé turnos o no; «paciente» queda solo para el informe de un consultorio. Los rubros de «¿Para qué negocios sirve?» (`PARA_QUIENES` en `web/lib/portada.ts`) son los que mide la API (`RUBROS` en `api/app/consultas.py`), no clientes; `api/tests/test_rubros.py` controla que coincidan. Las reservas son de turnos: nada dice que Aparecé vende productos o tiene carrito.
- Inicio y agenda de la portada (`web/components/portada/Inicio.tsx` y `TuDia.tsx`): la fachada de ventanas y la agenda que se demuestra sola son de ejemplo, con datos inventados, y lo dicen. En la fachada hay siempre 17 ventanas prendidas (se prende una y se apaga la más vieja): la portada no insinúa que la agenda se llena. La agenda no llama a la API, no abre WhatsApp y no guarda nada. La fluidez del inicio se mide a mano con `node scripts/medir-fluidez.mjs`.
- Reservas en la portada: son dibujos con los datos del Consultorio Demo, y lo dicen. El botón «Probalo como cliente», el QR y el link de privacidad salen de `RESERVAS_WEB_URL` (`web/lib/reservas.ts`, `docs/deploy.md`); sin esa variable no se muestran. Las reservas con IA hoy funcionan con Claude: no sumar otros motores. Las señas todavía no están activas en la beta. No mostrar funciones que no estén publicadas, ni testimonios, ni cifras de resultados. Lo controla `web/scripts/probar-portada.mjs`.
- Redes de Aparecé: `REDES` en `web/lib/portada.ts` (pie de la portada, JSON-LD y `/llms.txt`). En la bio de cada red va el link con `?r=`: `aparece.com.ar/?r=tiktok` (también `instagram`, `youtube`, `linkedin` o `tt`, `ig`, `yt`, `li`); así el WhatsApp de la portada dice «vengo de TikTok…» y se sabe de dónde llega cada consulta. Sin `?r=` queda el mensaje de siempre.
- Imagen para compartir: `web/public/compartir.png` (1200×630).

## Stack

- `api/`: FastAPI + SQLAlchemy 2 (SQLite en local; Postgres con `DATABASE_URL`). Python 3.11+.
- `web/`: Next.js 15 (App Router) + React 19 + Tailwind 4. TypeScript estricto.
- IA: SDK oficial de Anthropic; OpenAI y Gemini por HTTP con `httpx`.

## Comandos

- API: `cd api && uvicorn app.main:app --reload --port 8000`
- Tests: `cd api && pytest` (tienen que pasar antes de dar algo por terminado)
- Web: `cd web && npm run dev`; antes de terminar, `npm run build` (incluye lint y tipos)
- Portada: después de `npm run build`, `node scripts/probar-qr.mjs` y `node scripts/probar-portada.mjs` (este usa Playwright, que no está en `package.json`: `npm i --no-save playwright` o `PLAYWRIGHT=/ruta`)

## Reglas del producto

- **Solo APIs oficiales.** Nunca automatizar la app de ChatGPT, Gemini ni otro motor: los términos de uso lo prohíben.
- **El puntaje es el de la planilla.** Visibilidad 60, posición 20 (20, 10 o 5), exactitud 20 (20, 10 o 0); niveles rojo 0 a 30, amarillo 31 a 60, verde 61 a 100. Si cambia, cambian juntos `puntaje.py`, `tests/test_puntaje.py` y la planilla.
- **La lectura de las respuestas tiene piso.** Cómo se decide si el local aparece, en qué puesto y quiénes son los competidores está en `docs/precision-diagnostico.md`. Se mide con respuestas de ejemplo guardadas (`api/tests/datos/diagnostico`) y `api/tests/test_precision.py` no deja que empeore. Ante la duda, el local no aparece: decir «aparecés» de más es el peor error.
- **Lo simulado se dice.** El modo demo usa negocios inventados y lo aclara en cada respuesta y en el informe.
- **No prometer resultados.** Los textos para clientes dicen que se miden y mejoran señales; nunca que la IA va a nombrar al local.
- **Datos personales:** solo los comerciales que publica el negocio. Nunca pedir contraseñas: para la ficha de Google se pide acceso de administrador.

## Convenciones

- Textos de la interfaz en castellano rioplatense, con voseo, claros y cortos.
- Nombres de variables y funciones en castellano, como el código que ya existe.
- Cambios chicos, con tests. Nada de secretos en el repositorio: `.env` está en `.gitignore`.

## Qué sigue

Ver `docs/proximos-pasos.md`.
