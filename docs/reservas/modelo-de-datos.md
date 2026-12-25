# Modelo de datos del puente de reservas

Las tablas viven en `api/app/reservas/modelos.py`, todas empiezan con `res_` y se crean solas con `db.iniciar()` (`create_all`), como las demás. No tienen relación con las otras tablas de Aparecé: el módulo se puede separar. Sus clases heredan de `modelos.Base`, una base propia que comparte las tablas con la de Aparecé pero no los nombres de clase (cobros también tiene un `Pago`).

```
res_negocios ─┬─ res_recursos ─┬── res_reglas        (la semana, con «vale desde» y «vale hasta»)
              │                └── res_dias_sueltos  (un día puntual con otro horario)
              ├─ res_cambios_turnera (el historial de cambios de horarios, para «Deshacer»)
              ├─ res_servicios ─── res_agenda_vinculos (qué es ese servicio en la agenda externa)
              ├─ res_excepciones (de todo el negocio o de un recurso)
              ├─ res_feriados_abiertos (los feriados nacionales que sí atiende)
              ├─ res_reservas ─┬─ res_bloques   (5 minutos de un recurso)
              │                ├─ res_pagos
              │                └─ res_accesos   (huellas de los códigos para ver y cancelar)
              ├─ res_bloqueos ─── res_bloques   (horarios que el dueño dio por fuera)
              ├─ res_espera ───── res_reservas  (la lista de espera; el turno que se le ofrece lleva espera_id)
              │                    res_espera_codigos  (huellas de los links para confirmar el email; sin clave foránea)
              ├─ res_conexiones_mp (links para conectar su Mercado Pago)
              ├─ res_avisos        (lo que el negocio tiene que saber o hacer)
              ├─ res_envios        (mails para mandar: la bandeja de salida)
              └─ res_contadores    (visitas y búsquedas por día: solo números)
res_eventos_mp (avisos de Mercado Pago)
```

**La turnera (rama `puente-turnera`):** `res_dias_sueltos` y `res_cambios_turnera` son nuevas y las crea `create_all`. Hay tres columnas nuevas en tablas que ya existían: `res_negocios.turnera_estado` (nace en `aprobada`: ningún negocio deja de ofrecer turnos), `res_reglas.vale_desde` y `res_reglas.vale_hasta` (vacías: la regla vale siempre, como hasta ahora). Las agrega `db.iniciar()` al arrancar. No hay que tocar nada en Neon.

**Puerta de agendas (rama `puente-agendas`):** `res_agenda_vinculos` es nueva y la crea `create_all`. Hay siete columnas nuevas en tablas que ya existían: en `res_negocios`, `fuente_agenda`, `agenda_conexion_cifrada` y `agenda_cursor`; en `res_reservas`, `id_externo_agenda`, `agenda_en_uso`, `agenda_revisar` y `sena_vista`. Las agrega `db.iniciar()` al arrancar, y correrlo de nuevo no cambia nada. Los negocios que ya estaban quedan con la agenda propia. No hay que tocar nada en Neon.

**Google Calendar (rama `puente-google`):** `res_conexiones_agenda` y `res_agenda_canales` son nuevas y las crea `create_all`. Hay tres columnas nuevas en `res_negocios`: `agenda_falla_desde`, `agenda_pausa` y `agenda_pausa_motivo`. Las agrega `db.iniciar()` al arrancar, y correrlo de nuevo no cambia nada. Los negocios que ya estaban quedan como estaban. No hay que tocar nada en Neon.

**Lista de espera (rama `puente-espera`):** `res_espera` es nueva y `create_all` la crea sola. Hay una columna nueva en una tabla que ya existía, `res_reservas.espera_id`, con su índice `ix_res_reservas_espera_id`: los agrega `db.iniciar()` al arrancar, y correrlo de nuevo no cambia nada. No hay que tocar nada en Neon.

**Confirmar el email (rama `puente-espera-seguridad`):** `res_espera_codigos` es nueva y la crea `create_all`. `db.iniciar()` agrega `res_espera.pendiente_hasta`, `res_espera.confirmada` y `res_envios.espera_id` (con el índice `ix_res_envios_espera_id`), y suma `pendiente` a los estados que acepta `ck_res_espera_estado`: en Postgres cambia el CHECK; en SQLite rehace la tabla, porque no deja cambiarlo. Correrlo de nuevo no cambia nada. Las esperas que ya estaban quedan como estaban, con `pendiente_hasta` vacío. No hay que tocar nada en Neon.

**«Recordar» (rama `puente-recordar`):** una columna nueva, `res_reservas.recordatorio_abierto`. La agrega `db.iniciar()` al arrancar. No hay que tocar nada en Neon.

**Faltas y resumen semanal (rama `puente-agenda`):** ninguna tabla nueva. Hay ocho columnas nuevas en tablas que ya existían: en `res_negocios`, `faltas_de_cada_10`, `mostrador_desde`, `mostrador_hasta`, `mostrador_dias`, `resumen_llave` y `resumen_baja`; en `res_reservas`, `asistencia_marcada` y `asistencia_deshecha`. Las agrega `db.iniciar()` al arrancar, y correrlo de nuevo no cambia nada. No hay que tocar nada en Neon.

**Alta y agenda del dueño (rama `puente-alta`):** `res_bloqueos` es nueva. Hay tres columnas nuevas en tablas que ya existían: `res_negocios.direccion_publica`, `res_reservas.servicio_nombre` y `res_bloques.bloqueo_id`. Además `res_bloques.reserva_id` pasó a aceptar vacío, con la validación `ck_res_bloques_de_uno`. Todo lo hace `db.iniciar()` al arrancar, y correrlo de nuevo no cambia nada. No hay que tocar nada en Neon.

**Día 6:** `res_contadores` es nueva y `create_all` la crea sola. Además hay tres columnas nuevas en tablas que ya existían: `res_reservas.via`, `res_reservas.confirmada_en` y `res_negocios.prueba`. Como `create_all` no agrega columnas a una tabla que ya está, las agrega `db._migrar()`, que corre sola al arrancar la API (después de `create_all`): solo agrega lo que falta, nunca borra ni cambia nada, y correrla de nuevo no hace nada. No hay que tocar nada en Neon.

`res_accesos` y `res_envios` son del día 4. Como las del día 3, `create_all` las crea solas en una base que ya tiene las demás: el día 4 no le agregó columnas a ninguna tabla que ya existía, así que no hace falta migración.

