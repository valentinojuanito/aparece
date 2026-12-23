# Ensayo general en Render

El puente de reservas publicado en Render y probado de punta a punta, hasta la primera seña pagada con plata real. Los pasos son los de [`deploy.md`](deploy.md); acá queda qué se probó y qué dio cada cosa.

Sin datos personales: no hay nombres, mails, teléfonos ni ids de cuentas de Mercado Pago. Tampoco claves: van solo en los paneles.

**Estado: terminado.** Se hizo el sábado 19/12/2026 (pasos B.1 a B.8) y el domingo 20/12/2026 (pasos B.9 a B.11). Dio bien todo menos ChatGPT (B.8) y las cuentas de prueba de Mercado Pago (B.9), que no se pudieron probar. La seña real (B.10) dio bien entera. `RESERVAS_SOLO_DEMO` quedó en `1`.

## Cómo se hizo

- Los paneles (Render, Neon, Mercado Pago, Resend, Claude, ChatGPT) los manejó Valentino, de a un paso. El asistente guió y no vio ningún panel ni ninguna clave.
- El chequeo (`api/scripts/chequeo_render.py`) y las pruebas del límite por IP las corrió el asistente desde su sesión. Al principio esa sesión no llegaba a `onrender.com`; Valentino aprobó sumar la dirección de la API a lo que la sesión puede abrir.
- Código de partida: `puente` en `4a3bb0e` (PR 13). En el paso B.3 entró el arreglo del límite por IP (PR 14, `88a3e54`), mergeado a `puente` en medio del ensayo porque Render publica desde esa rama. No se tocaron `aparece-api`, `aparece-web`, `render.yaml` ni `main`.

## Antes de empezar

| Qué | Resultado |
| --- | --- |
| `pytest` entero con SQLite | ✔ 1532 pasan |
| `pytest` entero con Postgres 16 local | ✔ 1532 pasan |
| `npm run build` | ✔ |

## Al terminar

| Qué | Resultado |
| --- | --- |
| `pytest` entero con SQLite | ✔ 1548 pasan (16 más: los del límite por IP en Render, PR 14) |
| `pytest` entero con Postgres 16 local | ✔ 1548 pasan |
| `npm run build` | ✔ |
| `chequeo_render.py` contra Render, con `--web` | ✔ «Todo bien.» Commit publicado: `88a3e54` |

## Los pasos del ensayo

