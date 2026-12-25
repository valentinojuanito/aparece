# Puente de reservas

«Te encuentran y te reservan»: el módulo de turnos y señas de Aparecé. Vive en la rama `puente` y todavía no está en `main`.

## Qué hace

1. Un negocio con turnos carga sus servicios, sus profesionales y su horario. Un agente de IA (Claude, ChatGPT, Gemini, por MCP) o una persona desde la web ve los horarios libres que salen de la base y reserva con esos ids.
2. Si el servicio pide seña, el link de pago se crea con el Mercado Pago **del negocio**, conectado por OAuth y con `marketplace_fee = 0`: la plata nunca pasa por Aparecé.
3. La reserva queda retenida 15 minutos y se confirma sola cuando el pago se comprueba. Lo comprueba el aviso de Mercado Pago (con la firma verificada y el pago consultado con el permiso del negocio) o una búsqueda de pagos cada 2 minutos.
4. Nunca hay dos reservas en el mismo horario: cada reserva ocupa bloques de 5 minutos con `UNIQUE(recurso_id, inicio)` en la base, en la misma transacción.
5. A quien reservó le llega por mail un código para ver y cancelar el turno, y al negocio un mail por cada turno y por cada cosa que tiene que resolver. Del cliente se guarda solo nombre, teléfono y email: nunca datos de salud.
6. Cada negocio tiene su página para compartir (`/reservar/compartir/?n=negocio`): links para Instagram, WhatsApp y el mostrador, su QR, un cartel para imprimir y una imagen para historia. Cada link lleva `via` (qr, instagram, whatsapp_link, google, link), que solo sirve para contar de dónde llegó la reserva: no cambia precios, límites ni nada del recorrido.
7. Se cuenta, sin datos personales, cuántas veces se abrió la página de un negocio y cuántas veces un agente pidió horarios (`res_contadores`), y el panel muestra por canal y `via` cuántas reservas se hicieron, se pagaron, vencieron, se cancelaron, vinieron o faltaron (esto último lo marca el panel cuando terminó el turno, con `POST /api/reservas/admin/reservas/{id}/asistencia`) (`GET /api/reservas/admin/metricas`, en JSON o en planilla CSV; `formato=csv_ar` para abrirla en un Excel en castellano). El demo y los negocios marcados como `prueba` quedan afuera salvo que se pidan.
8. Cada negocio tiene su agenda (`/reservar/agenda/?n=negocio`, día 7): los turnos de hoy y mañana con hora, servicio, profesional, estado, seña, canal y `via`, y solo la inicial del nombre. Se actualiza sola cada 15 segundos. La de un negocio real se abre con su link privado (`/reservar/agenda/?n=negocio#k=LLAVE`, que el dueño guarda en el celu) o con la clave del panel; la de los demos, sin nada. Con el link o la clave se marca quién vino o faltó, se cancela y se baja en CSV. El link abre solo la agenda de ese negocio: lo saca el panel con `POST /api/reservas/admin/negocios/{id}/agenda/link` (sacar uno nuevo invalida el anterior; `DELETE` lo borra).
9. Nombre, teléfono y email de cada persona se borran 12 meses después del turno (`retencion.py`, una vez por día, o a mano con `python -m app.reservas.retencion`). La reserva queda sin datos personales para las métricas, y el registro de la seña se conserva.

