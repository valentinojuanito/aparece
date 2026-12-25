# La puerta de agendas

De dónde salen los horarios de un negocio y dónde se anota el turno pasan por una interfaz común (`api/app/reservas/agendas/`). Hay dos: la propia del puente, que es la de todos mientras no se conecte otra, y **Google Calendar** (24/12/2026), que está apagada hasta que se carguen sus variables. Sirve para que un negocio pueda seguir usando su sistema (Google Calendar, AgendaPro, DrApp…) sin tocar la máquina de estados de `reservas.py`.

## La regla de oro

- **El puente es el dueño de la reserva:** seña, estados, códigos, mails y métricas.
- **La agenda externa es la dueña de qué horarios están ocupados.**
- **Ninguna reserva se confirma sin pago verificado,** venga de donde venga el horario.

De ahí sale lo demás:

- Una agenda externa solo puede **sacar** horarios, nunca agregar: se ofrece lo que da el motor del puente (reglas, días cerrados, bloqueos, sus reservas) y además está libre afuera.
- `res_bloques` sigue decidiendo entre dos reservas del puente (regla 2). La agenda externa decide contra los turnos que el negocio dio por su lado.
- Hacia afuera no va ningún dato de la persona: solo el número de reserva, el servicio, el profesional y la hora. De afuera se leen horarios e ids; nunca títulos, notas ni nombres (regla 3).
- Si la agenda no contesta, se dice. Nunca se inventan horarios ni se cae a la agenda propia.

## Cómo está armado

| Archivo (`api/app/reservas/agendas/`) | Qué hace |
| --- | --- |
| `base.py` | La interfaz (`Agenda`), sus tipos y sus errores. No sabe de ningún sistema. |
| `propia.py` | La agenda del puente detrás de la misma interfaz. |
| `fuentes.py` | Las agendas que hay (`propia` y `google`), cuáles están disponibles en esta instalación y cuál usa cada negocio. |
| `conexion.py` | Con qué se entra a la agenda de un negocio, cifrado con `RESERVAS_CLAVE_CIFRADO`. |
| `flujo.py` | Lo que es igual con cualquier agenda externa: mirar horarios (con la caché), apartar, confirmar, liberar, los conflictos, los avisos y la conciliación. Con la propia no hace nada: `reservas.py` resuelve todo en su transacción, como siempre. |
| `panel.py` | Elegir la agenda, cargar la conexión y vincular servicios, con `X-Clave`. |
| `google.py` | El adaptador de Google Calendar: horarios libres, apartar, confirmar, liberar, cambios y avisos. |
| `google_api.py` | Lo único que le habla a Google (el único archivo de `agendas/` que importa `httpx`): tokens, reintentos, límite de uso y tope de tiempo. |
| `google_conexion.py` | El permiso del dueño (OAuth con `state` de un solo uso y PKCE), elegir calendarios, desconectar y renovar los avisos. |

### La interfaz

| Método | Qué hace |
| --- | --- |
| `disponible()` | Si esta instalación la puede usar. La propia, siempre; Google, solo con sus variables cargadas. |
| `se_conecta_aparte` | `True` si la conexión la da el dueño con su propio botón (Google). Esas no se cargan por `PUT …/agenda/fuente`. |
| `capacidades()` | Si permite provisionales, si manda avisos, si distingue profesionales y sus límites de uso. |
| `horarios_libres(negocio, servicio, desde, hasta, *, conexion, ahora)` | Los horarios libres, con su profesional. Si algo no se pudo leer, un error: nunca una lista a medias. |
| `apartar(reserva, *, conexion)` | Ocupa el horario mientras se espera la seña («esperando seña») y devuelve su id allá. La misma reserva dos veces da el mismo. `HorarioTomado` si lo tiene otro turno; `NoSoportado` si el sistema no permite provisionales. |
| `confirmar(id_externo, reserva, *, conexion)` | Lo deja firme. Sin id, o si lo apartado ya no está, vuelve a mirar el horario y lo anota. |
| `liberar(id_externo, *, conexion)` | Lo saca (venció la seña, se canceló, nadie tomó la oferta). Si ya no está, no es un error. |
| `cambios_desde(cursor, *, conexion)` | Turnos creados, movidos o borrados del lado del negocio. Con `None`, todos los que hay. `otros` dice que cambió algo que no es un turno del puente (lo ocupado en el calendario del dueño): alcanza para tirar la caché. |
| `leer_aviso(encabezados, cuerpo, *, query, ahora)` | Valida la firma y dice de qué negocio leer los cambios. No cambia nada: igual que en pagos, el aviso solo dispara una lectura. |

