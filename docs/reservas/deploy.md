# Publicar el puente de reservas para probarlo

El puente de reservas vive en la rama `puente` y todavía no está en `main`. Para probarlo con Mercado Pago y con Claude se publica como **un servicio aparte en Render**, `aparece-reservas-api`, con **su propia base de datos**. No se toca `render.yaml` ni los servicios `aparece-api` y `aparece-web`: siguen saliendo de `main` como siempre.

No hace falta saber Python: todo se hace en los paneles de Neon, Render, Mercado Pago y Claude, y en una página de la API que se maneja con el navegador (`/docs`).

Al terminar vas a tener:

| Qué | Dirección (si Render te da otro nombre, cambiá `aparece-reservas-api.onrender.com` en todas) |
| --- | --- |
| La API del puente | `https://aparece-reservas-api.onrender.com` |
| Página para usar la API desde el navegador | `https://aparece-reservas-api.onrender.com/docs` |
| Servidor MCP (para Claude) | `https://aparece-reservas-api.onrender.com/mcp` |
| Vuelta de Mercado Pago (OAuth) | `https://aparece-reservas-api.onrender.com/api/reservas/mp/oauth/vuelta` |
| Avisos de Mercado Pago (webhook) | `https://aparece-reservas-api.onrender.com/api/reservas/mp/avisos` |

**Las claves se pegan solo en los paneles** de Neon, Render y Mercado Pago. Nunca en un chat, en un mail ni en el código.

## Antes de empezar: dos claves que inventás vos

Generalas con el generador de contraseñas de tu navegador o de tu gestor de contraseñas (40 caracteres, letras y números) y guardalas en el gestor:

- **`ADMIN_CLAVE`**: la clave del panel de este servicio. Que sea **distinta** de la de `aparece-api`.
- **`RESERVAS_CLAVE_CIFRADO`**: cifra los permisos de Mercado Pago de cada negocio. **Mínimo 32 caracteres.** Si la perdés o la cambiás, los negocios conectados quedan sin cobro y tienen que volver a conectar su Mercado Pago.

## 1. Base de datos aparte, en Neon

1. Entrá a Neon con tu cuenta y tocá *New Project*. Nombre: `aparece-reservas`. Región: *AWS US East 1 (N. Virginia)*, la misma de la API.
2. Copiá la *connection string* (empieza con `postgresql://`). Es la `DATABASE_URL` de este servicio.

**No uses la base de `aparece-api`.** Este servicio crea sus tablas al arrancar con el código de `puente`, que todavía puede cambiar; y las reservas, los negocios y los pagos de prueba no se tienen que mezclar con los datos de los clientes. Cuando el puente llegue a `main`, sus tablas se crean solas en la base de producción.

## 2. Servicio nuevo en Render

1. En Render tocá *New > Web Service*. **No** uses *New > Blueprint*: crearía otra copia de `aparece-api` y `aparece-web`.
2. Elegí el repositorio `aparece` y completá:

| Campo | Valor |
| --- | --- |
| Name | `aparece-reservas-api` (nunca `aparece-api` ni `aparece-web`) |
| Region | *Virginia (US East)* (no se puede cambiar después) |
| Branch | `puente` |
| Root Directory | `api` |
| Language | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python -m app.reservas.semilla && uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Instance Type | *Free* para probar (ver «El plan gratis» abajo) |

3. Antes de crear, cargá las variables del paso 3 (en el mismo formulario, o después en *Environment*).
4. Después de crear, en *Settings*:
   - *Health Checks*: Health Check Path `/api/salud`.
   - *Auto-Deploy*: *On Commit*. Así cada merge a `puente` lo vuelve a publicar solo. No elijas *After CI Checks Pass*: los tests corren en los PR, no en `puente`, y nunca publicaría.
5. Copiá la dirección que te dio Render (arriba, debajo del nombre). Si no es `aparece-reservas-api.onrender.com` (pasa si el nombre ya estaba tomado), usá la tuya en todo lo que sigue.