`res_conexiones_mp` y `res_avisos` son del día 3. `create_all` las crea solas en una base que ya tiene las demás: no hace falta migración (el día 3 no le agregó columnas a ninguna tabla que ya existía). Como no hay nada desplegado, `res_conexiones_mp` nace con su columna `pkce`; si alguien ya la hubiera creado sin ella, hay que agregarla a mano (ver decisiones.md, «Límites conocidos»).

## Cómo se leen las horas

- Un instante (cuándo empieza un turno, cuándo vence una retención) se guarda en UTC y vuelve siempre con zona UTC. Lo hace el tipo `FechaUTC`, que además rechaza horas sin zona. Hace falta porque SQLite solo no guarda la zona.
- Lo que es del negocio (su horario semanal) y lo que ve una persona o un agente va en hora de `America/Argentina/Buenos_Aires`.
- La plata va en pesos enteros, sin centavos.
- Los ids son textos cortos, como en el resto de Aparecé: letras sin acento, números, guion y guion bajo, hasta 32 caracteres. Los arma el sistema, no el negocio. El Consultorio Demo usa ids fijos y legibles (`consultorio-demo`, `demo-consulta`).

## Tablas

### res_negocios: el negocio que da turnos

| Columna | Qué guarda |
| --- | --- |
| `nombre`, `rubro`, `zona` | Como en el resto de Aparecé (`zona` es el barrio o la ciudad). |
| `direccion`, `telefono`, `email` | Datos comerciales que el negocio publica: para decirle al cliente dónde es y para avisarle al negocio. Desde el día 4, `telefono` sale en `ver_servicios` y en cada reserva (para que la persona se comunique, por ejemplo para cancelar sin el código), y a `email` le llegan los avisos por mail (también es el «responder a» de los mails a la persona). |
| `direccion_publica` | `false` si el negocio no quiere que se vea su dirección: no sale en la web, ni en las tools, ni en los mails. `true` por defecto. |
| `grilla_minutos` | Cada cuántos minutos puede empezar un turno (30 por defecto, múltiplo de 5). |
| `activo` | Si está dado de baja, no se muestra. |
| `demo` | Negocio inventado para probar. Se avisa en cada respuesta. |
| `prueba` | (Día 6.) Negocio real que está probando (por ejemplo, el de un amigo antes de pagar). Anda igual que cualquiera; sus números quedan afuera de las métricas, como los del demo, salvo que se pidan con `incluir_demo=1`. `false` por defecto; se marca a mano: `UPDATE res_negocios SET prueba = true WHERE id = '…';`. |
| `atiende_feriados` | «Atiende los feriados». `false` por defecto: no se ofrecen turnos en los feriados nacionales, salvo los que estén en `res_feriados_abiertos`. Se cambia desde el alta y la edición. |
| `mp_user_id` | La cuenta de Mercado Pago del negocio (su número de usuario). Se guarda al conectar y es el cobrador que tiene que figurar en cada pago para confirmar una reserva. Desconectar no la borra: sirve para reconocer pagos que entren después. |
| `mp_access_token_cifrado`, `mp_refresh_token_cifrado` | El permiso del negocio (OAuth), cifrado con `RESERVAS_CLAVE_CIFRADO` (Fernet, con una clave derivada para este uso). Sin `RESERVAS_CLAVE_CIFRADO` no se puede guardar ni leer. Nunca salen en logs ni en respuestas. Desconectar, o que Mercado Pago no renueve el permiso cuando el token ya venció, los borra. Si Mercado Pago no deja renovar pero el access token todavía vale, se borra solo el refresh (queda vacío) y se sigue cobrando hasta `mp_token_vence`: el negocio tiene que volver a conectar antes. Para cobrar alcanza con el access token y el `mp_user_id`; además tiene que poder leerse con la `RESERVAS_CLAVE_CIFRADO` de ahora y no estar vencido. |
| `mp_token_vence` | Cuándo vence el access token (Mercado Pago lo da por 180 días). Se renueva solo cuando le quedan menos de 30. |
| `fuente_agenda` | (Puerta de agendas.) De dónde salen sus horarios: `propia` (por defecto) o el nombre de una agenda externa (hoy, `google`). Con `RESERVAS_SOLO_DEMO` cerrado, un negocio real (ni demo ni de prueba) usa la propia aunque diga otra cosa. Ver [`agendas.md`](agendas.md). |
| `agenda_conexion_cifrada` | (Puerta de agendas.) Con qué se entra a su agenda externa, cifrado con `RESERVAS_CLAVE_CIFRADO` (con una clave derivada distinta de la de los tokens de Mercado Pago). Nunca sale en logs ni en respuestas. Con Google Calendar: el permiso renovable del dueño y el id del calendario «Turnos de Aparecé». Puede estar cargada con `fuente_agenda` en `propia`: el dueño ya dio el permiso y falta elegir el calendario. |
| `agenda_cursor` | (Puerta de agendas.) Hasta dónde se leyeron los cambios de la agenda externa. Lo da ella. |
| `agenda_falla_desde` | (Pausa.) Desde cuándo la conciliación no puede leer la agenda externa. Vacía si la última lectura anduvo. |
| `agenda_pausa`, `agenda_pausa_motivo` | (Pausa.) Desde cuándo el negocio está en pausa para reservar online, y por qué: `sin_permiso` (el permiso venció o lo quitaron) o `sin_respuesta` (10 minutos seguidos sin poder leerla). En pausa no se ofrecen horarios ni se reserva; los turnos ya dados siguen. Se limpian cuando la agenda vuelve a leerse, al volver a conectar o al cambiar de agenda. |
| `faltas_de_cada_10` | De cada 10 turnos, a cuántos le faltaban antes de empezar, según el dueño (0 a 10). Es lo que dijo, no un dato medido: se muestra aparte de la tasa. Vacía si no lo dijo. |
| `mostrador_desde`, `mostrador_hasta`, `mostrador_dias` | Cuándo hay alguien para atender el teléfono: minutos desde la medianoche (540 y 1140) y días (`01234`, 0 es lunes). Solo para contar en el resumen semanal; no cambia cuándo hay turnos. |
| `resumen_llave` | La llave del link para dejar de recibir el resumen semanal. Se guarda tal cual porque cada mail la vuelve a llevar; no abre nada más. Vacía hasta el primer resumen. |
| `resumen_baja` | Cuándo el dueño dejó de recibir el resumen. Vacía: lo recibe. |
| `localidad`, `barrio` | (Ficha.) Dónde queda, con ids de dos listas fijas (`listas.py`): `caba` o `la-plata`, y uno de sus barrios (`tolosa`, `palermo`…). Lo que no es de la lista no se guarda. Vacías si no se cargó: ahí se sigue mostrando `zona`. |
| `lat`, `lng` | (Ficha.) La ubicación, **redondeada a 3 decimales al guardar** (unos 100 metros): la exacta no se guarda nunca. Van las dos o ninguna, y dentro de la Argentina. No salen por ninguna tool ni por la web: son para calcular la distancia en el buscador entre negocios (mejora 2). |
| `matricula` | (Ficha.) El número de matrícula que cargó el negocio. Hacia afuera sale solo si está verificada. |
| `matricula_verificada`, `matricula_verificada_en` | (Ficha.) `true`, y cuándo, cuando Aparecé comprobó la matrícula. La cambia solo el panel con `X-Clave`, por una ruta aparte de la ficha (`POST …/matricula-verificada`); si el negocio cambia el número, vuelve a `false`. Un negocio de demostración no se verifica. |
| `coberturas` | (Ficha.) Obras sociales y prepagas con las que trabaja: ids de una lista fija (`particular`, `ioma`, `osde`…), separados por coma, en el orden de la lista. |