| Paso | Qué | Resultado |
| --- | --- | --- |
| B.1 | Las dos claves inventadas (`ADMIN_CLAVE` y `RESERVAS_CLAVE_CIFRADO`), en el gestor de contraseñas | ✔ |
| B.2 | Base en Neon: proyecto `aparece-reservas`, Postgres 16, US East 1, conexión directa (sin `-pooler`) | ✔ |
| B.3 | `aparece-reservas-api` en Render desde `puente`, con `RESERVAS_SOLO_DEMO=1`. Primer deploy en 1 minuto y medio; chequeo en ✔, salvo mails y Mercado Pago, que todavía no se cargaron | ✔ |
| B.3 | El límite por IP ve la IP de cada cliente y no la del proxy de Render | ✔ después del arreglo (PR 14). Antes: cada IP tenía su balde, pero un `X-Forwarded-For` inventado lo esquivaba (ver «Qué falló») |
| B.4 | `aparece-reservas-web` (Static Site desde `puente`, primer deploy en 53 segundos), con `X-Robots-Tag: noindex`; `RESERVAS_WEB_URL` y `CORS_ORIGINS` en la API. Sin `NEXT_PUBLIC_RESERVAS_WEB_PUBLICA`: los QR son de prueba. El chequeo con `--web` da ✔ en las cuatro páginas y en CORS | ✔ |
| B.5 | Resend con el remitente de prueba y `RESERVAS_DEMO_EMAIL`. Desde el celular: Limpieza en el Consultorio Demo, «Reserva de prueba registrada», dos mails «[Prueba]» en menos de un minuto; el botón del mail abre `/turnos`, se cancela, «Turno cancelado» y llegan los otros dos mails. Los links del mail pasan por Resend (ver «Qué falló») | ✔ |
| B.6 | Aplicación de Mercado Pago: credenciales de producción, URL de redirección idéntica, PKCE, los tres permisos y Webhooks (eventos *Pagos* y *Vinculación de aplicaciones*) con su clave secreta; `MP_RESERVAS_CUENTAS_DE_APARECE` con el User ID. El chequeo dice «Mercado Pago está configurado» y *Simular* respondió 200 | ✔ |
| B.7 | Conector en Claude (sin inicio de sesión, seis tools). Turno de Limpieza en el Consultorio Demo para el lunes a la mañana: Claude avisó que es un negocio de demostración, ofreció solo horarios de la tool, dijo «reserva de prueba registrada» y no preguntó el motivo. En la base, `origen` = `claude` y `estado` = `confirmada`. Sin mails, como corresponde: se reservó con un mail que no es `RESERVAS_DEMO_EMAIL` | ✔ |
| B.8 | ChatGPT: reserva con origen `chatgpt` (15 minutos como máximo) | ✘ no se pudo probar: la cuenta no tiene dónde sumar un conector propio (ver «Lo que dijo ChatGPT») |
| B.9 | Cuentas de prueba de Mercado Pago (30 minutos como máximo) | ✘ se cortó en el checkout de prueba de Mercado Pago, antes de pagar. Anduvo hasta ahí: conexión de la cuenta Vendedor, reserva desde Claude y link de pago (ver «Qué falló») |
| B.10 | Seña real chica ($500): dos señas pagadas, una desde Claude y otra desde la web. Confirmación por el aviso de Mercado Pago en 1 segundo, sin «firma inválida»; plata en la cuenta de la persona de confianza; mail con el link; «Los mails salen.»; `/turnos` cambia sola; una reserva sin pagar vence y libera el horario; cancelación con el código y devolución (ver «La seña real») | ✔ |
| B.11 | El demo queda conectado a esa cuenta, con `RESERVAS_DEMO_COBRA=1` y la seña de la Consulta en $500, para grabar el video. `RESERVAS_SOLO_DEMO` sigue en `1` | ✔ |

## La seña real (B.10)

Domingo 20/12/2026 a la noche. Todo lo que se miró dio bien. El demo se conectó con la cuenta de Mercado Pago de una persona de confianza (ni la de quien pagó, ni la de Aparecé, ni la dueña de la aplicación), después de desconectar la cuenta Vendedor de prueba del paso B.9, que no tenía links de pago abiertos. Seña de la Consulta del demo: $500. Sin `MP_RESERVAS_TOKENS_DE_PRUEBA`.

### Primera seña: reserva desde Claude, sin email

| Qué se miró | Resultado |
| --- | --- |
| Claude avisa que el negocio es de demostración y entrega el link de pago | ✔ Además avisó solo que el link podía cobrar de verdad aunque el turno fuera de prueba |
| El pago se aprueba | ✔ $500, con plata en cuenta de Mercado Pago desde el celular; 43 segundos después de crear la reserva |
| La reserva pasa a `confirmada` sin que nadie la toque | ✔ **1 segundo** después de que Mercado Pago aprobó el pago |
| Quién la confirmó | ✔ El aviso de Mercado Pago (`payment.created`, resultado `confirmada`). La búsqueda de pagos no hizo falta. Cinco segundos después llegó `payment.updated` y quedó `ya_registrado`: el mismo pago no se registró dos veces |
| La plata aparece en la cuenta de la persona de confianza | ✔ Figura como venta de $500 en su cuenta y como compra en la de quien pagó. Mercado Pago le descuenta su comisión (quedan $478,49) y la libera a los 18 días |
| El log de Render (*Logs*, última hora, mirado después de esta seña) | ✔ Ninguna línea con «firma inválida». Se miró esa sola vez. Los avisos de después (la segunda seña y la devolución) figuran procesados en `res_eventos_mp`, que guarda solo los avisos con la firma válida |
| Mail de confirmación con el link, y `/turnos` | No se pudo mirar con esta reserva: se hizo sin email (ver abajo) |