El Start Command carga primero el **Consultorio Demo** (un negocio inventado, para probar): si ya está, no hace nada y no pisa los cambios que le hayas hecho. Después arranca la API.

## 3. Variables (Render, *Environment*)

| Variable | Valor | Para qué |
| --- | --- | --- |
| `PYTHON_VERSION` | `3.13.5` | La misma versión que `aparece-api`. |
| `DATABASE_URL` | La de Neon del paso 1 | Sin ella, la API usa una base local y la pierde en cada deploy. |
| `ADMIN_CLAVE` | La que inventaste | Protege el panel de reservas (conectar Mercado Pago, ver avisos). Sin ella, el panel queda cerrado. |
| `RESERVAS_MCP_HOSTS` | `aparece-reservas-api.onrender.com` | El dominio solo, sin `https://` y sin barra. Si no coincide, `/mcp` responde 421 y Claude no se conecta. |
| `RESERVAS_CLAVE_CIFRADO` | La que inventaste (32 caracteres o más) | Cifra los permisos de Mercado Pago de los negocios. Guardala en un lugar seguro y no la cambies: con otra clave, los negocios conectados dejan de tomar señas hasta que vuelvas a poner esta o se vuelvan a conectar. |
| `MP_RESERVAS_CLIENT_ID` | El *Client ID* de la aplicación de Mercado Pago (paso 4) | |
| `MP_RESERVAS_CLIENT_SECRET` | El *Client Secret* de esa aplicación (paso 4) | |
| `MP_RESERVAS_REDIRECT_URI` | `https://aparece-reservas-api.onrender.com/api/reservas/mp/oauth/vuelta` | Tiene que ser **idéntica** a la que cargues en Mercado Pago. De su dominio sale también la dirección de los avisos. |
| `MP_RESERVAS_WEBHOOK_SECRET` | La *clave secreta* de Webhooks (paso 4) | Para comprobar que un aviso viene de Mercado Pago. |

**No cargues** `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` ni `GEMINI_API_KEY`: esta copia no necesita hacer diagnósticos, y sin ellas no gasta créditos. Tampoco `MP_ACCESS_TOKEN` ni ninguna credencial de cobros de Aparecé: las señas se cobran con el Mercado Pago de cada negocio, nunca con el de Aparecé.

Las variables de Mercado Pago las vas a tener después del paso 4. Mientras falten, la API anda igual: los servicios con seña no se pueden reservar (salvo en el Consultorio Demo, donde la seña es simulada) y el panel dice qué variable falta (nunca su valor).

**Para probar con cuentas de prueba** (paso 7) sumá además:

| Variable | Valor | Para qué |
| --- | --- | --- |
| `MP_RESERVAS_TOKENS_DE_PRUEBA` | `1` | Al conectar, pide a Mercado Pago credenciales de prueba, y acepta pagos de prueba. **Sacala antes de cobrar de verdad.** |
| `RESERVAS_DEMO_COBRA` | `1` | El Consultorio Demo cobra la seña de verdad si le conectás un Mercado Pago. Sin esto, su seña es simulada (se reserva sin link de pago). |

Opcionales, solo si hace falta:

| Variable | Para qué |
| --- | --- |
| `MP_RESERVAS_PKCE` | `0` si en la aplicación de Mercado Pago no prendiste PKCE (paso 4). Por defecto está prendido. Si la cambiás, los links de conexión que ya mandaste siguen como se pidieron; si PKCE en Mercado Pago ya no coincide con ellos, pedí links nuevos. |
| `MP_RESERVAS_AUTORIZACION` | Si Mercado Pago no abre la página para autorizar: `https://auth.mercadopago.com.ar/authorization` (por defecto, la de la doc: `https://auth.mercadopago.com/authorization`). |
| `MP_RESERVAS_WEBHOOK_SECRET_ANTERIOR` | Cuando cambiás la clave de Webhooks en Mercado Pago (*Restablecer*): poné acá la vieja unos días, para que los avisos que Mercado Pago reintenta con la vieja sigan valiendo. |
| `RESERVAS_MP_SEGUNDOS_AVISO` | Cuántos segundos de diferencia se aceptan entre la hora de un aviso y la nuestra. 300 por defecto. |
| `RESERVAS_MP_MINUTOS_TAREA` | Cada cuántos minutos se buscan pagos sin aviso y se renuevan permisos. 2 por defecto. |
| `RESERVAS_MINUTOS_RETENCION`, `RESERVAS_ANTICIPACION_MINUTOS`, `RESERVAS_DIAS_ADELANTE` | Cuánto se retiene un turno con seña (15; si ponés menos de 5, se usa 5), con cuánta anticipación se reserva (60) y hasta cuántos días adelante (30). |
| `CORS_ORIGINS` | Solo si una web va a llamar a esta API desde el navegador. |

Cada vez que guardes variables, Render vuelve a publicar el servicio (elegí *Save and deploy*).

## 4. Mercado Pago Developers

Todo con la **cuenta real** de Mercado Pago que va a ser dueña de la aplicación (la doc dice que una cuenta de prueba no ve las credenciales). La aplicación no cobra nada: solo pide permiso a cada negocio para crear el link de pago en **su** cuenta.

