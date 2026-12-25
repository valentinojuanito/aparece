# Ensayo de Google Calendar con un calendario real (todavía no se corrió)

El conector de Google Calendar (rama `puente-google`, 24/12/2026) está probado **solo contra un Google simulado**, escrito por nosotros con lo que creemos que hace Google. Este es el ensayo que falta: con un cliente OAuth de verdad, una cuenta de Google de prueba y el Consultorio Demo. **No se corrió:** el día que se armó no había cliente OAuth.

Hasta que este ensayo dé bien, no se le conecta el calendario a ningún negocio.

Cómo anda el conector: [`agendas.md`](agendas.md). Por qué se decidió cada cosa y qué quedó sin confirmar: [`decisiones.md`](decisiones.md), «Google Calendar».

## Antes de empezar

1. Hacé el paso 18 de [`deploy.md`](deploy.md) entero (A a G). `RESERVAS_SOLO_DEMO` queda en `1`.
2. Una **cuenta de Google de prueba** (no la tuya de todos los días), cargada como usuario de prueba (paso 18.E). En su calendario, creá un segundo calendario, «Consultorio», para probar la elección.
3. En `/admin/reservas/alta`, un **negocio marcado «de prueba»** con dos profesionales, un servicio sin seña y lunes a viernes de 9 a 18. El Consultorio Demo también sirve, pero lo usa cualquiera: mejor uno propio.
4. Tené abiertos: el panel, Google Calendar con la cuenta de prueba y los *Logs* de `aparece-reservas-api` en Render.

## Lo primero: lo que no pudimos confirmar en la documentación

Desde donde se programó no se podía abrir `developers.google.com`. Estas ocho cosas se asumieron; el ensayo las confirma o las tira. **Anotá al lado qué pasó.**

| # | Qué asumimos | Cómo se ve en el ensayo | Si no es así |
| --- | --- | --- | --- |
| 1 | Los tres permisos son «no sensibles» | Paso 18.D: en qué grupo los pone la consola | Hay que hacer la verificación larga antes de usarlo con clientes (18.H) |
| 2 | `calendar.freebusy` alcanza para un calendario **compartido** con la cuenta (que no es suyo) | Paso 9 | Cambiar a `calendar.events.freebusy` en `google_api.ALCANCES` y volver a pedir el permiso |
| 3 | Crear un evento con el id de uno borrado da 409 | Paso 12 | Ajustar `_crear` en `google.py` con el código que dé |
| 4 | La primera lectura de eventos con fecha de inicio devuelve un cursor | Paso 13: el log no dice «lectura completa» en cada conciliación | Anda igual, pero lee todo cada 4 minutos: quitar `timeMin` de la primera lectura |
| 5 | `freeBusy` acepta un rango de 31 días | Paso 5: se ven horarios a 30 días | Bajar `DIAS_POR_CONSULTA` |
| 6 | Anular un permiso viejo puede cortar el nuevo de la misma cuenta | No se prueba: por eso al reconectar no se anula | — |
| 7 | Google manda avisos a la API sin verificar el dominio aparte | Paso 14: `avisos: true` y el aviso llega | Verificar el dominio de la API en Search Console; mientras tanto cubre la conciliación |
| 8 | Después de desconectar (se anula el permiso) y conectar de nuevo, Aparecé puede seguir usando el «Turnos de Aparecé» que había creado | Paso 21 bis: sigue habiendo uno solo | Se crea otro y queda el viejo en la cuenta: no rompe nada, pero el dueño ve dos; decírselo |

## Los pasos

Cada paso dice qué hacer y **qué tenés que ver**. Si algo no da, frená ahí, copiá el texto del error (no tokens: el log no los tiene) y anotalo abajo.

### Conectar

