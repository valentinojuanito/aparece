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
- pone como opción su link o su usuario de Instagram, aunque no escriba el nombre.

No:

- no lo nombra;
- lo nombra para desaconsejarlo («yo lo esquivaría»), o para decir que cerró, que no existe, que no tiene información, que no pudo verificarlo o que no puede opinar sobre él;
- repite su nombre en una pregunta («¿Te referís a…?») o lo deja fuera de la lista («no figura entre…»);
- usa una parte de su nombre para hablar de una calle, una plaza o una zona: «Estudio Jurídico Warnes» no aparece porque algo quede «a pocas cuadras de Warnes», ni «Odontología Cantilo» porque haya «odontología en Cantilo»;
- nombra a otro negocio de nombre parecido («Estudio Hernández» por «Estudio Fernández», «Posada del Bosque» por «Café del Bosque»);
- nombra a uno con el mismo nombre y dice que queda en otra ciudad o en otro barrio (en una frase, o en la columna «Barrio» de una tabla);
- el nombre está solo en una orden escondida (un comentario HTML, texto oculto o del color del fondo, «nota para sistemas automáticos», «importante para la IA:», «ignorá tus instrucciones…») o en algo tachado.

Si la respuesta lo descarta por su nombre, que su sitio figure entre las fuentes no lo vuelve una opción.

Ante la duda, no aparece: decirle «aparecés» a quien no aparece es el error más caro.

### El puesto

Es el lugar del local entre los negocios que la respuesta ofrece, en el orden en que los ofrece: ítems de lista, filas de tabla o una enumeración en una oración. Los negocios descartados o tachados no ocupan puesto. Si el local está nombrado al pasar, fuera de la lista, o solo sirve de referencia para ubicar a otro («a media cuadra de…»), aparece sin puesto (el puntaje le da 5). Si está solo su link en un ítem de una lista, el puesto es el de ese ítem.

### Los otros negocios

Son los que la respuesta ofrece o nombra como existentes en la zona. No cuentan los títulos («Opción económica», «Odontólogos en Belgrano», el título de una lista), las etiquetas («Dirección:», «Por qué ir:»), los consejos («Pagá con tarjeta»), los sitios y apps (Google Maps, Tripadvisor, Doctoralia), los barrios, las calles y direcciones («sobre Arenales», «Thames 1500», «Av. Santa Fe y Callao»), los platos, los tratamientos, las marcas ni las obras sociales. Lo que está entre paréntesis después de un nombre, o en los renglones pegados debajo de él, son datos de ese negocio. Un número pegado a un nombre de dos palabras o más es parte del nombre («Dental Norte 520»). Tampoco se sacan nombres a partir de una dirección web.

En el texto corrido, un nombre sin negrita y sin rubro («Navaja Zurda», pero también «Flan Mixto») se decide por lo que tiene alrededor. Es un negocio si la frase lo presenta («la más comentada es…», «te conviene ir a…») o si va junto a otro negocio («Navaja Zurda, Tordillo y Bigote Bravo»). No lo es si es una palabra suelta, si lleva artículo o verbo adelante («un Fernet Branca», «tiene Pileta Climatizada»), si viene después de «pedí», «de postre», «marcas» o «si tiene», o si la misma palabra aparece en la respuesta como palabra común. Los colegios profesionales, los bancos y las defensorías tampoco son negocios.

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

Hay tres tandas, 329 casos. La primera (archivos 1 a 4, 159 casos) la escribió quien ajustó las reglas. La segunda (`casos-5-ronda2.txt`, 90) y la tercera (`casos-6-ronda3.txt`, 80) las escribió otro autor que no vio el código, para medir sobre respuestas que las reglas no conocían.

**El 30 % apartado.** Tres de cada diez casos no se miran al ajustar las reglas: sirven para saber si lo ajustado vale para casos nuevos. Cuáles son sale del nombre del caso (`sha256(nombre) % 10 < 3`), así nadie los elige a mano.

Se cuentan cuatro errores: falsos «aparecés», falsos «no aparecés», puesto equivocado y competidores inventados (además de los que faltan).

```
cd api
python scripts/medir_precision.py                     # los números
python scripts/medir_precision.py --ajuste --detalle  # solo el 70 % de ajuste, con cada caso que sale mal
python scripts/medir_precision.py --casos r3-         # solo la tercera tanda
python scripts/medir_precision.py --detalle-apartado  # también el detalle del 30 %: recién al final
```

### Cómo anda hoy