1. **Crear la aplicación.** Entrá a [Tus integraciones](https://www.mercadopago.com.ar/developers/panel/app) y tocá *Crear aplicación*. Solución: *Checkout Pro* (Pagos online). Tipo de API: *Preferencias* (no Órdenes). Si te pregunta el modelo de integración, elegí *Marketplace*; si no, fijate después en *Editar datos* y marcalo si aparece. Nombre: por ejemplo «Aparecé reservas». Puede que te pida volver a validar tu identidad.
2. **Credenciales de producción.** En el menú de la aplicación: *Credenciales de producción* (o *Credenciales > Producción*) y *Activar credenciales*. Te pide rubro y sitio web: el sitio es `https://aparece.com.ar` (o la web de Aparecé que tengas publicada). Copiá **Client ID** (el número de la aplicación) y **Client Secret** a `MP_RESERVAS_CLIENT_ID` y `MP_RESERVAS_CLIENT_SECRET` en Render. El *Access Token* y la *Public Key* de esa pantalla **no se usan**: no los cargues en ningún lado.
3. **Configuración avanzada.** *Editar* la aplicación, *Configuración avanzada*:
   - *URLs de redireccionamiento*: `https://aparece-reservas-api.onrender.com/api/reservas/mp/oauth/vuelta`, idéntica a `MP_RESERVAS_REDIRECT_URI`.
   - *Usar el flujo de código de autorización con PKCE*: prendido. (Si no lo prendés, poné `MP_RESERVAS_PKCE=0` en Render.)
   - *Permisos*: lectura, acceso offline y escritura, los tres. Sin «acceso offline» el permiso de un negocio no se puede renovar: si Mercado Pago no da con qué renovarlo, la conexión falla («No se pudo conectar»); si conecta igual, la página le avisa al dueño que en unos meses va a tener que volver a conectar.
4. **Webhooks.** En el menú de la aplicación: *Webhooks > Configurar notificaciones*, pestaña *Modo productivo*:
   - URL: `https://aparece-reservas-api.onrender.com/api/reservas/mp/avisos`.
   - Eventos: *Pagos*. Si aparece *Vinculación de aplicaciones*, también.
   - *Guardar configuración*. Ahí aparece la **clave secreta**: copiala a `MP_RESERVAS_WEBHOOK_SECRET` en Render.
   - Si ofrece una *URL de modo pruebas*, poné la misma.
5. **Probá la dirección de avisos** (opcional): en la misma pantalla, *Simular*, URL de producción, evento *Pagos*, cualquier número como *Data ID*, *Enviar prueba*. Si responde 200, la dirección y la clave andan; ese aviso no confirma nada, porque Aparecé le pregunta el pago a Mercado Pago y no existe. Si responde 503, falta `MP_RESERVAS_WEBHOOK_SECRET` en Render (o Render todavía está publicando). Si responde 401, la clave no coincide, o el simulador no firma con ella: la doc no aclara si lo hace, así que la prueba que vale es la del paso 7.

Cada link de pago le dice a Mercado Pago adónde mandar su aviso; el panel de Webhooks hace falta igual, porque la clave secreta sale de ahí.

## 5. Conectar el Mercado Pago de un negocio

Lo hace el dueño del negocio, con **su** cuenta. Vos le mandás un link:

1. Abrí `https://aparece-reservas-api.onrender.com/docs`. Es una página de la API para usarla desde el navegador.
2. Buscá **POST `/api/reservas/admin/negocios/{negocio_id}/mercadopago/conexion`**, tocá *Try it out*, escribí el `negocio_id` (para el demo: `consultorio-demo`) y en `X-Clave` tu `ADMIN_CLAVE`. *Execute*.
3. En la respuesta está `link`. Mandáselo al dueño del negocio. **Vence en 60 minutos y sirve una sola vez**; si pedís otro, el anterior deja de servir.
4. El dueño lo abre, entra a su Mercado Pago y acepta. Vuelve a una página que dice «Mercado Pago conectado».
5. Para comprobarlo: **GET `/api/reservas/admin/negocios/{negocio_id}/mercadopago`** con la misma clave. Tiene que decir `"toma_senas": true` y `"aviso": "Toma señas con su Mercado Pago."`. Si dice que falta una variable, cargala en Render. Si dice otra cosa, `aviso` explica qué pasa (ver «Si algo falla»). En el demo sin `RESERVAS_DEMO_COBRA=1` dice que la seña es simulada: está bien.

Para desconectar un negocio: **DELETE** en la misma dirección (borra su permiso de nuestro lado; en Mercado Pago lo quita el dueño desde su cuenta). Los avisos para los negocios (pagos para devolver, señas devueltas, permiso que hay que volver a conectar, permiso vencido) se ven en **GET `/api/reservas/admin/avisos`**. Mirálos de vez en cuando: hasta que estén los avisos por mail, es la única forma de enterarse.

Si preferís la terminal, el paso 2 es:

```bash
curl -X POST -H "X-Clave: TU_ADMIN_CLAVE" https://aparece-reservas-api.onrender.com/api/reservas/admin/negocios/consultorio-demo/mercadopago/conexion
```

## 6. El conector en Claude

1. En Claude (web o escritorio): *Customize > Connectors* ([claude.ai/customize/connectors](https://claude.ai/customize/connectors)), *Add > Add custom connector*. En Team o Enterprise lo agrega un Owner en *Organization settings > Connectors*.
2. URL: `https://aparece-reservas-api.onrender.com/mcp` (sin barra al final). Nombre: «Aparecé reservas». Autenticación: *No sign-in* (o lo que Claude detecte). *Add*. En el plan Free se puede agregar un solo conector propio.
3. En un chat: *+ > Connectors*, prendé «Aparecé reservas» y pedí, por ejemplo: «Quiero un turno de consulta en el Consultorio Demo para el jueves a la mañana». La primera vez que use cada tool, Claude pregunta: *Allow once* o *Always allow*.

Cualquiera que tenga la dirección `/mcp` puede ver horarios y reservar: es lo esperado para un agente de reservas. El panel (`/admin`) queda aparte, con `ADMIN_CLAVE`.

## 7. Probar el cobro

### Con cuentas de prueba de Mercado Pago (sin plata real)

La doc de Mercado Pago no garantiza que el recorrido de marketplace ande entero con cuentas de prueba: hay que probarlo. Y los pagos de prueba **no mandan aviso**: la reserva se confirma con la búsqueda de pagos que corre cada 2 minutos.

1. En la aplicación, *Cuentas de prueba > Crear cuenta de prueba*: una **Vendedor** y una **Comprador**, las dos de Argentina. Anotá usuario, contraseña y el código de verificación de cada una (lo pide al entrar).
2. En Render, `MP_RESERVAS_TOKENS_DE_PRUEBA=1` y `RESERVAS_DEMO_COBRA=1`.
3. Pedí el link de conexión del demo (paso 5) y abrilo en una **ventana de incógnito**, entrando con la cuenta **Vendedor** de prueba. Aceptá.
4. En Claude (paso 6), reservá una *Consulta* del Consultorio Demo (seña de $5.000). Claude te da el link de pago y te dice hasta qué hora está retenido el turno.
5. Abrí el link en **otra ventana de incógnito**, entrá con la cuenta **Comprador** de prueba y pagá con una tarjeta de prueba de la doc de Mercado Pago, con titular `APRO` y DNI `12345678`. A los 2 minutos como mucho, pedile a Claude que te muestre la reserva: tiene que decir `confirmada` y que la seña está paga.

### Con un pago real chico (si las cuentas de prueba no andan)

1. Sacá `MP_RESERVAS_TOKENS_DE_PRUEBA` en Render (dejá `RESERVAS_DEMO_COBRA=1`).
2. Bajá la seña del demo. En Neon, *SQL Editor*, sobre la base `aparece-reservas`:
   ```sql
   UPDATE res_servicios SET sena = 500 WHERE id = 'demo-consulta';
   ```
   (Mercado Pago puede tener un monto mínimo: si rechaza el pago, subilo un poco.)
3. Desconectá cualquier conexión anterior de prueba (DELETE del paso 5), cuando no haya reservas con seña esperando pago (un link ya entregado sigue cobrando en la cuenta anterior unos minutos). Después conectá el demo (paso 5) con **una cuenta real que no sea la de Aparecé ni la dueña de la aplicación** (por ejemplo, tu cuenta personal).
4. Reservá desde Claude y pagá con **otra** cuenta o tarjeta (Mercado Pago no deja pagarse a uno mismo). El aviso de Mercado Pago tendría que confirmar la reserva en segundos; si no, la búsqueda la confirma en 2 minutos. En el log de Render (*Logs*) fijate si dice «aviso de Mercado Pago con firma inválida»: si aparece, avisá (ver «Si algo falla»).
5. Devolvé la plata desde la cuenta que cobró (en Mercado Pago, la operación > *Devolver*). Aparecé no devuelve nada solo. Al terminar, volvé a poner la seña en `5000` y desconectá esa cuenta.

## El plan gratis

- Se duerme a los 15 minutos sin pedidos y tarda cerca de un minuto en despertar. El primer pedido de Claude puede tardar; los siguientes no.
- Mientras duerme, la búsqueda de pagos cada 2 minutos no corre: arranca de nuevo con el primer pedido (por ejemplo, ver la reserva). Un aviso de Mercado Pago que llega con el servicio dormido lo despierta; si no llega a responder a tiempo, Mercado Pago lo reintenta a los 15 minutos, y la búsqueda lo encuentra antes. La búsqueda mira hasta 3 días para atrás las reservas que esperan su seña: un pago que se hizo mientras dormía se encuentra cuando despierta (se confirma si el horario sigue libre; si no, queda para devolver, con su aviso).
- Las 750 horas gratis por mes son de toda la cuenta de Render: este servicio y `aparece-api` (si es gratis) las comparten. Dormido no gasta.
- Para usarlo con negocios de verdad, pasalo a un plan pago (USD 7 por mes, `0.5c-512mb`), que no se duerme.

## Si algo falla

- **Claude no se conecta o `/mcp` responde 421:** `RESERVAS_MCP_HOSTS` no coincide con el dominio. Va sin `https://`, sin `/mcp` y sin barra al final.
- **Mercado Pago dice que la URL de redirección no coincide:** la de *Configuración avanzada* y `MP_RESERVAS_REDIRECT_URI` tienen que ser idénticas, letra por letra, con `https://`.
- **La página de vuelta dice «No se pudo conectar»:** si en Mercado Pago está prendido PKCE, `MP_RESERVAS_PKCE` no puede ser `0` (y al revés). Si es con cuentas de prueba, revisá `MP_RESERVAS_TOKENS_DE_PRUEBA=1`. Si falta el permiso «acceso offline», prendelo y pedí un link nuevo. Si dice «Mercado Pago dio el permiso, pero no pudimos guardarlo», la base no respondió: esperá unos minutos y pedí un link nuevo.
- **«Este link ya se usó» o «Este link venció»:** pedí otro (paso 5). Cada link sirve una vez y dura 60 minutos.
- **`reservar` dice «Este negocio todavía no toma reservas con seña»:** el negocio no está conectado, falta una variable o su permiso no anda. El `aviso` del GET del paso 5 dice cuál.
- **En el demo la reserva sale sin link de pago (`link_pago: null`, «en este negocio de demostración no se cobra»):** sin `RESERVAS_DEMO_COBRA=1` la seña del demo es simulada; con `RESERVAS_DEMO_COBRA=1`, sigue simulada hasta que el demo tenga su Mercado Pago conectado y todo configurado. El `aviso` del GET del paso 5 dice qué falta.
- **El panel dice «Toma señas, pero Mercado Pago no dejó renovar el permiso…»:** mandale al negocio un link de conexión nuevo (paso 5) cuanto antes. Puede ser una de dos cosas: si venció el permiso de renovar, sigue tomando señas hasta la fecha que dice (es la de corte: el permiso vence una retención y 30 minutos después, para poder comprobar el último pago); si el dueño quitó el permiso desde su Mercado Pago, deja de cobrar en la próxima reserva con seña (esa reserva da «Este negocio todavía no toma reservas con seña» y el panel pasa a «todavía no conectó»).
- **El panel dice «el permiso de Mercado Pago venció y no se pudo renovar»:** Mercado Pago no responde o rechaza las credenciales de la aplicación. Se reintenta solo cada 2 minutos; si sigue, revisá `MP_RESERVAS_CLIENT_ID` y `MP_RESERVAS_CLIENT_SECRET`, o mandale al negocio un link nuevo.
- **El panel dice «no se puede leer con la RESERVAS_CLAVE_CIFRADO de ahora»:** cambió esa variable. Volvé a poner la de antes, o mandale un link nuevo a cada negocio.
- **El panel dice «falta configurar RESERVAS_CLAVE_CIFRADO (tiene que tener al menos 32 caracteres)»:** la variable está, pero es corta. Poné una de 32 caracteres o más.
- **El pago se hizo pero la reserva no se confirma:** esperá 2 minutos y volvé a mirarla (eso también despierta al servicio). Si sigue igual, mirá en *Logs* de Render las líneas que empiezan con «Reservas:». Un pago de prueba con `MP_RESERVAS_TOKENS_DE_PRUEBA` apagada no confirma (a propósito); tampoco uno de otro monto o de otra cuenta.
- **En el log aparece «aviso de Mercado Pago con firma inválida»:** revisá que `MP_RESERVAS_WEBHOOK_SECRET` sea la clave de *Webhooks* de **esta** aplicación. Si está bien y sigue pasando con pagos reales, puede ser que Mercado Pago no firme con esa clave los avisos de los links de pago (la doc no lo aclara): los pagos se confirman igual con la búsqueda cada 2 minutos. Avisá para decidir qué hacer.
- **La API no arranca y el log dice algo de la base:** revisá `DATABASE_URL` (la de Neon, entera).