Los errores que importan: `AgendaCaida` (no contestó o no se pudo leer: nunca se ofrece nada), `AgendaSinPermiso` (el negocio le quitó el permiso, o venció: es una `AgendaCaida` que además pone al negocio en pausa en el momento), `HorarioTomado`, `CursorVencido` y `FaltaConfigurar` (faltan variables: solo dice los nombres).

`agendas_simulada.py`, en `api/tests/reservas/`, es una agenda externa con latencia y fallas a pedido. Existe solo para los tests: la app no la tiene. `google_falso.py`, al lado, es un Google de mentira: los tests de Google hablan solo con él.

## Qué pasa en cada momento con una agenda externa

| Momento | Qué se hace |
| --- | --- |
| Ver horarios | Se pregunta afuera y se cruza con lo del puente. Se guarda 60 segundos, por negocio, servicio y día, en la memoria del proceso. Se borra al apartar, confirmar o liberar, y cuando la conciliación encuentra cambios. Los errores no se guardan. |
| La agenda no contesta | `ver_horarios` devuelve la lista vacía y un aviso que lo dice. `reservar` y `anotar_espera` dan un error y no dejan nada hecho. |
| No permite provisionales | Los horarios salen con el aviso «sujetos a confirmación», y al reservar se vuelve a leer. |
| Reservar con seña | Se retiene acá y se aparta allá. Si allá lo tomaron, es «ese horario ya no está libre» y se suelta lo de acá. |
| Reservar sin seña | Se retiene acá hasta 3 minutos, se anota firme allá y recién entonces se confirma. |
| Llega el pago | Con el pago ya verificado: se guarda el lugar, se confirma allá y después acá. |
| El horario ya no está | Estado `conflicto` (abajo). |
| La agenda no contesta con la seña paga | La reserva **no** se confirma ni se pierde: se le guarda el lugar, deja de mostrar el link de pago y se reintenta cada 2 minutos. |
| Vence, se cancela o nadie toma la oferta | Se libera afuera. Si no contesta, lo termina la conciliación: la cancelación vale igual. |
| Oferta de la lista de espera | Se aparta antes de mandar el mail. Sin poder apartarla no sale ningún mail y la persona sigue en su lugar. |

### La pausa (24/12/2026)

Cuando la agenda externa falla de forma que no se arregla reintentando, el negocio queda **en pausa para reservar online**. Vale para cualquier agenda externa, no solo para Google.

| Qué pasó | Cuándo entra en pausa | Aviso al dueño | Cómo sale |
| --- | --- | --- | --- |
| El permiso venció o lo quitaron (`sin_permiso`) | En la primera conciliación que lo ve | «Tus reservas online están en pausa: hay que volver a conectar tu agenda» | Cuando el dueño vuelve a dar el permiso, o desconecta |
| No responde (`sin_respuesta`) | Cuando las conciliaciones llevan 10 minutos seguidos sin poder leerla | «Tus reservas online están en pausa: tu agenda no responde» | Sola: la primera conciliación que vuelve a leer la saca y le avisa («Tus reservas online volvieron a andar») |

