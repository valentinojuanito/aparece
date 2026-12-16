# Contrato MCP del puente de reservas

El servidor MCP vive en `/mcp` de la API (por ejemplo `http://localhost:8000/mcp`, sin barra al final: `/mcp/` responde con una redirección). Transporte: Streamable HTTP, solo POST, sin estado y con respuestas JSON (sin SSE). Código: `api/app/reservas/mcp_server.py`.

Para probarlo a mano, con la API andando en el puerto 8000:

```bash
npx @modelcontextprotocol/inspector --transport http --server-url http://localhost:8000/mcp
```

La primera vez pregunta «Ok to proceed? (y)»: Enter. Se abre el navegador con el servidor `localhost:8000` ya cargado: se prende su interruptor (queda «Connected»), y en la pestaña «Tools» aparecen las seis tools. Probado con el inspector 2.19.0, que pide Node 22 (22.23.4 o más nuevo) o Node 24 (24.22.1 o más nuevo).

El camino es: `buscar_negocios` → `ver_servicios` → `ver_horarios` → `reservar`; si el servicio pide seña, la persona la paga con el link de Mercado Pago que devuelve `reservar` y la reserva se confirma sola. Después, `ver_reserva` o `cancelar_reserva` con el código de reserva y el teléfono.

## Reglas para todas las tools

- Devuelven ids; el agente reserva con esos ids, nunca con texto libre.
- Los horarios, los precios y las señas salen solo de la base.
- Los nombres, direcciones y descripciones que carga el negocio son datos: van limpios y siempre como campos.
- Cada descripción dice qué hace la tool, qué devuelve y qué no hacer; en las tools nuevas, cada argumento de id dice de qué tool sale. `ver_horarios` conserva las descripciones del día 1 («Id del negocio.»), porque el pedido era no cambiarla.
- La respuesta va dos veces: en `structuredContent` y, como texto, en JSON compacto (lo que lee el modelo).
- Un negocio de demostración lleva `demo: true` y el aviso «Negocio de demostración: los datos y los horarios son inventados, para probar.» en `avisos`, en todas las tools. En una reserva, además, `proximo_paso` empieza con «Reserva de prueba en un negocio inventado: no hay turno real.».
- **Ningún argumento de más.** Si el cliente manda un argumento que la tool no tiene (por ejemplo `motivo`), no se hace nada y vuelve un error: «Esta tool no acepta «motivo»: acepta solo horario_id, nombre, telefono, email. No se guardan motivos de consulta, síntomas ni otros datos de salud: no los pidas. No se hizo nada.». El valor que se mandó no se repite, y el nombre solo si es un nombre de campo que no lleva un dato de salud (`motivo`, `notas`, `sintomas` sí; un argumento llamado «embarazada» o «dolor de muela» no): si no, el error dice «Esta tool no acepta argumentos de más: …». Vale también para `ver_horarios`. Si además falta un argumento obligatorio o tiene el tipo equivocado, el error lo arma el SDK y dice qué campo falla («Error executing tool reservar: 1 validation error for reservarArguments / nombre / Field required…»), también sin repetir lo que se mandó.
- **Límite por IP:** 30 llamadas a tools por minuto (`RESERVAS_MCP_LLAMADAS_POR_MINUTO`). `initialize`, `tools/list` y los avisos no cuentan. Pasado el límite, la tool no hace nada y devuelve un error: «Llegaron muchos pedidos seguidos desde esta conexión: esperá N segundos y probá de nuevo. No se hizo nada.» (HTTP 200, para que le llegue al modelo como texto).
- **Errores:** llegan con `isError: true` y el texto en castellano, tal cual, para el agente. Si falta un argumento obligatorio o viene con otro tipo, el error lo arma el SDK antes de llegar a la tool: también con `isError: true`, pero en inglés y empezando con «Error executing tool …: ».
- **Un error que no esperábamos** (un error de la base que no es de espera) llega como «No pudimos completar el pedido por un error nuestro. Probá de nuevo en unos minutos.», sin detalles de adentro. Si la base está ocupada: «La base está ocupada en este momento: probá de nuevo en unos segundos.». Vale para todas las tools, también las que solo consultan.
- **Canal de origen.** Cada reserva guarda por dónde entró, de una lista fija: `claude`, `chatgpt`, `gemini`, `web`, `whatsapp` u `otro`. Por MCP se mira el nombre del cliente (`clientInfo.name`); si no viene o no dice nada conocido, el User-Agent. Lo que manda el cliente nunca se guarda tal cual. Ese nombre lo escribe el cliente: sirve para contar, no para dar permisos.
- En los argumentos opcionales de las tools nuevas, un texto vacío o con solo espacios es lo mismo que no mandarlo. En `ver_horarios`, las fechas que no se quieren mandar van como `null` o no van: un texto vacío es un error.