**Por qué se hizo sin email.** En el demo, `ver_servicios` dice `avisa_por_mail: false` (el demo le escribe solo a `RESERVAS_DEMO_EMAIL` y no promete mails: `decisiones.md`), así que Claude dijo que no hacía falta dejar el email. La guía del ensayo tenía que avisar que hay que dárselo igual. Y el link de `/turnos` no lo entrega el agente: llega solo en el mail, con la reserva ya confirmada. Para ver la pantalla cambiar sola hay que reservar desde la web. Anotado en `deploy.md`, paso 9.

### Segunda seña: reserva desde la web, con el mail del demo

Otra Consulta, reservada en `/reservar` desde la compu con `RESERVAS_DEMO_EMAIL` y pagada desde el celular abriendo el link del turno.

| Qué se miró | Resultado |
| --- | --- |
| `/turnos` dice «Esperando el pago de la seña» y, al pagar en otro aparato, pasa sola a «Reserva de prueba registrada» | ✔ Sin recargar. En el demo dice eso y no «Turno confirmado»: gana `decisiones.md` |
| La reserva pasa a `confirmada` | ✔ Otra vez por el aviso `payment.created`, 50 segundos después de crear la reserva |
| Llega el mail de confirmación con el link | ✔ Dos mails «[Prueba]» (persona y negocio), enviados menos de un segundo después de la confirmación |
| El panel de envíos (`/api/reservas/admin/envios`) | ✔ «Los mails salen.» Los dos de esta reserva, `enviado` al primer intento. Los de la primera seña, `sin_destino`, como corresponde a una reserva sin el mail del demo |

### Cancelación y devolución

| Qué se miró | Resultado |
| --- | --- |
| Cancelar la reserva paga con el botón del mail | ✔ «Turno cancelado», con la seña como «$500 (pagada)» |
| Mails de cancelación | ✔ Dos, en menos de un minuto. El de la persona dice que la seña está en la cuenta del negocio y que la devolución se arregla con el negocio. El del negocio dice que la devuelve desde su Mercado Pago («Aparecé no mueve plata»), con el teléfono tapado y «Reservó por: web» |
| La devolución, hecha por la persona de confianza desde su Mercado Pago | ✔ Devolvió los $500 enteros: Mercado Pago también devuelve su comisión. La venta pasó a «Devuelto» |
| El sistema anota la devolución | ✔ El aviso `payment.updated` dejó el pago en `devuelto`. Dos avisos repetidos de la misma devolución quedaron como `no_aprobado:refunded`, sin cambiar nada. Para una reserva ya cancelada está decidido que no salga mail al negocio; no se miró la casilla después de la devolución |

La seña de la primera reserva (la de Claude) quedó sin devolver esa noche: la devuelve la misma persona cuando quiera, y el sistema lo anota solo.

### Una reserva que se deja vencer

Una tercera Consulta, reservada desde la web y sin pagar.

| Qué se miró | Resultado |
| --- | --- |
| El horario deja de ofrecerse mientras está retenida | ✔ `ver_horarios` dejó de dar ese horario con esa profesional apenas se reservó |
| Vence sola a los 15 minutos y libera el horario | ✔ Vencía a las 22:41:07; el horario volvió a ofrecerse en la mirada de las 22:41:36 (se miró cada 30 segundos) |
| La pantalla `/turnos`, abierta y sin recargar | ✔ Pasó sola de «Esperando el pago de la seña» a «La reserva venció»: dice que la seña no se pagó a tiempo, que el horario quedó libre y ofrece elegir otro |
| La reserva del paso B.9, que tampoco se pagó | ✔ Figura `vencida` en la base |

### Lo que no se probó en B.10

- **El pago con tarjeta.** La primera seña se pagó con plata en cuenta de Mercado Pago; de la segunda no se anotó el medio de pago. En una reserva hecha desde la web, con tarjeta de crédito Mercado Pago vuelve solo a `/turnos` al aprobar; eso no se miró.
- **Si llega algún mail cuando una reserva vence.** No tiene que llegar ninguno, pero no se miró la casilla.
- **Un aviso que llega con la API dormida.** La API estuvo despierta toda la prueba. En el plan gratis se duerme a los 15 minutos sin visitas.

## Qué falló y cómo se arregló

### El formulario de Render no era el de `deploy.md` (B.3)

