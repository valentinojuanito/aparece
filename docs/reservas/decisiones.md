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

## Reservas por agentes y por la web (día 2, 16/12/2026)

- **Estados como pide el CLAUDE.md del módulo:** con seña, `retenida` por `RESERVAS_MINUTOS_RETENCION` (15); sin seña, `confirmada` directo. `confirmar()` y `cancelar()` son las únicas que cambian el estado de una reserva viva; `vencer_retenidas()` pasa a `vencida` las que vencieron. Una transición que no existe levanta `TransicionInvalida` con un texto claro (cancelar una vencida, confirmar una cancelada, cancelar un turno que ya empezó).
- **`confirmar()` no la llama ninguna tool ni ruta pública:** confirmaría sin cobrar la seña. La va a llamar el aviso de pago. Un test lo controla leyendo el código de `mcp_server.py` y `rutas.py`.
- **`confirmar()` siempre vuelve a ocupar los bloques**, también para una retenida vigente: si la reserva se leyó vieja (otro la venció y tomó el horario mientras tanto), da `HorarioOcupado` y nunca queda una confirmada sin horario. La reserva se lee con `populate_existing` al tomar su fila, por la misma razón.
- **Cancelar una cancelada no es un error:** devuelve la reserva con el aviso «ya estaba cancelada». Así, si se cortó la respuesta y el agente reintenta, no le dice a la persona que no se pudo. Por eso `cancelar_reserva` es `idempotentHint: true`.
- **`cancelar()` exige decir el teléfono** (`telefono=...`, sin valor por defecto). `telefono=None`, escrito a propósito, es el negocio (para el panel); un test controla que las tools y las rutas siempre pasen el de quien llama.
- **Un solo reloj:** `reservas._ahora()` usa el de `disponibilidad`. Los tests fijan uno y vale para horarios y reservas.
- **El id de la reserva es `uuid4().hex`** (32 caracteres al azar): no se puede adivinar ni recorrer. Es lo que se le pasa a la persona como «código de reserva».
- **Idempotencia solo para reintentos de verdad:** el mismo teléfono, el mismo horario y el mismo nombre (sin tildes ni mayúsculas), dentro de los minutos de retención, devuelven la misma reserva (`ya_existia: true`) sin estirar `vence`. Fuera de eso, quien llama recibe el mismo «ya no está libre» que cualquiera: con el teléfono de otra persona y un horario ocupado no se averigua si tiene turno ni se consigue su código (que alcanza para cancelarla).
- **Tope de 3 retenidas vivas por teléfono,** contado dentro de la misma transacción con un candado por teléfono (`pg_advisory_xact_lock` en Postgres, `BEGIN IMMEDIATE` en SQLite): 6 pedidos a la vez del mismo teléfono retienen exactamente 3. Las confirmadas no cuentan (ver límites conocidos).
- **Si el horario ya pasó, quedó dentro de la anticipación o está más allá de los 30 días, se dice el motivo** (`DatoInvalido`, 422 por REST). «Ya no está libre» (`HorarioOcupado`, 409) queda para cuando otro lo tomó o el horario ya no es de atención: si no, quien tardó 2 minutos en reservar el primer turno creería que otra persona se lo ganó.
- **Teléfono normalizado con `phonenumberslite`** (la versión sin datos de geolocalización): se guarda y se compara como `+549` + 10 dígitos (área + número), venga como venga («011 15…», «+54 11…», «15…» con característica). Tiene que ser de Argentina y tener característica. En las respuestas va enmascarado: `+549******1234`. El email, si viene, también: `a***@ejemplo.com`.
- **El nombre y el email se revisan por palabras de salud** («dolor», «muela», «urgencia», «consulta», «motivo»…): si aparecen, error y no se guarda nada. Se probaron nombres reales que se parecen (Dolores, Remedios, Consuelo, Socorro, Salud): pasan.
- **El nombre de la persona se compara y se guarda como vino** (limpio, una línea, hasta 80 caracteres, solo letras, espacios, apóstrofos, guiones y puntos).
- **Canal de origen en `origen`,** de una lista fija: `claude`, `chatgpt`, `gemini`, `web`, `whatsapp`, `otro`. Por MCP, primero `clientInfo.name` y, si no dice nada conocido, el User-Agent (el modo sin estado no manda el nombre del cliente en cada llamada). Se buscan pedazos conocidos («claude», «anthropic», «openai», «chatgpt», «codex», «gemini»; «Google» solo como User-Agent exacto, que es el de la app de Gemini). Lo que no se reconoce es `otro`; el texto del cliente nunca se guarda. El nombre lo escribe el cliente: sirve para contar, nunca para dar permisos. Por REST, siempre `web`.
- **Ver y cancelar piden el código y el teléfono, y si no coinciden responden igual que si la reserva no existiera.** La comparación es de tiempo constante. Con 5 teléfonos equivocados para un mismo código, ese código queda cerrado una hora (en memoria): sin esto, con un código que circuló y la máscara del teléfono, faltan pocos dígitos para adivinarlo.
- **Ninguna tool ni ruta acepta campos de más.** El SDK descartaría `motivo` sin avisar; se rechaza con un texto claro y no se hace nada, para que nadie crea que quedó anotado. Por MCP se leen los argumentos crudos del pedido (`ctx._input_params`, un atributo privado del SDK: si cambia, falla un test); por REST, el modelo del cuerpo deja pasar los campos de más y la ruta los rechaza, para no repetir el valor en el error.
- **Límite por IP: 30 llamadas a tools por minuto** (`RESERVAS_MCP_LLAMADAS_POR_MINUTO`), ventana deslizante en memoria, con tope de 20.000 IPs (se olvidan las más viejas) y de cero en cada arranque de la app. Cuentan solo las llamadas a tools: si se cortara `initialize` o `tools/list`, el agente perdería la conexión en medio de una reserva sin ningún texto que explique qué pasó. Pasado el límite, la tool devuelve un error que le llega al modelo como texto (HTTP 200), no un 429. Una IPv6 cuenta por su /64.
- **La IP en Render:** si existe `RENDER=true` (Render la define en todos sus servicios) y la conexión viene de adentro (IP privada, loopback o 100.64/10: el proxy de Render), se lee `X-Forwarded-For` de derecha a izquierda: se saltean las IP internas de Render, después una del borde de Cloudflare (Render pone Cloudflare delante; rangos de cloudflare.com/ips) y la siguiente es la que vio Cloudflare. Nunca la primera de la lista, que la escribe el cliente. Si la cadena no tiene esa forma, la IP pública más a la derecha; si no hay ninguna, la de la conexión. Fuera de Render, o si la conexión viene de una IP pública, solo la conexión. No se usa `True-Client-IP` (en Render la pisa su propio Cloudflare).
- **No hay que tocar `FORWARDED_ALLOW_IPS` de uvicorn** (ni pasarle `--proxy-headers` con `*`): la cuenta de arriba necesita la conexión real. Si uvicorn reescribiera la IP de la conexión con `X-Forwarded-For`, tomaría la que el cliente quisiera.
- **Los POST de la API REST tienen el mismo límite, en un balde aparte.** La web llama a la API desde el navegador, así que la IP es la de cada persona.
- **Errores de la base:** «probá de nuevo» (`BaseOcupada`, 503 por REST) solo para esperas (base trabada, candado que no llegó a tiempo, deadlock, conexión caída, pool lleno). Cualquier otro error de la base sale como `ErrorInterno` (500), y al log va solo el tipo y el código del error: nunca el texto, que trae los datos del cliente.
- **La reserva trae la dirección y la zona del negocio,** para que el agente no invente dónde es, y `link_pago: null` hasta que se conecte el pago. `proximo_paso` dice que hay que guardar el código de reserva: sin él no hay forma de ver ni cancelar.
- **`buscar_negocios` busca con las palabras de la gente:** sinónimos de rubro (dentista → odontologia) y de zona (Capital Federal → CABA), y la zona se busca también en la dirección. Se filtra en Python: hoy son pocos negocios y así anda igual en SQLite y Postgres. Con 0 resultados, un aviso pide menos filtros; con más de 20, uno pide afinar.
- **El demo no se mezcla con negocios reales:** sale en `buscar_negocios` solo si el texto lo nombra («demo», «Consultorio Demo») o si en la base no hay ningún negocio real. Sigue diciendo que es de demostración en cada respuesta, y en una reserva `proximo_paso` empieza con «Reserva de prueba en un negocio inventado: no hay turno real.».
- **Las instrucciones del servidor piden avisarle a la persona** que su nombre y su teléfono se le pasan al negocio solo para el turno, y nunca preguntar el motivo de la consulta ni datos de salud.
- **REST para la web:** las mismas funciones que las tools y los mismos textos de error, con su código HTTP (404, 409, 422, 429, 503, 500). Ver y cancelar son POST con el teléfono en el cuerpo: en la dirección quedaría en logs e historiales. Reservar devuelve 201 si la creó y 200 si ya existía.
- **`ver_horarios` no cambió su contrato.** Recibe el contexto de MCP para contar el límite y rechazar argumentos de más, que no se ven en su esquema.
- **CI:** `.github/workflows/reservas-tests.yml` corre `pytest` entero en cada PR a `puente` con un Postgres 16 de servicio, para que la concurrencia se pruebe contra Postgres de verdad.

