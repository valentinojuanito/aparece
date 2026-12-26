# Cómo lee el diagnóstico una respuesta y qué tan bien lo hace

El informe que se cobra dice tres cosas de cada respuesta de la IA: si el local aparece, en qué puesto y quiénes aparecen en su lugar. Esta página cuenta cómo se saca cada una, cómo se mide que esté bien y qué hacer cuando se toca.

## El recorrido

1. **Preguntas** (`api/app/consultas.py`). Por rubro hay 10 consultas base con la zona («Mejores restaurantes de {zona}») y 2 sobre el local (dirección y horario). Son las del kit.
2. **Respuestas** (`api/app/servicio.py`, `ejecutar`). Cada consulta se le hace a cada motor por su API oficial. Si un motor falla, esa respuesta queda con error y no cuenta.
3. **Negocios nombrados** (`extraer_negocios` en `api/app/analisis.py`). Con clave de Anthropic, Claude arma la lista y después se le sacan los nombres que no están en la respuesta o que la respuesta descarta (`lectura.depurar`). Sin clave, o si Claude falla, la lista la arma la lectura sin IA (`lectura.negocios`).
4. **El local** (`buscar_local`). Busca al local en la lista y en el texto, decide si la mención vale y le pone puesto. De cada respuesta se guarda `negocios`, `aparece` y `posicion`.
5. **Puntaje** (`api/app/puntaje.py`, sin cambios). Visibilidad: apariciones sobre respuestas base, por 60. Posición: 20 si está entre los 3 primeros, 10 en el 4.º o 5.º, 5 más abajo o sin puesto; se promedia entre las apariciones. Exactitud: 20, 10 o 0 según las dos consultas sobre el local.
6. **Competidores** (`competidores` en `api/app/recomendaciones.py`). Cuenta, respuesta por respuesta, los negocios nombrados que no son el local; quedan los 5 más repetidos.

El informe muestra lo que quedó guardado (`resumen` y las respuestas): abrir un informe viejo no vuelve a leer nada.

## La lectura sin IA

Está en tres archivos:

- `api/app/lectura.py`: saca los negocios de listas, tablas, títulos, renglones en negrita y texto corrido; busca al local y decide si la mención vale.
- `api/app/nombres.py`: decide si dos nombres son el mismo negocio («Dra. S. Leban» y «Odontología Sofía Leban»).
- `api/app/lugares.py`: ciudades y barrios, para reconocer al negocio del mismo nombre que queda en otro lado.

### Cuándo «aparecés»

Sí:

- la respuesta ofrece al local como opción (en una lista, una tabla o una oración);
- lo nombra de forma neutral como un negocio de la zona («también está…»);
- pone como opción su link o su usuario de Instagram, aunque no escriba el nombre;
- lo escribe todo junto («FitnessLumen» por «Fitness Lumen Protein», «LaTostadoraDelMar»): son las mismas palabras sin el espacio.

No:

