# Decisiones del puente de reservas

Una línea por decisión, con su porqué. Las reglas que no se rompen están en `api/app/reservas/CLAUDE.md`; acá va lo que se eligió para cumplirlas. Si una decisión cambia, se cambia su línea y se le pone la fecha.

## De base

- **Bloques de 5 minutos.** Cada reserva ocupa filas de 5 minutos en `res_bloques`, con `UNIQUE(recurso_id, inicio)`: si dos personas quieren el mismo horario, la base rechaza a la segunda. Nunca se «chequea y después se inserta».
- **La plata es del negocio.** La seña se cobra con el Mercado Pago del negocio, conectado por OAuth y con `marketplace_fee = 0`. Aparecé no cobra señas, no guarda saldos y no le paga a nadie.
- **Sin datos de salud.** Del cliente final se guarda nombre, teléfono y, si hace falta, email. La reserva no tiene campos de texto libre.

- **Módulo separable también en las clases.** Las tablas `res_*` se crean con `db.iniciar()` como las demás, pero sus clases van en una lista aparte (`modelos.Base`): cobros ya tiene una clase `Pago` y, compartiendo la lista, sus relaciones se rompían al juntar las ramas (probado mezclando `puente-dia1` con `cobros` en una copia: juntas pasan todos los tests).

## Horarios (día 1, 15/12/2026)

- **Las horas se guardan en UTC y se muestran en hora de Buenos Aires.** El tipo `FechaUTC` lo asegura también en SQLite, que solo no guarda la zona. No hay zona horaria por negocio: todos son de Argentina.
- **El horario semanal va en minutos desde la medianoche de Buenos Aires** (540 = 9:00). Así no depende de la fecha, y 1440 marca el fin del día sin trucos.
- **Varias reglas el mismo día = horario cortado.** Si dos reglas se tocan o se pisan, valen como un solo tramo.
- **La grilla es del negocio** (`grilla_minutos`, 30 por defecto): cada cuánto puede empezar un turno. Arranca cuando abre el recurso (si abre 9:15, los turnos son 9:15, 9:45…).
- **Un turno de 45 con grilla de 30** arranca sobre la grilla (9:00, 9:30, 10:00) y ocupa sus 45 minutos reales: al reservarse saca también los horarios vecinos que pisa.
- **El turno tiene que terminar dentro del horario; el buffer puede pasarse del cierre** (y del comienzo de una excepción). El buffer es tiempo del profesional, no del cliente.
- **El buffer va después de cada turno y separa de los dos lados:** no se ofrece un horario cuyo buffer pise el turno siguiente.
- **Las excepciones son intervalos, no días.** Un feriado va de medianoche a medianoche; así el mismo dato sirve para «el 24 atendemos hasta las 13». Sin recurso, es de todo el negocio; con recurso, son sus vacaciones.
- **Anticipación mínima y tope de días son de todo el sistema**, por variables de entorno (`RESERVAS_ANTICIPACION_MINUTOS` = 60, `RESERVAS_DIAS_ADELANTE` = 30). El día 30 entra entero.
- **Mirar horarios no cambia nada en la base.** Una retenida vencida deja de contar como ocupada al mirar, y recién se pasa a «vencida» cuando alguien ocupa ese lugar.

## Reservas (día 1)

