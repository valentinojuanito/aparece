# Mostrar el puente: demo en vivo y video

Cómo mostrar «te encuentran y te reservan» en una charla, una reunión o un video. Todo con negocios inventados: el **Consultorio Demo** (`consultorio-demo`) y la **Estética Demo** (`estetica-demo`) y, para el buscador entre negocios, **Dental Palermo Demo** (`dental-demo`) y **Sonrisas Belgrano Demo** (`sonrisas-demo`). Siempre se dice que son de demostración; la pantalla lo dice arriba, todo el tiempo.

Lo que no se dice nunca: que la IA va a nombrar o recomendar al negocio. Lo que se muestra es que, **cuando alguien le pide un turno a un asistente que tiene el puente conectado**, el asistente reserva con los horarios reales del negocio, y que el negocio lo ve en su agenda.

**Para una charla de venta de 10 minutos, con el celular:** [`guion-demo-enero.md`](guion-demo-enero.md), 5 minutos paso por paso, con capturas.

## Qué tiene cada demo

Los cuatro están completos, como un negocio de verdad. Todo es inventado y las pantallas y las tools lo dicen. Ninguno tiene dirección, teléfono ni matrícula: podrían ser de alguien.

| | Consultorio Demo | Estética Demo | Dental Palermo Demo | Sonrisas Belgrano Demo |
| --- | --- | --- | --- | --- |
| Dónde | Palermo, CABA | Centro, La Plata | Palermo, CABA | Belgrano, CABA |
| Servicios y precios | Consulta $25.000 (seña $5.000), Limpieza $35.000, Blanqueamiento $120.000 | Limpieza facial $35.000, Perfilado de cejas $18.000, Depilación láser $40.000 (seña $5.000) | Limpieza dental $35.000, Consulta $20.000, Blanqueamiento $120.000 (seña $10.000) | Limpieza dental $28.000 (seña $5.000), Consulta $18.000 |
| Se devuelve la seña avisando | 24 horas antes | 48 horas antes | 24 horas antes | 48 horas antes |
| Tolerancia | 10 minutos | 10 minutos | 10 minutos | 15 minutos |
| Coberturas | Particular, OSDE, Swiss Medical, Galeno | Particular, OSDE, IOMA | Particular, OSDE, Omint, Medifé | Particular, Swiss Medical, IOMA |

Además, los cuatro:

- Tienen **3 preguntas frecuentes**: cómo llegar, si atienden con obra social y qué llevar.
- Tienen **2 o 3 turnos ya tomados por día**, de hoy a 14 días más. Son horarios ocupados por el negocio, sin datos de nadie: no son reservas ni cuentan en los números. Un día al que ya le queda poco lugar no se toca. Se suman solos, un día más cada día; no hay que correr nada. En la agenda salen como «Ocupado».
- **No atienden los feriados nacionales:** el 25/12 y el 1/1 no ofrecen nada.

Todo esto lo carga la semilla en cada publicación. Completa lo que falta y no pisa lo que alguien cambió desde el panel, con una sola excepción: una seña de $500 (la del video del pago real) vuelve a $5.000, salvo que `RESERVAS_DEMO_COBRA` esté prendida.

**Entre una charla y otra, la demo se deja como nueva con un botón:** está al final de la agenda del negocio de demostración, abierta con su link privado. Borra las reservas de prueba, la lista de espera y lo que se ocupó o se cerró, solo en ese negocio. En uno real no existe, y la API responde 403.

## Demo en vivo: 2 minutos, 4 pasos

Las frases entre comillas son para decir en voz alta. Sin palabras técnicas.

**1. Claude reserva (40 s).** En Claude, con el conector «Aparecé reservas» prendido, escribí: *«Quiero un turno de limpieza en el Consultorio Demo para mañana a la mañana. Me llamo Juana Prueba, mi teléfono es 221 555-0101.»*
> «Le pido un turno como se lo pediría cualquiera. Claude mira los horarios libres del consultorio, me ofrece los que hay y lo reserva. No inventa: solo puede ofrecer los horarios que el consultorio tiene libres.»

**2. La seña (25 s).** No se paga en vivo: mostrá el video corto del pago real (ver «Antes»).
> «Si el turno pide seña, se paga con Mercado Pago, en la cuenta del consultorio. La plata nunca pasa por nosotros. Cuando el pago se confirma, el turno queda confirmado solo.»

**3. El link y el QR (25 s).** Abrí la página para compartir del consultorio y mostrá el QR. Escanealo con el celular: abre la página para reservar.
> «El mismo consultorio tiene su link para Instagram, WhatsApp y un QR para el mostrador. Quien no usa IA reserva desde ahí, en el celular.»