- **En pausa no se ofrece ningún horario y no se reserva.** `ver_horarios` devuelve la lista vacía con el aviso «No pudimos consultar la agenda del negocio…», sin preguntarle nada a la agenda. Nunca se inventan horarios ni se usa la agenda propia en su lugar.
- **Los turnos ya dados siguen en pie.** Una seña que entra con la agenda en pausa espera, como siempre que la agenda no contesta.
- **Una falla suelta no es pausa:** antes de los 10 minutos el negocio ya no ofrece horarios (cada consulta falla y lo dice), pero no se le escribe al dueño por un corte de un minuto.
- **Un aviso por pausa, no uno por conciliación.** Si pasa de «no responde» a «sin permiso», se avisa de nuevo, porque ahí sí tiene que hacer algo.
- **Los avisos siguen las reglas de mails de siempre:** al email del negocio, sin datos de ninguna persona, y con `RESERVAS_SOLO_DEMO` en 1 un negocio de prueba no recibe ninguno (queda `sin_destino`). Un aviso de pausa que todavía no salió cuando la pausa terminó, no sale.
- El panel lo muestra: `pausa` en `GET …/agenda/fuente` y en `GET …/agenda/google`.

### Estado `conflicto`

Se pagó la seña y en la agenda del negocio el horario ya era de otro turno. La reserva pasa de `retenida` (o `vencida`) a `conflicto` y no sale más de ahí:

- No se confirma y suelta sus bloques. El pago queda en `res_pagos` como `pago_sin_turno`: no suma en las señas cobradas.
- El negocio recibe un aviso (`conflicto`) por mail y en el panel, y lo ve en su agenda como «Horario ocupado: sin turno».
- La persona recibe un mail que lo explica, y su pantalla del turno lo dice sin ofrecerle pagar de nuevo.
- **La seña la devuelve el negocio** desde su Mercado Pago, o acuerda otro horario. Es la regla de siempre: Aparecé no puede devolver.

Si el horario lo tomó otra reserva **del puente** (un pago que llega tarde), sigue siendo `pago_sin_turno`, como antes.

### La conciliación

Cada 4 minutos (la tarea de la app pasa cada 2 y concilia cuando pasaron 4 o más desde la última), por cada negocio con una agenda externa en uso:

1. Deshace las ofertas de la lista de espera que quedaron a medias (se cortó el proceso antes de apartarlas y de avisar) y libera afuera lo de las reservas que vencieron o se cancelaron.
2. Lee los cambios. Un turno del puente que desapareció o se movió queda **para revisar**: un aviso al negocio, una marca en su agenda, y nada más. Nunca se cancela solo. Si vuelve a su lugar, la marca se va. De cada turno vale cómo quedó, no los pasos del medio.
3. Anota las confirmadas que todavía no están afuera (por ejemplo, las de antes de conectarla). La que choca, o la de un servicio sin vincular, queda para revisar y no frena a las demás.
4. Si algo cambió, el horario que se liberó pasa por la lista de espera como cualquier otro.

Si el negocio vuelve a anotar a mano un turno marcado, la marca queda hasta que pase el turno: ese turno nuevo no trae el número de la reserva y podría ser de otra persona a la misma hora. El mail se lo dice.

## Qué se guarda

En `res_negocios`: `fuente_agenda` (`propia` o `google`), `agenda_conexion_cifrada`, `agenda_cursor` y, para la pausa, `agenda_falla_desde`, `agenda_pausa` y `agenda_pausa_motivo`. `res_conexiones_agenda` guarda los links de conexión de un solo uso y `res_agenda_canales`, los canales de avisos abiertos en la agenda de afuera. En `res_reservas`: `id_externo_agenda`, `agenda_en_uso`, `agenda_revisar` y `sena_vista`. `res_agenda_vinculos` dice qué es allá cada servicio, y si hace falta con qué profesional. Detalle en [`modelo-de-datos.md`](modelo-de-datos.md).

## Conectar un negocio