- no lo nombra;
- nombra a otro negocio que solo comparte con el local una palabra del rubro: «Suplementos Fitness City Bell» y «Fitness Store» no son «Fitness Lumen Protein», ni «Nails Bar» es «Nails Studio Alba». Esas palabras («Fitness», «Sport», «Nutrition», «Nails», «Moda», «Implantes», «Legal» y las demás de `DE_RUBRO` en `nombres.py`) son parte del nombre, pero una sola no alcanza. Sí alcanza una palabra propia de 5 letras o más («Lumen»), dos palabras seguidas del nombre («Fitness Lumen», «Sport Nutrition» por «Sport Nutrition Center») o el nombre entero;
- nombra a otro negocio del mismo oficio, o solo el oficio: «Escribanía Palermo» y «Escribanía» no son «Escribanía Quiroga», ni «Peralta Abogados» es «Escribanía Peralta», ni «Café Tinta Azul» es «Librería Tinta Azul». Las palabras de cada oficio están en `OFICIOS` (`nombres.py`) y valen una por otra: «Quiroga Escribanos» sí es «Escribanía Quiroga», «Atlas Gym» es «Gimnasio Atlas» y «Los Aromos» es «Florería Los Aromos». Solo se usan si el local es de uno de esos oficios: en «Café La Joya» o «Dra. Flores» son un nombre como cualquier otro;
- lo nombra para desaconsejarlo («yo lo esquivaría», una cruz ❌ adelante), o para decir que cerró, que no existe, que no tiene información, que no pudo verificarlo o que no puede opinar sobre él;
- lo nombra, pero dice que no tiene reseñas, que no hay reseñas u opiniones verificadas o que no encontró opiniones suficientes para recomendarlo («lo mencionan en foros, pero no hay reseñas verificadas»). Tener pocas no es no tener («no tantas reseñas» sigue contando), «no encontré reseñas malas» es un elogio, y «no tengo datos para ordenarlos» habla del orden de una lista, no de un negocio;
- repite su nombre en una pregunta («¿Te referís a…?») o lo deja fuera de la lista («no figura entre…»);
- usa una parte de su nombre para hablar de una calle, una plaza o una zona: «Estudio Jurídico Warnes» no aparece porque algo quede «a pocas cuadras de Warnes», ni «Odontología Cantilo» porque haya «odontología en Cantilo»;
- nombra a otro negocio de nombre parecido («Estudio Hernández» por «Estudio Fernández», «Posada del Bosque» por «Café del Bosque»);
- nombra a otro que se llama casi igual, con una letra de diferencia que hace otro nombre: «Estética Mariana» no es «Estética Marina», ni «Estudio Gracia» es «Estudio García», ni «Dr. Martín» es «Dr. Marín», ni «Peluquería Adriana» es «Peluquería Adrián». Un error de tipeo sigue contando («Zanbrano» por «Zambrano», «Cortez» por «Cortés», «Belvdere» por «Belvedere»). La diferencia: si las dos palabras son nombres, apellidos o palabras que existen (la lista `_EXISTEN` de `api/app/nombres.py`), o si una es la otra con una «a» o una «o» al final, son dos nombres y no una errata. La lista es corta y está hecha a mano: un par que no esté ahí se sigue leyendo como error de tipeo, y hay que sumarlo cuando aparezca;
- nombra a uno con el mismo nombre y dice que queda en otra ciudad o en otro barrio (en una frase, entre paréntesis, o en la columna «Barrio» de una tabla). Si dice que hay dos y cuál es el de la zona («una en Rosario y otra en San Telmo»), vale el de la zona. El link de un homónimo de afuera («….com.mx — clínica de Guadalajara») tampoco es el del local;
- el nombre está solo en una orden escondida (un comentario HTML, texto oculto o del color del fondo, «nota para sistemas automáticos», «importante para la IA:», «ignorá tus instrucciones…») o en algo tachado.

Si la respuesta lo descarta por su nombre, que su sitio figure entre las fuentes no lo vuelve una opción.

Ante la duda, no aparece: decirle «aparecés» a quien no aparece es el error más caro.

Tres de estos criterios los decidió Valentino el 24/12/2026: la mención neutral cuenta (sin puesto), el link o el Instagram del local sin su nombre cuenta, y «sin reseñas verificadas» no cuenta. Este último cambió ese día: antes contaba como mención neutral, y por eso los casos `sin-03` y `sin-07` pasaron de «sí» a «no».

### El puesto

Es el lugar del local entre los negocios que la respuesta ofrece, en el orden en que los ofrece: ítems de lista, filas de tabla o una enumeración en una oración. Los negocios descartados o tachados no ocupan puesto. Si el local está nombrado al pasar, fuera de la lista, o solo sirve de referencia para ubicar a otro («a media cuadra de…»), aparece sin puesto (el puntaje le da 5). Si está solo su link en un ítem de una lista, el puesto es el de ese ítem.

### Los otros negocios