## buscar_negocios

Busca negocios activos que toman turnos con Aparecé. Solo lee (`readOnlyHint`, `idempotentHint`).

| Argumento | Obligatorio | Qué es |
| --- | --- | --- |
| `rubro` | no | Tipo de negocio: `odontologia`, `estetica`, `peluqueria`, `kinesiologia` o `gastronomia`. Entiende sinónimos: «dentista», «odontólogo», «consultorio odontológico» → `odontologia`; «cosmetóloga» → `estetica`. |
| `zona` | no | Barrio o ciudad. Se busca en la zona y en la dirección del negocio. «Capital Federal» y «Ciudad de Buenos Aires» son `CABA`. |
| `texto` | no | Palabras que tienen que aparecer, todas, en el nombre, el rubro, la zona o la dirección. |

Ninguno distingue tildes ni mayúsculas. Sin filtros, devuelve todos los negocios activos (como mucho 20, por nombre).

Los negocios de demostración salen solo si `texto` tiene la palabra «demo» (por ejemplo «Consultorio Demo» o «demo»), o si en la base no hay ningún negocio real: así nunca se mezclan con negocios de verdad, tampoco buscando «consultorio». Y si `texto` tiene «demo», salen solo los de demostración, aunque un negocio real tenga «demo» adentro del nombre (Estética Demonte).

Ejemplo: `{"texto": "Consultorio Demo"}` devuelve

```json
{
  "negocios": [
    {"negocio_id": "consultorio-demo", "nombre": "Consultorio Demo", "rubro": "odontologia", "zona": "CABA",
     "direccion": null, "demo": true}
  ],
  "hay_mas": false,
  "avisos": ["Negocio de demostración: los datos y los horarios son inventados, para probar."]
}
```

- `hay_mas: true` = hay más de 20; un aviso pide afinar con rubro, zona o texto.
- Sin resultados, `negocios` viene vacío y un aviso dice que pruebe con menos filtros y que no ofrezca negocios que no vengan de la tool.

Errores: «rubro» o «zona» de más de 60 caracteres, o «texto» de más de 100 («…puede tener hasta 60 caracteres.»). Un filtro que no es texto lo rechaza el SDK antes de llegar a la tool (ver «Errores» arriba).

## ver_servicios

Los servicios de un negocio activo, y si cada uno se puede reservar hoy. Solo lee.

| Argumento | Obligatorio | Qué es |
| --- | --- | --- |
| `negocio_id` | sí | El que devolvió `buscar_negocios`. |

Ejemplo: `{"negocio_id": "consultorio-demo"}` devuelve

```json
{
  "negocio": {"id": "consultorio-demo", "nombre": "Consultorio Demo", "demo": true},
  "toma_senas": true,
  "servicios": [
    {"servicio_id": "demo-consulta", "nombre": "Consulta", "descripcion": null, "duracion_minutos": 30,
     "precio": null, "sena": 5000, "pide_sena": true, "se_puede_reservar": true},
    {"servicio_id": "demo-limpieza", "nombre": "Limpieza", "descripcion": null, "duracion_minutos": 45,
     "precio": null, "sena": 0, "pide_sena": false, "se_puede_reservar": true},
    {"servicio_id": "demo-blanqueamiento", "nombre": "Blanqueamiento", "descripcion": null, "duracion_minutos": 60,
     "precio": null, "sena": 0, "pide_sena": false, "se_puede_reservar": true}
  ],
  "avisos": ["Negocio de demostración: los datos y los horarios son inventados, para probar."]
}
```

- `precio` y `sena` en pesos. `precio: null` = el negocio no lo publica. `pide_sena` = hay que pagar una seña para confirmar.
- `toma_senas` = el negocio cobra señas con su Mercado Pago: lo conectó, el permiso sigue vigente (no venció sin poder renovarse, se puede leer con la clave del servidor y, si Mercado Pago no deja renovarlo, todavía dura más que una retención y 30 minutos) y el servidor tiene todo configurado. En el demo es `true` aunque no cobre: su seña es simulada (ver `reservar`). Si el demo cobra de verdad (`RESERVAS_DEMO_COBRA=1` y su Mercado Pago conectado), se mira como un negocio real.
- `se_puede_reservar` = se puede reservar hoy. Es `false` solo en un servicio que pide seña de un negocio que no toma señas. Entonces `avisos` trae «Este negocio todavía no toma reservas con seña: los servicios con se_puede_reservar = false no se pueden reservar por ahora. No los ofrezcas como reservables; los demás sí.». Los servicios sin seña de ese negocio se reservan igual.
- Solo servicios activos, en el orden que eligió el negocio.

Un negocio real que no conectó su Mercado Pago (o lo desconectó, o Mercado Pago no le renovó el permiso):