Con `X-Clave`, `PUT /api/reservas/admin/negocios/{id}/agenda/fuente`:

```json
{"fuente": "nombre", "conexion": {"campo": "valor"},
 "vinculos": [{"servicio_id": "…", "recurso_id": null, "id_externo": "…"}]}
```

- `GET` en la misma dirección dice cuál usa, si está conectada, qué servicios faltan vincular y cuántos turnos hay para revisar. La conexión no vuelve nunca, ni siquiera en un error.
- Un servicio sin vincular no se puede reservar.
- **Volver a `propia` se puede siempre,** también con la externa caída. Los turnos siguen en pie en el puente; lo que quedó anotado allá no se borra.
- Para pasar de una externa a otra con turnos por venir, primero se vuelve a la propia.
- Al cargar una conexión nueva, la conciliación reconoce cada turno por su número de reserva, o lo anota si es otra cuenta.
- Mientras se está anotando un turno no se cambia: responde 409 y se prueba en un par de minutos.
- **Con `RESERVAS_SOLO_DEMO` en 1, un negocio real sigue con la propia** aunque tenga otra cargada: `en_uso` da `false` y no se habla con nadie. Los demos y los negocios marcados «de prueba» sí la usan (desde el 24/12/2026: lo pidió Valentino para poder ensayar Google Calendar con el candado puesto).
- **Google Calendar no se carga por acá:** responde 422. El permiso lo da el dueño con su link (abajo).

## Google Calendar (24/12/2026, rama `puente-google`)

**Está construido y probado contra un Google simulado. Todavía no se probó con un calendario de verdad:** lo que falta está en [`ensayo-google.md`](ensayo-google.md), y la guía para prenderlo, en [`deploy.md`](deploy.md) (paso 18).

### Apagado por defecto

Sin `GOOGLE_RESERVAS_CLIENT_ID`, `GOOGLE_RESERVAS_CLIENT_SECRET`, `GOOGLE_RESERVAS_REDIRECT_URI` y `RESERVAS_CLAVE_CIFRADO`, todo sigue como antes:

- `google` no figura entre las agendas del panel y el bloque «Conectar su Google Calendar» no se muestra.
- `GET …/agenda/google` responde `disponible: false`; pedir el link, ver o elegir calendarios, 503 con el nombre de la variable que falta (nunca un valor); la vuelta de Google, 503; los avisos, 404.
- Desconectar anda siempre: es la salida.

Con las variables cargadas y `RESERVAS_SOLO_DEMO` en 1, **solo conectan los demos y los negocios de prueba.** Uno real recibe 409.

### Qué permisos se piden

Los tres más chicos que alcanzan, y ninguno deja leer los eventos del dueño:

| Permiso (`https://www.googleapis.com/auth/…`) | Para qué | Qué deja hacer |
| --- | --- | --- |
| `calendar.freebusy` | Saber cuándo está ocupado | Ver libre u ocupado. No ve títulos, invitados ni notas |
| `calendar.calendarlist.readonly` | Mostrar la lista para elegir | Ver los nombres de sus calendarios |
| `calendar.app.created` | Anotar los turnos | Crear calendarios propios y manejar **solo** esos: no toca ningún calendario que ya existía |

Con eso, **el puente escribe en un calendario aparte, «Turnos de Aparecé»**, que crea al conectar y que el dueño ve junto a los suyos. De los calendarios del dueño solo se pregunta si están ocupados. Cuáles son sensibles y qué pide la verificación de Google: [`decisiones.md`](decisiones.md), «Google Calendar».

### Conectar

