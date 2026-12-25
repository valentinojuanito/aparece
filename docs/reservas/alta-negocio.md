# Dar de alta un negocio

Guía para hacer el alta con el dueño al lado, en unos 10 minutos. No hace falta saber programar: todo se hace en pantallas.

Vas a usar:

- **La pantalla de alta:** `https://reservas.aparece.com.ar/admin/reservas/alta/` (la dirección vieja, `https://aparece-reservas-web.onrender.com/admin/reservas/alta/`, pasa sola a esta). Pide la clave del panel, `ADMIN_CLAVE`. La clave queda solo en esa pestaña. **Nunca se la des a un negocio ni la escribas en su celular:** abre los datos de todos.
- **El celular del dueño**, para conectar su Mercado Pago y guardar su agenda.

## 1. Antes: qué pedirle al dueño

| Qué | Para qué | Si no lo tiene |
| --- | --- | --- |
| Nombre del negocio, zona y dirección | Es lo que ve quien reserva | Si atiende en su casa o no quiere publicarla, desmarcá «Mostrarla a la gente»: no sale en ningún lado |
| Su mail | Ahí le llega un aviso por cada turno | Es obligatorio |
| Teléfono del negocio (opcional) | Para que quien reservó se pueda comunicar | Queda vacío |
| Los servicios que quiere ofrecer y cuánto dura cada uno | Con 2 o 3 alcanza para empezar; después se suman | Mínimo uno |
| El precio de cada uno (opcional) | Se muestra al reservar | Queda sin publicar |
| La seña de cada uno | Lo que paga la persona para guardar el turno. 0 es sin seña | Empezá sin seña: se cambia después |
| Quiénes atienden | Cada profesional tiene su agenda | Si atiende solo, no se carga nadie |
| Días y horarios, con el corte del mediodía | De ahí salen los turnos libres | |
| ¿Atiende los feriados? | Si no, los feriados nacionales no se ofrecen turnos: no hay que cargarlos | Dejalo sin marcar: puede abrir uno puntual desde su agenda |
| Vacaciones y otros días que ya sabe que cierra | Esos días no se ofrecen turnos | Los cierra después desde su agenda |
| De cada 10 turnos, ¿a cuántos le faltan hoy? (opcional) | Se lo muestra su agenda al lado de lo medido, como «antes, según el negocio». Que lo diga a ojo | Queda vacío |
| A qué hora hay alguien para atender el teléfono | Solo para contar, en el resumen de los lunes, cuántas reservas entraron fuera de ese horario | Queda de lunes a viernes de 9 a 19 |
| ¿Da turnos por WhatsApp, por teléfono o en el mostrador? | **Si los da, hay que cargarlos en la agenda** (paso 4): si no, alguien puede reservar esa misma hora | |

No le pidas contraseñas de nada. No anotes nada de sus pacientes ni motivos de consulta: no hay dónde cargarlo, a propósito.

## 2. El alta

1. Abrí la pantalla de alta, poné la clave y tocá *Dar de alta un negocio*.
2. **Paso 1, Negocio.** Al escribir el nombre se arma solo el identificador, por ejemplo `consultorio-dra-perez`. Va en su link y en su QR: miralo bien con el dueño. **Después de guardar no se puede cambiar.**
3. **Paso 2, Servicios.** Nombre, minutos, precio y seña. Poné nombres como los diría un paciente («Limpieza dental»).
4. **Paso 3, Horario.** Los días que atiende, con el corte del mediodía si lo hay (para no tipearlo, ver «Armar la turnera en 5 minutos», abajo), el horario del mostrador (no cambia cuándo hay turnos) y los días cerrados. **Atiende los feriados** va sin marcar, salvo que trabaje todos: así no se ofrecen turnos en los feriados nacionales. Los feriados de la provincia o de la ciudad y los días «puente» no están en la lista: si cierra, cargalos como días cerrados.
5. *Dar de alta*. Aparece la pantalla **Listo**, con todo lo que se lleva el dueño y un botón *Copiar* en cada cosa.

Si se corta a la mitad, lo cargado queda en esa pestaña (no la cierres): *Seguir con lo que quedó a medias*. Para cambiar algo después, entrá a la misma pantalla y tocá el negocio. Los turnos que ya estaban reservados conservan el servicio, el precio y la seña que tenían.

Apenas guardás, los servicios **sin seña** ya se pueden reservar. Los que tienen seña, recién cuando conecta su Mercado Pago.