El campo *Start Command* viene con un comando de ejemplo que hay que borrar, *Instance Type* ahora se llama *Compute*, las variables se cargan en el mismo formulario y *Health Check Path* está bajo *Advanced*. Corregido en `deploy.md`, paso 2.

### *Headers* del Static Site no está en *Settings* (B.4)

Tiene su propio lugar en el menú de la izquierda, y los campos se llaman *Request Path*, *Header Name* y *Header Value*, con un ejemplo en gris que no es una regla cargada. Corregido en `deploy.md`, paso 8.

### Los mails del remitente de prueba salen con los links cambiados (B.5)

El botón «Ver o cancelar el turno» de los mails del demo pasa por `resend-clicks.com`: es el seguimiento de clics de Resend, que en el dominio de prueba `resend.dev` no se puede apagar. `deploy.md` daba a entender que con el remitente de prueba no había nada que mirar. No se arregla hoy: el demo sigue con el remitente de prueba. Para un negocio real hace falta el dominio propio, donde el seguimiento viene apagado, y mirar el botón del primer mail (ver «Qué queda para habilitar negocios reales»). Anotado en `deploy.md`, paso 7, y en [`decisiones.md`](decisiones.md), «Ensayo en Render».

### `deploy.md` no dejaba claro cuándo manda mails una reserva del demo (B.7)

Decía que los mails del negocio salían siempre y los de la persona solo con `RESERVAS_DEMO_EMAIL`. El código no manda ninguno de los dos si la reserva se hizo con otro mail, y está bien así. Corregido en `deploy.md`, paso 3. También se sumó que el conector de Claude queda *Not connected* hasta tocar *Connect* (paso 6).

### Las cuentas de prueba de Mercado Pago no dejaron pagar (B.9)

Con `MP_RESERVAS_TOKENS_DE_PRUEBA=1` y `RESERVAS_DEMO_COBRA=1`:

| Paso | Resultado |
| --- | --- |
| Conectar la cuenta Vendedor de prueba al Consultorio Demo | ✔ «Mercado Pago conectado» |
| Reservar una Consulta desde Claude | ✔ Reserva retenida, con link de pago por $5.000 |
| Abrir el link y entrar con la cuenta Comprador de prueba | ✘ El checkout de prueba (`sandbox.mercadopago.com.ar`) dice «Seguimos resolviendo el problema. Volvé más tarde, disculpas por la demora.», con un código que empieza con `COW00` |
| Abrir el link de nuevo y pagar con tarjeta de prueba, sin entrar con una cuenta | ✘ «Algo salió mal... Una de las partes con la que intentás hacer el pago es de prueba.» |

El error es de Mercado Pago: Aparecé creó la preferencia y entregó el link. Con el Comprador de prueba el checkout falla, y sin él Mercado Pago no deja pagarle a un Vendedor de prueba. Se cortó ahí, como preveía `deploy.md` («la doc no garantiza que el recorrido de marketplace ande entero con cuentas de prueba»), y se pasó al pago real. La reserva quedó retenida y venció sola. No se cambió código.

### El límite por IP se esquivaba con un `X-Forwarded-For` inventado (B.3)

La pregunta era si en Render todos comparten la IP del proxy. No: cada IP tiene su balde. Pero apareció otra cosa.

Pruebas contra `GET /api/reservas/salud` (120 lecturas por minuto por IP), todas con `curl` desde la sesión del asistente, que sale a internet por una docena de IP distintas:

| Prueba | Resultado |
| --- | --- |
| 135 pedidos por una sola conexión (una sola IP) | Entran 120; del 121 en adelante, 429 con `Retry-After` |
| En ese mismo minuto, pedidos desde otras IP | 200: cada IP tiene su balde |
| La IP que ya recibía 429, con `X-Forwarded-For: 1.2.3.4` | **200: el límite se esquiva** |
| 121 pedidos con `X-Forwarded-For: 5.6.7.8` | Entran 120 y el 121 recibe 429: cada valor inventado tiene su propio balde |
| `X-Forwarded-For: 5.6.7.8, 9.9.9.9` con el balde de 5.6.7.8 gastado | 429: vale lo primero de la lista, que es lo que escribe el cliente |
| `X-Forwarded-For: abc` | Balde propio: ni siquiera hace falta una IP |
| `CF-Connecting-IP: 1.2.3.4` | 403 de Cloudflare: esa cabecera no se puede inventar |