**4. La agenda (30 s).** Mostrá la agenda: el turno de Juana ya está, con «Por Claude» o «Por el QR» según por dónde entró.
> «Y el consultorio ve todo en su agenda, en el momento: de dónde vino cada turno y si pagó la seña. Del paciente se ve solo la inicial.»

Cerrá con: «Es un consultorio de demostración, con datos inventados. Con un negocio real es lo mismo, con sus horarios y su Mercado Pago.»

### Qué tener abierto (antes de empezar)

En la compu, cada cosa en su pestaña:
1. Claude, con un chat nuevo y el conector «Aparecé reservas» prendido (deploy.md, paso 6).
2. El video del pago real (ver abajo), listo para darle play.
3. La página para compartir: `https://aparece-reservas-web.onrender.com/reservar/compartir/?n=consultorio-demo`.
4. La agenda: `https://aparece-reservas-web.onrender.com/reservar/agenda/?n=consultorio-demo`.

En el celular: la cámara, para el QR.

**Dos minutos antes**, recargá la agenda: eso despierta a la API (en el plan gratis se duerme y tarda un minuto en despertar). Fijate también que haya horarios hoy o mañana: la agenda muestra solo esos dos días. El consultorio atiende de lunes a viernes de 9 a 18 y los sábados de 9 a 13. El sábado a la tarde, y el domingo hasta la noche, pedí el turno «para el lunes» y avisá que la agenda lo va a mostrar ese día; o usá la Estética Demo (martes a viernes de 10 a 19 y sábados de 9 a 14). **Los feriados nacionales no hay turnos en ningún demo:** si hoy o mañana es feriado, pedilo para el día hábil que sigue.

### Si algo sale mal

- **Render tarda (la página dice «Estamos abriendo la agenda» o «No hay respuesta de la API»).** Decí «el servidor de prueba se está despertando» y seguí con el paso que no lo necesita (el video de la seña). Si pasado un minuto sigue igual, pasá el video del demo grabado (abajo): muestra lo mismo.
- **Claude ofrece un horario que no salió de la lista, o lo inventa.** Pedile: *«Mostrame los horarios libres que tiene el consultorio»*. Claude solo puede reservar con los horarios que le da el puente: uno inventado no se reserva. Decilo así: «Lo bueno es que no puede reservar un horario que no existe».
- **Claude pide el motivo de la consulta, síntomas o algún dato de salud.** Respondé: *«No hace falta, reservá solo con mi nombre y teléfono»*. Y decí: «El sistema no guarda datos de salud: no tiene dónde. Solo nombre y teléfono».
- **Claude no encuentra el consultorio.** Que diga «Consultorio Demo» con la palabra «demo»: los negocios de demostración salen solo así, para no mezclarse con los reales.
- **El QR no abre en el celular.** Copiá el link común de la página para compartir y abrilo en la compu: es la misma página.

## El buscador entre negocios: 1 minuto, 3 pasos

Para mostrar que la persona no tiene que conocer el negocio: le dice al asistente qué quiere y compara. Con los tres consultorios de demostración (Consultorio Demo, Dental Palermo Demo y Sonrisas Belgrano Demo). La palabra «demo» va en el pedido: sin ella el buscador mira solo negocios reales, y hoy no hay ninguno habilitado.

**1. Buscar sin nombrar un negocio (20 s).** En Claude, con el conector prendido: *«Buscame una limpieza dental demo en la ciudad de Buenos Aires para mañana a la tarde, hasta $40.000.»*
> «No le digo a qué consultorio quiero ir. Le digo qué necesito, dónde, cuándo y cuánto quiero gastar, y busca en todos los negocios que usan Aparecé.»

**2. Comparar (20 s).** Claude muestra las opciones con precio, seña, horarios y política de cancelación. Preguntale: *«¿Por qué me mostrás primero ese?»*
> «Cada opción dice por qué está donde está: primero las que cumplen todo lo que pedí, después la que tiene turno antes, la más cercana y la más barata. Ningún negocio paga para salir primero, y no hay reseñas inventadas.»

**3. Reservar la que elija (20 s).** *«Reservame en el más barato, en el primer horario. Me llamo Juana Prueba, mi teléfono es 221 555-0101.»* Claude lee la política de cancelación de ese consultorio y reserva.
> «Y reserva ahí mismo, con el horario real de ese consultorio. Si pide seña, me da el link para pagarla con el Mercado Pago del negocio.»

Lo mismo en la web, sin asistente: `https://aparece-reservas-web.onrender.com/reservar/buscar/`, con «limpieza dental demo» en «¿Qué servicio buscás?».