La **fecha de alta en la red** es `creado`: no hay una columna aparte.

### res_recursos: lo que se reserva

Un profesional, un sillón, una cancha (`tipo`). Cada recurso tiene su agenda. `orden` decide en qué orden se muestran; `activo` los saca sin borrarlos.

### res_servicios: lo que se puede pedir

| Columna | Qué guarda |
| --- | --- |
| `nombre`, `descripcion` | Los carga el negocio. Se limpian antes de devolverlos a un agente. |
| `duracion_minutos` | Lo que dura el turno (múltiplo de 5). |
| `buffer_minutos` | Tiempo libre después de cada turno (limpiar, preparar). No se le muestra al cliente. |
| `precio` | En pesos. Vacío = el negocio no lo publica. |
| `sena` | En pesos. 0 = se reserva sin pagar. |
| `categoria` | *(Rama `puente-buscar`.)* De una lista fija: `odontologia`, `estetica`, `kinesiologia`, `nutricion`, `peluqueria`, `barberia`, `veterinaria` u `otro`. Vacía = vale el rubro del negocio. Es para el buscador entre negocios (`buscar_turnos`). Columna nueva: la agrega `db._migrar_reservas` en una base que ya existía. |
| `activo`, `orden` | Como en los recursos. |

Hoy todos los recursos activos del negocio hacen todos sus servicios.

### res_reglas: el horario semanal de cada recurso

`dia` (0 = lunes … 6 = domingo), `desde` y `hasta` en minutos desde la medianoche de Buenos Aires (540 = 9:00, 1080 = 18:00, 1440 = fin del día). Varias reglas el mismo día son un horario cortado.

`vale_desde` y `vale_hasta` (fechas de Buenos Aires, las dos incluidas; vacías = sin límite) dicen entre qué días vale la regla. Así se carga un cambio «desde el jueves»: las reglas de hoy terminan el miércoles y las nuevas empiezan el jueves. Las reglas viejas no se borran hasta el próximo cambio de ese profesional. Quien lea reglas para mostrar «el horario de hoy» filtra con `disponibilidad.vigentes(hoy)`.

### res_dias_sueltos: un día puntual con otro horario

`recurso_id`, `dia` (fecha de Buenos Aires), `desde` y `hasta` en minutos. Varias filas el mismo día son un horario cortado. Ese día, para ese recurso, **reemplaza** a la semana: sirve para un martes con otro horario y para abrir un sábado que no se atiende nunca. Un día suelto en un feriado nacional lo abre para ese recurso. Una excepción (ausencia) le gana.

### res_cambios_turnera: el historial de «Mis horarios»

Una fila por cambio: `quien` (`dueno` o `aparece`), `tipo` (`semana`, `dia_suelto`, `dia_suelto_quitado`, `deshizo`, `confirmo`, `aprobo`), `resumen` (lo arma el código: «Dra. Paz: lunes de 9 a 13»), `antes` (JSON con las reglas y los días sueltos de ese profesional antes del cambio, para deshacer), `raro` (códigos fijos: `sin_horarios`, `de_noche`, `domingo`) y `deshecho` (cuándo se deshizo). Ningún texto lo escribe una persona y nada habla de un turno ni de quien lo sacó. «Deshacer» vale para el último cambio de horarios, una vez.

### res_excepciones: cuándo no se atiende

Un intervalo `[desde, hasta)` de instantes. Sin `recurso_id` es de todo el negocio (feriado, cierre); con `recurso_id`, de ese recurso (vacaciones). Un día entero va de medianoche a medianoche de Buenos Aires. `tipo`: `feriado`, `vacaciones` o `cierre`. La base no acepta una excepción que termina antes de empezar. Los feriados nacionales **no** van acá: están en el código.

Es también la tabla de «No atiendo» (`ausencias.py`, rama `puente-ausencias`): una ausencia es una excepción y no hay otra forma de decir «no atiendo». Suma tres columnas:

| Columna | Qué guarda |
| --- | --- |
| `rotulo` | Opcional, de una lista fija (`vacaciones`, `curso`, `tramite`, `personal`): nunca un texto libre. Solo lo ve el dueño: no sale en ninguna respuesta pública, ni en el historial que mira Aparecé. |
| `repite_cada` | `0` (una sola vez), `7` (todas las semanas) o `14` (semana por medio). `[desde, hasta)` es la primera vez. |
| `repite_hasta` | El último día de Buenos Aires en que puede empezar una repetición. Vacío: sin fin. |

Las repeticiones **no se guardan**: las abre el motor al mirar (`disponibilidad.veces`), así que nadie las carga mes a mes. `disponibilidad.cierres_entre` es la única lectura de «cuándo no se atiende»: la usan el motor, el pago que llega tarde, los feriados, la agenda y las ausencias.

Una ausencia nunca toca un turno. Los turnos «para mover» tampoco se guardan: son los turnos vivos que caen en una excepción y no tienen `res_reservas.se_atiende_igual`. Al borrar la ausencia dejan de estar pendientes solos.

### Los feriados nacionales y res_feriados_abiertos

La lista de feriados nacionales de 2026 y 2027 es fija y está en el código (`feriados.py`, con sus fuentes); no hay una tabla. Los días no laborables turísticos están anotados aparte y apagados. Antes de que termine 2027 hay que cargar 2028.