## Para el día de los pagos: lo que ya se sabe

- El aviso de Mercado Pago se guarda con su propio commit antes de procesarlo; lo que se anota cuando no hay lugar (`pago_sin_turno`) se escribe después del `except HorarioOcupado`.
- Pago tardío: se pasa la reserva a «confirmada» y se llama a `ocupar_bloques` en la misma transacción, conserve o no sus bloques. Si levanta `HorarioOcupado`, todo vuelve atrás y queda `pago_sin_turno`.
- Antes de `ocupar_bloques`, la reserva tiene que estar en un estado vivo (retenida o confirmada): una vencida o cancelada con bloques taparía ese horario para siempre, porque nadie la puede volver a vencer.
- Al reservar: validar el `horario_id` contra el motor, crear la reserva, `ocupar_bloques`, commit, y recién después hablar con Mercado Pago. Nunca con la transacción abierta: mientras tanto, quien quiere ese horario queda esperando.
- La preferencia de Mercado Pago tiene que dejar de cobrar un par de minutos antes de que venza la retención, para que el aviso llegue antes de que otro pueda tomar el horario.
- `origen` sale de una lista fija en el código y el nombre del cliente se valida en la entrada: es donde alguien podría escribir un motivo de consulta. *(16/12/2026: la lista ya no es `mcp`, `web`, `panel`: ver «Reservas por agentes y por la web». Se mantiene lo de fondo: lista fija y nunca el texto del cliente.)*
- El título de la preferencia y su `external_reference` van sin datos del cliente.
- Si la base está ocupada o trabada (un error que no es «horario ocupado»), se responde «probá de nuevo», no el error crudo.