## Armar la turnera en 5 minutos

La turnera es el horario de cada profesional. Se carga una vez y se repite sola: nadie la carga mes a mes.

**1. Arrancá con la de ejemplo (1 minuto).** En el alta, elegí el rubro y tocá *Cargar la turnera de ejemplo de…* (el botón nombra el rubro y aparece mientras no haya ningún servicio ni horario escrito: nunca pisa lo que ya cargaste). Deja cargados los días, las franjas con el corte del mediodía y los servicios típicos con su duración. Los precios y las señas van vacíos a propósito: los dice el negocio. Hay de odontología, estética, peluquería y kinesiología.

**2. O pegá el horario como te lo mandó (1 minuto).** Si el dueño te escribió el horario por WhatsApp, tocá *Pasame tu horario*, pegá el texto tal cual y tocá *Armar borrador*. Por ejemplo:

> lunes a viernes de 9 a 13 y de 15 a 19, sábados de 9 a 12, cada 30, la Dra. Paz solo martes y jueves

Aparece la semana dibujada, por profesional. No se guarda nada hasta que toques *Usar este horario* (en el alta) o *Confirmar* (en «Mis horarios»).

- Si algo no se entiende, **pregunta en vez de inventar**: «de 3 a 7: ¿es de 15:00 a 19:00?». Preguntale al dueño y corregí el texto o la franja.
- Lo que no es un horario queda en «Esto no lo usé» y no hace nada. El texto es un dato: no puede cambiar precios, aprobar nada ni tocar turnos.
- El texto no se guarda.

**Si el texto es muy enredado**, pasáselo a Claude con este mensaje y pegá la respuesta en *Pegar turnera*:

```
Convertí este horario de un negocio a JSON con este formato exacto y nada más (sin texto antes ni después):

{"grilla_minutos": 30,
 "profesionales": [
   {"nombre": "Dra. Paz", "horario": [{"dia": 1, "desde": "09:00", "hasta": "13:00"}]},
   {"nombre": null, "horario": [{"dia": 0, "desde": "09:00", "hasta": "13:00"}]}
 ]}

Reglas: "dia" va de 0 (lunes) a 6 (domingo). Las horas van en 24 horas, "HH:MM", en múltiplos de 5 minutos.
Una franja por cada tramo: si corta al mediodía son dos franjas ese día. "nombre": null es el horario de todos los que
no tienen uno propio. "grilla_minutos" es cada cuánto empieza un turno (múltiplo de 5); si el texto no lo dice, null.
No inventes nada: si algo no está claro, dejalo afuera y decime qué falta preguntar, en una línea aparte del JSON.
No pongas nombres de pacientes, precios ni ningún otro dato.

El horario:
(pegá acá el texto del negocio)
```

«Pegar turnera» valida todo de nuevo (franjas al revés, que se pisan, campos de más): lo que diga Claude no entra sin pasar por ahí.

**3. Cargá los turnos que ya tenía dados (2 minutos).** En «Mis horarios» → *Turnos que ya tenías dados*. De a varios, o desde una planilla guardada como CSV con columnas de fecha, hora, duración y profesional. Entran como horarios ocupados, **sin nombre ni teléfono**: de la planilla se usan solo esas cuatro columnas y el resto no sale del celular. Si no los cargás, alguien puede reservar esa misma hora.

**4. Que el dueño la mire y la confirme (1 minuto).** Mandale el link privado de su agenda. En *Mis horarios* ve la semana de cada profesional. Si está bien, toca *Confirmar mi turnera*. Queda «lista para revisar».

**5. Aprobala vos.** En el panel, *Cambios de los negocios* → *Para aprobar* → *Aprobar*. También está en la ficha del negocio (*Su turnera* → *Aprobar la turnera*) y en sus «Mis horarios», si entraste con la clave. **Hasta ese momento no se ofrece ningún turno**, ni en su página ni a un asistente. Es una sola vez por negocio: después el dueño cambia sus horarios solo y vale al instante.

Si en el alta no marcás «Es una turnera de ejemplo», el negocio nace aprobado: es para cuando cargaste el horario con el dueño al lado.

«Cada cuánto empieza un turno» (cada 15, 20, 30 minutos) se elige en el paso 3 del alta. El dueño no lo cambia desde «Mis horarios»: si su texto dice otra cosa, la pantalla le avisa que te lo pida.