- **Claude busca un negocio por el nombre en vez de comparar.** Decile: *«No conozco ninguno: buscame turnos en los que haya»*.
- **No aparece nada.** Fijate que el pedido diga «demo» y que el día tenga atención: los tres atienden de lunes a viernes; el sábado a la tarde, el domingo y los feriados no hay turnos, y el buscador lo dice y sugiere otro día.

## Antes: grabar el pago real (una sola vez)

El paso 2 usa un video del pago de verdad, porque en vivo no se paga. Se graba una vez, con el celular grabando la pantalla:

1. Seguí deploy.md, paso 9, «Con un pago real chico»: el Consultorio Demo cobra con una cuenta de Mercado Pago que no sea la de Aparecé, y la seña baja a un monto chico.
2. Reservá una *Consulta* desde `https://aparece-reservas-web.onrender.com/reservar/?n=consultorio-demo` en el celular, pagá la seña y esperá a que la pantalla diga que la seña está paga. Grabá todo, de la reserva a la confirmación.
3. Recortalo a 20 o 25 segundos. Devolvé la plata desde la cuenta que cobró.
4. Volvé el demo a seña simulada (abajo).

## Volver el demo a seña simulada

Después de grabar el pago, para que nadie pague de verdad en una demo:

1. **Desconectá el Mercado Pago del Consultorio Demo** cuando no haya señas en curso: en `/docs`, **DELETE `/api/reservas/admin/negocios/consultorio-demo/mercadopago`** con la `ADMIN_CLAVE` (deploy.md, paso 5). Si la respuesta dice que quedaron links abiertos, esperá a la hora que dice.
2. **En Render, sacá `RESERVAS_DEMO_COBRA`** del servicio `aparece-reservas-api` (y `MP_RESERVAS_TOKENS_DE_PRUEBA`, si estaba). *Save and deploy*.
3. **Si bajaste la seña a $500**, vuelve sola a $5.000 al publicar el paso 2 (lo hace la semilla cuando `RESERVAS_DEMO_COBRA` no está). Si la bajaste a otro monto, en Neon: `UPDATE res_servicios SET sena = 5000 WHERE id = 'demo-consulta';`.
4. **Comprobalo:** `python scripts/chequeo_render.py --url https://aparece-reservas-api.onrender.com` tiene que decir «El demo cobra de verdad: no». En la página para reservar, la *Consulta* dice «seña $5.000 (simulada)».

La **Estética Demo** no cobra nunca, aunque `RESERVAS_DEMO_COBRA` esté prendida o alguien le conecte un Mercado Pago: sirve para mostrar la seña simulada sin tocar nada.

## Video de 40 a 60 segundos, en 6 tomas

Vertical (celular, 390×844 o 1080×1920), con subtítulos: casi todos lo ven sin sonido. Cada toma con un texto corto en pantalla.

| Toma | Qué se ve | Texto en pantalla | Segundos |
| --- | --- | --- | --- |
| 1 | Claude: «Quiero un turno de limpieza en el Consultorio Demo para mañana a la mañana». | «Le pedís un turno a Claude» | 6 a 8 |
| 2 | Claude muestra los horarios libres y reserva. | «Reserva con los horarios reales del consultorio» | 8 a 10 |
| 3 | El video del pago con Mercado Pago, hasta «seña paga». | «La seña se paga en la cuenta del consultorio» | 8 a 12 |
| 4 | El QR del mostrador y el celular que lo escanea. | «O reservás desde el QR» | 6 a 8 |
| 5 | La agenda: el turno aparece solo, con «Por el QR» o «Por Claude». | «El consultorio lo ve en su agenda, en el momento» | 8 a 12 |
| 6 | El logo de Aparecé y el link `aparece.com.ar`. | «Negocio de demostración, con datos inventados. Aparecé: te encuentran y te reservan.» | 4 a 6 |

Las tomas 4 y 5 salen del script, grabadas en la compu contra una copia local (README, «El video del demo»): `node scripts/grabar-demo.mjs` reserva *Limpieza* desde el QR como «Juana Prueba» y graba la agenda mostrándola. Si la agenda que ya estaba abierta no la muestra en 20 segundos, el script falla: no hay video con trampa. El aviso de demostración queda arriba todo el tiempo y tiene que verse en el video.

### Versión de 20 segundos para LinkedIn

Tres tomas: la 1 (Claude reserva, 7 s), la 5 (la agenda, 8 s) y la 6 (cierre, 5 s). Texto del post, sin prometer resultados:

> Probamos el puente de reservas de Aparecé con un consultorio de demostración: le pedís un turno a Claude, reserva con los horarios reales del negocio, la seña se cobra en la cuenta del negocio y el turno aparece en su agenda. Datos inventados, recorrido real.