10. Un negocio real se da de alta desde una pantalla (`/admin/reservas/alta/`, con `ADMIN_CLAVE`), en tres pasos: negocio, servicios y horario. Al guardar muestra todo lo que se lleva el dueño: link de reservas, QR, link privado de su agenda, link para conectar su Mercado Pago y link para Google. Desde ahí también se edita y se desactiva. La guía para hacerlo con el dueño al lado: [`alta-negocio.md`](alta-negocio.md).
11. Desde su agenda, con su link privado, el dueño ocupa un horario que dio por WhatsApp, por teléfono o en el mostrador, cierra días y cambia su link. Un horario ocupado usa los mismos bloques que una reserva, así que nadie más lo puede reservar.
12. El dueño ve su **tasa de faltas** al final de su agenda, en «Cómo venís»: la semana del alta contra la semana 4, y al lado lo que dijo que le pasaba antes. Con menos de 10 turnos marcados en la semana dice «sin datos suficientes». También le avisa cuántos turnos de ayer quedaron sin marcar, y puede deshacer un «Vino» o «Faltó» dentro de las 24 horas.
13. En los turnos confirmados de hoy y mañana, el dueño toca **Recordar por WhatsApp** y se abre su WhatsApp con el mensaje escrito; lo manda él. El teléfono y el nombre salen solo en esa redirección. En el demo se abre sin número.
14. Los lunes puede llegarle un **resumen de su semana** por mail: reservas por origen, cuántas entraron fuera del horario del mostrador, señas cobradas, recordatorios y faltas. Sin datos de las personas. Está apagado salvo `RESERVAS_RESUMEN_SEMANAL=1`, y el dueño lo da de baja desde el mismo mail.
15. La lista de lo que falta antes de cobrarle la seña a un negocio real está en `GET /api/reservas/salud` (`habilitacion`) y en el chequeo, que termina con «Se puede habilitar: sí» o «no, faltan: …». Es para mirar: no habilita nada.
16. Cada negocio tiene su **ficha de confianza**, que un agente pide con `ver_negocio` para contarlo o compararlo con otro: barrio, matrícula (solo si Aparecé la verificó), obras sociales, política de cancelación, asistencia propia de los últimos 90 días (con 20 turnos marcados o más), desde cuándo está en la red y el primer horario libre de hoy y de mañana. No hay reseñas ni puntajes. Se carga en el alta, en «Ficha y política».
17. La **política de cancelación** está en datos (horas de aviso, si la seña se descuenta, tolerancia) y el texto lo arma el código. La persona la ve antes de reservar y de pagar, en la web y por un agente, y cada reserva guarda la versión y el texto que aceptó. La devolución de la seña no es automática: la hace el negocio.
18. La página `/reservar/?n=negocio` le sirve de **web al negocio**: presentación, horario de atención, servicios con precio, política y hasta 5 preguntas frecuentes, con su título, su descripción y su JSON-LD armados solo con datos reales. Los demos y los negocios de prueba no llevan JSON-LD y no se indexan; el puente entero sigue con `noindex` hasta que llegue a `main`.
19. Cada negocio tiene su **lista de espera**: si no hay turno, la persona se anota para un servicio y unos días, desde la página («Avisame si se libera») o por un agente (`anotar_espera`), con su nombre y su email, y la confirma con el link que le llega por mail (vale 24 horas; hasta entonces no se le ofrece nada). Cuando un horario queda libre (alguien cancela, una reserva vence sin pagarse, o el dueño libera un horario o abre un día), el sistema se lo guarda 20 minutos al primero de la lista al que le sirve y le manda un mail con el link para tomarlo. Si no lo toma, pasa al siguiente. Con seña, el turno se confirma solo con el pago verificado, como siempre. El dueño ve en la cabecera de su agenda cuántos turnos recuperó, y el panel suma esperas, ofertas, turnos recuperados y pesos de seña. Mientras `RESERVAS_SOLO_DEMO` esté cerrado, solo los demos tienen lista de espera.
20. Los horarios y los turnos pasan por una **puerta de agendas**: todos los negocios usan la agenda propia del puente, salvo que conecten otra. La primera es **Google Calendar** (24/12/2026): el dueño da permiso con un link, se elige un calendario (o uno por profesional), lo que tenga anotado ahí no se ofrece y los turnos de Aparecé le aparecen en un calendario aparte, sin ningún dato de la persona. Si Google falla o el permiso vence, el negocio queda en pausa para reservar online y se le avisa: nunca se inventan horarios. **Está apagado hasta que se carguen sus variables y todavía no se probó con un calendario real** ([`ensayo-google.md`](ensayo-google.md)). Ver [`agendas.md`](agendas.md).
21. Hay un **buscador entre negocios**: la persona (o su asistente) dice qué quiere, dónde, cuándo y hasta cuánto («limpieza dental cerca de Palermo, el jueves después de las 18, hasta $40.000») y recibe opciones de varios negocios para comparar, cada una con precio, seña, sus tres primeros horarios libres, política de cancelación, matrícula, asistencia y por qué está en ese lugar de la lista. Por un agente es la tool `buscar_turnos`; en la web, `/reservar/buscar`. El orden es fijo (cumple todo, primer horario libre, distancia, precio) y **nadie paga para salir primero**. El buscador no retiene ni reserva nada: se reserva con el camino de siempre. Si no hay nada, dice qué filtro cambiar y qué negocios tienen lista de espera; nunca inventa. Ver [`contrato-mcp.md`](contrato-mcp.md), «buscar_turnos».
22. La agenda del dueño abre con **«Hoy tenés N turnos»** y dice de dónde vino cada uno. En un negocio de demostración, además, tiene **«Dejar la demo como nueva»**, que borra lo que se probó en la charla.
23. Al terminar el alta, «Listo» muestra los **primeros pasos** con casillas (Mercado Pago, Instagram, Google, WhatsApp y el QR). Lo marcado queda solo en ese navegador.

Las reglas que no se rompen están en [`api/app/reservas/CLAUDE.md`](../../api/app/reservas/CLAUDE.md). El porqué de cada decisión está en [`decisiones.md`](decisiones.md).

