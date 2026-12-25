# Publicar Aparecé

Tres piezas, todas con plan gratis para probar:

| Pieza | Dónde | Costo |
| --- | --- | --- |
| Base de datos | Postgres en [Neon](https://neon.com) | Gratis: 1 GB por proyecto. Se pausa a los 5 minutos sin uso y se despierta sola. |
| API | Web service de Python en [Render](https://render.com) | Gratis para probar. Para vender, USD 7 por mes (plan `0.5c-512mb`). |
| Web | Sitio estático en Render | Gratis. |

**Por qué pagar la API cuando empieces a vender.** El plan gratis de Render se duerme a los 15 minutos sin uso y tarda cerca de un minuto en despertar. El dueño que abre el informe desde WhatsApp vería "Cargando el informe…" durante ese minuto.

**Por qué la web no va en Vercel gratis.** Los términos de Vercel dicen que el plan Hobby es solo para uso personal o no comercial. Aparecé es un negocio: en Vercel haría falta el plan Pro (USD 20 por mes). La web es un sitio estático (`npm run build` genera la carpeta `web/out`), así que en Render se publica gratis. Si igual preferís Vercel, ver el final.

## Paso a paso

Las claves y la conexión a la base se pegan en los paneles de Neon y Render. Nunca en un chat ni en el código.

1. **Neon.** Creá la cuenta, tocá *New Project* y elegí la región *AWS US East 1 (N. Virginia)*, la misma de la API. Copiá la *connection string* (empieza con `postgresql://`). Esa es la `DATABASE_URL`.
2. **Render.** Creá la cuenta con tu GitHub. Tocá *New > Blueprint* y elegí el repositorio `aparece`. Render lee `render.yaml` y arma dos servicios: `aparece-api` y `aparece-web`. Te pide los valores marcados (ver la tabla de abajo).
3. **Primer deploy.** Cuando termine, abrí `https://aparece-api.onrender.com/api/salud` (o la dirección que te dé Render). Tiene que decir `"modo": "real"` y `"pide_clave": true`.
4. **Ajustá las direcciones.** Si Render les puso otro nombre a los servicios, corregí `CORS_ORIGINS` y `RESERVAS_MCP_HOSTS` en la API y `NEXT_PUBLIC_API_URL` en la web, y redeployá la web (*Manual Deploy*): esa variable se graba al compilar. `RESERVAS_MCP_HOSTS` es el dominio de la API solo, en minúsculas, sin `https://` y sin barra al final (al revés que `CORS_ORIGINS`): si no coincide, la web y el panel andan igual pero `/mcp` les responde 421 a todos los agentes.
5. **Entrá al panel.** Abrí la web en `/admin` (la raíz es la portada para clientes), poné la `ADMIN_CLAVE` y hacé un diagnóstico de prueba. Con claves reales, cada diagnóstico completo con los tres motores cuesta hasta USD 1.

Después de esto, cada push a `main` redeploya solo.

## Variables de entorno

**API (`aparece-api`)**

| Variable | Qué es | Ejemplo |
| --- | --- | --- |
| `DATABASE_URL` | Conexión a Neon. Sin esto, la API usa SQLite y **pierde los datos en cada deploy**. | `postgresql://usuario:clave@ep-xxx.us-east-1.aws.neon.tech/neondb?sslmode=require` |
| `ADMIN_CLAVE` | Clave del panel. Larga e inventada por vos. Sin esto, cualquiera puede gastar tus créditos. | una frase de 4 o 5 palabras |
| `CORS_ORIGINS` | Dirección de la web, para que el navegador pueda leer la API. Si son varias, separadas por comas. | `https://aparece-web.onrender.com` |
| `ANTHROPIC_API_KEY` | Clave de Claude. También activa la lectura de respuestas y el control de datos. | `sk-ant-…` |
| `OPENAI_API_KEY` | Clave de ChatGPT. Vacía = no se usa ese motor. | `sk-…` |
| `GEMINI_API_KEY` | Clave de Gemini. Vacía = no se usa ese motor. | `AIza…` |
| `CONTACTO_WHATSAPP` | Respaldo del número de WhatsApp si la web no tiene `NEXT_PUBLIC_WHATSAPP_NUMERO`. | `5492216065005` |
| `FIRMA` | Cómo firmás el mensaje de WhatsApp y el informe. | `Valentino, de Aparecé` |
| `PRECIO_MEDICION`, `PRECIO_GESTION`, `PROMO` | Precios y promo del informe. Opcionales: si no están, van los de abajo. El informe calcula solo el precio del primer mes con la promo. | `$45.000`, `$150.000`, `50% de descuento el primer mes para los primeros 10 clientes, en el plan mensual` |
| `CLAUDE_MODELO_CONTENIDOS` | Modelo para los textos del Plan Gestión (ficha, preguntas frecuentes y reseñas). Hasta USD 0,03 por vez. | `claude-sonnet-5-5` |
| `CLAUDE_MODEL`, `OPENAI_MODEL`, `GEMINI_MODEL` | Modelos de cada motor. | `claude-haiku-5-5`, `gpt-6-luna`, `gemini-flash-latest` |
| `RESERVAS_MCP_HOSTS` | Puente de reservas: dominio de la API, sin `https://`, para que el servidor MCP (`/mcp`) atienda. Si falta o no coincide, `/mcp` responde 421. Si son varios, separados por comas. | `aparece-api.onrender.com` |
| `RESERVAS_ANTICIPACION_MINUTOS`, `RESERVAS_DIAS_ADELANTE` | Puente de reservas: con cuánta anticipación mínima se puede reservar y hasta cuántos días adelante. Opcionales. | `60`, `30` |
| `PYTHON_VERSION` | Versión de Python en Render. | `3.13.5` |

**Web (`aparece-web`)**

| Variable | Qué es | Ejemplo |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | Dirección de la API. Se graba al compilar: si cambia, hay que redeployar la web. | `https://aparece-api.onrender.com` |
| `NEXT_PUBLIC_WHATSAPP_NUMERO` | Número de WhatsApp de Aparecé, en formato internacional y sin `+`. Lo usan los botones de la portada y el "Quiero el plan" del informe. Ya viene en `render.yaml`; si falta o no es un número, la portada usa el de siempre y el build no se rompe. | `5492216065005` |

## Dominio propio

Cuando registres `aparece.com.ar` en NIC Argentina:

1. En `aparece-web`, *Settings > Custom Domains*, agregá `aparece.com.ar` (y `www.aparece.com.ar`, si lo querés) y seguí las instrucciones de DNS que te da Render.
2. Agregá esas direcciones a `CORS_ORIGINS` de la API, separadas por comas: `https://aparece.com.ar,https://www.aparece.com.ar,https://aparece-web.onrender.com`. Sin esto, el panel y los informes abiertos desde el dominio no cargan.
3. La portada (`/`) no usa la API: anda aunque la API esté dormida. El panel queda en `aparece.com.ar/admin`.

Los links de informes ya mandados siguen andando en la dirección vieja de Render.

## Alternativas

**Railway para la API.** *New Project > Deploy from GitHub repo*, elegí `aparece`, en *Settings* poné *Root Directory* `api` y *Start Command* `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Cargá las mismas variables. El plan Hobby cuesta USD 5 por mes e incluye USD 5 de uso.

**Vercel para la web.** *Add New > Project*, elegí `aparece`, *Root Directory* `web`, variable `NEXT_PUBLIC_API_URL`. Recordá que para un negocio hace falta el plan Pro.

## Si algo falla

- **La web dice que no se pudo conectar con la API:** revisá `NEXT_PUBLIC_API_URL` (y redeployá la web) y que `CORS_ORIGINS` tenga la dirección exacta de la web, con `https://` y sin barra al final.
- **El panel no acepta la clave:** es la `ADMIN_CLAVE` de la API, tal cual. Si la cambiás, Render reinicia la API solo.
- **El panel dice que hubo demasiados intentos:** desde esa conexión se escribió mal la clave 10 veces en 15 minutos. Esperá lo que dice el mensaje o entrá desde otra conexión (por ejemplo, los datos del celular). La clave correcta no gasta intentos.
- **Respuestas con error en un motor:** casi siempre es la clave o el nombre del modelo. El script `scripts/primer_caso.py` muestra el error completo.