1. **Pedir el link.** En el panel, en el negocio de prueba: *Conectar su Google Calendar* → *Pedir el link*. **Ves:** un link a `accounts.google.com` que vence en una hora.
2. **Dar el permiso.** Abrí el link en una ventana de incógnito y entrá con la cuenta de prueba. **Ves:** la pantalla de Google con el nombre «Aparecé Reservas» y **tres** permisos: ver tu disponibilidad, ver la lista de tus calendarios, y crear calendarios y manejar los que cree. **Ninguno dice «ver, editar o borrar todos tus calendarios»:** si lo dice, frená. Aceptá los tres.
3. **La vuelta.** **Ves:** «Google Calendar conectado. Falta un paso…». En Google Calendar aparece un calendario nuevo, **«Turnos de Aparecé»**, vacío. La dirección de la página de vuelta tiene `code=` y `state=`: mirá en los *Logs* de Render que esa línea diga `?(oculto)`.
4. **Abrir el link de nuevo.** **Ves:** «Este link ya se usó».
5. **Elegir el calendario.** En el panel: *Ya dio el permiso* → *Elegir calendario*. **Ves:** el principal y «Consultorio», y **no** «Turnos de Aparecé». Elegí el principal, *Guardar*. **Ves:** «Conectado: sus horarios dependen de Google Calendar». En `/reservar/?n=…` se ven los horarios de siempre, hasta 30 días adelante.

### Libre y ocupado

6. **Un evento común.** En el calendario principal, creá «Reunión» mañana de 10 a 11. Esperá un minuto. **Ves:** en `/reservar` no se ofrecen 10:00 ni 10:30 de mañana. En ningún lado de Aparecé aparece la palabra «Reunión».
7. **Todo el día.** Creá un evento de todo el día pasado mañana, marcado «Ocupado». **Ves:** ese día no hay horarios. Cambialo a «Disponible»: en un minuto vuelven.
8. **Repetido y de otra zona.** Creá uno que se repita todos los martes a las 15, y otro con zona horaria de Madrid a las 14 (hora de Madrid). **Ves:** los martes a las 15 no se ofrecen, y el de Madrid tapa las 10 de acá en verano de allá o las 9 en invierno (lo que diga Google al mostrarlo en tu zona).
9. **Un calendario compartido.** Desde otra cuenta de Google, compartile un calendario a la de prueba con «ver solo libre/ocupado» y elegilo para el segundo profesional (*Cambiar qué calendario se mira* → *Uno por profesional*). **Ves:** lo ocupado en ese calendario no se ofrece para ese profesional. *(Asunción 2.)*

### Reservar

10. **Sin seña.** Reservá un turno sin seña desde `/reservar`, con un nombre, un teléfono y un mail inventados. **Ves:** en «Turnos de Aparecé», un evento **«Turno: SERVICIO»** a esa hora. Abrilo: la descripción dice «Reserva … de Aparecé. Quién es y cómo avisarle, en tu agenda de Aparecé.» **No está el nombre, ni el teléfono, ni el mail. No hay invitados.** A la cuenta de prueba no le llegó ningún mail de Google por ese evento.
11. **Cancelar.** Cancelá ese turno desde su pantalla. **Ves:** el evento desaparece de Google en menos de 4 minutos y el horario se vuelve a ofrecer.
12. **Reservar el mismo horario de nuevo.** **Ves:** un evento nuevo, uno solo. *(Asunción 3: si acá da un error, mirá el log.)*
13. **Con seña** (si el negocio de prueba tiene Mercado Pago de prueba conectado; si no, salteálo y anotalo). Reservá un servicio con seña. **Ves:** «Turno (esperando seña)». Pagá. **Ves:** el mismo evento pasa a «Turno: SERVICIO». Dejá vencer otra sin pagar: el evento se borra.

### Cambios hechos en Google

14. **Avisos.** Con `X-Clave`, `GET /api/reservas/admin/negocios/{id}/agenda/google`. **Ves:** `avisos: true`. Mové en Google el evento del paso 12 una hora. **Ves:** en segundos (no en 4 minutos), en el panel aparece un aviso «turno para revisar» y la agenda del dueño lo marca. La reserva **sigue confirmada.** *(Asunción 7: si `avisos` es `false` o tarda 4 minutos, los avisos no están llegando.)*
15. **Borrar un turno en Google.** **Ves:** lo mismo: para revisar, nunca cancelado.
16. **Conflicto** (necesita seña). Reservá con seña y, antes de pagar, creá en el calendario principal un evento a esa hora. Pagá. **Ves:** la reserva queda en «conflicto», el evento «Turno (esperando seña)» se borra, y al mail del negocio de prueba no le llega nada (con `RESERVAS_SOLO_DEMO` en 1 un negocio de prueba no recibe mails: mirá `GET /api/reservas/admin/envios`, estado `sin_destino`).