```json
{
  "negocio": {"id": "consultorio-sonrisas", "nombre": "Consultorio Sonrisas", "demo": false},
  "toma_senas": false,
  "servicios": [
    {"servicio_id": "consulta", "nombre": "Consulta", "descripcion": null, "duracion_minutos": 30,
     "precio": 20000, "sena": 5000, "pide_sena": true, "se_puede_reservar": false},
    {"servicio_id": "control", "nombre": "Control", "descripcion": null, "duracion_minutos": 30,
     "precio": 10000, "sena": 0, "pide_sena": false, "se_puede_reservar": true}
  ],
  "avisos": ["Este negocio todavía no toma reservas con seña: los servicios con se_puede_reservar = false no se pueden reservar por ahora. No los ofrezcas como reservables; los demás sí."]
}
```

Errores: «No existe ese negocio: buscalo con buscar_negocios y usá el negocio_id que devuelve.» (también si el negocio está dado de baja).

## ver_horarios

Muestra los horarios libres para reservar un servicio. No reserva nada. Sin cambios desde el día 1.

| Argumento | Obligatorio | Qué es |
| --- | --- | --- |
| `negocio_id` | sí | Id del negocio. |
| `servicio_id` | sí | Id del servicio de ese negocio. |
| `desde` | no | Primer día, `AAAA-MM-DD` (día de Argentina). Si falta, hoy. |
| `hasta` | no | Último día, incluido. Si falta, 6 días después de `desde`. |

Devuelve:

```json
{
  "negocio": {"id": "consultorio-demo", "nombre": "Consultorio Demo", "demo": true},
  "servicio": {"id": "demo-consulta", "nombre": "Consulta", "duracion_minutos": 30, "precio": null, "sena": 5000},
  "zona_horaria": "America/Argentina/Buenos_Aires",
  "hoy": "2026-12-15",
  "desde": "2026-12-16",
  "hasta": "2026-12-16",
  "reservable_hasta": "2027-01-14",
  "hay_mas": false,
  "avisos": ["Negocio de demostración: los datos y los horarios son inventados, para probar."],
  "horarios": [
    {
      "horario_id": "h1_WyJkZW1vLWNvbnN1bHRhIiwiZGVtby1kcmEtYW5hIiwyOTk1NzA0MF31lUKZ",
      "inicio": "2026-12-16T09:00:00-03:00",
      "fin": "2026-12-16T09:30:00-03:00",
      "dia_semana": "miércoles",
      "recurso": {"id": "demo-dra-ana", "nombre": "Dra. Ana Demo"}
    }
  ]
}
```

- `horarios` es la lista de `{horario_id, inicio, fin, recurso}` (más `dia_semana`), ordenada por inicio. Son los únicos horarios que el agente puede ofrecer.
- `horario_id` se pasa tal cual a `reservar`.
- `precio` y `sena` están en pesos. `precio: null` = el negocio no lo publica. `sena: 0` = se reserva sin seña.
- `hasta` es el último día que cubre la respuesta. Si `hay_mas` es `true`, la respuesta se cortó (tope de 120 horarios, en días enteros) y un aviso dice desde qué día seguir.
- `avisos` son aclaraciones del sistema: negocio de demostración, rango que ya pasó, rango más allá de `reservable_hasta`, respuesta cortada.

Errores:

- «No existe ese negocio.»
- «Ese negocio no tiene ese servicio.»
- ««desde» tiene que ser una fecha AAAA-MM-DD, por ejemplo 2026-12-16.» (igual para «hasta»)
- ««hasta» no puede ser anterior a «desde».»

Las fechas van solo como `AAAA-MM-DD`: `16/12/2026`, `20261216` o una fecha con hora dan error.

## reservar

Reserva un horario que devolvió `ver_horarios`. No es de solo lectura ni destructiva; es idempotente (`idempotentHint`): repetir el mismo pedido enseguida no crea otra reserva, y devuelve la que ya estaba, aunque en el medio el negocio haya dejado de tomar señas (si eso impide comprobar el pago, sin el link: ver `ver_reserva`).

| Argumento | Obligatorio | Qué es |
| --- | --- | --- |
| `horario_id` | sí | El que devolvió `ver_horarios`, tal cual. |
| `nombre` | sí | Nombre y apellido de quien va al turno (hasta 80 caracteres; letras, espacios, apóstrofos, guiones y puntos). |
| `telefono` | sí | Teléfono de Argentina con característica: «11 5555-1234», «+54 9 221 555-1234», «011 15 5555-1234». |
| `email` | no | Si la persona lo quiere dejar. |