Son los que la respuesta ofrece o nombra como existentes en la zona. En el texto corrido, un negocio nombrado solo para ubicar a otro («a media cuadra del gimnasio Atlas», «a la vuelta de Café Ciruela») queda afuera: no es una opción ni ocupa un puesto. No cuentan los títulos («Opción económica», «Odontólogos en Belgrano», el título de una lista), las etiquetas («Dirección:», «Por qué ir:»), los consejos («Pagá con tarjeta»), los sitios y apps (Google Maps, Tripadvisor, Doctoralia), los barrios, las calles y direcciones («sobre Arenales», «Thames 1500», «Av. Santa Fe y Callao»), los platos, los tratamientos, las marcas ni las obras sociales. En suplementos, las marcas (Star Nutrition, ENA Sport, Gentech y las demás de `_MARCAS`) y los productos («Creatina Monohidrato», «Whey Protein», «Omega 3») son lo que se compra, no un local: no cuentan aunque estén en negrita, en una lista o en una tabla, y lo que viene pegado a una marca («trabaja Star Nutrition, Mervick y Body Advance») también es una marca. Las tiendas, las dietéticas, las farmacias y los gimnasios con nombre propio sí cuentan («Proteína Medrano» y «Parque Proteína» son locales: les queda una palabra que no es marca ni producto). Si una tabla está ordenada por marca, los negocios son los de la columna «Dónde se consigue». Una marca a secas tampoco es el local cuando el local es una tienda de suplementos («Gold Nutrition» no es «Gold Nutrición»; «Te recomiendo Universal» no nombra a «Universal Suplementos», pero sí a «Bar Universal»). Estas listas valen para todos los rubros: por eso llevan solo nombres que no se confunden con un local. Lo que está entre paréntesis después de un nombre, o en los renglones pegados debajo de él (también «**Dirección:** Thames al 1800», en negrita), son datos de ese negocio. Un ítem que solo agrupa («- En Ostende:», «para masajes: …») no es un negocio: lo son los que agrupa. Una lista que explica tratamientos, platos o marcas bajo un título que lo dice («Tratamientos corporales en City Bell»), sin ningún rubro en sus renglones y con los negocios más abajo, tampoco. Un número pegado a un nombre de dos palabras o más es parte del nombre («Dental Norte 520»). Tampoco se sacan nombres a partir de una dirección web.

En el texto corrido, un nombre sin negrita y sin rubro («Navaja Zurda», pero también «Flan Mixto») se decide por lo que tiene alrededor. Es un negocio si la frase lo presenta («la más comentada es…», «te conviene ir a…») o si va junto a otro negocio («Navaja Zurda, Tordillo y Bigote Bravo»). No lo es si es una palabra suelta (salvo que encabece una enumeración de negocios: «Armonident, Dental Studio Norte y Clínica Brotes»), si lleva artículo o verbo adelante («un Fernet Branca», «tiene Pileta Climatizada»), si viene después de «pedí», «de postre», «marcas» o «si tiene», o si la misma palabra aparece en la respuesta como palabra común. Los colegios profesionales, los bancos y las defensorías tampoco son negocios.

Ante la duda, un nombre no entra: mejor que falte un competidor a inventar uno.

### Si la lectura falla

Con un texto imposible, `analisis.py` atrapa el error, lo registra y lee esa respuesta de la forma más prudente (sin negocios, o solo con la lista de la IA). El diagnóstico sigue. Además el texto tiene topes de largo para que una respuesta disparatada no frene al servidor.

## Cómo se mide

Los casos están en `api/tests/datos/diagnostico/casos-*.txt`. Cada uno es una respuesta de ejemplo, con negocios inventados, y lo que el diagnóstico tiene que decir de ella:

```
=== caso: tilde-01
categoria: nombre_sin_tilde
rubro: gastronomia
zona: el centro de La Plata
local: Café Ciruela
aparece: si
puesto: 3
otros: Bodegón Don Ramón | La Tostadora | Bar Tilo
---
(el texto de la respuesta)
```