## Límites conocidos (para decidir más adelante)

- **(día 2) El tope de 3 cuenta solo retenidas, y el teléfono no se verifica.** Con un servicio sin seña, un mismo teléfono puede confirmar muchos turnos que no vencen; y con teléfonos inventados, cualquiera puede retener. Propuestas: verificar el teléfono (código por WhatsApp cuando Meta lo apruebe) y contar también las confirmadas futuras sin seña.
- **(día 2) Detrás de Claude, ChatGPT o Gemini, la IP es la del proveedor:** sus conectores llaman desde sus servidores, así que las 30 llamadas por minuto se reparten entre todas las personas que usan ese proveedor (un recorrido entero son unas 6 llamadas). Si se queda corto, se sube `RESERVAS_MCP_LLAMADAS_POR_MINUTO`; más adelante, un límite por canal o por teléfono.
- **(día 2) Los límites viven en memoria de un proceso.** Con más de un proceso o una copia de la API, cada uno cuenta lo suyo; y se pierden al reiniciar. Para eso va a hacer falta guardarlos en la base o en Redis.
- **(día 2) La lista de palabras de salud no es completa** y no ve trucos (letras de otros alfabetos que se parecen, palabras partidas). Es una red, no una garantía: la garantía es que no hay campos de texto libre.
- **(día 2) «El link llega en el paso siguiente» todavía no es cierto:** hasta que se conecte el pago, una reserva con seña siempre vence. `puente-dia2` no debería llegar a `main` antes que los pagos.
- **(día 2) No hay forma de recuperar una reserva sin su código** (por privacidad no hay búsqueda por teléfono). Cuando haya avisos por mail o WhatsApp, el código va en el aviso.
- **(día 2) Datos personales:** nombre, teléfono y email del cliente final quedan guardados sin plazo de borrado. Falta decidir cuánto tiempo se guardan después del turno (Ley 25.326).
- **(día 2) El índice nuevo `ix_res_reservas_telefono` no se crea solo en una base que ya tiene `res_reservas`** (`create_all` no toca tablas existentes). Sin él todo anda; solo es más lento con muchas reservas.