## Correrlo en tu compu

**Python 3.13**, la misma versión que Render (`PYTHON_VERSION=3.13.5`) y que el CI: así lo que anda en tu compu anda allá. Con 3.11 o 3.12 también corre. La única diferencia que encontramos es que 3.11 y 3.12 no leen el punycode en mayúscula («XN--…») de los emails; el código ya lo pasa a minúscula y hay un test, pero si algo falla, probá primero con 3.13. Y **Node 22**, el del CI. Cada comando va en Linux o Mac (bash) y en Windows (PowerShell); en PowerShell, uno por línea.

**1. La API.** En una terminal, desde la carpeta del repositorio:

```bash
cd api
python3.13 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

```powershell
cd api
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Si `py -3.13` dice «No runtime installed that matches 3.13», no tenés esa versión: instalala con `py install 3.13` y volvé a crear el entorno. Si `py install` no existe, tu `py` es el lanzador viejo: bajá Python 3.13 de python.org.

Si PowerShell dice que «la ejecución de scripts está deshabilitada», corré antes `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` (vale solo para esa ventana) y volvé a activar. Con el entorno activado, el renglón empieza con `(.venv)`; en cada terminal nueva hay que volver a activarlo (desde `api`: `. .venv/bin/activate` o `.venv\Scripts\Activate.ps1`).

Para el panel de reservas (métricas, conectar Mercado Pago) copiá `api/.env.example` como `api/.env` y poné una `ADMIN_CLAVE` de 32 caracteres o más: el ejemplo dice cómo generarla en bash y en PowerShell. Sin ella, todo lo demás anda igual.

Con el entorno activado, igual en los dos:

```bash
python -m app.reservas.semilla
uvicorn app.main:app --reload --port 8000
```

La semilla carga cuatro negocios inventados, completos (ver [`demo.md`](demo.md), «Qué tiene cada demo») y con turnos ya tomados. Mira cada uno por su id: crea el que falta, completa lo que le falta al que ya estaba y no pisa lo cargado. Con eso ya andan:
- la API en `http://localhost:8000/docs`;
- el servidor MCP en `http://localhost:8000/mcp`, para probarlo con el MCP Inspector (`npx @modelcontextprotocol/inspector@latest`, ver [`contrato-mcp.md`](contrato-mcp.md)).

Sin variables de Mercado Pago la seña del demo es simulada: se reserva sin link de pago. La de la Estética Demo es simulada siempre. Sin `RESERVAS_MAIL_PROVEEDOR` no sale ningún mail.

**2. La web**, en otra terminal, desde la carpeta del repositorio. La variable va en la misma terminal que `npm run dev`:

```bash
cd web
npm ci
NEXT_PUBLIC_RESERVAS_API_URL=http://localhost:8000 npm run dev
```

```powershell
cd web
npm ci
$env:NEXT_PUBLIC_RESERVAS_API_URL = "http://localhost:8000"
npm run dev
```

Abrí `http://localhost:3000/reservar/?n=consultorio-demo`. Con `ADMIN_CLAVE` en `api/.env`, el alta de un negocio está en `http://localhost:3000/admin/reservas/alta/`. La página para compartir del demo está en `http://localhost:3000/reservar/compartir/?n=consultorio-demo`; para que el QR apunte a la dirección pública de verdad, al armar la web va `RESERVAS_WEB_URL` (ver [`deploy.md`](deploy.md), paso 8). Sin esa variable la página avisa que el QR es de prueba.

## Pruebas

Tests de la API (el puente y el resto de Aparecé). Tienen que pasar antes de cualquier PR:

Con el entorno de la API activado, desde `api` (igual en bash y en PowerShell):

```bash
pytest
```

Los del puente también contra Postgres (borra y vuelve a crear las tablas `res_*` de esa base; el nombre tiene que llevar «prueba» o «test»):

```bash
RESERVAS_TESTS_DB=postgresql://usuario:clave@localhost:5432/aparece_prueba pytest tests/reservas -q
```

```powershell
$env:RESERVAS_TESTS_DB = "postgresql://usuario:clave@localhost:5432/aparece_prueba"
pytest tests/reservas -q
```

(En PowerShell la variable queda puesta hasta que cerrás la ventana: para volver a SQLite, `Remove-Item Env:RESERVAS_TESTS_DB`.)

**Punta a punta, en tu compu.** Usa una base temporal, Mercado Pago y mail simulados, y no lee `api/.env`. Conecta el Mercado Pago del demo, reserva con seña, paga, manda el aviso firmado, espera la confirmación, lee el mail con el código y cancela con él. Termina con «OK» o dice en qué paso falló.

Desde `api`, con el entorno activado (igual en los dos):

```bash
python scripts/prueba_reserva.py --local
```

