# Diseño de las pantallas de reservas

Las pantallas del puente (`/reservar`, `/turnos`, `/reservar/compartir`, `/reservar/agenda` y `/reservar/privacidad`)
comparten un sistema chico que vive en un solo lugar: `web/app/reservar/_lib/diseno.css`, con las piezas de
`ui.tsx` y los íconos de `iconos.tsx`. No hay librerías nuevas: Tailwind 4, que ya usa la web, CSS propio y SVG en
línea.

Se diseña para un celular de **390×844**, y en una pantalla más grande el contenido queda en una columna de 640 px.

## Colores

Son variables `--r-…` de la clase `.reservas`, que pone `Marco`. Ninguna pantalla escribe un color a mano: usa la
variable (`text-(--r-texto-2)`, `bg-(--r-ok-fondo)`). Las únicas excepciones son el cartel y la historia, porque
salen impresos o como imagen y no leen CSS.

| Variable | Valor | Para qué |
| --- | --- | --- |
| `--r-marca` | `#5b21b6` | Botón principal, links, píldora elegida, el paso en curso |
| `--r-marca-hover` | `#4c1d95` | Botón principal al pasar el mouse |
| `--r-marca-suave` | `#f1ebfe` | Fondos de cosas de la marca: el link del turno, el hover de las píldoras |
| `--r-fondo` | `#f7f5fb` | Fondo de la página |
| `--r-tarjeta` | `#ffffff` | Tarjetas |
| `--r-borde` | `#e7e3f0` | Borde de las tarjetas (decorativo) |
| `--r-borde-campo` | `#8b849c` | Borde de campos y de píldoras sin elegir: 3:1, para ver qué se toca |
| `--r-texto` | `#1c1530` | Texto |
| `--r-texto-2` | `#5f5873` | Texto secundario y ayudas |
| `--r-ok` / `--r-ok-fondo` | `#065f46` / `#ecfdf5` | Confirmado, seña paga |
| `--r-sena` / `--r-sena-fondo` | `#92400e` / `#fef3c7` | Falta la seña, seña simulada, demo |
| `--r-error` / `--r-error-fondo` | `#991b1b` / `#fef2f2` | Errores, cancelar, cancelado, aviso de prueba |
| `--r-neutro` / `--r-neutro-fondo` | `#475569` / `#f1f5f9` | Vencida, ya pasó, sin estado |
| `--r-ocupado` / `--r-ocupado-fondo` | `#155e75` / `#e0f4f9` | Horario que ocupó el dueño, en su agenda |
| `--r-acento` | `#ff6b4a` | Solo decorativo (la franja de la historia, el anillo de lo nuevo): **nunca texto** |

El esquema es siempre claro (`color-scheme: light`): con el celular en modo oscuro, los campos y los controles del
navegador no se ponen negros sobre la página clara.

## Reglas

- **Contraste 4,5:1 como mínimo** para todo texto sobre su fondo, y 3:1 para los bordes de lo que se toca.
  `web/scripts/contraste.mjs` lo controla: lee las variables de `diseno.css`, calcula cada par y además busca en las
  pantallas del módulo letra de menos de 13 px (`text-[12px]`, `text-xs`, `font-size: 12px`), el acento usado como
  texto y los grises claros de Tailwind (`text-slate-400` y menos). Corre en la CI; a mano, desde `web/`:
  `node scripts/contraste.mjs`.
- **Nada menor a 13 px.** El texto común va en 15 o 16 px y las ayudas en 14.
- **Toques de 48 px**: botones, píldoras, links de acción (`r-enlace`) y campos miden 48 px de alto como mínimo.
- **Radios:** 16 px las tarjetas, 12 px los botones, las píldoras y los campos.
- **El estado se dice con color y con texto** (y un ícono): nunca solo con color. «Confirmado», «Falta la seña»,
  «Cancelado».
- **Animaciones cortas (160 ms) y solo de color o escala.** Con `prefers-reduced-motion: reduce` no hay ninguna: ni
  transiciones, ni brillo en los esqueletos, ni el resaltado de lo nuevo (queda fijo el fondo amarillo), y la página
  baja de golpe en vez de deslizarse (`bajarA`).
- **Íconos SVG en línea** (`iconos.tsx`), con `aria-hidden`: el texto de al lado dice lo mismo.
- **La letra es la de la portada** (Encode Sans, servida por `@fontsource` desde el mismo sitio). Si no carga, la del
  sistema.
- **Lo simulado se dice:** en un negocio de demostración, la píldora amarilla «Negocio de demostración» queda fija
  arriba aunque se baje (`Avisos`), y la seña dice «(simulada)».

## Piezas (`ui.tsx` y `diseno.css`)

