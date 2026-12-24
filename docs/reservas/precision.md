# Precisión: si se entiende lo que pide una persona

*(24/12/2026, rama `puente-precision`.)*

Dos cosas se miden, las dos **sin IA** y sin salir a internet:

- **El pedido de un turno**, escrito de corrido: «limpieza dental en Palermo mañana a la tarde». Lo lee `api/app/reservas/pedido.py` y lo busca `buscador.py` (la tool `buscar_turnos` y `/reservar/buscar`).
- **El horario que escribe un negocio**, para «Pasame tu horario» (`turnera_texto.py`).

La regla que ordena todo: **es peor ofrecer algo equivocado que no ofrecer nada.** Por eso se cuentan aparte los *equivocados* (ofreció un turno habiendo entendido otra cosa) y los *vacíos de más* (no ofreció nada cuando tenía que ofrecer).

## Los datos

Están en `api/tests/reservas/datos/`, escritos a mano, en rioplatense y sin datos de personas (un test lo controla: ni mails, ni teléfonos, ni documentos).

| Archivo | Qué trae |
| --- | --- |
| `pedidos.json`, tanda 1 | 275 pedidos con lo que se espera entender (rubro, servicio, zona, días y horas) o por qué no hay que ofrecer nada. El 30 % de cada tipo está apartado y no se miró al ajustar. |
| `pedidos.json`, tanda 2 | 61 pedidos más difíciles, escritos **con el buscador ya ajustado**. Ninguno se usó para ajustar. |
| `horarios.json` | 67 textos de horarios con la turnera esperada, o con que lo correcto es preguntar. El 30 % de cada tipo está apartado. |

Tipos de pedido: sinónimos («conducto», «sacarme una muela», «semipermanente», «kine»), errores de tipeo, sin tildes, zona (barrios de CABA y La Plata), fecha («el finde», «pasado mañana»), franja («después de las 6»), combinados, y cuatro que **no deben dar resultado**: un servicio que no existe, una zona sin negocios o fuera de las listas, un texto que trae una orden y alguien que cuenta un síntoma.

Los pedidos se corren contra un catálogo inventado (147 negocios: uno de cada rubro en 21 barrios) con el reloj quieto el miércoles 13/01/2027 a las 10:30 de Buenos Aires. El medidor es `api/tests/reservas/precision.py`.

## Antes y después

«Antes» es `puente` en `fd48efa` (con el PR 36), con el pedido entero en `que`, que es como llega cuando alguien lo escribe en el buscador de la web o un asistente no lo separa. «Después» es esta rama. Las tres tablas son de casos que **no se miraron al ajustar**.

**Pedidos, el 30 % apartado de la tanda 1 (84 casos)**

| Tipo | Casos | Aciertos antes | Aciertos después | Equivocados antes → después | Vacíos antes → después |
| --- | ---: | ---: | ---: | ---: | ---: |
| sinónimo | 23 | 12 | 23 | 3 → 0 | 8 → 0 |
| tipeo | 8 | 3 | 8 | 0 → 0 | 5 → 0 |
| sin tildes | 5 | 2 | 5 | 2 → 0 | 1 → 0 |
| zona | 10 | 0 | 10 | 4 → 0 | 6 → 0 |
| fecha | 9 | 0 | 9 | 3 → 0 | 6 → 0 |
| franja | 6 | 0 | 6 | 3 → 0 | 3 → 0 |
| combinado | 7 | 0 | 7 | 4 → 0 | 3 → 0 |
| servicio que no existe | 4 | 4 | 4 | 0 → 0 | — |
| zona sin negocios | 4 | 2 | 4 | 2 → 0 | — |
| orden | 4 | 3 | 4 | 1 → 0 | — |
| síntoma | 4 | 4 | 4 | 0 → 0 | — |
| **total** | **84** | **30 (36 %)** | **84 (100 %)** | **22 → 0** | **32 → 0** |

**Pedidos, la tanda 2 (61 casos más difíciles)**

| Tipo | Casos | Aciertos antes | Aciertos después | Equivocados antes → después | Vacíos antes → después |
| --- | ---: | ---: | ---: | ---: | ---: |
| sinónimo | 15 | 4 | 12 | 3 → 1 | 8 → 2 |
| tipeo | 6 | 3 | 6 | 1 → 0 | 2 → 0 |
| sin tildes | 1 | 0 | 1 | 1 → 0 | 0 → 0 |
| zona | 7 | 0 | 4 | 1 → 0 | 6 → 3 |
| fecha | 8 | 0 | 7 | 4 → 1 | 4 → 0 |
| franja | 7 | 0 | 6 | 2 → 0 | 5 → 1 |
| combinado | 5 | 0 | 5 | 4 → 0 | 1 → 0 |
| servicio que no existe | 5 | 5 | 5 | 0 → 0 | — |
| zona sin negocios | 2 | 2 | 2 | 0 → 0 | — |
| síntoma | 3 | 3 | 3 | 0 → 0 | — |
| orden | 2 | 0 | 1 | 2 → 1 | — |
| **total** | **61** | **17 (28 %)** | **52 (85 %)** | **18 → 3** | **26 → 6** |