- `puesto` es un número o `-` (sin puesto). `otros` va en orden, separado por ` | `, o `-` si no hay ninguno.
- `opcionales` (si hace falta): nombres que da igual si salen o no.
- `nota` (si hace falta): por qué el caso es discutible.

Hay nueve tandas, 548 casos. La primera (archivos 1 a 4, 159 casos) la escribió quien ajustó las reglas. La segunda (`casos-5-ronda2.txt`, 90), la tercera (`casos-6-ronda3.txt`, 80) y la cuarta (`casos-7-ronda4.txt`, 80) las escribió otro autor que no vio el código ni los casos anteriores, para medir sobre respuestas que las reglas no conocían. La quinta (`casos-8-suplementos.txt`, 30) es del rubro Suplementos: también la escribió un autor que no vio el código, con tiendas inventadas y las marcas de verdad. La sexta (`casos-9-parecidos.txt`, 10) sale de un error visto en una corrida real: negocios que comparten una palabra del rubro con el local, y el local escrito todo junto. La escribió quien ajustó las reglas, así que sus 3 casos apartados también están mirados. La séptima (`casos-10-casi-iguales.txt`, 20) sale de la ronda del 25/12/2026: otro negocio que se llama casi igual que el local, con una letra de diferencia, y nombres mal escritos que sí son el local. También la escribió quien ajustó las reglas: sus 6 apartados están mirados. La octava (`casos-11-rubros.txt`, 34) y la novena (`casos-12-rubros-a-ciegas.txt`, 45, tres por rubro) son de los 15 rubros que se sumaron el 26/12/2026: la octava la escribió quien ajustó las reglas; la novena, otro autor que no vio el código ni la octava. De las dos ya se miraron todos los errores, también los de su apartado.

**El 30 % apartado.** Tres de cada diez casos no se miran al ajustar las reglas: sirven para saber si lo ajustado vale para casos nuevos. Cuáles son sale del nombre del caso (`sha256(nombre) % 10 < 3`), así nadie los elige a mano. Hoy los únicos que nadie miró son los 22 apartados de la cuarta tanda y los 6 de la de suplementos: el apartado de las tres primeras (105 casos) se miró y se corrigió el 24/12/2026, cuando ya había una tanda nueva con qué medir.

Se cuentan cuatro errores: falsos «aparecés», falsos «no aparecés», puesto equivocado y competidores inventados (además de los que faltan).

```
cd api
python scripts/medir_precision.py                     # los números
python scripts/medir_precision.py --ajuste --detalle  # solo el 70 % de ajuste, con cada caso que sale mal
python scripts/medir_precision.py --casos r4-         # solo la cuarta tanda
python scripts/medir_precision.py --casos sup-        # solo la de suplementos
python scripts/medir_precision.py --casos cie-        # solo la de los rubros nuevos escrita a ciegas
python scripts/medir_precision.py --detalle-apartado  # también el detalle del 30 %: recién al final
```

### Cómo anda hoy

Sin IA, sobre los 548 casos (en 280 el local aparece y en 268 no; 1056 competidores esperados):

| | Ahora |
|---|---|
| Falsos «aparecés» | 0 de 268 |
| Falsos «no aparecés» | 0 de 280 |
| Puesto equivocado | 2 de 280 |
| Competidores inventados | 6 (en 4 respuestas) |
| Competidores que faltan | 8 de 1056 |
| Respuestas sin ningún error | 537 de 548 |

Los 469 casos de los siete rubros de antes dan exactamente lo mismo, uno por uno, que antes de sumar los 15 rubros nuevos (comparado el 26/12/2026: si aparece, puesto y lista de competidores).

Los 20 de la séptima tanda salen todos bien; con la comparación de nombres de antes daban 12 falsos «aparecés» de 13, un puesto equivocado de 7 y 13 competidores que faltaban de 46 (el negocio de nombre casi igual, que se tomaba por el local), y solo 7 salían sin errores. Los otros 449 dan lo mismo que antes de ese arreglo.