| Pieza | Qué es |
| --- | --- |
| `Marco` | La página: logo, columna de 640 px, pie con «Privacidad» y, si hace falta, la barra fija de abajo |
| `BarraFija` | El botón de la acción que sigue, fijo abajo, con una línea que dice qué va a pasar |
| `Avisos` | La píldora fija del demo, o los avisos de la API que son para personas |
| `Cabecera` | El negocio: rubro, nombre, dirección y teléfono |
| `TituloDePaso` | «Paso 1 de 3», la barrita de tres partes y el título |
| `Mensaje` | Un recuadro con título, texto y una acción (tono marca, error o neutro) |
| `Falla` | Un error con `role="alert"` y un botón para seguir («Probar de nuevo», «Elegir otro horario») |
| `Cargando` / `Esqueleto` | Mientras carga: qué se está cargando, el aviso de demora arriba de todo y bloques grises con la forma de lo que viene |
| `AvisoLento` | Si la API tarda más de 3 s: al abrir una pantalla, «Estamos abriendo la agenda, tarda unos segundos…»; al tocar un botón, «Está tardando un poco más de lo normal…» |
| `.r-boton`, `.r-boton-sec`, `.r-boton-peligro` | Botón principal, secundario (borde) y el de cancelar de verdad |
| `.r-enlace` | Un link de acción secundaria, de 48 px de alto |
| `.r-pildora` | Lo que se elige (horario, día, profesional): `aria-pressed="true"` es la elegida |
| `.r-campo` | Campo de texto |
| `.r-estado` y `-ok`, `-sena`, `-error`, `-neutro`, `-marca`, `-ocupado` | El chip de un estado |
| `.r-nuevo` | Resaltado de 2 s de un turno nuevo en la agenda: solo color, no mueve nada |
| `.r-aparecer` | Entrada corta de un bloque nuevo (sin movimiento si se pidió menos) |

## Pantallas

- **`/reservar`, en tres pasos:** 1) el negocio y las tarjetas de servicio (duración, precio y seña); 2) la tira de
  días y los horarios en píldoras, agrupados en Mañana (antes de las 13), Tarde (de 13 a 19) y Noche, cada uno con un
  `aria-label` completo («09:00, sábado 19/12, con Sofía Demo»); 3) el resumen del turno y los datos. Tocar un horario
  ya lleva al paso 3. El botón fijo de abajo dice lo que pasa al tocarlo («Reservar y pagar la seña de $5.000») y la
  línea de arriba lo explica («Te llevamos a Mercado Pago para pagar $5.000 en la cuenta del negocio.»). Si el
  horario se ocupa al reservar, «Elegir otro horario» vuelve al paso 2 **sin perder lo escrito**.
- **`/turnos`:** una tarjeta con el estado en color, ícono y texto; los datos; el link en un recuadro de la marca.
  Cancelar es secundario, en rojo, y pide confirmación repitiendo servicio, día y hora. Un número que no existe da un
  404 amable que dice qué revisar.
- **`/reservar/compartir`:** el QR primero y grande; después una tarjeta por uso (Instagram, WhatsApp, link común)
  con su botón Copiar; el cartel y la historia con la banda violeta de la marca. El aviso de una dirección de prueba
  nunca es más chico que el resto.
- **`/reservar/agenda`:** responde primero «¿qué tengo hoy?». Orden: cuántos turnos hay hoy y a qué hora es el próximo;
  Ocupar y Cerrar; Hoy y Mañana en una línea de tiempo (estado en color y texto, de dónde vino, lo nuevo resaltado
  2 s); los días anteriores para marcar; «Más adelante», con cada día plegado si no tiene turnos; y recién ahí los
  números, las faltas, los días cerrados y los feriados. Las acciones («¿Vino o faltó?», «Más opciones», bajar la
  agenda, cambiar el link) van en bloques que se abren.
- **«Listo» del alta:** los primeros pasos con casillas, después los links y el QR. Lo que se marca queda en el
  navegador (`primeros-pasos.tsx`), y es lo único del alta que usa `localStorage`.
- **`/reservar/privacidad`:** lo que el código guarda de verdad. Si cambia lo que se guarda, cambia esta página.

## Lo que no cambió

El diseño es solo de la web: mismos pedidos a la API y mismas respuestas, mismo QR (con su `via=qr`), mismas
páginas sin indexar, mismo export estático y la agenda se sigue actualizando cada 15 s. `probar-reservas.mjs`
cubre el recorrido con la API interceptada, y `grabar-demo.mjs` lo prueba de punta a punta contra la
API local en la CI.

## Capturas

Antes y después, en 390×844: [`capturas-diseno/`](capturas-diseno/).