**Las pantallas `/reservar` y `/turnos`**, en un Chromium de celular con la API interceptada:

Desde `web` (igual en los dos, un comando por línea; la primera vez, además, `npx playwright install chromium`):

```bash
npm run build
npm i --no-save playwright
node scripts/probar-reservas.mjs
```

Con la API local corriendo y su `ADMIN_CLAVE`, suma la prueba de punta a punta del alta: da de alta un negocio de prueba, ocupa un horario desde su agenda y mira que no salga en `/reservar`. Las dos variables van en la misma terminal: `API_LOCAL=http://localhost:8000` y `CLAVE_PANEL` con la clave de esa API. Con las mismas dos corre el recorrido completo con el Consultorio Demo, sin interceptar nada: una persona reserva, el dueño carga las vacaciones de un profesional, el turno queda para mover, sale el aviso por WhatsApp y la persona lo pasa a otro día con el link; al final deja la demo como nueva. Para ese recorrido la API tiene que arrancar con `RESERVAS_WEB_URL=http://localhost:3000` (de ahí sale el link del aviso).

**El video del demo, en tu compu** (día 7). Con la API corriendo en `http://localhost:8000` (la semilla y uvicorn de arriba) y la web armada con `npm run build`, desde `web`:

```bash
node scripts/grabar-demo.mjs
```

Reserva *Limpieza* del Consultorio Demo desde el QR como «Juana Prueba» en un celular de 390×844 y graba la agenda mostrándola. Si la agenda que ya estaba abierta no la muestra en menos de 20 segundos, falla. Solo anda contra `localhost`. El video queda en `web/videos/`, que no va a git. La agenda muestra hoy y mañana: el sábado a la tarde el próximo horario del demo es el lunes y el script avisa que no lo graba. La CI lo corre en cada PR con `SIN_HORARIO=omitir`: esos días avisa y sigue, sin fallar. Cómo usarlo en un video o una charla: [`demo.md`](demo.md).

**Contra la API publicada en Render**, con un pago de verdad: los pasos están en [`deploy.md`](deploy.md) (paso 9).

El CI (`.github/workflows/reservas-tests.yml`) corre `pytest` contra Postgres 16, `npm run build` y la prueba de las pantallas en cada PR a `puente`.

## Mapa de archivos

**API, `api/app/reservas/`**