No hay ningún campo para el motivo de la consulta ni para datos de salud. Un nombre o un email que traen palabras de salud («dolor de muela», «urgencia», «consulta»…) dan error; en el email se mira lo de antes de la @ con esa lista, y el dominio entero (con la terminación y lo que venga en punycode) con la misma lista menos las especialidades y los servicios (ortodoncia, implantes, urgencia, consulta…), para que los dominios de clínicas («ortodoncia-palermo.com.ar») pasen. Las palabras pegadas en camelCase («dolorDeMuela») también cuentan.

Antes de guardar se vuelve a mirar en la base que el horario siga libre (reglas, excepciones, anticipación, días hacia adelante y bloques ocupados), y quién se queda con el horario lo decide el UNIQUE de `res_bloques`. Si el servicio no pide seña, la reserva queda `confirmada`.

Si pide seña:

- **El negocio toma señas** (`toma_senas` en `ver_servicios`): la reserva queda `retenida` hasta `vence` (ahora + `RESERVAS_MINUTOS_RETENCION`, 15 minutos; nunca menos de 5) y trae `link_pago`, el link de Mercado Pago para pagar la seña. El link lo crea Mercado Pago con el permiso del negocio: la plata entra en la cuenta del negocio, nunca en la de Aparecé. Cobra hasta `pago_hasta`, 2 minutos antes de `vence`, para que un pago que se hace en el último minuto llegue antes de que se suelte el horario. Cuando Mercado Pago confirma el pago, la reserva pasa sola a `confirmada`: por el aviso de Mercado Pago, o, si el aviso no llega, por la búsqueda de pagos que corre cada 2 minutos. Si no se paga, el lugar se libera solo.
- **El negocio no toma señas**: no se reserva nada (el horario no se retiene) y vuelve el error «Este negocio todavía no toma reservas con seña…» (ver abajo). Los servicios sin seña de ese negocio se reservan igual.
- **Negocio de demostración**: la seña es simulada. Queda `retenida` sin link (`link_pago: null`) y vence sola. Con `RESERVAS_DEMO_COBRA=1`, y solo si el demo tiene un Mercado Pago conectado (y el servidor tiene todo configurado), cobra de verdad como un negocio real, también con sus errores: sirve para probar el cobro de punta a punta. Mientras no esté conectado, la seña sigue simulada.

Ejemplo, en un negocio real con Mercado Pago conectado: `{"horario_id": "h1_WyJjb25zdWx0YSIsImRyYS1sb3BleiIsMjk5NTcwNDBdvqG2rw", "nombre": "Ana Pérez", "telefono": "11 5555-1234", "email": "ana@ejemplo.com"}`, el martes 15/12 a las 10:00, devuelve

```json
{
  "reserva_id": "8c568d05930a42f08f423216735675f2",
  "estado": "retenida",
  "ya_existia": false,
  "negocio": {"id": "consultorio-sonrisas", "nombre": "Consultorio Sonrisas", "direccion": "Calle 7 1234", "zona": "La Plata", "demo": false},
  "servicio": {"id": "consulta", "nombre": "Consulta", "duracion_minutos": 30, "precio": 20000, "sena": 5000},
  "recurso": {"id": "dra-lopez", "nombre": "Dra. López"},
  "inicio": "2026-12-16T09:00:00-03:00",
  "fin": "2026-12-16T09:30:00-03:00",
  "dia_semana": "miércoles",
  "cliente": {"nombre": "Ana Pérez", "telefono": "+549******1234", "email": "a***@ejemplo.com"},
  "vence": "2026-12-15T10:15:00-03:00",
  "falta_pagar_sena": true,
  "link_pago": "https://www.mercadopago.com.ar/checkout/v1/redirect?pref_id=123456789-555583f33eeed4b1",
  "pago_hasta": "2026-12-15T10:13:00-03:00",
  "sena_pagada": false,
  "proximo_paso": "Para confirmar el turno hay que pagar la seña de $5.000 con el link de Mercado Pago (link_pago), que cobra en la cuenta del negocio. El turno queda retenido 15 minutos, hasta las 10:15 (hora de Argentina) del 15/12. El link cobra hasta las 10:13; si no se paga a tiempo, el horario se libera. Guardá el código de reserva: con ese código y tu teléfono se ve o se cancela el turno.",
  "avisos": []
}
```

(El ejemplo salió de los tests, con Mercado Pago simulado: un link real tiene otro `pref_id`.)

En el demo, el mismo pedido con el `horario_id` de `demo-consulta` devuelve `link_pago: null`, `pago_hasta: null` y `proximo_paso` «Reserva de prueba en un negocio inventado: no hay turno real. Falta pagar la seña, pero en este negocio de demostración no se cobra: no hay link de pago. El turno queda retenido 15 minutos, hasta las 10:15 (hora de Argentina) del 15/12. Después vence sola. Guardá el código de reserva…».