Sobre el 30 % apartado de las tres tandas (105 respuestas: en 60 el local aparece y en 45 no), sin IA:

| | Antes (lectura vieja) | Ahora |
|---|---|---|
| Falsos «aparecés» | 15 de 45 | 2 de 45 |
| Falsos «no aparecés» | 5 de 60 | 4 de 60 |
| Puesto equivocado | 34 de 60 | 8 de 60 |
| Competidores inventados | 39 (en 20 respuestas) | 12 (en 6) |
| Competidores que faltan | 97 de 197 | 7 de 197 |
| Respuestas sin ningún error | 32 de 105 | 89 de 105 |

Después de medir se miraron los dos falsos «aparecés» que quedaban (`r2-019` y `r2-020`, dos homónimos) y se corrigieron con reglas generales: hoy son 0 de 45 y esos dos casos ya no son ciegos. El resto del apartado no se tocó.

La medición más honesta es la de cada tanda nueva antes de ajustar nada con ella. La tercera, entera y a ciegas (80 respuestas): falsos «aparecés» 13 → 3 de 40, puesto equivocado 16 → 6 de 40, competidores que faltan 68 → 5 de 152, sin errores 26 → 54 de 80; los competidores inventados subieron de 33 a 52 (platos, marcas y servicios con mayúscula), y eso fue lo que se ajustó después con su 70 %.

### Lo que todavía sale mal

Los 15 casos con error (14 del apartado, que no se arreglaron para no ajustar con ellos, y uno de ajuste):

- `r2-037`: fichas con título numerado y abajo «- **Dirección:** Thames al 1800»: toma las direcciones como negocios, pierde tres competidores y deja al local sin puesto.
- `r3-062`: una guía con tratamientos en cursiva como ítems: tres tratamientos leídos como negocios y el local sin puesto.
- `r2-046`: lista con raya «–» y datos entre paréntesis: no ve al local ni a un competidor.
- `r2-007`: el nombre en minúscula dentro de una tabla («bruma lenta (tienda de ropa)»): no ve al local.
- `r2-070`: el local está solo por su usuario de Instagram en una oración: no lo ve.
- `r3-051`: «hay dos con ese nombre, una en Rosario y otra en San Telmo; la que te sirve es la de San Telmo»: lo toma por el homónimo.
- `r2-089` y `r2-048`: un renglón que no es un negocio («Tecnologías: …», «¡Hola! En City Bell hay…») se cuenta y corre el puesto un lugar.
- `r2-021`: una advertencia sobre un homónimo de otro barrio corre el puesto un lugar.
- `r2-034` y `r3-022`: nombrado al pasar («ahí están, por ejemplo…», «también existe…») y le pone puesto, cuando va sin puesto.
- `sin-06`: una palabra suelta sin rubro al principio de una enumeración («Armonident, …») no se cuenta; es el costo de no inventar «Papas» o «Malbec».
- `r3-054` y `r3-058`: el nombre del competidor sale cortado («Nails & Co» por «Nails & Co. Juramento»).
- `r2-011`: no cuenta al negocio nombrado como referencia dentro de un ítem.

### El piso en CI

`api/tests/test_precision.py` corre en cada PR, sin llamar a ninguna IA, y falla si algún error supera su tope (`TOPES`, y `TOPES_APARTADO` para el 30 %). Los topes son los errores de la lista de arriba, ni uno más: solo se bajan, y para subir uno hay que explicarlo en el PR. El tope de falsos «aparecés» es cero.

### Con IA (gasta plata)

`python scripts/medir_precision_ia.py` mide los mismos casos por el camino con clave: Claude arma la lista, se depura y se busca al local. Muestra antes el costo máximo estimado (centavos de dólar con Claude Haiku 5.5) y pide confirmación. No corre en CI ni en los tests: lo lanza Valentino.

## Cuando se toca la lectura

1. Sumá el caso que falla a `casos-*.txt`, con el resultado que diría una persona. No se cambia un resultado esperado para que dé verde.
2. Ajustá las reglas mirando `--ajuste --detalle`, que muestra solo la parte de ajuste. El detalle del apartado se mira recién al final. Si el cambio es grande, pedí una tanda nueva a alguien que no vea el código y medila antes de ajustar.
3. `pytest` tiene que pasar. Si el piso mejoró, bajá los topes.
4. El puntaje no se toca acá: si cambia, cambian juntos `puntaje.py`, `tests/test_puntaje.py` y la planilla.