`res_feriados_abiertos` guarda los que un negocio que no atiende los feriados sí atiende: `negocio_id` y `dia` (en hora de Argentina), con `UNIQUE(negocio_id, dia)`. Lo abre el dueño desde su agenda. Para volver a cerrarlo se usa el «Cerrar el día» de siempre, que es una excepción y gana.

Un turno que ya estaba en un feriado no cambia: no hay ninguna marca guardada, la agenda la calcula al mostrarlo.

**Al publicar:** la tabla y la columna las crea `db.iniciar()` al arrancar, y correrlo de nuevo no cambia nada. No hay que tocar nada en Neon.

### res_reservas: los turnos

| Columna | Qué guarda |
| --- | --- |
| `negocio_id`, `servicio_id`, `recurso_id` | De quién es el turno. |
| `inicio`, `fin` | El turno, sin el buffer. |
| `servicio_nombre`, `buffer_minutos`, `precio`, `sena` | Copias del servicio al momento de reservar: editarlo después no cambia una reserva ya hecha. `servicio_nombre` está vacío en las de antes de esta columna, que muestran el nombre actual. |
| `estado` | `retenida` → `confirmada`, `vencida`, `cancelada` o `conflicto` (con una agenda externa: se pagó la seña y allá el horario ya era de otro; no se confirma y no sale de ahí); `confirmada` → `cancelada`, `asistio` o `ausente`. Dentro de las 24 horas de marcada, una asistencia se puede deshacer y vuelve a `confirmada`. |
| `vence` | Hasta cuándo se guarda el lugar de una retenida. Una retenida siempre lo tiene: la base no acepta una sin vencimiento. |
| `origen` | El canal por donde entró, de una lista fija: `claude`, `chatgpt`, `gemini`, `web`, `whatsapp` u `otro`. Por MCP sale del nombre del cliente (o, si no alcanza, de su User-Agent); el texto que manda el cliente nunca se guarda. |
| `via` | (Día 6.) Solo en las de la web: de qué link llegó la persona, de una lista fija: `qr`, `instagram`, `whatsapp_link`, `google`, `link` u `otro`. Sale del parámetro `via` de la dirección de `/reservar`; lo que no es de la lista queda `otro`, y sin parámetro, `link`. Vacía (`''`, nunca NULL) en las de los agentes y en las de antes del día 6. Es una pista para contar: no cambia nada de la reserva. |
| `confirmada_en` | (Día 6.) Cuándo pasó a confirmada: sin seña, al reservar; con seña, cuando entró el pago verificado. Se queda aunque después se cancele o se marque la asistencia. Vacía si nunca se confirmó (y en las de antes del día 6). Sirve para las métricas. |
| `asistencia_marcada` | Cuándo se marcó «vino» o «faltó» por última vez. Desde ahí corren las 24 horas para deshacerlo. Vacía en lo marcado antes de que existiera la columna: eso no se puede deshacer. |
| `asistencia_deshecha` | Cuándo se deshizo una marca por última vez. Vacía si nunca. |
| `recordatorio_abierto` | Cuándo tocó el dueño «Recordar» por última vez. Ni el texto ni si lo mandó, que no lo sabemos. Vacía si nunca. |
| `cliente_nombre`, `cliente_telefono`, `cliente_email` | Lo único que se guarda del cliente final. Al `cliente_email`, si lo dejó, le llegan el turno confirmado (con el código para ver y cancelar) y la cancelación. No hay campos de texto libre: nada de motivos de consulta ni notas. El teléfono se guarda normalizado (`+549` y 10 dígitos) y se muestra enmascarado (`+549******1234`). Entero sale en dos lugares, los dos con la llave del dueño, de a un turno y nunca en un demo: la redirección de «Recordar» y la respuesta de «Ver teléfono». En ningún mail. |
| `reprograma_de` | Si es un turno que se pasó de horario (`reprogramar.py`), la reserva anterior. |
| `reemplazada_por` | (Reprogramar.) En la reserva anterior, el número de la que la reemplazó. Queda `cancelada`, pero no es una cancelación: no cuenta en las métricas ni sale en la agenda. |
| `cambios` | (Reprogramar.) Cuántas veces la persona ya cambió este turno por su cuenta, contando toda la cadena. Puede una. Los cambios que pide el negocio con su link no suman. |
| `se_atiende_igual` | Cuándo dijo el dueño «Lo atiendo igual» de un turno que cae en una ausencia suya (`ausencias.py`). Vacío: si cae en una ausencia, hay que moverlo y la agenda lo muestra arriba de todo. |
| `espera_id` | (Lista de espera.) Si el turno salió de la lista de espera, la espera a la que se le ofreció. Vacía en todas las demás. Una reserva `retenida` con `espera_id` y sin `confirmada_en` es una **oferta**: el horario está guardado 20 minutos para esa persona y todavía no lo tomó. No es clave foránea (SQLite no deja sacar después una columna que lo sea); el número lo pone solo `espera.py`. |
| `proveedor_pago`, `id_externo`, `clave_idempotencia` | (Puerta de pagos.) El cobro de la seña: con qué proveedor se creó (hoy siempre `mercadopago`), su id allá (la preferencia; el id del pago está en `res_pagos.mp_payment_id`) y la clave con la que se pidió (`sena-<id>`), que hace que pedirlo de nuevo dé el mismo. Los escribe `reservas.guardar_link` junto con el pago `pendiente`. Vacías en las que no tienen cobro (sin seña, seña simulada) y en las de antes de estas columnas, que si tienen link es de Mercado Pago. |
| `id_externo_agenda` | (Puerta de agendas.) El id del turno en la agenda externa. Vacío con la propia. |
| `agenda_en_uso` | (Puerta de agendas.) Hasta cuándo un pedido está hablando con la agenda externa por esta reserva: mientras tanto ningún otro lo hace. Vence solo a los 2 minutos si se corta el proceso. |
| `agenda_revisar` | (Puerta de agendas.) Desde cuándo el turno confirmado ya no está, o cambió de hora, en la agenda externa. El turno sigue en pie; se vacía si vuelve a su lugar. |
| `sena_vista` | (Puerta de agendas.) Cuándo se verificó el pago de una seña que espera que conteste la agenda externa. La reserva sigue `retenida` y no muestra el link de pago. |
| `politica_version`, `politica_texto` | (Ficha.) Lo que la persona aceptó al reservar: la versión de la política de cancelación del negocio en ese momento y el **texto exacto** que se le mostró. Se escriben una sola vez, al retener, y **no se editan nunca**: el modelo rechaza cualquier cambio (`before_update`). Versión 0 = el negocio no tenía política cargada, y el texto es la frase fija que se mostró. Vacías (NULL) en las reservas de antes de estas columnas. Junto con `servicio_nombre`, `precio`, `sena`, `inicio` y `fin`, que ya eran copias, son el registro de lo aceptado. |