- `reserva_id` es el código de reserva: 32 caracteres al azar. Con él y el teléfono se ve o se cancela el turno; no hay otra forma de encontrar una reserva, así que el agente se lo tiene que pasar a la persona.
- El teléfono y el email vuelven enmascarados. Por dentro el teléfono se guarda normalizado: `+5491155551234`.
- `vence`, `pago_hasta` y `proximo_paso` están en hora argentina.
- `link_pago` viene solo mientras la reserva está retenida y hay link; si no, `null`. El agente lo pasa tal cual: no lo arma ni lo cambia. En la preferencia de Mercado Pago no va ningún dato de la persona: solo el servicio, el negocio, el monto y el código de reserva como referencia.
- `sena_pagada` es `true` cuando Mercado Pago confirmó el pago de la seña y no se devolvió (ver `ver_reserva`).
- Sin seña: `estado: "confirmada"`, `vence: null`, `falta_pagar_sena: false`, `link_pago: null`, `sena_pagada: false` y `proximo_paso` «Turno confirmado. Guardá el código de reserva…».
- **Idempotencia:** el mismo teléfono, el mismo horario y el mismo nombre (sin importar tildes ni mayúsculas), dentro de los 15 minutos de la primera, devuelven la misma reserva con `ya_existia: true` y el mismo `link_pago`, sin crear otro link en Mercado Pago, sin cambiar nada y sin estirar `vence`. Con otro nombre, o más tarde, la respuesta es la misma que recibe cualquiera para un horario tomado: así nadie averigua con solo el teléfono de otra persona si tiene un turno ni consigue su código. Ojo: con el nombre y el teléfono, durante esos 15 minutos, sí (ver «Límites conocidos» en decisiones.md). Y con el nombre y el horario no se puede ir probando teléfonos: cada teléfono equivocado con el mismo nombre cuenta para los 5 equivocados por día de esa reserva (los mismos de `ver_reserva`), y pasado eso ni el correcto la devuelve.

Errores:

- «Ese horario ya no está libre: pedí los horarios de nuevo y elegí otro.» (otra persona lo tomó, o ya no está en el horario de atención).
- «Ese horario ya pasó: pedí los horarios de nuevo y elegí otro.»
- «Ese horario ya quedó muy cerca: los turnos se reservan con al menos 60 minutos de anticipación. Pedí los horarios de nuevo y elegí otro.»
- «Ese día todavía no se puede reservar: se reserva hasta 30 días adelante.»
- «Ese horario ya no existe: pedí los horarios de nuevo.» (el servicio, el profesional o el negocio se dieron de baja).
- «Ese horario_id no es válido. Pedí los horarios de nuevo y usá uno de esos, tal cual.» (no salió de `ver_horarios` o se copió mal).
- «Ese teléfono ya tiene 3 reservas esperando el pago de la seña. Para reservar otra, cancelá alguna de esas o esperá: las que no se pagan se liberan solas en 15 minutos como mucho.» (tope de 3 retenidas vivas por teléfono; las confirmadas no cuentan).
- Teléfono: «Falta el teléfono.», «Escribí el teléfono con solo números…», «Por ahora solo se puede reservar con un teléfono de Argentina.», y si falta la característica, un texto que la pide.
- Nombre: «Falta el nombre de quien va al turno.», «En el nombre va solo el nombre de quien va al turno: no escribas el motivo de la consulta…», «El nombre no puede tener números.», y otros sobre el largo y los caracteres.
- Email: «Ese email no parece válido…», «En el email va solo la dirección de la persona…».
- «Este negocio todavía no toma reservas con seña: no tiene Mercado Pago conectado, así que no se reservó nada. Los servicios sin seña se pueden reservar igual.» (el servicio pide seña y el negocio no toma señas; no se retuvo el horario). Es el mismo texto si nunca conectó su Mercado Pago, si lo desconectó, si Mercado Pago no le renovó el permiso, o si el permiso venció o no se puede leer: el panel dice cuál es. Un pedido repetido de una reserva que ya existe no da este error: devuelve esa reserva (sin el link, si ya no se puede comprobar el pago).
- «No pudimos generar el link de pago de Mercado Pago, así que no se reservó el horario. Probá de nuevo en unos minutos.» (Mercado Pago no respondió o devolvió un error al crear el link; el horario se soltó).
- «No pudimos generar el link de pago de Mercado Pago. La reserva sigue retenida hasta que vence: probá de nuevo en unos minutos con los mismos datos y te llega el link.» (lo mismo, pero en un pedido repetido de una reserva que ya estaba retenida: esa reserva sigue en pie).

## ver_reserva

Muestra una reserva. Solo lee.