1. En el panel (`/admin/reservas/alta`, en la ficha del negocio): **Pedir el link**. `POST …/agenda/google/conexion`, con `X-Clave`. El link vence en una hora y sirve una sola vez.
2. El dueño lo abre, entra a su cuenta de Google y acepta los tres permisos. Google lo devuelve a `…/api/reservas/agendas/google/oauth/vuelta`, que canjea el permiso, crea «Turnos de Aparecé» y guarda todo cifrado. **El negocio sigue con la agenda de Aparecé** hasta el paso 3.
3. En el panel: **Elegir calendario**. `GET …/agenda/google/calendarios` trae los suyos (sin el de Aparecé) y `PUT` guarda la elección: `{"calendario": "…"}` (uno para todo el negocio) o `{"por_recurso": {"<profesional>": "…"}}` (uno por profesional). Recién ahí pasa a `google`.
4. **Desconectar**: `DELETE …/agenda/google`. Vuelve a la propia, borra el permiso y los canales de la base, y después le avisa a Google (corta los canales y anula el permiso). Si Google no contesta, se desconecta igual. Sin las variables de Google también anula el permiso; los canales vencen solos.

- El `state` del link va firmado, atado al negocio, con vencimiento y de un solo uso; el canje usa PKCE (S256). Un link pedido de nuevo anula el anterior.
- El permiso de Google (`refresh_token`) se guarda cifrado con `RESERVAS_CLAVE_CIFRADO`. El de corta duración vive solo en la memoria del proceso. Ninguno sale en una respuesta, en un log ni en una dirección, y el registro de accesos tapa lo que viene después del `?` en la vuelta.
- Si al dueño le faltó tildar un permiso, no se guarda nada y la página se lo dice.
- **Volver a conectar con la misma cuenta** sigue con los mismos calendarios y el mismo «Turnos de Aparecé». **Con otra cuenta** (ya no se ven los calendarios elegidos), el negocio vuelve a la agenda de Aparecé hasta que se elija de nuevo.
- **Después de desconectar,** al conectar de nuevo se busca en la cuenta un «Turnos de Aparecé» que este permiso pueda leer y se sigue con ese; si no hay, se crea. Uno con ese nombre hecho a mano por el dueño no se puede leer con estos permisos, así que no se toma.
- Con «uno por profesional», **el profesional sin calendario no se ofrece** (`sin_calendario` en el estado), y sus turnos ya confirmados quedan para revisar, como los de un servicio sin vincular. Un servicio cargado después toma los mismos calendarios solo, en menos de 5 minutos.

### Qué hace con cada cosa

| Momento | En Google |
| --- | --- |
| Ver horarios | Los de atención del puente, menos lo ocupado en el calendario elegido (`freeBusy`) y menos los turnos de «Turnos de Aparecé». Si Google no contesta, o contesta a medias, no se ofrece nada |
| Apartar | Un evento **«Turno (esperando seña)»** en «Turnos de Aparecé» |
| Confirmar | El mismo evento pasa a **«Turno: SERVICIO»** |
| Liberar | Se borra. Si ya no estaba, no es un error |
| Repetir un pedido | No duplica: el evento se busca por el número de reserva, y se crea con un id que sale de ese número (dos pedidos a la vez chocan en Google y queda uno). Si ese id ya se usó (venció la seña y después se pagó), se crea con otro, sin reintentar: si la respuesta se corta, la vuelta siguiente lo encuentra por el número de reserva |
| Mirar justo antes de anotar | Sí, y de nuevo justo después: Google no tiene una reserva atómica. Si en el medio apareció algo, se borra lo anotado y es «ese horario ya no está libre» |

**Qué lleva el evento:** el servicio, el número de reserva y la hora. En la descripción, «Reserva N de Aparecé. Quién es y cómo avisarle, en tu agenda de Aparecé.» **Nunca el nombre, el teléfono, el mail ni notas de la persona;** tampoco invitados, y Google no le manda mails a nadie por estos eventos.