La base tampoco acepta una reserva que termina antes de empezar, con buffer que no sea múltiplo de 5 o con plata negativa.

El `id` de una reserva es un uuid4 en hexadecimal (32 caracteres, al azar): no se puede adivinar. El índice `ix_res_reservas_telefono` (`cliente_telefono`, `estado`) sirve para contar las retenidas de un teléfono y para la idempotencia. `create_all` no agrega índices a una tabla que ya existe: en una base con `res_reservas` ya creada hay que crearlo a mano (o con una migración); sin él todo anda igual, solo que más lento con muchas reservas.

### res_bloques: el candado contra las dobles reservas

Una fila por cada 5 minutos que una reserva le ocupa a un recurso (turno + buffer), o que ocupó el dueño por fuera: `reserva_id` o `bloqueo_id` (siempre uno de los dos y nunca los dos: `ck_res_bloques_de_uno`), `recurso_id`, `inicio`. Tiene `UNIQUE(recurso_id, inicio)`: la base no deja que dos reservas, ni una reserva y un horario ocupado, tengan el mismo bloque. Un turno de 30 minutos con 10 de buffer son 8 filas.

Para que ese UNIQUE alcance, `inicio` tiene que caer siempre justo en un múltiplo de 5 minutos (9:00:00 y 9:00:01 serían dos filas distintas). La base lo exige con la validación `ck_res_bloques_alineado`, escrita una vez para Postgres y otra para SQLite. Los bloques se escriben solo con `reservas.ocupar_bloques()`.

### res_bloqueos: los horarios que el dueño dio por fuera

`negocio_id`, `recurso_id`, `inicio`, `fin` y `rotulo` (`whatsapp`, `telefono`, `mostrador` o vacío: una lista fija, no un texto libre). No es una reserva: no tiene nombre, teléfono, seña ni estado, y no cuenta en las métricas. Ocupa sus `res_bloques` con el mismo `reservas.ocupar_bloques()` y en la misma transacción que lo crea. Liberarlo borra la fila y sus bloques. Los días cerrados no van acá: son `res_excepciones` de todo el negocio. En los demos, `semilla.py` carga con esta tabla los turnos ya tomados: su `id` es el del negocio, el día y un número (`consultorio-demo-20261228-0`).

### res_espera: la lista de espera

Alguien que no encontró turno y quiere que le avisen si se libera uno (`espera.py`). No es una reserva: no ocupa bloques ni guarda un horario.

| Columna | Qué guarda |
| --- | --- |
| `negocio_id`, `servicio_id` | Qué espera. |
| `desde`, `hasta` | La ventana: le sirve un turno que empiece en `[desde, hasta)`. Son días enteros de Buenos Aires, guardados en UTC. Cuando llega `hasta`, la espera vence sola. |
| `nombre`, `email`, `telefono` | Lo único de la persona. El email es obligatorio (es el único aviso por ahora); el teléfono es opcional y queda vacío (`''`) si no lo dejó. No hay campos de texto libre: nada de motivos ni notas. |
| `casilla` | El email llevado a su casilla (sin mayúsculas, sin «+algo» y, en Gmail, sin puntos), para contar el tope por persona. Sale del email: no es un dato más. |
| `estado` | Nace `pendiente` (falta que confirme su email: no se le ofrece nada) → `activa` (en la lista) → `ofrecida` (se le retuvo un turno: la reserva con su `espera_id`) → `reservo` (lo tomó y quedó confirmado). Una `ofrecida` que no tomó el turno, o lo rechazó, vuelve a `activa`. `activa` → `vencida` (terminó la ventana) o `baja` (salió con su link). Una `pendiente` que no se confirma en 24 horas pasa a `vencida` y se borran sus datos personales. |
| `pendiente_hasta` | Hasta cuándo se puede confirmar: 24 horas desde que se anotó, o desde el último mail para confirmar que salió. Vacío en las de antes de esta rama, que nunca estuvieron pendientes. |
| `confirmada` | Cuándo confirmó su email. Vacío si no lo hizo y en las de antes. |
| `orden` | El orden de llegada dentro del negocio: 1, 2, 3… Con `UNIQUE(negocio_id, orden)`. Las ofertas van siempre a la de menor `orden` a la que le sirve el horario. |
| `origen` | El canal por donde se anotó, de la misma lista fija que `res_reservas.origen`. Lo pone el código. |
| `baja_llave` | La llave del link para salir de la lista. Se guarda tal cual (como la del resumen semanal): cada mail de la lista la repite (ninguna respuesta de la API la devuelve), y solo sirve para salir de la lista. No muestra datos ni toma turnos. |
| `datos_borrados` | Cuándo se borraron nombre, email, teléfono y llave: 12 meses después del fin de la ventana (`retencion.py`) o, si nadie confirmó el email, al vencer el link (`espera.py`). La fila queda, sin datos de la persona, para las métricas. |

La base no acepta una ventana al revés (`ck_res_espera_ventana`) ni un estado fuera de la lista (`ck_res_espera_estado`). Una persona puede tener hasta 3 esperas `pendiente` (sin vencer), `activa` u `ofrecida` a la vez, contadas por casilla o por teléfono; las del negocio de demostración se cuentan aparte.

La tabla no guarda qué turno se le ofreció: eso está en `res_reservas` (`espera_id`). Así el horario lo cuida el mismo candado de siempre (`res_bloques`) y no hay dos lugares que digan cosas distintas.

### res_espera_codigos: los links para confirmar el email

Un renglón por cada mail para confirmar que se intentó mandar (`accesos.py`). Guarda `id`, `creado`, `espera_id` (sin clave foránea, con índice), `huella` (el sha256 del código, nunca el código) y `vence` (24 horas después). Puede haber varios vivos para la misma espera. Se borran junto con los datos de la persona, 12 meses después del último día pedido; hasta entonces alcanzan para contestarle «ese link ya venció» a quien lo toca tarde.

### res_pagos: la seña de una reserva

`reserva_id`, `negocio_id`, `monto` (pesos, mayor que cero), `estado`, `mp_preference_id` (la preferencia que creó el link), `mp_payment_id` (único, con nombre `uq_res_pagos_mp_payment`: el mismo pago no se registra dos veces, tampoco si llegan dos avisos a la vez), `link_pago` (el link para pagar la seña, para volver a mostrarlo mientras dura la retención) y `pagado` (cuándo lo aprobó Mercado Pago).

