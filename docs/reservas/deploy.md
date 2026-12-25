# Publicar el puente de reservas para probarlo

El puente de reservas vive en la rama `puente` y todavía no está en `main`. Para probarlo con Mercado Pago, con Claude y desde el celular se publica como **dos servicios aparte en Render**: la API, `aparece-reservas-api`, con **su propia base de datos**, y su web, `aparece-reservas-web` (las páginas `/reservar` y `/turnos`). Para publicarlo no se toca `render.yaml` (la rama le suma una sola variable, `RESERVAS_MCP_HOSTS`, que se usa recién cuando el puente llegue a `main`) ni los servicios `aparece-api` y `aparece-web`: siguen saliendo de `main` como siempre, y la web de `main` no cambia.

No hace falta saber Python: todo se hace en los paneles de Neon, Render, Mercado Pago, Resend y Claude, y en una página de la API que se maneja con el navegador (`/docs`).

Al terminar vas a tener:

| Qué | Dirección (si Render te da otro nombre, cambiá `aparece-reservas-api.onrender.com` en todas) |
| --- | --- |
| La API del puente | `https://aparece-reservas-api.onrender.com` |
| Página para usar la API desde el navegador | `https://aparece-reservas-api.onrender.com/docs` |
| Servidor MCP (para Claude) | `https://aparece-reservas-api.onrender.com/mcp` |
| Vuelta de Mercado Pago (OAuth) | `https://aparece-reservas-api.onrender.com/api/reservas/mp/oauth/vuelta` |
| Avisos de Mercado Pago (webhook) | `https://aparece-reservas-api.onrender.com/api/reservas/mp/avisos` |
| Vuelta de Google Calendar (paso 18; apagado hasta que cargues sus variables) | `https://aparece-reservas-api.onrender.com/api/reservas/agendas/google/oauth/vuelta` |
| Avisos de Google Calendar (paso 18) | `https://aparece-reservas-api.onrender.com/api/reservas/agendas/google/avisos` |
| La web del puente (paso 8; si Render te da otro nombre, cambiá `aparece-reservas-web.onrender.com`) | `https://aparece-reservas-web.onrender.com` |
| Página para reservar en el Consultorio Demo | `https://aparece-reservas-web.onrender.com/reservar/?n=consultorio-demo` |
| Página para compartir el link del Consultorio Demo (links, QR, cartel e historia) | `https://aparece-reservas-web.onrender.com/reservar/compartir/?n=consultorio-demo` |
| Página para reservar en la Estética Demo (día 7) | `https://aparece-reservas-web.onrender.com/reservar/?n=estetica-demo` |
| Agenda del Consultorio Demo (día 7: hoy y mañana, sin clave) | `https://aparece-reservas-web.onrender.com/reservar/agenda/?n=consultorio-demo` |

**Las claves se pegan solo en los paneles** de Neon, Render, Mercado Pago y Resend. Nunca en un chat, en un mail ni en el código.

## Antes de empezar: dos claves que inventás vos

Generalas con el generador de contraseñas de tu navegador o de tu gestor de contraseñas (40 caracteres, letras y números) y guardalas en el gestor:

- **`ADMIN_CLAVE`**: la clave del panel de este servicio. Que sea **distinta** de la de `aparece-api`. **Mínimo 32 caracteres:** con una más corta el panel de reservas responde «ADMIN_CLAVE es corta…» y no abre (acá decide en qué cuenta se cobran las señas). Con 10 claves equivocadas en 15 minutos desde una conexión, esa conexión queda frenada: hay que esperar lo que dice el mensaje.
- **`RESERVAS_CLAVE_CIFRADO`**: cifra los permisos de Mercado Pago de cada negocio. **Mínimo 32 caracteres.** Si la perdés o la cambiás, los negocios conectados quedan sin cobro y tienen que volver a conectar su Mercado Pago.

## 1. Base de datos aparte, en Neon

1. Entrá a Neon con tu cuenta y tocá *New Project*. Nombre del proyecto: `aparece-reservas`. Versión de Postgres: **16** (la misma con la que corren los tests en GitHub). Región: *AWS US East 1 (N. Virginia)*, la misma de la API. *(Ya creado el 18/12.)*
2. Neon crea adentro una base que se llama **`neondb`**: esa es la base. `aparece-reservas` es el nombre del proyecto, no de la base.
3. Tocá *Connect* y **apagá *Connection pooling***: la dirección tiene que ser la directa, sin `-pooler` en el nombre del host (por ejemplo `ep-algo-123456.us-east-1.aws.neon.tech`, no `ep-algo-123456-pooler…`). El puente usa candados de la base que van mejor con la conexión directa, como en los tests. Copiá la *connection string* (empieza con `postgresql://` y termina en `/neondb?sslmode=require`). Es la `DATABASE_URL` de este servicio.

**No uses la base de `aparece-api`.** Este servicio crea sus tablas al arrancar con el código de `puente`, que todavía puede cambiar; y las reservas, los negocios y los pagos de prueba no se tienen que mezclar con los datos de los clientes. Cuando el puente llegue a `main`, sus tablas se crean solas en la base de producción.

## 2. Servicio nuevo en Render

1. En Render tocá *New > Web Service*. **No** uses *New > Blueprint*: crearía otra copia de `aparece-api` y `aparece-web`.
2. Elegí el repositorio `aparece` y completá:

| Campo | Valor |
| --- | --- |
| Name | `aparece-reservas-api` (nunca `aparece-api` ni `aparece-web`) |
| Region | *Virginia (US East)* (no se puede cambiar después) |
| Branch | `puente` |
| Root Directory | `api` (Render lo muestra como `api/`) |
| Language | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python -m app.reservas.semilla && uvicorn app.main:app --host 0.0.0.0 --port $PORT` (el campo viene con `gunicorn your_application.wsgi`: borralo y pegá este) |
| Compute (antes *Instance Type*) | *Free* para probar (ver «El plan gratis» abajo) |

3. Antes de crear, cargá las variables del paso 3 en la sección *Environment Variables* del mismo formulario (o después, en *Environment*). No uses el botón *Generate* de cada valor: las claves son las que inventaste.
4. En el mismo formulario, abrí *Advanced* (después de crear, lo mismo está en *Settings*):
   - *Health Check Path*: `/api/salud` (el `/healthz` que se ve en gris es solo un ejemplo).
   - *Auto-Deploy*: *On Commit* (ya viene así). Así cada merge a `puente` lo vuelve a publicar solo. No elijas *After CI Checks Pass*: los tests corren en los PR, no en `puente`, y nunca publicaría.
5. Tocá *Deploy web service* y copiá la dirección que te dio Render (arriba, debajo del nombre). Si no es `aparece-reservas-api.onrender.com` (pasa si el nombre ya estaba tomado), usá la tuya en todo lo que sigue.

El Start Command carga primero los negocios inventados, para probar: el **Consultorio Demo**, desde el día 7 la **Estética Demo** y, desde el buscador entre negocios, **Dental Palermo Demo** y **Sonrisas Belgrano Demo** (dos consultorios con precios inventados, para comparar). Mira cada uno por su id: crea el que falta y no toca el que ya está, ni los cambios que le hayas hecho (por ejemplo, la seña bajada del paso 9). Después arranca la API. Con un deploy de un código que trae la Estética Demo, aparece sola.

## 3. Variables (Render, *Environment*)

| Variable | Valor | Para qué |
| --- | --- | --- |
| `PYTHON_VERSION` | `3.13.5` | La misma versión que `aparece-api`. |
| `DATABASE_URL` | La de Neon del paso 1 | Sin ella, la API usa una base local y la pierde en cada deploy. |
| `ADMIN_CLAVE` | La que inventaste (32 caracteres o más) | Protege el panel de reservas (conectar Mercado Pago, ver avisos). Sin ella, o si es más corta, el panel queda cerrado. |
| `RESERVAS_MCP_HOSTS` | `aparece-reservas-api.onrender.com` | El dominio solo, sin `https://` y sin barra. Si no coincide, `/mcp` responde 421 y Claude no se conecta. El dominio propio (paso 17) se suma solo. |
| `RESERVAS_CLAVE_CIFRADO` | La que inventaste (32 caracteres o más) | Cifra los permisos de Mercado Pago de los negocios, y con qué se entra a su agenda si usa otro sistema. Guardala en un lugar seguro y no la cambies: con otra clave, los negocios conectados dejan de tomar señas hasta que vuelvas a poner esta o se vuelvan a conectar. |
| `MP_RESERVAS_CLIENT_ID` | El *Client ID* de la aplicación de Mercado Pago (paso 4) | |
| `MP_RESERVAS_CLIENT_SECRET` | El *Client Secret* de esa aplicación (paso 4) | |
| `MP_RESERVAS_REDIRECT_URI` | `https://aparece-reservas-api.onrender.com/api/reservas/mp/oauth/vuelta` | Tiene que ser **idéntica** a la que cargues en Mercado Pago. De su dominio sale también la dirección de los avisos. Cuando `RESERVAS_WEB_URL` pase a `reservas.aparece.com.ar`, esta queda como está y la API usa la del dominio propio (paso 17). |
| `MP_RESERVAS_WEBHOOK_SECRET` | La *clave secreta* de Webhooks (paso 4) | Para comprobar que un aviso viene de Mercado Pago. |
| `RESERVAS_SOLO_DEMO` | `1`, escrita a propósito, hasta que se habiliten los negocios reales. Ese día: `0`, con el remitente ya en un dominio verificado en Resend (paso 7) y la API en un plan pago de Render (ver «El plan gratis») | El interruptor de la plata y los mails. Con `1` (igual que sin la variable, o con cualquier valor que no sea `0`) está cerrado: **solo los demos** cobran seña y mandan mails. Un negocio real se puede cargar y reservar en sus servicios sin seña, pero no puede conectar su Mercado Pago, no cobra señas y no recibe ni manda mails. Con `0` se abre para todos. Los demos andan igual con el interruptor cerrado (también el cobro del Consultorio Demo con `RESERVAS_DEMO_COBRA=1`). `/api/reservas/salud` y `chequeo_render.py` dicen cómo está. |
| `MP_RESERVAS_CUENTAS_DE_APARECE` | El *User ID* de la cuenta de Mercado Pago dueña de la aplicación (paso 4). Si Aparecé cobra sus planes con otra cuenta, los dos, separados por coma: `123456789,987654321` | Las cuentas de Mercado Pago de Aparecé, donde nunca se cobra una seña: si alguien abre el link de conexión con una de esas cuentas, no se conecta, y ninguna seña se cobra ahí. Solo números. **El *User ID* no figura en los datos de la aplicación:** se saca del *Access Token* de producción (paso 4, *Credenciales de producción*): son los números que van después del último guion (`APP_USR-1234567890123456-121812-abc…-`**`987654321`**). Nunca pegues el token. **Ojo: el número que muestra la tarjeta de la aplicación es el *Client ID*, no el User ID:** si cargás ese, la guardia que impide cobrar señas en la cuenta de Aparecé no la reconoce. Como en esta copia no va `MP_ACCESS_TOKEN`, es la única forma de que la API sepa cuáles son; donde sí está, la cuenta de ese token se reconoce sola. |