- Un evento de todo el día ocupa todo el día, salvo que el dueño lo haya marcado «disponible». Los eventos repetidos y los de otra zona horaria ocupan según lo que dice Google: el puente no calcula repeticiones.
- **Límite de uso:** si Google dice que se pasó (429 o 403 por cuota), se espera un segundo y se reintenta una vez; si sigue, no se le pregunta nada por 30 segundos y mientras tanto no se ofrece nada. No pone al negocio en pausa.
- **Si no se pudo leer** (Google no contesta, o cualquier otra falla que no sea el permiso), por 15 segundos no se le vuelve a preguntar por ese negocio al mirar horarios (`flujo.SEGUNDOS_SIN_MIRAR`): los pedidos que lleguen en ese rato responden enseguida «no se pudo mirar» y no ofrecen nada. Es de cualquier agenda externa, no solo de Google. Y mientras una lectura está en curso, solo 3 pedidos esperan a la vez a la agenda de un mismo negocio (`flujo.LECTURAS_A_LA_VEZ`): el que sigue responde «no se pudo mirar» sin esperar. Reservar y confirmar no pasan por este freno: ahí siempre se le pregunta a la agenda.
- **Una respuesta de ocupado/libre sin la lista de ocupado** de un calendario se toma como falla, no como «todo libre».
- **Un 403 del proyecto de Aparecé** (la API de Calendar apagada en la consola, la facturación) no es un permiso perdido: se trata como «Google no responde». Cualquier otro 403 sí pone al negocio en pausa por permiso.
- Cada llamada, con sus reintentos, termina en menos de 20 segundos.

### Los cambios hechos en Google

- **En «Turnos de Aparecé»:** Google avisa al momento (`POST /api/reservas/agendas/google/avisos`). El aviso no trae contenido: solo dispara la conciliación de ese negocio. Lleva una ficha firmada por canal; uno falso responde 401 y no dispara nada, y uno repetido no cambia nada. Los canales vencen a los 7 días: la tarea de siempre los pide de nuevo cuando les quedan menos de 2, y si no puede, reintenta cada 30 minutos.
- **En los calendarios del dueño:** Google no deja pedir avisos con estos permisos. Lo que el dueño anota ahí se ve al minuto (la caché dura 60 segundos) y la conciliación compara una huella de lo ocupado para tirar la caché antes. Antes de anotar cualquier turno se vuelve a mirar siempre.
- **Los avisos pueden no llegar:** por eso la conciliación corre igual cada 4 minutos, con o sin canal.
- Un turno del puente borrado o movido en Google queda **para revisar**, como con cualquier agenda. Nunca se cancela solo.

### Límites conocidos

- **Si el dueño copia a mano un turno de Aparecé en su calendario elegido** mientras se espera la seña, al pagar ese horario se ve ocupado y la reserva termina en `conflicto`. La pantalla de conexión dice que los turnos de Aparecé le aparecen en un calendario aparte.
- **Después de elegir calendarios, los turnos confirmados de antes** se anotan en Google en la conciliación siguiente (hasta 4 minutos), no al instante.
- **Si se sacan las variables con un negocio conectado,** ese negocio no vuelve solo a la agenda propia: deja de ofrecer horarios hasta que se lo desconecte. Volver solo sería ofrecer horarios sin mirar su calendario.
- **Un negocio real con Google no existe todavía:** hace falta `RESERVAS_SOLO_DEMO=0` y, para más de 100 cuentas o para que el permiso no venza a los 7 días, publicar la aplicación en Google (ver `deploy.md`).

## Sumar una agenda en 5 pasos

1. **Leer su documentación y anotar en `decisiones.md`:** con qué permiso se entra (que el negocio lo pueda quitar), si tiene provisionales, cómo se firma un aviso y sus límites. Si obliga a mandar el nombre o el teléfono de la persona, frenar: hoy no sale ninguno.
2. **El adaptador:** `agendas/<nombre>.py` con una clase que herede de `Agenda`. Tiene que dejar anotado el número de reserva en el turno: así no se anota dos veces y la conciliación reconoce lo suyo. Cada llamada, con sus reintentos, en 20 segundos como mucho.
3. **Los tests:** un servidor de mentira con `httpx.MockTransport` y un nombre más en la fixture `a` de `tests/reservas/test_puerta_de_agendas.py`. El contrato común tiene que pasar sin cambiarlo.
4. **Registrarla** en `FUENTES` (`agendas/fuentes.py`). La ruta de avisos ya está: `POST /api/reservas/agendas/<nombre>/avisos`.
5. **Probarla con el demo**, con `RESERVAS_SOLO_DEMO=1`, antes que con nadie.