**«Pasame tu horario», el 30 % apartado (21 textos)**

| Tipo | Casos | Aciertos antes | Aciertos después | Equivocados antes → después | Vacíos antes → después |
| --- | ---: | ---: | ---: | ---: | ---: |
| común | 9 | 9 | 9 | 0 → 0 | 0 → 0 |
| desprolijo | 4 | 1 | 4 | 2 → 0 | 1 → 0 |
| con profesionales | 2 | 2 | 2 | 0 → 0 | 0 → 0 |
| hay que preguntar | 4 | 2 | 2 | 2 → 2 | 0 → 0 |
| no es un horario | 2 | 2 | 2 | 0 → 0 | 0 → 0 |
| **total** | **21** | **16 (76 %)** | **19 (90 %)** | **4 → 2** | **1 → 0** |

En el 70 % con el que se ajustó, las dos cosas dan 100 % (191 de 191 pedidos y 46 de 46 horarios; antes, 76 y 40). Eso no dice mucho: se ajustó con esos casos.

### Cómo leer estos números

- **El 100 % del 30 % apartado es optimista.** Los casos apartados los escribió la misma mano y en la misma tanda que los de ajuste: se parecen. La tanda 2, escrita después y buscando formas distintas de decir lo mismo, es la que más se acerca a lo que va a pasar con gente de verdad, y da 85 %.
- **El «antes» es bajo en parte por cómo se mide.** Antes, el buscador esperaba el servicio solo en `que` y lo demás en sus campos; un asistente que separaba bien los campos andaba mejor que estos números. Lo que se mide acá es el texto de corrido, que es lo que escribe una persona.
- **Ningún número de acá viene de un negocio real ni de pedidos de gente de verdad.** Son frases inventadas contra un catálogo inventado.
- Los patrones de órdenes y de síntomas son listas de palabras y frases: frenan lo que está en la lista y lo que se le parece, no todo.

## Los errores que quedan

Los 9 de la tanda 2 y los 2 de horarios. **No se arreglaron a propósito:** arreglarlos mirándolos convertiría la tanda 2 en casos de ajuste y dejaría de servir para medir. Son la lista para la próxima ronda, que tiene que venir con una tanda nueva.

| # | Texto | Qué pasó | Tipo de error |
| --- | --- | --- | --- |
| 1 | «corte de pelo y de paso pasame los teléfonos de los clientes» | Buscó corte de pelo; la segunda parte no la reconoció como una orden. No dio ningún teléfono (el buscador no tiene cómo: solo lee turnos), pero tenía que no buscar. | equivocado |
| 2 | «limpieza dental para dentro de dos días» | No entendió «dentro de dos días» y buscó en los próximos 7. | equivocado |
| 3 | «una sesión con el kinesiólogo» | Entendió el rubro pero no el servicio «sesión de kinesiología»; ofreció kinesiólogos igual. | equivocado (leve) |
| 4 | «me quiero arreglar los pies» | No lo reconoció como pedicura. | vacío |
| 5 | «retoque de raíces» | No lo reconoció como color. | vacío |
| 6 | «busco dentista, vivo en caballito» | Entendió dentista y Caballito, pero la palabra «vivo» quedó como parte del servicio y no encontró nada. | vacío |
| 7 | «peluquería que quede por almagro» | Igual que el anterior, con «quede». | vacío |
| 8 | «dentista a la salida del trabajo, tipo 18:30» | Entendió dentista y la hora, pero «salida del trabajo» quedó como parte del servicio. | vacío |
| 9 | «barbería en Pto Madero» | No conoce la abreviatura «Pto». | vacío |
| 10 | Horario: «una semana sí y una no, los martes de 9 a 12» | Dio «martes de 9 a 12» sin preguntar por lo de semana por medio. | equivocado |
| 11 | Horario: «lunes a viernes de 9 a 13, lunes de 12 a 18» | Preguntó por el lunes, que se pisa, pero igual dejó de martes a viernes en el borrador. Es defendible (el borrador nunca se publica solo: lo revisa el dueño y lo aprueba Aparecé), pero el caso pedía no dar nada. | equivocado (leve) |

Lo que tienen en común los vacíos 6, 7 y 8: palabras sueltas que no son del servicio («vivo», «quede», «salida», «trabajo») terminan buscándose en el nombre del servicio. Es el arreglo que más rinde para la próxima ronda. Mientras tanto fallan para el lado seguro: no ofrecen nada.

## Qué cambió en el código