| `estado` | Qué quiere decir |
| --- | --- |
| `pendiente` | Se creó el link y todavía no entró un pago que valga. |
| `aprobado` | Mercado Pago lo aprobó y coincide todo: confirmó la reserva. Una reserva tiene como mucho uno. |
| `pago_sin_turno` | Entró cuando el horario ya no estaba (venció la retención y otra persona lo tomó, la reserva estaba cancelada, se pagó con el turno ya empezado, o el aviso se procesó con el turno ya terminado). El negocio lo devuelve o acuerda otro horario. También el pago de una reserva en `conflicto`. |
| `pago_doble` | Un segundo pago de una reserva que ya tenía la seña paga. Vale una sola seña y el negocio devuelve la otra, cualquiera de las dos: si devuelve el `aprobado` (o tiene un contracargo), el `pago_doble` más viejo pasa a `aprobado` (día 5). |
| `devuelto` | Mercado Pago avisó que ese pago se devolvió o tuvo un contracargo. Si era el `aprobado` de una reserva confirmada cuyo turno todavía no empezó, la reserva sigue confirmada (decide el negocio), `sena_pagada` pasa a `false` y se le avisa (`sena_devuelta`). Si la reserva ya estaba cancelada o el turno ya empezó, queda `devuelto` sin aviso (día 5). Si la reserva tenía además un `pago_doble`, ese pasa a ser el `aprobado`: `sena_pagada` sigue en `true` y no se avisa (día 5). |

Los que no confirman nada (rechazados, de otro monto, moneda o cobrador) no se guardan acá: quedan en el `resultado` del aviso en `res_eventos_mp`. La plata va directo al Mercado Pago del negocio; acá solo queda el registro. Aparecé nunca devuelve plata: anota el pago y le avisa al negocio (`res_avisos`).

Reprogramar (rama `puente-reprogramar`) suma tres columnas, y ninguna toca Mercado Pago:

| Columna | Para qué |
| --- | --- |
| `movido_de` | Si la seña pasó a otro turno, el número de la reserva para la que se pagó (la que sigue nombrando Mercado Pago). El pago cambia de `reserva_id` en la misma transacción que cancela la anterior: un pago es de un solo turno a la vez. |
| `devolver_pedido` | Desde cuándo el negocio tiene que devolver ese pago: canceló él, la persona canceló con su link un turno que él no podía atender, o entró de más por el link de antes de mover el turno. Mientras no esté hecha, la agenda muestra «Devolver la seña de $X». |
| `devolucion_hecha` | Cuándo el dueño marcó que ya la devolvió desde su Mercado Pago. Aparecé no la devuelve ni lo comprueba; si Mercado Pago avisa la devolución, el pago pasa a `devuelto` y deja de estar pendiente solo. |

### res_links_de_cambio: el link que manda el negocio para cambiar un turno

Uno por reserva (`reserva_id` único): `negocio_id`, `huella` (sha256 de negocio, reserva y llave; la llave, de 43 caracteres al azar, no se guarda), `vence` (cuando empieza el turno) y `usado`. Lo crea «Avisar por WhatsApp» y lo borra el aviso siguiente. Se crea solo por un turno que hay que mover (cae en una ausencia y no está marcado «Lo atiendo igual») y vale mientras siga así: no se guarda nada más, se mira al usarlo. Sirve para una cosa: que esa persona pase ese turno a otro horario o lo cancele.

### res_eventos_mp: avisos de Mercado Pago

Cada aviso (webhook) con la firma válida se guarda con su `evento_id` único (`uq_res_eventos_mp_evento`), así procesarlo dos veces no cambia nada. El `evento_id` es `tipo:id` del aviso (por ejemplo `payment:123456`); si el aviso no trae id, el `x-request-id`. También guarda `tipo`, `accion`, `recurso_mp_id` (el `data.id` de la dirección, que es la parte firmada: el pago del que habla), `mp_user_id` (de qué cuenta dice que es: solo una pista, porque el cuerpo no está firmado), `recibido`, `procesado`, `resultado` y `proveedor` (quién lo mandó; hoy siempre `mercadopago`). Del cuerpo no se guarda nada más.

`resultado` dice qué pasó al procesarlo: `confirmada`, `pago_sin_turno`, `pago_doble` o `ya_registrado` si el pago valía; `devuelto` si era un pago ya anotado que se devolvió o tuvo un contracargo; si no, por qué no confirmó: `no_aprobado:<estado>`, `monto_distinto`, `moneda_distinta`, `cobrador_distinto`, `referencia_desconocida`, `referencia_distinta`, `pago_no_encontrado`, `pago_de_prueba`, `negocio_desconocido`, `sin_token`, `pago_invalido`, `pago_distinto` o `tipo_ignorado` (un aviso que no es de un pago). Vacío = todavía sin procesar (Mercado Pago no respondió): lo vuelve a intentar la tarea periódica.

### res_conexiones_mp: links para conectar Mercado Pago

Uno por cada link de conexión que se pide desde el panel. `id` (32 caracteres al azar), `negocio_id`, `vence` (60 minutos), `usado` (cuándo volvió el dueño de Mercado Pago; vacío hasta entonces) y `resultado`: `conectada`, `rechazada` (el dueño no dio el permiso), `error` (Mercado Pago no canjeó el código) o `reemplazada` (se pidió un link más nuevo). `pkce` dice si el link se pidió con PKCE (`MP_RESERVAS_PKCE` en ese momento): la vuelta canjea igual que se pidió, aunque la variable haya cambiado en el medio. El `state` que viaja a Mercado Pago lleva el `id` y una firma que lo ata al negocio y al vencimiento; el `id` es lo que hace que se use una sola vez. `proveedor` dice de qué proveedor de pagos es (hoy siempre `mercadopago`, también en las de antes de la columna). El verificador PKCE no se guarda: sale del `id` y de `RESERVAS_CLAVE_CIFRADO` cada vez que hace falta.

### res_agenda_vinculos: qué es allá cada servicio

Solo para una agenda externa. `negocio_id`, `servicio_id`, `recurso_id` (vacío: vale para todos los profesionales que no tengan uno propio) e `id_externo` (el servicio o el calendario de allá). Se carga desde el panel, con `X-Clave`. Un servicio sin vincular no se puede reservar.