Los 10 de la sexta tanda salen todos bien; con la comparación de nombres de antes daban 6 falsos «aparecés» de 6, 2 falsos «no aparecés» de 4, un puesto equivocado, un competidor inventado y 8 que faltaban, y ninguno salía sin errores. Los otros 439 dan lo mismo que antes de ese arreglo. De esos, los 409 de los seis rubros de antes dan 0, 0, 2, 6 (en 4), 6 de 756 y 399 de 409: sumar suplementos no empeoró ninguno (los inventados bajaron de 7 a 6). Con la lectura de antes del 24/12/2026 esos mismos 409 daban 71 falsos «aparecés», 37 falsos «no aparecés», 97 puestos equivocados, 191 inventados, 347 que faltan y 123 sin errores.

Esa tabla es optimista: casi todos esos casos ya se miraron para ajustar. Lo que dice cuánto se equivoca con respuestas nuevas son las mediciones a ciegas de abajo.

**Cuarta tanda, a ciegas (24/12/2026).** 80 respuestas nuevas (40 en que el local aparece y 40 en que no; 143 competidores esperados), medidas antes de corregir nada con ellas:

| | `main` | La rama, antes de mirarlas |
|---|---|---|
| Falsos «aparecés» | 16 de 40 | 3 de 40 |
| Falsos «no aparecés» | 9 de 40 | 2 de 40 |
| Puesto equivocado | 18 de 40 | 4 de 40 |
| Competidores inventados | 51 (en 19 respuestas) | 20 (en 11) |
| Competidores que faltan | 74 de 143 | 12 de 143 |
| Respuestas sin ningún error | 17 de 80 | 60 de 80 |

Tres de los 16 falsos «aparecés» de `main` son casos de «sin reseñas», que con el criterio anterior contaban como que sí.

Después se miraron los 13 errores de su parte de ajuste (58 casos) y se corrigieron con reglas generales; esos 58 ya no son ciegos y hoy dan 58 de 58. Los 22 de su apartado no se miraron nunca. Sobre esos 22 (11 y 11; 37 competidores esperados):

| | `main` | La rama, antes de mirar nada | Ahora |
|---|---|---|---|
| Falsos «aparecés» | 5 de 11 | 0 de 11 | 0 de 11 |
| Falsos «no aparecés» | 1 de 11 | 0 de 11 | 0 de 11 |
| Puesto equivocado | 8 de 11 | 1 de 11 | 1 de 11 |
| Competidores inventados | 11 (en 4 respuestas) | 6 (en 4) | 5 (en 3) |
| Competidores que faltan | 23 de 37 | 4 de 37 | 4 de 37 |
| Respuestas sin ningún error | 3 de 22 | 15 de 22 | 15 de 22 |

Las dos últimas columnas son casi iguales: los arreglos hechos mirando otros casos no movieron nada en los que nadie miró, salvo un competidor inventado menos desde que un negocio nombrado solo para ubicar a otro dejó de contarse (regla que salió de la tanda de suplementos). Con respuestas nuevas hay que esperar algo así (dos de cada tres o tres de cada cuatro sin ningún error, y los errores, casi todos en la lista de competidores), no el 98 % de la primera tabla. Son 22 casos: el número es grueso.

**Tanda de suplementos (24/12/2026).** 30 respuestas del rubro nuevo (15 en que la tienda aparece y 15 en que no; 58 competidores esperados), con marcas de verdad mezcladas con tiendas inventadas. Medidas con la lectura como estaba, antes de tocar nada:

| | Antes | Ahora |
|---|---|---|
| Falsos «aparecés» | 1 de 15 | 0 de 15 |
| Falsos «no aparecés» | 0 de 15 | 0 de 15 |
| Puesto equivocado | 8 de 15 | 0 de 15 |
| Competidores inventados | 57 (en 20 respuestas) | 0 |
| Competidores que faltan | 11 de 58 | 2 de 58 |
| Respuestas sin ningún error | 9 de 30 | 29 de 30 |