**No cargues** `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` ni `GEMINI_API_KEY`: esta copia no necesita hacer diagnósticos, y sin ellas no gasta créditos. Tampoco `MP_ACCESS_TOKEN` ni ninguna credencial de cobros de Aparecé: las señas se cobran con el Mercado Pago de cada negocio, nunca con el de Aparecé.

Las variables de Mercado Pago las vas a tener después del paso 4. Mientras falten, la API anda igual: los servicios con seña no se pueden reservar (salvo en el Consultorio Demo, donde la seña es simulada) y el panel dice qué variable falta (nunca su valor).

**Mails y web** (los vas a tener después de los pasos 7 y 8; mientras falten, la API anda igual, pero no salen mails y la web no la puede llamar):

| Variable | Valor | Para qué |
| --- | --- | --- |
| `RESERVAS_MAIL_PROVEEDOR` | `resend` | Prende los mails. Vacía: no sale ningún mail (quedan guardados y salen cuando la cargues, si todavía sirven). |
| `RESERVAS_MAIL_CLAVE` | La *API key* de Resend (paso 7) | Secreta, como las de Mercado Pago. |
| `RESERVAS_MAIL_REMITENTE` | `Aparecé Reservas <reservas@avisos.aparece.com.ar>` (con tu dominio del paso 7), o `Aparecé Reservas <onboarding@resend.dev>` para probar sin dominio | Quién manda los mails. Con el de prueba (`@resend.dev`), Resend entrega solo al mail con el que creaste la cuenta: Aparecé manda entonces solo a `RESERVAS_DEMO_EMAIL`. |
| `RESERVAS_DEMO_EMAIL` | Tu mail (el de la cuenta de Resend, si usás el remitente de prueba) | Adónde van los mails del Consultorio Demo. **Una reserva del demo manda mails solo si se hizo con ese mismo mail:** entonces llegan los dos, el de la persona y el del negocio. Si se reservó con otro mail o sin mail, no sale ninguno (tampoco el del negocio). Ojo: en el demo Claude dice siempre que no llega ningún código por mail, también cuando reservás con este mail y los mails sí llegan; el demo no promete mails para que la respuesta no sirva para adivinar esta dirección. El demo lo puede usar cualquiera: así no sirve para mandarle mails a otro. Sin esta variable, el demo no manda mails. |
| `RESERVAS_WEB_URL` | `https://aparece-reservas-web.onrender.com` (sin barra al final) | La web del paso 8: de acá salen el link «ver o cancelar el turno» de los mails y la vuelta de Mercado Pago después de pagar. Tiene que ser `https://`: si no, los mails van sin link (con el número y el código escritos) y Mercado Pago no vuelve solo a la web. También es la única dirección que la API acepta para los datos estructurados de la página de un negocio. **Es la única variable de la dirección pública:** para pasar a `reservas.aparece.com.ar`, el paso 17. |
| `RESERVAS_RESUMEN_SEMANAL` | Nada por ahora. `1` cuando quieras prender el resumen de los lunes (paso 16) | Manda a cada dueño los números de su semana. Sin la variable, o con otro valor, no sale ninguno. |
| `CORS_ORIGINS` | `https://aparece-reservas-web.onrender.com` (sin barra al final) | Le dice al navegador que la web del paso 8 puede llamar a esta API. Si no coincide letra por letra, la página dice «No pudimos cargar los turnos». La de `RESERVAS_WEB_URL` se suma sola. |

**Para probar con cuentas de prueba** (paso 9) sumá además:

| Variable | Valor | Para qué |
| --- | --- | --- |
| `MP_RESERVAS_TOKENS_DE_PRUEBA` | `1` | **Solo para el negocio de demostración:** al conectarlo, pide a Mercado Pago credenciales de prueba, y acepta pagos de prueba en sus turnos. A un negocio real no le cambia nada, quede prendida o no (revisión de seguridad del 24/12). Igual, **sacala al terminar el ensayo.** |
| `RESERVAS_DEMO_COBRA` | `1` | El Consultorio Demo cobra la seña de verdad si le conectás un Mercado Pago. Sin esto, su seña es simulada (se reserva sin link de pago). |

Opcionales, solo si hace falta:

| Variable | Para qué |
| --- | --- |
| `MP_RESERVAS_PKCE` | `0` si en la aplicación de Mercado Pago no prendiste PKCE (paso 4). Por defecto está prendido. Si la cambiás, los links de conexión que ya mandaste siguen como se pidieron; si PKCE en Mercado Pago ya no coincide con ellos, pedí links nuevos. |
| `MP_RESERVAS_AUTORIZACION` | Si Mercado Pago no abre la página para autorizar: `https://auth.mercadopago.com.ar/authorization` (por defecto, la de la doc: `https://auth.mercadopago.com/authorization`). |
| `MP_RESERVAS_WEBHOOK_SECRET_ANTERIOR` | Cuando cambiás la clave de Webhooks en Mercado Pago (*Restablecer*): poné acá la vieja unos días, para que los avisos que Mercado Pago reintenta con la vieja sigan valiendo. |
| `RESERVAS_PAGOS_PROVEEDOR` | Con qué proveedor se cobran las señas nuevas. No hace falta cargarla: sin la variable es `mercadopago`, el único que hay. Con otro nombre la API no arranca y el registro dice por qué. |
| `RESERVAS_MP_SEGUNDOS_AVISO` | Cuántos segundos de diferencia se aceptan entre la hora de un aviso y la nuestra. 300 por defecto. |
| `RESERVAS_MP_MINUTOS_TAREA` | Cada cuántos minutos se buscan pagos sin aviso y se renuevan permisos. 2 por defecto. |
| `RESERVAS_MINUTOS_RETENCION`, `RESERVAS_ANTICIPACION_MINUTOS`, `RESERVAS_DIAS_ADELANTE` | Cuánto se retiene un turno con seña (15; si ponés menos de 5, se usa 5), con cuánta anticipación se reserva (60) y hasta cuántos días adelante (30). Si la anticipación es menor que la retención, la retención de un turno cercano se acorta: nunca pasa del inicio del turno, y con menos de 5 minutos para el inicio un servicio con seña ya no se reserva. |
| `RESERVAS_MCP_LLAMADAS_POR_MINUTO`, `RESERVAS_MCP_LECTURAS_POR_MINUTO` | Límite por IP, por minuto (una IPv6 cuenta por su red /64 y, con 4 veces el número, por su /48). La primera (30) vale para lo que escribe: las tools `reservar` y `cancelar_reserva` de `/mcp` y, en su propio balde, reservar y cancelar por `/api/reservas`. La segunda (120) es para lo que solo lee: las tools `buscar_negocios`, `buscar_turnos`, `ver_servicios`, `ver_horarios` y `ver_reserva` y, en su propio balde, los GET de `/api/reservas` y ver una reserva (la pantalla `/turnos` la consulta unas 10 veces por minuto mientras espera un pago). Si los agentes de un proveedor salen todos por pocas IP y empiezan a recibir «Llegaron muchos pedidos seguidos», subilas. De 1 a 100.000. La IP la saca el propio módulo: en Render es la de `CF-Connecting-IP`, que anota Cloudflare (Render lo pone delante de todos sus servicios) y el cliente no puede escribir. `X-Forwarded-For` no sirve para esto: a la app le llega con lo primero que escribió el cliente (se vio en el ensayo del 19/12/2026, ver `ensayo-render.md`). **No cargues `FORWARDED_ALLOW_IPS`** (ni arranques uvicorn con `--forwarded-allow-ips`). |
| `RESERVAS_MAIL_TOPE_DIARIO` | Cuántos mails por día, como mucho, se mandan a personas (sumando todas). 60 por defecto, para dejar lugar a los avisos al negocio en los 100 por día del plan gratis de Resend. Además, nunca más de 5 por día a una misma dirección. De esos, un sexto (10 de 60) queda guardado para los mails que no se pueden hacer salir gratis: el código de un turno con la seña paga y la oferta de un turno que se liberó. Las confirmaciones de reservas sin seña y los mails de la lista de espera usan el resto. |
| `RESERVAS_SIN_SENA_POR_HORA`, `RESERVAS_SIN_SENA_POR_DIA` | Cuántas reservas **sin seña** toma un negocio real por hora (12) y por día (40), sumando la web y los agentes. Es un freno contra quien quiera llenarle la agenda a un negocio con reservas falsas (el teléfono no se verifica). Pasado el tope, a quien reserva se le dice que pruebe más tarde o se comunique con el negocio; los servicios con seña no cambian y el demo no tiene tope. Es un número para toda la instalación: si un negocio con muchos profesionales lo alcanza con reservas de verdad (queda en los *Logs*: «llegó al tope de reservas sin seña»), subilas. De 1 a 100.000. |

Cada vez que guardes variables, Render vuelve a publicar el servicio (elegí *Save and deploy*).

## 4. Mercado Pago Developers

Todo con la **cuenta real** de Mercado Pago que va a ser dueña de la aplicación (la doc dice que una cuenta de prueba no ve las credenciales). La aplicación no cobra nada: solo pide permiso a cada negocio para crear el link de pago en **su** cuenta.

