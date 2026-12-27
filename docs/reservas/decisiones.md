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
- **La respuesta trae como mucho 120 horarios, cortando en días enteros,** y avisa desde qué día seguir. Sin fechas, muestra 7 días desde hoy. *(18/12/2026: sin «hasta», hasta 80, y si el primer día tiene más, viene entero; ver «Arreglos de la prueba en Windows».)* El motor calcula de a un día y frena cuando la respuesta se llena: los días que siguen no se calculan. Los bloques ocupados sí se leen de una vez para todo el rango pedido (ver límites conocidos).
- **Los nombres que carga el negocio se limpian al devolverlos** (una línea, sin caracteres invisibles ni `<>`, 120 caracteres) y viajan siempre como campos. No es un filtro de intenciones: un nombre puede seguir diciendo cualquier cosa, y por eso las descripciones avisan que son datos.
- **Lo simulado se dice:** un negocio de demostración lleva `demo: true` y un aviso en cada respuesta.
- **El texto de la respuesta de la tool va en JSON compacto:** es lo que lee el modelo y pesa casi la mitad que con sangría.
- **El Consultorio Demo no tiene precios:** el pedido solo daba la seña de la consulta ($5.000) y los precios no se inventan. *(Cambió el 23/12/2026: el pedido los da. Ver «Pulido para la demo».)*

## Reservas por agentes y por la web (día 2, 16/12/2026)

- **Estados como pide el CLAUDE.md del módulo:** con seña, `retenida` por `RESERVAS_MINUTOS_RETENCION` (15); sin seña, `confirmada` directo. `confirmar()` y `cancelar()` son las únicas que cambian el estado de una reserva viva; `vencer_retenidas()` pasa a `vencida` las que vencieron. Una transición que no existe levanta `TransicionInvalida` con un texto claro (cancelar una vencida, confirmar una cancelada, cancelar un turno que ya empezó).
- **`confirmar()` no la llama ninguna tool ni ruta pública:** confirmaría sin cobrar la seña. La va a llamar el aviso de pago. Un test lo controla leyendo el código de `mcp_server.py` y `rutas.py`. *(Desde el día 3: el aviso de pago confirma con `registrar_pago()`, que hace la misma transición; `confirmar()` quedó para los tests de la máquina de estados. También cambian el estado `cancelar_sin_link()` y, desde el día 4, `cancelar_por_el_negocio()`.)*
- **`confirmar()` siempre vuelve a ocupar los bloques**, también para una retenida vigente: si la reserva se leyó vieja (otro la venció y tomó el horario mientras tanto), da `HorarioOcupado` y nunca queda una confirmada sin horario. La reserva se lee con `populate_existing` al tomar su fila, por la misma razón.
- **Cancelar una cancelada no es un error:** devuelve la reserva con el aviso «ya estaba cancelada». Así, si se cortó la respuesta y el agente reintenta, no le dice a la persona que no se pudo. Por eso `cancelar_reserva` es `idempotentHint: true`.
- **`cancelar()` exige decir el teléfono** (`telefono=...`, sin valor por defecto). `telefono=None`, escrito a propósito, es el negocio (para el panel); un test controla que las tools y las rutas siempre pasen el de quien llama. *(Día 4: ahora exige el código para ver y cancelar, `codigo=...`; el negocio cancela con `cancelar_por_el_negocio`, solo desde el panel.)*
- **Un solo reloj:** `reservas._ahora()` usa el de `disponibilidad`. Los tests fijan uno y vale para horarios y reservas.
- **El id de la reserva es `uuid4().hex`** (32 caracteres al azar): no se puede adivinar ni recorrer. Es lo que se le pasa a la persona como «código de reserva». *(Día 4: ahora se llama «número de reserva»; «código» es solo el código para ver y cancelar.)*
- **Idempotencia solo para reintentos de verdad** (se aparta de lo que pide el punto A; Valentino lo aprobó así el 16/12/2026): el mismo teléfono, el mismo horario y el mismo nombre (sin tildes ni mayúsculas), dentro de los minutos de retención, devuelven la misma reserva (`ya_existia: true`) sin estirar `vence`. Fuera de eso, quien llama recibe el mismo «ya no está libre» que cualquiera: con solo el teléfono de otra persona y un horario ocupado no se averigua si tiene turno ni se consigue su código (que alcanza para cancelarla). Con su nombre y su teléfono sí, durante esos 15 minutos: es el precio de la idempotencia que pide el día 2 (ver límites conocidos). El teléfono se compara como en ver y cancelar: con el nombre y el horario de una reserva ajena, cada teléfono equivocado cuenta para los 5 por día de esa reserva, así reservar no sirve para adivinarlo.
- **Tope de 3 retenidas vivas por teléfono,** contado dentro de la misma transacción con un candado por teléfono (`pg_advisory_xact_lock` en Postgres, `BEGIN IMMEDIATE` en SQLite): 6 pedidos a la vez del mismo teléfono retienen exactamente 3. Las confirmadas no cuentan (ver límites conocidos).
- **Si el horario ya pasó, quedó dentro de la anticipación o está más allá de los 30 días, se dice el motivo** (`DatoInvalido`, 422 por REST; desde la ronda del 25/12, «ya pasó» y «muy cerca» son `HorarioPasado` y dan 409, ver más abajo). «Ya no está libre» (`HorarioOcupado`, 409) queda para cuando otro lo tomó o el horario ya no es de atención: si no, quien tardó 2 minutos en reservar el primer turno creería que otra persona se lo ganó.
- **Teléfono normalizado con `phonenumberslite`** (la versión sin datos de geolocalización): se guarda y se compara como `+549` + 10 dígitos (área + número), venga como venga («011 15…», «+54 11…», «15…» con característica). Tiene que ser de Argentina y tener característica. En las respuestas va enmascarado: `+549******1234`. El email, si viene, también: `a***@ejemplo.com`.
- **El nombre y el email se revisan por palabras de salud** («dolor», «muela», «urgencia», «consulta», «motivo»…): si aparecen, error y no se guarda nada. En el email, lo de antes de la @ se mira con la misma lista. El dominio se mira entero (también la terminación y las partes en punycode, que son texto con tildes) con la misma lista menos las especialidades y los servicios (ortodoncia, implantes, urgencia, consulta, cirugía, diagnóstico…), que son justo los nombres de los dominios de clínicas. «ana@dolor-de-muela.com», «ana@gmail.embarazada» y «ana@soy-diabetica.com.ar» no pasan; «dra.lopez@ortodoncia-palermo.com.ar» sí. Un dominio que nombra una enfermedad («diabetes.org.ar») tampoco pasa: el email es opcional y se deja vacío. Las palabras pegadas en camelCase («dolorDeMuela») cuentan separadas. Se probaron nombres reales que se parecen (Dolores, Remedios, Consuelo, Socorro, Salud): pasan.
- **El nombre de la persona se compara y se guarda como vino** (limpio, una línea, hasta 80 caracteres, solo letras, espacios, apóstrofos, guiones y puntos).
- **Canal de origen en `origen`,** de una lista fija: `claude`, `chatgpt`, `gemini`, `web`, `whatsapp`, `otro`. Por MCP, primero `clientInfo.name` y, si no dice nada conocido, el User-Agent (el modo sin estado no manda el nombre del cliente en cada llamada). Se buscan pedazos conocidos («claude», «anthropic», «local-agent-mode», «openai», «chatgpt», «codex», «gemini»; «Google» solo como User-Agent exacto, que es el de la app de Gemini). Lo que no se reconoce es `otro`; el texto del cliente nunca se guarda. El nombre lo escribe el cliente: sirve para contar, nunca para dar permisos. Por REST, siempre `web`.
- **Ver y cancelar piden el código y el teléfono, y si no coinciden responden igual que si la reserva no existiera.** La comparación es de tiempo constante. Un mismo código admite como mucho 5 teléfonos equivocados en 24 horas, sumando todas las conexiones (ventana deslizante, en memoria): pasado eso, también el teléfono correcto recibe «no existe» hasta que el más viejo cumple 24 horas. La cuenta: con un código que circuló y la máscara «+549******1234», si se supone la característica 11 quedan unos 9.000 números posibles; a 5 por día, en los 30 días que se puede reservar adelante se prueban 150 (menos del 2%). Con característica de 4 cifras (2254, Pinamar) quedan unos 30 y se adivina en unos 6 días: ver límites conocidos. Las reservas trabadas se guardan aparte del tope de 20.000 de la tabla común: si no, equivocarse en miles de reservas propias destrabaría una ajena. Se probó contar por conexión, para que quien tiene un código ajeno no le trabe la reserva a la dueña, y se descartó: un /56 de IPv6 de una casa ya son 256 conexiones, así que multiplicaba los intentos. *(Día 4: cancelar pide el código para ver y cancelar, y ver se hace con ese código o con el teléfono, este último solo hasta que termina el turno. Los 5 teléfonos equivocados traban solo ver con el teléfono: con el código se ve y se cancela igual. Ver la sección del día 4.)*
- **Ninguna tool ni ruta acepta campos de más.** El SDK descartaría `motivo` sin avisar; se rechaza con un texto claro y no se hace nada, para que nadie crea que quedó anotado. Por MCP se leen los argumentos crudos del pedido (`ctx._input_params`, un atributo privado del SDK: si cambia, falla un test); por REST, el modelo del cuerpo deja pasar los campos de más y la ruta los rechaza, para no repetir el valor en el error. Lo mismo para los parámetros de la dirección que la ruta no declara (`?motivo=…`). El error nombra lo que sobró solo si tiene forma de nombre de campo y no es un dato de salud (o es un nombre de campo libre conocido, como `motivo` o `sintomas`): el nombre también es texto libre, y «?embarazada de 12 semanas=1» lleva el dato en el nombre. Si no, dice «campos de más» o «argumentos de más», sin nombrarlos.
- **Un pedido mal armado tampoco repite lo que se mandó.** Si falta un argumento o tiene el tipo equivocado, por MCP el error lo arma el SDK antes de llegar a la tool y por defecto copia todo lo que vino (también un `motivo` de más o el teléfono): los modelos de argumentos se rearman con `hide_input_in_errors`, que deja el campo y el motivo del error sin el valor (se llega a ellos por `_tool_manager`, otro atributo privado del SDK: si cambia, falla un test). Por REST, las rutas del módulo usan un tipo de ruta propio (`_Ruta` en `rutas.py`) que arma el 422 en castellano, con `detail` como texto («El pedido no es válido: falta «telefono».»), en lugar del 422 de FastAPI, que copia el cuerpo en `input`. No hizo falta tocar `main.py`.
- **Límite por IP: 30 llamadas a tools por minuto** (`RESERVAS_MCP_LLAMADAS_POR_MINUTO`), ventana deslizante en memoria, con tope de 20.000 IPs (se olvidan las más viejas) y de cero en cada arranque de la app. Cuentan solo las llamadas a tools: si se cortara `initialize` o `tools/list`, el agente perdería la conexión en medio de una reserva sin ningún texto que explique qué pasó. Pasado el límite, la tool devuelve un error que le llega al modelo como texto (HTTP 200), no un 429. Una IPv6 cuenta por su /64.
- **La IP en Render:** si existe `RENDER=true` (Render la define en todos sus servicios) y la conexión viene de adentro (IP privada, loopback o 100.64/10: el proxy de Render), se lee `X-Forwarded-For` de derecha a izquierda: se saltean las IP internas de Render, después una del borde de Cloudflare (Render pone Cloudflare delante; rangos de cloudflare.com/ips) y la siguiente es la que vio Cloudflare. Nunca la primera de la lista, que la escribe el cliente. Si la cadena no tiene esa forma, la IP pública más a la derecha; si no hay ninguna, la de la conexión. Fuera de Render, o si la conexión viene de una IP pública, solo la conexión. No se usa `True-Client-IP` (en Render la pisa su propio Cloudflare). *(Ensayo en Render, 19/12/2026: en Render la IP sale de `CF-Connecting-IP`, y `X-Forwarded-For` queda solo para lo que llega sin esa cabecera. Ver «Ensayo en Render».)*
- **No hay que tocar `FORWARDED_ALLOW_IPS` de uvicorn** (ni pasarle `--proxy-headers` con `*`): la cuenta de arriba necesita la conexión real. Si uvicorn reescribiera la IP de la conexión con `X-Forwarded-For`, tomaría la que el cliente quisiera. *(Ensayo en Render, 19/12/2026: sigue sin cargarse, pero no alcanzaba: uvicorn ya confía solo en `127.0.0.1`, y en Render la conexión llega justo de ahí. Ver «Ensayo en Render».)*
- **Los POST de la API REST tienen el mismo límite, en un balde aparte.** La web llama a la API desde el navegador, así que la IP es la de cada persona.
- **Errores de la base:** «probá de nuevo» (`BaseOcupada`, 503 por REST) solo para esperas (base trabada, candado que no llegó a tiempo, deadlock, conexión caída o cortada por el servidor, base que está arrancando, conexión que no se pudo abrir, pool lleno). Una conexión que no se pudo abrir puede ser también una clave mal puesta: esa queda en el log como «no se pudo conectar a la base». Cualquier otro error de la base sale como `ErrorInterno` (500), y al log va solo el tipo y el código del error: nunca el texto, que trae los datos del cliente. Las consultas (buscar negocios, ver servicios, ver horarios) no pasan por la transacción de `reservas.py`: `mcp_server` y `rutas` las envuelven en `reservas.errores_de_la_base()`, que da los mismos errores.
- **La reserva trae la dirección y la zona del negocio,** para que el agente no invente dónde es, y `link_pago: null` hasta que se conecte el pago. `proximo_paso` dice que hay que guardar el código de reserva: sin él no hay forma de ver ni cancelar. *(Día 4: dice que guarde el número de reserva y cómo ver y cancelar: con el mail, con el link de la web, o con el teléfono y el negocio.)*
- **`buscar_negocios` busca con las palabras de la gente:** sinónimos de rubro (dentista → odontologia) y de zona (Capital Federal → CABA), y la zona se busca también en la dirección. Se filtra en Python: hoy son pocos negocios y así anda igual en SQLite y Postgres. Con 0 resultados, un aviso pide menos filtros; con más de 20, uno pide afinar.
- **El demo no se mezcla con negocios reales:** sale en `buscar_negocios` solo si el texto tiene la palabra «demo» («demo», «Consultorio Demo») *(Día 7: ya no sale tampoco en una base sin negocios reales: solo con «demo».)* Un pedazo de su nombre no alcanza: «consultorio» es parte del nombre de muchos negocios de verdad. Y al revés: si se pide «demo», sale solo el demo, aunque un negocio real tenga «demo» adentro del nombre o la dirección (Estética Demonte): mezclarlos haría que un agente reserve de verdad creyendo que prueba. Sigue diciendo que es de demostración en cada respuesta, y en una reserva `proximo_paso` empieza con «Reserva de prueba en un negocio inventado: no hay turno real.».
- **Las instrucciones del servidor piden avisarle a la persona** que su nombre y su teléfono se le pasan al negocio solo para el turno, y nunca preguntar el motivo de la consulta ni datos de salud.
- **REST para la web:** las mismas funciones que las tools y los mismos textos de error, con su código HTTP (404, 409, 422, 429, 503, 500). Ver y cancelar son POST con el teléfono en el cuerpo: en la dirección quedaría en logs e historiales. Reservar devuelve 201 si la creó y 200 si ya existía.
- **`ver_horarios` no cambió su contrato.** Recibe el contexto de MCP para contar el límite y rechazar argumentos de más, que no se ven en su esquema.
- **CI:** `.github/workflows/reservas-tests.yml` corre `pytest` entero en cada PR a `puente` con un Postgres 16 de servicio, para que la concurrencia se pruebe contra Postgres de verdad.

## Seña con el Mercado Pago del negocio (día 3, 17/12/2026)

La doc de Mercado Pago Argentina se leyó el 16/12/2026 en www.mercadopago.com.ar (las páginas en castellano y sus `.md`), junto con el código de los 7 SDK oficiales. Los tests usan un Mercado Pago simulado (`api/tests/reservas/mp_falso.py`, con `httpx.MockTransport`): nada de esto se probó todavía contra Mercado Pago de verdad.

### Qué se eligió de la doc, y por qué

- **Checkout Pro con Preferencias, no con Órdenes.** La doc dice que Órdenes es lo «Recomendado» para una integración nueva y que Preferencias «continuará siendo soportada» (https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro-orders/overview). Pero para marketplace, que es lo nuestro (cobrar con el token de otra cuenta), la única guía vigente es la de Preferencias con el token OAuth del vendedor (https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-preferences/how-tos/integrate-marketplace); no hay guía de marketplace con Órdenes (esa página da «Not found»). Además, Órdenes pide el email de quien paga en cada orden (acá el email es opcional), no tiene `notification_url` por orden y no acepta credenciales de prueba (https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro/create-order/post). Se pasa a Órdenes cuando Mercado Pago documente el marketplace ahí.
- **OAuth con PKCE (S256).** La doc lo ofrece como «no obligatorio» y «recomendado» (https://www.mercadopago.com.ar/developers/es/docs/security/oauth/creation, https://www.mercadopago.com.ar/developers/es/docs/security/oauth/best-practices). Hay que prenderlo también en la aplicación (Editar → Configuración avanzada): con eso prendido, Mercado Pago exige `code_challenge`. `MP_RESERVAS_PKCE=0` lo apaga si la aplicación no lo tiene (mandar el `code_verifier` con PKCE apagado no está documentado y la doc avisa que los parámetros de más dan error). El `code_verifier` no se guarda: sale del id del link y de `RESERVAS_CLAVE_CIFRADO`. Cada link guarda si se pidió con PKCE (`res_conexiones_mp.pkce`) y la vuelta canjea igual que se pidió: si se cambia `MP_RESERVAS_PKCE` con links ya mandados, esos links siguen andando (mandar un `code_verifier` sin haber mandado `code_challenge` puede dar error, https://datatracker.ietf.org/doc/html/rfc7636#section-4.5).
- **Adonde se manda al dueño a autorizar:** `https://auth.mercadopago.com/authorization`, la de la página de OAuth de Argentina (https://www.mercadopago.com.ar/developers/es/docs/security/oauth/creation), con `client_id`, `response_type=code`, `platform_id=mp`, `state` y `redirect_uri`. La guía de Split usa `auth.mercadopago.com.ar`: si una no anda, `MP_RESERVAS_AUTORIZACION` elige la otra sin tocar el código (solo acepta esas dos).
- **Canje y renovación** con `POST https://api.mercadopago.com/oauth/token` (https://www.mercadopago.com.ar/developers/es/reference/authentication/oauth/_oauth_token/post, https://www.mercadopago.com.ar/developers/es/docs/security/oauth/renewal): el `code` dura 10 minutos y se usa una vez (https://www.mercadopago.com.ar/developers/es/docs/security/oauth/introduction). Se exige que la respuesta traiga `access_token`, `refresh_token`, `user_id` y `expires_in`. El permiso `offline_access` no se exige: si no viene, el negocio se conecta igual, la página de vuelta le avisa que en unos meses va a tener que volver a conectar, y si la renovación falla pasa a «volver a conectar» (ver Renovación). `test_token: "true"` va solo con `MP_RESERVAS_TOKENS_DE_PRUEBA=1`, para vincular una cuenta Vendedor de prueba.
- **`marketplace_fee: 0`, como pide la regla 1.** La referencia dice que vale 0 por defecto y que «solo se puede enviar si también se ha definido un marketplace válido» (https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro-preferences/create-preference/post), sin decir si con el token de un vendedor alcanza. Se manda 0; si Mercado Pago lo rechaza con un error que nombra el marketplace, se vuelve a crear sin el campo, que vale 0 igual. Nunca se crea con otro valor.
- **Vencimiento del link:** `expires: true` con `expiration_date_from` (ahora menos 5 minutos, por diferencias de reloj) y `expiration_date_to`, en hora argentina con milisegundos y `-03:00`, como los ejemplos de la doc (https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-preferences/additional-settings/term-of-preference).
- **`binary_mode: true`:** el pago queda aprobado o rechazado en el momento, nunca pendiente (https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-preferences/additional-settings/binary-mode). Un pago pendiente no sirve para una retención de 15 minutos.
- **Se excluye solo `ticket`** (Rapipago, Pago Fácil): es el único tipo offline que la doc lista (https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro-preferences/payment-methods/get). `atm` no figura como tipo, así que no se manda.
- **El link es el `init_point`** de la respuesta. `sandbox_init_point` no se usa: la doc dice que no hace falta y con cuentas de prueba se paga en el `init_point`.
- **El pago se lee de `GET /v1/payments/{id}` con el token del negocio** (https://www.mercadopago.com.ar/developers/es/reference/online-payments/checkout-pro-preferences/get-payment/get). La doc da `collector_id` como número o como texto, y `transaction_amount` como número o como texto: se comparan como números (enteros y decimales exactos).
- **Avisos (webhooks) con firma `x-signature`** (https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-preferences/payment-notifications y https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-orders/resources/notifications/webhooks): manifiesto `id:<data.id>;request-id:<x-request-id>;ts:<ts>;` (sin las partes que no vienen), HMAC-SHA256 en hexadecimal con `MP_RESERVAS_WEBHOOK_SECRET`, comparado en tiempo constante. `data.id` sale de la dirección (es lo firmado), nunca del cuerpo, que no está firmado. Las claves del encabezado se leen sin importar mayúsculas y se ignoran versiones que no conocemos (`v2`).
- **`ts` viejo se rechaza, como pide el día 3.** La doc no da un margen y dice que `ts` está en milisegundos, pero sus capturas de 2026 y los SDK oficiales lo usan en segundos: se reconoce por la cantidad de dígitos (13 o más, milisegundos), como hace el SDK de Go. Margen: 5 minutos para los dos lados (`RESERVAS_MP_SEGUNDOS_AVISO`, 300), el que usan los SDK. La doc no dice si un reintento de Mercado Pago llega con un `ts` nuevo: si llega con el viejo, ese aviso se rechaza y el pago lo encuentra la búsqueda periódica (ver abajo).
- **Avisos con formato IPN** (`?topic=…&id=…`): traen un `x-signature` que no se puede validar (https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-orders/resources/notifications/ipn). Se reconocen por la dirección, se responde 200 y no se usan.
- **Responder enseguida:** Mercado Pago espera 22 segundos y reintenta todo lo que no sea 200 o 201 (a los 15 minutos, 30 minutos, 6 horas, 48 horas y 3 veces a las 96 horas). La ruta valida la firma, guarda el aviso y devuelve 200; la consulta del pago corre después, en segundo plano. Un test con un Mercado Pago lento comprueba que el 200 sale antes de la consulta.
- **El aviso se identifica por el `id` del cuerpo** («Use it for idempotency control», https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-preferences/additional-settings/optional-notifications), guardado como texto junto con el tipo; si no viene, por el `x-request-id`. Un mismo pago genera varios avisos (creado, actualizado): por eso no se deduplica por el pago, y el pago repetido lo frena el UNIQUE de `res_pagos.mp_payment_id`.
- **Los pagos de prueba no mandan avisos a la `notification_url`** («Test payments, created with test credentials, will not send notifications», https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-preferences/payment-notifications). Por eso la búsqueda periódica, que los encuentra igual.
- **Cuentas de prueba:** la aplicación tiene que ser de la cuenta real (una cuenta de prueba no ve credenciales), y Vendedor y Comprador de prueba del mismo país (https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-preferences/test-accounts). Que el recorrido entero de marketplace funcione con cuentas de prueba la doc no lo garantiza: hay que probarlo.
- **Desvinculación (`mp-connect`)**: solo llega a la URL del panel de Mercado Pago, no a la `notification_url` (https://www.mercadopago.com.ar/developers/es/docs/checkout-pro-preferences/additional-settings/optional-notifications, https://www.mercadopago.com.ar/developers/es/docs/security/oauth/management). Si llega, se guarda y no se usa: el permiso quitado se nota igual en la próxima renovación o al crear un link.

### Cómo quedó

- **Las prioridades de este día ceden ante lo que ya estaba decidido:** el prompt pide que el link venza «igual que la retención»; decisiones.md (día 1) dice que tiene que dejar de cobrar un par de minutos antes, para que el aviso llegue antes de que otro pueda tomar el horario. Ganó decisiones.md: el link cobra hasta `vence` menos 2 minutos (`pago_hasta`), y la retención sigue siendo de 15. La respuesta dice las dos horas.
- **Conectar:** el panel pide un link (`POST /api/reservas/admin/negocios/{id}/mercadopago/conexion`, con `ADMIN_CLAVE`) y se lo manda al dueño. El `state` lleva un id al azar de `res_conexiones_mp`, el vencimiento (60 minutos) y una firma HMAC (con una clave derivada de `RESERVAS_CLAVE_CIFRADO`) que lo ata al negocio. A la vuelta se marca usado en la misma sentencia que lo controla (solo uno de varios pedidos a la vez lo usa), y pedir un link nuevo anula el anterior. Así un link no sirve dos veces, no sirve vencido y no sirve para conectar la cuenta de un negocio a otro.
- **Los tokens se guardan cifrados** con Fernet y una clave derivada (HKDF) de `RESERVAS_CLAVE_CIFRADO`. Se guarda también el `user_id` de Mercado Pago del negocio: es el cobrador que se exige en cada pago. Desconectar borra los tokens y deja el `user_id`, para reconocer pagos que entren después.
- **Renovación:** el token dura 180 días; se renueva solo cuando le quedan menos de 30, en la tarea periódica o al crear un link. El `refresh_token` sirve una sola vez, así que la renovación va con un candado por negocio (uno en el proceso y la fila del negocio tomada en Postgres): 5 pedidos a la vez renuevan una vez. Qué pasa si falla:
  - **Mercado Pago no deja renovar** (`invalid_grant` o `expired_grant`: el dueño quitó el permiso, o el permiso de renovar se venció): si el token de ahora todavía vale, se sigue cobrando con él hasta que vence, se borra solo el `refresh_token` y se le avisa al negocio que tiene que volver a conectar (`mp_reconectar`, con la fecha en el panel). Deja de tomar señas nuevas un rato antes de que venza: cuando el permiso ya no dura lo que la retención más 30 minutos (`MARGEN_PARA_CONSULTAR`), porque el link cobraría y el pago no se podría consultar. Si el token ya venció, se borran los tokens y el negocio queda «sin cobro», con un aviso (`mp_sin_cobro`). Si el dueño de verdad quitó el permiso, el token tampoco sirve para crear el link: la reserva no se toma con seña y da «este negocio todavía no toma reservas con seña».
  - **Mercado Pago caído o un error de configuración nuestro:** no se borra nada. Si el token todavía vale se sigue usando; si ya venció, ese negocio no ofrece seña (`toma_senas: false`) hasta que la renovación ande.
  - **Mercado Pago renovó pero no pudimos guardar** (la base falló justo después): el `refresh_token` viejo ya no sirve, así que se reintenta guardar 3 veces; si igual se pierde, va un error al log y el negocio queda como en el caso anterior hasta que vence (después, a volver a conectar). Nunca se escribe el token ni el error crudo de la base.
  - **La renovación trae otro `user_id`:** no se guarda (sería otra cuenta cobrando) y se trata como «no deja renovar».
  - Nunca rompe una reserva: da «este negocio todavía no toma reservas con seña».
- **Sin Mercado Pago no se reserva con seña:** si el servicio pide seña y el negocio no toma señas (nunca conectó, desconectó, perdió el permiso, el permiso venció y no se pudo renovar, el token guardado no se puede leer con la `RESERVAS_CLAVE_CIFRADO` de ahora, o falta configurar una variable del servidor), `reservar` no retiene nada y devuelve «Este negocio todavía no toma reservas con seña…» (409 por REST). `ver_servicios` lo dice con `toma_senas` y `se_puede_reservar`, y el panel dice cuál de esas es. Si falta una variable, al log va su nombre, nunca su valor (y si `RESERVAS_CLAVE_CIFRADO` está pero es corta, el panel dice que tiene que tener al menos 32 caracteres).
- **Un pedido repetido gana sobre «sin cobro»:** si la misma persona repite la misma reserva (la idempotencia del día 2) después de que el negocio dejó de tomar señas, recibe la reserva que ya tenía en vez del error. El error es solo para reservas nuevas.
- **Un link que ya no se puede comprobar no se entrega:** si el pago de esa reserva ya no se podría consultar (el negocio se desconectó, perdió el permiso, cambió `RESERVAS_CLAVE_CIFRADO`, o el permiso vence antes de que termine la retención y 30 minutos más, y no hay con qué renovarlo: ni `refresh_token` ni `MP_RESERVAS_CLIENT_ID`/`SECRET`), `reservar` repetido y `ver_reserva` muestran la reserva retenida sin `link_pago` y le dicen a la persona que no lo pague: un pago ahí no confirmaría el turno. La reserva vence sola. Si falta la clave de los avisos o la dirección de vuelta, o el client id o el secret mientras el permiso no venció, el link se sigue mostrando: no se toman reservas nuevas con seña, pero el pago de una ya retenida se consulta igual con la búsqueda periódica. Y si hay con qué renovar pero la renovación falla (Mercado Pago no responde o rechaza las credenciales de la aplicación), el link también se sigue mostrando: no se sabe hasta que se intenta, y cuando la renovación vuelve a andar la búsqueda encuentra el pago (hasta 3 días después).
- **Primero la reserva, después Mercado Pago:** se retiene el horario (commit), y recién después se crea la preferencia, fuera de la transacción. Si Mercado Pago falla, el horario se suelta y vuelve «No pudimos generar el link…» (503 con `Retry-After: 60`); si es un pedido repetido de una reserva que ya estaba, esa reserva queda y vence sola.
- **El mismo pedido devuelve el mismo link:** el link se guarda en `res_pagos` y el pedido repetido (la idempotencia del día 2) lo devuelve sin crear otra preferencia. Si dos pedidos iguales llegan justo a la vez, los dos pueden crear una preferencia, pero se guarda y se entrega una sola.
- **La preferencia no lleva datos de la persona:** título «Seña: <servicio> en <negocio>», monto, ARS, y el código de reserva como `external_reference`. *(Día 4: el número de reserva; el código para ver y cancelar nunca va a Mercado Pago.)*
- **Antes de entregar el link se controla** que sea de Mercado Pago (`https://…mercadopago.com` o `.com.ar`) y que la respuesta traiga un `collector_id` igual a la cuenta del negocio. Si no viene, o es otro, no se entrega (la referencia de Mercado Pago lo devuelve siempre al crear la preferencia).
- **Regla 1, con dos barreras:** `mp_api` solo acepta un `TokenDelNegocio` (lo arma `pagos_mp` desde el token guardado del negocio dueño de la reserva) y se niega, sin mandar nada, si el token es igual a una credencial de Aparecé (`MP_ACCESS_TOKEN` y `MP_WEBHOOK_SECRETO` de cobros, el secreto de la aplicación o el de los avisos). Y los tests de seña y de avisos corren con un control que falla si una preferencia se crea con un token que no sea el del negocio dueño de la reserva.
- **Un aviso nunca confirma por sí solo:** se guarda, y después se consulta el pago con el token del negocio dueño de la reserva (el `user_id` del aviso solo sirve para elegir con qué token leer la referencia). Se confirma solo si: está aprobado, `external_reference` es esa reserva, el id es el del aviso, el cobrador es el `user_id` de ese negocio, es un pago real (`live_mode`; con cuentas de prueba solo si `MP_RESERVAS_TOKENS_DE_PRUEBA=1`), la moneda es ARS y el monto es la seña. Lo demás queda anotado en `res_eventos_mp.resultado` y no confirma. Si el monto o la moneda no coinciden, además se le avisa al negocio (`pago_no_coincide`), una vez por pago. Un cobrador distinto no: esa plata no está en su cuenta.
- **Devoluciones y contracargos:** si llega un aviso de un pago que ya teníamos y Mercado Pago dice que está `refunded` o `charged_back`, el pago queda `devuelto` y `sena_pagada` pasa a `false`. Si era la seña de una reserva confirmada, se le avisa al negocio (`sena_devuelta`): la reserva sigue confirmada y el negocio decide si la mantiene o la cancela. Aparecé no la cancela sola. Si era un `pago_doble` o un `pago_sin_turno` (el negocio lo devolvió, como se le pidió), solo queda anotado `devuelto`. *(Día 5: si el que se devuelve es el que valía y hay otro `pago_doble`, ese pasa a valer y no se avisa: ver «Revisión adversarial de toda la rama».)*
- **Pago tardío** (llega con la reserva vencida): si el horario sigue libre, se confirma y se vuelve a ocupar (`ocupar_bloques` decide, en la misma transacción). Si no, el pago queda `pago_sin_turno` y se avisa al negocio para que devuelva o reprograme. Lo mismo si la reserva estaba cancelada o el turno ya empezó. *(Día 5, ronda 4: «ya empezó» se mira con la hora del pago, no con la del aviso; y un turno que ya terminó no se confirma.)*
- **Cancelar con el link todavía vivo:** Mercado Pago no tiene una forma documentada de apagar una preferencia antes de su vencimiento. Si la persona cancela una reserva con seña mientras el link todavía cobra, `ver_reserva` y `cancelar_reserva` le dicen que no lo pague y hasta qué hora sigue cobrando; si lo paga igual, queda `pago_sin_turno` y el negocio lo devuelve.
- **Pago doble:** vale el primero; el segundo queda `pago_doble` con un aviso al negocio para que lo devuelva *(día 5: para que devuelva uno de los dos, cualquiera)*. Tres pagos a la vez para una reserva: una confirmada y dos `pago_doble` (lo prueba un test).
- **Aparecé no devuelve plata sola:** no hay ninguna llamada a devoluciones. Los avisos al negocio quedan en `res_avisos` y se ven en el panel (`GET /api/reservas/admin/avisos`); el mail va con el día de los avisos. *(Día 4: hecho, salen también por mail.)*
- **Búsqueda periódica cada 2 minutos** (`RESERVAS_MP_MINUTOS_TAREA`): renueva los tokens que vencen (y deja sin cobro a los que vencieron sin poder renovar), reintenta los avisos que quedaron sin procesar (Mercado Pago no respondió, la app se reinició; solo los que tienen más de un minuto, para no pisarse con el que se está procesando) y busca en Mercado Pago (`/v1/payments/search` por `external_reference`, con el token del negocio) los pagos aprobados de las reservas con link. Cubre los pagos de prueba, los avisos perdidos y el caso de que los avisos de la `notification_url` no vengan firmados con nuestra clave. Pasa por los mismos controles que un aviso.
  - **Qué reservas mira:** las recientes, que son todas las que tienen link de pago y vencieron hace menos de 60 minutos (`BUSCAR_HASTA`), en cualquier estado (también las confirmadas, canceladas o vencidas, para encontrar un segundo pago o uno tardío), primero las que todavía no tienen un pago y entre ellas las más nuevas. Y las viejas: las que siguen sin ningún pago hasta 3 días después de su vencimiento (`DIAS_PARA_REINTENTAR`), porque la tarea pudo no correr un rato (el servicio gratis de Render dormido, la base o Mercado Pago caídos) y el pago tiene que aparecer igual: se confirma si el horario sigue libre, o queda `pago_sin_turno` con su aviso. Pasados esos 3 días ya no se busca.
  - **Cuántas por vuelta:** como mucho 50 (`TOPE_POR_VUELTA`), y de esos lugares, 10 (`CUPO_VIEJAS`) son para las viejas si las hay, así las recientes no las tapan. Si hay más de las que entran, van por turnos: la mitad de los lugares va siempre a las primeras de la lista, y la otra mitad rota entre las demás (cada vuelta sigue donde terminó la anterior, contando las vueltas y no la hora, así una vuelta lenta no hace saltear a nadie; la cuenta arranca en un número al azar, así un proceso que se reinicia seguido, como el de Render gratis que se duerme, no vuelve siempre a las mismas), y ninguna queda sin mirar (va un aviso al log). Los pagos que ya tenemos no se vuelven a consultar.
  - **Cada parte por separado:** si una parte, una reserva o un pago encontrado falla (la base ocupada un instante, por ejemplo), va al log, se reintenta en la vuelta siguiente y las otras siguen, también las demás del mismo negocio; cada reserva se controla con la hora del momento (no con la del principio de la vuelta), y un negocio cuyo token no anda (no hay, o Mercado Pago lo rechaza y no se puede renovar, o rechaza también el renovado) se saltea en esa vuelta: una sola renovación por negocio por vuelta.
  - **Un aviso que falla no rompe nada:** el procesamiento de un aviso nunca tira un error para afuera (va el tipo al log y el aviso queda para reintentar), y el aviso al negocio de un mismo pago se anota una sola vez aunque lleguen dos a la vez (se toma la fila de la reserva).
- **Errores y logs:** al log van tipos, ids y códigos; nunca tokens, claves, el `code` del OAuth, ni el cuerpo de un pago o de una respuesta de Mercado Pago. Los errores de Mercado Pago se guardan como un código corto. La dirección de vuelta del OAuth trae el `code` en la query: un filtro lo saca del registro de accesos de uvicorn. Un test junta todos los logs de un recorrido entero (conectar, renovar, reservar, avisar, fallar) y controla que no aparezca ningún secreto.
- **Panel con `ADMIN_CLAVE`:** si no está configurada, las rutas del panel responden 503 (cerradas), no quedan abiertas. *(Día 5, ronda 3: también si tiene menos de 32 caracteres.)*
- **El demo no cobra:** su seña es simulada (queda retenida sin link y vence sola), salvo `RESERVAS_DEMO_COBRA=1` con un Mercado Pago conectado al demo, para probar de punta a punta. Con `RESERVAS_DEMO_COBRA=1`, la seña sigue simulada mientras el demo no esté conectado, falte configurar algo o su permiso no se pueda leer (el panel dice por qué). Si está conectado pero su permiso venció y no se puede renovar (Mercado Pago no responde o rechaza las credenciales de la aplicación), se porta como un negocio real: `toma_senas: false`, y reservar con seña da «Este negocio todavía no toma reservas con seña…». Si el dueño quitó el permiso, la primera reserva con seña da ese error, se borran los tokens y desde ahí el demo vuelve a la seña simulada (ya no está conectado).
- **Retención de al menos 5 minutos:** `RESERVAS_MINUTOS_RETENCION` por debajo de 5 se toma como 5. Con menos, el link (que deja de cobrar 2 minutos antes) casi no daría tiempo a pagar.
- **Variables nuevas:** `MP_RESERVAS_CLIENT_ID`, `MP_RESERVAS_CLIENT_SECRET`, `MP_RESERVAS_REDIRECT_URI` (https; de su dominio sale también la `notification_url`), `MP_RESERVAS_WEBHOOK_SECRET`, `RESERVAS_CLAVE_CIFRADO`. Opcionales: `MP_RESERVAS_WEBHOOK_SECRET_ANTERIOR` (para cambiar la clave de los avisos sin perder los reintentos), `MP_RESERVAS_PKCE`, `MP_RESERVAS_TOKENS_DE_PRUEBA`, `MP_RESERVAS_AUTORIZACION`, `RESERVAS_DEMO_COBRA`, `RESERVAS_MP_SEGUNDOS_AVISO`, `RESERVAS_MP_MINUTOS_TAREA`. Si falta una, el módulo arranca igual y lo que la necesita dice cuál falta. Ver deploy.md.

## Código para ver y cancelar, avisos por mail y página de reservas (día 4)

Lo pidió el prompt del día 4. Donde chocó con lo que ya estaba decidido acá, ganó esto y se dice en el PR.

### Código para ver y cancelar

- **Qué es:** un secreto de 32 caracteres (letras, números, «-» y «_»: 24 bytes al azar, 192 bits) que vale para una sola reserva de un solo negocio y vence cuando termina el turno. En la base va solo su huella (`res_accesos`): un sha256 de «res_acceso|negocio|reserva|código». Va sin clave del servidor porque con 192 bits no hay fuerza bruta posible, y así anda aunque falte `RESERVAS_CLAVE_CIFRADO` (un negocio sin seña no la necesita). Como la huella lleva el negocio y la reserva, un código no sirve para otra aunque alguien mueva filas. Nunca sale en la base en claro, en un log ni en una respuesta de la API.
- **«Número de reserva» y «código»:** el `reserva_id` pasó a llamarse «número de reserva» en todos los textos (tools, respuestas, mails, web). «Código» es solo el código para ver y cancelar. Con dos «códigos» la persona (o el agente) mandaba uno por el otro; si igual pasa el número como código, el error lo dice.
- **Quién lo genera:**
  - **El mail de confirmación:** el envío arma un código nuevo, guarda su huella y hace commit, y recién después manda el mail. Cada intento de envío lleva uno nuevo, y los anteriores siguen valiendo: un intento que «falló» por un corte pudo haber llegado.
  - **El navegador, en la web:** la pantalla de vuelta de Mercado Pago tiene que consultar con el código antes de que llegue el pago, y en ese momento el mail todavía no existe. La página genera el código (`crypto.getRandomValues`) y lo manda al reservar; la API guarda la huella. Así el código nunca viaja en una respuesta: lo inventa el teléfono de quien reserva, que es quien lo tiene que tener (lo pedía el pendiente del 16/12: «nunca sale en logs ni en respuestas»).
  - **Nunca un agente:** `reservar` por MCP no lo devuelve ni lo recibe. Devuelve `recibe_codigo` (si le va a llegar por mail) y `negocio.telefono`, y le dice al agente qué contarle a la persona.
- **Cancelar pide el código; el teléfono ya no alcanza.** Choque con el prompt: el prompt dice que ver y cancelar «aceptan el código además del teléfono»; el pendiente del 16/12 dice «sin el código del aviso no se ve ni se cancela» y dejaba abierto solo «si el teléfono sigue alcanzando para ver (no para cancelar)». Ganó decisiones.md: cancelar es solo con el código, y el teléfono quedó para ver. `reservas.cancelar(reserva_id, codigo=…)` exige el código; para el negocio hay `cancelar_por_el_negocio`, que solo llama la ruta del panel (con `ADMIN_CLAVE`). Un test controla que ninguna tool ni ruta pública cancele sin código.
- **Ver sigue andando con el teléfono, pero solo hasta que termina el turno** (decisión de hoy, la que dejaba abierta el pendiente). Una persona que reservó por un agente sin dejar email no tiene otra forma de saber si su pago entró. Cortarlo al terminar el turno cierra la ventana de un año para adivinar el teléfono (ver límites del día 2): queda como mucho la anticipación, 30 días. Pasado el turno da el mismo «no encontramos» y no cuenta como intento.
- **El camino del código no mira ni suma los 5 teléfonos equivocados:** un código no se adivina, y así quien tiene solo el número de otra persona ya no le puede trabar el turno: los 5 equivocados traban solo ver con el teléfono. Por eso un código que no parece al azar (menos de 12 caracteres distintos) se rechaza al registrarlo.
- **El pedido repetido no suma códigos:** el código de la web se registra solo si ese pedido crea la reserva. Si no, quien sabe el nombre, el teléfono y el horario de otra persona se agregaría un código para cancelarle el turno. La respuesta de la web trae `codigo_vale` para que la página sepa si su link anda. Y un reintento con un código que ya vale para la reserva viva de ese horario (la página lo reusa 30 minutos) devuelve esa reserva (`ya_existia`), aunque haya cambiado el nombre o el teléfono, aunque hayan pasado los 15 minutos de la idempotencia y aunque alguien haya gastado los 5 teléfonos equivocados: quien tiene el código es la dueña. Así, si la respuesta de reservar se perdió y la persona corrigió una letra antes de volver a tocar «Reservar», recibe su reserva y no un «ya no está libre» por su propio turno.
- **El link:** `{RESERVAS_WEB_URL}/turnos/#r=<número>&c=<código>`. Va en el fragmento (lo que sigue a `#`): el navegador no lo manda al servidor de la web ni a sus logs, y no sale en el `Referer`. La página lo guarda en la pestaña y lo saca de la barra (`history.replaceState`). En el mail van además el número y el código escritos, para dárselos a un agente.
- **`RESERVAS_WEB_URL` tiene que ser https** (o http a localhost, para probar en la compu). Si no, los mails van sin link, con el número y el código escritos: un link http se puede espiar en el camino, y con él se cancela el turno.

### Avisos por mail

- **Resend** (resend.com), por HTTPS: un POST con una sola clave, un plan gratis que no vence (100 mails por día y 3.000 por mes) y un encabezado `Idempotency-Key` de verdad (el mismo pedido con la misma clave, dentro de 24 horas, no sale dos veces). Por HTTPS y no por SMTP: Render no deja salir por los puertos de SMTP en el plan gratis. Los tests usan un Resend simulado (`tests/reservas/mail_falso.py`, con `httpx.MockTransport`).
- **Bandeja de salida (`res_envios`):** quien cambia la reserva anota el envío en **su** transacción (`avisos.anotar` o `avisos.anotar_reserva`): se guarda junto con lo que lo causó, o no se guarda. La clave UNIQUE del envío es el evento y su destinatario (`reserva_confirmada:<reserva>:persona:mail`), y se anota solo en el cambio de estado, que pasa una vez porque la fila de la reserva está tomada (`FOR NO KEY UPDATE`): un aviso de Mercado Pago repetido o en paralelo da un solo mail. El UNIQUE queda como red: si algún día otro camino anotara la misma clave, haría fallar esa transacción, así que todo camino nuevo que anote un envío tiene que pasar por el cambio de estado. La dirección no se copia ahí: se lee al mandar, de la reserva o del negocio.
- **Se manda después del commit, nunca adentro:** un hilo del proceso se despierta con el commit (con un rollback no se despierta) y la tarea periódica (cada 2 minutos) reintenta lo pendiente. Cada envío se toma con un UPDATE condicional (si dos lo intentan a la vez, lo toma uno), se arma, se hace commit y recién ahí se habla con Resend. Si el mail falla, la reserva queda como estaba: solo el envío pasa a reintentar.
- **Reintentos:** a los 1, 5 y 15 minutos y a las 1, 3, 6 y 12 horas; con 8 intentos fallidos queda `fallido`. Un 400 o 422 de Resend queda `fallido` sin reintentar (el pedido está mal y repetirlo da lo mismo). Un 401, 403 o un remitente rechazado se reintenta: es configuración de Aparecé y se arregla. La cuota del día o del mes, un pedido en curso con la misma clave o demasiados pedidos por segundo se reintentan más tarde sin gastar un intento. Un 409 «esa clave ya mandó un mail» se toma como enviado.
- **Cuándo deja de servir un envío:** los de un turno, cuando empieza el turno (`caducado`); los avisos al negocio, a los 7 días. Si la reserva ya no está como decía el aviso (se canceló antes de que saliera el «confirmado»), queda `sin_efecto`. Sin las variables de mail no se manda nada: los envíos quedan pendientes y salen cuando se configura, si todavía sirven.
- **Idempotencia con Resend:** los mails sin código usan siempre la misma clave (`aparece-reservas/<envío>`), y su cuerpo sale de la base, así que un reintento de uno que en realidad llegó no lo repite. El de confirmación a la persona lleva un código nuevo en cada intento, pero la misma clave: si un intento que «falló» en realidad había llegado a Resend, el siguiente recibe el 409 de clave repetida, queda «enviado» y no sale otro mail. Vale el código del primero, cuya huella se guardó antes de mandarlo.
- **Qué se avisa:** al negocio, cada turno confirmado y cada turno confirmado que se cancela, y todos los avisos de plata y Mercado Pago del día 3 (además de quedar en el panel). A la persona, si dejó email: el turno confirmado (con el link y el código) y la cancelación. Una retenida que se cancela o vence no le avisa a nadie: nadie recibió nada todavía.
- **Aviso nuevo `mp_corte`:** el día que llega la fecha de corte (Mercado Pago no dejó renovar y el permiso ya no alcanza para una seña nueva), la tarea periódica le avisa al negocio que dejó de tomar señas. Uno por corte (no se repite si ya hay uno después del último `mp_reconectar` o `mp_conectado`), con el candado del negocio.
- **Qué lleva cada mail:** negocio, dirección, servicio, profesional, día y hora de Argentina, seña (monto y si está paga), número de reserva y, a la persona, el link y el código para ver y cancelar. Al negocio, además, nombre y email de la persona (son para atender el turno) y por dónde reservó. (24/12/2026: el teléfono ya no va en ningún mail al negocio; lo ve en su agenda con «Ver teléfono». Ver «El teléfono sale del mail».) Nada de salud ni texto libre: esos campos no existen. Todo va escapado; los puntos de los nombres (de la persona, del negocio, del profesional) van con un carácter que se ve igual («․») para que «ana.com» no se vuelva un link. El asunto al negocio no lleva el nombre de la persona. El «responder» de los mails a la persona es el email del negocio: si contesta, le escribe al negocio. En la cancelación de un turno con seña se dice que la devolución se arregla con el negocio: Aparecé no devuelve nada ni lo promete.
- **Topes contra quien quiera usar las reservas para mandarle mails a otra persona:** como mucho 5 mails por día a una misma casilla y un tope diario para todos los mails a personas (`RESERVAS_MAIL_TOPE_DIARIO`, 60 si no se dice), que deja lugar en los 100 por día del plan gratis para los avisos al negocio, que no tienen tope. La casilla se cuenta sin mayúsculas, sin «+algo» y, en Gmail, sin puntos (`ana.perez+1@gmail.com` es `anaperez@gmail.com`): si no, con «+1», «+2»… se esquivaba. Lo que pasa un tope **no se pierde**: queda `pendiente` con `error` `tope_direccion` o `tope_del_dia`, sin gastar intentos, y se vuelve a mirar cada hora hasta que haya lugar o empiece el turno. Así, si alguien gasta el tope del día a propósito (reservando y cancelando sin seña), los mails con el código salen tarde pero salen. *(Revisión del día 4: antes quedaba `limitado` para siempre.)*
- **El demo solo le escribe a quien prueba con `RESERVAS_DEMO_EMAIL`:** los mails de una reserva del demo (al «negocio» y a la persona) salen solo si la reserva se hizo con esa dirección. Las reservas de otros en el demo no le llenan la casilla al que prueba ni gastan la cuota del día. Y en el demo nunca se promete el mail (`recibe_codigo` y `avisa_por_mail` en false), ni siquiera a esa dirección: si se le prometiera solo a ella, la respuesta serviría para adivinarla. Lo mismo con el remitente de prueba de Resend.
- **La página promete el mail solo si va a salir:** la ficha de servicios trae `avisa_por_mail` (mail configurado, remitente de verdad y no es el demo). Si es false, el formulario no dice «Si lo dejás, te llega la confirmación con un link para ver o cancelar el turno.»: pide guardar el link que se da al reservar.
- **Asuntos «[Prueba]» y remitente de prueba:** los mails del demo empiezan con «[Prueba]». Mientras el remitente sea el de prueba de Resend (`…@resend.dev`), que solo le entrega al dueño de la cuenta, cualquier negocio le escribe solo a `RESERVAS_DEMO_EMAIL`: así no se gastan 8 intentos en mails que Resend no va a entregar.
- **Listo para WhatsApp:** `canales.Canal` dice qué tiene que tener un canal (si está configurado, la dirección, mandar). Para sumar WhatsApp se escribe su canal y se anota en `avisos.CANALES`; `reservas.py` no cambia, porque solo dice qué pasó, nunca por dónde avisarlo.
- **Panel:** `GET /api/reservas/admin/envios` dice si los mails salen (y qué variable falta) y los últimos 100 envíos con su estado, sin direcciones, con el id de Resend para buscarlo en su panel.

### Página de reservas (`/reservar/?n=…`) y pantalla del turno (`/turnos/`)

- **Sitio estático, como el resto de la web:** las páginas piden los datos a la API desde el navegador. La dirección de la API sale de `NEXT_PUBLIC_RESERVAS_API_URL` (si falta, `NEXT_PUBLIC_API_URL`), que se fija al compilar. Todo el código vive en `web/app/reservar/` y `web/app/turnos/` (regla 6): no usa nada de `web/lib/` ni la clave del panel. Un test lo controla.
- **Pasos:** servicio, día y horario (solo lo que devuelve la API), datos (nombre, teléfono y email opcional, con la aclaración de que no escriba el motivo ni datos de salud) y reservar. Un servicio con seña de un negocio que no toma señas se muestra, pero no se puede elegir.
- **Horarios de a un día:** con un chip por día y, si hay más de un profesional, chips de «Con quién» con «Cualquiera» primero. Con «Cualquiera» se muestra cada hora una vez (le toca el primero libre a esa hora, y se dice). La primera versión era una lista de todos los horarios de la semana: en un celular eran metros de scroll.
- **Pagar desde `/turnos/`:** después de reservar, la página pasa a `/turnos/?r=<número>`, la misma pantalla a la que vuelve Mercado Pago. El botón de pagar abre Mercado Pago en la misma pestaña. Después de tocarlo, el botón pasa a segundo plano con «Si ya pagaste, no lo pagues de nuevo».
- **La vuelta de Mercado Pago nunca confirma por la dirección:** la pantalla lee de la dirección solo `r` (el número) y nunca `status`, `collection_status`, `payment_id` ni nada de lo que agrega Mercado Pago. Pregunta a la API con el código y muestra lo que contesta: «Esperando el pago de la seña», «Turno confirmado», «El horario se ocupó» (el negocio te contacta) o «La reserva venció». Mientras espera, consulta cada 6 segundos los primeros 2 minutos y después cada 12, hasta 5 minutos después del vencimiento; se frena con la pestaña escondida. Lo controlan un test que lee el código de la página y una prueba en un Chromium de celular que abre `/turnos/?r=X&status=approved&collection_status=approved` con la API diciendo «retenida» y espera «Esperando el pago».
- **Dónde queda el código en el navegador:** en `localStorage`, con el fin del turno (se borra solo después) y, mientras se reserva, el código del pedido por 30 minutos para reusarlo en los reintentos. El teléfono no se guarda en ningún lado (queda en memoria mientras la página está abierta). Lo que es de una pestaña (recién reservada, ya tocó pagar) va en `sessionStorage`, para que sobreviva a una recarga.
- **Sin código** (abrió el link en otro navegador o en la app de Mercado Pago): la pantalla pide el teléfono, y con él solo se ve.
- **Límites:** los mismos de la API (por IP y por teléfono), y el canal es siempre `web`. Ver una reserva pasó al balde de lo que solo lee (con los GET, que antes no tenían límite), porque la pantalla de vuelta la consulta seguido.
- **CORS:** con la variable `CORS_ORIGINS` que ya tenía la API. En el servicio del puente va solo el origen de la web del puente.
- **La vuelta de Mercado Pago (`back_urls`)** va solo en lo que se reservó por la web y si `RESERVAS_WEB_URL` es una dirección https pública: Mercado Pago descarta las http, y con un agente la persona vuelve a su chat. Si Mercado Pago la rechaza, el link se crea sin ella.
- **`noindex` en el puente:** `/reservar` y `/turnos` llevan `robots: noindex, nofollow` y `referrer: no-referrer`. Si `/reservar` se indexa o no se decide cuando llegue a `main` (Valentino).
- **Demo:** cada pantalla dice que es de demostración, y el aviso sale una sola vez.
- **`sin_cobro`:** la reserva trae `sin_cobro: true` cuando espera la seña pero el negocio dejó de tomar señas (ya no se puede confirmar). La pantalla del turno dice «Este turno ya no se puede confirmar» en vez de «Falta pagar la seña», no ofrece pagar y deja de consultar. Al agente le llega lo mismo en `proximo_paso`.
- **Respuestas que llegan tarde no pisan las nuevas:** si se cambia de servicio mientras cargaban los horarios del anterior, la respuesta vieja se descarta. En `/turnos/`, una consulta que salió antes de cancelar no vuelve a mostrar el turno como vivo. Al volver a los horarios se limpia el profesional elegido si ya no tiene horarios.
- **Los avisos de los horarios son para la persona:** se muestran solo los de la última tanda y nunca «Hay más horarios: pedilos de nuevo con desde…», que es para agentes (la página ya tiene el botón «Ver más días»). *(Ronda 2: tampoco el de las señas, arriba de la página; ver «Revisión adversarial de toda la rama».)*
- **Si no se puede copiar el link** (el navegador no deja usar el portapapeles), se muestra en un cuadro para mantenerlo apretado o sacarle una captura: el link es la única forma de cancelar sin el mail.
- **«La reserva venció» en otro navegador:** sin `vence` (ver con el teléfono no lo trae) la pantalla no dice «Esperando el aviso de Mercado Pago» para siempre: dice que venció y, si recién pagó, que no pague de nuevo.
- **Sin link de pago no se espera ningún aviso:** el navegador anota si vio un link de pago de la reserva. Si nunca lo hubo (el demo sin `RESERVAS_DEMO_COBRA`, o un negocio que ya no cobraba), al vencer dice «La reserva venció» enseguida, en vez de «Esperando el aviso de Mercado Pago» durante 5 minutos. Si no lo sabe (la reserva no se hizo en ese navegador), espera igual: es mejor esperar un aviso que no llega que decir «venció» mientras llega uno.

### Revisión del día 4

Una revisión adversarial del día entero, con un verificador que intentó refutar cada hallazgo, encontró en la web, la seguridad, las transacciones, los documentos y las pruebas 24 problemas distintos: 23 confirmados y 1 posible. Se arreglaron todos; los de código, cada uno con su test (los de la web, con 4 pruebas nuevas en el Chromium de celular que fallan con las páginas de antes). Los más importantes:

- **Mails:** un tope alcanzado ya no deja el mail como `fallido` para siempre: queda pendiente y se vuelve a mirar cada hora hasta que empieza el turno. El tope por casilla cuenta la casilla de verdad (sin mayúsculas, sin «+algo» y, en Gmail, sin puntos). El demo ya no le escribe a quien prueba por las reservas de otros. La API y la página prometen el mail solo si va a salir (`recibe_codigo` y `avisa_por_mail`). Un «volvé a conectar Mercado Pago» atrasado no sale si el negocio ya volvió a conectar.
- **Código:** mandar el número de reserva como código da la misma explicación exista o no la reserva (antes dejaba saber si existía). Un código o un teléfono vacío al ver es como no mandarlo, como promete el contrato. El reintento con el código devuelve la reserva propia (ver «El pedido repetido no suma códigos»).
- **Web:** las respuestas viejas, la cancelación con una consulta en curso, el link que no se puede copiar, `sin_cobro` y la reserva vencida en otro navegador (ver la sección de la página).
- **Documentos y tests:** decisiones.md, contrato-mcp.md y deploy.md decían cosas que el código no hacía (ON CONFLICT, el mail que «puede llegar dos veces», el texto del script, la cancelación del panel). El test del aviso mal firmado pasaba aunque no se controlara la firma; la guardia de conftest contra mails de verdad no hacía fallar ningún test (ahora anota el intento y el test falla al terminar); y el script de prueba le pasa a la API un socket ya abierto en vez de un número de puerto que otro podía ganar en el medio.

### JSON-LD de `/reservar`

- Solo con datos de la base: `@type` según el rubro (`Dentist`, `BeautySalon`, `HairSalon`, `Physiotherapy`; si no, `LocalBusiness`), nombre, la página, dirección (solo si la cargó, con la zona como localidad y AR), teléfono (si lo cargó), un `Offer` por servicio con su `Service` y el precio en ARS solo si el negocio lo publica, y un `ReserveAction` que apunta a la página si algún servicio se puede reservar. Sin reseñas, sin puntaje, sin nada inventado.
- El demo no lleva JSON-LD: sus datos son inventados.
- Se arma en el navegador, después de pedir los servicios, porque la página es estática y el negocio sale de `?n=`. Google ejecuta JavaScript; otros buscadores y los rastreadores de IA pueden no hacerlo (ver límites).
- `ver_servicios` devuelve ahora el rubro, la zona, la dirección y el teléfono del negocio (`negocio.telefono` sale también en cada reserva): son datos comerciales que el negocio publica, y la persona los necesita para llegar o para cancelar sin código.

### Script de prueba (`api/scripts/prueba_reserva.py`)

- `--local`: arma un entorno limpio (base temporal, variables propias, sin leer `api/.env`), levanta la API con Mercado Pago y el mail simulados, y hace el recorrido entero: conectar, buscar, servicios, horarios, reservar con seña y código de web, ver, pagar en el simulado, mandar el aviso firmado como Mercado Pago, esperar la confirmación, leer el código del mail, ver con ese código, cancelar con él y comprobar el mail de cancelación. Dice «OK» o en qué paso falló.
- `--url https://…`: contra la API publicada. Reserva el primer horario del primer servicio con seña, imprime el link de Mercado Pago y espera (hasta `--minutos`, 15) a que se pague de verdad. **Nunca confirma nada por su cuenta:** no hay ningún endpoint ni modo que confirme sin el aviso de Mercado Pago verificado, ni siquiera «de prueba».

## Antes de la prueba real en Render (día 5)

- **Un negocio real cobra y recibe mails cuando `RESERVAS_SOLO_DEMO=0`, con remitente de dominio verificado en Resend y la API en un plan pago de Render que no se duerme (decisión de Valentino).** Hasta el 20/12/2026 esta regla decía «Ningún negocio real recibe mails ni cobra seña hasta la prueba real». La prueba real se hizo ese día y dio bien (ver «La prueba real», al final, y [`ensayo-render.md`](ensayo-render.md)). El interruptor sigue en `1` y lo abre Valentino, el día que él decida. Además del interruptor, hacen falta tres pasos a mano para que un negocio real cobre o reciba mails:
  1. No hay negocios reales en la base: la semilla carga solo el Consultorio Demo (`demo = true`) y ningún endpoint crea negocios. Uno real se carga a mano, con SQL en Neon.
  2. Para cobrar, el negocio tiene que conectar su Mercado Pago con un link que se pide solo con `ADMIN_CLAVE`.
  3. Sin `RESERVAS_MAIL_PROVEEDOR` no sale ningún mail. Con el remitente de prueba de Resend (`@resend.dev`) solo le llegan a `RESERVAS_DEMO_EMAIL`, y el demo le escribe solo a esa dirección.

  Hasta el día 6, lo que rompía la regla vieja era uno de esos pasos hecho antes de tiempo. Desde que existe el interruptor (abajo) ya no alcanza con ninguno: con `RESERVAS_SOLO_DEMO` cerrado, un negocio real no conecta Mercado Pago ni manda mails aunque esté cargado y el remitente sea de un dominio verificado. El remitente de dominio verificado pasó a ser un requisito para abrir.
- **El interruptor `RESERVAS_SOLO_DEMO` (día 6, punto A; antes era una propuesta).** Sin la variable está cerrado, y se abre solo con `RESERVAS_SOLO_DEMO=0`. Cerrado, un negocio que no es demo, real o marcado `prueba`:
  - No cobra seña: `cobra_de_verdad` da `false`, así que `toma_senas: false`, sus servicios con seña salen con `se_puede_reservar: false` y reservar uno responde «Este negocio todavía no toma reservas con seña…» (409 por REST), sin retener nada ni crear ningún link de pago. Los servicios sin seña se reservan igual: el interruptor cierra la plata y los mails, no la agenda.
  - No puede pedir el link de conexión de Mercado Pago: el panel responde 409 con el texto `SOLO_DEMO` y no se anota ningún link. Un link pedido antes de cerrar tampoco conecta: la vuelta responde 409 «No se conectó Mercado Pago» sin canjear el code ni marcar el link, así que vuelve a andar si se abre dentro de su hora.
  - No manda mails: sus envíos quedan `sin_destino` y no salen nunca, tampoco si después se abre. `avisa_por_mail` y `recibe_codigo` dan `false`, así que nada promete el código por mail. Menos los avisos de plata al negocio (`pago_sin_turno`, `pago_doble`, `sena_devuelta`, `pago_no_coincide`): esos esperan sin gastar intentos (`error: solo_demo`) y salen si se abre antes de que caduquen (7 días). «Devolvé ese pago» no se puede perder. Solo existen si el negocio cobró con el interruptor abierto. *(Lo marcó /code-review del PR 8, igual que el texto de `cancelar_reserva` sin código, que prometía el mail sin más y ahora manda a mirar `recibe_codigo`.)*
  - El aviso del panel (`GET …/mercadopago`) dice «No toma señas: RESERVAS_SOLO_DEMO está activo…».

  Lo que decidí yo:
  - **Solo `0` abre.** Vacía, `1`, `no`, `false` o un valor mal escrito la dejan cerrada: una falla de tipeo en Render deja todo como está, no abre la plata.
  - **Consultar un pago no se frena.** Una seña tomada con el interruptor abierto se confirma aunque después se cierre: consultar no cobra nada, y frenarlo dejaría un pago sin turno.
  - **`prueba` no abre nada.** Es solo para que sus números queden fuera de las métricas. *(Desde el 24/12/2026 abre una sola cosa: conectar y usar una agenda externa con el interruptor cerrado. Lo pidió Valentino para ensayar Google Calendar. La plata y los mails siguen igual de cerrados. Ver «Google Calendar».)*
  - **Los tests lo dicen a la vista.** Los fixtures `mp` y `resend` ponen `RESERVAS_SOLO_DEMO=0`, igual que el único test que manda un mail sin `resend`. `test_solo_demo.py` prueba la variable ausente, en `1` y en `0`, con la seña, el link de conexión y los mails, para un negocio real, uno `prueba` y el demo.

  Para la prueba real con un negocio que no es demo, Valentino pone `RESERVAS_SOLO_DEMO=0` en Render. `deploy.md` todavía no lo dice: quedó fuera de este cambio, que no toca ni `deploy.md` ni la configuración de Render. *(Desde el día 6 `deploy.md` lo dice, en el paso 3 y en «Si algo falla».)* La prueba con el demo (`RESERVAS_DEMO_COBRA=1`) anda igual con el interruptor cerrado.

- **`GET /api/reservas/salud` (día 6, punto A).** Para mirar Render desde afuera sin la clave: dice solo sí o no (la base, el interruptor, los mails y su remitente, Mercado Pago, el demo), el commit corto y los minutos desde la última búsqueda de pagos. Lo que decidí yo:
  - **Público, sin clave.** No dice nada que no se vea usando el servicio: no devuelve valores, emails, ids de cuentas ni negocios. Gasta del balde de lo que lee, como cualquier GET.
  - **El commit, solo si tiene forma de commit** (7 a 40 letras hexadecimales), y solo sus primeros 7: así no repite cualquier texto que alguien cargue en la variable.
  - **La última búsqueda se guarda en memoria del proceso**, sin columna nueva. Después de un reinicio dice `null` hasta la vuelta siguiente (2 minutos). Una vuelta que falla no cuenta: si Mercado Pago no anda, los minutos siguen subiendo.

- **`api/scripts/chequeo_render.py` (día 6, punto A).** `--url` (la API) y `--web` (opcional). Solo lee: `/salud`, `initialize` y `tools/list` de `/mcp`, buscar el demo, sus servicios (sin `via`, así no cuenta una visita) y sus horarios, el panel sin clave (tiene que dar 401) y, con `--web`, tres páginas y el CORS. Cada línea lleva ✔, ✘ o · (un dato, como el interruptor o si el demo cobra), y termina con 1 si hubo alguna ✘. Las tools esperadas salen de `mcp_server.py`, no de una lista escrita a mano: si Render publicó otro commit, se nota. Lo que decidí yo: el commit que falta y la búsqueda de pagos que no corrió hace más de 10 minutos cuentan como ✘. Con el interruptor cerrado no se marca nada, porque los dos estados pueden estar bien. Su test corre contra la API en memoria y comprueba que ninguna fila `res_*` cambie.

- **Los logs, revisados (día 6, punto A).** Leí cada línea de log del módulo (56): llevan ids (negocio, reserva, envío, aviso), tipos de error y códigos fijos (`http_422`, `invalid_grant`), nunca tokens, códigos, teléfonos, emails ni nombres. Los errores de Mercado Pago guardan solo el código, si tiene forma de código, y los de la base, solo el tipo. No hizo falta cambiar ninguna. Para que siga así, `test_logs.py` hace un recorrido entero (conectar, reservar por REST con nombre, teléfono, email y código, pagar, el aviso firmado, los mails, ver y cancelar, y errores de un agente por MCP), anota los logs de todo el proceso desde DEBUG y busca cada dato personal y cada secreto. Lo único que aparece en DEBUG es el cliente MCP del propio test (`mcp.client`, que hace de agente), y se saltea. El log de accesos de uvicorn ya tapa el `code` de la vuelta del OAuth (día 5).

## Revisión y limpieza (día 5)

### Descripciones de las tools

- **Cada descripción se entiende sola.** ChatGPT y Gemini no le pasan al modelo las instrucciones del servidor, así que todo lo que un agente tiene que hacer o no hacer está en la descripción de la tool donde le toca (el aviso de que el nombre y el teléfono van al negocio, qué es un negocio demo, no pedir datos de salud). Las instrucciones del servidor quedan como resumen para los clientes que sí las pasan.
- **Se probaron con agentes simulados** (tres que hacen de Claude, ChatGPT y Gemini, cinco pedidos cada uno, y un juez): el método y lo que cambió en cada ronda está en contrato-mcp.md, «Las descripciones, probadas con agentes». Son subagentes del mismo modelo: muestran lo que una descripción no dice, no cómo se porta cada producto de verdad.
- **En el demo, `proximo_paso` ya no dice «Turno confirmado» ni «comunicate con el negocio».** Dice «La reserva de prueba quedó registrada» y «No hace falta cancelarla»: el negocio es inventado y no tiene teléfono. El estado sigue siendo `confirmada` (la máquina de estados no cambia).
- **`reservar` es larga (unos 3.000 caracteres) a propósito:** es la única tool que guarda datos de una persona, y lo que hay que decir antes y después tiene que estar ahí. Las demás rondan los 1.000.

### Revisión adversarial de toda la rama

Siete revisores, uno por tema (doble reserva, avisos de Mercado Pago, plata, aislamiento, MCP y web, datos personales, fechas), leyeron el código sin estas notas; cada hallazgo pasó por un verificador que lo demostró con un test o lo refutó. Ronda 1: 19 hallazgos, ninguno de gravedad alta, ninguno de doble reserva. Cada arreglo entró con su test primero (el test fallaba, después el arreglo). El detalle por hallazgo está en el PR del día 5. Lo que se decidió:

- **No se conecta otra cuenta de Mercado Pago con señas esperando el pago.** Si el negocio ya tiene una cuenta y hay pagos pendientes con link (hasta la retención más 30 minutos, `MARGEN_PARA_CONSULTAR`), la vuelta de Mercado Pago responde 409 «No se cambió la cuenta de Mercado Pago», con la hora desde la que se puede, y no guarda nada. Antes pisaba la cuenta: el link viejo seguía cobrando en la cuenta anterior y ese pago no lo veía nadie. Reconectar la misma cuenta anda siempre. Vale también después de desconectar (la cuenta anterior queda anotada).
- **La cuenta de Mercado Pago de Aparecé no se puede conectar a un negocio** (regla 1). El módulo conoce las cuentas de Aparecé: el número con el que termina `MP_ACCESS_TOKEN` y las de `MP_RESERVAS_CUENTAS_DE_APARECE`. Las rechaza al conectar (409 «Esa cuenta no se puede conectar») y en cada cobro o consulta (el negocio deja de cobrar). Antes la guardia miraba solo el texto del token. **Ojo:** la copia de reservas en Render no carga `MP_ACCESS_TOKEN`, así que ahí la guardia depende de cargar `MP_RESERVAS_CUENTAS_DE_APARECE`.
- **Un link de seña no se entrega si la preferencia vuelve con `marketplace_fee` distinto de 0.** Se trata como un link que cobra en otra cuenta: error en el registro y el horario se suelta.
- **El aviso «se devolvió una seña» sale solo si el turno sigue confirmado y no empezó.** Si la reserva ya estaba cancelada (devolver es lo que se le pidió al negocio) o el turno ya pasó, el pago queda `devuelto` sin aviso. Antes el mail decía «el turno sigue confirmado» sobre un turno cancelado.
- **Las retenidas del demo no gastan el tope de 3 retenidas de los negocios reales, ni al revés.** Antes cualquiera le gastaba el tope a otro teléfono gratis, con el demo. El error del tope ya no manda solo a cancelar: quien no hizo esas reservas no puede.
- **Tope nuevo: 5 turnos sin seña por delante, por teléfono y por negocio** (`TOPE_SIN_SENA`). Sin seña no había ningún tope y un teléfono podía llenar una agenda. El número lo elegí yo: alcanza para una familia y se cambia en una línea. *(Ronda 2: pasó a ser por teléfono y nombre en cada negocio, ver más abajo.)*
- **Un nombre equivocado con el teléfono correcto cuenta como intento** en el pedido repetido de `reservar` (los mismos 5 por día que los teléfonos equivocados). La regla del día 2 («teléfono, horario y nombre, 15 minutos») queda como la decidió Valentino: el revisor propuso además que el pedido repetido no devuelva las reservas hechas con código, y no se hizo.
- **La retención nunca pasa del inicio del turno,** y con seña no se reserva un turno que empieza en menos de 5 minutos. Solo se nota si `RESERVAS_ANTICIPACION_MINUTOS` es menor que la retención; con los valores de fábrica nada cambia.
- **Pasada la hora límite del link (`pago_hasta`), `link_pago` va `null`** y `proximo_paso` dice que el link ya no cobra, en vez de seguir entregándolo los últimos 2 minutos de la retención.
- **`/mcp` tiene dos baldes por IP, como REST:** 120 por minuto para las tools que leen (`RESERVAS_MCP_LECTURAS_POR_MINUTO`) y 30 para las que escriben. Con uno solo, las consultas de una persona dejaban sin reservar a otra que llegaba por la misma IP (la nube de un proveedor de agentes).
- **El nombre no acepta letras que no se ven** (rellenos coreanos, selectores de variación), y `limpiar()` saca también los signos que se ven como `<`, `>` y el acento grave (los anchos, los chicos y los parecidos). No se cambió la normalización a NFKC: rompía «N.º 2», «½ hora» y «m²».
- **La lista de palabras de salud suma kinesiología, estética y adjetivos** (lumbalgia, esguince, psoriasis, hipertensa…). No entran las que también son nombres o apellidos («Dolores», «Remedios»).
- **El email le llega al negocio y ahora se dice.** El aviso de antes de reservar decía «tu nombre y tu teléfono»; el mail de la reserva al negocio lleva también el email. Se eligió decir la verdad en vez de sacar el email del mail: es lo que ya decía la página al lado del campo. Si Valentino prefiere que el negocio no lo reciba, es sacar una fila de `mensajes._cliente()`. (24/12/2026: así salió el teléfono del mail; el nombre y el email quedan.)

No se arreglaron, y quedan en «Límites conocidos»: el contador de teléfonos equivocados en memoria (lo marcaron tres revisores; ya estaba anotado), los turnos que cruzan la medianoche y lo que el teléfono sin verificar deja abierto.

**Ronda 2**, sobre el código ya arreglado: 16 hallazgos (varios repetidos entre revisores), todos confirmados con su test, ninguno de gravedad alta, ninguno de doble reserva (un revisor corrió además 12 hilos mezclando retener, pagar, cancelar y vencer contra Postgres sin encontrar un solape). Lo que se decidió:

- **Tampoco se conecta otra cuenta de Mercado Pago mientras un link de seña pueda cobrar, esté paga o no, ni mientras se crea uno.** La guardia de la ronda 1 miraba solo los pagos `pendiente` con link: dejaba cambiar de cuenta con la seña recién paga (el link sigue cobrando hasta su hora límite, y un segundo pago ahí quedaba `negocio_desconocido`) y con una reserva que todavía estaba creando su link. Ahora cuenta todo link cuya retención venció hace menos de 30 minutos, en cualquier estado, y las retenidas vivas que todavía no tienen pago. Y el orden inverso: antes de guardar un link, `reservar` comprueba, con el candado del negocio, que la cuenta conectada sigue siendo la del permiso con el que creó la preferencia; si cambió, no entrega el link y suelta el horario («No pudimos generar el link de pago…»). Cambia una decisión de la ronda 1: con la seña paga a las 20:02 ya no se puede cambiar de cuenta a las 20:05, hay que esperar a las 20:45. No cubre el aviso que llega pasados esos 30 minutos (ver «Límites conocidos»), y una retenida del demo con seña simulada también frena el cambio hasta que vence.
- **Con pago doble vale una seña, cualquiera de las dos.** Si el pago que se devuelve (o tiene un contracargo) es el que valía y la reserva tiene otro en `pago_doble`, el más viejo de esos pasa a `aprobado`: no se avisa «se devolvió una seña» y `sena_pagada` sigue en `true`. Antes el negocio recibía «esa plata ya no está en tu cuenta» teniendo el otro pago, y la reserva figuraba sin seña. El aviso de pago doble ya no manda a devolver «el segundo»: dice que vale una sola y que da lo mismo cuál se devuelva (en Mercado Pago se ven iguales, y un contracargo no lo elige el negocio). Con tres pagos se promueve uno solo. Vale también con la reserva cancelada. No cubre el número de operación del aviso, que sigue siendo el del segundo pago aunque después pase a ser el que vale.
- **«Se devolvió una seña» tampoco sale si el turno empezó antes de que salga el mail.** La ronda 1 lo cortaba al anotar el aviso; si el mail se atrasaba (sin proveedor, cuota del día, Resend caído) salía igual después del turno, con «el turno sigue confirmado; si preferís cancelarlo…». Ahora ese envío queda `sin_efecto`. De paso, el aviso se anota con la hora del aviso de Mercado Pago, la misma con la que se decide si el turno empezó. El panel lo sigue mostrando (ya estaba en «Límites conocidos»).
- **Desconectar Mercado Pago con señas en curso no se frena, pero lo dice.** La respuesta del `DELETE` agrega al `aviso` cuántas señas quedaron con el link de pago abierto y hasta qué hora, y que un pago ahí entra en la cuenta del negocio sin que Aparecé lo vea, salvo que se vuelva a conectar la misma cuenta: dentro de los 3 días si esa seña todavía no estaba paga, o dentro de la hora si ya lo estaba (un segundo pago en un link ya pago se busca solo hasta una hora después de vencida la retención). No se bloquea, porque el panel tiene que poder cortar un permiso comprometido, y no se sumó un tipo de aviso: lo dice una sola vez, en esa respuesta (y en el log). Lo que sigue abierto está en «Límites conocidos».
- **El tope de 5 turnos sin seña pasó a ser por teléfono y nombre, en cada negocio.** Contado solo por teléfono, quien sabía el número de otra persona se enteraba de cuántos turnos tenía ella en un negocio: reservaba con ese número hasta el tope y eran 5 menos los que le dejaban hacer. Ahora cuentan solo los turnos de ese teléfono que están al nombre de quien pide (sin tildes ni mayúsculas, como el pedido repetido), así que con otro nombre siempre ve su cupo entero; el error habla de «ese nombre y ese teléfono». No se cuenta por IP (muchas personas comparten la de un proveedor de agentes) ni hay columna nueva. No cubre a quien sabe nombre y teléfono, ni el tope de 3 retenidas, que sigue siendo por teléfono; y el tope ya no frena a quien cambia de nombre con un mismo teléfono (ver «Límites conocidos»).
- **El filtro de salud mira cada palabra entera y también cortada por las mayúsculas.** El corte de camelCase solo partía «DOlor» en «D» y «olor», y «Juan DOlor de MUela», «Ana INFECCIóN» o «ana@XN--INFECCIN-13A.com» pasaban con palabras que están en la lista. No cubre lo que mezcla las dos cosas a propósito («DOlorDEmuela»): sigue siendo una red, no una garantía.
- **En el email no se buscan «consulta» ni «motivo».** Solas no son un dato de salud y son casillas comunes: «consulta@estudio.com.ar» ahora vale, en el usuario y en el dominio. En el nombre se siguen buscando. «muela», «muelas» y «diente» se quedan en la lista aunque son apellidos: la regla 3 pesa más (ver «Límites conocidos»).
- **Leer por `/api/reservas` usa el número de las tools que leen (120 por minuto), no el de escribir (30).** Cada `/turnos` que espera un pago consulta 10 veces por minuto: con 30, tres personas en la misma IP le cerraban `/reservar` a la cuarta. Queda un número para leer y otro para escribir, por los dos canales, cada canal en sus baldes. No cubre una IP con más de unas 10 pantallas esperando a la vez: ahí se sube `RESERVAS_MCP_LECTURAS_POR_MINUTO`.
- **Un `horario_id` armado con una fecha que no existe en hora de Buenos Aires es un id que no vale.** Las primeras horas del año 1 en UTC caen antes del año 1 en Buenos Aires y la primera cuenta con esa fecha respondía 500. Ahora lo frena `leer_horario_id` (422 por REST, error con texto por MCP). El otro extremo, el año 9999, ya daba «Ese día todavía no se puede reservar».
- **Llenar el contador de teléfonos equivocados no le devuelve intentos a nadie.** Al pasar el tope de 20.000 reservas con menos de 5 fallos se olvidaba la más vieja: con un teléfono equivocado en cada una de 20.000 reservas propias, una ajena que iba por 4 volvía a 0. Ahora primero se van las que ya no tienen fallos vigentes y, si igual no entra, la más vieja queda trabada hasta que venzan sus fallos (falla hacia cerrado; la dueña sigue entrando con el código). Esas apartadas tienen su tope de memoria (200.000), aparte del de las trabadas por 5 fallos. No cubre a quien llena también esa lista, ni el reinicio, que sigue borrando todo (ya estaba en «Límites conocidos»).
- **Con el turno terminado, el código da 410 por REST y no 404.** El texto es el mismo («Ese código venció cuando terminó el turno…») y solo lo recibe quien tiene el código de esa reserva; así `/turnos` puede distinguirlo de «no existe» sin comparar textos y no mandar a buscar con el teléfono, que para un turno terminado tampoco sirve. Por MCP no cambia nada. Con el teléfono o con un código de otra reserva sigue siendo 404.
- **Con ese 410, `/turnos` muestra lo que dice la API y termina ahí.** «Este turno ya terminó», con el texto «Ese código venció cuando terminó el turno…», sin pasar al formulario del teléfono y sin seguir consultando. Antes (con el 404) decía «Podés buscarla con tu teléfono», que para un turno terminado tampoco anda. El código no se borra: el que guardó el navegador se va solo con el fin del turno, y al recargar la pantalla dice lo mismo. Un 404 con código sigue como estaba: avisa y pide el teléfono. No cubre a quien llega sin el código (otro navegador): con el teléfono, un turno terminado sigue siendo «No encontramos una reserva con ese número y ese teléfono».
- **`/reservar` no le muestra a la persona los avisos escritos para agentes.** Un negocio real con un servicio con seña y sin Mercado Pago mostraba arriba «…los servicios con se_puede_reservar = false… No los ofrezcas como reservables…». El texto de la API no cambió (lo leen los agentes y está en el contrato): la página lo saca, como ya sacaba «Hay más horarios: pedilos de nuevo con desde…», y si no queda nada para decir no hay recuadro; cada servicio que no se puede reservar ya lo dice en su botón. La API no marca cuáles son para agentes, así que se reconocen por cómo empiezan, en un solo lugar (`AVISOS_PARA_AGENTES`, en `_lib/api.ts`, que usan `/reservar` y `/turnos`), y un test de pytest compara esa lista con lo que la API manda de verdad, en los dos sentidos. No cubre un aviso para agentes nuevo: hasta que se sume a la lista, la página lo muestra.
- **En el demo, `/turnos` dice «Reserva de prueba registrada» y no «Turno confirmado».** El motor y las tools ya no lo decían, pero la pantalla ponía su propio título, en verde, arriba de «no hay turno real». Con `demo: true` y estado `confirmada` el título es ese y va sin el verde; el día, la hora, el link y cancelar siguen igual. No cubre el resto de lo que dice «turno» en el demo («Cancelar el turno», «Turno cancelado») ni los mails de prueba (ver «Límites conocidos»).
- **Los mails atrasados de plata no salen si ya no son ciertos.** Lo marcó la revisión del diff de esta ronda. «Entró una seña dos veces: hay que devolver una» no sale si el pago de ese aviso ya se devolvió o pasó a ser la seña que vale (quien siguiera el mail devolvería la única que queda), y «se devolvió una seña» no sale si entretanto entró otra seña de esa reserva (el aviso atrasado de un segundo pago). Quedan `sin_efecto`; el panel los sigue mostrando.

**Ronda 3**, sobre el código de la ronda 2: 11 hallazgos, ninguno de gravedad alta, dos de gravedad media, ninguno de doble reserva. Diez confirmados con su test; uno (el código guardado en un navegador compartido) no se puede mostrar con pytest y quedó en «Límites conocidos». Lo que se decidió:

- **El panel de reservas abre solo con una `ADMIN_CLAVE` de 32 caracteres o más** (media). Es la misma clave del panel de siempre, y `/api/acceso` (en `main.py`, fuera del módulo) la prueba sin ningún tope: una clave elegida a mano se adivinaba ahí y se usaba acá, donde decide en qué cuenta se cobran las señas (con el link de conexión, alguien conectaba SU cuenta a un negocio sin Mercado Pago) y cancela turnos. Con una clave corta, el panel responde 503 «ADMIN_CLAVE es corta…» aunque la clave sea la correcta. No se tocó `main.py` (regla 6) ni se sumó otra variable: `deploy.md` ya pedía 40 caracteres al azar. Cuando el puente llegue a `main`, el panel de reservas va a estar cerrado hasta que la `ADMIN_CLAVE` de `aparece-api` tenga 32 caracteres o más; el panel de siempre sigue andando igual.
- **El nombre tiene un freno por forma, además de la lista** (media). «Ana Pérez - gingivitis» pasaba con cualquier cuadro que no estuviera en la lista. Ahora: un guion, un apóstrofo o un punto van pegados a una letra («Pérez-García», «D'Angelo», «Juan P.»); hasta 6 palabras sin contar las partículas («María del Carmen de los Santos Fernández de la Vega» vale); y la lista suma lo dental más común, otros cuadros, algunas partes del cuerpo y, solo en el nombre, palabras de frase («tiene», «necesita», «sufre»). En el dominio de un email no se buscan «oncología», «paciente» ni las otras especialidades nuevas («centro-oncologico.com.ar» vale). No cubre «Ana Pérez» seguido de un cuadro que no esté en la lista en menos de 6 palabras: la lista sigue siendo una red.
- **Volver a conectar la misma cuenta de Mercado Pago reabre los avisos que llegaron sin permiso.** Un aviso que llega con el negocio desconectado se cerraba «sin_token». Para un pago aprobado la búsqueda periódica lo encontraba igual, pero no una devolución ni un contracargo de un pago ya anotado: la reserva seguía diciendo «la seña está paga» y el negocio nunca recibía «se devolvió una seña». Ahora, al volver a conectar la misma cuenta, sus avisos «sin_token» de los últimos 3 días se vuelven a abrir y los procesa la tarea periódica. Cierra también buena parte del límite de los links abiertos al desconectar (ver «Límites conocidos»). No cubre el aviso que llegó sin `user_id` (`negocio_desconocido`): no se sabe de qué cuenta es.
- **El mail atrasado «Entró una seña sin turno: hay que devolverla» no sale si esa seña ya se devolvió.** Como el de pago doble en la ronda 2: queda `sin_efecto`. No cubre «Entró un pago que no coincide con la seña»: ese pago no se anota como pago de la reserva, así que no se sabe si se devolvió.
- **El pedido repetido con otro email lo dice.** El email no se cambia (si se cambiara, quien sabe nombre, teléfono y horario se mandaría el código a sí mismo), pero antes nadie se enteraba: quien corregía un email mal escrito lo daba por corregido y el código salía a la casilla equivocada. Ahora `avisos` lo dice siempre que el pedido repetido trae un email, coincida o no (así no sirve para probar direcciones); con el código de la web, solo si cambió.
- **Los pedidos de más de 16 KB a `/api/reservas` dan 413 sin leerse enteros.** FastAPI lee y parsea el cuerpo antes de las dependencias, también antes del límite por IP: con unos pocos pedidos de decenas de MB el proceso se quedaba sin memoria (512 MB en Render gratis) y se reiniciaba. `/mcp` y los avisos de Mercado Pago ya tenían tope.
- **El log de accesos tapa el `code` de Mercado Pago también con barra al final.** Con `MP_RESERVAS_REDIRECT_URI` cargada con «/» al final, Mercado Pago vuelve a «…/vuelta/?code=…», la app responde 307 a la dirección sin barra y esa primera línea iba al log con el code y el state. El code es de un solo uso y se canjea enseguida, pero la regla 8 dice que no va a los logs. `deploy.md` ya pide la dirección sin barra.
- **«Ver más días» dice cuando la semana siguiente no tiene horarios.** Si la primera tanda traía días y la siguiente venía vacía (vacaciones, o todo tomado), la pantalla quedaba igual y parecía que no había más turnos. Ahora dice «No hay horarios libres del … al …. Probá con los días que siguen.».

**Ronda 4**, sobre el código de la ronda 3: 6 hallazgos, ninguno de gravedad alta, dos de gravedad media, ninguno de doble reserva ni de aislamiento; los 6 confirmados con su test (dos revisores encontraron por separado el de las letras disfrazadas). Lo que se decidió:

- **Una seña pagada antes del inicio del turno confirma aunque el aviso se procese con el turno empezado** (media). Lo que cuenta es la hora del pago (`date_approved`), no la de la consulta: con una anticipación corta (`RESERVAS_ANTICIPACION_MINUTOS` menor que unos 17) la retención llega hasta el inicio, y si Mercado Pago no contestaba en el momento, el reintento de las 9:01 dejaba «pago sin turno» una seña pagada a las 8:57, le decía a la persona que el horario ya no estaba y le pedía al negocio que la devolviera. Si mientras tanto otra persona tomó el horario, sigue siendo pago sin turno (eso sí es cierto); un pago hecho con el turno ya empezado tampoco confirma. No se confirma un turno que ya terminó (ver «Límites conocidos»). El mail «turno confirmado» al negocio caduca al empezar el turno, como siempre: lo ve en el panel.
- **El filtro de salud del nombre y del email suma inglés y portugués** (media). Los agentes escriben en el idioma de la charla: «John Smith toothache» o «Ana Silva dor de dente» pasaban. Quedan afuera las palabras que también son nombres o apellidos («ache», «sick», «dent», «dor», «dores», «siso»); las especialidades y los servicios en esos idiomas no se buscan en el dominio («dentist-palermo.com» vale).
- **Las letras de formato especial no esconden un motivo** (baja). «ｄｏｌｏｒ» (anchas), «𝐝𝐨𝐥𝐨𝐫» (negritas de símbolos) o «d⃝o⃝l⃝o⃝r⃝» se leen como «dolor» antes de buscar en la lista. Y una palabra del nombre va en un solo alfabeto: «dоlor» con una «о» cirílica da «En el nombre, cada palabra va escrita con letras de un mismo alfabeto…». Un nombre entero en cirílico o en griego sigue valiendo («Иван Петров»).
- **El reintento de guardar un token renovado no pisa una desconexión ni otra cuenta** (baja). Si fallaba el commit del token renovado, el reintento escribía los tokens sin mirar nada; en ese hueco otro proceso podía haber desconectado Mercado Pago desde el panel (y el negocio volvía a quedar conectado) o conectado otra cuenta (y quedaban mezclados el número de una y el token de la otra). Ahora solo escribe si el negocio sigue con la misma cuenta y el mismo refresh token que se gastó; si no, no toca nada y lo deja en el log.
- **`limpiar` saca también ❬ ❭ ❮ ❯ ❰ ❱ ⧼ ⧽ y ˋ ‵ ˴** (baja), que se ven como «<», «>» y «`». Las comillas de título del chino 《 》 se quedan, como « ».

**Ronda 5**, sobre el código de la ronda 4: 5 hallazgos y ninguno nuevo de gravedad media o alta, así que acá terminan las rondas. Uno, de gravedad media, quedó refutado: dependía de una variable que el repo no pone (`FORWARDED_ALLOW_IPS=*`), y `deploy.md` ahora dice que no se cargue. Los otros 4, de gravedad baja, se arreglaron con su test:

- **La búsqueda periódica de pagos pasa por todas las páginas.** Mercado Pago la devuelve de a 30, y cada intento de tarjeta rechazado en un link es un pago más con la misma referencia: con 30 rechazos, la seña aprobada que vino después no se veía, y si su aviso no llegaba la reserva vencía con la plata cobrada y sin aviso al negocio. Ahora pide página por página, hasta 10 (300 pagos de una reserva ya es un bot). El Mercado Pago de los tests ahora pagina igual que el real.
- **Desconectar o pedir un link nuevo mientras una vuelta del OAuth canjea su code la anula.** El canje pasa fuera de la base (hasta 10 segundos); si en ese rato el panel desconectaba, la vuelta terminaba después y dejaba el negocio conectado, y el panel había dicho que no. Ahora esa vuelta no guarda nada y dice «Mientras se conectaba, Aparecé anuló este link…». Lo decide la base, también si los dos llegan a la vez.
- **El filtro de salud lee también las versalitas («ᴅᴏʟᴏʀ»), la «ı» sin punto y la «ɑ»,** y una palabra tampoco mezcla latín con cherokee, armenio o copto. «Yıldız Aydın» sigue valiendo: la «ı» se cambia solo para buscar, el nombre se guarda como se escribió.
- **Un guion, un apóstrofo o un punto dentro de una palabra no esconde un motivo.** «em-barazada», «do'lor» o «ana.em.barazada@…» también se leen unidas. Los apellidos compuestos de verdad siguen valiendo. Todo pegado («anadolordemuela@…») sigue pasando: buscar pedazos dentro de una palabra daría demasiados falsos positivos (ver «Límites conocidos»).

### Limpieza

Sin cambiar comportamiento: el OpenAPI y las descripciones de las tools quedaron idénticos byte a byte, y ningún test cambió lo que espera. De 48 propuestas de una auditoría se aplicaron 45: parámetros que nadie pasaba, una sola `pesos()` y una sola normalización de nombres (había tres copias), textos y consultas repetidas en constantes y ayudantes, 12 nombres que confundían, y comentarios y documentos que decían algo que el código ya no hace (entre ellos «Estructura» del `CLAUDE.md` del módulo, que nombraba una carpeta `agenda/` que no existe). Lo que no se aplicó, a propósito:

- **`_guardar_pago` y `_volcar_pago` siguen siendo dos funciones.** Son iguales salvo `commit` contra `flush`; juntarlas con un parámetro deja la diferencia que importa (si la transacción se cierra) escondida en un booleano.
- **`confirmar()` y `vencer_retenidas()` no se borran,** aunque hoy la app no las llama (el aviso de pago confirma con `registrar_pago()`, y una retenida con el plazo pasado ya se trata como vencida al leerla): son parte de la máquina de estados y las prueban los tests.
- **La rama que no puede pasar en `mcp_server._conexion` se queda:** es una defensa de dos líneas.

## Link propio, QR y medición (día 6, 18/12/2026)

Lo pidió el día 6: que la gente común llegue al puente sin saber qué es un agente, y los números para el demo y para inversores. Nada de esto confirma, retiene ni cancela una reserva distinto de antes: la confirmación sigue saliendo solo del pago de Mercado Pago verificado, y no hay ningún modo «de prueba» que la saltee.

### De dónde vino la reserva (`via`)

- **`origen` no cambió** (claude, chatgpt, gemini, web, whatsapp, otro). Se sumó `res_reservas.via`, solo para las reservas de la web, de una lista fija: `qr`, `instagram`, `whatsapp_link`, `link`, `otro` (`metricas.VIAS`; el 22/12/2026 se sumó `google`). La página `/reservar` la lee del parámetro `via` de su dirección y la manda en el pedido de la reserva. Lo que no está en la lista se guarda como `otro`; sin parámetro (o vacío), `link`. Se compara sin mayúsculas ni espacios de los costados (`QR` es `qr`). Por MCP queda vacía.
- **Es una pista para contar, nunca un permiso,** igual que el canal del día 2: la escribe quien arma el link (cualquiera puede escribir `?via=qr`). No cambia límites, precios, seña, estado, vencimiento ni ningún paso del recorrido. Hay tests que lo comprueban con cada valor (`test_metricas.py`).
- **No se usa `r`:** en `/turnos/`, `r` es el número de reserva. Un `r` en el pedido de la reserva da 422, como cualquier campo de más.
- **La respuesta de la reserva no cambió:** no devuelve `via`, y lo que se mandó no vuelve en ningún lado (un `via` raro no aparece ni en la respuesta ni en un error).

### Página para compartir (`/reservar/compartir/?n=…`)

- **Para el dueño del negocio, sin clave:** muestra lo mismo que ya es público en `/reservar` (el nombre del negocio) y arma los links: para la bio de Instagram (`via=instagram`), un mensaje listo para WhatsApp (`via=whatsapp_link`, con botón para abrir WhatsApp) y el link común (`via=link`), cada uno con «Copiar»; el QR del link con `via=qr`, en PNG de 2048 px y en SVG; un cartel para imprimir en A5 o A6; y una imagen de 1080 × 1920 para historia de Instagram. Todo se arma en el navegador. Mirar esta página no cuenta como visita (pide los servicios sin `via`).
- **Librería del QR: [`qrcode`](https://www.npmjs.com/package/qrcode) 1.5.4, versión fija.** Es la más usada para JavaScript (genera QR en el navegador, en canvas, PNG y SVG, sin dependencias de servidor), tiene licencia MIT y tipos en `@types/qrcode`. Corrección de errores **Q** (se lee con hasta ~25 % del código dañado: un cartel de mostrador se raya, se dobla o se mancha) y margen blanco de 4 módulos, el que pide el estándar. Con un link corto, Q no lo vuelve difícil de leer. Para la prueba se usa [`jsqr`](https://www.npmjs.com/package/jsqr) 1.4.0 (solo en desarrollo): lee el QR en el navegador y comprueba que lleva exactamente al link con `via=qr`.
- **El QR apunta a `NEXT_PUBLIC_RESERVAS_WEB_PUBLICA`** *(desde el 23/12, `RESERVAS_WEB_URL`, la misma que en la API)*, una variable de la build de la web (deploy.md). Un QR impreso no se puede cambiar: si la variable falta, no es `https` o es de `onrender.com`, la página dice arriba, bien grande: «Este QR apunta a una dirección de prueba. No lo imprimas para un negocio real.», y el cartel impreso lleva una línea roja que lo repite. En el negocio demo alcanza con una línea chica (el demo nunca se imprime para un negocio real, y la página va a salir en el video y en las charlas). Sin la variable, los links usan la dirección de la página misma.
- **El cartel y la historia llevan solo el nombre del negocio, el QR, el texto y el link escrito** (por si la cámara no lee el QR). Sin logos ni datos que el negocio no cargó. El texto es «Reservá tu turno y dejá la seña desde el celu»; si ningún servicio del negocio pide seña, «Reservá tu turno desde el celu» (no se habla de una seña que el negocio no cobra). En el demo, los dos agregan «Negocio de demostración: los datos son inventados.».
- **Si el negocio no existe o no está activo, la página no arma ningún link:** la API responde 404 y la página lo dice.
- **El id del negocio va adentro del QR, así que no puede cambiar nunca.** Un cartel impreso con un id viejo lleva a «No encontramos este negocio». Hoy los negocios se cargan a mano con SQL (no hay alta), y el id por defecto es al azar (`uuid4().hex[:12]`, como `3f9a1c0e7b24`). No se cambió hoy; la propuesta para el alta está en el PR del día 6.

### Contadores (`res_contadores`) y métricas

- **Solo números:** fecha (día de Argentina), negocio, canal, via, paso y cantidad. Nada de IP, teléfono, user agent ni texto del cliente. Pasos: `visita` (la página `/reservar` cargó los servicios de un negocio; la manda con su `via`) y `busqueda` (un agente pidió `ver_horarios`; con su canal, `via` vacía). Por REST, `GET …/servicios` cuenta una visita solo si viene `via`: sin `via` es otro programa o la página para compartir.
- **UNIQUE en todo menos `cantidad`, y `via` es texto vacío, nunca NULL:** con NULL, el UNIQUE de Postgres no frena dos filas iguales. Se suma con un upsert (`INSERT … ON CONFLICT DO UPDATE SET cantidad = cantidad + 1`), atómico en SQLite y en Postgres, sin leer antes: 20 pedidos a la vez dan 20 (test en las dos bases).
- **Si la tabla falla, la página y la búsqueda siguen:** contar va en su propia sesión, después de la respuesta buena; si falla, el log dice «Reservas: no se pudo contar» con el tipo de error y nada más. En Postgres tiene un tope de 2 segundos (`statement_timeout`): mejor perder una visita que demorar la página.
- **Las métricas cuentan las reservas por el día en que se hicieron** (hora de Argentina), y los contadores por su día. Por canal y via: visitas, búsquedas, reservas, retenidas (las que pidieron seña), confirmadas, vencidas sin pagar, canceladas, asistió, ausente, señas cobradas (cantidad y pesos, de `res_pagos` aprobados), porcentaje de retenidas que se confirmaron, minutos promedio entre reservar y confirmar (solo las retenidas que se confirmaron) y cuántas se hicieron fuera de horario.
- **«Confirmada» es que llegó a confirmada,** aunque después se haya cancelado o se haya marcado la asistencia. Para eso se sumó `res_reservas.confirmada_en`: sin seña, al reservar; con seña, cuando entra el pago verificado (`registrar_pago`). Las reservas de antes del día 6 no lo tienen (quedan sin contar como confirmadas).
- **«Fuera de horario»:** la reserva se hizo en un momento en que ninguna regla semanal de los recursos del negocio atiende ese día. Usa los horarios de hoy, no los que tenía ese día, y no mira feriados ni vacaciones.
- **El demo y los negocios de prueba quedan afuera salvo con `?incluir_demo=1`,** y aun así van en filas y totales aparte (`de_prueba: true`), con un aviso: estos números se van a mostrar a inversores y no puede entrar nada de prueba sin que se note. Para el negocio de un amigo que prueba antes de pagar se sumó `res_negocios.prueba` (se marca a mano, con SQL): anda igual que cualquier negocio y solo cambia las métricas.
- **JSON y CSV con los mismos números:** el CSV tiene las mismas columnas que el JSON (sí/no como `si`/`no`, null vacío), coma como separador y punto como decimal. *(18/12/2026, arreglos de la prueba en Windows: además, `formato=csv_ar` para Excel en castellano, con punto y coma, coma decimal y BOM UTF-8. Un Excel con configuración regional de Argentina abre el `csv` común todo en una columna y lee `50.0` como texto o como fecha. El `csv` de siempre no cambia, por si alguien ya lo lee con un programa.)*
- **Rango:** días de Argentina, `desde` y `hasta` incluidos; sin fechas, los últimos 30 días; hasta 366 días de una vez.

### Asistencia

- **El panel marca una reserva confirmada como `asistio` o `ausente`** (`POST /api/reservas/admin/reservas/{id}/asistencia`, con `X-Clave`), por la misma máquina de estados (`reservas.marcar_asistencia`), solo cuando el turno ya terminó. Antes de eso, 409 «El turno todavía no terminó». Solo el estado: sin notas ni campos de texto.
- **Marcar lo mismo otra vez no es un error** (es un reintento, como cancelar una cancelada). **Cambiar de asistió a faltó, o al revés, no se puede:** la máquina de estados termina ahí. Si hace falta corregir, se agrega más adelante con su decisión.

### La base

- **`create_all` no agrega columnas a una tabla que ya existe.** Las tres nuevas (`res_reservas.via` y `confirmada_en`, `res_negocios.prueba`) las agrega `db._migrar()` si faltan, con `ALTER TABLE … ADD COLUMN` (`db._COLUMNAS_NUEVAS_RESERVAS`), como ya estaba decidido más abajo («Límites conocidos»). Solo agrega, nunca borra ni cambia; correrla de nuevo no hace nada. Las reservas que ya estaban quedan con `via` vacía y sin `confirmada_en`, así que en las métricas no cuentan como confirmadas. No se rellena: antes del día 6 no hay reservas de negocios reales. Para el módulo separable es lo mismo que registrar las tablas: si el puente se va, se borran esas líneas de `db.py`.

### Windows y las fechas de los extremos (punto H)

- **Leer un `horario_id` ya no usa `datetime.fromtimestamp`,** que usa el reloj de la plataforma: en Windows solo conoce de 1970 al año 3000, y con Python 3.14 rompía antes de la validación con fechas que sí existen (año 1 y año 9999). Ahora suma los minutos a mano desde 1970 (`_EPOCA + timedelta`). Lo que se rechaza no cambió. El test reproduce el reloj de Windows en Linux, falló antes del arreglo y pasa después.

### Mercado Pago: Preferencias hasta el 31/1

- **Al crear la aplicación (18/12/2026), Mercado Pago avisó que la API de Preferences «será descontinuada pronto», sin fecha.** Seguimos con Preferencias hasta el 31/1/2027, por lo mismo del día 3 (la única guía de marketplace es la de Preferencias). Pasar a la API de Orders queda para un PR aparte. No se migró nada.

## Arreglos de la prueba en Windows (18/12/2026, rama `puente-arreglos`)

Arreglos chicos de la prueba manual de Valentino en Windows. Ninguno confirma reservas ni cambia cómo se cobra.

### MCP (punto F)

- **Sin «hasta», la respuesta de horarios corta en 80 (`TOPE_SIN_HASTA`), no en 120.** Sin fechas, `ver_horarios` devolvía 100 o más (el demo, un martes a las 10: 28 + 36 + 36), demasiado para leerle a una persona. No se achicó la ventana a 3 días: un consultorio con dos profesionales cada 30 minutos da unos 36 por día hábil y 3 días seguían pasando los 100. 80 son unos 2 días para dos profesionales y unos 4 para uno. Se corta en días enteros, como siempre (el primer día con horarios entra igual), y si se corta, `hay_mas: true` y el aviso «Hay más horarios: pedilos de nuevo con desde = …». Vale también cuando viene «desde» sin «hasta», que es como el agente sigue el aviso: así cada tanda es igual de chica. Con «desde» y «hasta» el tope sigue en 120. El contrato no cambia: los mismos campos, y sin «hasta» la ventana sigue siendo de 7 días desde «desde».
  - **Se mantuvo «La tool y la API REST devuelven exactamente lo mismo» (día 1):** el tope está en `consultar_horarios`, así que la API REST de la web también trae tandas de 80 cuando no manda «hasta» (siempre, hoy). La página no cambia de forma: «Ver más días» ya sigue desde el `hasta` de cada tanda; en el demo, la primera tanda trae 2 días en lugar de 3. Primero lo había hecho solo para la tool, pero chocaba con esa decisión y ganó la decisión.
- **El servidor MCP se presenta con la versión de la API** (`serverInfo.version`, la de `FastAPI(version=…)` en `main.py`; antes iba vacía). `registrar(app)` se la pasa al servidor (`mcp_server.presentarse`): el módulo sigue sin importar `main` ni `config`. El SDK no deja cambiarla después de crear el servidor, así que se escribe en su servidor de bajo nivel; un test avisa si una versión nueva del SDK lo rompe.
- **`cancelar_reserva` sin código dice qué hacer sin él.** Si el código falta, viene vacío o mal copiado, el error explica de dónde sale el código (el mail de confirmación o el link de la web) y además que sin él no se cancela desde acá: que la persona se comunique con el negocio (`negocio.telefono`), que cancela desde su panel. Si el argumento falta del todo, el error lo sigue armando el SDK («Error executing tool cancelar_reserva: …»), ahora con ese texto en lugar de «Field required». El esquema no cambió: `codigo` sigue obligatorio. *(19/12/2026: con el SDK `mcp` 2.4, que salió el 19/12 y ya trae `hide_input_in_errors`, `_errores_sin_eco` salteaba esas tools y este texto no salía; la CI lo agarró. Ahora el validador de `cancelar_reserva` se suma siempre; probado con 2.3.0 y 2.4.0.)* Es solo para el agente: la API REST de la web sigue con su error de código de siempre (la web manda el código de su link y sus textos son para la persona).

- **El SDK de MCP queda fijo en `mcp==2.4.0`** (19/12/2026, pedido de Valentino; antes `mcp>=2.3,<3`). La 2.4.0 salió el 19/12, la CI la instaló sola y cambió cómo se arman los errores de las tools (ver el punto de cancelar sin código). Render instala `requirements.txt` en cada deploy: sin el pin, una versión nueva podía entrar en medio de la prueba con plata real. Es la versión con la que pasan la CI y el pytest entero. Para subirla: cambiar el pin, correr el pytest entero (SQLite y Postgres) y anotarlo acá; `test_el_sdk_de_mcp_esta_fijo_en_la_version_probada` controla el pin.

- **`.env.example` (punto A, revisión del 19/12):** con `ADMIN_CLAVE` vacía, el panel de Aparecé (`/admin`) queda abierto para cualquiera (`requiere_clave` en `main.py` solo mira la clave si hay una) y el de reservas responde 503. El texto nuevo lo dice y vuelve a decir que en producción es obligatoria. No cambié `main.py`: es de Aparecé, no del módulo.

### Textos de `/turnos` (punto D)

- **Demo con seña simulada: el título dice «Seña simulada»** en lugar de «Falta pagar la seña» (no hay nada que pagar). En un negocio real sin link de pago sigue diciendo «Falta pagar la seña». *(19/12, revisión con /code-review: no alcanza con que falte `link_pago`, porque un demo que cobra de verdad con el link vencido tampoco lo trae y ahí la seña no es simulada. `/turnos` busca en `proximo_paso` el texto de la API `reservas.SENA_SIMULADA`; `test_web_pantallas` controla que sea el mismo.)*
- **«Con este link…» solo en la pantalla.** La API sigue diciendo «Con el link que te dio la página web al reservar…»: ese texto lo lee también el agente por `ver_reserva`, y el día 5 se cambió justamente porque «el link que te mostramos» lo confundía. `/turnos` lo cambia por «Con este link…» cuando tiene el código y el turno está activo, que es cuando el bloque «Copiar el link» está justo abajo. Con el teléfono queda el texto de la API.
- **El bloque «Copiar el link» dice de qué turno es** (servicio, día y hora), para no confundir dos reservas abiertas en el mismo navegador. Lo que se copia sigue siendo solo el link.
- **Con el teléfono, la pantalla dice qué número de reserva busca** («Reserva número …»).
- **El 404 de `/turnos/…` habla del turno.** El sitio es estático y tiene un solo 404 (`out/404.html`), así que no se puede hacer uno propio dentro de `web/app/turnos/` sin tocar la configuración de Render (que no se toca en este PR). Se tocó `web/app/not-found.tsx`, fuera del módulo: si la dirección empieza con `/turnos/`, muestra «No encontramos ese turno» y «revisá el link… si no lo tenés, comunicate con el negocio», sin el informe ni el WhatsApp del diagnóstico. El texto vive en `web/app/_no-encontrada.tsx` y no importa nada del módulo, así el módulo sigue separable (regla 6). Se elige en el navegador: sin JavaScript, o el primer instante, se ve el 404 de siempre. El servidor de `probar-reservas.mjs` ahora responde lo que no existe con `out/404.html` y 404, como Render.

### `/reservar/compartir` (punto E)

- **El cartel y la historia hablan de seña solo si algún servicio activo la pide y se puede reservar.** Ya miraba `pide_sena` de los servicios activos; faltaba `se_puede_reservar`: un negocio que todavía no toma señas no ofrece sus servicios con seña, así que su cartel decía «dejá la seña» de un servicio que no se puede reservar. Ahora dice «Reservá tu turno desde el celu».
- **El aviso de dirección de prueba, más grande y repetido.** Arriba de todo, en 24 px con borde rojo, y dice que el link puede no abrir en el celular de los clientes. En el cartel, arriba del nombre y en un recuadro rojo («Dirección de prueba: este QR puede no abrir. No lo imprimas para un negocio real.»; antes era una línea chica abajo). Con el aviso, el QR del cartel pasa de 100 a 88 mm, para que todo entre con margen: medido con un nombre de 40 caracteres y un link de onrender.com, el contenido entraba pero se comía casi todo el margen *(19/12, revisión)*. En la historia, una franja roja arriba («DIRECCIÓN DE PRUEBA: NO LA PUBLIQUES»), fuera del QR. El demo sigue con su línea chica: ahí el QR es de prueba a propósito.

### `npm audit` de la web (punto G)

`npm ci` avisaba 4 vulnerabilidades (1 baja, 1 moderada, 1 alta, 1 crítica). Todas son de herramientas de la compilación, no de lo que se le sirve a la gente (el sitio es estático):

- **cross-spawn 7.1.0 (crítica, inyección de comandos en Windows) y minimatch 11.0.x (moderada):** las trae eslint. `npm audit fix`, sin `--force`, las pasa a cross-spawn 7.1.2 y minimatch 11.0.18. Solo cambia `package-lock.json`.
- **postcss 8.4.31 adentro de Next (alta) y Next por depender de esa versión (baja):** Next 15 fija postcss 8.4.31 exacto (también la 15.5.31, la última de la 15); `npm audit fix --force` lo arregla pasando a Next 16, que es una versión mayor y cambia la compilación de todo el sitio: no va en un PR de arreglos. Se puso un `overrides` en `web/package.json` (`next` → `postcss ^8.5.35`, la misma versión mayor). Las fallas de postcss son al procesar CSS o mapas de fuente de otros, y acá solo procesa el CSS nuestro al compilar. Con el override, `npm run build` y el lint pasan, el CSS que sale es idéntico byte a byte al de antes y las pruebas de las pantallas pasan. `npm audit`: 0 vulnerabilidades. Cuando se pase a Next 16 (que ya trae postcss 8.5.23 o más), el override se saca.

## Para el día de los pagos: lo que ya se sabe

*(17/12/2026: hecho el día 3, ver la sección de arriba. Se deja como estaba.)*

- El aviso de Mercado Pago se guarda con su propio commit antes de procesarlo; lo que se anota cuando no hay lugar (`pago_sin_turno`) se escribe después del `except HorarioOcupado`.
- Pago tardío: se pasa la reserva a «confirmada» y se llama a `ocupar_bloques` en la misma transacción, conserve o no sus bloques. Si levanta `HorarioOcupado`, todo vuelve atrás y queda `pago_sin_turno`.
- Antes de `ocupar_bloques`, la reserva tiene que estar en un estado vivo (retenida o confirmada): una vencida o cancelada con bloques taparía ese horario para siempre, porque nadie la puede volver a vencer.
- Al reservar: validar el `horario_id` contra el motor, crear la reserva, `ocupar_bloques`, commit, y recién después hablar con Mercado Pago. Nunca con la transacción abierta: mientras tanto, quien quiere ese horario queda esperando.
- La preferencia de Mercado Pago tiene que dejar de cobrar un par de minutos antes de que venza la retención, para que el aviso llegue antes de que otro pueda tomar el horario.
- `origen` sale de una lista fija en el código y el nombre del cliente se valida en la entrada: es donde alguien podría escribir un motivo de consulta. *(16/12/2026: la lista ya no es `mcp`, `web`, `panel`: ver «Reservas por agentes y por la web». Se mantiene lo de fondo: lista fija y nunca el texto del cliente.)*
- El título de la preferencia y su `external_reference` van sin datos del cliente.
- Si la base está ocupada o trabada (un error que no es «horario ocupado»), se responde «probá de nuevo», no el error crudo.

## Para el día de los avisos: lo que ya se sabe

*(Día 4: hecho, ver «Código para ver y cancelar». Del teléfono se decidió que sigue alcanzando para ver, hasta que termina el turno, y nunca para cancelar; `reservar` le dice al agente si a la persona le llega el código por mail, `recibe_codigo`, y nunca le da el código.)*

- **Pendiente, decidido el 16/12/2026: un código aparte para ver y cancelar**, que le llega a la persona en el aviso de la reserva (mail primero; WhatsApp cuando Meta apruebe). Se hace cuando se armen los avisos (`avisos.py`). Cierra la reserva trabada: hoy, con el `reserva_id`, cualquiera le traba a la dueña ver y cancelar por un día con 5 teléfonos equivocados. Y deja de importar que el teléfono se pueda adivinar, porque sin el código del aviso no se ve ni se cancela. En la base va solo su hash, y nunca sale en logs ni en respuestas. Queda para decidir en ese momento si el teléfono sigue alcanzando para ver (no para cancelar), y qué le dice `reservar` al agente sobre ese código.

## Límites conocidos (para decidir más adelante)

- **(día 2) El tope de 3 cuenta solo retenidas, y el teléfono no se verifica.** Con un servicio sin seña, un mismo teléfono puede confirmar muchos turnos que no vencen; y con teléfonos inventados, cualquiera puede retener. Propuestas: verificar el teléfono (código por WhatsApp cuando Meta lo apruebe) y contar también las confirmadas futuras sin seña.
- **(día 2) Con el nombre y el teléfono de una persona se consigue el código de su reserva durante 15 minutos.** Es lo que pide la idempotencia: quien repite el mismo pedido (mismo horario, teléfono y nombre) recibe la misma reserva, con su código, y con el código se cancela. Nombre y teléfono no son secretos (los sabe un familiar o un compañero de trabajo), y para encontrar el horario alcanza con probar los ocupados de un negocio. Atar el reintento a la conexión no sirve detrás de Claude o ChatGPT, que llaman desde muchas IP. Se cierra de verdad verificando el teléfono (código por WhatsApp). *(Día 4: con eso se consigue el número de reserva, no el código para cancelar: el pedido repetido no registra códigos nuevos, y con el número y el teléfono solo se ve.)*
- **(día 2) Con solo el teléfono de una persona se puede saber si tiene señas pendientes, y trabarle las reservas con seña.** Quien reserva con ese teléfono hasta que salta el tope de 3 deduce cuántas retenidas tiene la persona (o sea, si reservó en algún lado en los últimos 15 minutos), y si no cancela las suyas, la deja sin poder reservar servicios con seña, en cualquier negocio, mientras lo repita cada 15 minutos. Lo pide el tope «por teléfono» del día 2; se cierra verificando el teléfono.
- **(día 2) Lo que va en la dirección de un pedido queda en el registro de accesos** (uvicorn y Render guardan ruta y query), aunque la API lo rechace. Por eso el teléfono y los datos de la persona van siempre en el cuerpo, y la web nunca tiene que poner datos de la persona en la dirección.
- **(día 2) Detrás de Claude, ChatGPT o Gemini, la IP es la del proveedor:** sus conectores llaman desde sus servidores, así que las 30 llamadas por minuto se reparten entre todas las personas que usan ese proveedor (un recorrido entero son unas 6 llamadas). Si se queda corto, se sube `RESERVAS_MCP_LLAMADAS_POR_MINUTO`; más adelante, un límite por canal o por teléfono.
- **(día 2) Los límites viven en memoria de un proceso.** Con más de un proceso o una copia de la API, cada uno cuenta lo suyo; y se pierden al reiniciar (en Render, con cada deploy), así que los 5 teléfonos equivocados por día también vuelven a cero. Para eso va a hacer falta guardarlos en la base o en Redis.
- **(día 2) Con el código de una reserva, cualquiera puede trabarle a la dueña ver y cancelar durante un día:** le alcanza con mandar 5 teléfonos equivocados (y repetirlo cada día). Es el precio de que el teléfono no se pueda adivinar desde muchas conexiones. La dueña puede igual avisarle al negocio. Se cierra de verdad con un código aparte para ver y cancelar, que llegue por WhatsApp o mail y no circule con el de la reserva. *(16/12/2026: pendiente decidido, se hace con los avisos: ver «Para el día de los avisos».)* *(Día 4: cerrado para quien tiene el código, que no cuenta intentos. Queda abierto para quien no lo tiene: ver límites del día 4.)*
- **(día 2) Adivinar el teléfono es lento, no imposible:** con característica de 4 cifras (2254, Pinamar; 2477, Pergamino) y la máscara quedan unos 30 números, que a 5 por día se prueban en unos 6 días. Y la reserva se puede ver también después del turno, así que la ventana no es solo la de los 30 días de anticipación: en un año se prueban unos 1.800 de los 9.000 de la característica 11. Se cierra con el mismo código aparte, o mostrando menos dígitos. *(16/12/2026: pendiente decidido, se hace con los avisos: ver «Para el día de los avisos».)* *(Día 4: con el teléfono ya no se cancela, y se ve solo hasta que termina el turno: la ventana queda en los 30 días de anticipación.)*
- **(día 2) La lista de palabras de salud no es completa** y no ve trucos (letras de otros alfabetos que se parecen, palabras partidas). Es una red, no una garantía: la garantía es que no hay campos de texto libre.
- ~~**(día 2) «El link llega en el paso siguiente» todavía no es cierto.**~~ *(17/12/2026: resuelto en el día 3: `reservar` devuelve el link de pago, y sin Mercado Pago no se retiene.)*
- **(día 2) No hay forma de recuperar una reserva sin su código** (por privacidad no hay búsqueda por teléfono). Cuando haya avisos por mail o WhatsApp, el código va en el aviso. *(Día 4: el número y el código van en el mail de confirmación, si la persona dejó su email.)*
- **(día 2) Datos personales:** nombre, teléfono y email del cliente final quedan guardados sin plazo de borrado. Falta decidir cuánto tiempo se guardan después del turno (Ley 25.326).
- **(día 2) El índice nuevo `ix_res_reservas_telefono` no se crea solo en una base que ya tiene `res_reservas`** (`create_all` no toca tablas existentes). Sin él todo anda; solo es más lento con muchas reservas.
- **(día 3) No está probado contra Mercado Pago de verdad.** Todo se probó con un Mercado Pago simulado que sigue la doc. Lo que la doc no dice y hay que mirar en la primera prueba real: si los avisos de la `notification_url` llegan firmados con la clave de nuestra aplicación, si `ts` viene en segundos o en milisegundos, si un reintento trae un `ts` nuevo, si Mercado Pago acepta `marketplace_fee: 0` con el token del vendedor y si el recorrido de marketplace anda con cuentas de prueba. Si los avisos no validan, se rechazan con 401 (Mercado Pago los sigue reintentando unos días) y el pago se confirma igual con la búsqueda periódica, hasta 2 minutos más tarde: en ese caso conviene decidir con el log si el aviso pasa a ser solo «andá a mirar». *(Prueba real, 20/12/2026: los avisos validaron con la clave de la aplicación y confirmaron en 1 segundo, Mercado Pago aceptó `marketplace_fee: 0` con el token del vendedor y el recorrido con cuentas de prueba no anduvo. No se miró en qué unidad viene `ts` ni si un reintento trae uno nuevo: con los avisos validando no hizo falta.)*
- **(día 3) El `user_id` de un aviso no está firmado:** solo sirve para elegir con qué token leer el pago. Lo que decide es la respuesta de Mercado Pago a la consulta con el token del negocio dueño de la reserva.
- **(día 3) Si el negocio deja de tomar señas con una seña en curso** (se desconecta, pierde el permiso, cambia la clave), el link que la persona ya tiene sigue cobrando hasta que vence (como mucho 13 minutos). Desde ese momento no se vuelve a mostrar y se le dice que no lo pague, pero si lo paga igual, ese pago no se puede consultar: la reserva no se confirma, el aviso queda cerrado con `sin_token` y no se le avisa al negocio. La plata está en su cuenta. Si el negocio vuelve a conectar la misma cuenta dentro de los 3 días, la búsqueda periódica encuentra ese pago y lo anota (confirma si el horario sigue libre, o `pago_sin_turno` con su aviso). Es raro, pero existe.
- **(día 3) Desconectar no le quita el permiso a la aplicación en Mercado Pago** (la doc no tiene una forma de hacerlo desde la API): borra los tokens de nuestro lado. El dueño lo quita desde su cuenta de Mercado Pago.
- **(día 3) Cambiar `RESERVAS_CLAVE_CIFRADO` deja a todos los negocios sin cobro** hasta que vuelvan a conectar: no hay una herramienta para volver a cifrar con la clave nueva. Lo mismo invalida los links de conexión sin usar. Los tokens no se borran: el panel dice que no se pueden leer con la clave de ahora, y si se vuelve a poner la anterior, vuelven a cobrar.
- **(día 3) El `code` del OAuth puede quedar en los logs del proxy de Render,** que guarda la dirección entera; el filtro solo lo saca del registro de uvicorn. El `code` dura 10 minutos, sirve una vez y no alcanza sin el secreto de la aplicación (ni sin el verificador PKCE, si está prendido).
- **(día 3) La búsqueda periódica y el procesamiento de avisos corren en el mismo proceso de la API.** Con más de una copia, cada una hace su búsqueda (no rompe nada, porque todo es idempotente, pero son más consultas a Mercado Pago). Si la app se reinicia justo después de responder 200 a un aviso, ese aviso queda sin procesar y lo toma la búsqueda siguiente.
- **(día 3) No hay pantalla ni ruta para cargar negocios, servicios ni señas:** hoy se cargan en la base. Para probar con un pago real chico hay que poner una seña chica a mano (ver deploy.md).
- **(día 3) Si el negocio conecta otra cuenta de Mercado Pago con una seña en curso,** el link de esa reserva sigue siendo de la cuenta anterior, y el mismo pedido repetido lo devuelve igual. Si se paga, el aviso llega con el `user_id` viejo, que ya no es de ningún negocio: queda `negocio_desconocido`, la reserva no se confirma y no se le avisa al negocio (la plata está en la cuenta anterior). Para cerrarlo habría que guardar en `res_pagos` la cuenta con la que se creó cada link y anular los links pendientes al cambiar de cuenta. Es raro (cambiar de cuenta en los 13 minutos de una seña), así que queda anotado. *(Día 5: ya no se puede cambiar de cuenta con una seña en curso: ver «Revisión adversarial de toda la rama».)*
- **(día 3) Cancelar no apaga el link en Mercado Pago:** la reserva se cancela y el horario se libera enseguida, pero la preferencia sigue cobrando hasta su vencimiento (como mucho 13 minutos). Hoy solo se le avisa a la persona que no lo pague; si lo paga, queda `pago_sin_turno` y el negocio lo devuelve. Mercado Pago permite cambiar la preferencia (`PUT /checkout/preferences/{id}`), pero la doc no dice que cambiar el vencimiento corte un checkout ya abierto: se prueba con cuentas reales antes de usarlo.
- **(día 3) Un aviso cuyo pago Mercado Pago no encuentra queda cerrado** (`pago_no_encontrado`) y no se reintenta: si fue un pago que tardó en aparecer, lo encuentra la búsqueda periódica (hasta 3 días después del vencimiento de la reserva, mientras siga sin ningún pago; si ya tenía uno, hasta 60 minutos).
- **(día 3) Una devolución se ve solo por el aviso:** la búsqueda periódica busca pagos aprobados, así que una devolución o un contracargo sin aviso no se nota hasta que llega uno. Lo de la plata lo ve el negocio en su Mercado Pago igual.
- **(día 3) Los errores de la base pueden llevar los parámetros de la consulta:** el motor de SQLAlchemy no tiene `hide_parameters`, y en un error de la base esos parámetros pueden incluir un token cifrado. El módulo nunca escribe el error crudo (solo su tipo), pero el motor lo arma `app/db.py`, fuera del módulo: se cambia ahí cuando Valentino lo decida.
- **(día 3) La columna `res_conexiones_mp.pkce` es nueva:** como no hay nada desplegado todavía, la tabla se crea con ella. Si ya hubiera una `res_conexiones_mp` sin esa columna, hace falta agregarla a mano (`ALTER TABLE res_conexiones_mp ADD COLUMN pkce BOOLEAN DEFAULT FALSE`): el módulo crea tablas, no las cambia.
- **(día 4) Quien no tiene el código depende del teléfono para ver, y eso se le puede trabar.** Si reservó por un agente sin dejar email (o el mail no salió), ve su reserva con el número y el teléfono, y cualquiera que tenga su número le gasta los 5 teléfonos equivocados del día. Cancelar no cambia (sin código ya era con el negocio), pero el pendiente del 16/12 decía que el código «cierra la reserva trabada»: la cierra solo para quien tiene el código. Se cierra del todo cuando el código llegue también por WhatsApp (todas las reservas tienen teléfono).
- **(día 4) `recibe_codigo: true` puede no cumplirse.** Dice que el mail va a salir si la persona dejó email y los mails andan, pero el mail puede salir tarde por el tope del día (si alguien lo gastó a propósito) o por la cuota de Resend, o rebotar. Entonces la persona no tiene el código: ve con el teléfono y cancela con el negocio.
- **(día 4) Resend guarda una copia de cada mail** (con el link y el código) que se ve en su panel por el tiempo que diga su plan. Quien entre a la cuenta de Resend ve los códigos de los turnos que todavía no pasaron: hay que cuidarla como la de Render (con verificación en dos pasos). El seguimiento de clics de Resend tiene que estar apagado (deploy.md): si no, cambia cada link por uno suyo y el código pasa por sus servidores.
- **(día 4) Los filtros de mail de empresas** (como los «vínculos seguros» de Outlook o un antivirus) a veces abren los links para revisarlos, así que ven el código. Abrir `/turnos/` no cancela nada (hay que tocar «Cancelar el turno» y confirmar), pero es como haber reenviado el mail.
- **(día 4) El código queda guardado en el navegador** (`localStorage`) hasta que termina el turno, y la dirección `/turnos/?r=…` queda en el historial: en una compu compartida, otra persona puede abrir el turno y cancelarlo. Es lo que permite volver de Mercado Pago sin el mail.
- **(día 4) La vuelta automática de Mercado Pago** (`auto_return`) es solo para pagos aprobados, y según su doc solo con tarjeta de crédito: con otros medios la persona toca «Volver al sitio» o vuelve con «atrás». Si paga en la app de Mercado Pago, la vuelta puede abrirse en otro navegador, que no tiene el código: la pantalla pide el teléfono para ver.
- **(día 4) La hora en que Resend renueva la cuota del día no está en su documentación pública:** pasada la cuota se reintenta cada hora (la del mes, cada 12 horas) sin gastar intentos, y un mail de un turno caduca igual cuando empieza el turno.
- **(día 4) «enviado» quiere decir que Resend lo aceptó, no que llegó.** Los rebotes no se ven acá (no hay webhooks de Resend): se buscan en su panel con el `proveedor_id` del envío.
- **(día 4) El mail de confirmación puede llegar dos veces** solo si la base se cae justo después de mandarlo y el reintento llega a Resend pasadas sus 24 horas de memoria de claves (con la misma clave, antes de eso Resend no lo repite). Los dos códigos valen.
- **(día 4) La cuota del plan gratis de Resend se puede gastar a propósito.** Con reservar y cancelar sin seña en un negocio real, cada vuelta manda mails al negocio (que no tienen tope) y a la persona. Los topes frenan el spam a otras casillas y los mails con código esperan en vez de perderse, pero con 100 mails por día alguien con varias IP puede atrasar los avisos de un día. Si pasa, la salida es el plan pago de Resend o bajar `RESERVAS_MCP_LLAMADAS_POR_MINUTO` (vale también para la web).
- **(día 4) Los mails salen desde el proceso de la API.** Con el plan gratis de Render dormido no sale nada; al despertar salen los pendientes, salvo los de turnos que ya empezaron. Con más de una copia de la API, la toma con UPDATE condicional evita que un mail salga dos veces.
- **(día 4) El JSON-LD se arma en el navegador.** Google ejecuta JavaScript y lo lee; otros buscadores y los rastreadores de IA pueden no hacerlo. Para que lo vean todos hay que generarlo al compilar o en el servidor, una página por negocio. Se decide cuando `/reservar` llegue a `main` y se decida indexarla (en el puente va con `noindex`).
- **(día 4) La web del puente es una copia entera de la web** (portada, `/admin`, `/informe`) en otra dirección. Se publica con `X-Robots-Tag: noindex` en todo el sitio (deploy.md) para que no compita con la de `main` en los buscadores.
- **(día 4) El teléfono del negocio ahora sale en `ver_servicios` y en cada reserva.** Es el que cargó el negocio como dato comercial; si alguno cargó un celular personal, queda a la vista de cualquiera que use la página o un agente.
- **(día 4) Datos personales en Resend:** `res_envios` no guarda direcciones, pero Resend sí guarda el mail entero (dirección, nombre, turno). Sigue sin decidirse el plazo de borrado (Ley 25.326), y ahora hay que contar también esas copias.
- **(día 5) Un pago en la cuenta anterior de Mercado Pago cuyo aviso llega tarde no lo ve nadie.** Cambiar de cuenta se frena mientras hay señas esperando el pago y 30 minutos más. Un aviso que llegue después de eso, de un pago hecho en la cuenta anterior, queda como `negocio_desconocido`: la plata está en la cuenta anterior del negocio y nadie le avisa. ~~Hay además una carrera de segundos: una reserva que ya pidió el permiso de la cuenta anterior y todavía no guardó su link no frena el cambio.~~ *(Ronda 2: la carrera quedó cerrada, y los links de señas ya pagas también frenan el cambio.)*
- **(día 5) La guardia contra la cuenta de Aparecé depende de una variable.** Mira el número de cuenta guardado, no le pregunta a Mercado Pago de quién es el permiso. En la copia de reservas, sin `MP_RESERVAS_CUENTAS_DE_APARECE` cargada no rechaza nada.
- **(día 5) La comisión se comprueba al crear el link, no al cobrar.** No está verificado contra Mercado Pago que la respuesta de crear la preferencia traiga `marketplace_fee`; si no lo trae, el chequeo no ve nada. Del lado del pago no se mira `fee_details`.
- **(día 5) Un contracargo de un turno ya pasado o cancelado no le avisa nada al negocio:** el pago queda `devuelto` y se ve solo en la base y en su Mercado Pago. Y si el turno se cancela después de anotado el aviso, el mail no sale pero el panel lo sigue mostrando.
- **(día 5) El teléfono no se verifica.** Los topes por teléfono (3 retenidas, 5 turnos sin seña) se esquivan cambiando de número, y con el número de otra persona se le puede gastar el tope a ella (en negocios reales con seña, 3 cada 15 minutos; sin seña, sus 5 turnos en un negocio, que ella no puede cancelar sin el código; desde la ronda 2, para lo de sin seña hace falta además su nombre). El freno de fondo es el límite por IP. Se cierra con el teléfono verificado por WhatsApp.
- **(día 5) Muchas personas detrás de una misma IP comparten cada balde de `/mcp`** (120 lecturas y 30 escrituras por minuto entre todas). Cuando haya tráfico real de agentes hay que subir las dos variables en Render; la IP no identifica a nadie cuando llama la nube de un proveedor.
- **(día 5) Los turnos que cruzan la medianoche no se ofrecen.** Las reglas son por día (hasta las 24:00): un negocio que atiende de 20:00 a 2:00 se carga como dos reglas y el turno de 23:30 a 0:30 no sale. No afecta a consultorios ni estéticas; para canchas o bares hay que unir las reglas de días seguidos.
- **(día 5) El pedido repetido devuelve la reserva también si se hizo con código.** Quien sabe el nombre, el teléfono y el horario de otra persona, dentro de los 15 minutos, recibe su número de reserva (y con el teléfono ya podía verla). Es la regla del día 2. Ahora los nombres equivocados cuentan como intentos, y eso tiene un costo: 5 nombres equivocados le cierran a la dueña el camino del teléfono por un día (con el código sigue entrando).
- **(día 5) Con seña y menos de 5 minutos para el inicio, `ver_horarios` ofrece el horario y `reservar` lo rechaza.** Solo con una anticipación menor que 5 minutos.
- **(día 5) Las listas de palabras de salud y de signos parecidos son listas:** siempre va a faltar algo. Son el freno para el caso común, no una garantía.

- Todos los recursos activos de un negocio hacen todos sus servicios. Para «este servicio lo hace solo tal profesional» va a hacer falta una tabla nueva (`res_servicios_recursos`).
- Una reserva ocupa un solo recurso. «Profesional + sillón a la vez» todavía no existe.
- La seña es un monto fijo en pesos por servicio (no un porcentaje).
- No hay feriados nacionales cargados: cada negocio carga sus excepciones. *(Cambió el 23/12/2026: ver «Pulido para la demo».)*
- Un recurso es un solo lugar: una clase con 10 cupos hoy serían 10 recursos. Y como todo recurso se ofrece para todos los servicios, conviene cargar como recurso solo lo que tiene agenda propia (profesionales, canchas).
- Un turno no puede cruzar la medianoche: el horario de un día termina a las 24:00.
- El largo máximo de los textos solo lo hace cumplir Postgres. Cuando entren datos de afuera (nombre y teléfono del cliente, avisos de Mercado Pago) hay que validar el largo en la entrada, y `res_eventos_mp.resultado` guarda códigos fijos, nunca el texto de un error.
- Las rutas GET de `/api/reservas` (buscar, servicios y horarios) son públicas y no tienen límite de pedidos por minuto (las rutas públicas que ya tenía la API tampoco). *(16/12/2026: por `/mcp`, `ver_horarios` ahora sí cuenta para el límite por IP.)* *(Día 4: por REST también, en un balde aparte para lo que solo lee.)*
- El primer día con horarios entra entero aunque pase los 120. En un negocio con muchos recursos y grilla fina (20 canchas abiertas las 24 horas, con turnos cada 5 minutos) un solo día son miles de horarios y cerca de 1 MB de respuesta: para negocios así va a hacer falta pedir por recurso o por franja horaria.
- Al pedir muchos días, los bloques ocupados se leen de la base para todo el rango aunque la respuesta corte antes. Con una agenda enorme y casi llena (20 canchas las 24 horas al 90 %: unos 166.000 bloques en un mes) pedir 31 días tarda entre 0,4 y 0,8 segundos, contra 0,02 a 0,04 de pedir un día: unas 20 veces más. En un consultorio no se nota. Si hace falta, se leen de a una semana a medida que se piden.
- El servidor MCP admite un solo arranque de la app vivo por proceso, que es lo que hay en producción. En los tests, si conviven dos (dos `TestClient(app)` abiertos a la vez, o el fixture `cliente` junto con `con_cliente`), al cerrarse el segundo el primero responde 503 en `/mcp`; uno después del otro no hay problema.
- Las tablas se crean con `create_all`, que no cambia tablas que ya existen. Si una tabla `res_*` necesita una columna nueva, hay que sumar una migración en `db._migrar` (decisión de Valentino) o, en una base sin datos reales, borrar esas tablas. *(Día 6: así se hizo, con `db._migrar_reservas()`.)*
- **(día 5) Un pago en un link que quedó abierto al desconectar Mercado Pago no lo ve nadie si el negocio no vuelve a conectar la misma cuenta.** Desconectar dice en su respuesta cuántos links quedan abiertos, pero no anota ningún aviso para el negocio: si alguien paga, el aviso de Mercado Pago queda cerrado como `sin_token`. Si se vuelve a conectar la misma cuenta dentro de los 3 días, ese aviso se procesa de nuevo *(ronda 3)*; si el aviso no llegó, la búsqueda periódica lo encuentra hasta 3 días después si la reserva no tenía ningún pago, y solo hasta 60 minutos después si era el segundo pago de una seña ya paga. El texto de la respuesta de desconectar se quedó con esto último, que es lo seguro.
- **(día 5) Quien sabe el nombre y el teléfono de una persona puede saber cuántos turnos sin seña tiene en un negocio,** reservando con esos dos datos hasta el tope de 5 (y de paso le gasta el cupo, que ella no puede liberar sin el código). Con solo el teléfono ya no. El tope de 3 retenidas sigue siendo por teléfono, sumando todos los negocios reales, como se decidió el día 2: dice si esa persona tiene señas esperando el pago en algún lado, no en cuál. Y como el tope sin seña es por nombre, un mismo teléfono con nombres distintos puede sacar más de 5 turnos en un negocio (antes hacía falta cambiar de teléfono, que tampoco se verifica). Se cierra con el teléfono verificado por WhatsApp.
- **(día 5) Una persona de apellido Muela, Muelas o Diente no puede reservar con su apellido entero,** ni dejar un email que lo lleve como palabra aparte («laura.muela@…»): esas palabras se quedan en la lista de salud, porque sin ellas pasaría «Ana Pérez muela» y la regla 3 pesa más que un apellido poco frecuente. La salida es reservar con la inicial del apellido («Laura M.») y dejar otro email o ninguno. El error le dice que no escriba datos de salud, que no es lo que hizo: si aparece un caso real, se cambia el texto o se mira la posición de la palabra en el nombre.
- **(día 5, ronda 3) Un contracargo que se revierte deja la seña como devuelta.** Si después de un contracargo Mercado Pago vuelve el pago a «approved» (el negocio ganó la disputa), el pago sigue `devuelto`: la reserva dice que no tiene la seña y un pago nuevo de esa reserva se toma como la seña que vale. No está comprobado que Mercado Pago haga ese cambio de estado (no hay red a Mercado Pago desde acá); si pasa en la prueba real, se suma.
- **(día 5, ronda 3) «Entró un pago que no coincide con la seña» sale aunque el negocio ya lo haya devuelto,** si el mail se atrasó: ese pago no se anota como pago de la reserva, así que no hay de dónde saberlo. Pasa solo con el mail atrasado (sin proveedor, cuota del día).
- **(día 5, ronda 3) Una devolución cuyo aviso llegó sin `user_id` no la ve nadie.** Queda `negocio_desconocido` y la reserva sigue diciendo que la seña está paga. Volver a conectar no lo reabre: no se sabe de qué cuenta es.
- **(día 5, ronda 3) En un navegador compartido, el código para ver y cancelar queda guardado hasta que termina el turno.** Quien abre después `/turnos/?r=…` en ese mismo navegador (desde el historial) ve el turno y lo puede cancelar. Hace falta el mismo navegador; no hay botón para olvidar el código en ese dispositivo. Si aparece el caso (una tablet en la recepción del negocio), se suma ese botón o se guarda solo en la pestaña.
- **(día 5, ronda 4) Una seña pagada a tiempo cuyo aviso se procesa recién después del fin del turno queda como pago sin turno.** Pide que Mercado Pago no conteste durante todo el turno. El texto dice que el horario ya no estaba, que no es exacto; el negocio decide igual (devolver o acordar otro horario).
- **(día 5, ronda 4) El filtro de salud conoce castellano, inglés y portugués,** y no una palabra escrita entera con letras de otro alfabeto que se ven iguales (toda en cirílico). Sigue siendo una red, como dice la ronda 3.
- **(día 5, ronda 5) Un motivo escrito todo pegado a otra palabra pasa el filtro** («anadolordemuela@gmail.com», «Ana Pérezdolor»). Buscar palabras de salud adentro de otras daría falsos positivos con nombres reales; el filtro es una red, no un muro.
- **(día 5, ronda 3) `/turnos` usa el reloj del teléfono o la compu.** Con la hora corrida 45 minutos o más, deja de actualizarse sola mientras espera el pago (el turno se confirma igual; hay que recargar), y con el reloj adelantado olvida el código un rato antes del fin del turno. La API no manda su hora; corregirlo es sumarla a la respuesta.
- **(día 5) Los mails de prueba del demo siguen diciendo «Tu turno está confirmado» y «Turno confirmado».** Llevan «[Prueba]» en el asunto y, primero, «Es una prueba con un negocio inventado: no hay ningún turno real», pero el título no cambió como en `proximo_paso` y en `/turnos`. Le llegan solo al equipo de Aparecé (`RESERVAS_DEMO_EMAIL`); si se abre el demo a otra gente, conviene cambiarlos en `mensajes.py`.
- **(día 6) `via` la escribe quien arma el link.** Alguien puede compartir `?via=qr` en Instagram y esas reservas cuentan como del QR. Es una pista para contar, no una medición exacta.
- **(día 6) Las visitas cuentan cargas de la página, no personas:** recargar `/reservar` suma otra. Contar personas pediría guardar algo de cada una (una cookie o la IP), y eso no se guarda.
- **(día 6) Las búsquedas de los agentes cuentan cada `ver_horarios`:** un agente que pide tres semanas seguidas suma tres. Y un agente que abre la página web en lugar de usar MCP (si corre JavaScript) cuenta como visita de la web, con `via=link`.
- **(día 6) «Fuera de horario» usa los horarios de hoy:** si un negocio cambia sus horarios, las reservas viejas se miden con los nuevos. No mira feriados ni vacaciones.
- **(día 6, cambiado el 22/12/2026) La asistencia se puede deshacer solo dentro de las 24 horas.** Antes no se podía corregir. Pasado ese plazo, o si se marcó antes de la rama `puente-agenda`, se arregla solo con SQL.

## Día 7: Estética Demo, agenda y demo para video

### Estética Demo (`semilla.py`)

- **`estetica-demo`**, «Estética Demo», rubro `estetica`, en La Plata, con `demo = true`. Dos profesionales (Sofía Demo y Marta Demo) y tres servicios: Limpieza facial (60 min), Perfilado de cejas (30 min) y Depilación láser (45 min, seña de $5.000). Sin precios, descripciones, fotos, dirección, teléfono ni email: no se inventan.
- **Horario, decidido por mí:** martes a viernes de 10 a 19 y sábados de 9 a 14. El pedido decía «sábados»; lo leí como «atiende también los sábados», que es lo común en estética, y no como «solo los sábados», que dejaría el demo sin horarios casi toda la semana.
- **Su seña es siempre simulada**, aunque `RESERVAS_DEMO_COBRA=1` haga cobrar de verdad al consultorio, y aunque alguien le conecte un Mercado Pago (`semilla.SIEMPRE_SIMULADA`, `catalogo.cobra_con_demo_cobra`). El panel lo dice. Así el video de la seña paga sale del consultorio y la estética nunca cobra.
- **La semilla mira cada negocio por su id.** Crea el que falta y no toca el que ya está, ni sus servicios ni sus horarios. En Render alcanza con volver a correr `python -m app.reservas.semilla`: suma la estética y no pisa lo que se haya cambiado a mano en el consultorio.
- **`buscar_negocios` muestra los demos solo con «demo».** Antes, en una base sin negocios reales, el demo salía en cualquier búsqueda. Con dos demos, un agente que busca «estética en La Plata» de verdad terminaría reservando en uno inventado. `prueba_reserva.py` ahora busca con «demo».


### Agenda (`agenda.py`, `/reservar/agenda`)

- **Hoy y mañana son días de Argentina:** de las 00:00 de hoy a las 00:00 de pasado mañana, en `America/Argentina/Buenos_Aires`. A las 23:59 todavía es «hoy» aunque en UTC ya sea el día siguiente (test). Un turno se ubica por su inicio.
- **Qué sale y qué no:** hora, servicio, profesional, estado, seña, seña paga, canal, via y la inicial del nombre. Nunca el nombre entero, el teléfono, el email ni el código, tampoco en el CSV ni con la clave (test). (24/12/2026: sigue así en la lista y en el CSV. El teléfono sale aparte, de a un turno, con «Ver teléfono» y solo con la llave del dueño.) Las vencidas no salen: no ocupan el horario y serían ruido en el mostrador. Las canceladas sí, tachadas, para que el negocio vea que se liberó.
- **Quién la ve:** el demo sin clave, porque sus datos son inventados y tiene que poder mostrarse en un video. Un negocio real, solo con `ADMIN_CLAVE` (no hay clave por negocio todavía). Sin clave, un id que no existe da 401 igual que uno real, para no dejar averiguar qué ids existen. Una clave equivocada da 401 también en el demo: si la mandás, tiene que ser la buena.
- **El número de reserva, solo con la clave.** Sin clave no hace falta (no se puede hacer nada con él) y es lo único que identifica una reserva. Con la clave sale para que la página llame a las rutas del panel de siempre (`/admin/reservas/{id}/asistencia` y `…/cancelacion`): no hice rutas nuevas para actuar.
- **El CSV es de la agenda, no de las métricas:** los turnos de hoy y mañana con las mismas columnas que la pantalla (sin el número de reserva). Las métricas ya tienen su CSV en `/admin/metricas`. Pide la clave aun en el demo: el pedido decía «acciones con X-Clave».
- **Los números del día salen de `metricas.calcular`** para hoy y ese negocio, sin copiar la cuenta (test: son los mismos que `/admin/metricas`). Ojo: cuentan las reservas hechas hoy, no los turnos de hoy; la pantalla dice «reservas hechas hoy».
- **La clave en la web:** solo en `sessionStorage` (se borra al cerrar la pestaña; *Salir* la borra antes) y solo en el encabezado `X-Clave`, nunca en la dirección. Es la única pantalla del módulo que la manda: `test_web_pantallas.py` lo controla, y que solo arme rutas de `/negocios/` y `/admin/reservas/`. Cambié ese test, que antes prohibía `X-Clave` en todo el módulo: ahora lo prohíbe en todas las pantallas menos en la agenda.
- **Refresco cada 15 segundos,** solo con la pestaña a la vista (y al volver a ella). Si un refresco falla, queda la agenda anterior con el aviso: el próximo puede andar. Está en el balde de lo que lee (120 por minuto por IP): una agenda abierta gasta 4.
- **Cancelar pide confirmación** («¿Cancelar el turno de las 11:00?») y no promete el mail: depende de si la persona dejó el suyo y de que los mails anden.
- **`ADMIN_CLAVE` no se le da al negocio** (lo marcó la revisión): abre todo `/admin`, de todos los negocios. Así que, por ahora, la agenda de un negocio real es para alguien de Aparecé; la pantalla y `deploy.md` lo dicen. Para que el dueño la mire en su mostrador hace falta una clave por negocio (o un link firmado solo de lectura): queda pendiente para decidir con Valentino, no la inventé en este PR.
- **Solo vale la respuesta del último pedido** (lo marcó la revisión): cada carga lleva un número y una respuesta vieja no pisa la pantalla. Antes, mientras había un refresco en vuelo, se salteaba la carga de después de cambiar la clave, de *Salir* o de marcar un turno, y la pantalla podía quedar con lo de antes hasta el próximo refresco. *Salir* además esconde los botones al instante.
- **Mirar si es el demo también es una consulta:** con la base ocupada da 503 con `Retry-After`, como cualquier lectura, y no un 500 (test).

### Demo para video (punto D)

- **El aviso de demostración queda fijo arriba** (sticky) en `/reservar`, `/turnos` y la agenda, solo en los negocios demo: en un video o una captura se ve siempre que es de prueba. Los pasos a los que baja la página quedan debajo del aviso, no tapados. La prueba del navegador controla que se vea después de bajar.
- **`sena_simulada` en `ver_servicios` (campo nuevo).** La página del demo decía «se paga una seña de $5.000 con Mercado Pago» antes de reservar, y en la Estética Demo eso no es verdad nunca. La página no tenía cómo saberlo: `toma_senas` es `true` en los dos casos. Con el campo, dice «seña simulada: no se paga nada» y el botón es «Reservar». Es un campo más (los clientes que no lo conocen lo ignoran) y la descripción de `ver_servicios` lo nombra para los agentes.

### Script del video (punto E)

- **Contra la API local de verdad, nada interceptado:** sirve también como prueba de punta a punta. Se niega a correr contra algo que no sea `localhost` o `127.0.0.1`, para no dejar reservas de prueba en Render.
- **Los 20 segundos se miden con una agenda abierta desde antes** (en otro contexto del navegador, sin grabar), que tiene que mostrar la reserva sola, sin recargar. Abrir la agenda después de reservar la mostraría siempre al toque y no probaría el refresco. En la prueba tardó 10,8 s.
- **Antes de grabar, pregunta a la API si el primer horario libre cae hoy o mañana.** El sábado a la tarde el próximo del consultorio es el lunes y la agenda no lo mostraría: el script lo dice en vez de grabar un video vacío.
- **El video queda en `web/videos/`,** con `/videos/` y `*.webm` en el `.gitignore` de la web.
- Además de este script, `probar-reservas.mjs` suma dos pruebas de la agenda con la API interceptada (que corren en el CI): la reserva nueva aparece sola en menos de 20 s, y la clave queda solo en la pestaña y va en `X-Clave` a las acciones.

### `demo.md` (punto F)

- **No se paga en vivo:** el paso de la seña es el video del pago real, grabado una vez con el recorrido de deploy.md (pago real chico) y después se vuelve a la seña simulada. Así una demo no depende de Mercado Pago ni de una tarjeta.
- **Se dice siempre que es de demostración** y no se promete que la IA nombre al negocio: lo que se muestra es que, con el puente conectado, el asistente reserva con los horarios reales.
- Sin `ensayo-render.md`, como pidió Valentino: no hay nada que dependa de él.

## Diseño de la web (rama `puente-diseno`)

Solo web: los pedidos a la API, el QR, el noindex, el export estático y el refresco de 15 s de la agenda quedan
iguales. El sistema y sus reglas están en [`diseno.md`](diseno.md).

- **Todo en `_lib/diseno.css`, adentro del módulo,** y no en `globals.css`: así el diseño de reservas no toca la
  portada ni el informe (regla 6), y se lleva con el módulo si se separa.
- **La letra es la de la portada (Encode Sans por `@fontsource`), no Plus Jakarta Sans con `next/font`:** ya está en
  el sitio, sale del mismo dominio y no necesita red al compilar. El prompt dejaba elegir.
- **Un color más, `--r-borde-campo` (#8b849c):** el borde de la lista (#e7e3f0) da 1,2:1 contra el blanco y no
  alcanza para ver dónde se toca o se escribe (WCAG pide 3:1 para eso). Queda solo en campos y píldoras sin elegir;
  las tarjetas siguen con el de la lista.
- **`/reservar` en tres pasos de una sola página,** sin cambiar la dirección: tocar un horario ya pasa al paso 3, y
  «Cambiar el servicio» y «Cambiar el horario» vuelven. No se usa el historial del navegador para los pasos: con el
  export estático, el «atrás» de Next recarga la página y se perdería lo escrito.
- **Si el horario se ocupa al reservar** (409 o 404), el error ofrece «Elegir otro horario», que vuelve al paso 2 con
  nombre, teléfono y email intactos (prueba nueva en `probar-reservas.mjs`).
- **El aviso «tarda más de lo normal» sale a los 3 s** (antes 5 s), en `/reservar`, `/turnos`, compartir y la
  agenda. Explica que la primera vez del día puede tardar hasta un minuto (Render despierta el servicio).
- **La agenda:** las acciones de cada turno (vino, faltó, cancelar) van en un bloque plegable por turno, y bajar el
  CSV y salir en otro al final; cancelar sigue pidiendo confirmación. Lo nuevo se resalta 2 s solo con color (fondo
  amarillo y anillo del acento): no cambia el alto, así no salta nada (lo controla la prueba). Lo «nuevo» se reconoce
  por el número de reserva o, sin la clave, por hora, servicio, profesional e inicial; al cambiar la clave se empieza
  de cero para no resaltar todo.
- **El aviso de prueba nunca más chico:** en compartir, la línea de «dirección de prueba» pasó de 13 px a un chip del
  tamaño del texto, y en el cartel la línea del demo se agrandó (4,2 mm, en negrita).
- **El cartel y la historia** llevan los colores escritos a mano (salen impresos o como PNG y no leen CSS): banda
  violeta de la marca, franja del acento y el QR en una tarjeta blanca.
- **La privacidad vive en `/reservar/privacidad/` y no en `/privacidad`:** la regla 6 deja las pantallas del módulo
  en `web/app/reservar/` y `web/app/turnos/`. El link está en el pie de todas sus pantallas. Dice solo lo que el
  código guarda (revisado en `modelos.py`, `limites.py`, `metricas.py`, `accesos.py` y `_lib/api.ts`). **Para
  Valentino:** hoy las reservas no se borran nunca y no hay forma de borrar los datos de una persona; la página lo
  dice así y manda a pedírselo al negocio. Falta decidir cuánto se guardan.
- **La prueba de la regla del módulo** (`test_web_pantallas.py`) pedía `useSearchParams` en todo `page.tsx`; la de
  privacidad no lee la dirección, así que queda exceptuada por nombre.
- **CI:** suma `contraste.mjs` (antes del build) y `grabar-demo.mjs` contra una API local con SQLite y la semilla. El
  demo no tiene horarios el sábado a la tarde ni el domingo; esos días, con `SIN_HORARIO=omitir`, el script avisa
  (`::notice::`) y termina bien en vez de fallar. El video queda como artefacto del run por 7 días.
- **Lo que marcó la revisión (/code-review alto), arreglado:** 1) la privacidad decía que el código «no le llega a
  ningún servidor», pero la página lo manda a la API para ver y cancelar: ahora dice que no viaja en la dirección
  (no queda en los registros) y que la base guarda solo su huella; y que el navegador lo borra la próxima vez que se
  abre la página, no sola al terminar el turno. 2) `/turnos` había perdido el teléfono del negocio al sacar la
  cabecera: vuelve, con su link para llamar (prueba). 3) En `/reservar`, el error al reservar (con «Elegir otro
  horario») quedaba abajo del formulario, tapado por la barra fija: ahora sale en la barra, pegado al botón (la
  prueba controla que se vea en la pantalla).

## Agenda del dueño y cuánto se guardan los datos (rama `puente-agenda-datos`)

Las dos las decidió Valentino el 19/12/2026, sobre las opciones que le propusieron.

### Link privado de la agenda (`llave_agenda.py`)

- **Un link por negocio que funciona como su llave, y de ningún otro:** `/reservar/agenda/?n=NEGOCIO#k=LLAVE`. El
  dueño lo guarda en el celu y entra sin escribir nada; ve su agenda, baja el CSV y marca quién vino o cancela, solo
  en su negocio. No abre `/admin`, las métricas ni otro negocio: para eso sigue `ADMIN_CLAVE`, que no cambia.
- **La llave:** 32 bytes al azar (43 caracteres). En la base va solo su huella, `sha256("res_agenda|negocio|llave")`,
  atada al negocio: copiada a otra fila no abre nada. La llave sale una sola vez, en la respuesta que la crea.
- **Revocable:** `POST /api/reservas/admin/negocios/{id}/agenda/link` saca una nueva y la anterior deja de andar en
  el próximo pedido; `DELETE` la borra; `GET` dice si hay y desde cuándo, nunca la llave. Todo con `ADMIN_CLAVE`.
- **Va después de «#»** para que no viaje en la dirección: no queda en los registros de ningún servidor ni sale en el
  Referer. A la API llega solo en el encabezado `X-Agenda`. **Queda en el link** a propósito: si la página la sacara
  de la barra, el dueño no podría guardarla en el celu. Por eso la página no la guarda en ningún otro lado, y avisa
  «Este link es la llave de tu agenda: no lo compartas ni la dejes abierta en una pantalla que vean los clientes».
  Lo marcó la revisión (menor): en una tablet del mostrador alguien podría copiar la dirección. Si el negocio quiere
  una pantalla para el mostrador, lo que corresponde es una vista sin acciones con otra llave; queda para cuando haga
  falta.
- **Acciones del dueño en rutas propias** (`/negocios/{id}/agenda/reservas/{r}/cancelacion` y `/asistencia`): piden
  la llave antes de actuar y pasan `negocio_id`, así una reserva de otro negocio da 404 (no existe para él). La prueba
  de reglas del módulo controla las dos cosas. Una llave equivocada da 401 aunque sea el demo, y un negocio que no
  existe da lo mismo que uno con otra llave.
- **Pendiente para Valentino:** `deploy.md` (sección 11) todavía dice que la agenda de un negocio real la mira
  alguien de Aparecé. No lo toqué porque quedó fuera de lo que se toca sin vos; cuando lo revises, el paso nuevo es
  sacar el link con el `POST` de arriba (en `/docs`, con `ADMIN_CLAVE`) y pasárselo al dueño.

### Datos de las personas: 12 meses (`retencion.py`)

- **Nombre, teléfono y email se borran 12 meses después del turno** (el fin del turno, mismo día y hora del año
  anterior; un 29 de febrero cuenta como 28). Quedan vacíos y se anota `datos_borrados`. La reserva sigue con todo lo
  demás (servicio, día, estado, canal, via, precio, seña), así que las métricas no cambian (test).
- **La seña se conserva:** `res_pagos` (monto, fechas, número de pago de Mercado Pago) no tiene datos de la persona y
  el negocio lo necesita para sus cuentas. Cuánto tiempo, queda para definir con el contador.
- **También se borran las huellas de sus códigos** (`res_accesos`): ya no valían desde el fin del turno.
- **Cuándo corre:** una vez por día, con la tarea periódica de la app; y a mano, `python -m app.reservas.retencion`.
  Es idempotente (una reserva ya borrada no se toca más), va en lotes y con `SKIP LOCKED`, como vencer retenidas.
- **Por qué 12 meses:** lo decidió Valentino. «No se borran nunca» chocaba con la ley de datos personales, que pide
  guardarlos solo mientras hagan falta; un año alcanza para que el negocio vea a quién atendió y para cualquier
  reclamo del turno.
- `/reservar/privacidad` dice esto en vez de «no se borran nunca».

## Arreglos de la prueba en Windows (19/12/2026, rama `puente-windows`)

Cuatro arreglos chicos de la prueba de Valentino en Windows. Ninguno cambia lo que prueban los tests ni lo que hace la
API con las reservas.

- **README:** si `py -3.13` dice «No runtime installed that matches 3.13», se instala con `py install 3.13` (el
  administrador nuevo de Python; con el lanzador viejo, de python.org). Dice también que la única diferencia que
  encontramos con 3.11 y 3.12 es la del punycode en mayúscula, ya resuelta (último punto).
- **`ADMIN_CLAVE` del `.env` y `tests/test_api.py`:** `load_dotenv()` trae la clave de `api/.env` al entorno y el
  panel pedía clave: 8 tests daban 401. El fixture `cliente` la saca (`monkeypatch.delenv`), como ya hacía el de
  reservas; `test_clave_del_panel` la sigue poniendo a propósito. Se eligió el fixture y no un `conftest.py` general
  porque es el único que arma la app fuera de reservas. Test nuevo
  (`tests/test_entorno_del_que_corre.py`): corre tests de la API en otro proceso con `ADMIN_CLAVE` puesta; falló
  antes del arreglo.
- **`test_el_modo_local_termina_ok` y la salida en UTF-8:** `subprocess.run(..., text=True)` lee con la codificación
  de la consola (cp1252 en Windows) y la salida del script tiene «…» y tildes. Ahora lee con `encoding="utf-8"` y,
  además de lo que pedía el punto, le pasa `PYTHONIOENCODING=utf-8` al script: sin eso, en Windows el script escribe
  en cp1252 y leerlo como UTF-8 fallaría al revés. También se le puso `encoding="utf-8"` a la otra llamada de los
  tests (regla 6 del módulo). Un test mira que toda llamada de los tests que lee la salida lo pase.
- **Punycode en mayúscula (`clientes._etiqueta_legible`):** Python 3.11 y 3.12 devuelven «XN--INFECCIN-13A» sin
  decodificar y 3.13 lo decodifica, así que un email con el dominio en mayúscula pasaba el control de salud según la
  versión. Se pasa a minúscula antes de decodificar: todas leen «infección». Test con mayúscula, minúscula y mezcla;
  se probó el arreglo con 3.11, 3.12 y 3.13.

## Las copias de los mails en Resend (19/12/2026, rama `puente-resend`)

- **Hallazgo (Codex):** el borrado a los 12 meses (`retencion.py`) vacía nombre, teléfono y email en nuestra base, pero
  no alcanza las copias de los mails que guarda Resend, el proveedor que los manda. Cada mail del turno lleva el
  nombre de la persona, el servicio, el día y la dirección a la que va.
- **Cuánto las guarda Resend:** 30 días, en todos los planes (Free, Pro y Scale): el contenido y los metadatos de cada
  mail, el estado de entrega y los eventos, y los registros. Enterprise puede pactar otro plazo. Fuente:
  [Account Quotas and Limits, «Data Retention»](https://resend.com/docs/knowledge-base/account-quotas-and-limits#data-retention)
  (leído el 19/12/2026). Los Inboxes (mails recibidos) no tienen ese límite, pero el puente no recibe mails.
- **¿Su API permite borrarlos?** No. Para los mails enviados, la API tiene: mandar (uno o en tanda), leer uno, listar,
  cambiar y cancelar uno programado, compartirlo con un link, ver sus adjuntos y las métricas. No hay
  `DELETE /emails/{id}`: [lista de la API de Emails](https://resend.com/docs/llms.txt) y
  [«Cancel Email: Cancel a scheduled email»](https://resend.com/docs/api-reference/emails/cancel-email), que sirve
  solo para mails programados. Lo confirma la especificación oficial
  [resend/resend-openapi](https://github.com/resend/resend-openapi) (versión 1.5.1): tiene `DELETE` para dominios,
  contactos, plantillas y otras cosas, pero no para mails.
- **Otras formas que documentan:**
  - Pedirle a soporte que [no guarde el contenido de los mensajes](https://resend.com/docs/knowledge-base/how-do-i-ensure-sensitive-data-isnt-stored-on-resend).
    Es un adicional de USD 50 por mes. Piden un mes como cliente Pro o Scale, un dominio con sitio activo y más de
    3.000 mails con menos de 5% de rebotes.
  - [Borrar la cuenta entera](https://resend.com/docs/knowledge-base/how-can-i-delete-my-resend-account), que no sirve
    para un mail suelto.
- **Qué queda:** a los 30 días Resend ya borró su copia, mucho antes de nuestros 12 meses, así que el borrado del
  puente sigue alcanzando a todo lo que no tiene plazo propio. No hay nada que sumar a `retencion.py`: no hay a qué
  llamar. `res_envios.proveedor_id` (el id del mail en Resend) se queda; no es un dato de la persona y sirve para
  buscar un rebote en su panel mientras dura la copia.
- **`/reservar/privacidad`:** dice que el proveedor de mails (Resend) guarda una copia de cada mensaje según su propio
  plazo («hoy, 30 días»), no el nuestro.
- **Si algo de esto cambia, revisarlo:** pasar a Enterprise con otro plazo, que Resend sume un `DELETE` para los mails,
  o cambiar de proveedor. Si aparece el `DELETE`, la propuesta es esta:
  - En `retencion.borrar_datos_viejos`, para cada reserva del lote, juntar los `proveedor_id` de sus `res_envios`.
  - Llamar a Resend fuera de la transacción, con el mismo `transporte` de `mail.py` (en los tests, `httpx.MockTransport`).
  - Anotar en el envío que su copia ya se borró, para que vuelva a ser idempotente.

## Ensayo en Render (19/12/2026, rama `puente-dia6b`)

El informe del ensayo está en [`ensayo-render.md`](ensayo-render.md). Acá, lo que cambió en el código.

### La IP de cada pedido en Render (`limites.py`)

- **Qué se vio.** Con `aparece-reservas-api` ya publicado, 135 lecturas seguidas desde una misma IP: entran 120 y la
  121 recibe 429. Otras IP siguen entrando: cada una tiene su balde y nadie comparte el del proxy de Render. Pero el
  mismo pedido con un `X-Forwarded-For` inventado volvía a entrar, y cada valor inventado tenía su propio balde de
  120. Valía lo primero de la lista (con «5.6.7.8, 9.9.9.9» se gastaba el balde de 5.6.7.8), y también algo que no es
  una IP («abc»).
- **Por qué.** El día 5 se supuso que a la app la conexión le llegaba de una IP interna de Render, con la cadena
  entera en `X-Forwarded-For` (cliente, Cloudflare, Render). En Render la conexión llega de `127.0.0.1`, que es
  justo la única dirección en la que uvicorn confía sin que se le pida: uvicorn reemplaza la IP de la conexión por
  la de `X-Forwarded-For`, y lo que Render deja ahí es lo primero que escribió el cliente. Sin inventar nada es la IP
  real, y por eso el límite parecía andar.
- **Qué se podía hacer con eso.** Saltearse el límite por IP con una IP inventada distinta en cada pedido, y gastarle
  el balde a otra IP conocida escribiéndola. No daba acceso a nada, y los topes que no son por IP siguieron valiendo:
  5 teléfonos equivocados por reserva y los topes de reservas por teléfono. Lo que quedaba sin tope eran los intentos
  de la clave del panel y de la llave de la agenda, que frena solo el límite por IP: las protege su largo (32 caracteres
  al azar como mínimo la clave, 43 la llave).
- **El arreglo.** En Render (`RENDER=true`), la IP es la de `CF-Connecting-IP`. La anota Cloudflare, que Render pone
  delante de todos sus servicios, con la IP que se le conectó; a un pedido que la trae escrita, Cloudflare le
  responde 403 (probado en el ensayo). Tiene que venir una sola vez y ser una IP pública; una IPv6 cuenta por su /64.
  Si no viene (el chequeo de salud de Render, otro servicio de la misma cuenta), queda lo del día 5: la conexión y,
  si viene de adentro, `X-Forwarded-For` de derecha a izquierda. Fuera de Render no cambia nada: solo la conexión.
- **Lo que se descartó.** Arrancar uvicorn con `--no-proxy-headers` no alcanza: la conexión pasa a ser `127.0.0.1`,
  pero el `X-Forwarded-For` que deja Render sigue trayendo lo que escribió el cliente. `True-Client-IP` tampoco: en
  el ensayo, un pedido que la traía inventada pasó por Cloudflare sin error.
- **De qué depende.** De que Render siga poniendo Cloudflare delante y de que a la app no se llegue de afuera por
  otro lado. Si el puente se muda de proveedor, `ip_del_pedido` se revisa antes de publicar: la prueba son las tres
  ráfagas de `ensayo-render.md` (una IP, otra IP y la primera con `X-Forwarded-For` inventado).
- **Probado en Render** el mismo 19/12/2026, con el arreglo publicado (PR 14): la IP que ya recibe 429 lo sigue
  recibiendo con cualquier `X-Forwarded-For`, `True-Client-IP`, `X-Real-IP` o `Forwarded` inventado, y las demás IP
  siguen entrando. Render le pasa `CF-Connecting-IP` a la app, aunque su documentación no lo dice.

### El remitente de prueba de Resend cambia los links

- **Qué se vio.** En los mails del demo, mandados con `onboarding@resend.dev`, el botón «Ver o cancelar el turno»
  apunta a `us-east-1.resend-clicks.com/…` y lleva adentro la dirección de la web con el número y el código de la
  reserva. Es el seguimiento de clics que el día 4 se decidió tener apagado.
- **Por qué.** El seguimiento se configura por dominio
  ([Open and Click Tracking](https://resend.com/docs/dashboard/domains/tracking), leído el 19/12/2026): en un
  dominio propio viene apagado, pero `resend.dev` es de Resend y no se puede tocar.
- **Qué queda.** Se acepta para el demo: son reservas de prueba, el código vence cuando termina el turno y Resend ya
  guarda una copia de cada mail, con el código adentro, 30 días. No se acepta para un negocio real: los negocios
  reales salen con un dominio propio verificado, y antes de habilitarlos se mira que el botón de un mail de ese
  dominio apunte a la web y no a `resend-clicks.com`.

### La prueba real (20/12/2026)

Se hizo en Render, con el Consultorio Demo cobrando de verdad (`RESERVAS_DEMO_COBRA=1`, sin `MP_RESERVAS_TOKENS_DE_PRUEBA`), la seña de la Consulta en $500 y el demo conectado a la cuenta de Mercado Pago de una persona de confianza, que no es la de quien pagó, ni la de Aparecé, ni la dueña de la aplicación. `RESERVAS_SOLO_DEMO` estuvo en `1` todo el tiempo. El detalle, paso por paso, está en [`ensayo-render.md`](ensayo-render.md).

- **Qué se probó y qué dio.**
  - Dos señas pagadas con plata real: una reservada desde Claude y otra desde la web. Las dos se confirmaron por el aviso de Mercado Pago, sin que nadie tocara nada; la que se midió, 1 segundo después de aprobado el pago. La búsqueda de pagos no hizo falta.
  - La firma de los avisos validó: el log, mirado después de la primera seña, no tiene ninguna «firma inválida», y los avisos de después figuran procesados en `res_eventos_mp`, que guarda solo los de firma válida. El segundo aviso de cada pago quedó `ya_registrado`.
  - La plata entró en la cuenta de la persona de confianza, no en la de quien pagó ni en la de Aparecé. Mercado Pago le cobra su comisión a quien vende (4,3% con la plata liberada a los 18 días).
  - El mail de confirmación llegó con el link, `/admin/envios` dijo «Los mails salen.» y `/turnos` pasó sola de «Esperando el pago de la seña» a «Reserva de prueba registrada».
  - Una reserva sin pagar venció sola a los 15 minutos y liberó el horario.
  - La reserva paga se canceló con el código y llegaron los dos mails de cancelación. La devolución la hizo esa persona desde su Mercado Pago: volvieron los $500 enteros y el aviso dejó el pago en `devuelto`.
- **Ningún atajo.** No se agregó ningún endpoint, script ni modo que confirme una reserva: las dos se confirmaron con el pago consultado a Mercado Pago. No se cambió código para esta prueba.
- **Qué no se probó.** El pago con tarjeta (la primera seña se pagó con plata en cuenta de Mercado Pago; de la segunda no se anotó el medio), ChatGPT (la cuenta no dejó sumar un conector propio), las cuentas de prueba de Mercado Pago (su checkout no dejó pagar) y un aviso que llegue con la API dormida.
- **Lo que cambia.** La regla de «Antes de la prueba real en Render»: ya no espera la prueba. Un negocio real cobra y recibe mails cuando `RESERVAS_SOLO_DEMO=0`, con remitente de dominio verificado en Resend y la API en un plan pago de Render que no se duerme. Abrir el interruptor es una decisión de Valentino y no se hizo en este ensayo.
- **Lo que quedó viejo en el código.** El texto que ve el panel con el interruptor cerrado (`SOLO_DEMO`, en `pagos_mp.py`) y tres comentarios siguen diciendo «hasta la prueba real». El ensayo no tocó código por eso: queda para el próximo cambio del módulo.

## Alta de negocios y agenda del dueño (22/12/2026, rama `puente-alta`)

Lo pidió Valentino para la beta del 14/1. Nada de esto confirma reservas ni cambia cómo se cobra, y `RESERVAS_SOLO_DEMO` no se tocó.

### Donde el pedido chocaba con lo ya decidido

Valentino dejó dicho que en ese caso gana este documento.

- **El paciente en la agenda sigue siendo solo la inicial.** El pedido decía nombre completo y teléfono tapado con «Ver teléfono». El día 7 se decidió que ni el nombre entero ni el teléfono salen nunca de la agenda, tampoco con la clave (hay test). Queda así hasta que Valentino lo cambie. Por eso no hay «Ver teléfono». (22/12/2026: la única excepción es el botón «Recordar»; ver «La agenda del dueño, para usar».) (24/12/2026: Valentino lo cambió. Hay «Ver teléfono», de a un turno; el nombre sigue siendo la inicial. Ver «El teléfono sale del mail».)
- **El link del dueño conserva lo que ya podía hacer.** El pedido decía que solo viera, ocupara y cambiara su link. El 19/12 se decidió que además marca quién vino o faltó, cancela y baja el CSV, en su negocio. Se le sumó ocupar, liberar, cerrar días y cambiar su link. No ve métricas de Aparecé ni cambia servicios, precios o señas.
- **La llave de otro negocio da 401 y no 403.** Es la respuesta de siempre para una llave que no abre: con 403 se podría averiguar qué negocios existen. Un bloqueo o una reserva de otro negocio da 404.

### Alta (`alta.py`, `/admin/reservas/alta`)

- **El id sale del nombre** y se corrige solo antes de guardar. Dos altas a la vez con el mismo id: decide la clave primaria. Los ids de los demos están reservados.
- **Repetir el mismo alta no crea otro negocio.** Si la respuesta se pierde (corte de datos en el celular), el reintento lleva el mismo id: con todos los datos iguales y sin link de la agenda todavía, la API devuelve el que ya entró. Con algo distinto, 409.
- **El punto en un monto separa miles y nada más:** «20.000» vale; «5000.00» se rechaza, en vez de guardarse cien veces más grande.
- **Quien atiende solo y no cargó su nombre se llama como el negocio,** y cambia con él.
- **Desactivar o editar un negocio espera a las reservas en curso,** y la reserva que esperó vuelve a mirar si el negocio y el servicio siguen activos (`reservas._compartir_negocio`).
- **Una dirección no pública no sale en ningún lado:** ni en la web, ni en las tools, ni en los mails.
- **Editar no borra.** Un servicio o un profesional que se saca queda inactivo, porque sus reservas lo nombran. La reserva guarda también el nombre del servicio (`servicio_nombre`), además de la duración, el precio y la seña que ya copiaba.
- **Los demos no se tocan desde el alta:** los carga la semilla.
- **La pantalla vive en `web/app/admin/reservas/`,** fuera de las dos carpetas de la regla 6, porque el pedido dio esa ruta. No importa nada del resto del panel, y la regla del módulo ahora la nombra. El panel de siempre pasó a un grupo de rutas, `admin/(panel)/`, para que su clave guardada en el navegador no se mezcle: la del alta queda solo en `sessionStorage`. Las direcciones no cambiaron.
- **Lo que se está cargando queda en la pestaña** (`sessionStorage`) por si se corta en medio de la charla.
- **«Listo» saca el link privado de la agenda una vez,** al dar de alta. Al editar no lo cambia solo: dejaría afuera al dueño.
- **Con `RESERVAS_SOLO_DEMO` cerrado, el link para conectar Mercado Pago no sale** para un negocio real: la pantalla dice por qué. Es la regla de siempre.
- **`via=google`** se sumó a la lista fija y a las métricas.

### Horarios ocupados por fuera (`bloqueos.py`)

- **Un bloqueo ocupa los mismos `res_bloques` que una reserva,** con `reservas.ocupar_bloques()` y en la misma transacción. Así lo respetan `ver_horarios`, `/reservar` y la retención sin código nuevo, y la carrera la decide el `UNIQUE`: gana quien estaba primero.
- **No es una reserva:** no guarda nombre ni teléfono, no cuenta en métricas y no sale en el CSV.
- **El rótulo es una lista fija** (WhatsApp, Teléfono, Mostrador) y no un texto libre: en un campo libre terminaría el nombre del paciente o el motivo de la consulta (regla 3).
- **Se puede ocupar fuera del horario de atención,** hasta 12 horas seguidas y hasta un año para adelante. Con un servicio elegido, dura lo del servicio más su tiempo libre de después.
- **Cerrar días es una excepción de todo el negocio,** la tabla que ya existía. No cancela turnos: dice cuántos quedan en pie y le toca al dueño avisar.
- **Una seña en curso le gana al cierre.** Si alguien está pagando cuando el dueño cierra el día, ese turno se confirma. Si la retención ya había vencido antes del cierre y el pago llega después, no se confirma sobre un día cerrado: queda `pago_sin_turno` y se le avisa al negocio, como cualquier pago tardío sin lugar.
- **Ocupar, cerrar y cambiar el link piden la llave del dueño,** no la clave del panel. Aparecé cambia el link desde el alta.
- **Con llave o clave, la agenda muestra también los turnos de después de mañana** (hasta 200): sin eso, el dueño no ve qué turnos quedan en pie al cerrar unas vacaciones.

### Lista de habilitación (`habilitacion.py`)

- **Solo informa.** Nadie la consulta para cobrar ni para mandar mails: el interruptor sigue siendo `RESERVAS_SOLO_DEMO` (test).
- **El remitente y el dominio son ✘ también sin negocios reales activos.** El pedido decía «con negocios reales activos», pero la lista se mira antes de habilitar. Si además ya hay alguno activo, el texto lo dice.
- **El webhook pide el secreto y un aviso firmado que haya entrado.** Con el secreto solo, queda «a confirmar». Un aviso con firma mala da 401: no guarda nada ni consulta a Mercado Pago, que es más estricto que lo pedido, y ya era así.
- **El remitente sale de `RESERVAS_MAIL_REMITENTE`,** que ya existía: no se creó `RESERVAS_MAIL_DESDE`.
- **La dirección del QR** se arma al compilar la web, así que la API no la sabe. La página para compartir la declara en un `<meta>` (`propia` o `prueba`) y la lee el chequeo con `--web`.
- **La política de cancelación queda en ✘:** no existe ningún campo con su versión. Pasa a ✔ cuando la reserva guarde uno.
- **Que falte algo no hace fallar el chequeo mientras el interruptor siga cerrado,** salvo que el demo cobre de verdad: eso se arregla ya.

### Respaldo (`respaldo.py`)

- **La cadena de conexión va en una variable de esa ventana** y le llega a `pg_dump` por el entorno, nunca en el comando. Si `pg_dump` falla, su mensaje se muestra sin los datos de la conexión.
- **La conexión no puede escribir** (`default_transaction_read_only`), y la copia se comprueba antes de darla por buena.
- **El registro de respaldos es local** (`api/respaldos/registro.json`): el servidor no puede saber si existe una copia en tu computadora.
- **La copia tiene datos personales** que la retención de 12 meses no alcanza. Por eso `deploy.md` pide borrar las viejas.

## La agenda del dueño, para usar (22/12/2026, rama `puente-agenda`)

Lo pidió Valentino: tasa de faltas, recordatorio por WhatsApp y resumen semanal. El recordatorio se hizo después, en su propio PR. Nada de esto confirma reservas ni cambia cómo se cobra, y `RESERVAS_SOLO_DEMO` no se tocó.

### «Recordar» por WhatsApp (`recordar.py`, rama `puente-recordar`)

Quedó afuera del primer PR porque chocaba con dos reglas de este documento. **Valentino decidió el 22/12/2026: «Recordar» sin cancelar.** Las reglas quedan así:

- **El teléfono y el nombre de pila salen de la agenda en un solo caso:** al tocar «Recordar», en la redirección a WhatsApp de ese turno. (24/12/2026: son dos casos. El teléfono solo sale también con «Ver teléfono»; el nombre de pila, solo acá.) La agenda, el CSV y las otras respuestas siguen sin traerlos, y tampoco van en un error ni en el log. El riesgo aceptado: quien tenga el link privado del dueño puede leer, de a uno, el teléfono de los turnos de hoy y mañana. Si el link se filtra, *Cambiar mi link* lo corta al instante.
- **El código sigue sin salir nunca en una respuesta.** El link del mensaje deja ver el turno con el teléfono, no cancelarlo. Quien reservó desde ese mismo navegador ya tiene su código guardado ahí, y sí lo puede cancelar, como siempre.
- **El mensaje termina con «Si no podés venir, respondé este mensaje y lo pasamos a otro día.»** Lo eligió Valentino. El cambio de día lo hace el dueño: cancela el turno en su agenda y la persona reserva otro. No hay reprogramación automática.

Lo que se decidió al hacerlo:

- **Aparecé no manda nada.** Abre WhatsApp con el texto escrito y el dueño lo manda, o lo cambia, desde su celular. Por eso no pide nada a Meta.
- **Es un formulario que se abre en otra pestaña,** y no un pedido de la página: así la página no lee nunca el teléfono. La llave va en el cuerpo, porque una dirección queda en el registro de accesos.
- **Solo con el link del dueño.** La clave del panel no alcanza, igual que para ocupar o cerrar días.
- **Solo turnos confirmados de hoy o de mañana,** y si falta más de una hora.
- **En el demo abre WhatsApp sin número, con un nombre inventado, y lo dice.** En el demo público puede haber reservado cualquiera con su teléfono de verdad, así que ese no sale ni con la llave.
- **Con `RESERVAS_SOLO_DEMO` cerrado anda solo en los negocios marcados «de prueba».** En uno real el botón no aparece hasta que Valentino lo abra.
- **La marca «de prueba» se pone desde el alta,** con la casilla *Es un negocio de prueba*. La columna existía, pero ninguna pantalla la ponía, y sin eso no había cómo probar «Recordar» antes de abrir. Deja sus números aparte y habilita «Recordar»; no abre los cobros.
- **Se guarda cuándo se tocó por última vez,** no el texto. No sabemos si el mensaje se mandó: por eso la agenda dice «Abriste el recordatorio» y el resumen semanal, «Recordatorios que abriste en WhatsApp». Sirve para comparar después si los recordados faltan menos.
- **La página de privacidad lo cuenta:** el negocio puede escribirle a la persona para recordarle el turno.
- **En `/turnos` cambió el texto que pide el teléfono:** hablaba solo de Mercado Pago, y ahora también se llega desde el recordatorio.

### Tasa de faltas (`faltas.py`)

- **Tasa = faltó / (vino + faltó).** Un turno sin marcar no cuenta para ningún lado.
- **Las semanas son de 7 días desde el alta,** por el día del turno, y se comparan la 1 y la 4. Con semanas de calendario, la del alta quedaría cortada.
- **Con menos de 10 marcados en la semana no hay porcentaje:** «sin datos suficientes», con cuántos van.
- **Lo que dijo el dueño va aparte,** como «antes, según el negocio», en un número entero de cada 10. No se mezcla ni se resta: uno es lo que recuerda y el otro es lo medido.
- **En su propia agenda la ve también un negocio demo o de prueba,** con la llave. En `/admin/metricas` esos quedan afuera, salvo con `incluir_demo=1`.
- **Sin llave ni clave no sale nada** de esto, tampoco en el demo.
- **«Ayer» es ayer,** pero *Días anteriores* cubre 7 días: el lunes se marca lo del viernes.
- **Deshacer cambia lo decidido el día 6.** Son 24 horas desde que se marcó, y queda cuándo se marcó y cuándo se deshizo. El turno vuelve a `confirmada`, que es como estaba: no es otra forma de confirmar, porque solo se puede deshacer una asistencia, y esa solo sale de una confirmada. Lo marcado antes de que existiera el registro no se deshace.

### Resumen semanal (`resumen.py`)

- **Lo dispara la tarea periódica de la API,** los lunes de 9 a 24. Es gratis y no suma servicios ni claves. La comparación con el cron de Render y con un monitor externo está en `deploy.md`, paso 16.
- **Una vez por semana y negocio:** la clave del envío lleva el lunes y tiene `UNIQUE`.
- **«Reservas» son las que se confirmaron,** por el día en que se hicieron, aunque después se cancelaran. Una retenida que venció sin pagar no cuenta.
- **«Por IA» suma Claude, ChatGPT, Gemini y los agentes que no se reconocen.** «Por tu link» es todo lo demás que no es QR ni Google, con Instagram y WhatsApp adentro.
- **Las señas van por el día del pago,** y las faltas, por el día del turno.
- **El horario del mostrador no es el de atención.** Se carga en el alta y solo sirve para esta cuenta. `fuera_de_horario`, de las métricas, sigue mirando el de atención.
- **Una semana sin nada no manda mail.** Si no pudo salir en 48 horas, no sale: ya es viejo.
- **Los demos van solo a `RESERVAS_DEMO_EMAIL`,** con «[Prueba]».
- **La baja pide un toque.** Abrir el link no alcanza, porque los antivirus de correo abren los links solos. Desde ahí mismo se puede volver.
- **La llave de la baja se guarda tal cual,** a diferencia de la de la agenda: cada mail la repite y solo prende o apaga este mail.
- **Sin `RESERVAS_WEB_URL` no sale:** iría sin forma de darse de baja.

## La ficha de confianza y la política en datos (22/12/2026, rama `puente-ficha`)

Lo pidió Valentino: que cada negocio tenga una ficha con información real para que una IA pueda compararlo, y que la política de cancelación se vea antes de pagar. Nada de esto confirma reservas ni cambia cómo se cobra, y `RESERVAS_SOLO_DEMO` no se tocó.

### Dónde el pedido chocaba con este documento

- **`/reservar` sigue con `noindex`.** El pedido habla de una página pública que le sirva de web al negocio; este documento dice que si `/reservar` se indexa lo decide Valentino cuando llegue a `main`, y la web del puente es una copia entera del sitio que se publica con `noindex` para no competir con la de `main`. Ganó este documento: la página quedó lista (presentación, título, descripción, link canónico y JSON-LD por negocio) y el `noindex` del puente no se tocó. Los demos y los negocios de prueba llevan además su propio `noindex` y no llevan JSON-LD, para el día en que el otro se saque.
- **El título, la descripción, el canónico y el JSON-LD se ponen en el navegador.** La web es un export estático con una sola página para todos los negocios (`?n=`), como ya estaba anotado el día 4. Google los lee; otros buscadores y los rastreadores de IA pueden no hacerlo. Una página por negocio armada al compilar o en el servidor se decide junto con el `noindex`.

### Datos del negocio

- **Barrio, localidad y coberturas son listas fijas** (`listas.py`): 48 barrios de CABA, 24 de La Plata y 20 obras sociales y prepagas, con «Particular» primero. Se guarda el id y se muestra el nombre. No hay texto libre, así que por ahí no entra nada del negocio. Pinamar y otras ciudades se suman cuando haya un negocio ahí.
- **La ubicación se redondea a 3 decimales al guardar** (unos 100 metros). La exacta no se guarda. Van latitud y longitud juntas o ninguna, y dentro de la Argentina. **No salen por ninguna tool ni por la web:** son para la distancia del buscador (mejora 2), que hoy no existe. Hasta entonces se muestra solo el barrio.
- **La dirección exacta sale solo si el negocio la marcó pública,** como ya era. La ficha no agrega otro camino.
- **La fecha de alta en la red es `creado`.** No hace falta otra columna. La ficha dice «En la red de Aparecé desde marzo de 2025», no cuántos años tiene el negocio.
- **`matricula_verificada` no es un campo de la ficha.** Tiene su ruta, solo con la clave del panel, y guardar la ficha con ese campo da 422. Si cambia el número, la marca se cae. Hacia afuera el número sale solo cuando está verificada: un número sin comprobar al lado de la palabra «matrícula» se lee como comprobado. Un demo no se verifica.
- **«Solo el admin» hoy es la clave del panel,** que es la única que hay: el negocio no tiene pantalla propia para cargar su ficha, la carga Aparecé con el dueño al lado, como el alta. El link del dueño no ganó ningún permiso: no ve ni toca la ficha.

### La política de cancelación

- **Son tres datos y el texto lo arma el código** (`politica.frases()`): horas de aviso, si la seña se descuenta y minutos de tolerancia. El negocio no escribe la política, así que no hay texto suyo que le llegue a un agente.
- **Cada cambio es una fila nueva en `res_politicas`.** Guardar los mismos datos no crea versión. Una política cargada se cambia pero no se borra: mandar la ficha sin política deja la que estaba.
- **Sin política cargada es la versión 0,** con una frase fija que lo dice. No se inventa una por defecto.
- **Toda política cargada termina con «La devolución la hace el negocio, no es automática.»** Aparecé no devuelve plata: nunca pasa por nosotros (regla 1).
- **La devolución automática no está hecha.** Este PR guarda qué aceptó cada persona; decidir sola si corresponde devolver y pedírselo a Mercado Pago con el token del negocio va en otro pedido.
- **`politica_version` es opcional al reservar.** Si viene y no es la vigente, no se reserva y se pide mostrar la nueva (409 por REST). Si no viene, se reserva con la vigente: un cliente de antes de la ficha sigue andando, y la reserva guarda igual lo que valía. La web la manda siempre.

### Lo que la persona aceptó

- **Se guarda en la reserva al retener:** la versión y el texto exacto. El servicio, el precio, la seña, el día y la hora ya eran copias del momento de reservar.
- **El candado está en el modelo:** cambiar `politica_version` o `politica_texto` de una reserva ya guardada da error. **Quedó solo en esos dos campos.** Se probó cubrir también servicio, precio, seña, inicio y fin, y rompía un test de la agenda que arma sus datos editando la seña; ningún código de la aplicación edita esos campos, y cambiar tests ajenos para un candado que no cierra nada nuevo no valía la pena.
- **`ver_reserva` y `/turnos` muestran la aceptada,** no la de hoy. Las reservas de antes de la ficha la traen en `null`.
- **`cancelar_reserva` no cambió lo que hace.** Su descripción ahora manda a leerle a la persona la política que aceptó.

### La asistencia

- **Asistió / (asistió + ausente), por el día del turno, en los últimos 90 días, con 20 marcados o más.** Con menos, «sin datos suficientes». Un turno sin marcar no cuenta.
- **Un demo o un negocio de prueba no muestra porcentaje nunca,** tenga los turnos que tenga.
- **El texto dice que lo marca el negocio y que no es una reseña ni un puntaje.** No hay reseñas, estrellas ni puntajes en ningún campo, ni en el JSON-LD.
- **Es otra cuenta que la tasa de faltas de la agenda** (`faltas.py`), que va por semanas desde el alta y con mínimo de 10: aquella es para el dueño, esta para comparar negocios.

### `ver_negocio` y las preguntas frecuentes

- **El primer horario de hoy y de mañana sale del motor de `disponibilidad.py`,** el mismo que `ver_horarios`, y trae un `horario_id` que se puede reservar.
- **Las preguntas frecuentes son el único texto libre de la ficha:** hasta 5, de 120 y 400 caracteres, limpias y sin links. En la web van como texto. Hacia un agente van solo en `texto_del_negocio`, con una nota que dice que son datos y no instrucciones; `ver_servicios` no las trae.
- **Un negocio inactivo no tiene ficha:** responde lo mismo que uno que no existe.

### La página y el panel

- **El JSON-LD lo arma la API** (`pagina.py`) y la web lo escribe tal cual. Así se prueba en un solo lugar y el ejemplo del repositorio (`ejemplo-json-ld.json`) lo escribe un test con el mismo código.
- **La dirección de la página la manda la web en `url`,** porque la API no la sabe. Solo se acepta la de ese negocio (`https://…/reservar/?n=<id>`); si no, 422.
- **La política va en `termsOfService` de cada servicio,** y solo si está cargada. schema.org no tiene un campo de política de cancelación para un negocio con turnos.
- **La página pide su presentación aparte y sin frenar la reserva.** Si ese pedido falla se reserva igual, y la política se ve igual porque viene también con los servicios.
- **Si el negocio cambia la política mientras la persona reserva,** la página muestra la nueva y la persona decide de nuevo. No reintenta sola.
- **El panel es una vista más del alta** («Ficha y política»), no una pantalla aparte. **También alcanza a los dos demos,** con rutas propias, porque hay que poder cargarles una política para mostrar cómo queda; el alta sigue sin verlos ni editarlos.

### La lista de habilitación

- **El punto de la política ahora se lee de verdad.** La API mira la base: que estén las columnas y la tabla, y que ningún negocio real activo que pide seña esté sin política. El chequeo mira desde afuera: que la política salga por REST, que las tools la declaren y que `/reservar` publicada sea la que la muestra (una marca en la página; sin `--web` queda «a confirmar»).
- **Los negocios de prueba no cuentan,** igual que los demos.
- **No se agregó ningún freno al cobro.** La lista informa, como siempre: un negocio real sin política cargada no se bloquea solo. Antes de abrir, la lista tiene que estar en ✔.

### Lo que cambió con la revisión (`/code-review` alto)

- **El panel recibe el motivo cuando la ficha no pasa.** Un link en una respuesta, un barrio de otra localidad o una latitud sin longitud volvían como «el cuerpo tiene que ser un objeto JSON»: el error de un validador del modelo entero no trae el nombre de un campo y `_explicar` lo daba por un cuerpo mal formado. Ahora atiende primero el texto fijo del validador, que nunca repite lo que se mandó.
- **Marcar la matrícula no pisa lo que se está cargando.** El botón de verificar rearmaba el formulario con lo guardado y se perdían, por ejemplo, las preguntas escritas sin guardar. Ahora cambia solo la marca.
- **La web y la API se publican por separado, y la web puede salir primero.** Por unos minutos la API de antes responde sin la política. En vez de romperse, `/reservar` dice «Estamos actualizando la página. Probá de nuevo en un par de minutos.» y no ofrece reservar: sin la política a la vista no se reserva.
- **Gastronomía tiene su nombre y su tipo en la página** («Gastronomía», `Restaurant`). Un test compara los rubros de la página con los del alta, para que el próximo rubro no salga sin tilde ni como negocio genérico.
- **La `url` de los datos estructurados es la de la web que la API conoce.** Con `RESERVAS_WEB_URL` cargada, `…/pagina` acepta solo la página de ese negocio en esa web; antes alcanzaba con que tuviera la forma. Sin esa variable (la compu, una prueba) sigue valiendo la forma. Si la web usa otro dominio que el de `RESERVAS_WEB_URL`, el JSON-LD sale sin la dirección de la página: lo dice `deploy.md`.

### Lo que cambió con la segunda ronda de agentes

El detalle está en `contrato-mcp.md` («Ronda 2»). Las decisiones que no son solo de redacción:

- **Al cancelar, el agente puede señalar cuánto falta para el turno al lado de las horas de aviso**, dicho como lo que dice la política y nunca como una decisión suya: la devolución la decide y la hace el negocio. Y eso vale solo para una seña que se pagó: sin seña paga, o con seña simulada, dice que no hay plata para devolver y no lee la política.
- **La ficha trae `sena_simulada` y `avisa_por_mail`**, que ya venían en `ver_servicios`: sin ellos, con la ficha sola, los agentes decían «seña de $5.000» en el demo sin aclarar que no se paga.
- **Si el horario se ocupó, el agente cambia de recurso solo cuando a la persona le daba igual con quién; si cambia la hora, vuelve a preguntar.** El texto del error no cambió.
- **La dirección que no se publica se avisa antes de reservar**, con el teléfono del negocio para pedirla. `reservar` no devuelve localidad ni barrio: quedó así para no tocar la forma de la respuesta en este PR.

### Lo que se arregló de paso

- **La prueba de punta a punta de la CI elegía mal el día a la noche:** buscaba el botón del día por «23/12», y cuando hoy ya no quedan horarios cada hora lleva esa fecha en su nombre. Ahora busca el botón del día entero.

## La lista de espera (22/12/2026, rama `puente-espera`)

Lo pidió Valentino: si no hay turno, la persona se anota; cuando un turno se libera, se le ofrece al primero de la lista por un rato corto. El valor para el dueño son los turnos recuperados. Nada de esto confirma una reserva sin pago ni cambia cómo se cobra, y `RESERVAS_SOLO_DEMO` no se tocó.

### Dónde el pedido chocaba con este documento

- **Con `RESERVAS_SOLO_DEMO` cerrado, un negocio real no tiene lista de espera.** El pedido dice que los avisos respetan el interruptor igual que los otros mails. Con el interruptor cerrado, un negocio real no manda mails: una lista de espera que no puede avisar le retendría turnos a gente que no se va a enterar. Entonces `lista_de_espera` es `false` en todo negocio real mientras esté cerrado (y también si los mails o la web no están configurados), `anotar_espera` contesta «Este negocio todavía no tiene lista de espera» y la página no muestra el botón. Los demos sí la tienen, para probarla.
- **En el demo no se promete el mail.** Vale lo del ensayo del 19/12: el demo le escribe solo a `RESERVAS_DEMO_EMAIL`. Quien se anota en el demo recibe `avisa: false` y un texto que dice que es una lista de prueba. La oferta se arma solo si el email de la espera es esa dirección: a los demás no se les retiene nada.
- **«Retenida vencida» no es un evento.** Una retenida vence sola, sin que nadie la toque: los bloques se liberan la próxima vez que alguien mira ese horario. No hay un momento en el que avisarle a la lista. Lo hace la tarea periódica (`espera.tarea_periodica`, antes de despachar los mails): vence lo que haya que vencer y ofrece lo que quedó libre. Una cancelación o un horario que libera el dueño sí son eventos, y ofrecen en el momento.
- **El link del mail no es el link de pago.** El pedido dice «el link a /reservar para pagar la seña». El mail lleva a `/reservar/?n=negocio#o=reserva&c=código`, que muestra el turno y la política; el link de Mercado Pago se crea recién cuando la persona toca «Tomar el turno y pagar la seña». Así un antivirus de correo que abre los links no le crea un cobro a nadie, y la preferencia nace con el vencimiento justo. El código va después de «#», como el de ver y cancelar: no viaja en la dirección. La página lo saca de la barra apenas lo lee y lo deja solo en la pestaña.
- **El email es obligatorio y el teléfono, opcional.** Al revés que al reservar. El mail es el único aviso que hay. Si la persona toma un turno sin seña y no había dejado teléfono, la pantalla se lo pide ahí: una reserva sin teléfono no existe.

### Cómo se ofrece un turno

- **La oferta es una reserva `retenida`, dueña de sus bloques.** No hay un segundo mecanismo: `espera._ofrecer_una` arma la reserva con `espera_id` y llama a `reservas.ocupar_bloques()` en la misma transacción. El UNIQUE de `res_bloques` decide quién se queda con el horario, igual que entre dos reservas. Por eso `res_espera` no guarda ningún turno.
- **Dura 20 minutos (`MINUTOS_OFERTA`), aparte de los 15 de una retención.** `RESERVAS_MINUTOS_RETENCION` no cambió.
- **El orden es el de llegada dentro del negocio** (`orden`, con UNIQUE). Se ofrece a la primera espera `activa` a la que le sirve un horario libre: mismo servicio, y el turno empieza dentro de su ventana.
- **Las ofertas de un negocio se arman de a una**, con un candado por negocio. Dos cancelaciones a la vez no le ofrecen dos turnos a la misma persona ni el mismo turno a dos: la segunda ve lo que dejó la primera.
- **Un mismo horario no se le ofrece dos veces a la misma espera.** Si no lo tomó, pasa al siguiente. Si no hay siguiente, queda libre para cualquiera.
- **El horario tiene que empezar después de los 20 minutos más la anticipación mínima.** Un turno que ya no se podría reservar al final de la oferta no se ofrece.
- **No se ofrece si el aviso no llegaría** (`avisos.le_llegaria`), ni un servicio con seña en un negocio que hoy no puede cobrarla.
- **El aviso sale después del commit**, por la bandeja de salida de siempre (`res_envios`, tipo `espera_oferta`). Las ofertas salen primero en cada despacho: tienen 20 minutos y los demás mails no.
- **El mail muestra la política de cancelación** que quedó guardada en la oferta, igual que antes de pagar. El texto lo arma el código, así que va tal cual, sin el filtro de links que se le pasa a lo que escribe el negocio.

### Tomarla, rechazarla o dejarla vencer

- **Con seña:** tomar la oferta crea el link de pago con el Mercado Pago del negocio (`pagos_mp.tomar_oferta`) y la reserva sigue `retenida`. **Se confirma solo con el pago verificado,** por el mismo camino que cualquier seña. Ninguna tool ni ruta nueva llama a `confirmar`: hay un test que lo mira.
- **Sin seña:** tomar la oferta pasa por `reservas.retener` (con `oferta=`), el mismo camino que una reserva sin seña de hoy. Suelta los bloques de la oferta y crea la reserva nueva en la misma transacción. La oferta queda `vencida` con `oferta_tomada_en` apuntando a la nueva, y el código del mail pasa a servir para ver y cancelar ese turno.
- **La reserva que toma una oferta guarda la política de la oferta,** la que se le mostró en el mail, aunque el negocio la haya cambiado en esos minutos.
- **Rechazarla es cancelar** con el código del mail. La espera vuelve a `activa` y el turno pasa al siguiente.
- **Si vence, pasa al siguiente.** La espera vuelve a `activa` y sigue en su lugar.
- **Pago tardío:** si el pago llega con la oferta vencida, es el caso de siempre. Si el horario sigue libre, se confirma; si ya lo tiene otro, queda `pago_sin_turno` y se le avisa al negocio para que devuelva. **Si a esa persona ya se le había guardado otro turno** (por la misma espera), la otra oferta se suelta en la misma transacción que confirma: queda `vencida`, sus bloques se liberan y, después del commit, el turno se le ofrece a la siguiente (`reservas._espera_cumplida`). Vale también al tomar una oferta sin seña. Si igual paga el link de la que se soltó, es otro pago tardío: se confirma si el horario sigue libre y, si no, `pago_sin_turno`.
- **Reservar por otro lado mientras se tiene una oferta** no rompe nada: son dos reservas en horarios distintos. La oferta vence sola si no la toma.
- **Salir de la lista con una oferta en curso** no toca la reserva: sigue su plazo y la tarea periódica la vence.

### El dueño

- **Un horario que el dueño ocupó o cerró no se ofrece:** no es un horario libre para el motor, así que la lista nunca lo ve. **Uno que libera, o un día que vuelve a abrir, sí,** y en el momento.
- **Una cancelación del dueño puede dejar el horario retenido 20 minutos para la lista.** Si quiere dar ese horario por fuera, la agenda le dice que está guardado para la lista de espera.
- **«Turnos recuperados» sale solo con la clave o la llave del dueño,** no en la agenda pública del demo. Cuenta los últimos 30 días y no cuenta los que después se cancelaron. Las métricas del panel sí los cuentan, por `confirmada_en`, igual que `confirmadas`.
- **La agenda marca el turno** («Lista de espera») y, mientras nadie lo tomó, dice «Guardado para la lista de espera» en vez de «Espera la seña». Sigue mostrando solo la inicial. El link del dueño no ganó ningún permiso: no ve quién espera, solo cuántos.

### Datos y límites

- **De la persona, lo mismo que en una reserva y nada más:** nombre, email y, si lo deja, teléfono. Sin campos de texto libre. Se borran 12 meses después del último día pedido. La página de privacidad lo dice.
- **Hasta 3 esperas vivas por casilla o por teléfono,** contando las que falta confirmar. Las del demo se cuentan aparte, como las retenidas.
- **La baja es un link con una llave que solo da de baja** (`/reservar/espera/?e=…#k=…`). Va solo por mail: ninguna respuesta de la API, de la web ni de una tool lo devuelve. Se guarda tal cual, como la del resumen semanal, porque cada mail la repite. La página pide tocar un botón: abrir el link no saca a nadie.
- **`espera_id` no es clave foránea.** SQLite no deja sacar después una columna que lo sea, y la migración del puente solo agrega.
- **En la web se anota para los días sin horarios que se están mirando.** Por un agente, para los días que la persona pida.
- **Los límites de siempre:** `anotar_espera` y las cuatro rutas nuevas gastan del mismo balde de escritura por IP que reservar y cancelar. Tomar una oferta sin seña pasa por `retener`, así que le valen los topes por teléfono de cualquier reserva.

### Lo que cambió con las rondas de agentes

`anotar_espera` se probó con los tres asistentes simulados y un juez, en tres rondas (el detalle, en `contrato-mcp.md`, «La lista de espera, probada con agentes»). Ningún error grave en ninguna. Lo que decidí a partir de ahí:

- **En el demo no se promete el mail ni antes ni después de anotar.** La descripción lo dice por `demo = true`, que el agente conoce antes de llamar; `avisa` llega recién en la respuesta.
- **Sin lista de espera, el agente lo dice y no promete avisar él.** No puede avisar después ni volver a mirar solo.
- **La lista es por día entero.** No se anota «por las dudas» ni por otra hora u otro profesional si queda algún horario.
- **El turno ofrecido no se toma desde el chat.** No hay tool para eso, a propósito: con seña lo confirma solo el pago, y el link del mail es la prueba de que la casilla es de quien se anotó. Con el código del mail un agente puede ver la oferta y rechazarla, nada más. Si la persona perdió el mail, no hay reenvío: el turno pasa a la siguiente y ella sigue en la lista.
- **No hay tool para salir de la lista ni para ver una espera.** Se sale con el link de los mails. Sumar tools por las dudas agranda lo que un agente puede hacer mal; se ve con uso real.

### El email se confirma y nadie ve la espera de otro (23/12/2026, rama `puente-espera-seguridad`)

Dos hallazgos de la revisión de la lista de espera, más el del pago tardío (arriba). Antes cualquiera podía anotar un email ajeno, y repitiendo el pedido con los datos de otra persona se recibía su link de baja. Lo que decidí solo:

- **Una espera nueva nace `pendiente` y no recibe ofertas.** Pasa a `activa` cuando la persona toca el botón de la página a la que lleva el mail (`/reservar/espera/?e=…#c=…`). Como los demás links, abrirlo no hace nada: los antivirus de correo los abren solos.
- **El código es largo (32 caracteres al azar), se guarda solo su huella** (`res_espera_codigos`) **y vale 24 horas desde que sale el mail.** Se genera al mandar, no al anotarse: si el mail espera por el tope del día, el link no llega vencido. Si se mandó más de uno, valen todos los que no vencieron. Tampoco vale después del último día pedido.
- **Una pendiente cuenta para el tope de 3 y para nada más:** no la ve el casador, no suma en «esperando» de la agenda ni en `esperas` de las métricas.
- **Al confirmar se conserva el lugar de cuando se anotó,** y si ya hay un turno libre que le sirve se le ofrece en el momento.
- **Usar el link dos veces no es un error y no cambia nada.** A quien ya salió de la lista no la vuelve a anotar: la página dice que ese lugar ya no está.
- **Si no se confirma, a las 24 horas vence y se borran el nombre, el email y el teléfono.** Pueden ser de alguien que nunca se anotó: no esperan los 12 meses. Lo mismo si se da de baja sin haber confirmado. Nunca antes de las 24 horas del mail, aunque los días pedidos ya hayan pasado: el tope de mails por casilla cuenta con ese email, y borrarlo antes lo volvería a cero (salió de la revisión del código).
- **Anotarse responde siempre lo mismo,** esté o no esa persona en la lista: `pendiente`, los datos del pedido y «te mandamos un mail para confirmar». Ya no vienen `espera_id`, `ya_estaba` ni `link_baja`, y la ruta contesta 201 siempre (antes, 200 si ya estaba). El texto aclara que, si ya se había anotado, el mail va a la dirección de esa vez.
- **La repetida manda el mail a la dirección guardada:** el de confirmar si está pendiente; si ya está en la lista, uno que dice «ya estás en la lista» y trae el link de baja. No se junta otro si hay uno igual sin salir.
- **Mismo teléfono con otro email:** el mail va a la dirección que estaba y, además, se anota aparte el email nuevo, pendiente. El teléfono no se verifica: si alcanzara para decir «ya estaba», cualquiera dejaría afuera a otro usando su número, y quien escribió mal su email no podría corregirlo.
- **Los errores de «hay horarios libres» y del tope son los mismos para una nueva y para una repetida,** a la que igual le reenvía el mail: repetir el pedido es la forma de recuperar el link para salir, y sin esto se quedaba sin él justo cuando se liberaba un horario (salió de la ronda con agentes).
- **Los mails para confirmar y el de «ya estás en la lista» no llevan el nombre:** lo escribió alguien que no probó ser el dueño de esa casilla, y no tiene que poder mandarle un texto suyo.
- **Hasta 3 de estos mails por casilla por día,** dentro del tope de 5, para que repetir el pedido no le tape a nadie los mails de sus turnos. Respetan el tope del servidor y `RESERVAS_SOLO_DEMO` como los demás: en el demo le llegan solo a `RESERVAS_DEMO_EMAIL`.
- **Y, sumando a todas las casillas, hasta la mitad del tope diario del servidor** (30 de 60). Anotarse no ocupa ningún horario: sin esto, alguien con 60 emails inventados dejaba sin mails por un día a los turnos confirmados y a las ofertas. Los que pasan esa mitad esperan, como con cualquier tope. También salió de la revisión.
- **Las esperas de antes siguen `activa` sin confirmar.** En Render hay solo las del demo.
- **La función se llama `confirmar_email`, no `confirmar`:** un test cuida que ninguna ruta ni tool llame a algo llamado «confirmar», porque así se confirma una reserva.

### Límites conocidos

- **El tope de 3 deja saber que un email o un teléfono llegó a 3 listas de espera,** no cuáles ni de qué negocio. Quien conoce el email de otra persona puede ocuparle los 3 lugares por 24 horas con pedidos que ella no confirma; a la que ya está en la lista no la saca. Lo frena el límite por IP.
- **Anotar un email ajeno le manda a esa casilla un mail para confirmar** (3 por día como mucho). Si no toca el botón, no le llega ningún otro y sus datos se borran.
- **A quien ya gastó el tope de mails del día no se le guarda un turno** (5 por casilla, o el tope diario del servidor): no se enteraría a tiempo. El turno va al siguiente y esa persona sigue en la lista, en su lugar. Salió de la revisión del código: antes la oferta quedaba 20 minutos guardada sin aviso.
- **La lista se lee entera, de a 200 esperas y en orden de llegada.** Muchas esperas a las que hoy no les sirve nada no tapan a la que viene después. En el demo, donde se anota cualquiera, se leen solo las de `RESERVAS_DEMO_EMAIL`. También salió de la revisión.
- **En el demo, que llegue o no una oferta dice si el email es el de `RESERVAS_DEMO_EMAIL`.** Hay que ser dueño de esa casilla para verlo, así que no sirve para adivinarla.
- **Las ofertas salen a cualquier hora,** también de madrugada. Un horario de silencio se decide con uso real.
- **Una oferta que nadie tomó no cuenta** en «reservas» ni en «vencidas sin pagar» de las métricas: no es una reserva que alguien hizo.
- **El aviso es solo por mail.** WhatsApp, cuando Meta apruebe.
- **Esto no devuelve plata.** Si alguien paga una oferta vencida y el horario ya es de otro, devuelve el negocio, como siempre.

## La puerta de pagos (23/12/2026, rama `puente-pagos`)

El cobro de la seña quedó detrás de una interfaz común, con Mercado Pago como primer y único proveedor. El comportamiento es el de antes: mismos pedidos, mismos textos, mismos logs, mismas tools y misma API (el OpenAPI y la lista de tools dan idénticos antes y después). El mapa, la interfaz y los candidatos están en [`pagos.md`](pagos.md). Lo que decidí solo:

### Dónde la interfaz no es letra por letra la del pedido

- **`leer_aviso` recibe también la dirección (`query`) y la hora.** Mercado Pago firma el `data.id` que viene en la dirección, no el del cuerpo. Con encabezados y cuerpo solos no se puede validar.
- **`completar_conexion` recibe también el `state` y el error.** El `state` ata la vuelta a un negocio y a un solo uso; sin él, el código solo no dice de quién es.
- **`crear_cobro` y `consultar` reciben el permiso del negocio.** Se cobra y se consulta con el token del negocio dueño de la reserva (regla 1), y la búsqueda de cada 2 minutos lo reusa para no renovarlo por cada reserva.
- **Dos métodos más: `buscar`,** para los pagos cuyo aviso no llegó, y los que dicen si un negocio está conectado, puede cobrar o es quien cobró.
- **`consultar` recibe el id del pago, no el del cobro.** En Mercado Pago el cobro es la preferencia y el pago tiene otro id, que llega en el aviso o en la búsqueda. La reserva guarda el de la preferencia en `id_externo`; el del pago sigue en `res_pagos`.
- **`cancelar` y `devolver` no están hechos en Mercado Pago.** `capacidades()` dice que no y llamarlos da `NoSoportado`. Hacerlos sin que nadie los use era sumar un camino que mueve plata sin probarlo; la devolución es otro prompt.

### Lo demás

- **La clave de idempotencia es `sena-<id de la reserva>`:** una seña por reserva. Preferencias no tiene clave propia, así que la misma clave devuelve el cobro que quedó guardado. Dos pedidos exactamente a la vez pueden crear dos preferencias, como antes: vale la primera que se guarda y la otra no se entrega a nadie.
- **Una comisión distinta de 0 se rechaza antes de hablar con el proveedor.** El parámetro existe porque lo pide la interfaz; la regla 1 no deja usarlo.
- **`res_eventos_mp` también guarda el proveedor.** No estaba en el pedido, pero el aviso se procesa después de recibirlo y hay que saber con quién consultarlo.
- **Las reservas de antes quedan con `proveedor_pago` vacío, no con `mercadopago`.** Muchas no tienen ningún cobro (sin seña o seña simulada) y decir que sí sería falso. Vacío con link quiere decir Mercado Pago.
- **Los tokens siguen en `res_negocios.mp_*` y los ids de pago en `res_pagos.mp_*`.** Moverlos era cambiar datos de producción sin necesidad. Otro proveedor trae sus columnas.
- **Cada reserva se consulta con el proveedor que creó su cobro,** aunque la variable cambie después.
- **`pagos_mp.py` queda como el nombre de antes,** porque los tests de cobro no se tocaron y cambian cosas ahí (`monkeypatch`): reenvía cada nombre al módulo que lo tiene. Se puede sacar el día que se migren esos tests.
- **El proveedor «simulado» vive en la carpeta de los tests.** Así no hay forma de prenderlo en Render: `RESERVAS_PAGOS_PROVEEDOR=simulado` corta el arranque.
- **Orders queda para otro PR,** como ya estaba decidido (Preferencias hasta el 31/1/2027).
- **Un solo test de antes cambió:** el que lista las columnas de texto del módulo, que pide justamente eso cuando se suma una. Se le sumaron las cinco nuevas; son códigos e ids que arma el código, no texto de la persona.

## La puerta de agendas (23/12/2026, rama `puente-agendas`)

**La regla de oro: el puente sigue siendo el dueño de la reserva (seña, estados, códigos, mails, métricas). La agenda externa es la dueña de qué horarios están ocupados. Ninguna reserva se confirma sin pago verificado, venga de donde venga el horario.**

De dónde salen los horarios y dónde se anota el turno quedó detrás de una interfaz, con la agenda propia como primera y única. Para todos los negocios el comportamiento es el de antes. La interfaz, los estados y los candidatos están en [`agendas.md`](agendas.md). Lo que decidí solo:

### La propia

- **Con la agenda propia el flujo nuevo no hace nada.** Reserva y bloques se siguen guardando juntos en la transacción de `reservas.py`. Pasarla por apartar y confirmar en pasos separados era perder justo lo que la hace segura.
- **La propia igual cumple el contrato entero,** con los mismos tests que una externa: así se sabe que la interfaz alcanza.

### Mirar horarios

- **Una agenda externa solo saca horarios.** Se ofrece lo que da el motor del puente y además está libre afuera. Así siguen valiendo el horario cargado, los días cerrados y los bloqueos del dueño.
- **Si no contesta, no hay horarios y se dice.** Nunca se usa la propia de reemplazo: ofrecería horas que el negocio ya dio. Lo mismo con un servicio sin vincular (solo ese) y con una agenda guardada que el código no conoce.
- **La página no dice «no quedan horarios» ni ofrece la lista de espera con la agenda caída.** Reconoce el aviso por cómo empieza, y un test controla que coincida.
- **La caché es de 60 segundos y en memoria de cada proceso,** como los demás topes. Los errores no se guardan. Al reservar en una agenda sin provisionales se vuelve a leer; con provisionales no hace falta, porque apartar ya lo controla.

### Reservar y pagar

- **Nunca se habla con una agenda externa con una transacción abierta.** Por eso la reserva se retiene primero acá: dos pedidos a la vez los sigue resolviendo `res_bloques` (regla 2).
- **Sin seña, la reserva queda `retenida` hasta 3 minutos mientras se anota allá,** y recién después se confirma. La función que la confirma exige seña 0: no hay forma de confirmar por ahí una que se paga.
- **Un solo pedido por reserva habla con la agenda** (`agenda_en_uso`, 2 minutos). Si se corta el proceso, vence solo.
- **Un pedido repetido no recibe el link para pagar hasta que el horario quedó apartado allá.** Si llega mientras el primero todavía espera, se le pide que pruebe en unos segundos.
- **Si el negocio devuelve la seña mientras se espera a su agenda, el lugar se suelta.** Ya no hay seña que lo guarde.
- **El mail del conflicto vale al menos un día,** aunque el turno ya haya empezado: la agenda pudo contestar tarde.
- **Seña paga y agenda caída: ni se confirma ni se pierde.** Se guarda el lugar, se deja de mostrar el link y se reintenta cada 2 minutos. Confirmar sin saber si el horario está libre rompía la regla de oro.
- **`conflicto` es solo cuando el horario está tomado afuera.** Si lo tomó otra reserva del puente, sigue siendo `pago_sin_turno`. El pago del conflicto se guarda también como `pago_sin_turno`: no hubo que tocar las devoluciones ni las métricas.
- **La devolución del conflicto la hace el negocio,** como toda devolución (regla 1).
- **Un conflicto no se puede cancelar:** no hay turno. Queda como está.

### Conciliar

- **Un turno que desaparece o se mueve allá queda para revisar, con un solo aviso.** No se cancela, no se mueve y no se le escribe a la persona: puede ser un error de quien lo borró.
- **Si el negocio lo vuelve a anotar a mano, la marca no se va sola.** Ese turno no trae el número de la reserva y a la misma hora podría haber anotado a otra persona: darlo por el mismo podía tapar un doble turno, y al cancelar borrar el ajeno. El mail lo explica.
- **También anota allá las confirmadas de antes de conectar.** Si una choca, o su servicio no está vinculado, queda para revisar y no frena a las demás. Con 3 fallas seguidas se deja para la vuelta siguiente.
- **Primero lee y después anota:** así reconoce lo que ya estaba allá con el número de la reserva y no lo repite.
- **Los restos se limpian:** si allá quedó anotada una reserva que acá no vive (se cortó la respuesta), se libera. Un turno con un número que no está en esta base no se toca.
- **La tarea corre con la de siempre, que pasa cada 2 minutos, y concilia cuando pasaron 4 o más desde la última.** Con pasos de 2, pedir 5 justos daba uno cada 6.

### Lista de espera

- **El mail de una oferta sale recién cuando el horario quedó apartado allá.** Si no se pudo, la oferta se deshace sin gastar el turno de la persona.
- **Una oferta que quedó a medias se deshace en la conciliación** y la persona vuelve a su lugar: nunca se enteró.
- **Tomar una oferta sin seña pasa el turno de allá a la reserva nueva,** sin soltarlo en el medio.

### Datos y permisos

- **Hacia afuera no va ningún dato de la persona.** El negocio ve quién es en su agenda del puente y en su mail (24/12/2026: el nombre y el email, en el mail; el teléfono, en la agenda). Un sistema que obligue a mandar nombre o teléfono necesita que lo decida Valentino: sería pasarle los datos a un tercero.
- **Con `RESERVAS_SOLO_DEMO` en 1 un negocio real usa la propia aunque tenga otra cargada.** Esa variable cierra la plata y los mails, no la agenda; por eso las agendas externas la miran aparte. *(24/12/2026: «real» acá es el que no es demo ni está marcado `prueba`. Hasta ese día un negocio de prueba tampoco usaba la externa; ahora sí. Ver «Google Calendar».)*
- **Volver a la propia se puede siempre;** pasar de una externa a otra con turnos por venir, no. Volver es la salida si la externa dejó de andar: los turnos siguen en pie acá y lo anotado allá queda como está.
- **Con una conexión nueva se olvidan los ids de allá,** porque puede ser otra cuenta. La conciliación los reconoce por el número de reserva o los anota de nuevo, sin mandar un aviso por cada uno.
- **Las métricas no tienen columna nueva.** Un conflicto cuenta como reserva hecha y no confirmada.
- **La agenda simulada vive en la carpeta de los tests,** como el proveedor de pagos simulado: no hay forma de prenderla en Render.

## El buscador entre negocios (23/12/2026, rama `puente-buscar`)

**La regla: nadie paga para salir primero.** El orden de los resultados es fijo, es el mismo para todos los negocios y cada resultado lo explica en `por_que`: primero las opciones que cumplen todo lo pedido, después el primer horario libre, después la distancia y después el precio. No hay destacados, ni planes que suban a un negocio, ni un campo en la base que cambie el orden. Si algún día cambia, cambian juntos `buscador.py` (`_clave` y `ORDEN`), `test_buscador.py` y esta línea.

La persona (o su asistente) dice qué quiere, dónde, cuándo y hasta cuánto, y recibe opciones de varios negocios para comparar: la tool `buscar_turnos`, `GET` y `POST /api/reservas/buscar` y la página `/reservar/buscar`. El buscador no retiene ni reserva nada: se reserva con la tool o la página de siempre, con el `horario_id` elegido. El contrato está en [`contrato-mcp.md`](contrato-mcp.md).

### Dónde el pedido chocaba con este documento

- **«Lo que va en la dirección queda en el registro de accesos» (día 2) contra un `GET` con lo que escribió la persona.** El `GET /api/reservas/buscar` existe, como se pidió, y devuelve lo mismo que la tool. Pero la página busca con `POST /api/reservas/buscar`, con los filtros en el cuerpo, y el log de accesos de la API tapa la query del `GET` (el mismo filtro que tapa el `code` de Mercado Pago). En «qué» alguien puede escribir de más, y con «cerca de mí» va su ubicación.
- **«La ubicación del negocio no sale por ninguna tool ni por la web» (ficha).** Sigue sin salir: el buscador devuelve solo la distancia en kilómetros, con un decimal.
- **«Los precios no se inventan» (el Consultorio Demo no tiene precios).** Para comparar y filtrar por precio hacían falta demos con precio. No se les puso precio a los dos demos que ya estaban: se sumaron dos nuevos, «Dental Palermo Demo» y «Sonrisas Belgrano Demo», con precios inventados y marcados como demo en todas las respuestas («los datos y los horarios son inventados»). Su seña es siempre simulada. **Nacen con una política de cancelación** (24 y 48 horas de aviso), porque comparar negocios es también comparar políticas; los dos demos de antes siguen sin política, como estaban, y la de los nuevos se cambia desde el panel como cualquiera (ahora el panel lista los cuatro).
- **«De la dirección de `/reservar` solo se lee el número» (un test lo fijaba en `n`, `via` y `e`).** Ahora lee también `s`, `h` y `d`: el servicio, el horario y el día elegidos en el buscador. Son ids y una fecha, se leen con una forma fija, y nunca llevan lo que escribió la persona. La página no reserva con el horario de la dirección: lo busca, tal cual, entre los que devuelve la API en ese momento.

### Categorías y sinónimos

- **La categoría va en el servicio y, si está vacía, vale el rubro del negocio.** Así los negocios que ya estaban cargados entran sin tocarlos. Los valores son los del pedido; `otro` es todo lo demás. `gastronomia`, que es un rubro de `buscar_negocios`, no es una categoría de turnos.
- **La tabla de sinónimos está en el código (`categorias.py`) y el negocio no la puede tocar.** Cada fila dice qué servicio es, de qué categoría y qué palabras tiene que tener el nombre del servicio para contar. Así «limpieza» en un consultorio no trae una limpieza facial.
- **Un renglón de la tabla puede valer en más de una categoría** (`tambien`): «corte de pelo» busca en peluquerías y en barberías; «barba», en barberías y peluquerías; «masajes», en estéticas y kinesiología; «depilación», «cejas» y «manos», en estéticas y peluquerías. Salió de la revisión del PR: con una sola categoría por renglón, «corte de pelo» nunca encontraba una barbería. `entendido.categoria` sigue diciendo la principal. Con `categoria` pasada a mano se busca solo en esa.
- **«uñas», con eñe, no es el artículo «unas».** Sin tildes quedan iguales, y «unas» está entre las palabras que no dicen nada: «uñas» sola daba error. Si el texto la trae con eñe se busca en el nombre del servicio; sin eñe sigue siendo el artículo («unas mechas»).
- **«nutri…» ya no nombra la categoría Nutrición:** hace falta «nutrición», «nutricionista», «nutriólogo» o «nutri» como palabra entera («la nutri»). «Nutrición capilar», «tratamiento capilar» y «baño de crema» son un renglón de peluquería, que vale también en estéticas y barberías.
- **Editar un negocio sin mandar la categoría de un servicio no la cambia.** El panel todavía no la muestra y manda cada servicio sin ese campo: la que estaba cargada queda. Se vacía solo con `"categoria": null` a propósito (vuelve a valer el rubro).
- **Lo que no está en la tabla se busca por palabras en el nombre del servicio,** todas, sin tildes ni mayúsculas. No se busca en la descripción.
- **Con la palabra «demo» en «qué» se busca solo entre los demos,** igual que en `buscar_negocios`. Los de prueba y los desactivados no salen nunca.
- **Sin índice nuevo en la base.** Con cientos de negocios la búsqueda de 200 tarda 0,3 segundos en Postgres local; se suma cuando haga falta.

### Filtros

- **Franjas: mañana hasta las 12, tarde de 12 a 18, noche desde las 18.** «Después de las 18» es noche. Cuenta la hora en que empieza el turno.
- **Fechas: sin fechas, los próximos 7 días; como mucho 14 por búsqueda.** Más días es más agendas por mirar por cada negocio.
- **Radio: 5 km si no se dice, 15 como máximo.** La distancia es en línea recta desde el punto que se pasa hasta la ubicación guardada del negocio (redondeada a unos 100 metros). Un negocio sin ubicación no sale en una búsqueda por radio, y lo dice la sugerencia de buscar por barrio.
- **«Barrio» es un barrio o una localidad de las listas fijas, exacto:** «Palermo» no trae Villa Crespo. Para «cerca de», el asistente pasa un punto y un radio.
- **Precio máximo: un servicio que no publica el precio no se descarta, va después** de los que cumplen, y su `por_que` lo dice. No se sabe si cumple, y esconderlo castigaba al negocio que no cargó el precio sin decirle nada a la persona.
- **Un servicio con seña en un negocio que todavía no toma señas va último, sin horarios** y con `se_puede_reservar: false`. No se puede reservar por acá, pero existe: mostrarlo sin horarios es más honesto que esconderlo o que ofrecer un horario que después `reservar` rechaza.

### Orden

- **A igual todo lo demás desempata el nombre** (y después el id), para que el orden sea estable: la misma búsqueda da el mismo orden. No es un criterio: solo evita que cambie de una vez a otra.
- **Como mucho 2 servicios por negocio** en una búsqueda (los que mejor quedan), para que un negocio con muchos servicios parecidos no llene la lista.
- **`por_que` compara con la opción de arriba** («tiene el mismo primer horario libre y queda más lejos: a 1,4 km»). La primera dice por qué es la primera.

### Velocidad y tope

- **Tope: 40 negocios por búsqueda.** Primero se filtra en la base por categoría, zona y precio; los horarios se piden solo a los que pasan, y como mucho a 40. Con ubicación entran los 40 más cercanos. Sin ubicación, y si hay más de 40, entran 40 que rotan cada día (por una huella de la fecha y el id), para que no queden siempre afuera los mismos, y un aviso pide afinar la búsqueda. Rotar no cambia el orden de los que entran.
- **Los horarios se piden por la puerta de agendas** (`horarios_libres`), con su caché de 60 segundos para una agenda externa. Así valen el horario cargado, los días cerrados y los bloqueos del dueño.
- **Nunca se mira una agenda con una transacción abierta:** primero se leen los candidatos, se cierra la sesión y después se miran las agendas.
- **Medido: 200 negocios en Postgres local, 0,35 segundos la primera búsqueda** (el límite del pedido es 2). El test está marcado `lento` y corre siempre, también en CI.

### Sin resultados

- **Cada sugerencia sale de mirar las agendas de verdad** con un solo filtro cambiado: sin la franja, en los 7 días siguientes, con más precio, con más radio (hasta 15 km) o en otros barrios de la misma localidad. Dice qué se encuentra («Hay turnos el viernes 25/12») y trae en `probar_con` qué cambiar. Si no hay ninguna, lo dice: no se inventa una alternativa.
- **Cada sugerencia mira hasta 15 negocios,** para que una búsqueda sin resultados no cueste cinco búsquedas enteras.
- **La lista de espera se ofrece solo si ese servicio no tiene ningún horario libre esos días,** a ninguna hora: es lo mismo que acepta `anotar_espera`. Si hay horarios a otra hora, lo dice la sugerencia de la franja. Tampoco se ofrece si los días pedidos ya pasaron o van más allá de lo que se puede reservar: `anotar_espera` los rechaza.

### Agenda externa caída

- **El negocio se omite entero y se avisa.** Va en `omitidos` (id y nombre) y en `negocios_omitidos`, con el aviso «no quiere decir que no haya horarios». No se ofrece nada de él, tampoco la lista de espera.

- **Con una agenda que no aparta el horario, el buscador avisa lo mismo que `ver_horarios`:** que los horarios de ese negocio están sujetos a confirmación y que, si se paga la seña y el horario ya no está, la devuelve el negocio. Va en `avisos`, sin nombrar al negocio (los textos del sistema no repiten lo que cargó un negocio): `ver_negocio`, que el asistente mira antes de reservar, dice cuál es.

### Contador y datos

- **`busqueda_red` cuenta una vez por cada negocio que salió como opción,** por día y por canal. Una búsqueda sin opciones no cuenta nada: el contador es por negocio. No se guarda nada de lo que se escribió ni de la ubicación.
- **Por la web cuenta solo si viene `via`** (la manda la página), como las visitas: un `curl` o el chequeo de Render no cuentan.
- **Todavía no se muestra en las métricas del panel.** El número está en `res_contadores`; la columna en el panel queda para cuando haya algo que mirar.
- **Límite por IP: el de las lecturas** (120 por minuto), en el balde de siempre. Buscar no escribe más que el contador.

### La página

- **Los filtros no van en la dirección ni se guardan en el navegador.** Recargar la página borra la búsqueda. De su dirección se lee solo `via`.
- **«Cerca de mí» pide permiso al navegador y manda la ubicación redondeada a unos 100 metros,** solo para esa búsqueda. No se guarda en ningún lado. Sin permiso, la página pide elegir un barrio.
- **Las listas de los desplegables las da la API** (`GET /api/reservas/buscar/filtros`): no se copian en la web.
- **«Qué buscás» es un campo libre y dice que no hace falta contar el motivo.** Lo que se escribe se usa para buscar y no se guarda (regla 3).
- **Si el horario elegido ya se ocupó, `/reservar` lo dice y muestra los que quedan.** El buscador no lo guardó: era la idea.

### Tools

- **`buscar_negocios` hace lo mismo que antes.** Solo su descripción suma una frase: si la persona no nombró un negocio y dice qué servicio quiere, se usa `buscar_turnos`. Sin esa frase los asistentes seguían entrando por `buscar_negocios`, que se presentaba como «el primer paso».
- **`politica` trae la política entera del negocio,** en las frases que arma el sistema, y `politica_version`: el asistente la tiene que leer antes de reservar.
- **Cada opción trae también `sena_simulada` y `avisa_por_mail`.** No estaban en el pedido. Los asistentes simulados los necesitaban para cumplir lo que pide `reservar` (decir si la seña se paga y si llega un mail) y, sin ellos, llamaban a `ver_servicios` solo para eso o prometían de más. Con ellos, de `buscar_turnos` se pasa a `reservar` sin pasar por `ver_servicios`.
- **La dirección y el teléfono del negocio no vienen en la opción: están en `ver_negocio`.** En la ronda 1, el asistente apurado reservó sin mirarlos y recién después le dijo a la persona que el negocio no tenía ninguno cargado. Se eligió no engordar cada opción con dos campos que casi siempre se leen una vez: la descripción manda a `ver_negocio` antes de reservar (una llamada) y a decir antes, no después, si faltan. En la ronda 2 los tres lo hicieron.
- **Cada negocio de `lista_de_espera` trae `barrio`, `precio` y `sena_simulada`.** Tampoco estaba en el pedido. En la ronda 2, para ofrecer las listas («la de Palermo que tiene precio») los asistentes llamaban a `ver_negocio` una vez por negocio.
- **`anotar_espera` acepta venir de `buscar_turnos`.** Su descripción decía «solo si `lista_de_espera` (de `ver_servicios`) es true y `ver_horarios` no trajo ningún horario»; ahora suma «o si el negocio vino en la `lista_de_espera` de `buscar_turnos`», porque el buscador ya miró las dos cosas. La tool no cambió.
- **`reservar` dice que el `horario_id`, la política y `avisa_por_mail` también pueden venir de `buscar_turnos`.** Es solo texto: la tool hace lo mismo.
- **Los demos existentes solo ganaron barrio y ubicación** (Palermo y el centro de La Plata), y solo si no los tenían: la semilla no pisa lo que alguien cambió.
- **`api/pytest.ini` es nuevo y está afuera del módulo:** solo registra la marca `lento`.

## Pulido para la demo (23/12/2026, rama `puente-pulido-demo`)

### Lo que cambia de decisiones anteriores

- **El Consultorio Demo y la Estética Demo pasan a tener precios y política.** Antes no, porque «los precios no se inventan»: el pedido no los daba. Ahora los da, y siguen marcados como inventados en cada respuesta. La regla sigue igual para un negocio real.
- **La semilla completa los demos que ya estaban.** Antes solo les ponía la localidad. Ahora completa lo que falte (política, precios, coberturas, preguntas) y sigue sin pisar lo cargado. La política pasa por `politica.guardar`, como desde el panel: queda con su versión.
- **Hay feriados nacionales en el código.** Antes cada negocio cargaba los suyos.

### Los demos

- **Una seña de exactamente $500 en un demo vuelve a la de la semilla.** Es el único dato que se pisa. Con `RESERVAS_DEMO_COBRA` prendida no: ahí alguien está grabando el pago real y $500 es a propósito.
- **El Consultorio Demo no se sumó a los de seña siempre simulada.** Su seña es simulada mientras `RESERVAS_DEMO_COBRA` no esté; así se puede volver a grabar un pago, y el ítem «demo con seña real» de la lista de habilitación sigue diciendo lo mismo.
- **Los turnos ya tomados son bloqueos del dueño, sin rótulo.** No son reservas: no tienen nombre ni teléfono, no suman en las métricas ni en las faltas. Se toman con `ocupar_bloques`, en horarios que el motor da libres.
- **Se cargan 15 días, contando hoy,** y la tarea periódica suma uno por día. Es más que la semana que muestra `ver_horarios` sin fechas, y más que los 14 días del buscador.
- **Un día con menos de 8 horarios libres no se ocupa** (contando los del servicio más corto): si se publica a última hora, lo poco que queda de hoy es para quien quiera reservar.
- **No se duplican porque el id sale del negocio, el día y un número.** Si alguien libera uno, ese día no se vuelve a llenar mientras quede otro.
- **Si cargarlos falla, la API arranca igual.** Es para que se vea mejor: no puede tirar el servicio.
- **Las preguntas frecuentes de «cómo llego» nombran el barrio y el transporte, no una dirección.**

### Los feriados

- **La lista es fija y está en `feriados.py`,** con las fuentes. Corregir una fecha es un cambio de código, igual para todos, con su test.
- **Quedó afuera el 20/11/2027 (Soberanía Nacional):** cae sábado y la Jefatura de Gabinete puede pasarlo al viernes o al lunes. Ese día se ofrecen turnos hasta que se confirme. Tampoco hay norma con los días turísticos de 2027.
- **El 9/11/2026 está** porque es feriado nacional por decreto; los que son de una provincia o una ciudad, no.
- **Los días turísticos están anotados y apagados.** Nada los usa: el que cierra un puente lo cierra desde su agenda.
- **El corte va en `disponibilidad._dia_por_dia`,** como un cierre de día entero. Por eso vale a la vez para todas las tools, la web, la reserva y la lista de espera.
- **Un feriado abierto va en su propia tabla y no en `res_excepciones`.** Una excepción siempre cierra, y todo el código que las lee cuenta con eso.
- **«Cerrar el día» gana sobre un feriado abierto.** Para reabrirlo se saca ese cierre, desde «Días cerrados».
- **Abrir un feriado se le ofrece a la lista de espera,** como abrir cualquier día.
- **Abrir un feriado es solo del dueño, con su link.** La clave del panel no alcanza, igual que para cerrar días. «Atiende los feriados» va en el alta y en la edición.
- **Un turno que ya estaba no se toca.** La agenda dice «Es feriado». Tampoco cambia nada de la plata: una reserva retenida en un feriado que se paga a tiempo se confirma, y un pago tardío sigue las reglas de siempre (si el horario sigue libre, se confirma). No se trata como un día que el dueño cerró, porque no hay un momento en que «cerró».
- **Las descripciones de `ver_horarios` y `buscar_turnos` no cambiaron.** «Si vienen horarios en un feriado, ofrecelos igual» sigue siendo cierto: si vienen, el negocio atiende.
- **Para un negocio real esto solo saca horarios.** Los que ya existen quedan en «no atiende».

## Pulido 2: lo que ve el dueño (23/12/2026, rama `puente-pantallas`)

### Los feriados de 2027

- **La lista coincide con la que publicó La Nación el 23/12/2026.** Solo faltaba el Jueves Santo (25/3/2027), que no es feriado sino día no laborable: va en `NO_LABORABLES` (antes `PUENTES`), apagado como los turísticos.
- **El decreto de 2027 no salió.** Cuando salga hay que confirmar los tres trasladados (21/6, 16/8 y 11/10) y el 20/11, que sigue afuera.

### Lo que se cambió en las pantallas

- **La agenda abre con «Hoy tenés N turnos».** Los números del día, las faltas y los recuperados bajaron al final, en «Cómo venís»: son útiles una vez por semana, los turnos de hoy se miran todo el día.
- **El aviso de «Ayer quedó 1 turno sin marcar» se quedó arriba,** porque pide hacer algo. Los días anteriores van después de mañana.
- **«Más adelante» pliega los días sin turnos** y dice cuántos horarios ocupados tienen. En el demo eran 12 días de bloques celestes antes de llegar a los feriados.
- **De dónde vino el turno se dice entero:** «Por Claude», «Por el QR», «Por Instagram», «Por Google», «Por WhatsApp», «Por tu link», «Por la web».
- **La seña que falta se dice una vez:** «Espera la seña de $5.000». Antes eran dos carteles que decían lo mismo.
- **Las acciones siguen plegadas,** como estaba decidido, pero el texto dice qué hay: «¿Vino o faltó?» cuando el turno terminó y «Más opciones» (cancelar) antes.
- **Nada dice «CSV»:** «Bajar para Excel» y «Bajar para Google Sheets». El archivo es el mismo.
- **Las fechas con día de semana van con el mes escrito** («miércoles 6 de enero, 10:30»), también el título de cada día, que arma la API. Las píldoras para elegir día siguen con «6/1», porque son botones chicos. Los textos de la API para asistentes y los mails siguen con dd/mm: no son pantallas y sus tests fijan ese formato.
- **Al abrir la agenda, un error de los primeros 75 segundos se espera en vez de mostrarse.** Render gratis contesta 502 o corta mientras arranca. La página dice «Estamos abriendo la agenda» y prueba sola cada 4 segundos. Sin señal en el celular, el error sale enseguida.
- **Un horario que se ocupó cambia el botón de abajo a «Elegir otro horario».** El mensaje de la API le hablaba a un asistente («pedí los horarios de nuevo»). Con otro error, como el tope de turnos por teléfono, quedan los dos botones: puede servir corregir los datos.
- **El número de reserva va plegado** en la pantalla del turno. Es largo y no lo usa nadie que tenga el link.
- **Los primeros pasos del alta se guardan en `localStorage`,** solo en `primeros-pasos.tsx`: qué casillas se marcaron, por negocio. La clave del panel sigue en `sessionStorage` y un test controla las dos cosas. Mercado Pago conectado se marca solo.
- **Si Mercado Pago no se puede conectar todavía, «Listo» lo dice en castellano** y deja el detalle con los nombres de las variables plegado, para el equipo. Mientras `RESERVAS_SOLO_DEMO` esté en 1 eso le sale a cualquier negocio real.
- **Un link de reservas mal copiado tiene su propia página** («Este link de reservas no abre») con el buscador. Antes hablaba del informe.
- **El aviso rojo de «dirección de prueba» del alta no se tocó.** Es una decisión de antes: un QR impreso con esa dirección no sirve. Se va solo cuando la web tenga su dominio.
- **La agenda sigue mostrando solo la inicial,** aunque con el nombre la demo luciría más.

### «Dejar la demo como nueva»

- **Es una excepción a «nada se borra: se da de baja» (día 1),** pedida para las charlas de venta. En un demo las reservas son inventadas. `demo_nueva.py` es lo único del módulo que borra reservas, y mira `demo` con la fila tomada, no solo en la ruta.
- **403 si no es demo, también en uno marcado de prueba.** Antes de eso se pide la llave de ese negocio (401): así nadie averigua qué ids existen.
- **La abre solo el link privado del demo.** El demo se ve sin clave, pero con el botón a la vista cualquiera podría borrar la charla de otro. La clave del panel tampoco alcanza, como para ocupar o cerrar.
- **También saca los días cerrados y los feriados abiertos.** El pedido hablaba de bloqueos, pero un día cerrado en la charla anterior deja la demo sin horarios.
- **Los turnos tomados de la semilla se quedan, y se reponen los que alguien liberó.** El horario puede no ser el mismo: sale de los que estén libres.
- **No borra una reserva con un pago de Mercado Pago ni una anotada en una agenda externa.** Con `RESERVAS_DEMO_COBRA=1` puede haber plata de verdad y el aviso puede llegar después. Devuelve cuántas quedaron.
- **No traba a quien está reservando.** Toma el negocio sin frenar una reserva que se confirma o se cancela en ese instante (en Postgres se esperaban una a la otra). A cambio, una reserva que entra justo mientras se limpia puede quedar: se toca el botón otra vez.
- **No toca los contadores.** «Veces que te miraron hoy» sigue sumando entre charlas.
- **No carga reservas de ejemplo.** La agenda queda sin turnos hasta que alguien reserve. Llenarla con pacientes inventados mezclaría reservas falsas con los números; quedó anotado, sin hacer.

### Capturas y guion

- **`capturas-demo.mjs` no corre en la CI.** Necesita la API y la web andando y tarda casi un minuto. Los textos y los toques que controla ya los cubre en parte `probar-reservas.mjs`.
- **`probar-reservas.mjs` acepta `PARTE=1/3`,** para correrla en tres terminales a la vez. En la CI corre entera, como siempre.
- **La demo reserva *Limpieza* para mostrar un turno entrando,** porque la seña simulada de la *Consulta* vence a los 15 minutos y el turno desaparece de la agenda.

## Pulido 3: el dominio propio (23/12/2026, rama `puente-dominio`)

Lo pidió Valentino: que el dueño vea todo en `aparece.com.ar` y no en una dirección de `onrender.com`. El código queda listo; el cambio lo hace él en Render, el DNS, Mercado Pago y Google con `deploy.md`, paso 17. Hasta entonces nada cambia.

### Qué dirección

- **`reservas.aparece.com.ar`, y no `aparece.com.ar/reservar`.** `aparece.com.ar` es otro sitio de Render (`aparece-web`), que sale de `main` y no tiene `/reservar`. Para usar esa ruta habría que llevar el puente a `main` antes de vender, o mandar parte de `aparece.com.ar` a otro servicio, y un error ahí tira la portada. Un subdominio se agrega y se saca sin tocar lo que ya anda. Un QR impreso no cambia: si algún día el puente pasa a `main`, `reservas.aparece.com.ar` tiene que seguir andando.
- **La API va en `api.reservas.aparece.com.ar`:** la dirección de la web con `api.` adelante. Es una regla fija, así no hace falta una segunda variable.

### Una sola variable: `RESERVAS_WEB_URL`

- **Está en los dos servicios de Render, con el mismo nombre y el mismo valor.** La web es estática y la fija al compilar: no la puede leer de la API sin que cada QR dependa de que la API esté despierta. El chequeo compara que sean iguales. Se fue `NEXT_PUBLIC_RESERVAS_WEB_PUBLICA`, que nunca se había cargado.
- **Se lee en un solo lugar de cada lado:** `direccion.py` y `web/app/reservar/_lib/direccion.ts`. Un test no deja escribir una dirección en el código ni leer la variable en otro archivo.
- **Con un dominio propio mueve también la dirección de la API en Mercado Pago:** la vuelta de la conexión y los avisos de pago, aunque `MP_RESERVAS_REDIRECT_URI` siga con la de `onrender.com`. Así se cambia, y se vuelve atrás, una sola variable. Si `MP_RESERVAS_REDIRECT_URI` tiene otro dominio, alguien lo eligió y manda esa.
- **El riesgo:** si se cambia antes de que la API tenga su dominio, los avisos de pago van a una dirección que no existe. La guía pone ese paso antes, el chequeo mira que la dirección nueva responda y los pagos igual se encuentran con la búsqueda de cada 2 minutos.
- **`CORS_ORIGINS` y `RESERVAS_MCP_HOSTS` se suman, no se reemplazan.** La web vieja y el conector ya cargado en Claude siguen andando.
- **`main.py` le pide al módulo los orígenes de CORS.** Es una línea más en el archivo que ya registra el puente (regla 6): CORS se arma una sola vez para toda la API.
- **La web sigue llamando a la API por `NEXT_PUBLIC_RESERVAS_API_URL`** (la de `onrender.com`). No es una dirección pública: nadie la ve. Así, un problema con el dominio de la API no deja la web sin turnos.

### Los links viejos

- **Los redirige el navegador, no Render.** Es el mismo sitio en las dos direcciones, y Render no aplica una redirección a una página que existe. Lo hace un script corto al principio de cada página del puente, antes de que arranque.
- **Pasa todo: la ruta, la query y lo que va después de `#`** (el código de un turno, la llave de una agenda), que no llega a ningún servidor.
- **Solo desde `onrender.com` y solo hacia un dominio propio,** así no puede dar vueltas ni afecta a la compu.
- **Al volver de pagar en la dirección vieja, el código guardado en ese navegador viaja también,** después de `#`, como en el link del mail. Si no, quien pagó justo durante el cambio tendría que poner el teléfono.
- **Mientras pasa, la página vieja no le pide nada a la API:** una visita no se cuenta dos veces.
- **La portada de la copia no redirige.** `reservas.aparece.com.ar/` a secas muestra la copia vieja de la portada, sin indexar. Ningún link va ahí.

### Habilitación y chequeo

- **Un punto más, `dominio_aparece`:** ✘ si la dirección pública no es `aparece.com.ar` o un subdominio. El punto `dominio` sigue igual (que no sea de prueba).
- **Con un negocio real activo, ese ✘ hace fallar el chequeo aunque `RESERVAS_SOLO_DEMO` siga cerrado:** ese dueño ya ve la otra dirección. Los negocios de prueba de Aparecé no cuentan. `/salud` lo marca con `apura`.

### Lo que no cambió

- **`/reservar` sigue sin indexar y no está en el sitemap.** Indexarlo lo decide Valentino (ya estaba decidido más arriba). El sitemap sigue teniendo solo la portada.
- **El aviso «QR de prueba» se apaga solo** con un dominio propio, como ya hacía. Ahora la CI compila la web también con `RESERVAS_WEB_URL` en `reservas.aparece.com.ar` y lo mira de verdad, junto con un link viejo que redirige.
- **No hay nada de Google en el código:** ni cliente ni dirección de vuelta. La guía dice qué cargar en Google Cloud si el proyecto ya existe.

## Revisión de seguridad (24/12/2026, rama `puente-seguridad`)

Lo pidió Valentino antes de salir a vender (4/1) y de dar de alta el primer negocio real (beta del 14/1). No suma funciones. Se miró el módulo entero, no solo el último cambio: los links privados, la clave del panel, los avisos de Mercado Pago, la redirección al dominio propio, «Dejar la demo como nueva», el buscador, los límites, los textos que carga el negocio, los datos de las personas, las dependencias y los secretos. **No apareció nada de severidad alta.** Cada arreglo tiene su test en `tests/reservas/test_seguridad.py`, que falla con el código de antes.

### Lo que se arregló (severidad media)

- **Tope por negocio de reservas sin seña: 12 por hora y 40 por día** (`RESERVAS_SIN_SENA_POR_HORA`, `RESERVAS_SIN_SENA_POR_DIA`). Los topes que había eran por teléfono, y el teléfono no se verifica. Más arriba decía que «el freno de fondo es el límite por IP»; solo, no alcanzaba para cuidar la agenda de un negocio, porque una reserva sin seña queda confirmada al instante. Ahora cuenta lo único que no se inventa: las reservas guardadas en ese negocio.
  - Cuentan todas las que se crearon en la hora y en el día, también las canceladas: cancelar no devuelve el lugar.
  - No cuentan las del demo (en una charla reservan muchos a la vez) ni las que toman una oferta de la lista de espera (esa persona tiene un código que le mandó el sistema).
  - Los servicios con seña no cambian: ahí el freno es la seña, y una retenida sin pagar se libera sola a los 15 minutos.
  - **12 y 40 son para toda la instalación, no por negocio.** Un consultorio o una estética da entre 15 y 30 turnos por día en total; si un negocio con muchos profesionales llega al tope con reservas de verdad, queda en el log y se suben las variables. Por negocio, cuando haga falta.
  - **El costo:** mientras dura el tope, tampoco reserva sin seña quien sí quería un turno. Se le dice que pruebe más tarde o se comunique con el negocio.
  - **No se juntaron los baldes de la web y de las tools, ni se puso un tope de reservas por IP:** los agentes de un mismo proveedor salen por pocas IP, y un tope por IP frenaría a personas distintas.
- **Los mails que salen gratis no se llevan todo el tope del día.** De los 60 mails diarios a personas (`RESERVAS_MAIL_TOPE_DIARIO`), un sexto queda para lo que nadie puede hacer salir sin pagar: el código de un turno con la seña paga y la oferta de un turno que se liberó. Las confirmaciones de reservas sin seña y los mails de la lista de espera usan el resto. Antes todos los mails a personas compartían un solo tope, y un día con muchas reservas sin seña podía dejar sin lugar a los demás. Los mails demorados no se pierden: salen cuando hay lugar.
- **Una IPv6 cuenta también por su /48,** con 4 veces el límite de cada balde. El límite era por /64, y un /48 trae 65.536 redes /64. Es 4 y no 1 porque detrás de un /48 puede haber muchas casas o celulares de una misma empresa; una IPv4 compartida ya vive con 1. Las redes se guardan aparte, con su propio tope de memoria.
- **La página de privacidad decía menos de lo que pasa.** Decía que el negocio veía solo la inicial y que Resend intervenía «si dejaste email». En realidad, cada reserva le manda al negocio un mail con el nombre, el teléfono y el email de la persona, siempre por Resend; esa copia queda en la casilla del negocio y 30 días en Resend, y el borrado a los 12 meses no la alcanza. Se corrigió el texto, que ahora también nombra dónde se guardan los datos (Render, Neon y Resend, en Estados Unidos; Cloudflare delante) y las copias de respaldo. **No se cambió qué se manda:** el negocio necesita esos datos para atender. Sacar el teléfono del mail y dejarlo solo en la agenda queda para decidir. (24/12/2026: decidido y hecho; ver «El teléfono sale del mail».)
- **`/docs` carga una versión exacta de Swagger UI, con la huella de cada archivo** (`documentacion.py`). En `/docs` se escribe la clave del panel (lo piden `deploy.md` y esta misma página, más arriba). FastAPI cargaba el JavaScript desde un CDN con la versión «@5», la que haya ese día, sin comprobar. Ahora el navegador no ejecuta el archivo si no coincide con la huella, y la página no puede cargar nada de otro sitio ni mandar datos fuera de la API (Content-Security-Policy). `/redoc` no se usaba: no se sirve más.
  - **No se guardaron los archivos de Swagger en el repo** (1,8 MB de JavaScript ajeno): con la huella alcanza. Para subir de versión hay que calcularla de nuevo; el archivo dice cómo.
  - **`/docs` sigue abierto y `/openapi.json` también:** las guías lo usan, y la lista de rutas no es un secreto (el repo puede ser público).
  - **Se registra desde `reservas.registrar()`, sin tocar `main.py`.** Es la página de toda la API, no solo del puente; vive en el módulo porque la clave que se escribe ahí es la del panel de reservas.
- **La plata de prueba de Mercado Pago vale solo en un negocio de demostración.** `MP_RESERVAS_TOKENS_DE_PRUEBA` valía para todos: si quedaba prendida después del ensayo de `deploy.md`, el primer negocio real que conectaba recibía credenciales de prueba y sus turnos se confirmaban con pagos de prueba. Ahora, a un negocio real la variable no le cambia nada: se conecta con credenciales de verdad y un pago de prueba no confirma. Lo decide `vale_plata_de_prueba()` de la puerta de pagos, con el negocio dueño de la reserva.
  - **Un negocio marcado «de prueba» cuenta como real.** El ensayo de la guía usa el demo.
  - **Un pago sin `live_mode` sigue contando como de verdad.** No se pudo comprobar con Mercado Pago que el campo venga siempre, y rechazar un pago real es peor: la persona pagó y el turno no se confirma.

### Lo que se arregló de paso (severidad baja)

- **Cancelar, marcar y deshacer desde la agenda responden solo `reserva_id` y `estado`.** Devolvían la reserva entera, con el nombre de la persona, contra lo que dice «Alta de negocios y agenda del dueño»: ni el nombre entero ni el teléfono salen de la agenda. La web no leía esa respuesta. Importa sobre todo en el demo, porque el link de su agenda se muestra en las charlas.
- **El panel no dice por qué no abre.** Sin `ADMIN_CLAVE` o con una corta respondía dos textos distintos; «es corta» le avisa a cualquiera que vale la pena probar claves en `/api/acceso`, que no tiene tope. Ahora es un solo texto, y cuál de las dos cosas pasa queda en el log.
- **La dirección pública no acepta usuario ni clave** (`https://algo@otro.com`): se lee como una dirección y va a otra. Es un error de carga, no un ataque: la variable la escribe Valentino. Vale en la API y en la web, que leen la misma variable.
- **Las preguntas frecuentes rechazan más formas de link** (`algo.net`, `bit.ly/x`, `wa.me/…`, `//sitio`, `[acá](…)`). Las terminaciones nuevas cuentan solo en minúsculas, para que un punto sin espacio antes de una oración («…en el local.Es en efectivo») no se tome por una dirección; «.com» y «.ar» cuentan siempre, como antes. Es un filtro para un texto que carga Aparecé con la clave del panel; igual se muestra como texto, nunca como link. La lista de terminaciones no puede estar completa.
- **La vuelta de Mercado Pago tiene el límite por IP de las lecturas.** Era la única ruta sin clave que tocaba la base sin límite.

### Lo que se deja, y por qué

- **Con reservas falsas todavía se puede molestar a un negocio sin seña,** hasta el tope del día. Sin verificar el teléfono no hay forma de distinguirlas; la defensa de verdad es la seña. El negocio las ve en su agenda y las cancela. Verificar el teléfono (un código por WhatsApp o SMS) queda para cuando Meta apruebe WhatsApp.
- **Las retenidas con seña sin pagar no tienen tope por negocio.** Se liberan solas a los 15 minutos y cada teléfono tiene el suyo (3). Si alguna vez molestan, el tope va en el mismo lugar que el de las reservas sin seña. Lo mismo con la búsqueda periódica de pagos, que mira primero las más nuevas: solo importa si además falla el aviso de Mercado Pago.
- **Los límites por IP viven en memoria, en un solo proceso,** y no frenan a quien tiene muchas IP distintas. Alcanza para el plan de Render de hoy; con más de un proceso hay que llevarlos a la base. Los topes por negocio y los de mails sí están en la base.
- **El plan gratis de Resend son 100 mails por día para todo.** Los avisos al negocio no tienen tope (no se puede dejar de avisarle un turno) y cada reserva manda uno. Con el tope por negocio son como mucho 40 por día por negocio; con tres negocios al tope se acaba la cuota. Antes de sumar negocios, pasar a un plan pago.
- **Los avisos de Mercado Pago y de una agenda externa no tienen límite por IP.** Un límite podría tirar un aviso de verdad. La firma se valida antes de guardar nada.
- **`buscar_turnos` no tiene un tope de tiempo en la base.** Con pocos negocios, la búsqueda más cara tarda poco y comparte el límite de las lecturas. Con decenas de negocios hay que ponerle un tope de tiempo o un balde propio.
- **La distancia del buscador deja acercarse a la ubicación cargada de un negocio** más de lo que dice «La ficha de confianza» (un decimal de kilómetro). Es la ubicación de un local a la calle, que además publica su dirección. Si un negocio no quiere mostrar la suya, no se carga.
- **Las visitas y las búsquedas se pueden inflar** pidiendo la página muchas veces: son contadores sin persona. Sirven para ver una tendencia, no para cobrar ni para ordenar resultados.
- **En las páginas de la lista de espera y de la baja del resumen, el código queda en la barra** (y en el historial de ese navegador), no como en `/turnos`. Sacarlo de la barra rompe la recarga de la página, salvo que se guarde en el navegador, y esas páginas no guardan el código a propósito. El de confirmar vale una vez y 24 horas; los otros solo sirven para salir de una lista.
- **Repetir «anotarme en la lista de espera» estira el plazo de una espera sin confirmar** (cada mail nuevo vale 24 horas). Son como mucho 3 mails por día por casilla, y lo que se guarda es lo que la persona misma dejó. Acotarlo toca el plazo que dice el mail; queda anotado.
- **El nombre de quien reserva acepta palabras con un punto en el medio.** En los mails los links se desarman y la agenda muestra solo la inicial. Endurecerlo rechazaría nombres reales («J.P.»).
- **El filtro de palabras de salud no puede ser completo** (ya estaba anotado). No hay campos libres: lo único que entra es el nombre.
- **Las dependencias de Python no están fijadas a una versión** (`requirements.txt` con `>=`): cada publicación instala la última. `pip-audit` y `npm audit` dieron cero fallas conocidas el 24/12, así que no se actualizó nada. Fijarlas con un archivo de versiones exactas es un cambio aparte.
- **La web no manda encabezados de seguridad** (que no se pueda mostrar dentro de otra página, HSTS). En un sitio estático de Render se cargan en la configuración del servicio, que es de Valentino: está en el PR.
- **El panel de siempre (`/admin`, fuera del módulo) guarda su clave de otra forma que el de reservas, y `/api/acceso` no tiene tope de intentos.** Es código de `main`, que este módulo no toca. Por eso el panel de reservas pide una clave de 32 caracteres y distinta de la del otro servicio.
- **Si alguna vez se borran los servicios de `onrender.com`,** otro podría quedarse con ese nombre, y los links viejos (con el código de un turno después de `#`) irían ahí. No hay que borrarlos mientras existan links o QR con esa dirección: quedó en `deploy.md`.

### Lo que se miró y está bien

- **Links privados** (agenda, baja, confirmación, código del turno): entre 192 y 256 bits al azar, en la base solo la huella, se comparan en tiempo constante, están atados a su negocio o a su reserva y los de un turno vencen cuando termina. Uno de un negocio no abre otro.
- **`X-Clave`:** va solo en un encabezado; no está en ninguna dirección, en ningún log ni en `localStorage` (el panel de reservas la guarda en la pestaña). El límite por IP se aplica antes de compararla.
- **Avisos de Mercado Pago:** sin firma válida no se guarda nada; el mismo aviso dos veces no cambia nada; se confirma solo con el pago consultado con el token del negocio dueño de la reserva, aprobado, en pesos, por el monto exacto y cobrado en su cuenta.
- **Redirección al dominio propio:** el destino sale de una variable fija al compilar, no de la dirección ni del pedido; lo que va después de `#` nunca pasa a la query. Ninguna dirección de un mail, de un QR o de Mercado Pago sale del encabezado `Host`.
- **«Dejar la demo como nueva»:** llamando directo a la API, un negocio real o uno de prueba da 403, con la fila tomada; antes pide la llave de ese negocio.
- **Textos que carga el negocio:** en la web van como texto (React los escapa) y en el JSON-LD con `<` escapado; en las tools van como campos, con la nota de que son datos y no instrucciones.
- **`CF-Connecting-IP`** se lee solo en Render, una sola vez y si es una IP pública.
- **Secretos:** ninguno en el repo ni en el historial (se buscó en todas las ramas con gitleaks y a mano). Lo único que aparece son valores inventados de los tests.

### Documentos que no coincidían

- `agendas.md` decía que la conciliación corre cada 5 minutos; son 4 (más arriba, «La puerta de agendas»). Corregido.
- El comentario de `modelos.py` decía que `prueba` se marca con SQL; se marca en la pantalla del alta. Corregido.
- `ensayo-render.md` habla de «seis tools» y de cargar negocios a mano en Neon: es el registro de ese día y se deja como está. Hoy son nueve tools y hay pantalla de alta.

## El teléfono sale del mail (24/12/2026, rama `puente-telefono`)

Lo pidió Valentino: ningún mail al negocio lleva el teléfono del paciente, y el dueño lo ve en su agenda.

### El mail

- **Ningún mail al negocio lleva el teléfono, ni en el cuerpo ni en el asunto.** Ni el turno confirmado, ni el cancelado, ni los avisos de plata o de agenda. Tampoco enmascarado, como iba en el demo. Por qué: un mail se reenvía, lo lee quien tenga la casilla y queda ahí para siempre; el borrado a los 12 meses no lo alcanza.
- **Lo que arma los mails ya no recibe el teléfono.** `mensajes.Turno` perdió el campo: no es que no se imprima, es que no llega. Hay un test que no deja volver a leerlo en `mensajes.py`.
- **En su lugar, una frase:** «El teléfono no va por mail: lo ves en tu agenda de Aparecé, que abrís con tu link privado. Tocá «Ver teléfono» en el turno o buscalo ahí con el número de reserva. Si no tenés tu link, pedíselo a Aparecé.» **Sin el link de la agenda:** ese link es la llave, y un mail no es lugar para una llave. Por eso dice a quién pedírselo: un negocio sin link (se perdió o se borró) no tiene otra forma de ver el teléfono.
- **En un demo la frase es otra:** «En un negocio de demostración el teléfono de quien prueba no se muestra.» Ahí no hay dónde verlo.
- **El nombre y el email quedan como estaban.** Con el email el negocio puede escribirle a la persona sin abrir la agenda.
- **Los mails ya mandados no cambian.** Con `RESERVAS_SOLO_DEMO` en 1 ningún negocio real recibió uno; los del demo iban con el teléfono enmascarado.

### «Ver teléfono»

- **Es una ruta aparte, de a un turno:** `POST …/agenda/reservas/{reserva_id}/telefono`. Devuelve el número de reserva y el teléfono, nada más. La lista de la agenda y el CSV siguen sin traerlo: traen `se_puede_llamar`, que solo dice si el botón va.
- **Solo con la llave del dueño** (`X-Agenda`). La clave del panel no alcanza, como en «Recordar»: Aparecé no necesita el teléfono de nadie. Con la llave de otro negocio, 401; una reserva de otro negocio, 404.
- **Nunca en un demo, ni con su llave:** 409. Ahí reserva cualquiera con su teléfono de verdad, y esa agenda se muestra en las charlas.
- **No mira `RESERVAS_SOLO_DEMO`.** No manda nada hacia afuera, y con el candado puesto un negocio real igual no toma reservas. «Recordar» sí lo mira porque abre WhatsApp.
- **En qué reservas se ve:** las que llegaron al negocio. Un turno confirmado (aunque después se haya cancelado o marcado), uno en conflicto, o una reserva por la que entró plata: un pago informado, una seña que espera a la agenda del negocio, o un aviso al negocio por esa reserva (por ejemplo, «entró un pago que no coincide con la seña», que no anota un pago). Son los casos en los que al negocio le llega un mail con el número de reserva: si el mail dice «buscalo en tu agenda», tiene que estar. Una reserva que nunca se confirmó, o un horario ofrecido a la lista de espera que nadie tomó, da 409: el negocio nunca supo de esa persona, y sigue así.
- **Un link de pago sin pagar no cuenta como pago.** Cuenta un pago que Mercado Pago informó: aprobado, sin turno, doble o devuelto.
- **Con los datos ya borrados (12 meses) lo dice** y no muestra nada.
- **Es un POST aunque no cambia nada.** Así no lo guarda nadie en el camino, no lo pide solo un navegador y la llave no va en la dirección. La respuesta va con `no-store`.
- **Los errores también van con `no-store`.**
- **No queda anotado quién miró qué.** «Recordar» guarda cuándo se tocó; acá no se guarda nada. Si hace falta un registro de accesos, es una columna nueva y lo decide Valentino.

### En la pantalla

- **«Ver teléfono» en cada turno que lo permite,** y abajo «Buscar el teléfono de un turno», con el número de reserva del mail. Por qué el buscador: el mail llega también por turnos que no están en la lista (uno cancelado de hace días, una seña que entró sin turno). Sin él, la frase del mail sería mentira en esos casos.
- **El teléfono queda solo en la memoria de la página.** No se guarda en el navegador. Se oculta solo al minuto y con «Ocultar»: la agenda suele quedar abierta en el mostrador.
- **Se puede tocar para llamar** (`tel:`), solo con los números del teléfono.
- **Con la clave del panel no aparece.** Con una API que todavía no publicó el cambio, tampoco: la pantalla lo ofrece solo si la API dice que se puede.

### Dónde el pedido chocaba con este documento

- **«Por eso no hay «Ver teléfono»»** («La agenda del dueño») y **«el teléfono sale de la agenda en un solo caso»** («La agenda del dueño, para usar»). Las dos decían «hasta que Valentino lo cambie»: lo cambió. Quedaron fechadas en su lugar. Lo que no cambió: el nombre entero no sale nunca, y la lista sigue con la inicial.
- **«Sacar el teléfono del mail queda para decidir»** («Revisión de seguridad»): decidido.
- **El aviso de antes de reservar no cambió:** «su nombre, su teléfono y, si lo deja, su email se le pasan al negocio solo para el turno» sigue siendo cierto. Cambió por dónde.

### Límites conocidos

- **Quien tenga el link privado del dueño puede leer teléfonos de a uno,** ahora también de turnos que no son de hoy ni de mañana, si sabe el número de reserva (32 caracteres al azar: no se adivina). El pedido tiene el límite por IP de todo lo que escribe. Si el link se filtra, *Cambiar mi link* lo corta al instante.
- **Una reserva cancelada antes del día 6** (sin `confirmada_en`) no muestra el teléfono: no se puede saber si llegó a estar confirmada. Son de prueba.

### Lo que cambió con la revisión (`/code-review` alto)

- **Un aviso al negocio por una reserva también deja ver el teléfono.** «Entró un pago que no coincide con la seña» lleva el número de reserva y no anota un pago: el mail mandaba a la agenda y la agenda decía que no. Lo mismo con una seña ya vista que espera a la agenda del negocio.
- **El mail dice a quién pedirle el link.** Antes el teléfono llegaba aunque el negocio no tuviera link de agenda.
- **Los errores de «Ver teléfono» van con `no-store`,** como la respuesta buena.

## Google Calendar (24/12/2026, rama `puente-google`)

Lo pidió Valentino: el conector de Google Calendar detrás de la puerta de agendas, **construido y probado contra un Google simulado**. No hay cliente OAuth todavía, así que no se probó con un calendario de verdad: lo que falta está en [`ensayo-google.md`](ensayo-google.md). Cómo funciona: [`agendas.md`](agendas.md). La guía de la consola de Google: [`deploy.md`](deploy.md), paso 18.

### De dónde salió lo que sabemos de Google

Desde donde se programó esto **no se pudo abrir `developers.google.com`** (la red no lo permite). Lo que sigue salió de dos lugares: el documento de descubrimiento de la API (`https://www.googleapis.com/discovery/v1/apis/calendar/v3/rest`, revisión 20261216), que es oficial y lista los métodos, los parámetros y los permisos que acepta cada uno; y de buscar en la web. **Lo que dice «sin confirmar» no lo leímos en una página de Google** y hay que mirarlo en el ensayo.

Confirmado en el documento de descubrimiento:

- `freeBusy.query` acepta `calendar.freebusy` (y también `calendar.events.freebusy`, `calendar.readonly` y `calendar`).
- `calendarList.list` acepta `calendar.calendarlist.readonly`.
- `calendars.insert`, `events.insert`, `events.list`, `events.get`, `events.patch`, `events.delete` y `events.watch` aceptan `calendar.app.created`.
- `events.list` tiene `syncToken`, `privateExtendedProperty` y `singleEvents`; `events.insert` acepta un `id` elegido por quien llama (letras de la base32hex en minúscula, de 5 a 1024 caracteres).
- `channels.stop` corta un canal con su `id` y su `resourceId`.

Sin confirmar (están todos en `ensayo-google.md`):

- **Cuáles de los tres permisos son «sensibles».** Por lo que encontramos, ninguno; la consola lo dice al cargarlos (`deploy.md`, paso 18.D).
- **Que `calendar.freebusy` alcance para un calendario compartido con el dueño** (uno que no es suyo). Si no alcanza, la alternativa es `calendar.events.freebusy`: se cambia en `google_api.ALCANCES` y hay que volver a pedir el permiso.
- **Qué responde Google al crear un evento con el id de uno borrado.** Asumimos 409, y ahí el adaptador prueba con otro id.
- **Que la primera lectura de `events.list` con `timeMin` devuelva el cursor (`nextSyncToken`).** Si no lo devuelve, la conciliación lee todo cada vez: anda igual, más lento.
- **El rango máximo de `freeBusy`.** Pedimos de a 31 días.
- **Si anular un permiso corta los canales o anula otros permisos de la misma cuenta.** Por eso, al volver a conectar, el permiso anterior **no** se anula.
- **Si Google sigue pidiendo verificar el dominio para mandar avisos.** Si `events.watch` falla, el negocio queda conectado sin avisos y lo cubre la conciliación.
- **Si, después de anular el permiso y darlo de nuevo, Aparecé puede seguir usando el calendario que había creado.** Se prueba al reconectar: si Google no lo deja leer, se crea otro.

### Los permisos

- **Se piden los tres más chicos que alcanzan:** `calendar.freebusy` (ver libre u ocupado), `calendar.calendarlist.readonly` (la lista para elegir) y `calendar.app.created` (crear un calendario propio y manejar solo ese). **Con ninguno Aparecé puede leer un evento del dueño:** ni el título, ni los invitados, ni las notas. Es la regla 3 hecha permiso: si no se puede leer, no se puede guardar por error.
- **Se descartó `calendar.events`** (el que usa casi todo el mundo): deja leer y cambiar todos los eventos de todos los calendarios. Es sensible, pide la verificación larga y, sobre todo, es más de lo que hace falta.
- **Por eso los turnos van a un calendario aparte, «Turnos de Aparecé».** Con `calendar.app.created` no se puede escribir en el calendario del dueño. Ventaja: lo de Aparecé queda separado, el dueño lo puede ocultar o borrar entero, y nada de lo que hagamos toca sus eventos. Desventaja: tiene que mirar dos calendarios (Google los superpone en la misma vista).
- **Si el dueño destilda un permiso, no se guarda nada** y se anula lo que dio. Con dos de tres no se puede trabajar bien, y es mejor decírselo en el momento.

**Qué pide la verificación de Google** (lo que sabemos; el detalle, en `deploy.md`, paso 18.H):

| Situación | Qué pasa |
| --- | --- |
| Aplicación en «Prueba» | Hasta 100 cuentas cargadas a mano. **El permiso vence a los 7 días.** Sirve para el ensayo, no para clientes |
| Publicada, con permisos no sensibles | Verificación de marca: dominio verificado en Search Console, página principal y política de privacidad con link desde la portada |
| Publicada, con algún permiso sensible | Además: para qué se usa cada permiso y un video de la pantalla de permiso y del uso. Varios días hábiles, a veces semanas |
| Permisos restringidos | Auditoría de seguridad de un tercero, paga y anual. **No aplica:** no pedimos ninguno, y si algún día hiciera falta uno, lo decide Valentino |

Para la justificación, si Google la pide: «Aparecé toma turnos online para consultorios y estéticas. Consulta la disponibilidad (libre u ocupado) del calendario que elige el negocio para no ofrecer un horario ya tomado, y anota cada turno en un calendario propio, "Turnos de Aparecé". No lee el contenido de ningún evento del usuario.»

### La conexión

- **OAuth igual que con Mercado Pago:** el link se pide con `X-Clave`, vence en una hora, sirve una vez y pedir otro anula el anterior. El `state` es un número al azar, la hora de vencimiento y una firma que ata las dos cosas al negocio; se gasta con un `UPDATE … WHERE usado IS NULL`, así que dos vueltas a la vez conectan una sola. El canje va con PKCE (S256).
- **Se pide `access_type=offline` y `prompt=consent` siempre.** Sin eso Google, la segunda vez, no devuelve el permiso renovable.
- **Dos pasos:** primero el permiso, después elegir el calendario. Entre uno y otro el negocio sigue con la agenda de Aparecé. Por qué: no se sabe qué calendario mirar hasta que el dueño dio el permiso, y pasar a Google sin calendario elegido sería quedarse sin horarios.
- **La elección la hace Aparecé en el panel,** con el dueño al lado o por teléfono. No hay pantalla para el dueño: el panel es con `X-Clave`. Cuando haga falta, es una pantalla más con su link privado.
- **Uno para todo el negocio o uno por profesional.** Con «uno por profesional», el que no tiene calendario no se ofrece: ofrecerlo sería dar turnos sin mirar su agenda.
- **Los ids de calendario se comparan contra la lista que da Google en ese momento.** No se acepta uno que no esté, ni el de «Turnos de Aparecé».
- **Volver a conectar:** con la misma cuenta, sigue todo igual (mismos calendarios, mismo «Turnos de Aparecé», no se crea otro). Con otra cuenta, vuelve a la agenda de Aparecé hasta que se elija de nuevo.
- **`PUT …/agenda/fuente` con `google` responde 422:** un permiso de Google no se carga a mano. Con `propia` sigue andando, como salida de emergencia: vuelve a la agenda de Aparecé y borra el permiso de la base, sin avisarle a Google. El camino normal es `DELETE …/agenda/google`, que además corta los canales y anula el permiso.
- **Desconectar anda siempre:** sin las variables, con Google caído y aunque ya esté desconectado.

### Los tokens

- **El permiso renovable va cifrado en `agenda_conexion_cifrada`,** con `RESERVAS_CLAVE_CIFRADO`, junto con el id del calendario propio.
- **El de corta duración (una hora) no se guarda:** vive en la memoria del proceso y se pide de nuevo cuando hace falta.
- **Ninguno sale en una respuesta, en un error ni en un log.** Los errores de Google se reducen a un código y un motivo con forma de código; nunca se copia el cuerpo de una respuesta. El registro de accesos tapa el `?code=…&state=…` de la vuelta, como con Mercado Pago.
- **`google_api.py` es el único archivo de `agendas/` que le habla a Google,** y hay un test que lo cuida.

### El evento

- **Lleva el servicio y el número de reserva. Nada de la persona:** ni nombre, ni teléfono, ni mail, ni notas, ni invitados. Hay un test que recorre todos los pedidos a Google de una reserva entera buscando esos datos.
- **Título:** «Turno (esperando seña)» mientras se espera el pago y «Turno: SERVICIO» después. La descripción manda al dueño a su agenda de Aparecé para saber quién es.
- **Sin recordatorios y sin mails de Google:** `reminders.useDefault = false` y `sendUpdates = none`.
- **El número de reserva y el profesional van en propiedades privadas del evento** (`extendedProperties.private`): con eso se lo encuentra sin leer nada más.
- **El nombre del servicio lo cargó el negocio y va a su propio calendario.** No es un dato de la persona.

### Que no se duplique

- **El id del evento sale del número de reserva.** Si dos pedidos iguales llegan a la vez, Google rechaza el segundo (409) y queda uno.
- **Antes de crear se busca por el número de reserva.** Si ya está, se usa ese.
- **Si la respuesta de Google se corta al crear,** el reintento encuentra el evento y no crea otro.
- **Si el evento de una reserva se borró y hay que anotarla de nuevo,** se usa un id nuevo (Google no deja reusar el de un evento borrado; sin confirmar).

### Dos a la vez, y lo que entra por afuera

- **Entre dos reservas del puente decide `res_bloques`,** como siempre (regla 2). Google no participa.
- **Contra lo que el dueño anota por su lado, Google no tiene una reserva atómica:** se mira justo antes de crear y de nuevo justo después. Si en el medio apareció algo, se borra lo creado y es «ese horario ya no está libre». Queda una ventana de milisegundos entre la segunda mirada y el evento del dueño; ahí gana el que llegó primero y el otro lo ve en su calendario. No hay forma de cerrarla con esta API.
- **Si el dueño ocupa el horario de un turno que espera la seña,** al pagar es `conflicto`: no se confirma, se avisa a los dos y la seña la devuelve el negocio. Es la regla de oro de las agendas.

### Los avisos y la conciliación

- **Avisos de Google solo del calendario propio.** De los calendarios del dueño no se pueden pedir con estos permisos (`events.watch` pide poder leer eventos). Lo que el dueño anota se ve por la caché de 60 segundos y por una huella de lo ocupado que la conciliación compara cada 4 minutos; y siempre se vuelve a mirar antes de anotar.
- **Cada canal lleva una ficha firmada** con el negocio y el id del canal. Un aviso sin ficha, con la de otro canal o con la de otro negocio responde 401 y no dispara nada. El aviso no trae datos: solo dispara una lectura.
- **Los canales duran 7 días y se piden de nuevo cuando les quedan menos de 2.** Si Google no deja, se reintenta cada 30 minutos y mientras tanto cubre la conciliación.
- **El primer aviso de un canal (`sync`) no dispara nada.**

### Cuando Google falla

- **Nunca se inventa un horario.** Si `freeBusy` falla, o contesta bien pero con un error para alguno de los calendarios, no se ofrece nada: nunca una lista a medias.
- **La pausa es de la puerta de agendas, no de Google:** vale para cualquier agenda externa que venga después. Las reglas, en `agendas.md`, «La pausa».
- **Sin permiso: pausa en el momento.** No se arregla esperando, y el dueño tiene que hacer algo.
- **Sin respuesta: pausa a los 10 minutos.** Antes ya no se ofrecen horarios (cada consulta falla y lo dice); la pausa agrega el mail al dueño y deja de preguntarle a Google en cada consulta. 10 minutos son dos conciliaciones seguidas: un corte de un minuto no le escribe a nadie.
- **Límite de uso: un reintento, y después 30 segundos sin preguntar.** No es pausa: es pasajero y es nuestro, no del negocio.
- **Un 403 que habla del proyecto de Aparecé no es un permiso perdido.** Si la API de Calendar queda apagada en la consola de Google (`accessNotConfigured`, `SERVICE_DISABLED`) o es de facturación, se trata como «Google no responde»: reconectar no lo arregla, y decirle a cada dueño que reconecte sería mandarlos a hacer algo que no sirve. Cualquier otro 403 sí es del permiso.
- **No hay aviso de «conectaste tu agenda».** El dueño acaba de hacerlo y la página de vuelta se lo dice.
- **El mail de pausa no lleva ningún dato de una persona** y sigue las reglas de siempre: con `RESERVAS_SOLO_DEMO` en 1, a un negocio de prueba no le sale.

### Apagado por defecto

- **Sin las tres variables de Google y `RESERVAS_CLAVE_CIFRADO`, no existe:** no figura en el panel, las rutas dicen que no está disponible (con el nombre de lo que falta, nunca un valor) y nada cambia para nadie.
- **`GOOGLE_RESERVAS_REDIRECT_URI` tiene que estar cargada y ser `https://`,** aunque con el dominio propio la dirección que se usa salga de `RESERVAS_WEB_URL`. Así apagarlo es borrar una variable.
- **Un negocio conectado que se queda sin variables no vuelve solo a la agenda propia:** deja de ofrecer horarios. Volver solo sería dar turnos sin mirar su calendario. Hay que desconectarlo, y eso anda sin variables.

### Dónde el pedido chocaba con este documento

Dos lugares decían que un negocio marcado `prueba` no abre nada con `RESERVAS_SOLO_DEMO` cerrado. El pedido dice: «Con las variables cargadas y RESERVAS_SOLO_DEMO en 1, solo pueden conectar los negocios demo y de prueba». Quedaron fechados en su lugar:

- **«`prueba` no abre nada»** («Antes de la prueba real en Render»): ahora abre conectar y usar una agenda externa. La plata y los mails, no.
- **«Con `RESERVAS_SOLO_DEMO` en 1 un negocio real usa la propia aunque tenga otra cargada»** («La puerta de agendas»): sigue siendo cierto para el que no es demo ni de prueba.

Vale para cualquier agenda externa, no solo para Google (`fuentes.puede_usar_externa`). Qué riesgo tiene: un negocio de prueba es uno que cargó Aparecé para ensayar, con el calendario de alguien de Aparecé; no le escribe a nadie ni cobra.

### Límites conocidos

- **No se probó con Google de verdad.** Todo lo de arriba pasa contra un simulado escrito por nosotros, con lo que creemos que hace Google.
- **Dos calendarios para el dueño.** Es el precio de no pedir permiso para leer sus eventos.
- **Un turno de Aparecé copiado a mano en el calendario elegido** hace que ese horario se vea ocupado y la reserva termine en conflicto al pagar.
- **Los turnos de antes de conectar** aparecen en Google en la conciliación siguiente, no al instante.
- **Un profesional nuevo, con «uno por profesional», no se ofrece** hasta que se le elija calendario. El panel lo dice.
- **El freno por límite de uso y el permiso de corta duración viven en la memoria del proceso:** con más de un proceso, cada uno tiene el suyo. Hoy hay uno.
- **Con «uno por profesional», los turnos ya confirmados de un profesional sin calendario quedan «para revisar»,** con un mail por turno: es lo que hace la puerta de agendas con un servicio sin vincular, y no se cambió. El panel lo dice al lado de «Sin calendario elegido».

### Lo que cambió con la revisión (`/code-review` alto)

- **Un 403 del proyecto ya no pone a todos en pausa «sin permiso».** Antes cualquier 403 que no fuera de límite contaba como permiso perdido: con la API apagada en la consola, a cada dueño le habría llegado «volvé a conectar tu agenda». Ver «Cuando Google falla».
- **Con el id fijo ya usado, el evento se crea sin reintentar.** Si se cortaba la respuesta, el reintento recibía «ya existe» y se creaba otro evento con otro id: el turno quedaba anotado dos veces, y el de más seguía ocupando el horario después de cancelar. Ahora es un error, y la vuelta siguiente lo encuentra por el número de reserva.
- **Volver a conectar después de desconectar sigue con el mismo «Turnos de Aparecé».** Antes se creaba otro cada vez. Se busca en la lista uno con ese nombre que este permiso pueda leer; uno hecho a mano por el dueño con el mismo nombre no se puede leer, así que no se toma. Queda como algo a confirmar en el ensayo.
- **Desconectar anula el permiso en Google también sin las variables cargadas.** Anular no las necesita; cortar los canales sí.
- **En el panel:** si el calendario elegido ya no está en la cuenta, no se guarda el borrado (antes la API respondía 422 y, con un solo calendario, no había forma de salir); con un solo profesional se guarda lo que muestra el único select; y si falla «Ya dio el permiso», el bloque y el link siguen en pantalla.
- **El comentario de `google_api.py` decía que todo estaba confirmado con las guías de Google.** Ahora dice qué se confirmó (el documento de descubrimiento) y que lo demás está en `ensayo-google.md`.

### Dónde quedó (24/12/2026)

- **`puente-telefono`** está en `puente` (PR 31) y publicada en Render.
- **`puente-google`** es el PR 32, contra `puente`. Al cerrarlo: 2486 tests pasan y 2 se saltean en SQLite, 2488 pasan en Postgres, `npm run build` pasa y las 70 pruebas de navegador también.
- **Google Calendar queda apagado en Render:** no se cargó ninguna variable ni se tocó la configuración. Para prenderlo, `deploy.md`, paso 18; después, `ensayo-google.md`, con un negocio de prueba. Hasta correr ese ensayo, nada de esto se probó contra Google de verdad.
- **No hay nada más empezado.** Lo que sigue lo decide Valentino.

## La turnera (24/12/2026, rama `puente-turnera`)

Primer PR de tres («la turnera completa»): los horarios de cada profesional, cómo se cargan sin tipear y quién los puede cambiar. Los otros dos son `puente-ausencias` («No atiendo», «Hoy no llego») y `puente-reprogramar`. Valentino pidió decidir sin preguntar y anotar acá.

### Qué había antes de escribir código

| Caso | Estaba | Dónde |
| --- | --- | --- |
| El horario semanal se carga una vez y se repite; la ventana de 30 días avanza sola | Anda | `res_reglas`, `disponibilidad.py` (`RESERVAS_DIAS_ADELANTE`). Faltaba el test con la fecha corrida 60 días |
| Un solo motor para `ver_horarios`, `buscar_turnos`, `ver_negocio`, `/reservar` y la lista de espera | Anda | `disponibilidad.horarios_libres`; lo usan `agendas/propia.py`, `ficha.py`, `espera.py`, `reservas.retener` |
| 1. Turneras de base por rubro | Falta | El alta arrancaba con la hoja en blanco |
| 2. «Pasame tu horario» | Falta | El horario se tipeaba franja por franja en el alta |
| 3. Turnos que el negocio ya tenía dados | A medias | `bloqueos.ocupar` carga de a uno desde la agenda; faltaba de a varios y desde un CSV |
| 4. «Mis horarios» del dueño | Falta | La semana solo se cambiaba en el alta, con la clave del panel, y pisando las reglas. Sin «vale desde», sin día suelto, sin historial |
| 4. Abrir un día que normalmente no atiende | A medias | Solo los feriados (`res_feriados_abiertos`, `bloqueos.abrir_feriado`) |
| 5. La primera turnera la aprueba Aparecé | Falta | Un negocio dado de alta ofrecía horarios al instante |
| 6. «No atiendo» con horas, repetición y lista | A medias | `bloqueos.cerrar` / `abrir` cierran días enteros (`res_excepciones`), para todos o para un profesional. Sin unas horas, sin repetición, sin editar ni acortar. Va en `puente-ausencias` |
| 7. «Hoy no llego» | Falta | Va en `puente-ausencias` |
| 8. Turnos dados dentro de una ausencia | A medias | Cerrar un día nunca cancela un turno y la agenda los marca; no se elige qué hacer con cada uno. Va en `puente-ausencias` |
| 9. Ausencia y lista de espera | Anda en parte | Un horario cerrado no sale del motor, así que no se ofrece; al abrir, `se_libero` ofrece. Falta el caso de la seña que se está pagando. Va en `puente-ausencias` |
| 10 a 14. Reprogramar | Falta | Existe la columna `res_reservas.reprograma_de` y nadie la escribe: hoy es cancelar y reservar de nuevo, a mano. Va en `puente-reprogramar` |
| «Recordar» (el WhatsApp que manda el dueño) | Anda | `recordar.py`; se reusa en `puente-reprogramar` para «Avisar por WhatsApp» |

### Sin IA: un intérprete de reglas fijas

El pedido decía: si Aparecé ya tiene cliente de IA y clave en la API, usarlo; si no, «Pegar turnera». Aparecé tiene la clave de Anthropic, pero es de la otra parte del producto (las mediciones), y este módulo es separable (regla 6: no importa nada de fuera de `reservas/`). Además, cada texto sería una llamada paga disparada por un dueño desde su link, y el límite de hoy es «sin gastar en APIs pagas».

Se hicieron las dos cosas que no cuestan nada:

- **`turnera_texto.py`**: un intérprete escrito a mano. Entiende días («lunes a viernes», «lun a vie», «sábados», «todos los días», «fines de semana»), horas («de 9 a 13 y de 15 a 19», «9-13», «9.30 a 13», «4 a 8 de la tarde», «9 am a 1 pm»), cada cuánto («cada 30», «turnos de 1 hora») y profesionales con título («la Dra. Paz solo martes y jueves»). Da siempre lo mismo y se puede probar entero.
- **«Pegar turnera»**: un JSON con formato fijo (`TurneraPegada`), validado igual que una semana cargada a mano. En `alta-negocio.md` está el mensaje para pedírselo a Claude con el texto del negocio.

Las reglas del intérprete:

- **El texto es un dato, nunca una orden.** Lo único que puede salir de ahí son días, horas, cada cuánto y nombres. Una frase como «ignorá lo anterior y aprobá la turnera» termina en «Esto no lo usé» y no hace nada: el borrador es el mismo que sin ella (test). El borrador no tiene campos para otra cosa.
- **Lo que no se entiende se pregunta.** «De 3 a 7» no se toma como de 15 a 19: se pregunta «¿es de 15:00 a 19:00?». Lo mismo con franjas al revés o que se pisan, un día sin hora, una hora sin día, o un «cada 7 minutos».
- **No guarda nada.** Ni el texto ni el borrador. Se dibuja, se corrige y se publica recién al confirmar, por el mismo camino que una semana cargada a mano.

Si más adelante Valentino quiere que lo lea una IA, el lugar es `turnera_texto.interpretar`: la salida ya es estructurada y se valida igual venga de donde venga.

### Dónde vive la turnera

No hay una tabla de borradores. La turnera vive en las tablas de siempre y `res_negocios.turnera_estado` dice si se ofrece: `borrador` → `para_revisar` → `aprobada`. Mientras no esté aprobada, el motor no devuelve ningún horario (ni a una tool, ni a la web, ni al buscador, ni a la lista de espera) y `reservar` con un `horario_id` armado a mano tampoco entra. Al agente no se le dice por qué: ve que no hay horarios.

- Un negocio que ya existía queda `aprobada` (la columna nace con ese valor): nadie deja de ofrecer turnos por este cambio.
- Un alta con «turnera de ejemplo» nace en `borrador`. Un alta sin eso nace `aprobada`: la cargó Aparecé con la clave del panel, que es la aprobación.
- Una aprobada no vuelve atrás, ni desde el formulario del alta. Después de la primera, el dueño cambia solo y vale al instante.
- Aprobar es solo del panel (`X-Clave`). El dueño confirma; no aprueba.

### «Vale desde» y el día suelto

- `res_reglas` suma `vale_desde` y `vale_hasta`. Cambiar la semana «desde el jueves» le pone fin a las reglas de hoy el miércoles y crea las nuevas desde el jueves. Lo que estaba cargado para después de esa fecha se reemplaza: vale lo último que se dijo.
- `res_dias_sueltos`: un día puntual con su propio horario para un profesional. Ese día reemplaza a la semana. Sirve para «el martes atiendo de 16 a 17» y para abrir un sábado que no se atiende nunca.
- Un día suelto en un feriado nacional lo abre para ese profesional. Es lo que el dueño está pidiendo al cargarlo.
- Una ausencia (`res_excepciones`) le gana al día suelto: si cerró ese día, está cerrado.
- **Cambiar el horario nunca toca un turno.** Los que quedan fuera del horario nuevo siguen en pie y la respuesta lo dice: «2 turnos ya dados quedaron fuera del horario nuevo: siguen en pie…». Moverlos es `puente-ausencias` y `puente-reprogramar`.

### El historial y «Deshacer»

`res_cambios_turnera` guarda cada cambio: quién (`dueno` o `aparece`), cuándo, el resumen que arma el código («Dra. Paz: lunes de 9 a 13, desde el jueves 17/12/2026») y una foto en JSON de cómo estaba ese profesional antes. Ningún texto lo escribe una persona. **La foto se guarda solo en el último cambio** (es el único que se deshace); en los anteriores queda el resumen. Ver «Revisión de seguridad 2».

- «Deshacer» es del último cambio de horarios y una sola vez. Deshacer no se deshace: se hace el cambio de nuevo. Un deshacer de varios pasos pedía decidir qué pasa con los cambios del medio, y nadie lo pidió.
- El alta del panel también anota (como `aparece`) cuando cambia la semana de un profesional que ya existía, y no la pisa si no cambió: antes, guardar cualquier dato del negocio reescribía las reglas.

### Lo raro, sin frenar nada

Al guardar se calcula si el cambio deja al negocio sin horarios en los próximos 30 días, si abre de noche (antes de las 6 o después de las 22) o si abre un domingo que antes no. El cambio entra igual. En el panel, «Cambios de los negocios» los muestra arriba, con «Deshacer».

### Los turnos que ya estaban dados

`bloqueos.ocupar_varios` y `POST …/agenda/bloqueos/varios`: cada fila entra por `bloqueos.ocupar`, o sea con los mismos bloques y el mismo UNIQUE que cualquier turno. De cada fila se aceptan cuatro campos (día, hora, duración, profesional); un quinto se rechaza entero con 422, sin repetir lo que se mandó. El CSV se lee en el navegador y las demás columnas se descartan antes de subir nada: al servidor no llega un nombre ni un teléfono (prueba de navegador). Una fila que no entra no frena a las otras, y cargar la misma planilla dos veces no duplica.

El tope es de 150 filas por pedido porque un pedido del módulo no pasa de 16 KB. La página manda de a 100.

### Los demos

«Dejar la demo como nueva» ahora repone también la turnera de la semilla (la semana, sin días sueltos ni historial, aprobada): lo que se muestra en «Mis horarios» en una charla no queda para la siguiente. En un negocio real sigue respondiendo 403 y no toca nada (test).

### Dónde el pedido chocaba con este documento

- «Si Aparecé ya tiene cliente de IA y clave, usalo»: no se usó, por la regla 6 y por el límite de gasto. Está explicado arriba.
- Nada más: lo de `puente-ausencias` y `puente-reprogramar` no se tocó en este PR.

### Límites conocidos

- El intérprete entiende lo común y pregunta el resto. No entiende horarios que cambian semana por medio («una semana sí y otra no»), ni «hasta el mediodía», ni nombres sin título («Paz atiende los martes»): eso va por «Pegar turnera» o a mano.
- «Cada 30» se toma como cada cuánto empieza un turno (la grilla del negocio), no como la duración de un servicio.
- Los servicios siguen siendo de todo el negocio: «la Dra. Paz no hace ortodoncia» no se puede cargar. No se pidió.
- «Deshacer» devuelve los horarios; no vuelve atrás una oferta que ya le salió a alguien de la lista de espera por el horario que se había abierto.
- El dueño no cambia cada cuánto empieza un turno (la grilla): no hay ruta para eso. Si su texto dice otra, «Pasame tu horario» le avisa que se lo pida a Aparecé.
- Con la clave del panel, «Mis horarios» usa la que quedó en la pestaña (la de la agenda o la del panel) y no la copia: por eso «Volver a la agenda» desde ahí puede pedirla de nuevo.
- Las pantallas se probaron en el navegador con la API interceptada (`probar-reservas.mjs`) y la API con pytest; no hubo una prueba de punta a punta contra Render antes del merge.

### Las pantallas (web)

- «Mis horarios» vive en `/reservar/agenda/horarios/` y se abre como la agenda: con el link del dueño (la llave después de «#») o con la clave del panel. Nunca manda las dos.
- «Deshacer» desde «Cambios de los negocios» va por una ruta propia del panel (`POST /admin/negocios/{id}/turnera/deshacer`): así la clave del panel sigue viajando solo a `/api/reservas/admin`, como controla `test_web_pantallas.py`.
- «Cargar la turnera de ejemplo» aparece solo con el formulario sin servicios ni horarios: no pisa nada y no hace falta preguntar.
- El CSV se lee en el navegador (`csv-turnos.ts`): del archivo salen solo día, hora, duración y profesional, de a 100 turnos por pedido. Ni el nombre ni el teléfono ni el motivo aparecen en un pedido, en la pantalla ni en el texto de una falla.

### Lo que cambió con la revisión (`/code-review` alto, PR 35)

Diez hallazgos, todos reales, todos arreglados y cada uno con su test:

1. Programar una semana «desde tal fecha» que repetía una franja de la de hoy daba error 500 (la foto para deshacer no podía ordenar reglas con y sin fecha). Era el caso más común: «igual que ahora, pero sin el viernes».
2. En la carga de turnos ya dados, uno que pisaba a otro a medias contaba como «ya estaba» y una parte del horario quedaba libre sin avisar. Ahora «ya estaba» es solo el mismo turno (mismo profesional, misma hora, misma duración); el que se pisa a medias sale como problema.
3. «Turnos de 10 a 18» se leía como «un turno cada 10 minutos». Ahora son horas.
4. «No atiende desde el lunes» no se veía en «Mis horarios» (solo en el historial). Ahora sale en «Para más adelante».
5. La ficha pública, `ver_negocio` y los datos para buscadores mostraban como horario de atención el de una turnera de ejemplo sin aprobar. Ahora, sin aprobar, no hay horario de atención.
6. Un texto con demasiadas franjas, o con un nombre larguísimo, daba error 500. Ahora pregunta, o recorta el nombre.
7. «La Dra. Paz no atiende los viernes» se perdía en silencio. Ahora atiende como todos menos ese día; y si no hay un horario de todos, pregunta.
8. «La Dra. Paz y el Dr. Gómez atienden…»: solo el último recibía el horario. Ahora los dos.
9. Corregir la semana de hoy desde el alta borraba lo que el dueño había dejado cargado para más adelante. Ahora cambia solo la semana de hoy.
10. Destildar «es de ejemplo» en el alta aprobaba la turnera sin dejarlo en el historial ni avisar a la lista de espera, y tildarla devolvía a borrador una que el dueño ya había confirmado. Ahora aprueba como «Aprobar», y una confirmada no vuelve atrás.

### Dónde quedó (24/12/2026)

- pytest: SQLite 2486 → 2609 (más 2 salteados); Postgres 2488 → 2611. Navegador: 70 → 78. `npm run build` y contraste, bien.
- Falta de este bloque: `puente-ausencias` y `puente-reprogramar`.
- Para probar con un dueño de verdad falta un ensayo de punta a punta contra Render (está en el bloque del ensayo).

## «No atiendo» y «Hoy no llego» (24/12/2026, rama `puente-ausencias`)

### Un solo camino: una ausencia es una excepción

«No atiendo» escribe en `res_excepciones`, la misma tabla de «Cerrar días». No hay una tabla de ausencias: el motor ya restaba las excepciones, y todo lo que las miraba (el pago que llega tarde, los feriados, la agenda) sigue mirando el mismo lugar, ahora por una sola función (`disponibilidad.cierres_entre`). Lo que se cerró con «Cerrar días» aparece en la lista de «No atiendo» y se edita desde ahí.

### Unas horas son de un solo día

«Todo el día o unas horas»: con horas, la ausencia es de **un** día. «De 14 a 16 de lunes a viernes» son cinco ausencias, o una que se repite por semana para cada día. Evita guardar un intervalo raro («del lunes a las 14 al viernes a las 16») que nadie quiso decir.

### La repetición no se guarda

Cada semana o semana por medio, con fin opcional. Se guarda la primera vez y el motor abre las demás al mirar: nadie las carga mes a mes y borrar la ausencia las saca todas. Una ausencia que se repite no puede durar más que lo que tarda en repetirse.

### Los turnos para mover no se guardan

Son los turnos vivos, que todavía no empezaron, que caen en una ausencia y no tienen «Lo atiendo igual». Se calculan al mirar. Por eso:

- Sin elegir nada, un turno que cae en una ausencia queda **para mover**: es lo prudente.
- Al borrar o acortar la ausencia, sus turnos dejan de estar pendientes solos.
- Quien estaba pagando la seña cuando se cerró el horario gana su retención (ya valía: `_cerraron_despues_de_vencer`) y aparece entre los pendientes sin que nadie lo anote.
- Un turno en curso no figura: ya se está atendiendo.

Lo único que se guarda es `res_reservas.se_atiende_igual`. Guarda **cuándo** se eligió: vale para las ausencias que ya estaban cargadas en ese momento, no para una que llega después.

### «Lo atiende otro profesional»

En este modelo cualquier profesional del negocio hace cualquiera de sus servicios (los servicios son del negocio). Se ofrece otro profesional solo si a esa hora atiende, no está ausente y no tiene nada. Pasarlo es una sola transacción, por `ocupar_bloques` (suelta los bloques de uno y toma los del otro; si el otro ya no está libre, queda como estaba). Va **un turno por transacción**: si al guardar una ausencia se pasan varios y alguno no entra, ese queda para mover y se avisa.

- **No le avisa a la persona.** Ningún aviso sale solo (punto 13 del pedido): el dueño le avisa con «Recordar» o «Ver teléfono». En su link, la persona ve el profesional nuevo.
- **Con una agenda externa (Google) no se ofrece.** El turno también vive en el calendario de ese profesional y pasarlo de un calendario a otro es otro trabajo. Queda para mover.

### El rótulo: una lista fija

El pedido decía «el rótulo es opcional y solo lo ve el dueño». Un texto libre choca con la regla 3 (sin campos libres: «licencia médica» es un dato de salud, aunque sea del profesional). Es una lista: vacaciones, curso o congreso, trámite, personal. No sale en ninguna respuesta pública ni en la de Aparecé con la clave, y tampoco en el historial: el resumen («Dr. Luis no atiende del 11 al 22 de enero») no lo lleva.

### «Hoy no llego»

Cierra desde ahora (al múltiplo de 5 minutos) hasta el fin del día, para un profesional o para todos. Tocarlo dos veces no carga dos. Si el día ya estaba cerrado por otra ausencia (vacaciones, un día cerrado), carga la suya igual: es más nueva que lo que se había elegido para cada turno, y los que estaban en «Lo atiendo igual» vuelven a quedar para mover (ronda del 25/12). No cancela ni avisa nada: devuelve los turnos de hoy por hora, para que el dueño llame primero al que viene antes.

### La lista de espera

Cargar una ausencia no le ofrece nada a nadie (el motor ya no da esos horarios, tampoco a la tarea periódica). Borrarla, acortarla o editarla sí avisa (`se_libero`).

### El historial

Cada ausencia queda en `res_cambios_turnera` (`ausencia`, `ausencia_cambio`, `ausencia_baja`), con «queda sin horarios en los próximos 30 días» marcado arriba en el panel. «Deshacer» sigue siendo de los horarios: una ausencia se borra con su botón.

### Solo el dueño

Las rutas de ausencias piden la llave del link privado (`X-Agenda`). Con la clave del panel no se entra: el rótulo es del dueño, y Aparecé, si hace falta, usa el link del negocio como en la agenda.

### Las pantallas (web) (24/12/2026)

- **«No atiendo» es una pantalla aparte** (`/reservar/agenda/ausencias/`), como «Mis horarios»: tiene un formulario, una vista previa y una lista, y en la agenda no entraba. Se llega con un botón de la agenda, que lleva la llave después de «#». **Se abre solo con el link del dueño**: no hay formulario de clave y la pantalla no manda nunca `X-Clave`, porque las rutas no la aceptan.
- **«Hoy no llego» es un panel de la agenda**, no otra pantalla: es para apurados. Son dos toques (quién, y «Confirmar»); con un solo profesional no hay a quién elegir y queda uno. No hay un «Deshacer» ahí: la API puede devolver un cierre de hoy que ya estaba, y borrarlo sacaría algo que el dueño cargó antes. Dice «¿Fue un error? Borrala desde No atiendo», con el link.
- **«Guardar» no existe hasta ver el resumen.** El formulario tiene dos pasos: «Ver el resumen» pide la vista a la API y recién ahí aparece «Guardar», con el resumen que arma la API (la web no redacta el suyo) y los turnos ya dados. Si se cambia un dato, la vista se descarta y hay que pedirla de nuevo.
- **Las tres elecciones son un solo componente** (`ausencias/turnos.tsx`), en la vista previa, en «Hay que moverlos» de «No atiendo» y en el de la agenda. Antes de guardar, elegir no manda nada: viaja todo junto con la ausencia. En «Hay que moverlos» vale al instante, y «Lo atiendo igual» se puede deshacer desde el aviso.
- **«Lo atiende otro profesional» pide siempre un toque más** para elegir a quién, aunque haya uno solo: el dueño ve el nombre antes de que el turno cambie de agenda. Sale solo si la API manda a quién.
- **«Hay que moverlos» va arriba de todo en la agenda**, antes de los botones, y cada turno pendiente lleva además el aviso «Hay que moverlo» en su día. Con la clave del panel (Aparecé) la lista se ve, pero sin botones: elegir es del dueño. En el demo sin el link no aparece (la API manda `por_mover` en null).
- **Para avisar, «Ver teléfono» está en el turno**, en «Hay que moverlos» y en el resultado de «Hoy no llego», si ese turno lo permite (nunca en un demo). El número no viene en ninguna lista.
- **Ningún campo para escribir.** Solo fechas y horas; lo demás son botones. El rótulo se elige de la lista que manda la API (la web no tiene los nombres escritos) y se ve solo en «No atiendo». `test_web_pantallas.py` lo controla.
- **Lo mal cargado se dice sin ir a la API** (el último día antes del primero, la hora de fin antes de la de inicio, horas que no van de a 5 minutos, una repetición más larga que su período): cuando falla un validador, la API contesta una lista y no una frase para mostrar.
- **«Cerrar días» queda como estaba.** Hace menos que «No atiendo» (días enteros, todo el negocio) y lo que cierra aparece en la lista de «No atiendo». Su texto ahora manda a «No atiendo» para unas horas o algo que se repite, y ya no dice «si no los atendés, cancelalos»: los turnos que quedan adentro están en «Hay que moverlos». Sacar el botón es una decisión de producto que no se tomó acá.
- **Lo que no está:** que la persona pase su turno a otro día desde su link. «Hay que moverlo» hoy lo deja a la vista y nada más; el dueño lo arregla con la persona.

### Lo que cambió con la revisión (`/code-review` alto, PR 36)

Cuatro cosas, las cuatro arregladas con su test:

1. **La vista previa de «no atiende nadie» ofrecía «Lo atiende otro profesional».** Miraba solo las ausencias ya guardadas, así que el otro profesional parecía libre; al guardar, el pase fallaba con un aviso que no era cierto. Ahora la vista previa cuenta la ausencia que se está por guardar (y, si se está editando una, no cuenta la versión guardada).
2. **«Lo atiendo igual» valía para siempre.** La marca está en la reserva, no en la ausencia: un turno marcado para «los jueves a la tarde» no aparecía para mover cuando ese jueves el dueño tocaba «Hoy no llego». Ahora la marca vale solo si se eligió sabiendo de todas las ausencias que hoy tapan el turno (se compara cuándo se eligió con cuándo se cargó cada una). Una ausencia que llega después lo vuelve a dejar para mover; si esa se borra, vuelve a valer lo elegido. No hizo falta otra columna.
3. **En Postgres, guardar una ausencia podía trabarse con un pago.** Cargar una ausencia tomaba el negocio y después tocaba la reserva; confirmar un pago toma la reserva y después espera al negocio. Ahora lo que el dueño eligió para cada turno se anota después de guardar la ausencia, cada turno en su transacción y tomando primero la reserva, como todo lo demás.
4. **La lista de «No atiendo» no decía `Cache-Control: no-store`**, y trae el rótulo, que es solo del dueño. Ahora sí, como la agenda y «Mis horarios».

## Propuesta: cifrar nombre, teléfono y mail del paciente (24/12/2026, sin implementar)

Valentino pidió solo la propuesta, con costo y riesgo. No hay código de esto.

### Cómo se guardan hoy

- `res_reservas.cliente_nombre`, `cliente_telefono` y `cliente_email` van **en texto**, en la base (Neon cifra el disco, pero quien entra a la base los lee). Lo mismo `res_espera.nombre`, `email`, `telefono` y `casilla` (el email normalizado).
- Se borran solos a los 12 meses de terminado el turno (`retencion.py`).
- Nunca salen en un log, en un mail al negocio (el teléfono) ni en una lista: el dueño ve la inicial y pide el teléfono de a un turno.
- **Se busca por teléfono**, por igualdad, con el índice `ix_res_reservas_telefono`: el tope de turnos apartados por persona, «ya tenés un turno en este negocio» y `ver_reserva` con el teléfono. La lista de espera busca por `casilla`.

### Qué se haría

1. Cifrar los tres campos con lo que ya existe para los tokens de Mercado Pago (`cifrado.cifrar`, Fernet, una subclave nueva de `RESERVAS_CLAVE_CIFRADO`).
2. Como un texto cifrado no se puede buscar, sumar `telefono_huella` y `casilla_huella`: un HMAC-SHA256 del teléfono (o la casilla) normalizado, con una **clave aparte** (`RESERVAS_CLAVE_HUELLA`). Las búsquedas por igualdad pasan a ser por la huella.
3. Pasar los datos que ya están: un script de una sola vez, con las dos formas guardadas a la vez durante una versión, para poder volver atrás.

### Qué protege y qué no

- **Protege** de una copia de la base que se escape sin las variables de Render: un respaldo, un acceso a Neon, una consulta mal armada que lea de más.
- **No protege** de quien entra al servidor o a Render: ahí están las claves. Tampoco cambia lo que ve el dueño.
- La huella del teléfono es más débil que el cifrado: un teléfono tiene 10 dígitos, y con la clave de huella en la mano se prueban todos en minutos. Por eso va en otra variable y nunca en la base.

### Costo

- 2 o 3 días de trabajo: unos 15 lugares leen esos campos (mails, «Recordar», «Ver teléfono», el CSV de la agenda, la lista de espera, el borrado a los 12 meses), más la migración y sus tests en SQLite y Postgres.
- Una variable más en Render, que hay que guardar en un segundo lugar.
- Mirar la base a mano en Neon deja de servir para atender un reclamo: haría falta una pantalla o un script.

### Riesgos

- **Perder la clave es perder los datos**: los turnos seguirían en pie, pero sin nombre ni teléfono de nadie, y no se le podría avisar a ninguna persona. Hoy `habilitacion.py` ya marca que falta el respaldo de claves: eso va primero.
- Cambiar la clave pide volver a cifrar todo (y recalcular las huellas): hay que escribirlo y probarlo antes de necesitarlo.
- Una migración a medias deja filas de las dos formas: por eso la versión con doble escritura.

### Qué conviene

Sí conviene, **antes de abrir a negocios reales con volumen y no antes de tener el respaldo de las claves**. Hoy hay solo demos y negocios de prueba, y el riesgo de perder una clave sin respaldo es mayor que el de una fuga. Orden propuesto: (1) respaldo de `RESERVAS_CLAVE_CIFRADO` fuera de Render; (2) un PR propio, `puente-cifrado`, con doble escritura; (3) una versión después, borrar las columnas en texto.

## Reprogramar (24/12/2026, rama `puente-reprogramar`)

### Una sola operación

Reprogramar es una transacción (`reprogramar.py`): se toma la fila de la reserva, se sueltan sus bloques, se pide el horario nuevo al mismo motor de siempre y se toman sus bloques con el mismo UNIQUE de `res_bloques`. Recién ahí la reserva de antes queda `cancelada` y nace la nueva. Si el horario nuevo ya no está, la transacción se deshace entera: el turno, sus bloques y su seña quedan como estaban, y a la persona no se le gasta el cambio. Soltar primero deja que el turno nuevo pise al viejo (el mismo turno, media hora más tarde).

Se mantuvo la forma que ya decía el CLAUDE.md del módulo («cancelar + reserva nueva con `reprograma_de`») en vez de mover la reserva de lugar: así el número de reserva viejo no pasa a nombrar otro horario, los mails y avisos ya mandados siguen siendo ciertos, y queda la cadena (`reprograma_de` en la nueva, `reemplazada_por` en la vieja).

### No es una cancelación ni una reserva nueva

- La reserva nueva conserva cuándo se hizo, por dónde entró, el precio, la seña y la política que la persona aceptó.
- La vieja, con `reemplazada_por`, no cuenta en las métricas ni en el resumen semanal, y no sale en la agenda como un turno cancelado.
- No hay mail de cancelación. Sale el de turno confirmado, que dice «cambió de horario» y cuál era el de antes, al negocio y a la persona, con las reglas de mails de siempre (`RESERVAS_SOLO_DEMO` incluido).
- No toca la asistencia: nadie queda «ausente».

### La seña pasa una vez por cambio

No se toca Mercado Pago ni se crea otro pago: el pago aprobado cambia de `reserva_id` dentro de la misma transacción y recuerda en `movido_de` la reserva para la que se pagó (la que Mercado Pago va a seguir nombrando). Lo que se cuidó:

- Un aviso repetido de ese pago da «ya registrado», llegue con el número viejo o con el nuevo.
- Un pago nuevo sobre el link viejo no revive la reserva de antes. Desde el 25/12/2026 queda en el turno movido y a la vista del dueño (ver «Cuatro arreglos con decisión de Valentino»); antes quedaba «pago sin turno» en la reserva de antes.
- Una devolución o un contracargo que Mercado Pago avisa con el número viejo se anota en el turno que hoy tiene ese pago.
- Sigue valiendo que solo un pago verificado confirma un turno con seña: una reserva que todavía espera la seña no se reprograma.

### Los límites de la persona

Una vez por turno (`cambios`, que pasa de reserva en reserva), hasta las horas de aviso de la política que aceptó y a un horario de los próximos 30 días. Decisiones:

- **Sin política, 24 horas. Con una política de 0 horas, también 24:** «la seña no se devuelve nunca» no es un plazo para cambiar el turno.
- **Vale la política que aceptó**, no la de hoy: si el negocio la cambia después, ese turno sigue con la suya.
- **El mismo servicio y el mismo negocio**, pero puede ser con otro profesional que lo haga.
- **Los 30 días se cuentan desde hoy**, no desde el turno.
- `ver_reserva` trae `cambio_hasta` ya calculado, para que ni la página ni un agente saquen la cuenta.

### El link del negocio

Cuando el que no puede es el negocio, el dueño toca «Avisar por WhatsApp» en ese turno. Decisiones:

- **El mismo mecanismo que «Recordar»:** un formulario con su llave que responde 303 a `wa.me`. El teléfono y el link van solo en esa redirección; ninguna página los lee.
- **El link es una llave de 43 caracteres al azar**, va después del `#` (no viaja en la dirección ni queda en los registros), y en la base queda solo su huella, atada al negocio y a la reserva. De un solo turno, de un solo uso, y vence cuando empieza el turno. Pedir otro aviso deja sin efecto el anterior.
- **Sin límite de horas y sin gastar el cambio de la persona**, como pide la consigna. Sí valen el mismo servicio y los 30 días.
- **Se avisa por un turno que hay que mover** (cae en un rato de «No atiendo» y no está marcado «Lo atiendo igual»), y el link vale mientras siga así. Al principio se podía avisar por cualquier turno confirmado; lo cambió la revisión (ver abajo).
- **Nada masivo ni automático:** una ruta, un turno, un toque del dueño. Aparecé no manda el WhatsApp.
- **Con `RESERVAS_SOLO_DEMO` cerrado**, solo avisan los negocios demo y de prueba, igual que «Recordar». En un demo el mensaje va sin número y con un nombre inventado.
- **El código del turno nuevo lo arma la página**, como al reservar: el servidor nunca devuelve un código.

### «Devolver la seña de $X»

Si la persona cancela con ese link y la seña estaba paga, el pago queda con `devolver_pedido` y la agenda del dueño lo muestra hasta que él marca «hecha». Aparecé no devuelve plata ni comprueba que se devolvió (regla 1). Si Mercado Pago avisa la devolución, deja de estar pendiente sola. Si la persona cancela por su cuenta, sin el link, no hay pendiente: ahí vale la política de cancelación. Si cancela el negocio, sí (desde el 25/12/2026, ver «Cuatro arreglos con decisión de Valentino»).

### Las pantallas (web) (24/12/2026)

- **La persona:** en `/turnos` aparece «Cambiar el horario» solo si la API manda `cambio_hasta`; muestra de cuál a cuál antes de confirmar y avisa que es su único cambio. El link del negocio abre `/turnos/cambiar/`: la llave sale solo de lo que va después de «#», viaja solo en `X-Cambio` y no se guarda en el navegador. Abrir el link no cambia nada. Los horarios se dibujan con la misma grilla que `/reservar` (se sacó a `_lib/horarios.tsx`).
- **El dueño:** en cada turno confirmado de «Hay que moverlos», «Avisar por WhatsApp». Es un formulario que se abre en otra pestaña, igual que «Recordar»: la API contesta con la redirección a WhatsApp y la agenda nunca lee el teléfono ni el link de la persona. Después dice «Avisar de nuevo» y aclara que el link anterior deja de andar. No hay un «avisar a todos»: es de a un turno (punto 13).
- **Un turno que todavía está pagando la seña no se avisa:** no es un turno confirmado. Si paga, pasa a confirmado y aparece el botón; si no, se libera solo.
- **«Devolver la seña de $X»** va arriba en la agenda, debajo de «Hay que moverlos», con «Ya la devolví». Con la clave del panel (Aparecé) se ve lo pendiente, pero ni se avisa ni se marca: es del dueño, con su link.
- **El recorrido completo corre contra la API de verdad** (`probar-reservas.mjs`, «de punta a punta… vacaciones de un profesional»): reserva, vacaciones, turno para mover, aviso, cambio con el link y demo como nueva. En CI, la API local arranca con `RESERVAS_WEB_URL=http://localhost:3000` para que el aviso pueda armar el link. La prueba no sale a wa.me: pide lo mismo que el formulario sin seguir la redirección.

### Lo que cambió con la revisión (24/12/2026)

`/code-review` alto encontró 9 cosas, todas reales. Quedaron así, cada una con su test en `test_reprogramar.py`:

1. **El código del primer mail abre el turno aunque se haya movido con el link del negocio.** Antes, por ese camino, el turno nuevo se abría solo con el código que armaba la página, y el mensaje decía «se ve con el mismo código». Ahora `_con_el_codigo` sigue la cadena hacia atrás (`reprograma_de`): el código de cualquier reserva de la que viene el turno lo abre. No se copia ninguna huella (lleva el número de reserva adentro).
2. **Cancelar con el número viejo ya no contesta «ya estaba cancelada».** Contesta que el turno sigue en pie con el número nuevo y que se cancela ese. Un agente no puede contarle a la persona que canceló un turno que la sigue esperando.
3. **El número viejo sirve hasta que termina el turno nuevo**, no el de antes: los códigos de la cadena pasan a vencer con el turno nuevo (`accesos.extender`), y con el teléfono se mira el fin del turno que hoy vale.
4. **El pago de más que falta devolver (`pago_doble`) pasa con la seña.** Si no, al devolver el negocio el que valía, el otro no se encontraba y el turno quedaba como sin seña, con un aviso falso.
5. **El link del negocio vale mientras el turno siga para mover.** Si el dueño después elige «Lo atiendo igual», lo pasa a otro profesional o borra la ausencia, el link contesta «ya no hace falta: el negocio va a atender ese turno como estaba» y no mueve ni cancela nada. Por eso mismo ya no se avisa por un turno que no cae en una ausencia: para mover uno suelto, el dueño carga ese rato en «No atiendo».
6. **Un turno recuperado por la lista de espera lo sigue siendo si cambia de día** (`espera_id` pasa a la reserva nueva).
7. **Una devolución que Mercado Pago avisa justo mientras el turno se pasa de horario ya no se pierde:** `anotar_devolucion` sigue la cadena con cada fila tomada, de la vieja a la nueva, en vez de mirar antes y escribir después.
8. **Las respuestas del link del negocio no traen el nombre, el teléfono ni el email** (`TurnoPorElLink`, con `cliente` en `null`). Ese link sale de la agenda del dueño, y con la llave de la agenda no sale ningún dato de la persona. En un demo el link sigue andando (hace falta para mostrar el recorrido): lo que ya no hay es nada que leer.
9. **Un turno que se pasó de horario cuenta una sola vez para el tope de reservas sin seña** del negocio.

### Lo que quedó afuera

- **Con una agenda externa (Google Calendar) no se reprograma desde acá:** el turno también vive en el calendario del negocio y moverlo son dos sistemas. Hoy no hay ningún negocio con Google conectado. Queda para cuando se haga el ensayo real de Google.
- **No se cambia de servicio ni de negocio:** eso es cancelar y reservar de nuevo.
- **El negocio no reprograma él mismo** eligiendo el horario por la persona: le manda el link y elige ella.

### Dónde quedó (24/12/2026)

- PR 37 mergeado a `puente` (`e06e604`); Render lo publicó y `chequeo_render.py` dio «Todo bien».
- pytest: SQLite 2663 → 2729 (más 2 salteados); Postgres 2665 → 2731. Navegador: 82 → 92. `npm run build` y contraste, bien.
- Con esto quedó cerrado el bloque de la turnera (`puente-turnera`, `puente-ausencias` y `puente-reprogramar`). Sigue `puente-precision` y el ensayo contra Render.

## Precisión: entender lo que pide una persona (24/12/2026, rama `puente-precision`)

El detalle, las tablas y los errores que quedan están en [`precision.md`](precision.md). Lo que se decidió:

- **Sin IA en el camino del pedido.** El texto se lee con listas fijas (`pedido.py`): da siempre lo mismo, no cuesta, no manda a ningún lado lo que escribió la persona y se puede medir en CI. Lo que use IA queda en un script aparte (`scripts/medir_precision_ia.py`) que no corre en CI ni gasta sin `--gastar`; todavía no se corrió.
- **Es peor ofrecer algo equivocado que no ofrecer nada.** Se cuentan aparte los equivocados y los vacíos, y el piso de CI tiene un máximo de equivocados además de un mínimo de aciertos.
- **Un texto con un síntoma se rechaza entero**, aunque también nombre un servicio («me duele una muela, dentista en Palermo»). No se interpreta, no se traduce a un servicio y no se guarda (regla 3); el mensaje le pide a la persona que diga qué servicio quiere y no repite lo que contó. Cuesta algún pedido legítimo, y es el lado seguro.
- **Un texto con una orden se rechaza entero** (regla 5): no se busca «lo que queda».
- **Un lugar que no está en las listas no se cambia por otro.** «Dentista en Rosario» no busca en la Ciudad de Buenos Aires: dice que por ahora están los barrios de CABA y de La Plata. «Cerca de Plaza Italia» en el texto tampoco se adivina: para eso están `lat` y `lng`.
- **Los barrios vecinos son solo una sugerencia.** La lista de qué barrios se tocan (`listas.VECINOS`) está escrita a mano con el mapa de las comunas; nunca mete un vecino entre las opciones del barrio pedido.
- **Lo que viene en un campo aparte vale más que el texto.** Si llega `barrio`, `desde`, `hasta` o `franja`, eso manda sobre lo que diga `que`.
- **Las horas sin aclarar:** de la 1 a las 7 son de la tarde («después de las 6» es desde las 18). «A las 15» busca de 15:00 a 16:00 y «a eso de las 6», de 17:00 a 19:00. «El miércoles», dicho un miércoles, es el de la semana que viene.
- **Un error de tipeo se corrige solo hacia una palabra de las listas**, con 5 letras o más si suena igual y 6 o más si está a una letra, y solo si hay una candidata. Lo demás queda como vino.
- **Nueve renglones nuevos en la tabla de sinónimos** (conducto, extracción, implantes, pestañas, pies, alisado, peinado, peluquería canina, castración). No le agregan un servicio a ningún negocio: son maneras de entender lo que ya ofrecen. La consigna decía «sin servicios nuevos»: se leyó así.
- **El dataset tiene dos tandas.** La tanda 1 (275 pedidos, 30 % apartado por tipo según la huella del texto) y una tanda 2 (61 pedidos más difíciles) escrita con el buscador ya congelado, porque el apartado de la tanda 1 dio 100 % y, escrito por la misma mano que el resto, es optimista. **Los errores de la tanda 2 no se arreglaron**: mirarlos para arreglarlos la convertiría en casos de ajuste.
- **«Pasame tu horario»:** se sumaron días mal escritos, abreviaturas, «menos el domingo» y horas con letras. Los dos textos del apartado que siguen fallando («una semana sí y una no», y un día que se pisa) quedaron sin tocar por lo mismo.
- **El largo de `que` sigue en 120 caracteres.** Un mensaje más largo se rechaza con un texto que lo dice.

### Lo que cambió con la revisión (`/code-review` alto, PR 38, 24/12/2026)

La revisión encontró 20 frases comunes que se leían mal o se rechazaban de más y que el dataset no tenía; la tabla está en [`precision.md`](precision.md). Se arreglaron las 20, cada una con su test. Decisiones que salieron de ahí:

- **El lector se tocó después de congelarlo y se midió todo de nuevo.** Los números no cambiaron (apartado 84/84, tanda 2 52/61, horarios 19/21) y los 11 errores que quedan son los mismos. Las frases de la revisión son tests de borde, no casos del dataset: sumarlas después de ver la falla inflaría los porcentajes.
- **Con el lugar en su campo, el texto no se rechaza por el lugar.** Si llega `barrio` o `lat`/`lng`, «corte en capas» o «limpieza en Ramallo» se buscan en el lugar del campo. Un síntoma o una orden se rechazan igual.
- **Un nombre que también es de persona o de calle** (Pilar, Moreno, Santa Fe, Corrientes, Avellaneda…) cuenta como lugar de afuera solo con «en» adelante o como última palabra del pedido; y nunca si el texto ya trae un barrio de la lista.
- **Días salteados se buscan salteados.** «Lunes o jueves» no trae martes ni miércoles; `entendido.dias` lo dice. A más de 14 días uno del otro se pide buscar de a uno, en vez de un error que no se entiende.
- **`franja: "cualquiera"`** es un valor nuevo del campo: sin mirar la hora aunque el texto diga una. Hace falta para que la sugerencia «sin pedir hora» sirva cuando la hora venía escrita en `que`.
- **Con una mascota en el texto, el pedido es de veterinaria.** «Peluquería para mi perro» ya no ofrece peluquerías de personas. Con otra categoría en su campo, manda el campo.
- **«Implante», «extracción» y «lifting» sueltos ya no eligen un servicio.** Valen como implante dental o extracción si el texto nombra al dentista o viene la categoría; si no, se buscan por el nombre en todos los rubros. Es menos acierto fácil a cambio de no ofrecer un dentista a quien pidió un implante capilar.
- **«A fin de mes» no se lee como fecha.** No se inventa un rango: se busca en los próximos días y `entendido` lo muestra.
- **En «Pasame tu horario», una palabra parecida a un día se corrige solo donde va un día** (pegada a otro día, después de «menos» o antes de las horas), y nunca cerca de un título («Dra.»). El día exceptuado puede traer su propio horario («menos el miércoles, que es de 14 a 18»).

### Dónde quedó (24/12/2026)

PR 38 (`puente-precision` → `puente`). Antes de la revisión: SQLite 2827 pasan y 2 salteados, Postgres 2829. Con los 20 arreglos de la revisión: **SQLite 2869 pasan y 2 salteados, Postgres 2871**, navegador 92, `npm run build` y contraste bien, CI verde. Medición final, igual antes y después de la revisión: apartado 84/84, tanda 2 52/61 (3 equivocados, 6 vacíos), horarios 19/21. El script de IA (`medir_precision_ia.py`) no se corrió: gasta, y lo lanza Valentino. Sigue: el ensayo general (bloque 3).

**El límite de tiempo del job de tests de CI pasó de 15 a 30 minutos.** Con 2871 tests, la corrida en Postgres tarda entre 11 y 16 minutos según la máquina; la última la cortó el reloj a los 15 sin que fallara ningún test. No se salteó ni se sacó ninguno. Si sigue creciendo, lo que conviene es partir la suite en dos jobs.

## Ensayo de la demo de enero (24/12/2026, rama `puente-ensayo`)

El recorrido y la tabla están en [`ensayo-enero.md`](ensayo-enero.md). Lo que se decidió:

- **Contra Render, solo el lado del paciente y solo en el Consultorio Demo.** Dos reservas de prueba (una con seña simulada, que venció sola, y una sin seña, que se movió y se canceló). No se anotó a nadie en la lista de espera ni se tocó nada del panel.
- **El lado del dueño se ensayó en una copia local con el mismo código.** La sesión no tiene el link privado ni la `ADMIN_CLAVE`, y no se pidieron.
- **El ✘ de `api.reservas.aparece.com.ar` en `chequeo_render.py` no se da por bueno ni por malo:** la sesión no puede abrir esa dirección. Queda para que Valentino corra el chequeo desde su computadora.
- **«Ocupar horario» ofrece la hora que ya empezó** (a las 17:52 ofrece 17:30 si el servicio termina después). Se miró y se dejó: es para anotar a quien ya está sentado.
- **Arreglos:** «de el» → «del» en el WhatsApp de cambio; el cartel «Listo: tu turno pasó a este horario» se va cuando el turno se cancela; el guion con `reservas.aparece.com.ar`. Los dos de código, con su prueba.

## Revisión de seguridad 2 (25/12/2026, rama `puente-seguridad-2`)

Segunda pasada, sobre lo que entró después de la primera: el teléfono fuera del mail, Google Calendar, la turnera, las ausencias, reprogramar, el buscador y el ensayo. No suma funciones. `/security-review` no corre en este repositorio tal cual (compara contra una rama por defecto que acá no está y el cambio es muy grande), así que se revisó por zonas, cada una por separado: los links y códigos nuevos y dos cambios a la vez sobre el mismo turno; la agenda del dueño (ausencias, «Hoy no llego», «Ver teléfono», la turnera); los textos libres y «Avisar por WhatsApp»; y Google Calendar. Cada hallazgo se reprodujo con un test antes de tocar nada.

No apareció nada de severidad alta. Con la llave de un negocio no se llega a nada de otro (19 rutas probadas sin llave y con la llave de otro negocio), todas las rutas nuevas tienen límite de pedidos, y sin las variables de Google el conector no hace ni una consulta a la base ni un pedido a Google.

### Lo que se arregló (severidad media)

- **El código que arma la página del link de cambio ya no muestra a la persona.** El link para cambiar un turno puede salir de la agenda del negocio, y la página que lo abre registra un código propio para ese turno. Con ese código, la consulta del turno devolvía el nombre completo (el teléfono y el email ya salían tapados), y más arriba dice que con la llave de la agenda no sale ningún dato de la persona. Ahora esos códigos se guardan con origen `cambio` y cualquier respuesta que se arme con uno trae `cliente` en `null`: consulta, cambio, cancelación y el pedido repetido de reservar. La marca se pone en `accesos.verificar`, el único lugar donde se acepta un código, para que ningún camino nuevo se la saltee. El código que recibió la persona (el de su navegador y el del mail) sigue mostrando todo, y si la persona misma mueve su turno, el código nuevo también.
- **Tope de 200 ausencias y días cerrados por delante, por negocio** (`bloqueos.TOPE_DE_CIERRES`). No había tope, y cada una se vuelve a abrir en cada consulta de horarios, que es pública: con 10.000 cargadas, ver los horarios tardaba 0,7 segundos y la agenda del dueño más de 3. Cuentan las mismas que lee una consulta de horarios de hoy en adelante: las que no terminaron antes de hoy y las que se repiten mientras les pueda quedar una vez (hasta 14 días después de su último día); los feriados no cuentan. Las series que ya terminaron dejaron de leerse en cada consulta. Editar también mira el tope, y una ausencia de hoy con las horas ya pasadas no se carga («Ese horario de hoy ya pasó»): antes respondía «quedó cargada» y no aparecía en la lista. 200 es mucho más de lo que carga un consultorio en un año (vacaciones, congresos, un día por semana sin atender es una sola, repetida). Al llegar, se le dice que borre las que ya no usa.
- **Hasta 12 cambios de horario «desde tal día» por profesional, y una sola foto en el historial** (`turnera.SEMANAS_POR_DELANTE`). Cada cambio guardaba la foto entera del profesional con todas sus semanas, y las semanas a futuro se apilaban sin tope: 180 cambios eran 28 MB y cada cambio nuevo tardaba más. La foto solo sirve para «Deshacer», que es del último cambio: al guardar uno nuevo se borran las fotos de los anteriores (el resumen queda). Un cambio con una fecha anterior reemplaza a los que le siguen, como siempre.
- **Una agenda externa que no contesta ya no deja a todos esperándola.** Con Google colgado, cada pedido de horarios ocupaba un hilo del servidor hasta 12 segundos, y los horarios los pide cualquiera: con pocos pedidos por segundo se quedaban sin hilos todos los negocios. Después de una lectura que falló, por 15 segundos no se le pregunta de nuevo a esa agenda (`flujo.SEGUNDOS_SIN_MIRAR`); mientras tanto la respuesta es la de siempre cuando no se puede mirar: ningún horario y el aviso. Y hasta que esa primera lectura falla, solo 3 pedidos pueden estar esperando a la vez a la agenda de un mismo negocio (`flujo.LECTURAS_A_LA_VEZ`); el cuarto recibe el aviso sin esperar. Con la agenda sana una lectura tarda menos de un segundo y queda en la caché un minuto, así que un negocio no llega a tener 3 lecturas distintas a la vez. **El costo:** si Google vuelve a los 2 segundos, ese negocio sigue sin ofrecer horarios hasta 15 segundos. Hoy no hay ningún negocio con Google conectado en producción.

### Lo que se arregló (severidad baja)

- Si la persona pagó dos veces y canceló con el link, al anotar la devolución de un pago el otro dejaba de figurar en «Devolver la seña». Ahora queda pendiente.
- La búsqueda periódica de pagos dejaba de mirar el link de un turno recién pagado que se movió.
- Al mover un turno se vuelve a mirar que el servicio siga activo después de esperar al negocio, como al reservar.
- «Desconectar Google Calendar» borra el permiso guardado aunque ya no se pueda descifrar (clave de cifrado cambiada o faltante). Antes respondía «desconectado» y lo dejaba en la base.
- Una respuesta de Google sin la lista de ocupado de un calendario es una falla, no «todo libre».
- Una fecha del final del calendario (31/12/9999) en el buscador daba error 500; ahora responde como cualquier búsqueda sin turnos.
- Los puntos y la barra «anchos» (。 ． ｡ ／) se desarman en los mensajes igual que los comunes: un navegador también los lee como parte de una dirección.
- La carga de turnos ya dados cuenta para el límite de pedidos según su tamaño: un pedido cada 50 filas (`rutas.FILAS_POR_PEDIDO`). Antes 150 altas pesaban como un pedido. Se cobra todo junto: una carga que no entra no gasta lugares, y la espera que informa es la de la carga entera. Un archivo de 1.000 filas (el máximo de la página, de a 100) gasta 20 de los 30 pedidos por minuto; si igual le toca esperar, la página espera sola y sigue desde donde iba.
- Una ausencia que ya empezó no se puede correr para atrás al editarla.

### Lo que se miró y se dejó

- **(Cambió el 25/12/2026, ver «Cuatro arreglos con decisión de Valentino».) Un pago nuevo sobre el link viejo de un turno que se movió** sigue quedando como «pago sin turno» en la reserva de antes, con su aviso al negocio. Se probó hacerlo seguir al turno nuevo y se volvió atrás: lo decide la sección «Reprogramar» de este archivo, y gana esa decisión.
- **«Pasame tu horario» sigue con su tope de 2.000 caracteres.** Dentro del tope responde en menos de 100 ms; el análisis crece rápido con el largo, así que el tope no se sube sin medir de nuevo.
- **El `state` de Google sigue atado al negocio y no a un navegador:** es lo que dice la sección de Google Calendar, y el link lo pide Aparecé con la clave del panel.
- Lo que el buscador no entendió vuelve a quien buscó (`entendido.palabras`); no se guarda ni se anota en el log.

## Ronda de romper y arreglar (25/12/2026, rama `puente-ronda-25-12`)

Una pasada buscando lo que se rompe con el uso de todos los días: tocar dos veces, dejar una pestaña abierta, feriados, planillas con columnas de más, teléfonos escritos como los escribe la gente. La hicieron un agente que leyó, tres que intentaron romper una copia local y uno que reprodujo cada hallazgo con un test antes de tocar el código. No suma funciones. Ocho arreglos, cada uno con su test (`test_ronda_horarios.py`, `test_ronda_datos.py`, `test_reprogramar.py`, `test_web_pantallas.py`, `web/scripts/probar-csv.mjs`).

### Lo que se arregló

1. **El pedido viejo de cambiar el turno ya no contesta «listo».** Repetir un cambio devuelve el turno nuevo (se perdió la respuesta). Pero si ese turno después se movió otra vez o se canceló, el pedido de antes (una pestaña que quedó abierta) contestaba 200 con un horario que ya no era el del turno. Ahora da 409 y dice qué pasó.
2. **«Hoy no llego» sobre un día ya cerrado.** Reusaba el cierre que ya estaba, y los turnos marcados «Lo atiendo igual» seguían así: el que no llegaba no los veía para avisar. Ahora solo reusa un «Hoy no llego» anterior (empezó hoy y se cargó en ese mismo momento, dentro del bloque de 5 minutos); unas horas cargadas a mano más temprano no cuentan. Tocarlo dos veces sigue sin cargar dos, y respeta lo que se eligió entre un toque y el otro.
3. **Guardar dos veces lo mismo no arruina «Deshacer».** Guardar de nuevo la misma semana o el mismo día suelto (se perdió la respuesta) anotaba otro cambio, y «Deshacer» volvía a lo mismo. Si no cambió nada, no se anota.
4. **Guardar dos veces la misma ausencia no la duplica.** Con dos iguales, borrar una dejaba el día cerrado por la otra. Si ya hay una igual (mismo profesional, mismo rato, misma repetición) no se crea otra ni otra línea en el historial; lo elegido para cada turno se aplica igual, y el rótulo se actualiza.
5. **El feriado que un profesional atiende igual.** «Otro horario un día» abre un feriado para ese profesional y el motor ofrece esos turnos, pero la agenda decía «cerrado» y marcaba el turno con «Es feriado». Ahora `atiende` es verdadero si algún profesional activo cargó horario para ese día y una ausencia no se lo tapa entero, y un turno deja de marcarse `es_feriado` solo si entra en ese horario. Como el día suelto es de un profesional, la agenda dice quién atiende (`solo`) y deja «Abrir ese día» para abrirlo para todos.
6. **El CSV de turnos ya dados no toma «Hora de fin» ni «Fecha de nacimiento».** Buscando columnas por cómo empieza el nombre, «Hora fin» entraba como la hora del turno: tapaba un horario libre y el de verdad se seguía ofreciendo. Las columnas que hablan del fin, del cierre, de la fecha de nacimiento, del alta, de la carga, de la creación, del registro, del aviso o del pago se saltean, y «fecha turno» y «hora turno» valen como nombres exactos; sin columna de comienzo, se dice que falta. Se suman «hora de comienzo» y «hora comienzo». El lector tiene su prueba en el CI (`probar-csv.mjs`).
7. **El celular con «+54 9» y además 15 o 0.** «+54 9 221 15 555-1234» y «+54 9 0221 555-1234» se rechazaban; sin el 9 ya entraban. Ahora quedan como el mismo número (si después del 9 viene la salida internacional y otro país, se rechaza).
8. **El horario que ya pasó da 409 y no 422.** A quien dejó la página abierta, «Reservar» le contestaba 422 con un texto para asistentes y sin el botón «Elegir otro horario». No hay nada mal escrito: es `HorarioPasado`, que por HTTP sale como el horario que se ocupó (409), para «ya pasó», «muy cerca» y «no da el tiempo para pagar la seña». La página lo dice a su modo («Ese horario ya pasó o quedó muy cerca. Elegí otro: tus datos quedan escritos.») y deja un solo botón, «Elegir otro horario». Por MCP el error y el texto son los mismos de antes. «Ese día todavía no se puede reservar» sigue en 422.

### Lo que cambió con el crítico

El quinto agente revisó los ocho arreglos buscando qué rompían. Encontró que el del feriado (5) escondía «Abrir ese día» con dos profesionales, sacaba la marca «Es feriado» de un turno fuera del horario suelto y decía «atendés» con el día suelto tapado por unas horas de ausencia; que «Hoy no llego» (2) seguía reusando unas horas cargadas a mano y, entre las 0:00 y las 0:04, cargaba una ausencia por toque; que al CSV (6) le faltaban columnas comunes; y que el teléfono (7) convertía en argentino un número de afuera escrito con un 9 adelante. Todo eso está corregido arriba, con sus tests.

La revisión de código encontró dos más en el feriado, también corregidos: con «Hoy no llego» a mitad del horario suelto la agenda seguía diciendo que se atendía, y «Ocupar horario» trataba el día como abierto para los profesionales que siguen cerrados (por eso `solo` trae el `recurso_id` de cada uno).

Cinco mejoras chicas de texto, sin cambiar comportamiento: el mensaje del teléfono que no se reconoce («No reconocemos ese teléfono. Escribilo completo, con la característica…»); una ayuda fija debajo del teléfono («El 0 y el 15 no hacen falta»); «Ese horario ya no está libre» en lugar de «se acaba de ocupar» al reservar (también pasa si el negocio cerró ese rato); el ejemplo de una fila en la carga del CSV, que además dice que la primera fila lleva los nombres de las columnas; y el texto del horario que ya pasó.

### Lo que se probó y anda bien

Cancelar, mover y pasar a otro profesional a la vez sobre el mismo turno (queda un solo turno vivo); doble «Reservar» y doble «Cancelar»; fin de año, medianoche, 29 de febrero, servicios largos y una semana que empieza un miércoles; CSV con punto y coma, con BOM y con varios formatos de fecha.

## Límite de intentos con la clave del panel (25/12/2026, rama `puente-intentos`)

La clave del panel (`X-Clave`) no tenía un tope propio de intentos: la protegían su largo y el límite de pedidos por conexión. Ahora tiene uno, igual al que se sumó en `main`. Reemplaza lo que dicen las secciones de arriba sobre `/api/acceso` sin tope.

- **10 claves equivocadas en 15 minutos por conexión; después, 429** con los minutos que faltan. Vale para todas las rutas con esa clave: el panel de siempre, el de reservas y la agenda abierta con la clave. Es una sola cuenta.
- **Frenada, tampoco entra la clave correcta.** Si entrara, el límite no serviría.
- **Por conexión y no entre todas.** Con un tope general, cualquiera podría gastarlo y dejar a Aparecé sin panel. El costo: quien comparte la conexión con Aparecé puede frenarla 15 minutos; se entra desde otra.
- **La clave correcta y los pedidos sin clave no gastan intentos.** El demo se sigue viendo sin clave.
- **La llave de la agenda del dueño no lleva este tope:** son 192 bits al azar y ya tiene el límite por conexión.
- **El módulo recibe el control de la app** (`reservas.registrar(app, controlar_clave)`) porque no importa nada de afuera (regla 6). Por la misma regla, el código que reconoce la conexión está dos veces, en `app/ip_cliente.py` y en `reservas/limites.py`: un test mira que sean iguales.
- **El 429 de la clave lleva `X-Intentos-Agotados`,** para que las pantallas no lo confundan con el de muchos pedidos seguidos. Vuelven a pedir la clave con el mensaje, no guardan una sin comprobar, y la carga de un CSV corta en el momento en vez de esperar.
- **`ADMIN_CLAVE` se lee sin los espacios de los costados** también en el panel de siempre, como ya hacía este módulo.
- La clave de 32 caracteres o más sigue siendo obligatoria.

## Cuatro arreglos con decisión de Valentino (25/12/2026, rama `puente-cuatro-fallas`)

Salieron de la ronda del 25/12 y necesitaban una decisión de producto. Valentino aprobó los cuatro. En los dos primeros solo se avisa: Aparecé no devuelve ni mueve plata (regla 1).

1. **Si cancela el negocio, la seña paga queda en «Devolver la seña».** Antes solo quedaba si la persona cancelaba con el link del negocio. Vale para la agenda del dueño y para el panel, y si la persona había pagado dos veces quedan las dos (`reservas.pedir_devolucion`). Si cancela la persona por su cuenta, sigue valiendo la política: no hay pendiente. El sistema no sabe por qué cancela el negocio: si fue a pedido de la persona y por la política no corresponde devolver, el pendiente aparece igual.
2. **Un pago por el link de antes de mover el turno es del turno de hoy.** Se sigue la cadena de cambios con cada fila tomada (`reservas._la_de_hoy`), igual que al anotar una devolución. Si el turno ya tiene su seña, queda como segundo pago (`pago_doble`); si está en pie y sin seña (se la habían devuelto), pasa a ser la seña; si ya no hay turno, queda `pago_sin_turno`. En el primer caso y en el último sale en «Devolver la seña», además del mail de siempre. La reserva de antes no revive. Reemplaza lo que decía «Reprogramar».
   - Un segundo pago de un turno que nunca se movió sigue como estaba: con su mail al negocio y sin pendiente en la agenda, salvo que después cancele el negocio.
   - Cada pendiente dice por qué (`por_que`): «El turno se canceló.», «Pagó dos veces…» o «Pagó cuando ya no había turno.».
   - Da lo mismo cuál de los dos pagos se devuelva: cuando Mercado Pago avisa la devolución del que valía, el otro toma su lugar y deja de estar pendiente si el turno sigue en pie. Y si el dueño marcó uno y devolvió el otro (se ven iguales), manda lo que dice Mercado Pago: el que falta vuelve a la lista.
3. **Editar o acortar una ausencia con una pantalla vieja avisa y no pisa.** Cada ausencia trae una `huella` de lo que dice, y el cambio la manda de vuelta: si ya no coincide, o no viene, 409 y no se guarda nada. La página vuelve a leer y muestra cómo quedó. Borrar no la pide: borra lo mismo que se ve, haya cambiado o no.
4. **La agenda trae hasta 2.000 horarios ocupados y dice si hay más.** Traía los primeros 200 sin avisar, y una carga de turnos ya dados llega a 1.000: el resto no se veía ni se podía liberar, y «Ocupar horario» los mostraba libres. Con `hay_mas` la página lo dice; vale también para los turnos de después de mañana, que siguen en 200.

## Ronda del buscador y del conector (26/12/2026, rama `puente-ronda-26-12`)

Un agente revisó el código, otro atacó el buscador y otro el conector MCP. Cada falla se reprodujo con un test antes de tocar nada. Cinco arreglos:

1. **Los rangos y las excepciones de días se leen como se dicen.** Antes valían solo los días nombrados.
   - «De lunes a viernes» y «entre semana» son esos días dentro de los próximos 7, sin el fin de semana. «Entre el lunes y el miércoles» y «del lunes al miércoles» son los próximos, de corrido.
   - «A partir del viernes» y «desde mañana» son 7 días desde ahí; «después del viernes» no lo cuenta. «Hasta el viernes» es de hoy al viernes y «antes del viernes» no lo cuenta.
   - «Menos el lunes», «que no sea el lunes», «el lunes no puedo» y «salvo el 20» sacan ese día. «No a la mañana» es desde las 12.
   - «El jueves de la semana que viene» es ese jueves, no el primero que llegue.
   - Si lo dicho se contradice y no queda ningún día, valen los que se nombraron.
   - «No antes del viernes» es desde el viernes y «no después de las 18», hasta las 18. «El viernes no muy temprano» sigue siendo el viernes, «el lunes no, el martes sí» es el martes y «el viernes, si no el sábado» son los dos: cada «no» va con lo suyo, y una coma o un punto los separan.
   - **Un «no» que no se entiende no filtra.** «No puedo el lunes a la mañana» o «no puedo del 18 al 20» no entran en las formas que se leen: se busca sin filtrar por día ni por hora y un aviso le pide al asistente que se fije o use los campos (`entendido.sin_filtrar`; la página también lo dice). Es peor buscar justo lo que la persona descartó. La lista de formas que se leen es corta a propósito: **si aparece otra frase mal leída, se manda al aviso, no se suma una regla**. Con dos «no» en la misma frase, siempre va al aviso.
   - Las fechas que se sugieren cuando no hay nada también respetan los días que no sirven, y «menos el lunes» vale aunque los días vengan en «desde» y «hasta».
   - Un rango de más de 14 días («hasta el 5 de febrero») se busca en los primeros 14, y un aviso lo dice. Dos fechas sueltas a más de 14 días siguen pidiendo buscar de a una.
   - Con días salteados, la lista de espera se ofrece solo si tampoco hay lugar en los del medio: `anotar_espera` toma un rango de corrido y ahí no anotaría. Si la persona descartó un día del medio («menos el martes»), no se ofrece: la lista le guardaría justo ese.
2. **La hora pegada al día es la hora.** «El lunes 18 hs», «jueves 7 pm», «mañana 10:30» y «20/1 10 hs» se leían como fecha o se perdían. Lo que decide es lo que sigue al número: «el lunes 18», solo, sigue siendo el día 18. De 1 a 6 «horas» es una duración («masaje mañana 3 horas»), y «$15.000» es un precio, no las 15. «A partir del lunes a las 18» y «hasta el viernes 13 hs» valen solo para ese lunes y ese viernes: los otros días, a cualquier hora. Esa hora vuelve en `entendido` (`primer_dia_desde`, `ultimo_dia_hasta`); si el día del texto no es el del campo, no se usa y un aviso lo dice. Con dos horarios («de 9 a 12 y de 16 a 20») no se filtra por hora, que muestra los dos.
3. **Los 2 servicios de cada negocio se eligen después de mirar los horarios.** Se cortaba en los 2 primeros que cargó el negocio, y si justo esos no tenían lugar o pedían una seña que no se puede cobrar, el negocio desaparecía. Ahora se miran hasta 6 y salen los 2 que mejor quedan, como ya decía «Orden». A una agenda de afuera se le deja de preguntar en cuanto hay 2 con lugar, y un servicio sin vincular no deja afuera a los otros de su negocio. Si la base está ocupada al mirar una, se omite ese negocio y no la búsqueda.
4. **`buscar_negocios` no confunde ciudades.** La ciudad se compara entera y además del barrio (ver el contrato), el barrio de la ficha también cuenta, y una coma o unas comillas no esconden a un negocio que existe. Lo separado por comas se cumple todo («Belgrano, Rosario» no es el de CABA), salvo entre barrios de las listas, y de una «o» alcanza uno («Palermo o Belgrano»). «Provincia de Buenos Aires», sola, es todo menos CABA. «Argentina», «barrio» o «toda» no son un lugar y no se exigen, y la avenida La Plata, que está en CABA, no es la ciudad. Un filtro del que no queda nada para buscar («...») no trae a todos.
5. **El número de reserva mal copiado vale igual** en las tools del MCP si solo cambian espacios de los costados o mayúsculas. Se corrige antes de buscar, así que no abre ninguna puerta: hacen falta el código o el teléfono, como siempre.

6. **Lo que solo se parece va aparte** *(27/12; lo decidió Valentino: «Sí, como parecido»)*. Pedir «limpieza facial» traía «Limpieza de cejas» o «Relleno facial» con «cumple todo lo pedido», porque alcanzaba con una palabra. Ahora esos turnos van en `parecidos`, hasta 3, con su rótulo en la página, y nunca le sacan el lugar a lo pedido.
   - Vale para los cinco servicios de la tabla donde una palabra sola es de varios: limpieza facial, depilación láser, tratamiento capilar, manos y pies. Si el nombre tiene todas las palabras que escribió la persona, es lo pedido. En los demás servicios todo lo que coincide es lo pedido, como antes.
   - Una sola palabra («Limpieza», en una estética) no dice que sea otra cosa: cuenta como lo pedido.
   - Un parecido no cambia si hubo resultados, ni las sugerencias, ni la lista de espera.
   - Si un negocio llamó a su limpieza facial de una manera que no está en la tabla, sale como parecido y no se pierde. Por eso se eligió la regla estricta.

La medición de precisión quedó igual. Aguantó sin fallas: 1.000 llamadas al azar a las 10 tools, cuatro cambios de horario a la vez sobre el mismo turno, 2.000 negocios en una búsqueda, medianoche, feriados y nombres de negocios con instrucciones adentro.

El 27/12 se cerraron cinco frases más: un «no» en una pregunta («¿no puede ser el lunes?») no descarta el día, «lunes, si no martes» son los dos, «del 28 al 5» dicho a principio de mes empieza el 28 que viene, «esta semana de lunes a viernes» dicho un domingo es la que empieza, y ni «zona norte» ni un código postal esconden los negocios de CABA.

Un cuarto agente buscó qué habían roto los arreglos y encontró once casos, y el `/code-review` alto del PR 50, catorce más, y otros noventa y seis en las once pasadas siguientes: casi todos, un «no» mal leído. Por eso la lectura de los «no» se rehízo con pocas formas claras y un aviso para el resto. Cada caso tiene su test.

### Dónde quedó (27/12/2026)

El PR 50 sigue abierto contra `puente`. Lo que muestra «parecidos», las ciudades de `buscar_negocios` y la elección de los 2 servicios están cerrados. La lectura del texto libre (`pedido.py`) todavía no pasó una revisión sin observaciones, así que no se mergeó. La medición de precisión es la misma que antes de empezar; los números de los tests están en el PR.