- **Por qué:** en Render la conexión le llega a la app desde `127.0.0.1`, uvicorn confía en esa dirección y reemplaza la IP de la conexión por la de `X-Forwarded-For`, que en Render trae lo primero que escribió el cliente. `FORWARDED_ALLOW_IPS` no estaba cargada: no hizo falta para que pasara.
- **Qué se podía hacer:** saltearse el límite por IP, o gastarle el balde a otra IP. No daba acceso a nada.
- **El arreglo** (`api/app/reservas/limites.py`, con sus tests): en Render la IP es la de `CF-Connecting-IP`, que anota Cloudflare. El detalle está en [`decisiones.md`](decisiones.md), «Ensayo en Render».

Las mismas pruebas con el arreglo publicado (`88a3e54`, PR 14):

| Prueba | Resultado |
| --- | --- |
| 121 pedidos por una sola conexión (una sola IP) | Entran 120 y el 121 recibe 429 |
| Esa IP, con `X-Forwarded-For` inventado: una IP, dos IP, una cadena con Cloudflare y una interna, «abc», una IP interna, `127.0.0.1` | 429 en todos: ya no se esquiva |
| Esa IP, con `True-Client-IP`, `X-Real-IP` o `Forwarded` inventados | 429 |
| En ese mismo minuto, 10 pedidos por conexiones nuevas | 9 entran y 1 recibe 429: le tocó salir por la misma IP que ya había gastado su balde |
| `CF-Connecting-IP: 1.2.3.4` | 403 de Cloudflare, como antes |

Con esto queda confirmado que Render le pasa `CF-Connecting-IP` a la app, que no estaba en su documentación.

## Lo que dijo ChatGPT

Nada: no llegó a mostrar un cartel. En la configuración de la cuenta, que no tiene plan Pro, no apareció el «Modo desarrollador» ni ninguna opción para sumar un conector MCP propio, así que no hay texto exacto para anotar. La dirección `/mcp` no se llegó a cargar y no hay ninguna reserva con origen `chatgpt`.

No frena el ensayo. Queda sin probar con ChatGPT de verdad: lo que se sabe de cómo se porta sale de las pruebas con subagentes de [`contrato-mcp.md`](contrato-mcp.md).

## Volver el demo a seña simulada (después de grabar el video)

Así quedó el demo al terminar el ensayo: conectado a la cuenta de Mercado Pago de la persona de confianza, con `RESERVAS_DEMO_COBRA=1` y la Consulta con seña de $500. **Mientras esté así, cualquiera que reserve una Consulta en el Consultorio Demo recibe un link que cobra $500 de verdad en esa cuenta.** Claude lo avisa antes de reservar y la web muestra la seña sin «(simulada)», pero conviene volverlo a simulado apenas esté grabado el video.

Tres pasos, cuando no haya señas en curso (los mismos de [`demo.md`](demo.md), «Volver el demo a seña simulada»):

1. **Desconectar la cuenta.** En `/docs` de la API, **DELETE** `/api/reservas/admin/negocios/consultorio-demo/mercadopago` con la `ADMIN_CLAVE`. Tiene que decir `"conectado": false`. Si el `aviso` dice que quedó una seña con el link abierto, esperar hasta la hora que dice.
2. **Sacar `RESERVAS_DEMO_COBRA`** en Render, servicio `aparece-reservas-api`, *Environment*; *Save and deploy*.
3. **Volver la seña a $5.000.** Desde la rama `puente-pulido-demo` se hace sola: al arrancar sin `RESERVAS_DEMO_COBRA`, la semilla repone una seña de $500. Para comprobarlo o si quedó otro monto, en Neon, *SQL Editor*: `UPDATE res_servicios SET sena = 5000 WHERE id = 'demo-consulta';`

Para comprobarlo: el chequeo tiene que decir «El demo cobra de verdad: no» y la página para reservar, «seña $5.000 (simulada)».