- **`ocupar_bloques()` no hace commit:** corre dentro de la transacción de quien la llama, para que reserva y bloques se guarden juntos o no se guarde nada.
- **Si el horario está tomado, se deshace la transacción entera** (también lo que quien llama había escrito antes) y se levanta `HorarioOcupado`. Es el único contrato que nunca deja una reserva viva sin bloques: se probó deshacer solo la reserva (con un punto de guardado) y falla. Solo el choque del UNIQUE de bloques se traduce así; cualquier otro error de la base sale tal cual, también con la transacción deshecha.
- **Los bloques de una reserva entran en una sola sentencia y de menor a mayor:** entran todos o ninguno, y dos reservas que se pisan a la vez no se traban entre sí.
- **Al ocupar se liberan las retenidas vencidas que pisan ese horario** (pasan a «vencida» y sueltan sus bloques). Así, lo que se muestra libre se puede reservar.
- **Una reserva nunca choca consigo misma.** Si ya tenía bloques, `ocupar_bloques()` los suelta y los vuelve a tomar en la misma transacción. Es el pago que llega tarde cuando nadie tomó el horario: una retenida vencida conserva sus bloques hasta que alguien la pisa.
- **Primero la fila de la reserva, después los bloques.** `ocupar_bloques()` toma la fila de su reserva antes de tocar un bloque, el mismo orden que usa quien viene a pisarla si está vencida. En órdenes distintos, en Postgres las dos transacciones se quedan esperándose y la base corta una con un error (hay un test que lo muestra contra Postgres). La toma con el mismo bloqueo que cualquier UPDATE, no con uno más fuerte: quien guarda algo que apunta a esa reserva (un pago) no se queda esperando.
- **Las retenidas vencidas que se pisan se toman en orden de id.** Dos reservas que pisan a las mismas dos vencidas las esperan en el mismo orden. Con un UPDATE solo, el orden lo elegía Postgres (cambia con el tamaño de las tablas) y podían quedarse esperándose hasta que la base cortaba una con un error. Nunca hubo dos reservas en el mismo horario, pero no era raro: con una base de tamaño real, 6 reservas a la vez sobre las mismas tres vencidas daban ese error en 1 de cada 10 pruebas; con el orden fijo, en ninguna. El UPDATE que las pasa a «vencida» vuelve a mirar el estado, por si alguna se confirmó justo antes (en SQLite no hay bloqueo por fila).
- **Los bloques cubren turno + buffer.** El `fin` de la reserva es el del turno, sin buffer.
- **La reserva guarda copia de precio, seña y buffer** del momento en que se hizo: lo que se le dijo al cliente no cambia si el negocio cambia el precio.
- **La base rechaza lo que no puede ser, aunque el código se equivoque:** un bloque que no cae justo en un múltiplo de 5 minutos (si no, el UNIQUE no protegería), una retenida sin vencimiento (ocuparía el horario para siempre), una reserva o una excepción que termina antes de empezar, plata negativa y un pago sin monto.
- **Las validaciones y los UNIQUE llevan nombre** (`uq_res_bloques_recurso_inicio`, `uq_res_pagos_mp_payment`, `uq_res_eventos_mp_evento`…): el código los usa para saber qué falló. Son parte de las tablas.
- **No se valida que la seña sea menor que el precio:** una primera consulta sin cargo puede pedir seña.
- **`res_pagos` guarda el link de pago** (`link_pago`), para volver a mostrarlo mientras dura la retención sin pedírselo de nuevo a Mercado Pago.
- **Nada se borra: se da de baja.** Recursos y servicios con `activo`; las reservas cambian de estado. Postgres no deja borrar algo que tiene reservas.
- **Al guardar, primero el padre y después el hijo** (la reserva antes que su pago, con `flush()` en el medio): Postgres valida las claves foráneas. Los tests del módulo las validan también en SQLite, para que un error de orden no pase desapercibido.

## Agentes y API (día 1)

- **El MCP se monta en `/mcp`, solo POST, sin estado y respondiendo JSON.** Nada de SSE: GET y DELETE dan 405, y el servidor se crea sin `subscriptions/listen`, el único pedido que el SDK contesta con un stream abierto aunque se le pida JSON. No hay sesiones que guardar, así que anda igual con varias copias de la API.
- **Hosts permitidos por variable de entorno** (`RESERVAS_MCP_HOSTS`). Sin configurar, solo atiende a localhost: en producción hay que poner el dominio de la API o responde 421.
- **Si el pedido viene de un navegador, el origen tiene que ser uno de esos mismos hosts.**
- **El SDK de MCP no decide el logging de la API:** el servidor se crea con `log_level="WARNING"`. Solo, el SDK deja todo el proceso en INFO, y ahí `httpx` escribe la dirección entera de cada llamada saliente. Por las dudas: nunca una clave ni un token en una URL.
- **`ver_horarios` es pública y solo lee:** muestra lo mismo que va a mostrar la web para reservar.
- **Un id tiene una forma fija:** letras sin acento, números, guion y guion bajo, hasta 32 caracteres. Lo que no la tiene da «no existe» sin consultar la base (Postgres rechaza con un error un texto con el carácter nulo), y un `horario_id` que traiga ids así no vale.
- **Los errores de la tool llegan con su texto tal cual, en castellano:** la tool los devuelve marcados como error. Si los levantara, el SDK les antepone «Error executing tool…» en inglés.
- **El `horario_id` dice servicio, recurso e inicio, con una suma de control.** No es un secreto ni una garantía: al reservar se vuelve a validar contra el motor y decide el UNIQUE. La suma de control frena los ids inventados o mal copiados.
- **La tool y la API REST devuelven exactamente lo mismo** (`consultar_horarios`), con `inicio` y `fin` en hora argentina y el día de la semana ya calculado, para que el agente no lo calcule mal.
- **La respuesta trae como mucho 120 horarios, cortando en días enteros,** y avisa desde qué día seguir. Sin fechas, muestra 7 días desde hoy. El motor calcula de a un día y frena cuando la respuesta se llena: los días que siguen no se calculan. Los bloques ocupados sí se leen de una vez para todo el rango pedido (ver límites conocidos).
- **Los nombres que carga el negocio se limpian al devolverlos** (una línea, sin caracteres invisibles ni `<>`, 120 caracteres) y viajan siempre como campos. No es un filtro de intenciones: un nombre puede seguir diciendo cualquier cosa, y por eso las descripciones avisan que son datos.
- **Lo simulado se dice:** un negocio de demostración lleva `demo: true` y un aviso en cada respuesta.
- **El texto de la respuesta de la tool va en JSON compacto:** es lo que lee el modelo y pesa casi la mitad que con sangría.
- **El Consultorio Demo no tiene precios:** el pedido solo daba la seña de la consulta ($5.000) y los precios no se inventan.