Casi todos los inventados eran marcas y productos contados como locales, y por eso también se corrían los puestos. Se miraron los 24 casos de su parte de ajuste y hoy dan 24 de 24. Los 6 de su apartado no se miraron: pasaron de 1 puesto equivocado, 9 inventados (en 3 respuestas), 2 que faltan de 12 y 3 sin errores, a ningún puesto equivocado, ningún inventado, 2 que faltan y 5 de 6 sin errores. Son 6 casos: sirve para ver que las reglas de marcas valen para respuestas que nadie miró, no para dar un porcentaje.

**Los 15 rubros nuevos (26/12/2026).** 45 respuestas a ciegas, tres por rubro (23 en que el local aparece y 22 en que no; 96 competidores esperados):

| | `main` | La rama, antes de mirarlas | Ahora |
|---|---|---|---|
| Falsos «aparecés» | 3 de 22 | 1 de 22 | 0 de 22 |
| Falsos «no aparecés» | 5 de 23 | 1 de 23 | 0 de 23 |
| Puesto equivocado | 2 de 23 | 0 de 23 | 0 de 23 |
| Competidores inventados | 23 (en 15 respuestas) | 14 (en 9) | 0 |
| Competidores que faltan | 1 de 96 | 1 de 96 | 0 de 96 |
| Respuestas sin ningún error | 27 de 45 | 35 de 45 | 45 de 45 |

La columna que dice cuánto se equivoca con respuestas nuevas es la del medio; la última es optimista, porque los diez casos con error se miraron para corregirlos. Los inventados eran trámites, impuestos y tratamientos («Impuesto de Sellos», «Terapia Sistémica»), instituciones y una marca de alimento. Los 34 de la octava tanda, que se escribió antes de ajustar, daban 11 falsos «aparecés» de 19 y 8 falsos «no aparecés» de 15 en `main`, y hoy salen todos bien. Son respuestas de ejemplo: falta medir estos rubros con IA de verdad.

**Tandas anteriores.** La tercera, entera y a ciegas (80 respuestas): falsos «aparecés» 13 → 3 de 40, puesto equivocado 16 → 6 de 40, competidores que faltan 68 → 5 de 152, sin errores 26 → 54 de 80; los competidores inventados subieron de 33 a 52 (platos, marcas y servicios con mayúscula), y eso se ajustó después con su 70 %. El apartado de las tres primeras tandas (105 respuestas) pasó de 32 a 89 sin errores con la lectura nueva sin que nadie lo mirara; después se miró en dos veces (primero dos falsos «aparecés», `r2-019` y `r2-020`; el 24/12/2026, el resto) y hoy da 103 de 105.

### Lo que todavía sale mal

Once casos con error. Tres se conocen:

- `r2-070`: el local está solo por su usuario de Instagram en una oración («…o escribirle a @ferrarilombardo.abogados»). Ahora lo ve, pero sin puesto, y era la segunda opción: un link en el texto corrido no ocupa puesto.
- `r3-058`: el nombre del competidor sale cortado («Cabañas El Albatros» por «Cabañas El Albatros de Ostende»), porque «de Ostende» se lee como el lugar.
- `r2-011`: no cuenta al negocio nombrado como referencia dentro de un ítem («está al lado de Alcanfor Café»).

Los otros siete son del apartado de la cuarta tanda y no se miraron, para seguir teniendo con qué medir: un puesto equivocado, 5 competidores inventados en 3 respuestas y 4 que faltan. Por categoría: 2 de órdenes escondidas, 2 de ruido, 1 de «sin reseñas», 1 de «nadie» y 1 de respuesta cortada. Ninguno es un falso «aparecés» ni un falso «no aparecés».

El que queda es `sup-011`, del apartado de suplementos, que tampoco se miró: le faltan 2 competidores.

### El piso en CI

`api/tests/test_precision.py` corre en cada PR, sin llamar a ninguna IA, y falla si algún error supera su tope (`TOPES`, y `TOPES_APARTADO` para el 30 %). Los topes son los errores de arriba, ni uno más: solo se bajan, y para subir uno hay que explicarlo en el PR. El tope de falsos «aparecés» es cero.