Dos cosas más, fuera del sistema: la persona de confianza puede quitarle el permiso a la aplicación desde su Mercado Pago (*Seguridad* > *Aplicaciones conectadas*), y le queda por devolver la seña de la primera reserva y las que se paguen al grabar el video.

## Qué queda para habilitar negocios reales

Todo B.10 dio bien, así que la regla de [`decisiones.md`](decisiones.md) cambió: un negocio real cobra y recibe mails cuando `RESERVAS_SOLO_DEMO=0`, con remitente de dominio verificado en Resend y la API en un plan pago de Render que no se duerme. **`RESERVAS_SOLO_DEMO` sigue en `1`: lo cambia Valentino, el día que él decida.** Ninguno de estos pasos pide saber Python:

1. **Un dominio propio en Resend.** En Resend, *Domains* > *Add Domain*, cargar los registros DNS que muestra donde está registrado el dominio y esperar a que diga *Verified*. Después, en Render, cambiar `RESERVAS_MAIL_REMITENTE` por una dirección de ese dominio. Hacer una reserva de prueba en el demo y mirar adónde apunta el botón «Ver o cancelar el turno» del mail: tiene que ir directo a la web, no a `resend-clicks.com` (`deploy.md`, paso 7).
2. **La API en un plan pago de Render.** En el servicio `aparece-reservas-api`, *Settings* > *Instance Type*, pasar de *Free* al plan pago más chico (USD 7 por mes). Así no se duerme: los avisos de Mercado Pago entran al instante y la búsqueda de pagos corre siempre.
3. **Abrir el interruptor.** En Render, *Environment*, poner `RESERVAS_SOLO_DEMO` en `0`; *Save and deploy*. Correr el chequeo: tiene que decir que el interruptor está abierto y seguir todo en ✔.

Con eso, un negocio real ya puede cobrar y recibir mails. Falta cargarlo: hoy se carga a mano en Neon y se le manda su link para conectar Mercado Pago (`deploy.md`, paso 5) y el link privado de su agenda (paso 11). Antes de abrir conviene volver el demo a seña simulada.

## Para el Prompt 7

Lo que el ensayo dejó a la vista y no se resolvió:

- **ChatGPT sigue sin probar.** Hace falta una cuenta que deje sumar un conector MCP propio.
- **Las cuentas de prueba de Mercado Pago no sirven para este recorrido.** Conviene sacarlas de `deploy.md` como camino principal y dejar el pago real chico, que anduvo a la primera.
- **En el demo, el agente dice que no hace falta dejar el email.** Es lo decidido (`avisa_por_mail: false`), pero quien prueba se queda sin mail y sin código si no insiste. Decidir si el demo lo dice de otra forma. Para el video: darle a Claude el mail de `RESERVAS_DEMO_EMAIL`.
- **Quien reserva por un agente sin dejar email no tiene cómo cancelar.** Puede ver la reserva con el número y el teléfono, pero cancelar pide el código, que llega solo por mail. En un negocio real el agente pide el email; mirar que el texto lo deje claro.
- **El código todavía dice «hasta la prueba real».** El texto del panel con el interruptor cerrado (`SOLO_DEMO`, en `pagos_mp.py`), el encabezado de `test_solo_demo.py` y tres comentarios.
- **El remitente de prueba de Resend cambia los links de los mails.** Se arregla con el dominio propio (paso 1 de arriba).
- **El plan gratis se duerme.** Al despertar, la búsqueda de pagos tarda unos 3 minutos en dar su primera vuelta, y no se probó un aviso de Mercado Pago que llegue con la API dormida.
- **Las llamadas de Claude salen de las direcciones de Anthropic.** Con el límite por IP, todas las personas que reservan por Claude comparten los mismos baldes. No molestó en el ensayo; hay que mirarlo cuando haya uso real.
- **La comisión de Mercado Pago.** El negocio recibe la seña menos la comisión (4,3% con la plata a los 18 días; más si la quiere antes). Los textos para negocios no lo dicen.
- **Los avisos repetidos de una devolución quedan como `no_aprobado:refunded`.** No cambian nada, pero el nombre confunde al leer `res_eventos_mp`.
- **El pago con tarjeta no se probó**, ni la vuelta automática de Mercado Pago a `/turnos`.
