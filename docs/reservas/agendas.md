# La puerta de agendas

De dónde salen los horarios de un negocio y dónde se anota el turno pasan por una interfaz común (`api/app/reservas/agendas/`). Hoy hay una sola agenda, la propia del puente, y todo anda igual que antes de separarla. Sirve para que un negocio pueda seguir usando su sistema (Google Calendar, AgendaPro, DrApp…) sin tocar la máquina de estados de `reservas.py`.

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
| `fuentes.py` | Las agendas que hay y cuál usa cada negocio. Hoy, solo `propia`. |
| `conexion.py` | Con qué se entra a la agenda de un negocio, cifrado con `RESERVAS_CLAVE_CIFRADO`. |
| `flujo.py` | Lo que es igual con cualquier agenda externa: mirar horarios (con la caché), apartar, confirmar, liberar, los conflictos, los avisos y la conciliación. Con la propia no hace nada: `reservas.py` resuelve todo en su transacción, como siempre. |
| `panel.py` | Elegir la agenda, cargar la conexión y vincular servicios, con `X-Clave`. |

### La interfaz

| Método | Qué hace |
| --- | --- |
| `capacidades()` | Si permite provisionales, si manda avisos, si distingue profesionales y sus límites de uso. |
| `horarios_libres(negocio, servicio, desde, hasta, *, conexion, ahora)` | Los horarios libres, con su profesional. Si algo no se pudo leer, un error: nunca una lista a medias. |
| `apartar(reserva, *, conexion)` | Ocupa el horario mientras se espera la seña («esperando seña») y devuelve su id allá. La misma reserva dos veces da el mismo. `HorarioTomado` si lo tiene otro turno; `NoSoportado` si el sistema no permite provisionales. |
| `confirmar(id_externo, reserva, *, conexion)` | Lo deja firme. Sin id, o si lo apartado ya no está, vuelve a mirar el horario y lo anota. |
| `liberar(id_externo, *, conexion)` | Lo saca (venció la seña, se canceló, nadie tomó la oferta). Si ya no está, no es un error. |
| `cambios_desde(cursor, *, conexion)` | Turnos creados, movidos o borrados del lado del negocio. Con `None`, todos los que hay. |
| `leer_aviso(encabezados, cuerpo, *, query, ahora)` | Valida la firma y dice de qué negocio leer los cambios. No cambia nada: igual que en pagos, el aviso solo dispara una lectura. |

`agendas_simulada.py`, en `api/tests/reservas/`, es una agenda externa con latencia y fallas a pedido. Existe solo para los tests: la app no la tiene.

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

En `res_negocios`: `fuente_agenda` (`propia`), `agenda_conexion_cifrada` y `agenda_cursor`. En `res_reservas`: `id_externo_agenda`, `agenda_en_uso`, `agenda_revisar` y `sena_vista`. `res_agenda_vinculos` dice qué es allá cada servicio, y si hace falta con qué profesional. Detalle en [`modelo-de-datos.md`](modelo-de-datos.md).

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
- **Con `RESERVAS_SOLO_DEMO` en 1, un negocio real sigue con la propia** aunque tenga otra cargada: `en_uso` da `false` y no se habla con nadie.

## Sumar una agenda en 5 pasos

1. **Leer su documentación y anotar en `decisiones.md`:** con qué permiso se entra (que el negocio lo pueda quitar), si tiene provisionales, cómo se firma un aviso y sus límites. Si obliga a mandar el nombre o el teléfono de la persona, frenar: hoy no sale ninguno.
2. **El adaptador:** `agendas/<nombre>.py` con una clase que herede de `Agenda`. Tiene que dejar anotado el número de reserva en el turno: así no se anota dos veces y la conciliación reconoce lo suyo. Cada llamada, con sus reintentos, en 20 segundos como mucho.
3. **Los tests:** un servidor de mentira con `httpx.MockTransport` y un nombre más en la fixture `a` de `tests/reservas/test_puerta_de_agendas.py`. El contrato común tiene que pasar sin cambiarlo.
4. **Registrarla** en `FUENTES` (`agendas/fuentes.py`). La ruta de avisos ya está: `POST /api/reservas/agendas/<nombre>/avisos`.
5. **Probarla con el demo**, con `RESERVAS_SOLO_DEMO=1`, antes que con nadie.