Cómo se ve: `docs/reservas/capturas-turnera/`.

### Después: «Mis horarios»

Desde el link privado de su agenda, el dueño puede:

- **Cambiar el horario de un profesional**, desde hoy o «desde tal fecha» (por ejemplo, el horario de verano desde el 2 de enero).
- **Un día con otro horario**: «el martes 15 atiendo de 16 a 18». También sirve para abrir un día que normalmente no atiende, como un sábado.
- **Ver el historial** (qué cambió, cuándo, y si fue él o Aparecé) y **deshacer el último cambio**.

Cambiar el horario **nunca cancela ni mueve un turno que ya estaba dado**. Si queda alguno fuera del horario nuevo, lo avisa ahí mismo: sigue en pie hasta que el dueño lo mueva o lo cancele desde la agenda.

Vos ves todos los cambios en *Cambios de los negocios*. Arriba aparecen los raros, sin frenar nada: un negocio que quedó sin horarios en los próximos 30 días, o que abre de noche o un domingo que antes no atendía. Desde ahí también podés deshacer.

## 3. Conectar su Mercado Pago

Solo si algún servicio tiene seña.

1. En *Listo*, tocá *Pedir el link* y mandáselo por WhatsApp. **Vence en 60 minutos y sirve una sola vez.** Si se pasa, pedí otro.
2. Lo abre él, en su celular, con **su** cuenta de Mercado Pago (la del negocio), y acepta.
3. Tiene que ver «Mercado Pago conectado».

La seña le llega directo a su cuenta. Aparecé no toca esa plata ni le cobra comisión; Mercado Pago le descuenta la suya, como en cualquier cobro.

Mientras los negocios reales no estén habilitados (`RESERVAS_SOLO_DEMO` en `1`), en lugar del link sale un aviso que lo dice. No es un error: ver «Antes de la primera seña», abajo.

## 4. Mostrarle su agenda

1. En *Listo*, copiá **el link privado de su agenda** y mandáselo solo a él. **Sale una sola vez.** Que lo abra y lo guarde en la pantalla de inicio del celular.
2. Explicale que ese link es una llave: quien lo tenga ve sus turnos. Si lo pierde o se lo pasó a alguien, toca *Cambiar mi link* en su agenda y el viejo deja de andar al instante. Si ya no puede entrar, se lo cambiás vos desde la pantalla de alta.
3. **Practiquen juntos un turno que dio por WhatsApp:**
   - *Ocupar horario* → elige el día, la hora y el servicio (o cuánto dura) → *Ocupar*.
   - Abrí su link de reservas y mostrale que esa hora ya no se ofrece.
   - Toca *Liberar* y la hora vuelve.
4. Mostrale *Recordar por WhatsApp*, en los turnos de hoy y mañana: abre su WhatsApp con el mensaje escrito, lo lee y lo manda él. Si la persona contesta que no puede, cancela el turno en la agenda y la persona reserva otro día. (Mientras `RESERVAS_SOLO_DEMO` esté en 1, el botón aparece solo en los negocios marcados «de prueba»: para probarlo vos, tildá *Es un negocio de prueba* en el paso 1 del alta. En el de un cliente, dejalo sin tildar.)
   Mostrale también *Ver teléfono*, en cada turno confirmado: el teléfono de la persona no va en los mails, se ve ahí. Para un turno que ya no está en la lista (uno cancelado, o una seña que entró sin turno), abajo está *Buscar el teléfono de un turno*: copia el número de reserva del mail. En un negocio de demostración no aparece.
5. Mostrale *No atiendo* y *Hoy no llego*, para cuando no puede atender: está en «Qué hacer cuando no podés atender», abajo. *Cerrar días* sigue estando, para cerrar días enteros de todo el negocio. Con cualquiera de los tres, los turnos que ya estaban reservados **siguen en pie**: le quedan arriba de todo, en *Hay que moverlos*, y tiene que avisarles él.
6. Mostrale *Feriados que vienen*, abajo en su agenda: están cerrados solos. Si uno sí atiende, toca *Abrir ese día*. Si ya tenía un turno dado en un feriado, lo ve con el aviso «Es feriado»: el turno sigue en pie, y si no lo va a atender lo cancela él.
7. Mostrale *Vino* y *Faltó*, que aparecen cuando termina el turno. Si se equivoca, tiene 24 horas para tocar *Deshacer*. Con 10 turnos marcados en una semana, arriba le sale su tasa de faltas; con menos dice «sin datos suficientes». Si se olvidó, los de los últimos 7 días están en *Días anteriores*.

