# Aparecé: diagnóstico automático de visibilidad en IA

Aparecé mide si un negocio aparece cuando alguien le pregunta a la IA por su rubro en su zona. Hace lo mismo que el diagnóstico manual del kit, pero solo:

1. Le hace las 12 consultas del kit a cada motor: 10 sobre el rubro en la zona y 2 sobre el local.
2. Lee cada respuesta: qué negocios nombra, en qué orden, si aparece el local y qué fuentes cita.
3. Calcula el puntaje de 0 a 100 con la misma cuenta que la planilla. Los tests lo comprueban con los mismos casos.
4. Arma las tres recomendaciones, el mensaje de WhatsApp y el informe para el dueño: un link público que se abre bien en el celular, con PDF para descargar o compartir, los planes y la evolución mes a mes.
5. Guarda cada medición del mismo local, así el informe del mes siguiente se compara con el anterior.
6. **Plan Gestión:** una vista por cliente con el checklist del mes (ficha de Google, reseñas, web y preguntas frecuentes, directorios) y un botón que arma con IA la descripción para Google Maps, 5 preguntas frecuentes y 3 respuestas a reseñas, listas para copiar.

Los tres motores buscan en la web en cada consulta: ChatGPT con la búsqueda obligatoria (`tool_choice: required`), Claude con la herramienta de búsqueda web y Gemini con la búsqueda de Google. Así las recomendaciones salen de la web de hoy y no de la memoria del modelo.

Planes del informe: Aparecer $45.000 y Gestión $150.000 por mes, mes a mes y sin mínimo, con 50% de descuento el primer mes para los primeros 10 clientes en el plan mensual. Pagando el año, 12 meses por el precio de 10 ($450.000 y $1.500.000), con el precio fijo. El botón "Quiero el plan" abre WhatsApp al número de `NEXT_PUBLIC_WHATSAPP_NUMERO` con el nombre del local y el plan elegido. El plan Personalizado, para quien quiere que hagamos todo, no tiene precio de lista: se arma con cada negocio. Los sistemas a medida van aparte de los planes y solo se ofrecen en la portada.

Sin claves de API funciona en **modo demo**, con respuestas simuladas y negocios inventados. Todo lo simulado dice que es simulado.

## Cómo correrlo

Necesitás Python 3.11 o más nuevo y Node 20 o más nuevo. Son dos procesos, cada uno en su terminal.

**API** (puerto 8000):

```bash
cd api
python -m venv .venv
source .venv/bin/activate        # en Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # opcional: para usar los motores reales
uvicorn app.main:app --reload --port 8000
```

**Web** (puerto 3000):

```bash
cd web
npm install
npm run dev
```

Abrí http://localhost:3000: es la portada pública para clientes, con planes, precios y el botón de WhatsApp. El panel está en http://localhost:3000/admin y pide la clave solo si la API tiene `ADMIN_CLAVE`. El informe para el cliente (`/informe/?id=…`) es público, y `/informe/?id=ejemplo` muestra uno de ejemplo sin llamar a la API.

**Tests:** `cd api && pytest`. **Web:** `npm run build` revisa tipos y lint y genera el sitio estático en `web/out`.

## Modo real

En `api/.env` cargá las claves que tengas. Cada motor se activa solo si tiene su clave:

| Clave | Motor | Qué usa |
| --- | --- | --- |
| `OPENAI_API_KEY` | ChatGPT | Responses API con búsqueda web |
| `GEMINI_API_KEY` | Gemini | API de Gemini con búsqueda en Google; es lo más parecido al Modo IA de Google, que no tiene API |
| `ANTHROPIC_API_KEY` | Claude | Messages API con búsqueda web. Además, activa la lectura de respuestas con IA y el control de exactitud de los datos |

**Costos.** `scripts/primer_caso.py` muestra el costo máximo antes de consultar y pide confirmación. Con los precios de noviembre de 2026: la prueba controlada (solo Claude, 5 consultas) cuesta hasta USD 0,21, y un diagnóstico completo con los tres motores, hasta USD 0,99. Claude cobra la búsqueda web a USD 10 cada 1.000 búsquedas, más los tokens ([precios](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool)).

- Prueba real paso a paso: `docs/prueba-real.md`.
- Publicarlo (Neon, Render y sitio estático): `docs/deploy.md` y `render.yaml`.

## Límites que hay que tener en cuenta

- Las respuestas por API pueden ser distintas de las de la app de cada motor. Comparalas en los primeros diagnósticos reales.
- Los términos de OpenAI no permiten extraer respuestas de la app en forma automatizada: por eso todo va por API.
- Copilot no tiene API pública para esto; queda afuera.
- Cada diagnóstico es una foto del día: las respuestas cambian.

## Estructura

```
api/
  app/
    main.py             rutas de la API
    servicio.py         corre un diagnóstico de punta a punta
    consultas.py        consultas base por rubro (22 rubros: `RUBROS`)
    motores/            ChatGPT, Gemini, Claude y el simulado
    analisis.py         negocios nombrados, búsqueda del local, fuentes y exactitud
    puntaje.py          la cuenta de 0 a 100, igual a la planilla
    recomendaciones.py  competidores, fuentes, acciones y mensaje de WhatsApp
  tests/
  scripts/primer_caso.py  diagnóstico real desde la terminal, con costo estimado y confirmación
  casos/                  datos de cada caso real (el estudio jurídico y la tienda de suplementos)
web/
  app/page.tsx          portada pública (/): qué medimos, cómo funciona, planes y WhatsApp
  app/admin/            panel interno (/admin): diagnósticos, historial y Plan Gestión, con la clave
  app/informe/          informe público para el dueño del local
  components/           InformePDF (el PDF), Evolucion (gráfico), Acceso (clave)
  lib/                  cliente de la API, contenido del informe y condiciones de la portada (portada.ts)
  public/               informe-ejemplo.json, hecho con los motores simulados
docs/                   prueba real, deploy y próximos pasos
render.yaml             publicación en Render (API y web)
brand/                  logos de Oblicua Labs, Aparecé y Apuntá (SVG)
```