1. **Crear la aplicación.** *(Ya creada el 18/12.)* Entrá a [Integraciones](https://www.mercadopago.com.ar/developers/panel/app) (antes se llamaba «Tus integraciones») y tocá *Crear aplicación*. Solución: *Checkout Pro*. API: *API de Preferences* (no Orders). Nombre: por ejemplo «Aparecé reservas». Puede que te pida volver a validar tu identidad. **No aparece ninguna opción *Marketplace*, y no hace falta:** el cobro para cada negocio va igual por OAuth (paso 5), con el permiso que da cada dueño. Al crearla, Mercado Pago avisa que la API de Preferences «será descontinuada pronto», sin fecha: seguimos con Preferences hasta el 31/1 y pasar a Orders queda para otro PR (decisiones.md, día 6).
2. **Credenciales de producción.** En el menú de la aplicación: *Credenciales de producción* (o *Credenciales > Producción*) y *Activar credenciales*. Te pide *Industria* y sitio web: el sitio es `https://aparece.com.ar` (o la web de Aparecé que tengas publicada). Copiá **Client ID** (el número de la aplicación) y **Client Secret** a `MP_RESERVAS_CLIENT_ID` y `MP_RESERVAS_CLIENT_SECRET` en Render. El *Access Token* y la *Public Key* de esa pantalla **no se usan**: no los cargues en ningún lado.
   En esa misma pantalla está el *Access Token* de producción: **no lo cargues**, pero copiá los números del final, después del último guion. Son el *User ID* de la cuenta, para `MP_RESERVAS_CUENTAS_DE_APARECE` (paso 3).
3. **Configuración avanzada.** *Editar aplicación*, *Configuración avanzada*:
   - *URLs de redireccionamiento*: `https://aparece-reservas-api.onrender.com/api/reservas/mp/oauth/vuelta`, idéntica a `MP_RESERVAS_REDIRECT_URI`.
   - *Usar el flujo de código de autorización con PKCE*: prendido. (Si no lo prendés, poné `MP_RESERVAS_PKCE=0` en Render.)
   - *Permisos*: lectura, acceso offline y escritura, los tres. Sin «acceso offline» el permiso de un negocio no se puede renovar: si Mercado Pago no da con qué renovarlo, la conexión falla («No se pudo conectar»); si conecta igual, la página le avisa al dueño que en unos meses va a tener que volver a conectar.
4. **Webhooks.** En el menú de la aplicación: *Webhooks > Configurar notificaciones*, pestaña *Modo productivo*:
   - URL: `https://aparece-reservas-api.onrender.com/api/reservas/mp/avisos`.
   - Eventos: *Pagos*. Si aparece *Vinculación de aplicaciones*, también.
   - *Guardar configuración*. Ahí aparece la **clave secreta**: copiala a `MP_RESERVAS_WEBHOOK_SECRET` en Render.
   - Si ofrece una *URL de modo pruebas*, poné la misma.
5. **Probá la dirección de avisos** (opcional): en la misma pantalla, *Simular*, URL de producción, evento *Pagos*, cualquier número como *Data ID*, *Enviar prueba*. Si responde 200, la dirección y la clave andan; ese aviso no confirma nada, porque Aparecé le pregunta el pago a Mercado Pago y no existe. Si responde 503, falta `MP_RESERVAS_WEBHOOK_SECRET` en Render (o Render todavía está publicando). Si responde 401, la clave no coincide, o el simulador no firma con ella: la doc no aclara si lo hace, así que la prueba que vale es la del paso 9.

Cada link de pago le dice a Mercado Pago adónde mandar su aviso; el panel de Webhooks hace falta igual, porque la clave secreta sale de ahí.

## 5. Conectar el Mercado Pago de un negocio

Lo hace el dueño del negocio, con **su** cuenta. Vos le mandás un link:

1. Abrí `https://aparece-reservas-api.onrender.com/docs`. Es una página de la API para usarla desde el navegador.
2. Buscá **POST `/api/reservas/admin/negocios/{negocio_id}/mercadopago/conexion`**, tocá *Try it out*, escribí el `negocio_id` (para el demo: `consultorio-demo`) y en `X-Clave` tu `ADMIN_CLAVE`. *Execute*.
3. En la respuesta está `link`. Mandáselo al dueño del negocio. **Vence en 60 minutos y sirve una sola vez**; si pedís otro, el anterior deja de servir.
4. El dueño lo abre, entra a su Mercado Pago y acepta. Vuelve a una página que dice «Mercado Pago conectado».
5. Para comprobarlo: **GET `/api/reservas/admin/negocios/{negocio_id}/mercadopago`** con la misma clave. Tiene que decir `"toma_senas": true` y `"aviso": "Toma señas con su Mercado Pago."`. Si dice que falta una variable, cargala en Render. Si dice otra cosa, `aviso` explica qué pasa (ver «Si algo falla»). En el demo sin `RESERVAS_DEMO_COBRA=1` dice que la seña es simulada: está bien.

Para desconectar un negocio: **DELETE** en la misma dirección (borra su permiso de nuestro lado; en Mercado Pago lo quita el dueño desde su cuenta). Si en ese momento hay señas con el link de pago todavía abierto, el `aviso` de la respuesta dice cuántas y hasta qué hora: un pago en esos links entra en la cuenta del negocio y no se ve mientras siga desconectado. Los avisos para los negocios (pagos para devolver, señas devueltas, permiso que hay que volver a conectar, permiso vencido) se ven en **GET `/api/reservas/admin/avisos`**. Desde el día 4 también le llegan por mail al negocio (al email que tenga cargado; los del demo, a `RESERVAS_DEMO_EMAIL`), junto con un mail por cada turno confirmado o cancelado. Si los mails no andan, el panel es la única forma de enterarse.

**Cancelar un turno a pedido del negocio** (por ejemplo, alguien que reservó por Claude sin dejar email y llamó para cancelar): en `/docs`, **POST `/api/reservas/admin/reservas/{reserva_id}/cancelacion`** con el número de reserva y tu `ADMIN_CLAVE`. No pide el código. Si el turno estaba confirmado, le avisa por mail al negocio y a la persona (si dejó email); una reserva que esperaba la seña se cancela sin mails, como cuando vence.

**Cargar el email de un negocio real** (para que le lleguen los avisos): se carga en el alta y se cambia en la misma pantalla (`/admin/reservas/alta/`, sección 13).

Si preferís la terminal, el paso 2 es:

```bash
curl -X POST -H "X-Clave: TU_ADMIN_CLAVE" https://aparece-reservas-api.onrender.com/api/reservas/admin/negocios/consultorio-demo/mercadopago/conexion
```

## 6. El conector en Claude

1. En Claude (web o escritorio): *Customize > Connectors* ([claude.ai/customize/connectors](https://claude.ai/customize/connectors)), *Add > Add custom connector*. En Team o Enterprise lo agrega un Owner en *Organization settings > Connectors*.
2. URL: `https://aparece-reservas-api.onrender.com/mcp` (sin barra al final). Nombre: «Aparecé reservas». Autenticación: *No sign-in* (o lo que Claude detecte). *Add*. El conector queda agregado pero *Not connected*: tocá *Connect* y pasa a *Connected*, con las ocho tools listadas en *Tool permissions*. En el plan Free se puede agregar un solo conector propio.
3. En un chat: *+ > Connectors*, prendé «Aparecé reservas» y pedí, por ejemplo: «Quiero un turno de consulta en el Consultorio Demo para el jueves a la mañana». La primera vez que use cada tool, Claude pregunta: *Allow once* o *Always allow*.

Cualquiera que tenga la dirección `/mcp` puede ver horarios y reservar: es lo esperado para un agente de reservas. El panel (`/admin`) queda aparte, con `ADMIN_CLAVE`.

## 7. Mails con Resend

Los mails (turno confirmado y cancelado, a la persona y al negocio, y los avisos de plata y Mercado Pago al negocio) salen por Resend, un servicio para mandar mails desde una aplicación. El plan gratis alcanza para probar y para los primeros negocios: 100 mails por día y 3.000 por mes, sin vencimiento.

1. **Cuenta.** *(Ya creada el 18/12.)* Entrá a [resend.com](https://resend.com) y creá una cuenta con el mail de Aparecé. **La región se elige a mano: *North Virginia* (us-east-1)**, la misma de la API y de la base. Prendé la verificación en dos pasos en la configuración de tu cuenta (en Resend queda una copia de cada mail, con el link para cancelar el turno) y **guardá el código de recuperación** que te da al prenderla, en dos lugares distintos: sin él, si perdés el celular, no entrás más.
2. **Para probar enseguida (sin dominio):** no hace falta nada más. Sin dominio propio se usa el remitente de prueba `Aparecé Reservas <onboarding@resend.dev>`, y Resend entrega esos mails **solo a la casilla de la cuenta** (el mail con el que la creaste). Poné ese mismo mail en `RESERVAS_DEMO_EMAIL`: con este remitente, Aparecé manda solo a esa dirección (a las demás no lo intenta; en el panel quedan `sin_destino`).
3. **Para mandarle a cualquiera (negocios de verdad):** *Domains > Add Domain*. Conviene un subdominio, por ejemplo `avisos.aparece.com.ar`: si algún mail cae en spam, no afecta a los mails de `aparece.com.ar`. Resend te muestra unos registros en *Records* (TXT y MX; el SPF puede venir como CNAME): cargá exactamente lo que diga *Records*, con el tipo que diga, donde manejás el DNS de `aparece.com.ar`, y tocá *Verify* (puede tardar desde minutos hasta unas horas).
4. **Apagá el seguimiento de clics:** en el dominio, *Configuration*, apagá *Click tracking* (y *Open tracking*). Con el seguimiento prendido, Resend cambia cada link del mail por uno suyo, y el código para ver y cancelar el turno pasaría por sus servidores. En un dominio propio viene apagado; igual, con el primer mail que salga de ese dominio mirá adónde apunta el botón «Ver o cancelar el turno»: tiene que empezar con la dirección de la web, no con `resend-clicks.com`. **Con el remitente de prueba no se puede apagar:** el dominio `resend.dev` es de Resend y sus mails salen con los links cambiados (se vio en el ensayo del 19/12/2026). Por eso el remitente de prueba es solo para el demo.
5. **La clave:** *API Keys > Create API Key*. Nombre: `aparece-reservas`. Permiso: *Sending access* (solo mandar). Si ya verificaste el dominio, elegilo en *Domain* para que la clave sirva solo para ese. Copiala (se ve una sola vez) a `RESERVAS_MAIL_CLAVE` en Render.
6. **En Render** (paso 3): `RESERVAS_MAIL_PROVEEDOR=resend`, `RESERVAS_MAIL_CLAVE`, `RESERVAS_MAIL_REMITENTE` (el de prueba, o `Aparecé Reservas <reservas@avisos.aparece.com.ar>` con tu dominio) y `RESERVAS_DEMO_EMAIL`. *Save and deploy*.
7. **Comprobalo:** en `/docs`, **GET `/api/reservas/admin/envios`** con tu `ADMIN_CLAVE`. Tiene que decir `"aviso": "Los mails salen."`. Si dice «falta configurar …», nombra la variable; si dice «sin link», falta `RESERVAS_WEB_URL` (paso 8). Ahí también ves cada mail que salió (o no) y por qué.

## 8. La web del puente (Static Site en Render)

Es una copia de la web armada desde la rama `puente`, para usar `/reservar` y `/turnos` con la API del puente. La web de `main` (`aparece-web`) no se toca.

1. En Render tocá *New > Static Site* (no *Blueprint*).
2. Elegí el repositorio `aparece` y completá:

| Campo | Valor |
| --- | --- |
| Name | `aparece-reservas-web` (nunca `aparece-web`) |
| Branch | `puente` |
| Root Directory | `web` |
| Build Command | `npm ci && npm run build` |
| Publish Directory | `out` |

3. En *Environment*: `NEXT_PUBLIC_RESERVAS_API_URL` = `https://aparece-reservas-api.onrender.com` (la dirección de la API del paso 2, sin barra al final). Se lee al armar la web: si la cambiás, Render la tiene que volver a armar (*Save, rebuild and deploy*). No hace falta `NEXT_PUBLIC_API_URL`: de esta copia solo se usan `/reservar` y `/turnos`.

   **`RESERVAS_WEB_URL`: todavía no.** En la web es la dirección que va adentro de los QR y de los links de la página para compartir (`/reservar/compartir/?n=…`), y la misma que en la API. Un QR impreso no se puede cambiar, así que se carga recién con el dominio propio (paso 17). Mientras no esté, o si es una dirección de `onrender.com`, la página para compartir usa su propia dirección y dice arriba, bien grande, «Este QR apunta a una dirección de prueba. No lo imprimas para un negocio real.» (en el demo, una línea chica). Para el video y las charlas alcanza así.
4. Crealo (el primer deploy tarda cerca de un minuto). Después:
   - *Headers* (en el menú de la izquierda, bajo *Manage*; no está en *Settings*): agregá *Request Path* `/*`, *Header Name* `X-Robots-Tag`, *Header Value* `noindex` (lo que se ve en gris en los campos, `/static/*` y `Cache-Control`, es solo un ejemplo). Esta copia tiene también la portada y el resto de la web: así los buscadores no la muestran ni compite con `aparece.com.ar`. (Además, `/reservar` y `/turnos` ya dicen `noindex` adentro.)
   - En *Headers*, dos más (revisión de seguridad del 24/12; todavía no están cargados): `/*` · `X-Frame-Options` · `DENY`, para que nadie pueda mostrar la agenda o el alta adentro de otra página y hacerte tocar un botón sin que lo veas; y `/*` · `X-Content-Type-Options` · `nosniff`. Ninguna pantalla del puente se muestra adentro de otra, así que no cambia nada de lo que ves.
   - *Settings > Auto-Deploy*: *On Commit*, como la API.
5. Copiá la dirección que te dio Render: está arriba, debajo del nombre del sitio. Si no es `aparece-reservas-web.onrender.com`, usá la tuya en lo que sigue.
6. En el servicio **`aparece-reservas-api`** (paso 3): `RESERVAS_WEB_URL` y `CORS_ORIGINS` con esa dirección, `https://` y sin barra al final. *Save and deploy*.
7. Abrí `https://aparece-reservas-web.onrender.com/reservar/?n=consultorio-demo` en el celular. Si la API estaba dormida, la primera carga puede tardar cerca de un minuto. Para otro negocio, cambiá `consultorio-demo` por su id.

Un Static Site no se duerme y es gratis. Cada merge a `puente` lo vuelve a armar solo.

## 9. Probar el cobro

### Desde el celular, sin Mercado Pago (para empezar)

Con los pasos 7 y 8 hechos y sin `RESERVAS_DEMO_COBRA`, el Consultorio Demo no cobra:

1. Abrí `https://aparece-reservas-web.onrender.com/reservar/?n=consultorio-demo` en el celular. Arriba dice que es un negocio de demostración.
2. Elegí *Limpieza* (sin seña), un día y un horario, y completá nombre, teléfono y **el mismo mail que pusiste en `RESERVAS_DEMO_EMAIL`**. *Reservar*: la pantalla dice «Reserva de prueba registrada» (en el demo nunca dice «Turno confirmado»: no hay turno real).
3. En un minuto te llegan dos mails «[Prueba]…»: el del negocio y el tuyo, con el botón «Ver o cancelar el turno».
4. Abrí ese botón desde el celular: muestra el turno. *Cancelar el turno* > *Sí, cancelar*: dice «Turno cancelado» y te llegan dos mails más.
5. Si algo no llegó, **GET `/api/reservas/admin/envios`** (paso 7) dice qué pasó con cada mail.

Con *Consulta* (seña de $5.000) la reserva queda retenida sin link de pago: la seña del demo es simulada. Para probar el pago, seguí abajo.

### Con cuentas de prueba de Mercado Pago (sin plata real)

La doc de Mercado Pago no garantiza que el recorrido de marketplace ande entero con cuentas de prueba: hay que probarlo. **En el ensayo del 20/12/2026 no anduvo:** la conexión de la cuenta Vendedor y el link de pago salieron bien, pero el checkout de prueba (`sandbox.mercadopago.com.ar`) no dejó pagar, ni entrando con la cuenta Comprador («Seguimos resolviendo el problema») ni con tarjeta sin cuenta («Una de las partes con la que intentás hacer el pago es de prueba»). Si te pasa lo mismo, no insistas: seguí con el pago real chico, más abajo. Y los pagos de prueba **no mandan aviso**: la reserva se confirma con la búsqueda de pagos que corre cada 2 minutos.

1. En la aplicación, *Cuentas de prueba > Crear cuenta de prueba*: una **Vendedor** y una **Comprador**, las dos de Argentina. Anotá usuario, contraseña y el código de verificación de cada una (lo pide al entrar).
2. En Render, `MP_RESERVAS_TOKENS_DE_PRUEBA=1` y `RESERVAS_DEMO_COBRA=1`.
3. Pedí el link de conexión del demo (paso 5) y abrilo en una **ventana de incógnito**, entrando con la cuenta **Vendedor** de prueba. Aceptá.
4. En Claude (paso 6), reservá una *Consulta* del Consultorio Demo (seña de $5.000). Claude te da el link de pago y te dice hasta qué hora está retenido el turno. (O reservala desde la web del paso 8: el botón «Pagar la seña» abre el mismo link.)
5. Abrí el link en **otra ventana de incógnito**, entrá con la cuenta **Comprador** de prueba y pagá con una tarjeta de prueba de la doc de Mercado Pago, con titular `APRO` y DNI `12345678`. A los 2 minutos como mucho, pedile a Claude que te muestre la reserva: tiene que decir `confirmada` y que la seña está paga. Si reservaste desde la web, la pantalla del turno pasa sola de «Esperando el pago» a «Reserva de prueba registrada» (en un negocio real diría «Turno confirmado»), con la seña paga, y te llega el mail con el código.

### Con un pago real chico (si las cuentas de prueba no andan)

1. Sacá `MP_RESERVAS_TOKENS_DE_PRUEBA` en Render (dejá `RESERVAS_DEMO_COBRA=1`).
2. Bajá la seña del demo. En Neon, *SQL Editor*, en el proyecto `aparece-reservas`, sobre la base `neondb`:
   ```sql
   UPDATE res_servicios SET sena = 500 WHERE id = 'demo-consulta';
   ```
   (Mercado Pago puede tener un monto mínimo: si rechaza el pago, subilo un poco.)
3. Desconectá cualquier conexión anterior de prueba (DELETE del paso 5), cuando no haya señas en curso (un link ya entregado sigue cobrando en la cuenta anterior unos minutos, esté paga o no la seña; si queda alguno abierto, la respuesta del DELETE lo dice). En el demo esa respuesta dice `"conectado": false` y `"toma_senas": true`: sin cuenta conectada, su seña vuelve a ser simulada. Después conectá el demo (paso 5) con **una cuenta real que no sea la de Aparecé, ni la dueña de la aplicación, ni la de quien va a pagar**: la de una persona de confianza, que abre el link con vos al lado (vence en 60 minutos y sirve una vez). Si la abrís con una cuenta de `MP_RESERVAS_CUENTAS_DE_APARECE`, la página dice «Esa cuenta no se puede conectar». Si todavía hay señas en curso (links que pueden cobrar, hasta 30 minutos después de que vence la retención), otra cuenta no se conecta: la página de vuelta dice «No se cambió la cuenta de Mercado Pago» y desde qué hora se puede.
4. Reservá desde Claude y pagá con **otra** cuenta o tarjeta (Mercado Pago no deja pagarse a uno mismo). Dale a Claude el mail de `RESERVAS_DEMO_EMAIL` aunque diga que no hace falta: en el demo no lo pide, y sin ese mail no te llega la confirmación ni el código para ver y cancelar. El link de `/turnos` no lo da Claude: llega en ese mail, con la reserva ya confirmada. El aviso de Mercado Pago tendría que confirmar la reserva en segundos; si no, la búsqueda la confirma en 2 minutos. En el log de Render (*Logs*) fijate si dice «aviso de Mercado Pago con firma inválida»: si aparece, avisá (ver «Si algo falla»).
   Si reservaste desde la web, al pagar Mercado Pago vuelve solo a la pantalla del turno (con tarjeta de crédito; con otros medios, tocá «Volver al sitio»). Esa pantalla nunca confirma por lo que diga la dirección: espera a que la API diga «confirmada».
5. Devolvé la plata desde la cuenta que cobró (en Mercado Pago, *Actividad* > la venta > *Devolver dinero*). Aparecé no devuelve nada solo. Mercado Pago le cobra una comisión a quien vende (en el ensayo, $21,51 de una seña de $500, con la plata liberada a los 18 días) y la devuelve entera si se devuelve todo el pago. Al terminar, volvé a poner la seña en `5000` y desconectá esa cuenta.

### Desde la compu, con el script de prueba (opcional)

Si tenés el repositorio en la compu, con Python 3.13 y las dependencias de `api/` instaladas, un script hace la reserva por vos y espera el pago:

```bash
cd api
```

```bash
python scripts/prueba_reserva.py --url https://aparece-reservas-api.onrender.com --web https://aparece-reservas-web.onrender.com --email TU_MAIL
```

Reserva el primer horario libre del primer servicio con seña del demo (`--negocio` para otro), imprime el número de reserva, el link para ver y cancelar y el link de Mercado Pago, y espera hasta 15 minutos (`--minutos`) a que pagues desde el celular. Termina con «OK: el pago se verificó con Mercado Pago y el turno quedó confirmado.» cuando la API confirma el turno, después de verificar el pago con Mercado Pago: por su aviso o por la búsqueda de pagos cada 2 minutos. **Nunca confirma nada por su cuenta.** El OK no dice cuál de los dos fue: para saber si el aviso anduvo, mirá en el log de Render (*Logs*) que no diga «aviso de Mercado Pago con firma inválida», como en el paso 4 de arriba. `python scripts/prueba_reserva.py --local` hace el recorrido entero en la compu, con Mercado Pago y el mail simulados, sin tocar Render.

## 10. Compartir el link y ver de dónde vienen las reservas (día 6)

1. **La página para compartir:** `https://aparece-reservas-web.onrender.com/reservar/compartir/?n=consultorio-demo` (para otro negocio, su id). Tiene el link para la bio de Instagram, el mensaje para WhatsApp, el link común, el QR (PNG y SVG), el cartel para imprimir (A5 o A6) y la imagen para historia. Cada link lleva su `via` (`instagram`, `whatsapp_link`, `link`, `qr`), que sirve solo para contar de dónde llega la gente.
2. **Antes de imprimir un QR para un negocio real:** pasá a `reservas.aparece.com.ar` (paso 17). Si la página dice arriba «Este QR apunta a una dirección de prueba», no lo imprimas.
3. **Los números:** en `/docs`, **GET `/api/reservas/admin/metricas`** con tu `ADMIN_CLAVE` (botón *Authorize* o el campo `X-Clave`). Sin nada más, los últimos 30 días de los negocios reales. Para ver el demo: `incluir_demo` = `1` (sale aparte, con `de_prueba: true`). Para una planilla: `formato` = `csv`. Qué es cada número: contrato-mcp.md, «Métricas».
4. **Marcar si la persona vino o faltó** (cuando ya terminó el turno): **POST `/api/reservas/admin/reservas/{reserva_id}/asistencia`** con `{"estado": "asistio"}` o `{"estado": "ausente"}`.
5. **Un negocio real que prueba antes de pagar** (el de un amigo): para que sus números no se mezclen con los reales, en Neon, *SQL Editor*, sobre la base `neondb`: `UPDATE res_negocios SET prueba = true WHERE id = 'el-id-del-negocio';`.

Las columnas y la tabla nuevas del día 6 se agregan solas al arrancar la API: no hay que tocar nada en Neon.

## 11. La agenda del negocio (día 7)

1. **La del demo:** `https://aparece-reservas-web.onrender.com/reservar/agenda/?n=consultorio-demo` (o `estetica-demo`). Se abre sin clave y muestra los turnos de hoy y mañana (hora de Argentina) con el servicio, el profesional, el estado, la seña, de dónde vino (por Claude, por el QR…) y solo la inicial del nombre. Arriba dice cuántos turnos hay hoy; los números del día van al final. Se actualiza sola cada 15 segundos: dejala abierta y reservá desde el celular. *Recordar por WhatsApp* abre un mensaje de ejemplo, sin número.
2. **La de un negocio real: con el link privado del negocio.** Cada negocio tiene un link que es la llave de su agenda, y de ninguna otra. Se lo sacás vos y se lo pasás al dueño, que lo guarda en el celu y entra sin escribir nada:
   1. En `/docs`, **POST `/api/reservas/admin/negocios/{negocio_id}/agenda/link`** con el id del negocio y tu `ADMIN_CLAVE`. *Execute*.
   2. En la respuesta está `link` (`…/reservar/agenda/?n=el-negocio#k=…`). **Sale una sola vez:** no queda guardado en ningún lado, ni se puede volver a pedir el mismo. Copialo y pasáselo solo al dueño, por un canal privado. Viene entero si `RESERVAS_WEB_URL` está cargada (paso 8); si no, empieza en `/reservar/…` y hay que ponerle adelante la dirección de la web.
   3. El dueño lo abre: ve los turnos de hoy y mañana de **su** negocio, marca quién vino o faltó (y lo deshace dentro de las 24 horas), ve su tasa de faltas, le recuerda el turno a cada persona desde su WhatsApp, ve el teléfono de un turno con *Ver teléfono* (el teléfono no va en los mails), cancela y baja el CSV. No abre `/admin`, las métricas ni la agenda de otro negocio. La página le avisa que el link es la llave: que no lo comparta ni deje la agenda abierta en una pantalla que vean los clientes.
   4. **Si el link se filtra o el dueño lo pierde:** el mismo POST saca uno nuevo y el anterior deja de andar en el próximo pedido. **DELETE** en la misma dirección lo borra sin sacar otro. **GET** dice si el negocio tiene link y desde cuándo (nunca el link).

   **`ADMIN_CLAVE` no se le da nunca a un negocio:** abre todo `/admin` (todos los negocios, los links de Mercado Pago, los cobros). La agenda de un negocio real también abre con esa clave, para que la mire alguien de Aparecé: la página la pide si se entra sin el link, la guarda solo en esa pestaña (al cerrarla, se borra) y *Salir* la borra antes.
3. **Con el link o con la clave** (en el demo, con la clave, desde «Entrar con la clave del equipo de Aparecé»): *Vino* y *Faltó* aparecen cuando el turno ya terminó; *Cancelar*, mientras no empezó (si el turno estaba confirmado, avisa por mail como el panel, si la persona dejó el suyo y los mails andan). *Bajar para Excel* y *Bajar para Google Sheets* bajan los turnos de hoy y mañana, sin datos de las personas.
4. No hay que configurar nada: es una página más de la web del paso 8. Si dice «No hay respuesta de la API», la API está despertando: esperá un minuto.

## 12. Chequear que quedó bien publicado

Un script que **solo lee** (nunca reserva, cobra ni manda mails) y no necesita ninguna clave. Con el repositorio en la compu y el entorno de la API activado (ver el README), desde `api`:

```bash
python scripts/chequeo_render.py --url https://aparece-reservas-api.onrender.com --web https://aparece-reservas-web.onrender.com
```

Cada línea empieza con ✔ (bien), ✘ (mal, con qué mirar) o · (dato). Mira `/api/reservas/salud` (la base, el commit publicado, `RESERVAS_SOLO_DEMO`, los mails, Mercado Pago, si el demo cobra y si la búsqueda de pagos corre), que `/mcp` responda con las tools de este código, que los dos demos aparezcan buscando «demo», que el buscador (`/api/reservas/buscar`) compare al menos dos consultorios de demostración con su `por_que`, la agenda del demo sin clave y sin datos de las personas, que `ver_servicios` y `ver_negocio` del demo traigan la política de cancelación, que el panel no abra sin clave y, con `--web`, que carguen `/reservar`, `/turnos`, `/reservar/compartir` y `/reservar/agenda`, que la API le deje llamar a la web (CORS), que las dos tengan la misma dirección pública y, con el dominio propio, que la dirección nueva de la API responda. Si la API dormía, el primer pedido tarda un minuto. Si dice que la búsqueda de pagos no corrió, probalo de nuevo en 3 minutos.

Al final muestra la **lista de habilitación**: lo que tiene que estar en ✔ antes de poner `RESERVAS_SOLO_DEMO=0`. La última línea es «Se puede habilitar: sí» o «no, faltan: …». Dos cosas no se pueden leer desde el código y salen con `?`, «a confirmar». Cuando las hayas mirado vos, sumalas al comando:

```bash
python scripts/chequeo_render.py --url https://aparece-reservas-api.onrender.com --web https://aparece-reservas-web.onrender.com --plan-pago --respaldo-restaurado
```

- `--plan-pago`: miraste en Render que la API no está en el plan gratis.
- `--respaldo-restaurado`: restauraste un respaldo en una base aparte y tenía las reservas (sección 14).

El punto «política de cancelación antes de pagar» se mira de dos lados. La API dice si la base está lista (las columnas de lo aceptado en `res_reservas`, la tabla `res_politicas`) y si algún negocio real activo que pide seña no cargó la suya (se carga en el alta, «Ficha y política»; los de demostración y los de prueba no cuentan). El script mira desde afuera que la política salga por REST, que las tools la declaren (`politica` en `ver_servicios` y `politica_version` en `reservar`) y que `/reservar` publicada sea la que la muestra antes del botón de pagar: por eso, sin `--web` ese punto queda con `?`, «a confirmar».

Corrélo en la computadora donde hacés los respaldos: el último lo lee de ahí. Mientras `RESERVAS_SOLO_DEMO` siga en `1`, lo que falta de la lista no hace fallar el chequeo, salvo dos cosas: que haya un negocio real activo y la dirección pública no sea de `aparece.com.ar` (paso 17), y que el demo cobre señas de verdad. **Si sale «EL DEMO COBRA SEÑAS DE VERDAD»**, sacá `RESERVAS_DEMO_COBRA` en Render o desconectá el Mercado Pago del demo (paso 5): cualquiera que llegue desde un video paga plata real.

La lista también está en `/api/reservas/salud`, sin ningún valor secreto. Es para mirar: no habilita ni bloquea nada.

## 13. Dar de alta un negocio

La pantalla es `https://aparece-reservas-web.onrender.com/admin/reservas/alta/` y pide tu `ADMIN_CLAVE`. Cómo hacerlo con el dueño al lado, paso por paso: [`alta-negocio.md`](alta-negocio.md). Las columnas y la tabla nuevas se agregan solas al arrancar la API: no hay que tocar nada en Neon.

## 14. Respaldo de la base

Un script baja una copia entera de la base a un archivo de tu computadora. **Solo lee**, y nunca muestra la cadena de conexión. **Corrélo antes de la beta del 14/1**, y después una vez por semana.

La copia tiene nombres, teléfonos y mails de personas. Queda en `api/respaldos/`, que no va a git. No la mandes ni la subas a ningún lado, y borrá las viejas.

**La primera vez, en Windows:** instalá PostgreSQL **16** desde [postgresql.org/download/windows](https://www.postgresql.org/download/windows/). En el instalador alcanza con dejar marcado *Command Line Tools*. Que sea la 16, la misma versión que la base de Neon: con una más vieja no se puede hacer la copia, y con una más nueva la restauración puede cortarse.

**Cada respaldo:**

1. En Neon, proyecto `aparece-reservas`, *Connect*: copiá la *connection string* de `neondb`, con *Connection pooling* apagado.
2. En PowerShell, desde la carpeta `api` y con el entorno activado:

   ```powershell
   $env:RESERVAS_PG_BIN = "C:\Program Files\PostgreSQL\16\bin"
   ```

   ```powershell
   $env:RESERVAS_RESPALDO_URL = Read-Host "Pegá la cadena de conexión"
   ```

   ```powershell
   python scripts/respaldo.py
   ```

   Con `Read-Host` la cadena no queda en el historial de PowerShell. Vale solo para esa ventana: cerrala al terminar.
3. Tiene que decir «✔ Respaldo listo» y el archivo, `respaldos/reservas-AAAA-MM-DD-HHMM.dump`. Si algo falla, lo dice y no deja un archivo a medias.

En Linux o Mac es igual, con `read -rs RESERVAS_RESPALDO_URL && export RESERVAS_RESPALDO_URL` y sin `RESERVAS_PG_BIN` si `pg_dump` ya está instalado.

**Restaurarlo en una base aparte** (una vez antes de la beta, para saber que sirve). Nunca sobre `neondb`:

1. En Neon, en el mismo proyecto, *Databases* → *New database*, con el nombre `prueba_respaldo`. Vacía.
2. *Connect*, elegí la base **`prueba_respaldo`** y copiá su cadena, sin *Connection pooling*. **Mirá que termine en `/prueba_respaldo`** antes de seguir.
3. En PowerShell, desde `api`, con el nombre de tu archivo:

   ```powershell
   $env:RESERVAS_PRUEBA_URL = Read-Host "Pegá la cadena de prueba_respaldo"
   ```

   ```powershell
   & "C:\Program Files\PostgreSQL\16\bin\pg_restore.exe" --no-owner --no-privileges --exit-on-error --dbname $env:RESERVAS_PRUEBA_URL respaldos\reservas-AAAA-MM-DD-HHMM.dump
   ```

4. En Neon, *SQL Editor*, corré esto en `neondb` y en `prueba_respaldo`:

   ```sql
   SELECT count(*) AS reservas, max(creado) AS ultima FROM res_reservas;
   ```

   Tiene que dar lo mismo, salvo las reservas que entraron después del respaldo.
5. Borrá la base `prueba_respaldo` (tiene los mismos datos personales) y cerrá la ventana de PowerShell. Desde ahí podés sumar `--respaldo-restaurado` al chequeo.

## 15. Que avise si se cae

Un monitor externo entra a `/api/reservas/salud` cada 5 minutos y te manda un mail si no responde. Con [UptimeRobot](https://uptimerobot.com) alcanza el plan gratis (control cada 5 minutos y aviso por mail; sus [términos](https://uptimerobot.com/terms) lo permiten para uso comercial, leído el 22/12/2026).

**Hacelo cuando la API esté en el plan pago de Render.** Un control cada 5 minutos no la deja dormir: en el plan gratis se gasta casi solo las 750 horas del mes, que son de toda la cuenta. También deja la base de Neon despierta todo el día: mirá en Neon cuántas horas incluye tu plan.

1. Creá la cuenta con el mail donde querés los avisos y confirmalo.
2. *New monitor*, tipo **Keyword**. No el HTTP común: `/salud` responde bien aunque la base esté caída, y hay que mirar lo que dice.
3. URL: `https://aparece-reservas-api.onrender.com/api/reservas/salud`
4. Palabra: `"base_responde":true` (con las comillas y sin espacios). Que avise cuando **no** esté.
5. Intervalo: 5 minutos. Dejá marcado tu mail.
6. Para probarlo, poné un minuto una palabra que no exista: tiene que llegar el mail. Volvé a poner la buena.

## 16. El resumen semanal del dueño

Los lunes desde las 9 (hora de Argentina), un mail a cada dueño con la semana anterior, de lunes a domingo: reservas por origen (IA, su link, QR, Google), cuántas entraron fuera del horario del mostrador, señas cobradas, cuántos recordatorios abrió en WhatsApp y, si marcó al menos 10 turnos, su tasa de faltas. Sin nombres ni teléfonos. Si la semana no tuvo nada, no sale.

**Está apagado.** Para prenderlo:

1. Mirá que los mails anden (paso 7) y que `RESERVAS_WEB_URL` esté cargada: sin ella no hay link para darse de baja y el resumen no sale.
2. En Render, *Environment*: `RESERVAS_RESUMEN_SEMANAL` = `1`. *Save and deploy*.
3. Con `RESERVAS_SOLO_DEMO` en `1`, solo sale el de los demos, a `RESERVAS_DEMO_EMAIL` y con «[Prueba]» en el asunto. A un negocio real no le llega nada hasta que pongas ese interruptor en `0`.
4. El lunes, en `GET /api/reservas/admin/envios`, los de tipo `resumen_semanal` dicen si salieron: `enviado`; `sin_destino` (no le toca recibir mails); `sin_efecto` (semana vacía o se dio de baja).

Para apagarlo, borrá la variable. El dueño se da de baja solo, desde el link del mail, y ahí mismo puede volver.

**Cómo se dispara.** Lo hace la misma tarea que ya busca pagos cada 2 minutos adentro de la API: no hay nada que crear y no cuesta nada aparte. Se comparó con:

| Opción | Costo | Por qué no |
| --- | --- | --- |
| Cron job de Render | Desde USD 1 por mes ([doc de Render](https://render.com/docs/cronjobs), leída el 22/12/2026) | Otro servicio para mantener, con las mismas variables cargadas otra vez |
| Un monitor externo que llama a una ruta protegida | Gratis | Otra ruta y otra clave para cuidar, por algo que la API ya puede hacer sola |

No sale dos veces la misma semana, aunque la API se reinicie o corran dos copias: lo impide un `UNIQUE` en la base.

**El límite:** la API tiene que estar despierta en algún momento del lunes entre las 9 y las 24. En el plan gratis se duerme; si nadie la usa en todo ese rato, esa semana no hay resumen. En el plan pago no pasa.

## 17. Pasar a aparece.com.ar

Para que el dueño vea `reservas.aparece.com.ar` y no una dirección de `onrender.com`: en su link, en el QR, en la agenda, en los mails y al volver de pagar. Se hace una vez, **antes de imprimir el primer QR**. Mientras no lo hagas, todo sigue como hoy.

| | Hoy | Después |
| --- | --- | --- |
| La web | `aparece-reservas-web.onrender.com` | `reservas.aparece.com.ar` |
| La API | `aparece-reservas-api.onrender.com` | `api.reservas.aparece.com.ar` |

**Es una sola variable, `RESERVAS_WEB_URL`, con el mismo valor en los dos servicios.** De ahí salen los links, los QR, la vuelta de un pago, los avisos de Mercado Pago y lo que la API deja entrar. La dirección de la API es siempre la de la web con `api.` adelante: no la elijas distinta.

**Los links viejos no se rompen.** Las direcciones de `onrender.com` siguen andando, y lo que se abra ahí pasa solo a la misma página de la nueva. Por eso los servicios de Render **no se renombran ni se borran**, y sus variables viejas se quedan como están.

Respetá el orden: si cambiás la variable (paso F) antes de que la API tenga su dominio (paso C), los avisos de pago van a una dirección que no existe. En ningún paso hace falta copiar una clave. Hacelo en un momento en que **ningún dueño esté conectando su Mercado Pago**: un link de conexión pedido antes del paso F no sirve después. Si quedó uno sin usar, pedí otro (paso 5).

### A. Agregar los dos dominios en Render

1. En `aparece-reservas-web`: *Settings > Custom Domains > Add Custom Domain*, `reservas.aparece.com.ar`, *Save*.
2. En `aparece-reservas-api`: lo mismo, con `api.reservas.aparece.com.ar`.

**Qué tenés que ver:** cada dominio en la lista, avisando que falta el DNS. Al lado, Render dice qué registro crear.

**El costo:** el plan gratis de Render (*Hobby*) incluye 2 dominios propios en total, y cada uno de más sale USD 0,25 por mes ([Render](https://render.com/docs/custom-domains), 23/12/2026). Si `aparece.com.ar` ya usa los dos, estos se suman.

### B. Crear los dos registros DNS

En el panel donde están hoy los registros de `aparece.com.ar` (el mismo donde cargaste los de los mails de Resend). Son dos registros nuevos: **no toques ninguno de los que ya están**.

| Tipo | Nombre | Valor |
| --- | --- | --- |
| `CNAME` | `reservas` | `aparece-reservas-web.onrender.com` |
| `CNAME` | `api.reservas` | `aparece-reservas-api.onrender.com` |

- Si lo que te muestra Render en el paso A es distinto, vale lo de Render.
- Hay paneles que piden el nombre entero: `reservas.aparece.com.ar`. El valor va sin `https://`.
- Si el DNS está en Cloudflare, la nube tiene que quedar **gris** (*DNS only*): con la naranja, Render no puede verificar el dominio.

**Qué tenés que ver:** los dos registros nuevos en la lista, y los de antes iguales.

### C. Esperar el certificado

En Render, en *Custom Domains* de cada servicio, tocá *Verify*. Suele tardar minutos; el DNS a veces tarda unas horas.

**Qué tenés que ver:** los dos dominios verificados y con el certificado emitido (*Certificate Issued*). **No sigas hasta que estén los dos.**

### D. Probar las direcciones nuevas, sin haber cambiado nada

1. `https://api.reservas.aparece.com.ar/api/reservas/salud`: tiene que aparecer un texto con `"base_responde":true`. Si la API dormía, tarda un minuto.
2. `https://reservas.aparece.com.ar/reservar/privacidad/`: tiene que abrir «Privacidad de las reservas», con el candado del navegador.

`https://reservas.aparece.com.ar/reservar/?n=consultorio-demo` todavía dice que no pudo cargar los turnos. Está bien: la API la deja entrar recién en el paso F.

### E. Sumar las direcciones nuevas en Mercado Pago

En [Integraciones](https://www.mercadopago.com.ar/developers/panel/app), la aplicación del paso 4:

1. *Editar aplicación > Configuración avanzada > URLs de redireccionamiento*: **sumá** `https://api.reservas.aparece.com.ar/api/reservas/mp/oauth/vuelta` y dejá la vieja. Si el panel deja cargar una sola, no la cambies todavía: hacelo justo después del paso F.
2. *Webhooks > Configurar notificaciones > Modo productivo*: cambiá la URL por `https://api.reservas.aparece.com.ar/api/reservas/mp/avisos`. Los eventos quedan igual. **No toques *Restablecer*:** la clave secreta tiene que seguir siendo la misma. Si después de guardar ves otra, copiala a `MP_RESERVAS_WEBHOOK_SECRET` en Render y pasá la vieja a `MP_RESERVAS_WEBHOOK_SECRET_ANTERIOR`.

**Qué tenés que ver:** las direcciones guardadas y, en *Simular* (evento *Pagos*), la misma respuesta que daba antes. Las señas en curso no se cortan: la dirección vieja sigue recibiendo avisos.

### F. Cambiar la variable: primero la API, después la web

1. En `aparece-reservas-api`, *Environment*: `RESERVAS_WEB_URL` = `https://reservas.aparece.com.ar` (con `https://` y sin barra al final). *Save and deploy*, y esperá a que diga *Live*. No toques `CORS_ORIGINS`, `RESERVAS_MCP_HOSTS` ni `MP_RESERVAS_REDIRECT_URI`: quedan con las direcciones viejas, que siguen valiendo, y las nuevas se suman solas.
2. En `aparece-reservas-web`, *Environment*: agregá `RESERVAS_WEB_URL` con **el mismo valor**. *Save, rebuild and deploy*, y esperá a que termine.

**Qué tenés que ver:**

- `https://reservas.aparece.com.ar/reservar/?n=consultorio-demo` carga los turnos.
- `https://aparece-reservas-web.onrender.com/reservar/?n=consultorio-demo` pasa sola a la nueva.
- `https://reservas.aparece.com.ar/reservar/compartir/?n=estetica-demo` ya no dice que la dirección es de prueba.
- El chequeo (paso 12), ahora con las direcciones nuevas:

```bash
python scripts/chequeo_render.py --url https://api.reservas.aparece.com.ar --web https://reservas.aparece.com.ar
```

Tiene que decir «La API acepta la dirección pública de la web» y, en la lista, ✔ en los dos puntos del dominio.

Los paneles abiertos en la dirección vieja (el alta, la agenda con la clave) van a pedir la clave otra vez: el navegador la guarda por dirección. El link privado de un dueño entra igual, sin pedirle nada.

### G. Google Cloud

Este paso es solo si ya hiciste el paso 18 (Google Calendar) con la dirección de `onrender.com`; si no, salteálo: el paso 18 ya te hace cargar las dos direcciones.

En [Google Cloud](https://console.cloud.google.com), *Google Auth Platform*:

1. *Branding*: en *Dominios autorizados*, `aparece.com.ar` (va primero: sin eso no acepta lo que sigue). Página principal: `https://aparece.com.ar`. Política de privacidad: `https://reservas.aparece.com.ar/reservar/privacidad/`. Google pide que la página principal también tenga ese link: lo suma el PR de la portada.
2. *Clientes*, el cliente de tipo web: en *URI de redireccionamiento autorizados*, **sumá** `https://api.reservas.aparece.com.ar/api/reservas/agendas/google/oauth/vuelta` y dejá la vieja. Como con Mercado Pago, `GOOGLE_RESERVAS_REDIRECT_URI` queda como está: con el dominio propio en `RESERVAS_WEB_URL`, la API usa sola la dirección nueva. Los negocios ya conectados siguen conectados; los avisos de Google pasan a la dirección nueva cuando se renuevan (en menos de 5 días).

**Qué tenés que ver:** los cambios guardados. Si la aplicación ya estaba verificada, los de *Branding* quedan como borrador hasta que los publiques.

### H. Lo que queda por actualizar, sin apuro

- **La portada:** en `aparece-web`, si `RESERVAS_WEB_URL` ya está cargada, poné también `https://reservas.aparece.com.ar` (*Save, rebuild and deploy*). De ahí salen su botón del consultorio de demostración y su link a la política de privacidad. Mientras tanto anda igual: la vieja redirige.
- **Claude:** el conector cargado con la dirección vieja sigue andando. Para uno nuevo: `https://api.reservas.aparece.com.ar/mcp`.
- **El monitor** (paso 15): cambiá la URL por la de `api.reservas.aparece.com.ar`, así también avisa si se cae el dominio.
- **Los QR y carteles ya impresos** con la dirección vieja sirven mientras existan los servicios de Render. Los nuevos, sacalos de la página para compartir.

### Volver atrás

Si algo del paso F no anda, se vuelve en unos minutos. **Al revés: primero la web, después la API.**

1. En `aparece-reservas-web`: borrá `RESERVAS_WEB_URL`. *Save, rebuild and deploy*, y esperá a que termine. La dirección vieja deja de redirigir.
2. En `aparece-reservas-api`: `RESERVAS_WEB_URL` = `https://aparece-reservas-web.onrender.com`, y en `CORS_ORIGINS` sumá la nueva después de una coma: `https://aparece-reservas-web.onrender.com,https://reservas.aparece.com.ar`. Así los links que ya se mandaron con la dirección nueva siguen abriendo. Si cargaste un conector de Claude con la dirección nueva, sumá también `api.reservas.aparece.com.ar` a `RESERVAS_MCP_HOSTS`, después de una coma. *Save and deploy*.
3. En Mercado Pago, la URL de Webhooks vuelve a `https://aparece-reservas-api.onrender.com/api/reservas/mp/avisos` y, si habías cambiado la de redireccionamiento, esa también.
4. **No borres los dominios en Render ni los registros DNS:** hay links y avisos de pago que ya salieron con ellos.

**Qué tenés que ver:** `https://aparece-reservas-web.onrender.com/reservar/?n=consultorio-demo` carga los turnos sin redirigir.

| Si ves | Qué es |
| --- | --- |
| La página nueva dice «No pudimos cargar los turnos» | La API duerme (esperá un minuto), o su `RESERVAS_WEB_URL` no es exactamente `https://reservas.aparece.com.ar`. |
| El navegador dice que el sitio no es seguro o no existe | Falta el certificado o el DNS (pasos B y C). |
| El chequeo dice «RESERVAS_WEB_URL no es la misma en la API y en la web» | Falta cargarla en uno de los dos, o la web no se volvió a armar. Lo mismo si dice «La web no tiene RESERVAS_WEB_URL» con ✘. |
| El chequeo dice «La API no responde en https://api.reservas…» | Falta el dominio de la API. Los pagos se confirman igual por la búsqueda de cada 2 minutos, pero arreglalo o volvé atrás. |
| Mercado Pago dice que la URL de redirección no coincide | Falta la nueva en *Configuración avanzada* (paso E). |

## 18. Google Calendar (apagado hasta que cargues sus variables)

Para que un negocio que lleva su agenda en Google Calendar no tenga que cargar dos veces lo mismo: lo que tenga anotado ahí no se ofrece, y los turnos de Aparecé le aparecen en un calendario aparte, «Turnos de Aparecé». Cómo funciona: [`agendas.md`](agendas.md).

**Mientras no hagas este paso, nada cambia:** el botón no aparece y las rutas responden que no está disponible. **Está probado solo contra un Google simulado.** Cuando termines este paso, corré el ensayo de [`ensayo-google.md`](ensayo-google.md) antes de conectarle el calendario a nadie.

Los nombres de los menús son los de la consola de Google a diciembre de 2026 y no los pudimos mirar desde donde se programó esto: si alguno cambió, buscá el que más se parezca.

### A. Crear el proyecto

1. Entrá a [console.cloud.google.com](https://console.cloud.google.com) con la cuenta de Google de Aparecé (no una personal: el proyecto queda a nombre de esa cuenta).
2. Arriba, en el selector de proyectos: *Proyecto nuevo*. Nombre: `Aparece Reservas`. *Crear*, y elegilo en el selector.

**Qué tenés que ver:** el nombre del proyecto arriba, al lado del logo de Google Cloud.

### B. Prender la API de Calendar

1. Menú → *APIs y servicios* → *Biblioteca*.
2. Buscá `Google Calendar API`, entrá y tocá *Habilitar*.

**Qué tenés que ver:** el botón cambia a *Administrar*.

### C. La pantalla de permiso

1. Menú → *Google Auth Platform* → *Comenzar*.
2. Nombre de la aplicación: `Aparecé Reservas`. Correo de asistencia: el de Aparecé.
3. Público: **Externo**.
4. Datos de contacto: el mail de Aparecé. Aceptá la política y *Crear*.
5. En *Branding*: página principal `https://aparece.com.ar`, política de privacidad `https://reservas.aparece.com.ar/reservar/privacidad/` y, en *Dominios autorizados*, `aparece.com.ar`. Si todavía no pasaste al dominio propio (paso 17), dejá estos tres vacíos por ahora: para probar no hacen falta.

**Qué tenés que ver:** el estado de publicación dice **«Prueba»** (*Testing*).

### D. Los tres permisos

1. *Google Auth Platform* → *Acceso a los datos* → *Agregar o quitar permisos*.
2. Abajo, en «Agregar permisos manualmente», pegá estos tres, uno por línea, y *Agregar a la tabla*:

   ```
   https://www.googleapis.com/auth/calendar.freebusy
   https://www.googleapis.com/auth/calendar.calendarlist.readonly
   https://www.googleapis.com/auth/calendar.app.created
   ```

3. *Actualizar* y *Guardar*.

**Qué tenés que ver:** los tres en la tabla, y en qué grupo quedó cada uno: «no sensibles», «sensibles» o «restringidos». **Anotá en qué grupo quedaron y pasámelo:** desde donde se programó esto no se pudo abrir la página de Google que lo dice. Por lo que encontramos deberían ser los tres «no sensibles»; si alguno cae en «sensibles», hay que pasar por la verificación larga del paso H antes de usarlo con negocios reales. Ninguno debería caer en «restringidos»: si pasa, frená y avisá.

**No agregues ningún otro permiso** (por ejemplo `calendar` o `calendar.events`): con esos Aparecé podría leer todos los eventos del dueño, y no lo necesita.

### E. Quién puede probar

Mientras la aplicación está en «Prueba», solo la pueden conectar las cuentas que cargues acá (hasta 100).

1. *Google Auth Platform* → *Público* → *Usuarios de prueba* → *Agregar usuarios*.
2. Cargá la cuenta de Google con la que vas a hacer el ensayo.

**Qué tenés que ver:** la cuenta en la lista.

### F. El cliente

1. *Google Auth Platform* → *Clientes* → *Crear cliente*.
2. Tipo de aplicación: **Aplicación web**. Nombre: `Puente de reservas`.
3. *Orígenes autorizados de JavaScript*: nada.
4. *URI de redireccionamiento autorizados*, las dos (la segunda, para cuando pases al dominio propio; si ya pasaste, igual cargá las dos):
   - `https://aparece-reservas-api.onrender.com/api/reservas/agendas/google/oauth/vuelta`
   - `https://api.reservas.aparece.com.ar/api/reservas/agendas/google/oauth/vuelta`
5. *Crear*. Te muestra el **ID de cliente** y el **secreto del cliente**: los vas a pegar en Render en el paso G. El secreto se muestra una sola vez: si lo perdés, creá otro en ese mismo cliente.

**Qué tenés que ver:** el cliente en la lista, de tipo «Aplicación web». El secreto se pega solo en Render: nunca en un chat, en un mail ni en el código.

### G. Las variables en Render

En `aparece-reservas-api`, *Environment*:

| Variable | Qué va |
| --- | --- |
| `GOOGLE_RESERVAS_CLIENT_ID` | El ID de cliente del paso F. |
| `GOOGLE_RESERVAS_CLIENT_SECRET` | El secreto del cliente del paso F. |
| `GOOGLE_RESERVAS_REDIRECT_URI` | La primera dirección del paso F, letra por letra, con `https://` y sin barra al final. Con el dominio propio en `RESERVAS_WEB_URL` la API usa sola la segunda, sin tocar esta variable. |
| `RESERVAS_CLAVE_CIFRADO` | Ya la tenés cargada (paso 3). Con ella se cifra el permiso de cada negocio. No la cambies. |

*Save and deploy*. No hay que tocar `RESERVAS_SOLO_DEMO`: con `1`, solo pueden conectar los negocios de demostración y los marcados «de prueba».

**Qué tenés que ver:** en el panel (`/admin/reservas/alta`), al abrir un negocio de demostración o de prueba, aparece el bloque **«Conectar su Google Calendar»** con el botón *Pedir el link*. En un negocio real, el bloque dice que por ahora se conecta solo en los de demostración y de prueba.

| Si ves | Qué es |
| --- | --- |
| El bloque no aparece | Falta una de las variables, o `GOOGLE_RESERVAS_REDIRECT_URI` no es `https://` o no termina en `/api/reservas/agendas/google/oauth/vuelta`. Con `X-Clave`, `POST /api/reservas/admin/negocios/{id}/agenda/google/conexion` dice el nombre de la que falta. |
| Google dice `redirect_uri_mismatch` | La dirección del paso F y la que usa la API no son idénticas. Con el dominio propio, la API usa la de `api.reservas.aparece.com.ar`: tiene que estar cargada en el cliente. |
| Google dice «Acceso bloqueado: la app no completó la verificación» | La cuenta no está entre los usuarios de prueba (paso E). |
| La página de vuelta dice «Faltó un permiso» | El dueño destildó alguno de los tres en la pantalla de Google. Pedí otro link y que los acepte todos. |
| La página de vuelta dice «No se pudo conectar» | Google no aceptó el canje: revisá el secreto (paso F) y que la API de Calendar esté habilitada (paso B). El log dice «Reservas: Google no canjeó el code del negocio …», sin ningún token. |

### H. Antes de usarlo con negocios reales

En «Prueba» alcanza para el ensayo, pero tiene dos límites que lo hacen inusable con clientes:

- **El permiso vence a los 7 días.** El negocio quedaría en pausa todas las semanas, con un mail de «hay que volver a conectar tu agenda».
- **Hasta 100 cuentas,** y cada una cargada a mano en el paso E.

Para sacarlos hay que **publicar la aplicación**: *Google Auth Platform* → *Público* → *Publicar la aplicación*. Qué pide Google depende de en qué grupo quedaron los permisos (paso D):

- **Los tres «no sensibles»:** alcanza con la verificación de la marca, que pide el dominio `aparece.com.ar` verificado en Google Search Console, la página principal y la política de privacidad (paso C.5; la portada tiene que tener un link a la política). Suele tardar unos días.
- **Alguno «sensible»:** además, una explicación de para qué se usa cada permiso y un video corto que muestre la pantalla de permiso y qué hace Aparecé con el calendario. Google habla de varios días hábiles, a veces semanas. Los textos para eso están en [`decisiones.md`](decisiones.md), «Google Calendar».

Y, como para todo lo demás, `RESERVAS_SOLO_DEMO=0` el día que se habiliten los negocios reales.

### Apagarlo

Borrá `GOOGLE_RESERVAS_CLIENT_SECRET` en Render y *Save and deploy*: el botón desaparece y nadie más puede conectar. **Antes, desconectá a los negocios que lo estén usando** (en el panel, *Desconectar Google Calendar*): uno que queda conectado sin las variables no vuelve solo a la agenda de Aparecé, deja de ofrecer horarios. Desconectar anda también con las variables borradas.

## El plan gratis

- Se duerme a los 15 minutos sin pedidos y tarda cerca de un minuto en despertar. El primer pedido de Claude puede tardar; los siguientes no.
- Mientras duerme, la búsqueda de pagos cada 2 minutos no corre: arranca de nuevo con el primer pedido (por ejemplo, ver la reserva). Un aviso de Mercado Pago que llega con el servicio dormido lo despierta; si no llega a responder a tiempo, Mercado Pago lo reintenta a los 15 minutos, y la búsqueda lo encuentra antes. La búsqueda mira hasta 3 días para atrás las reservas que esperan su seña: un pago que se hizo mientras dormía se encuentra cuando despierta (se confirma si el horario sigue libre; si no, queda para devolver, con su aviso).
- Las 750 horas gratis por mes son de toda la cuenta de Render: este servicio y `aparece-api` (si es gratis) las comparten. Dormido no gasta.
- Para usarlo con negocios de verdad, pasalo a un plan pago (USD 7 por mes, `0.5c-512mb`), que no se duerme.

## Si algo falla

- **`ver_horarios` o la página dicen «No pudimos consultar la agenda del negocio»:** solo pasa con un negocio que usa una agenda externa (Google Calendar, paso 18). Con `X-Clave`, mirá `GET /api/reservas/admin/negocios/{id}/agenda/fuente`: si está conectada, si falta vincular algún servicio y si está en `pausa`. El log dice «Reservas: la agenda del negocio … no se pudo leer», sin datos de la conexión.
- **Un negocio con Google Calendar quedó «en pausa»:** el panel dice por qué. `sin_permiso`: el dueño le quitó el permiso a Aparecé, venció (en «Prueba» vence a los 7 días, paso 18.H) o borró el calendario «Turnos de Aparecé»; pedí el link de nuevo y pasáselo. `sin_respuesta`: Google no contesta hace más de 10 minutos; sale sola cuando vuelva. Si les pasa a todos los negocios a la vez, mirá en la consola de Google que la **Google Calendar API** siga habilitada en el proyecto (paso 18.B). Si hace falta que tome turnos ya, *Desconectar Google Calendar* lo vuelve a la agenda de Aparecé en el momento.
- **Claude no se conecta o `/mcp` responde 421:** `RESERVAS_MCP_HOSTS` no coincide con el dominio. Va sin `https://`, sin `/mcp` y sin barra al final.
- **Mercado Pago dice que la URL de redirección no coincide:** la de *Configuración avanzada* y `MP_RESERVAS_REDIRECT_URI` tienen que ser idénticas, letra por letra, con `https://` y sin barra al final (con la barra la conexión anda igual, pero con un paso de más).
- **La página de vuelta dice «No se pudo conectar»:** si en Mercado Pago está prendido PKCE, `MP_RESERVAS_PKCE` no puede ser `0` (y al revés). Si es con cuentas de prueba, revisá `MP_RESERVAS_TOKENS_DE_PRUEBA=1`. Si falta el permiso «acceso offline», prendelo y pedí un link nuevo. Si dice «Mercado Pago dio el permiso, pero no pudimos guardarlo», la base no respondió: esperá unos minutos y pedí un link nuevo.
- **«Este link ya se usó» o «Este link venció»:** pedí otro (paso 5). Cada link sirve una vez y dura 60 minutos.
- **La página de vuelta dice «Esa cuenta no se puede conectar»:** se abrió el link con la cuenta de Mercado Pago de Aparecé (la de `MP_RESERVAS_CUENTAS_DE_APARECE` o la de `MP_ACCESS_TOKEN`). No se guardó nada. Pedí otro link y que el dueño lo abra con la cuenta del negocio, en una ventana de incógnito.
- **La página de vuelta dice «No se cambió la cuenta de Mercado Pago»:** el negocio ya tenía otra cuenta y hay señas en curso con links que cobran en esa (también cuentan las que ya se pagaron: el link sigue abierto hasta su hora límite; y una reserva que está creando su link). No se cambió nada: sigue como estaba. Se puede conectar la cuenta nueva 30 minutos después de que venza la retención de la última de esas reservas (la página dice la hora), con un link nuevo. Si entran reservas con seña todo el tiempo, desconectá primero el negocio (paso 5: deja de tomar señas nuevas), esperá a esa hora y conectá la cuenta nueva. Volver a conectar la misma cuenta anda siempre.
- **`reservar` dice «Este negocio todavía no toma reservas con seña»:** el negocio no está conectado, falta una variable o su permiso no anda. El `aviso` del GET del paso 5 dice cuál.
- **En el demo la reserva sale sin link de pago (`link_pago: null`, «en este negocio de demostración no se cobra»):** sin `RESERVAS_DEMO_COBRA=1` la seña del demo es simulada; con `RESERVAS_DEMO_COBRA=1`, sigue simulada hasta que el demo tenga su Mercado Pago conectado y todo configurado. El `aviso` del GET del paso 5 dice qué falta.
- **El panel dice «Toma señas, pero Mercado Pago no dejó renovar el permiso…»:** mandale al negocio un link de conexión nuevo (paso 5) cuanto antes. Puede ser una de dos cosas: si venció el permiso de renovar, sigue tomando señas hasta la fecha que dice (es la de corte: el permiso vence una retención y 30 minutos después, para poder comprobar el último pago); si el dueño quitó el permiso desde su Mercado Pago, deja de cobrar en la próxima reserva con seña (esa reserva da «Este negocio todavía no toma reservas con seña» y el panel pasa a «todavía no conectó»).
- **El panel dice «el permiso de Mercado Pago venció y no se pudo renovar»:** Mercado Pago no responde o rechaza las credenciales de la aplicación. Se reintenta solo cada 2 minutos; si sigue, revisá `MP_RESERVAS_CLIENT_ID` y `MP_RESERVAS_CLIENT_SECRET`, o mandale al negocio un link nuevo.
- **El panel dice «no se puede leer con la RESERVAS_CLAVE_CIFRADO de ahora»:** cambió esa variable. Volvé a poner la de antes, o mandale un link nuevo a cada negocio.
- **El panel dice «falta configurar RESERVAS_CLAVE_CIFRADO (tiene que tener al menos 32 caracteres)»:** la variable está, pero es corta. Poné una de 32 caracteres o más.
- **El pago se hizo pero la reserva no se confirma:** esperá 2 minutos y volvé a mirarla (eso también despierta al servicio). Si sigue igual, mirá en *Logs* de Render las líneas que empiezan con «Reservas:». Un pago de prueba con `MP_RESERVAS_TOKENS_DE_PRUEBA` apagada no confirma (a propósito); tampoco uno de otro monto o de otra cuenta.
- **En el log aparece «aviso de Mercado Pago con firma inválida»:** revisá que `MP_RESERVAS_WEBHOOK_SECRET` sea la clave de *Webhooks* de **esta** aplicación. Si está bien y sigue pasando con pagos reales, puede ser que Mercado Pago no firme con esa clave los avisos de los links de pago (la doc no lo aclara): los pagos se confirman igual con la búsqueda cada 2 minutos. Avisá para decidir qué hacer.
- **La API no arranca y el log dice algo de la base:** revisá `DATABASE_URL` (la de Neon, entera).
- **`chequeo_render.py` dice «no encuentra la Estética Demo»:** el servicio todavía tiene un código anterior al día 7, o la semilla no corrió. Revisá que el Start Command empiece con `python -m app.reservas.semilla &&` y volvé a publicar (*Manual Deploy*).
- **Un negocio real no puede conectar su Mercado Pago («SOLO_DEMO») o no le llegan mails:** `RESERVAS_SOLO_DEMO` está cerrado (así está, a propósito, con `1` o sin la variable). Se abre con `RESERVAS_SOLO_DEMO=0` (paso 3), el día que se habiliten los negocios reales; antes van el dominio verificado en Resend y el plan pago de Render ([`ensayo-render.md`](ensayo-render.md), «Qué queda para habilitar negocios reales»).
- **La página `/reservar` dice «No pudimos cargar los turnos»:** la API puede estar dormida (esperá un minuto y recargá). Si sigue: `CORS_ORIGINS` en la API (o `RESERVAS_WEB_URL`) tiene que ser la dirección de la web, letra por letra, con `https://` y sin barra al final; y `NEXT_PUBLIC_RESERVAS_API_URL` en la web, la de la API (si la cambiaste, la web se tiene que volver a armar).
- **No llega ningún mail:** **GET `/api/reservas/admin/envios`**. El `aviso` dice si falta una variable. En cada envío, `estado` dice qué pasó: `sin_destino` (no hay dirección: el negocio no tiene email, la persona no dejó el suyo, o es el demo o el remitente de prueba y la dirección no es `RESERVAS_DEMO_EMAIL`), `pendiente` con `error` (`http_401`/`http_403`: revisá `RESERVAS_MAIL_CLAVE` y que el dominio del remitente esté verificado en Resend; `remitente`: `RESERVAS_MAIL_REMITENTE` mal escrito; `cuota_diaria`: se pasó de los 100 del día, sale más tarde; `tope_direccion` o `tope_del_dia`: pasó el tope de mails a personas, sale cuando haya lugar) o `enviado` (Resend lo aceptó: buscalo en su panel, *Emails*, con el `proveedor_id`, y mirá en spam).
- **Los mails llegan sin el botón «Ver o cancelar el turno»:** falta `RESERVAS_WEB_URL`, o no empieza con `https://`. Van con el número y el código escritos.
- **Después de pagar, Mercado Pago no vuelve a la página:** vuelve solo con tarjeta de crédito; con otros medios hay que tocar «Volver al sitio». Si tampoco aparece ese botón, revisá `RESERVAS_WEB_URL` (y el log de Render: «Mercado Pago rechazó la vuelta a la web»). El turno se confirma igual: abrí el link del mail o volvé a la página.
- **La pantalla del turno pide el teléfono:** se abrió en otro navegador (por ejemplo, la vuelta desde la app de Mercado Pago), que no tiene el código. Con el teléfono se ve; para cancelar, abrí el link del mail.