| Archivo | Qué hace |
| --- | --- |
| `__init__.py` | Registra el router y `/mcp` en la app de Aparecé, y arranca la tarea periódica (pagos sin aviso, permisos, mails pendientes). |
| `modelos.py` | Las tablas `res_*` (ver [`modelo-de-datos.md`](modelo-de-datos.md)). |
| `disponibilidad.py` | Horarios libres: la semana que vale ese día (o su día suelto) menos excepciones menos bloques ocupados, y solo con la turnera aprobada. |
| `reservas.py` | La máquina de estados (retener, confirmar, cancelar, vencer) y `ocupar_bloques()`. |
| `catalogo.py` | Buscar negocios y ver sus servicios. |
| `buscador.py` | El buscador entre negocios (`buscar_turnos`): filtra en la base por categoría, zona y precio, pide los horarios por la puerta de agendas a como mucho 40 negocios, ordena con el orden fijo y explica cada resultado (`por_que`). Sin resultados, sugiere qué filtro cambiar. No retiene ni reserva. |
| `pedido.py` | Lee un pedido escrito de corrido («limpieza dental en Palermo mañana a la tarde»): separa la zona, los días y las horas con listas fijas y la fecha de hoy en Buenos Aires, corrige errores de tipeo hacia palabras de las listas y no busca nada si el texto cuenta un síntoma, trae una orden o nombra un lugar de afuera. Sin IA. Cómo se mide, en [`precision.md`](precision.md). |
| `categorias.py` | Las categorías de los servicios (lista fija) y la tabla de sinónimos que entiende «limpieza», «blanqueamiento» o «depilación láser». El negocio no la puede tocar. |
| `clientes.py` | Nombre, teléfono y email del cliente, y el canal por el que llegó la reserva. |
| `accesos.py` | El código para ver y cancelar: solo se guarda su huella. |
| `pagos/` | La puerta de pagos (ver [`pagos.md`](pagos.md)): `base.py` (la interfaz), `mercadopago.py` (conexión OAuth del negocio, link de pago y firma de los avisos), `flujo.py` (reservar con seña, procesar avisos y buscar pagos) y `proveedores.py` (con cuál se cobra). |
| `agendas/` | La puerta de agendas (ver [`agendas.md`](agendas.md)): `base.py` (la interfaz), `propia.py` (la agenda del puente), `fuentes.py` (las que hay), `conexion.py` (con qué se entra, cifrado), `flujo.py` (caché, apartar, confirmar, conflictos, la pausa y la conciliación con una externa), `panel.py` (elegirla y vincular servicios) y los tres de Google Calendar: `google.py` (el adaptador), `google_api.py` (lo único que le habla a Google) y `google_conexion.py` (el permiso del dueño, elegir calendarios, desconectar y renovar los avisos). |
| `pagos_mp.py` | El nombre de antes de `pagos/`: reenvía ahí. |
| `mp_api.py` | Cliente HTTP de Mercado Pago. Solo acepta el token del negocio. |
| `cifrado.py` | Cifra los tokens de Mercado Pago de cada negocio y firma el `state` de OAuth. |
| `avisos.py` | La bandeja de salida (`res_envios`): qué mail sale, a quién y cuándo. |
| `canales.py`, `mail.py` | El canal de mail (Resend). WhatsApp se suma como otro canal. |
| `mensajes.py` | Los textos de los mails. |
| `mcp_server.py` | Las tools MCP que usan los agentes (ver [`contrato-mcp.md`](contrato-mcp.md)). |
| `rutas.py` | La API REST `/api/reservas/...`: la web, el panel con `X-Clave` y los avisos de Mercado Pago. |
| `limites.py` | Pedidos por minuto por IP y teléfonos equivocados por reserva. |
| `salud.py` | `GET /api/reservas/salud`: si la base responde y qué está configurado, solo con sí o no (público, día 6). |
| `metricas.py` | Los contadores sin datos personales (visitas y búsquedas) y las métricas del panel, en JSON y CSV. |
| `faltas.py` | La tasa de faltas por semana desde el alta, para la agenda y las métricas. Solo lee. |
| `recordar.py` | «Recordar»: arma el link de WhatsApp de un turno y anota cuándo se tocó. No manda nada. |
| `reprogramar.py` | Reprogramar en una sola operación: toma el horario nuevo, libera el viejo y pasa la seña pagada, todo en una transacción. Los dos caminos (la persona con su código, una vez y con plazo; el link que manda el negocio por WhatsApp) y «Devolver la seña». |
| `ver_telefono.py` | «Ver teléfono»: el teléfono de la persona de un turno, para el dueño, de a uno y nunca en un demo. No va en ningún mail. |
| `resumen.py` | El resumen semanal por mail al dueño: los números, cuándo toca y la baja. |
| `agenda.py` | La agenda de hoy y mañana de un negocio, sin datos de las personas, y su CSV (día 7). |
| `bloqueos.py` | Los horarios que el dueño ocupa por fuera (de a uno, o de a varios los que ya tenía dados), los días que cierra y los feriados que abre, desde su agenda. |
| `ausencias.py` | «No atiendo» y «Hoy no llego»: las ausencias del negocio o de un profesional (días enteros o unas horas, con o sin repetición), que son excepciones del mismo motor; la vista de los turnos ya dados que caen adentro y lo que el dueño elige para cada uno. Cargar una ausencia nunca cancela ni mueve un turno, y ningún aviso sale solo. Solo con la llave del dueño. |
| `demo_nueva.py` | «Dejar la demo como nueva»: borra lo que se probó en un negocio de demostración y repone su turnera, y solo ahí. |
| `feriados.py` | Los feriados nacionales de 2026 y 2027, con sus fuentes, y cuáles no atiende un negocio. |
| `alta.py` | El alta y la edición de un negocio real, y el id legible. |
| `turnera.py` | «Mis horarios»: la semana de cada profesional con «vale desde», los días sueltos, el historial de cambios, «Deshacer» y la aprobación de la primera turnera. Cambiar un horario nunca toca un turno dado. |
| `turnera_texto.py` | «Pasame tu horario»: de un texto a un borrador de turnera, con reglas fijas (sin IA), y el JSON de «Pegar turnera». No guarda nada. |
| `turnera_base.py` | Las turneras de ejemplo por rubro (odontología, estética, peluquería, kinesiología), sin precios. |
| `ficha.py` | La ficha de confianza de un negocio: lo que ve un agente (`ver_negocio`) y la web, la asistencia propia de los últimos 90 días, y lo que carga el panel (barrio, ubicación, matrícula, coberturas, política y preguntas frecuentes). |
| `espera.py` | La lista de espera: anotarse, confirmar el email, salir, a quién se le ofrece un horario que quedó libre (en orden de llegada, con `ocupar_bloques()` en la misma transacción), qué pasa cuando la oferta vence y los turnos recuperados que ve el dueño. |
| `politica.py` | La política de cancelación en datos: las versiones (`res_politicas`), las frases que arma el código y lo que queda guardado en cada reserva. |
| `listas.py` | Las listas fijas de la ficha: localidades, barrios de CABA y de La Plata, y obras sociales y prepagas. |
| `pagina.py` | Lo que la página `/reservar` de un negocio necesita para servirle de web: título, descripción, si se indexa y su JSON-LD, armado solo con datos reales. |
| `habilitacion.py` | La lista de lo que tiene que estar antes de `RESERVAS_SOLO_DEMO=0`. |
| `documentacion.py` | La página `/docs` (Swagger UI) con una versión exacta y la huella de cada archivo; saca `/redoc`. |
| `llave_agenda.py` | El link privado de la agenda del dueño: una llave por negocio (en la base, solo su huella) que abre su agenda y sus acciones, y nada más. |
| `retencion.py` | Borra nombre, teléfono y email 12 meses después del turno; la reserva y la seña quedan. |
| `textos.py` | Limpia lo que carga el negocio antes de devolvérselo a un agente. |
| `ajustes.py` | Las variables de entorno del puente. |
| `direccion.py` | La dirección pública: de `RESERVAS_WEB_URL` salen los links, la dirección de la API, los avisos de Mercado Pago, CORS y los hosts del MCP. |
| `semilla.py` | Carga los negocios de demostración: el Consultorio Demo, la Estética Demo y, para el buscador, Dental Palermo Demo y Sonrisas Belgrano Demo (cada uno por su id, sin pisar lo cargado), y sus turnos ya tomados de cada día. |