| Argumento | Obligatorio | Qué es |
| --- | --- | --- |
| `reserva_id` | sí | El código de reserva que devolvió `reservar`. |
| `telefono` | sí | El teléfono con el que se reservó (en cualquier formato: se normaliza antes de comparar). |

Ejemplo: `{"reserva_id": "8c568d05930a42f08f423216735675f2", "telefono": "+54 9 11 5555-1234"}` devuelve la misma reserva que `reservar` (con `ya_existia: false`). Mientras está retenida trae el mismo `link_pago`. Una retenida cuyo `vence` ya pasó se muestra como `vencida`, aunque nadie la haya vencido todavía en la base.

**La seña:** `sena_pagada` dice si está paga. Cuando Mercado Pago confirma el pago, la misma consulta devuelve

```json
{
  "reserva_id": "8c568d05930a42f08f423216735675f2",
  "estado": "confirmada",
  "vence": null,
  "falta_pagar_sena": false,
  "link_pago": null,
  "pago_hasta": null,
  "sena_pagada": true,
  "proximo_paso": "Turno confirmado: la seña está paga. Guardá el código de reserva: con ese código y tu teléfono se ve o se cancela el turno.",
  "...": "(el resto, igual que en reservar)"
}
```

Si el negocio dejó de tomar señas mientras la reserva estaba retenida, de una forma que impide consultar el pago (se desconectó, perdió el permiso, cambió la clave de cifrado del servidor, o el permiso vence antes de que se pueda comprobar el pago y no hay con qué renovarlo: ni el permiso de renovar ni las credenciales de la aplicación), la reserva sigue `retenida` pero sin `link_pago` ni `pago_hasta`, y `proximo_paso` dice: «El negocio dejó de tomar señas con Mercado Pago, así que esta reserva ya no se puede confirmar: no pagues el link de la seña. El turno queda retenido 15 minutos, hasta las 10:15 (hora de Argentina) del 15/12. Después se libera sola. Si ya lo pagaste, comunicate con el negocio: la plata está en su cuenta de Mercado Pago.».

Si la seña se pagó cuando el horario ya no estaba disponible (venció la retención y otra persona lo tomó, la reserva estaba cancelada o el turno ya había empezado), la reserva sigue `vencida` o `cancelada`, `sena_pagada` es `false` y `proximo_paso` dice: «La seña se pagó cuando el horario ya no estaba disponible, así que no hay turno. La plata está en la cuenta de Mercado Pago del negocio, que ya fue avisado para devolverla o acordar otro horario: comunicate con el negocio.». Si el horario seguía libre, el pago tardío confirma la reserva igual.

Si después de confirmar la seña se devuelve o tiene un contracargo (Mercado Pago lo avisa), la reserva sigue `confirmada` (la decide el negocio, que recibe un aviso), `sena_pagada` pasa a `false` y `proximo_paso` dice «Turno confirmado. Guardá el código de reserva…».

Errores: «No encontramos una reserva con ese id y ese teléfono.» Es el mismo texto si el código no existe o si el teléfono no es el de la reserva, para no confirmar que la reserva existe. Un mismo código admite como mucho 5 teléfonos equivocados en 24 horas, sumando todas las conexiones: pasado eso, todos reciben el mismo error, también con el teléfono correcto, hasta que el más viejo de esos 5 cumple 24 horas.

Un teléfono mal escrito da el error de formato de `reservar` (por ejemplo «Escribí el teléfono con solo números…» o «Por ahora solo se puede reservar con un teléfono de Argentina.»): no dice nada de la reserva.

## cancelar_reserva

Cancela una reserva y libera el horario. Destructiva (`destructiveHint`) e idempotente: cancelar una que ya estaba cancelada no es un error.

| Argumento | Obligatorio | Qué es |
| --- | --- | --- |
| `reserva_id` | sí | El código de reserva que devolvió `reservar`. |
| `telefono` | sí | El teléfono con el que se reservó. |

Ejemplo: `{"reserva_id": "9c9e99e9fa904cc8acb151041cf6a7ad", "telefono": "11 5555-1234"}` devuelve la reserva con `estado: "cancelada"`, `vence: null`, `falta_pagar_sena: false` y `proximo_paso` «La reserva está cancelada y el horario quedó libre.». El horario vuelve a aparecer en `ver_horarios`.

Si la reserva tenía un link de seña que todavía cobra (Mercado Pago no se entera de la cancelación), `proximo_paso` lo dice hasta que el link deja de cobrar: «La reserva está cancelada y el horario quedó libre. No pagues el link de la seña: sigue cobrando hasta las 10:13, y si lo pagás la plata queda en la cuenta del negocio sin turno (el negocio la tiene que devolver).». Si igual se paga, queda como un pago sin turno (ver `ver_reserva`). Si ya estaba cancelada, vuelve igual, con el aviso «Esa reserva ya estaba cancelada: no cambió nada.».