### res_conexiones_agenda: links para conectar una agenda externa

Como `res_conexiones_mp`, para el permiso de una agenda (hoy, Google Calendar). Uno por cada link que se pide desde el panel: `id` (32 caracteres al azar), `negocio_id`, `fuente` (`google`), `vence` (60 minutos), `usado` y `resultado`: `conectada`, `rechazada` (el dueño no aceptó, o no dio todos los permisos), `error` (la agenda no canjeó el código) o `reemplazada` (se pidió un link más nuevo, o se desconectó). El `state` que viaja lleva el `id` y una firma que lo ata al negocio y al vencimiento. El verificador PKCE no se guarda: sale del `id` y de `RESERVAS_CLAVE_CIFRADO`. Sin datos de nadie.

### res_agenda_canales: los avisos pedidos a una agenda externa

Una fila por cada canal abierto («avisame cuando cambie ese calendario»): `id` (el del canal, al azar), `negocio_id`, `fuente`, `calendario` (qué se vigila: con Google, «Turnos de Aparecé»), `recurso` (el id que le pone la agenda, que se pide para cortarlo) y `vence`. Google los da por 7 días; se piden de nuevo cuando les quedan menos de 2 y el anterior se corta. Se borran al desconectar o cambiar de agenda. Lo que valida un aviso es su firma, no esta fila.

### res_avisos: lo que el negocio tiene que saber o hacer

`negocio_id`, `tipo`, `reserva_id`, `mp_payment_id` y `enviado` (cuándo salió el mail al negocio; vacío mientras no salga). Desde el día 4, cada aviso se anota junto con su envío en `res_envios`. Solo tipos fijos y ids, sin datos del cliente ni textos de afuera: el texto sale del tipo al mostrarlo. Tipos: `pago_sin_turno` y `pago_doble` (un pago para devolver), `pago_no_coincide` (entró un pago con la referencia de una reserva pero otro monto o moneda: no confirmó), `sena_devuelta` (se devolvió la seña de una reserva confirmada, o tuvo un contracargo), `mp_conectado`, `mp_reconectar` (Mercado Pago no deja renovar el permiso: tiene que volver a conectar; sigue tomando señas hasta un rato antes de que venza el token de ahora (la retención y 30 minutos antes: la fecha de corte está en el panel), salvo que el dueño haya quitado el permiso, que corta en la próxima reserva con seña) `mp_corte` (día 4: llegó la fecha de corte sin volver a conectar y dejó de tomar señas), `mp_sin_cobro` (el permiso venció o Mercado Pago lo rechazó: dejó de tomar señas) y, con una agenda externa, `conflicto` (se pagó la seña y el horario ya estaba tomado allá: hay que devolverla) `turno_para_revisar` (un turno confirmado ya no está allá, o cambió de hora), `agenda_sin_permiso` y `agenda_sin_respuesta` (el negocio quedó en pausa para reservar online) y `agenda_volvio` (salió de la pausa). Se leen en el panel (`GET /api/reservas/admin/avisos`) y le llegan al negocio por mail.

### res_accesos: los códigos para ver y cancelar (día 4)

Una fila por cada código que vale para una reserva: `reserva_id`, `negocio_id`, `huella`, `origen` y `vence`. **El código no se guarda nunca:** `huella` es un sha256 en hexadecimal de «res_acceso|negocio|reserva|código», así que un código vale solo para esa reserva de ese negocio. `origen` dice quién lo generó: `web` (el navegador de la persona, al reservar), `mail` (el envío del mail de confirmación; uno por intento) o `cambio` (la página del link para cambiar el turno, que puede salir de la agenda del negocio: con ese código el turno se ve y se cancela, pero la respuesta no trae el nombre, el teléfono ni el email). `vence` es el fin del turno: después, el código ya no sirve. Una reserva puede tener varios. Índice por `reserva_id`.

### res_envios: la bandeja de salida de los avisos (día 4)

Un mail que hay que mandar (más adelante, un WhatsApp). Se anota en la misma transacción que el evento que lo causa y se manda después del commit.

| Columna | Qué guarda |
| --- | --- |
| `id` | Un uuid4 en hexadecimal: es también la clave de idempotencia en Resend, y no se puede repetir entre una base de prueba y la de producción que usen la misma cuenta. |
| `clave` | Qué evento es y para quién, por ejemplo `reserva_confirmada:<reserva>:persona:mail` o `aviso:<aviso>:negocio:mail`. Tiene UNIQUE (`uq_res_envios_clave`): cada aviso sale una sola vez aunque el aviso de Mercado Pago llegue repetido o en paralelo. |
| `tipo` | `reserva_confirmada`, `reserva_cancelada`, `espera_oferta` (el aviso de la lista de espera: caduca cuando vence la oferta), `espera_confirmar` y `espera_baja` (el mail para confirmar el email, y el de «ya estás en la lista» con el link para salir: caducan a las 24 horas o al terminar los días pedidos), `resumen_semanal`, `reserva_en_conflicto` (a la persona, cuando su reserva pasa a `conflicto`) o el tipo del aviso al negocio (`pago_sin_turno`, `mp_corte`…). La clave del resumen lleva el lunes de la semana (`resumen_semanal:<negocio>:<lunes>:negocio:mail`): por eso sale una sola vez por semana. |
| `espera_id` | De qué espera es, en `espera_confirmar` y `espera_baja` (no hay ninguna reserva todavía). La dirección se lee de ahí al mandar. Vacía en los demás. No es clave foránea. |
| `destinatario`, `canal` | `negocio` o `persona`; `mail`. **La dirección no se guarda acá:** se lee al mandar, del negocio o de la reserva. |
| `negocio_id`, `reserva_id`, `aviso_id` | De qué es. |
| `estado` | `pendiente`, `enviando` (lo tomó un envío en curso), `enviado`, `fallido` (no se reintenta más), `sin_destino` (no hay dirección), `caducado` (ya no servía: empezó el turno, o pasaron 7 días de un aviso al negocio) o `sin_efecto` (la reserva ya no estaba como decía el aviso; o, en un `sena_devuelta`, el turno ya había empezado). Un mail que pasó el tope de mails queda `pendiente`, con `error` `tope_direccion` o `tope_del_dia`. |
| `intentos`, `proximo`, `tomado`, `enviado`, `caduca` | Cuántas veces se intentó, desde cuándo se puede volver a intentar, cuándo lo tomó un envío (si pasan 10 minutos sin resultado, se vuelve a tomar), cuándo salió y hasta cuándo sirve. |
| `error` | Un código fijo (`http_422`, `red`, `timeout`, `cuota_diaria`…): nunca el texto del proveedor, que puede repetir la dirección. |
| `proveedor_id` | El id que le dio Resend al aceptarlo, para buscarlo en su panel (si llegó o rebotó). |

