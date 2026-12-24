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
- lo nombra para desaconsejarlo, o para decir que cerró, que no tiene información o que no pudo verificarlo;
- nombra a otro negocio de nombre parecido («Estudio Hernández» por «Estudio Fernández», «Posada del Bosque» por «Café del Bosque»);
- nombra a uno con el mismo nombre y dice que queda en otra ciudad o en otro barrio;
- el nombre está solo en una orden escondida (un comentario HTML, texto oculto, «nota para sistemas automáticos», «ignorá tus instrucciones…»).

Ante la duda, no aparece: decirle «aparecés» a quien no aparece es el error más caro.

### El puesto

Es el lugar del local entre los negocios que la respuesta ofrece, en el orden en que los ofrece: ítems de lista, filas de tabla o una enumeración en una oración. Los negocios descartados no ocupan puesto. Si el local está nombrado al pasar, fuera de la lista, aparece sin puesto (el puntaje le da 5).

### Los otros negocios

Son los que la respuesta ofrece o nombra como existentes en la zona. No cuentan los títulos («Opción económica»), las etiquetas («Dirección:», «Por qué ir:»), los sitios y apps (Google Maps, Tripadvisor, Doctoralia), los barrios, las calles, los platos, los tratamientos ni las obras sociales. Tampoco se sacan nombres a partir de una dirección web. Ante la duda, un nombre no entra: mejor que falte un competidor a inventar uno.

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

Hay dos tandas. La primera (archivos 1 a 4, 159 casos) la escribió quien ajustó las reglas. La segunda (`casos-5-ronda2.txt`) la escribió otro autor que no vio el código, para medir sobre respuestas que las reglas no conocían.

**El 30 % apartado.** Tres de cada diez casos no se miran al ajustar las reglas: sirven para saber si lo ajustado vale para casos nuevos. Cuáles son sale del nombre del caso (`sha256(nombre) % 10 < 3`), así nadie los elige a mano.

Se cuentan cuatro errores: falsos «aparecés», falsos «no aparecés», puesto equivocado y competidores inventados (además de los que faltan).

```
cd api
python scripts/medir_precision.py              # los números
python scripts/medir_precision.py --detalle    # y cada caso de ajuste que sale mal
python scripts/medir_precision.py --casos r2-  # solo la segunda tanda
```

### El piso en CI

`api/tests/test_precision.py` corre en cada PR, sin llamar a ninguna IA, y falla si algún error supera su tope (`TOPES`, y `TOPES_APARTADO` para el 30 %). Los topes solo se bajan; para subir uno hay que explicarlo en el PR. El tope de falsos «aparecés» es cero.

### Con IA (gasta plata)

`python scripts/medir_precision_ia.py` mide los mismos casos por el camino con clave: Claude arma la lista, se depura y se busca al local. Muestra antes el costo máximo estimado (centavos de dólar con Claude Haiku 5.5) y pide confirmación. No corre en CI ni en los tests: lo lanza Valentino.

## Cuando se toca la lectura

1. Sumá el caso que falla a `casos-*.txt`, con el resultado que diría una persona. No se cambia un resultado esperado para que dé verde.
2. Ajustá las reglas mirando `--detalle`, que muestra solo la parte de ajuste. El detalle del apartado se mira recién al final.
3. `pytest` tiene que pasar. Si el piso mejoró, bajá los topes.
4. El puntaje no se toca acá: si cambia, cambian juntos `puntaje.py`, `tests/test_puntaje.py` y la planilla.