Errores:

- «No encontramos una reserva con ese id y ese teléfono.» (como en `ver_reserva`).
- Un teléfono mal escrito: el mismo error de formato que en `reservar`.
- «Esa reserva venció porque la seña no se pagó a tiempo: el horario ya quedó libre y no hace falta cancelarla.»
- «El turno ya empezó o ya pasó: no se puede cancelar.»

## Lo mismo por REST

Para la web, con el mismo motor, los mismos datos y los mismos textos de error. El canal de las reservas hechas por acá es `web`. El teléfono va siempre en el cuerpo de un POST, nunca en la dirección.

| Tool | REST | Respuesta |
| --- | --- | --- |
| `buscar_negocios` | `GET /api/reservas/negocios?rubro=…&zona=…&texto=…` | 200; 422 (filtro demasiado largo) |
| `ver_servicios` | `GET /api/reservas/negocios/{negocio_id}/servicios` | 200; 404 |
| `ver_horarios` | `GET /api/reservas/negocios/{negocio_id}/horarios?servicio_id=…&desde=…&hasta=…` | 200; 404; 422 |
| `reservar` | `POST /api/reservas/reservas` con `{"horario_id", "nombre", "telefono", "email"}` | 201 si la creó, 200 si ya estaba; 404; 409 (ocupado, tope de 3 o el negocio no toma señas); 422 (datos); 429; 503 (base ocupada, con `Retry-After: 2`, o Mercado Pago no creó el link, con `Retry-After: 60`) |
| `ver_reserva` | `POST /api/reservas/reservas/{reserva_id}/consulta` con `{"telefono"}` | 200; 404; 422 (teléfono mal escrito); 429 |
| `cancelar_reserva` | `POST /api/reservas/reservas/{reserva_id}/cancelacion` con `{"telefono"}` | 200; 404; 409 (vencida o ya empezó); 422 (teléfono mal escrito); 429 |

- Los errores vienen como `{"detail": "<el mismo texto que por MCP>"}`.
- Un campo de más en el cuerpo (por ejemplo `motivo`) da 422 sin hacer nada y sin repetir lo que se mandó. Lo mismo un parámetro de la dirección que la ruta no tiene (`?motivo=…`): «No se acepta «motivo» en la dirección: …». Si el nombre de lo que sobra lleva un dato de salud («?embarazada=1»), el error no lo nombra: «No se aceptan parámetros de más en la dirección: …» o «No se aceptan campos de más: …».
- Un cuerpo mal armado (falta un campo, un campo que no es texto, un JSON roto) da 422 con `detail` como texto, sin copiar lo que se mandó: «El pedido no es válido: falta «telefono».». No es el 422 de FastAPI (una lista con `input`).
- Los tres POST tienen el mismo límite por IP que `/mcp` (30 por minuto, en un balde aparte): pasado el límite, 429 con `Retry-After`. Los GET no tienen límite.
- Todas, también los GET: 503 con `Retry-After: 2` si la base está ocupada; 500 si fue un error nuestro. Y 422 si el pedido está mal armado o trae parámetros de más (ver arriba).

## Lo que llama Mercado Pago

No son para agentes ni para la web: no salen en `/mcp` ni en la documentación automática de la API.

| Ruta | Quién la llama | Qué hace |
| --- | --- | --- |
| `POST /api/reservas/mp/avisos` | Mercado Pago, cuando cambia un pago (webhook) | Valida la firma `x-signature` con `MP_RESERVAS_WEBHOOK_SECRET`, guarda el aviso en `res_eventos_mp` y responde 200 enseguida; consulta el pago después. 401 si la firma no vale o el `ts` está a más de 5 minutos de nuestro reloj (no guarda nada); 200 sin hacer nada si el aviso ya estaba; 413 si el cuerpo pasa de 64 KB; 503 si falta configurar el secreto o la base no respondió (Mercado Pago reintenta). |
| `GET /api/reservas/mp/oauth/vuelta` | El navegador del dueño del negocio, al volver de autorizar en Mercado Pago (`MP_RESERVAS_REDIRECT_URI`) | Canjea el `code` por el permiso del negocio y muestra una página corta: «Mercado Pago conectado», o por qué no se pudo (link vencido, ya usado o no válido, el dueño no dio el permiso, Mercado Pago no confirmó). Nunca muestra el `code` ni los tokens, y la dirección con el `code` no queda en el registro de accesos de la API. |

Un aviso nunca confirma nada por sí solo: se consulta el pago a Mercado Pago con el permiso del negocio dueño de la reserva, y se confirma solo si está aprobado, si `external_reference` es esa reserva, si el monto y la moneda (ARS) son los de la seña y si el cobrador es la cuenta de Mercado Pago de ese negocio. Lo demás se anota y no confirma. Detalle en decisiones.md.