## Candidatos (salvo Google Calendar, nada de esto está hecho)

Mirado el 23/12/2026 con un buscador: desde donde se programó esto no se podían abrir los sitios de cada uno. Lo que dice «a verificar» no lo pudimos confirmar; lo demás, releerlo en su documentación antes de empezar.

| Sistema | Qué sabemos | Provisionales | Avisos | Qué mirar antes |
| --- | --- | --- | --- | --- |
| **Google Calendar** | **Hecho el 24/12/2026** (arriba). Falta el ensayo con un calendario real | Sí | Sí, solo del calendario propio | [`ensayo-google.md`](ensayo-google.md) |
| **AgendaPro** | API pública v1 con reservas (listar, ver, crear, editar, eliminar) ([doc](https://developers.agendapro.com/reference/ver-un-local)). Viene con el plan Pro ([planes](https://agendapro.com/es-es/planes-int)). Se entra con usuario y clave (a verificar) | A verificar: si hay un estado «pendiente» que ocupe | A verificar | Si crear una reserva obliga a mandar los datos de la persona. Límites de uso |
| **DrApp / Crontu** | API pública con agenda y turnos, portal de desarrolladores, sandbox y App Store ([desarrolladores](https://developers.drapp.com.ar/)). Una clave por instalación, con permisos por partes. Los turnos se pueden pedir por fecha de cambio (`updated_after`): sirve de cursor | A verificar | Sí, de turnos creados o cancelados ([integraciones](https://www.drapp.com.ar/integraciones)). A verificar: que vayan firmados | A verificar: plan Premium, aprobación para el App Store y la relación con Crontu. Es un sistema de salud: pedir solo el permiso de agenda, nunca el de historia clínica |
| **Bewe** | API con login y webhooks (a verificar: no encontramos documentación pública) | A verificar | A verificar | Pedirles la documentación |
| **Reservo** | API cerrada, en el plan Enterprise según [un comparador](https://www.comparasoftware.com/reservo) (a verificar) | A verificar | A verificar | Pedirles la documentación y qué plan hace falta |
| **Gendu** | Sin API pública (a verificar). Sincroniza sus turnos con Google Calendar, en los planes pagos ([anuncio](https://www.gendu.com.ar/blog/informacion/kw/ahora-podes-integrar-gendu-con-google-calendar)) | No | No | Por acuerdo, o por el adaptador de Google Calendar. A verificar, y define si sirve: que lo que se anota en Google también ocupe el horario en Gendu. Si es de una sola vía, se pueden dar dos turnos a la misma hora |
| **Cal.com** | API v2 y servidor MCP propio ([doc](https://cal.com/docs/mcp-server)) | Parece que sí: reserva temporal de un horario (a verificar en la referencia) | Sí, con firma opcional HMAC-SHA256 en `x-cal-signature-256` | Poca base local |
| **Calendly** | API para agendar y webhooks, desde hace poco también en el plan gratis, con tope de 5 reservas por día ([anuncio](https://community.calendly.com/developer-faq-62/scheduling-api-post-invitees-and-webhooks-now-available-on-the-free-plan-6162)). Tiene MCP (a verificar) | A verificar | Sí. A verificar: que vayan firmados | Poca base local. Crear una reserva pide un invitado: ver si se puede sin mandar los datos de la persona |

Lo que todavía no está, porque hoy no hace falta: para las agendas que no son Google no hay pantalla (se cargan con `X-Clave` por la API).