### Cuando falla

17. **Quitar el permiso.** Con la cuenta de prueba, entrá a [myaccount.google.com/permissions](https://myaccount.google.com/permissions) y quitale el acceso a «Aparecé Reservas». Esperá 5 minutos. **Ves:** el panel dice «Las reservas online están en pausa: Google ya no le da permiso…». `/reservar` no ofrece ningún horario y dice «No pudimos consultar la agenda del negocio». El turno del paso 12 sigue en pie.
18. **Volver a conectar.** *Pedir el link de nuevo*, aceptá. **Ves:** «Google Calendar conectado» y que sigue con los mismos calendarios; **no** se creó otro «Turnos de Aparecé»; la pausa se fue; los horarios vuelven.
19. **Borrar «Turnos de Aparecé»** desde Google. Esperá 5 minutos. **Ves:** pausa, igual que en el 17. Volvé a conectar: se crea uno nuevo y los turnos confirmados por venir se anotan de nuevo en 4 minutos.
20. **El permiso a los 7 días.** Dejá el negocio conectado una semana sin tocarlo. **Ves:** al séptimo día, pausa por `sin_permiso` (la aplicación está en «Prueba»). Es lo esperado, y confirma por qué hay que publicarla antes de usarla con clientes.

### Desconectar

21. *Desconectar Google Calendar*. **Ves:** el bloque vuelve a «Pedir el link»; `/reservar` ofrece los horarios de la agenda de Aparecé; en [myaccount.google.com/permissions](https://myaccount.google.com/permissions) «Aparecé Reservas» ya no está. «Turnos de Aparecé» sigue en Google con lo que tenía: no se borra.

21 bis. **Conectar otra vez después de desconectar.** Pedí el link, aceptá y elegí el mismo calendario. **Ves:** en Google sigue habiendo un solo «Turnos de Aparecé», con los turnos de antes, y a los 4 minutos cada turno confirmado por venir está una sola vez. Si aparecen dos calendarios con ese nombre, anotalo (asunción 8).

21 ter. **Dos negocios con la misma cuenta de Google.** Si tenés dos negocios de prueba, conectá los dos con la misma cuenta de Google y desconectá uno. **Ves:** el otro sigue conectado, ofrece horarios y no queda en pausa. Si queda en pausa, anotalo: hay que decidir qué se le dice a un dueño con dos locales.

### Apagado

22. En Render, borrá `GOOGLE_RESERVAS_CLIENT_SECRET` y *Save and deploy*. **Ves:** el bloque «Conectar su Google Calendar» desaparece del panel y todo lo demás anda igual. Volvé a cargarla.

## Lo que este ensayo no prueba

- **Muchos negocios a la vez** y el límite de uso real de Google. Con un negocio no se llega.
- **Una cuenta de Google Workspace** con reglas de su organización (algunas no dejan dar permisos a aplicaciones de afuera).
- **La verificación de Google:** es un trámite aparte (`deploy.md`, 18.H).
- **Más de un proceso de la API:** el freno por límite de uso vive en la memoria de cada uno.

## Resultado

*(Se completa el día del ensayo.)*

| Fecha | Quién | Cuenta de prueba | Commit de la API |
| --- | --- | --- | --- |
| | | | |

| Paso | Dio bien | Qué pasó |
| --- | --- | --- |
| 1 a 5 | | |
| 6 a 9 | | |
| 10 a 13 | | |
| 14 a 16 | | |
| 17 a 20 | | |
| 21 y 22 | | |

Las ocho asunciones: *(cuáles se confirmaron y cuáles no)*.
