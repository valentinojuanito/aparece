# Guion de la demo, enero de 2027

Cinco minutos en el celular, dentro de una charla de diez. Lo que va entre comillas se dice en voz alta; lo que va en negrita se toca. La pantalla siempre muestra arriba que es un negocio de demostración: si preguntan, decilo primero vos.

Lo que no se dice nunca: que la IA va a nombrar o recomendar al consultorio. Se muestra que, **cuando alguien le pide un turno a un asistente conectado a Aparecé**, reserva con los horarios reales.

## Una sola vez, antes del lunes 4/1

1. **Tu link privado de la agenda del Consultorio Demo.** En `https://aparece-reservas-api.onrender.com/docs`, **POST `/api/reservas/admin/negocios/consultorio-demo/agenda/link`** con `consultorio-demo` y tu `ADMIN_CLAVE`. Copiá `link` y guardalo en la pantalla de inicio del celular. Sale una sola vez; si lo perdés, sacás otro y el anterior deja de andar.
2. **Un alta de muestra, para el paso 5.** En `https://reservas.aparece.com.ar/admin/reservas/alta/`, un consultorio inventado con **«Es un negocio de prueba»** marcado. Usá tu mail, no el de un cliente. Dejá abierta esa pestaña en «Listo».
3. **El conector «Aparecé reservas»** prendido en Claude, en el celular (deploy.md, paso 6).

## El día anterior

Reservá una *Limpieza* en el Consultorio Demo para la primera hora de la mañana siguiente, a nombre de «Juana Prueba». Cuando llegues a la charla ese turno ya terminó, y ahí se puede mostrar «Vino» o «Faltó»: antes de que termine, esos botones no salen. **No dejes la demo como nueva hasta la última charla del día:** ese turno también se borra. Si no lo tenés, mostrá la captura [`27-agenda-vino-o-falto`](capturas/27-agenda-vino-o-falto-celular.jpg).

## Dos minutos antes de entrar

- Abrí tu link privado de la agenda y esperá a que cargue: eso despierta el servidor. Si dice «Estamos abriendo la agenda», tarda hasta un minuto.
- Dejá listas cuatro pestañas: Claude en un chat nuevo, la agenda, `https://reservas.aparece.com.ar/reservar/compartir/?n=consultorio-demo` y «Listo».
- Mirá que mañana se atienda: de lunes a viernes de 9 a 18 y sábados de 9 a 13. Si mañana es domingo o feriado, pedí el turno para el día hábil que sigue.

## La demo

### 1. Busco dentista como un paciente (1 minuto)

**En Claude, escribí:** *«Buscame un dentista en Palermo con turno mañana a la tarde, demo.»*

> «Hago lo que hace un paciente: no nombro ningún consultorio, digo qué necesito. Claude mira los horarios libres de verdad y me da para elegir.»

**Mostrá** las dos opciones: Consultorio Demo y Dental Palermo Demo, cada una con precio, seña y política de cancelación.

> «Acá comparo: esta consulta sale $25.000 con $5.000 de seña; la otra, $20.000. Las dos me dicen qué pasa si cancelo. El orden no se paga.»

La palabra «demo» va siempre: sin ella busca negocios reales.

### 2. Reservo con seña (1 minuto y 15)

**Tocá** el link del Consultorio Demo o abrí `/reservar/?n=consultorio-demo`. **Elegí** *Consulta*, mañana y un horario ([captura](capturas/03-reservar-elegir-horario-celular.jpg)). **Completá** con «Juana Prueba» y 221 555-0101.

**Antes de confirmar, bajá hasta la política** ([captura](capturas/05-reservar-politica-antes-de-la-sena-celular.jpg)):

> «El paciente ve la política antes de pagar, no después: con 24 horas de aviso le devolvés la seña; con menos, no. Eso lo decidís vos.»

**Tocá «Reservar el turno»** ([captura](capturas/06-turno-con-sena-simulada-celular.jpg)).

> «Acá la seña es simulada. En tu consultorio se paga con tu Mercado Pago: la plata va directo a tu cuenta, nunca pasa por nosotros.»