## Para el día de los pagos: lo que ya se sabe

- El aviso de Mercado Pago se guarda con su propio commit antes de procesarlo; lo que se anota cuando no hay lugar (`pago_sin_turno`) se escribe después del `except HorarioOcupado`.
- Pago tardío: se pasa la reserva a «confirmada» y se llama a `ocupar_bloques` en la misma transacción, conserve o no sus bloques. Si levanta `HorarioOcupado`, todo vuelve atrás y queda `pago_sin_turno`.
- Antes de `ocupar_bloques`, la reserva tiene que estar en un estado vivo (retenida o confirmada): una vencida o cancelada con bloques taparía ese horario para siempre, porque nadie la puede volver a vencer.
- Al reservar: validar el `horario_id` contra el motor, crear la reserva, `ocupar_bloques`, commit, y recién después hablar con Mercado Pago. Nunca con la transacción abierta: mientras tanto, quien quiere ese horario queda esperando.
- La preferencia de Mercado Pago tiene que dejar de cobrar un par de minutos antes de que venza la retención, para que el aviso llegue antes de que otro pueda tomar el horario.
- `origen` sale de una lista fija en el código (`mcp`, `web`, `panel`) y el nombre del cliente se valida en la entrada: es donde alguien podría escribir un motivo de consulta.
- El título de la preferencia y su `external_reference` van sin datos del cliente.
- Si la base está ocupada o trabada (un error que no es «horario ocupado»), se responde «probá de nuevo», no el error crudo.

## Límites conocidos (para decidir más adelante)

- Todos los recursos activos de un negocio hacen todos sus servicios. Para «este servicio lo hace solo tal profesional» va a hacer falta una tabla nueva (`res_servicios_recursos`).
- Una reserva ocupa un solo recurso. «Profesional + sillón a la vez» todavía no existe.
- La seña es un monto fijo en pesos por servicio (no un porcentaje).
- No hay feriados nacionales cargados: cada negocio carga sus excepciones.
- Un recurso es un solo lugar: una clase con 10 cupos hoy serían 10 recursos. Y como todo recurso se ofrece para todos los servicios, conviene cargar como recurso solo lo que tiene agenda propia (profesionales, canchas).
- Un turno no puede cruzar la medianoche: el horario de un día termina a las 24:00.
- El id de una reserva tiene 12 caracteres, como los demás de Aparecé. Antes de usarlo en un link que muestre los datos del turno o deje cancelarlo, hay que alargarlo (la columna admite 32) o firmarlo.
- El largo máximo de los textos solo lo hace cumplir Postgres. Cuando entren datos de afuera (nombre y teléfono del cliente, avisos de Mercado Pago) hay que validar el largo en la entrada, y `res_eventos_mp.resultado` guarda códigos fijos, nunca el texto de un error.
- `ver_horarios` y su ruta REST son públicas y no tienen límite de pedidos por minuto (las rutas públicas que ya tenía la API tampoco).
- El primer día con horarios entra entero aunque pase los 120. En un negocio con muchos recursos y grilla fina (20 canchas abiertas las 24 horas, con turnos cada 5 minutos) un solo día son miles de horarios y cerca de 1 MB de respuesta: para negocios así va a hacer falta pedir por recurso o por franja horaria.
- Al pedir muchos días, los bloques ocupados se leen de la base para todo el rango aunque la respuesta corte antes. Con una agenda enorme y casi llena (20 canchas las 24 horas al 90 %: unos 166.000 bloques en un mes) pedir 31 días tarda entre 0,4 y 0,8 segundos, contra 0,02 a 0,04 de pedir un día: unas 20 veces más. En un consultorio no se nota. Si hace falta, se leen de a una semana a medida que se piden.
- El servidor MCP admite un solo arranque de la app vivo por proceso, que es lo que hay en producción. En los tests, si conviven dos (dos `TestClient(app)` abiertos a la vez, o el fixture `cliente` junto con `con_cliente`), al cerrarse el segundo el primero responde 503 en `/mcp`; uno después del otro no hay problema.
- Las tablas se crean con `create_all`, que no cambia tablas que ya existen. Si una tabla `res_*` necesita una columna nueva, hay que sumar una migración en `db._migrar` (decisión de Valentino) o, en una base sin datos reales, borrar esas tablas.