La frase para que le quede: «Cada vez que des un turno por WhatsApp o por teléfono, ocupalo acá. Son dos toques. Si no, otra persona puede reservar esa hora».

(Cuando un negocio use su propio sistema de turnos conectado al puente, lo que anote allá ya ocupa la hora. Hoy no hay ninguno conectado: ver [`agendas.md`](agendas.md).)

Si la hora ya tiene una reserva, le dice «Ya hay una reserva a esa hora» y no cambia nada: gana la que estaba primero.

## Qué hacer cuando no podés atender

Para leérselo al dueño, o mandárselo tal cual.

**Sabés de antes que no vas a estar** (vacaciones, un curso, un trámite, los jueves a la tarde). En tu agenda, tocá **No atiendo**:

1. Elegí quién no atiende (todos o un profesional), desde qué día y hasta cuál. Puede ser todo el día o unas horas, y repetirse cada semana o cada dos.
2. Tocá *Ver el resumen*. Te dice en una frase cómo va a quedar y te muestra los turnos que ya diste en ese tiempo.
3. Por cada turno, elegí: *Lo atiendo igual*, *Lo atiende otro profesional* (sale solo si hay otro libre a esa hora) o *Hay que moverlo*.
4. Tocá *Guardar*. Desde ese momento, esos horarios no se ofrecen más.

**Se te complicó hoy.** Tocá **Hoy no llego**, elegí quién y *Confirmar*. Se cierra desde ese momento hasta el final del día, y te muestra los turnos de hoy por hora: avisale primero a quien viene antes.

Lo que tenés que saber:

- **Ningún turno se cancela ni se mueve solo, y a nadie le llega un aviso.** Avisale vos: en cada turno tenés *Ver teléfono*.
- Los turnos que quedaron sin resolver están **arriba de todo en tu agenda**, en *Hay que moverlos*, hasta que elijas qué hacés con cada uno.
- *Hay que moverlo* no lo mueve solo. En ese turno tocá **Avisar por WhatsApp**: se abre WhatsApp con el mensaje ya escrito y un link para que la persona elija otro horario o cancele. Lo mandás vos, de a un turno; nada sale solo.
- Si después de avisar cambiás de idea (marcás *Lo atiendo igual*, lo pasás a otro profesional o borrás el «No atiendo»), el link que mandaste deja de andar y el turno sigue como estaba. Avisale vos a la persona.
- Con ese link la persona pasa el turno a otro horario **con la seña que ya pagó**, sin pagar de nuevo. El link sirve para ese turno solo, una vez, y vence cuando pasa la fecha. Si avisás de nuevo, el link anterior deja de andar.
- Si la persona prefiere cancelar y había pagado seña, en tu agenda aparece **«Devolver la seña de $…»**. La devolvés vos desde tu Mercado Pago y tocás *Ya la devolví*. Aparecé no mueve plata. Lo mismo si el turno lo cancelás vos.
- ¿No usa WhatsApp o no contesta? Llamala (*Ver teléfono*) y arreglalo de palabra; si no puede venir, cancelá el turno desde la agenda.
- ¿Volvés antes? En *No atiendo*, tocá *Acortar*. ¿Te equivocaste? *Borrar*. Esos horarios vuelven a ofrecerse.
- El rótulo (Vacaciones, Trámite…) es para vos. No lo ve quien reserva.

Cómo se ve: `docs/reservas/capturas-ausencias/` y, lo de avisar y cambiar el horario, `docs/reservas/capturas-reprogramar/`.

## 5. Poner el link donde lo ven sus clientes

- **Instagram:** *Editar perfil* → *Enlaces* → pegar el link de Instagram, que está en «Cartel, historia y más links» (en *Listo*, debajo del QR).
- **Google:** en *Listo*, copiá el link **Para Google**. En su Perfil de Negocio, *Editar perfil* → «Enlaces de citas» (según el rubro, Google lo llama «Reservas») → pegar y guardar. Google puede tardar en mostrarlo y no todos los rubros tienen ese campo. Si no está, que lo ponga como sitio web solo si no tiene uno.
- **Mostrador:** el QR está en *Listo* y el cartel, en «Cartel, historia y más links». Si arriba dice que es un QR de prueba, **no lo imprimas**: la dirección va a cambiar.