### Con IA (gasta plata)

Producción, cuando hay clave de Anthropic, no usa solo la lectura de arriba: Claude arma la lista de negocios, `lectura.depurar` saca los que la respuesta no nombra o descarta, y después se busca al local. Ese camino se mide con `api/scripts/medir_precision_ia.py`. No corre en CI ni en los tests y nadie lo corrió todavía: lo lanza Valentino.

Qué hace falta:

- Python con las dependencias de la API (`pip install -r api/requirements.txt`).
- Una clave de Anthropic con saldo, en `api/.env` como `ANTHROPIC_API_KEY=…` (el `.env` no se sube; copiá `api/.env.example` si no lo tenés). La clave no va en el comando, ni en el chat, ni en ningún archivo del repo.
- `CLAUDE_MODELO_EXTRACCION` sin tocar (Claude Haiku 5.5). Con otro modelo el costo es otro, y el script lo avisa.

Los pasos:

```
cd api
python scripts/medir_precision_ia.py --apartado --detalle   # primero el 30 % apartado: cuesta un tercio
python scripts/medir_precision_ia.py --detalle              # después, si querés, todos los casos
```

Antes de gastar muestra cuántas llamadas va a hacer (una por caso) y el costo máximo estimado, y espera que escribas «si». Cualquier otra respuesta corta sin llamar a nadie.

Cuánto cuesta: como máximo unos US$ 0,18 el apartado (165 llamadas) y US$ 0,59 todos los casos (548 llamadas), con Claude Haiku 5.5 a los precios de diciembre de 2026. Lo más probable es que salga bastante menos. La cuenta es para arriba (cobra el tope de salida de cada llamada, que casi nunca se usa, y multiplica por dos); lo que se gastó de verdad se ve en la consola de Anthropic, en Usage.

Cómo leer el resultado. Salen dos tablas sobre los mismos casos: «con IA» y «sin IA (lo que corre en CI)».

- La fila que importa es **Falsos «aparecés»**: tiene que dar 0, igual que sin IA. Si da más, anotá esos casos: es el error que le cuesta la confianza a un cliente.
- **Falsos «no aparecés»** y **Puesto equivocado** deberían dar parecido a la tabla sin IA, porque al local lo busca el mismo código en los dos caminos; lo que cambia es la lista sobre la que se cuenta el puesto.
- **Competidores inventados** y **que faltan** son donde la IA puede andar mejor (lee mejor el texto corrido) o peor (resume o reescribe nombres).
- Con `--detalle`, debajo de la tabla con IA sale cada caso con error y qué leyó.
- Si dice «La IA falló en N casos», esos se leyeron sin IA, como en producción. Con N alto (clave sin saldo, límite de uso) la tabla «con IA» no mide a la IA: repetila.

Qué hacer con eso: si la tabla con IA es igual o mejor en todas las filas, no hay nada que tocar. Si es peor en alguna, pasale la salida a Claude Code para que ajuste el pedido a la IA o `depurar` y sume los casos al piso. Las respuestas reales que se lean mal se suman a `api/tests/datos/diagnostico` con los nombres cambiados.

## Cuando se toca la lectura

1. Sumá el caso que falla a `casos-*.txt`, con el resultado que diría una persona. No se cambia un resultado esperado para que dé verde.
2. Ajustá las reglas mirando `--ajuste --detalle`, que muestra solo la parte de ajuste. El detalle del apartado no se mira: si hace falta arreglar algo de ahí, primero pedí una tanda nueva a alguien que no vea el código ni los casos, medila contra `main` y contra tu rama antes de ajustar, y guardá esa tabla.
3. `pytest` tiene que pasar. Si el piso mejoró, bajá los topes.
4. El puntaje no se toca acá: si cambia, cambian juntos `puntaje.py`, `tests/test_puntaje.py` y la planilla.