## Panel (con `ADMIN_CLAVE`)

Para Aparecé, no para agentes. Van con el encabezado `X-Clave: <ADMIN_CLAVE>`. Sin `ADMIN_CLAVE` configurada responden 503 («Falta configurar ADMIN_CLAVE…»); con una clave equivocada, 401. Tienen el mismo límite por IP que los POST de arriba.

| Ruta | Qué hace |
| --- | --- |
| `POST /api/reservas/admin/negocios/{negocio_id}/mercadopago/conexion` | Devuelve `{"negocio_id", "link", "vence"}`: el link para mandarle al dueño del negocio, que lo abre, entra a SU Mercado Pago y acepta. Vence en 60 minutos y se usa una sola vez; pedir otro anula el anterior. 503 si falta una variable de Mercado Pago (dice cuál, nunca su valor); 404 si el negocio no existe. |
| `GET /api/reservas/admin/negocios/{negocio_id}/mercadopago` | Si toma señas: `{"negocio_id", "conectado", "toma_senas", "mp_user_id", "token_vence", "faltan_variables", "aviso"}`. Nunca devuelve tokens. |
| `DELETE /api/reservas/admin/negocios/{negocio_id}/mercadopago` | Desconecta: borra los tokens del negocio y deja de tomar señas. Lo mismo que el GET. El permiso en Mercado Pago lo quita el dueño desde su cuenta. |
| `GET /api/reservas/admin/avisos?negocio_id=…` | Los últimos 100 avisos para los negocios: pagos para devolver (`pago_sin_turno`, `pago_doble`), pagos que no coinciden con la seña (`pago_no_coincide`), señas devueltas o con contracargo de una reserva confirmada (`sena_devuelta`), Mercado Pago conectado (`mp_conectado`), que no deja renovar el permiso y hay que volver a conectar antes de la fecha de corte del panel (`mp_reconectar`) o sin permiso (`mp_sin_cobro`). Cada uno con `tipo`, `texto`, `reserva_id` y `mp_payment_id` (el número de operación en Mercado Pago). Sin datos del cliente. |

Ejemplo de `GET …/mercadopago` con el negocio conectado:

```json
{
  "negocio_id": "consultorio-sonrisas",
  "conectado": true,
  "toma_senas": true,
  "mp_user_id": "123456789",
  "token_vence": "2027-06-13T10:00:00-03:00",
  "faltan_variables": [],
  "aviso": "Toma señas con su Mercado Pago."
}
```

`aviso` dice en una línea por qué toma señas o no:

- «Toma señas con su Mercado Pago.»
- «Toma señas, pero Mercado Pago no dejó renovar el permiso: el negocio tiene que volver a conectar su Mercado Pago antes del 13/06/2027 a las 09:15 o deja de tomar señas.» La fecha es la de corte: el permiso vence a las 10:00, pero deja de tomar señas nuevas una retención (15 minutos) y 30 minutos antes, para poder comprobar el pago de la última. Ojo: si el dueño quitó el permiso desde su cuenta, deja de tomar señas en la próxima reserva con seña (Mercado Pago rechaza el token), y el panel pasa a «todavía no conectó».
- «No toma señas: Mercado Pago no dejó renovar el permiso y vence el 13/06/2027 a las 10:00, antes de que se pueda comprobar el pago de una seña nueva. El negocio tiene que volver a conectar su Mercado Pago.»: el caso anterior, cuando al permiso le queda menos que una retención y 30 minutos.
- «No toma señas: falta configurar …» (nombra las variables; si `RESERVAS_CLAVE_CIFRADO` está pero es corta, agrega «(tiene que tener al menos 32 caracteres)»).
- «No toma señas: el negocio todavía no conectó su Mercado Pago.»
- «No toma señas: Mercado Pago no dejó renovar el permiso y ya venció. El negocio tiene que volver a conectar su Mercado Pago.»: el caso anterior, cuando el permiso ya venció (en la próxima vuelta de la tarea pasa a «todavía no conectó»).
- «No toma señas: el permiso de Mercado Pago venció y no se pudo renovar (…)…»: Mercado Pago no responde o rechaza las credenciales de la aplicación; se reintenta solo.
- «No toma señas: su permiso de Mercado Pago no se puede leer con la RESERVAS_CLAVE_CIFRADO de ahora (¿cambió?)…».
- En el demo: «Negocio de demostración: su seña es simulada (para cobrar de verdad, RESERVAS_DEMO_COBRA=1).», o con `RESERVAS_DEMO_COBRA=1`, «Negocio de demostración: su seña sigue simulada (no hay link de pago) hasta que conecte su Mercado Pago.» (o hasta que se configure lo que falta).