Usá el link de cada lugar y no uno para todo: así se ve de dónde llega cada reserva.

## 6. Qué decirle de la seña y la cancelación

- La reserva se confirma sola cuando Mercado Pago aprueba el pago. Si la persona no paga en 15 minutos, el horario se libera.
- **La devolución no es automática.** Si alguien cancela y corresponde devolver, la hace el negocio desde su Mercado Pago (en la actividad, tocando el cobro). Aparecé no puede devolver: la plata nunca pasa por nosotros.
- Que defina ahora qué hace con la seña cuando le cancelan, y con cuánta anticipación. Que sea lo mismo para todos. Eso se carga en «Ficha y política» (abajo) y es lo que la persona lee antes de pagar.
- Puede pasar que un pago entre tarde, cuando otra persona ya tomó esa hora. Le llega un mail: devuelve la seña o acuerda otro horario.
- No le prometas cuántas reservas va a tener ni que la IA lo va a nombrar. Lo que hacemos es que, cuando lo encuentran, puedan reservar.

## 7. La ficha y la política de cancelación

En el alta (`/admin/reservas/alta`), al lado de cada negocio está «Ficha y política». Es lo que ven las personas y los asistentes para comparar negocios; todo es opcional y nada se inventa.

- **Dónde queda:** localidad y barrio, de una lista. La latitud y la longitud son opcionales: se guardan redondeadas (unos 100 metros) y no se muestran; van a servir para decir a qué distancia queda. La dirección exacta sale solo si en el alta quedó marcada «Mostrarla a la gente».
- **Matrícula:** el número lo carga el negocio. La gente lo ve recién cuando Aparecé lo comprobó: el botón «La comprobamos: marcarla como verificada» es nuestro, se toca después de mirar el registro del colegio, y si el número cambia hay que verificarlo de nuevo.
- **Obras sociales y prepagas:** de una lista fija. «Particular» es una más.
- **Política de cancelación:** tres datos. Con cuántas horas de aviso se devuelve la seña (0 = no se devuelve nunca), si la seña se descuenta del precio y cuántos minutos de tolerancia hay. Con eso el sistema arma el texto, siempre igual; el dueño no escribe la política. Cada cambio es una versión nueva: vale para las reservas nuevas, y cada reserva ya hecha conserva la que aceptó. Una vez cargada, se cambia pero no se borra.
- **Preguntas frecuentes:** hasta 5 (pregunta de hasta 120 caracteres, respuesta de hasta 400), para su página. Sin links, sin datos de pacientes y sin prometer resultados.

Un negocio real que pide seña **tiene que tener la política cargada** antes de cobrar: si no, la persona lee «el negocio todavía no cargó su política» justo antes de pagar, y la lista de habilitación lo marca.

La misma pantalla tiene, abajo, las fichas de los cuatro negocios de demostración, para probar.

## Antes de la primera seña de un negocio real

Mientras falte algo de esta lista, `RESERVAS_SOLO_DEMO` queda en `1` y ningún negocio real cobra ni recibe mails. Lo pone en `0` Valentino, y nadie más. La lista la muestra el chequeo ([`deploy.md`](deploy.md), sección 12), que termina con «Se puede habilitar: sí» o «no, faltan: …».

1. **Webhook de Mercado Pago:** la clave secreta está cargada y ya entró un aviso con la firma válida.
2. **Remitente propio:** los mails salen de un dominio de Aparecé y no del de prueba de Resend, que no les llega a los pacientes.
3. **Dominio propio:** el link y el QR no apuntan a `onrender.com`, y son de `aparece.com.ar` ([`deploy.md`](deploy.md), sección 17). Con un negocio real ya activo, el chequeo falla hasta que esté.
4. **Plan de Render:** la API está en un plan pago, que no se duerme. Se mira a mano.
5. **Respaldo:** hay uno de menos de 7 días, y alguna vez se restauró uno en una base aparte y tenía las reservas.
6. **Política de cancelación:** la persona la ve antes de pagar, en la web y por un agente, y cada reserva guarda la versión y el texto que aceptó. El chequeo lo mira de verdad: en la base (las columnas y la tabla están, y ningún negocio real activo que pide seña está sin política) y desde afuera (las tools la devuelven y `/reservar` la muestra). La devolución sigue sin ser automática: la hace el negocio.
7. **Demo simulado:** ningún negocio de demostración cobra señas de verdad.