**Lo demás**

| Dónde | Qué hay |
| --- | --- |
| `api/tests/reservas/` | Los tests del puente. `mp_falso.py` y `mail_falso.py` simulan Mercado Pago y Resend, `google_falso.py` simula Google Calendar (permisos, calendarios, eventos, libre u ocupado, avisos y fallas a pedido), y `pagos_simulado.py` y `agendas_simulada.py` son un proveedor de pagos y una agenda externa que existen solo ahí: los tests nunca llaman a la red. |
| `api/scripts/prueba_reserva.py` | La prueba de punta a punta (`--local`, o `--url` contra Render). |
| `api/scripts/chequeo_render.py` | El chequeo de lo publicado, que solo lee: `/salud`, las tools de `/mcp`, los dos demos por REST, el buscador comparando los consultorios de demostración, la agenda del demo sin datos de las personas, el panel cerrado y, con `--web`, las páginas y CORS (días 6 y 7). |
| `api/scripts/respaldo.py` | Baja una copia de la base a esta computadora, solo lectura, sin mostrar la cadena de conexión. Va a `api/respaldos/`, que no va a git. |
| `web/app/admin/reservas/alta/` | El alta y la edición de un negocio real, la pantalla «Listo» y, en la misma pantalla, «Ficha y política» (`ficha.tsx`): barrio, ubicación, matrícula, coberturas, política de cancelación y preguntas frecuentes, también de los demos. La clave del panel, solo en la pestaña. |
| `web/app/reservar/` | La página para reservar (`/reservar/?n=negocio`), que también le sirve de web al negocio: presentación, horario de atención, política de cancelación y preguntas frecuentes antes de los horarios, y la política otra vez antes de pagar. El título, la descripción, el link canónico y el JSON-LD se los da la API (`…/pagina`). |
| `web/app/reservar/buscar/` | El buscador entre negocios en la web: los mismos filtros que `buscar_turnos`, mobile primero. Muestra las opciones en el orden fijo, con su porqué, y cada horario lleva a `/reservar` del negocio con ese horario elegido. Sin resultados, las sugerencias y «Avisame si se libera». No guarda nada, y lo que se escribe va en el cuerpo del pedido, no en la dirección. |
| `web/app/reservar/compartir/` | La página para compartir de cada negocio: links con su `via`, QR (PNG y SVG), cartel A5 o A6 y la imagen para historia. |
| `web/app/reservar/agenda/` | La agenda del negocio (día 7): hoy y mañana, se actualiza sola. La única pantalla del módulo que manda la clave del panel (en `X-Clave`, guardada solo en la pestaña) o la llave del link del dueño (en `X-Agenda`, leída del `#k=` del link). |
| `web/app/reservar/agenda/horarios/` | «Mis horarios» (`/reservar/agenda/horarios/?n=negocio#k=llave`): la semana de cada profesional, «Cambiar horario» con «vale desde», «Un día con otro horario», «Pasame tu horario», «Turnos que ya tenías dados» (a mano o CSV) y el historial con «Deshacer». Se abre con el link del dueño (`X-Agenda`) o con la clave del panel (`X-Clave`); nunca las dos. `profesional.tsx` y `ya-dados.tsx` no hablan con la API. |
| `web/app/reservar/agenda/ausencias/` | «No atiendo» (`/reservar/agenda/ausencias/?n=negocio#k=llave`): cargar una ausencia (quién, desde, hasta, todo el día o unas horas, si se repite y un rótulo de la lista fija), ver antes de guardar el resumen y los turnos ya dados con sus tres elecciones, y la lista de las que vienen con «Editar», «Acortar» y «Borrar». Se abre solo con el link del dueño (`X-Agenda`); la clave del panel acá no entra. `formulario.tsx`, `lista.tsx` y `turnos.tsx` no hablan con la API: los manda la página. |
| `web/app/reservar/agenda/hoy-no-llego.tsx`, `ausencias/turnos.tsx` | En la agenda del dueño: el panel de «Hoy no llego» (elegir quién y confirmar; después, los turnos de hoy por hora) y «Hay que moverlos», la lista que va arriba de todo con las tres elecciones por turno. La usa también «No atiendo». |
| `web/app/reservar/_lib/semana.tsx`, `pasame.tsx`, `csv-turnos.ts` | La semana dibujada y su editor; «Pasame tu horario» (lo usan «Mis horarios» y el alta); y el lector del CSV de turnos ya dados, que corre en el navegador y deja solo día, hora, duración y profesional (`web/scripts/probar-csv.mjs` lo prueba sin navegador). |
| `web/app/admin/reservas/turnera/` | «Cambios de los negocios»: las turneras para aprobar y lo que cambió cada negocio en 30 días, con lo raro arriba; «Aprobar» y «Deshacer». Con la clave del panel, que va solo a `/api/reservas/admin`. `_lib/entrada.tsx` es el formulario de la clave, común con el alta. |
| `web/app/reservar/avisame.tsx`, `oferta.tsx` | La lista de espera en la página del negocio: el botón «Avisame si se libera» (aparece solo cuando no hay horarios) con su formulario, y la pantalla del turno que se liberó, a la que se llega con el link del mail (`/reservar/?n=negocio#o=…&c=…`): el turno, hasta qué hora está guardado, la política de cancelación y el botón para tomarlo. |
| `web/app/reservar/espera/` | Los links de los mails de la lista de espera: confirmar el email (`#c=…`) y salir de la lista (`#k=…`). Cada uno pide tocar un botón: abrirlo no hace nada. |
| `web/app/admin/reservas/alta/primeros-pasos.tsx` | Los primeros pasos del dueño, con casillas, en «Listo». Guarda lo marcado en `localStorage` y nada más. |
| `web/app/reservar/agenda/recuperados.tsx` | Los turnos recuperados por la lista de espera, en «Cómo venís» de la agenda del dueño, al lado de la tasa de faltas. |
| `web/app/reservar/resumen/` | Dejar de recibir el resumen semanal, o volver a recibirlo. Se llega desde el mail. |
| `web/app/reservar/privacidad/` | Qué se guarda al reservar, solo lo que el código guarda de verdad. Link en el pie de `/reservar` y `/turnos`. |
| `web/app/reservar/_lib/` | Lo común de las pantallas: `diseno.css` (colores, botones, píldoras, estados), `ui.tsx` (piezas), `iconos.tsx` (íconos SVG en línea) y `api.ts` (pedidos a la API y lo que guarda el navegador). Cómo se usa: [`diseno.md`](diseno.md). |
| `web/app/turnos/` | La pantalla del turno: ver, pagar la seña, cancelar, cambiar el horario (una vez, con `otro-horario.tsx`) y la vuelta de Mercado Pago. En `cambiar/`, el link que manda el negocio cuando él no puede atender (`?n=…&r=…#t=LLAVE`): pasar el turno a otro horario o cancelarlo. Los horarios se dibujan con `web/app/reservar/_lib/horarios.tsx`, la misma pieza de `/reservar`. Sus controles: `api/tests/reservas/test_web_cambiar.py`. |
| `docs/reservas/capturas-reprogramar/` | Capturas de «Cambiar el horario» en `/turnos/` y de `/turnos/cambiar/`, en 390×844 y con datos inventados. Se regeneran con `CAPTURAS_REPROGRAMAR=/carpeta SOLO=reprogramar node scripts/probar-reservas.mjs`. |
| `web/app/_no-encontrada.tsx` | Fuera del módulo, en el 404 del sitio (`web/app/not-found.tsx`): si la dirección es de un turno (`/turnos/…`), habla del turno, y si es de un link de reservas (`/reservar/…`), de ese link, no del informe. No importa nada del módulo. |
| `web/scripts/probar-reservas.mjs` | La prueba de esas pantallas en el navegador, con la API interceptada (`SOLO=texto` corre solo las que lo tienen en el nombre; `DOMINIO=…`, las de la web compilada con un dominio propio). |
| `web/app/reservar/_lib/direccion.ts`, `mudanza.tsx` | La dirección pública en la web (la misma `RESERVAS_WEB_URL`) y el paso de los links viejos de `onrender.com` a la nueva. |
| `web/scripts/capturas-demo.mjs` | Saca las capturas de todo lo que ve el dueño en la demo, en celular y en compu, contra la API local, y falla si una pantalla tiene un texto técnico, un monto mal escrito, scroll horizontal o un botón chico. |
| `web/scripts/grabar-demo.mjs` | Graba el video del demo contra la API local y controla que la reserva llegue a la agenda en menos de 20 s (día 7). |
| `web/scripts/contraste.mjs` | Controla que los colores de `diseno.css` lleguen a 4.5:1 (3:1 los bordes de campos) y que ninguna pantalla del módulo use letra de menos de 13 px. Corre en la CI. |
| `docs/reservas/capturas/` | Las de `capturas-demo.mjs`: todas las pantallas de la demo en 390×844 y 1280×800. En `antes/`, seis de cómo estaban. |
| `docs/reservas/capturas-dia6/` | Capturas de la página para compartir, el cartel, la imagen para historia y las métricas. |
| `docs/reservas/capturas-arreglos/` | Capturas de los arreglos de la prueba en Windows: `/turnos` (seña simulada, «Con este link…», con el teléfono, 404) y `/reservar/compartir` con la dirección de prueba. |
| `docs/reservas/capturas-dia7/` | Capturas de la agenda (con y sin clave) y de los dos demos en 390×844. |
| `docs/reservas/capturas-alta/` | Capturas del alta (tres pasos y «Listo») y de la agenda del dueño con un horario ocupado, con datos inventados. |
| `docs/reservas/capturas-agenda/` | Capturas de la agenda con la tasa de faltas y con «Recordar», del alta con los campos nuevos, del mail del resumen y de la baja, con datos inventados. |
| `docs/reservas/capturas-ficha/` | Capturas de la página del negocio (presentación, política y preguntas frecuentes), de la política antes de pagar y de «Ficha y política» en el alta, con datos inventados. |
| `docs/reservas/capturas-espera/` | Capturas de la lista de espera: «Avisame si se libera», el formulario, confirmar el email, la pantalla del turno que se liberó, la baja y la agenda con los turnos recuperados, con datos inventados. |
| `docs/reservas/capturas-turnera/` | Capturas de «Mis horarios» (borrador y aprobada), «Cambiar horario», «Pasame tu horario» con su borrador, los turnos ya dados por CSV y «Cambios de los negocios», en 390×844 y con datos inventados. Se regeneran con `CAPTURAS_TURNERA=carpeta node scripts/probar-reservas.mjs`. |
| `docs/reservas/capturas-ausencias/` | Capturas de los dos botones en la agenda, «No atiendo» (cargar, el resumen con los turnos ya dados, guardada, unas horas que se repiten y «Acortar»), «Hoy no llego» y «Hay que moverlos», en 390×844 y con datos inventados. Se regeneran con `CAPTURAS_AUSENCIAS=carpeta SOLO="no atiendo" node scripts/probar-reservas.mjs` y después con `SOLO="hoy no llego"`. |
| `docs/reservas/capturas-buscar/` | Capturas del buscador en 390×844: una búsqueda con tres negocios de demostración y una sin resultados, con datos inventados. |
| `docs/reservas/capturas-diseno/` | Antes y después del diseño, en 390×844: `/reservar` (tres pasos), `/turnos`, compartir, agenda y privacidad. |
| `docs/reservas/` | Este README, `demo.md` (cómo mostrarlo en vivo y grabar el video), `guion-demo-enero.md` (la demo de 5 minutos para vender, paso por paso), `ensayo-enero.md` (ese guion probado en 390×844 el 24/12/2026), `decisiones.md`, `contrato-mcp.md` (las tools y la API REST), `modelo-de-datos.md`, `pagos.md` (la puerta de pagos y cómo se suma un proveedor), `agendas.md` (la puerta de agendas y cómo se suma una), `deploy.md` (cómo publicarlo en Render), `alta-negocio.md` (dar de alta un negocio con el dueño al lado), `ensayo-render.md` (el ensayo general en Render: qué se probó y qué dio), `ensayo-google.md` (el ensayo de Google Calendar con un calendario real, que todavía no se corrió), `precision.md` (cuánto se entiende de lo que pide una persona: el dataset, la tabla de antes y después y los errores que quedan) y `ejemplo-json-ld.json` (el JSON-LD de un negocio real inventado, tal como lo arma `pagina.py`: lo escribe un test y sirve para pasarlo por la prueba de resultados enriquecidos de Google). |

Fuera de estas carpetas, el puente toca Aparecé en dos puntos: registra sus rutas, `/mcp` y su arranque en `api/app/main.py`, y sus tablas en `api/app/db.py`.
