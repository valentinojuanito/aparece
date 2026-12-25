# Ensayo de la demo de enero (24/12/2026)

El recorrido de [`guion-demo-enero.md`](guion-demo-enero.md) hecho entero en un celular de 390×844, con `puente` en `1f75353` (PR 35 a 38 mergeados) ya publicado en Render. Contra Render, solo lectura y reservas en el Consultorio Demo. Sin datos personales: «Juana Prueba» y el 221 555-0101 son inventados.

**Estado: hecho, con dos límites.** El lado del paciente se probó en lo publicado. El lado del dueño se probó en una copia local con el mismo código, porque la sesión del asistente no tiene el link privado de la agenda ni la `ADMIN_CLAVE` (y no los tiene que tener). Y la dirección nueva, `reservas.aparece.com.ar`, no está entre las que esa sesión puede abrir: las páginas se pidieron al servicio de Render que las sirve (`aparece-reservas-web.onrender.com`) y se dibujaron con la dirección nueva en la barra.

## Lo que cambió en Render desde el último ensayo

- **La web ya está en `reservas.aparece.com.ar`** (lo hizo Valentino; `deploy.md`, paso 17). `/salud` da bien `dominio` y `dominio_aparece`; el QR y los links de «Compartí tu link» ya salen con esa dirección; el aviso rojo de «dirección de prueba» no debería salir más (la pantalla «Listo» del alta, que es donde salía, no se vio: pide la clave del panel). `aparece-reservas-web.onrender.com` pasa sola a la dirección nueva.
- **`chequeo_render.py` marca un ✘ que desde esta sesión no se puede confirmar:** «La API no responde en `https://api.reservas.aparece.com.ar`». La sesión no puede abrir esa dirección, así que el chequeo no sabe si anda o no. Hay que correrlo desde otra computadora. Importa: ahí llegan los avisos de pago de Mercado Pago (si no anduviera, un pago se confirma igual, pero recién cuando corre la búsqueda de pagos).
- El remitente de los mails sigue siendo el de prueba de Resend: los mails le llegan solo al equipo.

## Qué se corrió

| Qué | Resultado |
| --- | --- |
| `chequeo_render.py` con `--web` | ✔ todo, menos el ✘ de `api.reservas.aparece.com.ar` (sin confirmar, ver arriba). Commit `1f75353`, 10 tools, búsqueda de pagos hace 1 minuto |
| `web/scripts/probar-reservas.mjs` | ✔ las 92 |
| Las 2 pruebas de punta a punta con la API local (`API_LOCAL`) | ✔ las 2 |
| Primera carga de `/reservar/?n=consultorio-demo` | 0,3 s el HTML y 0,6 s con los servicios a la vista. **La API no estaba dormida** en ninguna de las pasadas (`/salud` decía que la búsqueda de pagos había corrido hacía 0 o 1 minuto), así que la carga «en frío» no se pudo medir. No se sabe por qué estaba despierta: puede ser el plan de Render o algo que la llama seguido. Antes de una charla conviene despertarla igual, como dice el guion |

## El recorrido

✔ anduvo · ✘ no anduvo · — no se recorrió ahí (en Render, porque hace falta el link privado; en local, porque ya se había visto en Render y lo cubren las 92 pruebas de navegador)

| Paso | En Render | En la copia local | Notas |
| --- | --- | --- | --- |
| Buscar con una frase («dentista en palermo el sábado a la mañana demo») | ✔ | — | Antes del PR 38 decía «No encontramos turnos»; ahora da 2 opciones y dice qué entendió |
| Comparar: precio, seña, política y por qué va cada una | ✔ | — | 4 opciones de dos consultorios para el lunes a la tarde |
| El mismo pedido desde Claude, con el conector | ✔ | — | `buscar_turnos`, solo lectura |
| Reservar *Consulta* con seña simulada, viendo la política antes | ✔ | — | 2,6 s. Dice que es simulada y que no hay link de pago. Vence sola a los 15 minutos |
| QR y links para compartir | ✔ | — | Con `reservas.aparece.com.ar` |
| Reservar *Limpieza* desde el link del QR | ✔ | — | En local las reservas se cargaron por la API |
| La persona mueve su turno (lunes → martes) | ✔ | ✔ | Muestra de cuál a cuál y que es su único cambio |
| La persona cancela | ✔ | — | El horario vuelve a estar libre |
| Agenda del dueño | — | ✔ | |
| Recordar por WhatsApp | — | ✔ | En el demo abre WhatsApp sin número, de ejemplo |
| Vino / Faltó | — | ✔ | «Listo: quedó que vino», con Deshacer |
| Lista de espera | ✔ se ofrece | ✔ anotarse | En Render no se anotó a nadie |
| «No atiendo» | — | ✔ | Muestra el resumen antes de guardar y los turnos que hay que mover |
| «Hoy no llego» | — | ✔ | Cierra desde ahora y lista los turnos del día |
| Avisar el cambio por WhatsApp y que la persona elija otro horario | — | ✔ | La agenda muestra el turno nuevo |
| «Ocupar horario» | — | ✔ | |
| «Dejar la demo como nueva» | — | ✔ | En Render no hizo falta: ver abajo |
| Ancho de 390: nada se sale de la pantalla | ✔ | ✔ | En todas las pantallas que se recorrieron en cada lado |

**Cómo quedó el Consultorio Demo en Render:** como estaba. La *Limpieza* de prueba se canceló desde su link y la *Consulta* con seña simulada venció sola a los 15 minutos: los dos horarios volvieron a estar libres. No quedó nadie en la lista de espera ni ningún día cerrado.

## Lo chico que se arregló (rama `puente-ensayo`)

1. **«de el jueves» en el WhatsApp de cambio de turno.** El aviso que el dueño le manda a la persona decía «tu turno de Limpieza de el jueves 24/12». Ahora dice «del jueves 24/12».
2. **«Listo: tu turno pasó a este horario» debajo de «Turno cancelado».** Si la persona movía el turno y, sin salir de la página, lo cancelaba, el cartel verde del cambio quedaba a la vista junto al de cancelado. Ahora se va al cancelar.
3. **El guion decía direcciones viejas.** Las tres de la web pasaron a `reservas.aparece.com.ar`, y el párrafo del aviso rojo ahora dice que no debería salir y qué hacer si sale.

## Lo que queda anotado, sin tocar

- **El 25/12 y el 1/1 son feriados y la demo no ofrece turnos esos días.** Si se ensaya el 24/12 o el 31/12, «mañana» no da nada: el guion ya dice qué hacer («pedí el turno para el día hábil que sigue»).
- **`demo.md` y `alta-negocio.md` siguen con direcciones de `onrender.com`.** Andan (pasan solas a la nueva), pero conviene pasarlas cuando se confirme `api.reservas.aparece.com.ar`.
- **El lado del dueño no se vio en lo publicado.** El código es el mismo, pero la primera vez que Valentino abra su link privado conviene que recorra los botones del guion una vez.