La seña simulada guarda el turno 15 minutos y después se borra solo de la agenda. Por eso el turno que vas a mostrar entrando es el del paso 3.

### 3. El link y el QR (1 minuto)

**Abrí** la página para compartir ([captura](capturas/13-compartir-qr-celular.jpg)).

> «El mismo link va en tu Instagram, en Google y en WhatsApp. Y este QR, en el mostrador. Escanealo con tu celular.»

**Que el dueño reserve** *Limpieza* desde su celular, para mañana. *Limpieza* no pide seña: el turno queda firme en la agenda. Decile que ponga un nombre inventado.

### 4. Su agenda (1 minuto y 15)

**Abrí** la agenda con tu link privado ([captura](capturas/18-agenda-del-dueno-celular.jpg)). El turno que acaba de hacer entra solo en menos de 15 segundos, con «Por el QR».

> «Esto es lo que verías vos: qué tenés hoy, qué tenés mañana y de dónde vino cada uno. Ese que dice "Por el QR" es el tuyo.»

- **Ocupar horario → Mañana → un horario libre → WhatsApp** ([captura](capturas/21-agenda-ocupar-horario-celular.jpg)). «Diste un turno por WhatsApp: lo ocupás acá y nadie más lo puede reservar.»
- **Recordar por WhatsApp** en el turno de mañana ([captura](capturas/20-agenda-recordar-celular.jpg)). «Se abre tu WhatsApp con el mensaje escrito. Lo mandás vos.» En la demo se abre sin número.
- **¿Vino o faltó? → Vino** en el turno que reservaste el día anterior ([captura](capturas/27-agenda-vino-o-falto-celular.jpg)). «Con eso ves cuántos te faltan por semana.»

### 5. El alta (30 segundos)

**Abrí** la pestaña de «Listo» ([captura](capturas/45-alta-listo-entera-celular.jpg)).

> «Tu consultorio queda así en 10 minutos: me decís los servicios, los precios y el horario, y te llevás tu link, tu QR y tu agenda. Y esta lista de primeros pasos, para ir tachando.»

Cerrá con: «Todo esto es de demostración, con datos inventados. ¿Lo armamos con los tuyos?»

**El aviso rojo de «dirección de prueba» no debería salir más ahí:** desde el 24/12/2026 la web está en `reservas.aparece.com.ar`, y el QR y los links de «Compartí tu link» salen con esa dirección. Miralo una vez antes de la primera charla. Si sale, decí «es la dirección de prueba; la tuya va a ser la definitiva» y después corré `chequeo_render.py`: `RESERVAS_WEB_URL` cambió en Render (deploy.md, paso 17).

## Al terminar: la demo como nueva

En la agenda del Consultorio Demo, abierta con tu link privado, bajá hasta **«Para la próxima charla»** y tocá **«Dejar la demo como nueva»** ([captura](capturas/50-agenda-boton-dejar-como-nueva-celular.jpg)). Pide confirmación.

- **Borra** las reservas de prueba, la lista de espera, los horarios que ocupaste, los días que cerraste y los feriados que abriste. Repone los turnos tomados de siempre.
- **No toca** tu link privado, los precios, las visitas contadas ni ningún otro negocio.
- **También borra el turno del día anterior** que usás para «Vino» o «Faltó». Entre dos charlas del mismo día conviene cancelar a mano lo que sobre y dejar la demo como nueva al final.
- El botón sale solo en un negocio de demostración. En uno real no existe.

## Si Render tarda

- **La pantalla dice «Estamos abriendo la agenda, tarda unos segundos».** Está bien: prueba sola durante poco más de un minuto. Decí «es un servidor de prueba, se está despertando» y seguí hablando de la política o de la seña.
- **Dice «No pudimos abrir la agenda».** Tocá «Probar de nuevo» una vez. Si no abre, seguí con las capturas de esta carpeta, en el orden del guion: tenelas en el celular desde antes.
- **Claude no encuentra nada.** Fijate que el pedido diga «demo» y que ese día se atienda. Lo mismo está en la web: `https://reservas.aparece.com.ar/reservar/buscar/`.
- **El QR no abre.** Pasale el link por WhatsApp desde la misma página: es el mismo.