- Todos los recursos activos de un negocio hacen todos sus servicios. Para «este servicio lo hace solo tal profesional» va a hacer falta una tabla nueva (`res_servicios_recursos`).
- Una reserva ocupa un solo recurso. «Profesional + sillón a la vez» todavía no existe.
- La seña es un monto fijo en pesos por servicio (no un porcentaje).
- No hay feriados nacionales cargados: cada negocio carga sus excepciones.
- Un recurso es un solo lugar: una clase con 10 cupos hoy serían 10 recursos. Y como todo recurso se ofrece para todos los servicios, conviene cargar como recurso solo lo que tiene agenda propia (profesionales, canchas).
- Un turno no puede cruzar la medianoche: el horario de un día termina a las 24:00.
- El largo máximo de los textos solo lo hace cumplir Postgres. Cuando entren datos de afuera (nombre y teléfono del cliente, avisos de Mercado Pago) hay que validar el largo en la entrada, y `res_eventos_mp.resultado` guarda códigos fijos, nunca el texto de un error.
- Las rutas GET de `/api/reservas` (buscar, servicios y horarios) son públicas y no tienen límite de pedidos por minuto (las rutas públicas que ya tenía la API tampoco). *(16/12/2026: por `/mcp`, `ver_horarios` ahora sí cuenta para el límite por IP.)*
- El primer día con horarios entra entero aunque pase los 120. En un negocio con muchos recursos y grilla fina (20 canchas abiertas las 24 horas, con turnos cada 5 minutos) un solo día son miles de horarios y cerca de 1 MB de respuesta: para negocios así va a hacer falta pedir por recurso o por franja horaria.
- Al pedir muchos días, los bloques ocupados se leen de la base para todo el rango aunque la respuesta corte antes. Con una agenda enorme y casi llena (20 canchas las 24 horas al 90 %: unos 166.000 bloques en un mes) pedir 31 días tarda entre 0,4 y 0,8 segundos, contra 0,02 a 0,04 de pedir un día: unas 20 veces más. En un consultorio no se nota. Si hace falta, se leen de a una semana a medida que se piden.
- El servidor MCP admite un solo arranque de la app vivo por proceso, que es lo que hay en producción. En los tests, si conviven dos (dos `TestClient(app)` abiertos a la vez, o el fixture `cliente` junto con `con_cliente`), al cerrarse el segundo el primero responde 503 en `/mcp`; uno después del otro no hay problema.
- Las tablas se crean con `create_all`, que no cambia tablas que ya existen. Si una tabla `res_*` necesita una columna nueva, hay que sumar una migración en `db._migrar` (decisión de Valentino) o, en una base sin datos reales, borrar esas tablas.