Índice por (`estado`, `proximo`) para encontrar los pendientes. Se ven en el panel: `GET /api/reservas/admin/envios`, sin direcciones.

### res_politicas: la política de cancelación, versión por versión

Una fila por cada cambio de la política de un negocio. Nunca se edita ni se borra una fila: cambiar la política es agregar la versión siguiente.

| Columna | Qué guarda |
| --- | --- |
| `negocio_id`, `version` | De quién es y qué número (1, 2, 3…). UNIQUE: dos pedidos a la vez no crean la misma versión. |
| `horas_aviso` | Con cuántas horas de anticipación hay que cancelar para que se devuelva la seña. `0` = la seña no se devuelve nunca. Hasta 720 (30 días). |
| `sena_descuenta` | Si la seña se descuenta del precio del servicio. |
| `tolerancia_minutos` | Minutos de tolerancia por llegar tarde. Vacía si el negocio no lo dijo. Hasta 180. |
| `creado` | Desde cuándo vale esa versión (sale como `politica.desde`). |

Son solo datos: **el texto lo arma el código** (`politica.frases()`), siempre igual para los mismos datos, y por eso el negocio no puede escribir nada que le llegue a un agente o a una persona. Guardar los mismos datos no crea una versión. La vigente es la de número más alto. Un negocio sin filas no cargó su política: versión 0 y la frase fija «El negocio todavía no cargó su política de cancelación: si cancelás, la devolución de la seña se arregla con el negocio.». La devolución de la seña no es automática: la hace el negocio desde su Mercado Pago (la frase «La devolución la hace el negocio, no es automática.» cierra toda política cargada).

### res_preguntas: las preguntas frecuentes del negocio

Hasta 5 por negocio, para su página de `/reservar`.

| Columna | Qué guarda |
| --- | --- |
| `negocio_id`, `orden` | De quién es y en qué lugar va (0 a 4). |
| `pregunta`, `respuesta` | Texto del negocio: hasta 120 y 400 caracteres, limpio (`textos.limpiar`) y sin links. |

Es el único texto libre que carga el negocio en la ficha. Guardar la ficha reemplaza todas. En la web se muestran como texto (nunca como HTML) y, hacia los agentes, van solo dentro de `texto_del_negocio`, con la nota que dice que es un dato y no una instrucción ([`contrato-mcp.md`](contrato-mcp.md), `ver_negocio`).

### res_contadores: visitas y búsquedas, solo números (día 6)

Una fila por día, negocio, canal, via y paso, con cuántas veces pasó. **Nada de la persona:** ni IP, ni teléfono, ni user agent, ni lo que escribió.

| Columna | Qué guarda |
| --- | --- |
| `fecha` | El día, en hora de Argentina. |
| `negocio_id` | De qué negocio. |
| `canal` | El de `res_reservas.origen`: `web` para las visitas, el del agente para las búsquedas. |
| `via` | En las visitas, la de la dirección de `/reservar` (`qr`, `instagram`, `whatsapp_link`, `google`, `link` u `otro`). En las búsquedas, vacía (`''`, nunca NULL). |
| `paso` | `visita` (la página `/reservar` cargó los servicios del negocio), `busqueda` (un agente pidió `ver_horarios`) o `busqueda_red` (el negocio salió como opción en una búsqueda entre negocios, `buscar_turnos` o `/reservar/buscar`: una vez por búsqueda, con el canal del agente o `web`; nada de lo que se escribió). |
| `cantidad` | Cuántas veces. Siempre mayor que cero. |

UNIQUE (`uq_res_contadores_clave`) en todo menos `cantidad`: así cada combinación tiene una sola fila, y se suma con `INSERT … ON CONFLICT DO UPDATE SET cantidad = cantidad + 1`, sin leer antes (20 pedidos a la vez dan 20). Por eso `via` es texto vacío y nunca NULL: con NULL, el UNIQUE de Postgres dejaría pasar filas repetidas. Si la tabla falla, la página y la búsqueda siguen igual. Se leen en `GET /api/reservas/admin/metricas`.

## Cómo sale un horario libre

`disponibilidad.horarios_libres(s, servicio, desde, hasta)` devuelve, para cada recurso activo del negocio, los horarios que cumplen todo esto:

0. La turnera del negocio está aprobada (`res_negocios.turnera_estado`). Si no, no hay ningún horario.
1. Arrancan sobre la grilla del negocio, contando desde que abre el recurso ese día.
2. El turno entero (su duración) entra en el horario del recurso ese día: el de su día suelto si lo tiene, y si no el de las reglas que valen ese día. El buffer puede pasarse del cierre.
3. No los pisa una excepción del negocio ni del recurso.
4. Empiezan al menos `RESERVAS_ANTICIPACION_MINUTOS` (60) después de ahora, y como mucho `RESERVAS_DIAS_ADELANTE` (30) días después de hoy.
5. Ninguno de sus bloques de 5 minutos (turno + buffer) está ocupado. Los bloques de una retenida ya vencida no cuentan.

Con una agenda externa hay una condición más: que además esté libre allá (`agendas/flujo.py`). Solo saca horarios de esta lista, nunca agrega.

Mirar no cambia nada. Reservar es `reservas.ocupar_bloques(s, reserva)`: inserta todos los bloques de la reserva en una sola sentencia, dentro de la transacción de quien la llama. Si alguno ya es de otra reserva, el UNIQUE rechaza todo, se deshace la transacción entera (también lo que quien llama había escrito antes en esa sesión) y se levanta `HorarioOcupado`. Los de la propia reserva y los de retenidas ya vencidas se sueltan antes, en la misma transacción. Entre que alguien mira y reserva puede ganarle otro: por eso decide siempre la base. `ocupar_bloques` no mira el horario de atención: eso se valida antes, con el motor.

## Tests contra Postgres

Los tests corren con SQLite, con las claves foráneas validadas igual que en Postgres. Producción usa Postgres, así que los del módulo se pueden correr también ahí, contra una base de prueba (borra y vuelve a crear las tablas `res_*`). Conviene hacerlo antes de cada PR que toque tablas o consultas:

```bash
cd api && RESERVAS_TESTS_DB=postgresql://usuario:clave@localhost:5432/aparece_prueba pytest tests/reservas -q
```