## Candidatos (nada de esto está hecho)

Mirado el 23/12/2026 con un buscador: desde donde se programó esto no se podían abrir los sitios de cada uno. Lo que dice «a verificar» no lo pudimos confirmar; lo demás, releerlo en su documentación antes de empezar.

| Sistema | Qué sabemos | Provisionales | Avisos | Qué mirar antes |
| --- | --- | --- | --- | --- |
| **Google Calendar** (el siguiente) | API abierta, con OAuth del dueño. Los cambios se leen con un cursor (`syncToken`); si vence da 410 y hay que leer todo de nuevo: es `CursorVencido` | Sí: un evento marcado «esperando seña» | Sí, sin contenido: solo dicen que algo cambió. El canal vence y hay que renovarlo a mano ([doc](https://developers.google.com/workspace/calendar/api/guides/push)) | No distingue profesionales: un calendario por cada uno. No tiene una reserva atómica: hay que mirar justo antes de anotar y volver a mirar después. A verificar: cuotas, y si el permiso pide revisión de Google |
| **AgendaPro** | API pública v1 con reservas (listar, ver, crear, editar, eliminar) ([doc](https://developers.agendapro.com/reference/ver-un-local)). Viene con el plan Pro ([planes](https://agendapro.com/es-es/planes-int)). Se entra con usuario y clave (a verificar) | A verificar: si hay un estado «pendiente» que ocupe | A verificar | Si crear una reserva obliga a mandar los datos de la persona. Límites de uso |
| **DrApp / Crontu** | API pública con agenda y turnos, portal de desarrolladores, sandbox y App Store ([desarrolladores](https://developers.drapp.com.ar/)). Una clave por instalación, con permisos por partes. Los turnos se pueden pedir por fecha de cambio (`updated_after`): sirve de cursor | A verificar | Sí, de turnos creados o cancelados ([integraciones](https://www.drapp.com.ar/integraciones)). A verificar: que vayan firmados | A verificar: plan Premium, aprobación para el App Store y la relación con Crontu. Es un sistema de salud: pedir solo el permiso de agenda, nunca el de historia clínica |
| **Bewe** | API con login y webhooks (a verificar: no encontramos documentación pública) | A verificar | A verificar | Pedirles la documentación |
| **Reservo** | API cerrada, en el plan Enterprise según [un comparador](https://www.comparasoftware.com/reservo) (a verificar) | A verificar | A verificar | Pedirles la documentación y qué plan hace falta |
| **Gendu** | Sin API pública (a verificar). Sincroniza sus turnos con Google Calendar, en los planes pagos ([anuncio](https://www.gendu.com.ar/blog/informacion/kw/ahora-podes-integrar-gendu-con-google-calendar)) | No | No | Por acuerdo, o por el adaptador de Google Calendar. A verificar, y define si sirve: que lo que se anota en Google también ocupe el horario en Gendu. Si es de una sola vía, se pueden dar dos turnos a la misma hora |
| **Cal.com** | API v2 y servidor MCP propio ([doc](https://cal.com/docs/mcp-server)) | Parece que sí: reserva temporal de un horario (a verificar en la referencia) | Sí, con firma opcional HMAC-SHA256 en `x-cal-signature-256` | Poca base local |
| **Calendly** | API para agendar y webhooks, desde hace poco también en el plan gratis, con tope de 5 reservas por día ([anuncio](https://community.calendly.com/developer-faq-62/scheduling-api-post-invitees-and-webhooks-now-available-on-the-free-plan-6162)). Tiene MCP (a verificar) | A verificar | Sí. A verificar: que vayan firmados | Poca base local. Crear una reserva pide un invitado: ver si se puede sin mandar los datos de la persona |

Lo que todavía no está, porque hoy no hace falta: no hay pantalla para elegir la agenda (se carga con `X-Clave` por la API), ni conexión con OAuth (la conexión son campos que carga Aparecé). Google Calendar necesita esa segunda: va en su PR.