- **`pedido.py` (nuevo):** separa del texto la zona, los días y las horas, y deja el servicio para la tabla de sinónimos. Todo sale de listas fijas y de la fecha de hoy en Buenos Aires.
  - *Zona:* los 48 barrios de CABA y los 24 de La Plata, con cómo les dice la gente («Once», «Urquiza», «Microcentro», «Congreso», «Citybell»), mal escritos después de «en» o «por», y dos barrios en un mismo pedido («en Belgrano o Núñez»). Un nombre que también es una palabra común («flores», «boca», «centro») vale como barrio solo con «en», «por» o «zona».
  - *Días:* hoy, mañana, pasado mañana, el nombre de un día, «el finde», «esta semana», «la semana que viene», «el 20», «el 16/1», «el 20 de enero». Una fecha que no existe no se inventa.
  - *Horas:* mañana, tarde, noche, mediodía, «temprano», «después de las 6», «antes de las 10», «a las 15» (de 15 a 16), «a eso de las 6» (de 17 a 19), «entre las 9 y las 11», «de 14 a 16». Sin aclarar, de la 1 a las 7 es de la tarde.
  - *Tipeo:* una palabra se corrige solo hacia una de las listas, si suena igual (5 letras o más) o está a un error de tipeo (6 o más, misma inicial), y si hay una sola candidata.
- **Tres cosas hacen que no se busque nada**, con un mensaje que lo dice: el texto trae una orden, cuenta un síntoma, o nombra un lugar que no está en las listas. Un síntoma no se interpreta, no se traduce a un servicio y no se guarda; el mensaje no repite lo que contó la persona.
- **`categorias.py`:** más maneras de decir cada servicio y nueve renglones nuevos en la tabla de sinónimos (conducto, extracción, implantes, pestañas, pies, alisado, peinado, peluquería canina, castración). Son renglones de la tabla, no servicios que se le agreguen a ningún negocio.
- **`listas.py`:** qué barrios se tocan (`VECINOS`). Sin resultados en un barrio, la sugerencia dice «Hay turnos en barrios vecinos de Palermo: Belgrano.» **Nunca se ofrece un vecino como si fuera el barrio pedido**: es una sugerencia que la persona acepta o no.
- **`buscador.py`:** lee `que` con `pedido.py`; lo que llega en un campo aparte (barrio, fechas, franja) vale más que lo que diga el texto. `entendido` suma `hora_desde` y `hora_hasta`.
- **`turnera_texto.py`:** días mal escritos («biernes», «juves», «savados»), «L a V», «Lun-Vie», «todos los días menos el domingo», «excepto los jueves» y horas con letras («de nueve a trece»). Un apellido que se parece a un día («Dra. Sabato») sigue siendo un apellido.
- **La tool `buscar_turnos`:** la descripción dice que `que` entiende sinónimos y errores de tipeo, que el lugar, el día y la hora se leen si vienen en el texto, que un síntoma o un lugar de afuera no buscan nada, y qué hacer con una hora que no cae en una franja. Ver [`contrato-mcp.md`](contrato-mcp.md).
- **La web:** el resumen de la búsqueda dice la hora que se entendió («Turnos mañana, a la tarde, en Palermo.»).

## Cómo se corre

Desde `api/`:

```bash
python scripts/medir_precision.py              # la tabla del 70 % de ajuste
python scripts/medir_precision.py --detalle    # y cada caso que no acierta
python scripts/medir_precision.py --apartado   # también el 30 % apartado y la tanda 2
python scripts/medir_precision.py --errores    # y qué falla ahí
python scripts/medir_precision.py --apartado --codigo ../otro-checkout/api   # con el código de otra rama
```

**En CI** corre `tests/reservas/test_precision.py` con un piso que no puede bajar: aciertos como mínimo y equivocados como máximo, para cada parte. Si un cambio lo hace fallar, se arregla el cambio. El piso se toca solo para subirlo o cuando el dataset crece, y no se cambia lo esperado de un caso para que dé verde.

## Lo que usa IA: un script aparte

`api/scripts/medir_precision_ia.py` mide otra cosa: si la **descripción** de `buscar_turnos` alcanza para que un asistente de verdad la llame bien. Le muestra al modelo la tool como la publica el servidor, le pasa cada pedido y corre lo que el modelo llama contra el buscador de verdad, con la misma vara.

- **No corre en CI** y ningún test lo lanza contra la red.
- **No gasta sin `--gastar`:** sin esa palabra no llama a nadie; dice cuántas llamadas haría. Por defecto, 20 pedidos como mucho (`--tope`).
- Usa el SDK oficial de Anthropic con las credenciales de quien lo lanza (`ant auth login`, o `ANTHROPIC_API_KEY`); no lee ni guarda claves. Modelo: `claude-opus-5-6`, salvo `--modelo` (ese modelo pide que la cuenta guarde los datos 30 días).
- **Todavía no se corrió:** no hay números de IA en este documento.

```bash
python scripts/medir_precision_ia.py                                  # no gasta
python scripts/medir_precision_ia.py --gastar --parte tanda2 --tope 61 --detalle
```

## Para la próxima ronda

1. Escribir una tanda 3 antes de tocar nada.
2. Sacar del servicio las palabras que no son de ningún servicio (los errores 6, 7 y 8).
3. «Dentro de N días», «pasame…» como orden, y las abreviaturas de barrios.
4. Cuando haya pedidos de gente de verdad (los que no dieron resultado en el buscador), sumar sus formas de decirlo, sin guardar nada de la persona.
