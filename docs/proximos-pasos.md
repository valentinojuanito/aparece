# Próximos pasos de Aparecé

En orden. Cada uno es una tarea para pedirle a Claude Code.

## Hecho

- Informe público para el dueño, con PDF para WhatsApp, planes y promo.
- Varias mediciones por local, gráfico de evolución y botón para repetir el diagnóstico.
- Clave del panel (`ADMIN_CLAVE`) y archivos para publicar (`render.yaml`, `docs/deploy.md`).
- Script de prueba real con costo estimado (`scripts/primer_caso.py`).
- Precios cerrados en el informe y botón de WhatsApp con el plan elegido.
- Plan Gestión: checklist mensual por cliente y textos con IA para la ficha, la web y las reseñas.
- Búsqueda web obligatoria en ChatGPT y exactitud sin contradicciones cuando el local aparece.
- Marca: logos de Oblicua Labs y Aparecé, favicon y logo en el informe y en el PDF.
- Precisión del diagnóstico: lectura de las respuestas medida con casos guardados y piso en CI (`docs/precision-diagnostico.md`).

## Esta semana

1. **Prueba real controlada** con la clave de Anthropic (`docs/prueba-real.md`) y después el diagnóstico completo del estudio jurídico.
2. **Publicarlo** siguiendo `docs/deploy.md`.
3. **Comparar con las apps:** en los primeros diagnósticos reales, anotar las diferencias entre la API y la app de cada motor.
4. **Medir la lectura con IA:** correr `python scripts/medir_precision_ia.py` (centavos de dólar) y sumar a `api/tests/datos/diagnostico` las respuestas reales que se lean mal, con los nombres cambiados.
5. **Lo que la lectura todavía lee mal:** los 10 casos de «Lo que todavía sale mal» en `docs/precision-diagnostico.md`. Siete son del apartado de la cuarta tanda, que nadie miró: antes de arreglarlos, pedir una tanda nueva de casos a ciegas para seguir teniendo con qué medir.

## Diciembre (v0 y v1)

5. **Exportar a la planilla.** Bajar las respuestas en CSV con las columnas de la pestaña Respuestas.
6. **Cliente con varios locales.** Hoy cada local es independiente.
7. **Medición mensual automática.** Hoy se repite a mano desde el panel.

## Enero y febrero (v2)

8. **Acciones con IA, con aprobación humana:** descripción de la ficha de Google, preguntas frecuentes para la web y borradores de respuestas a reseñas.
9. **Cobro con Mercado Pago**, con suscripción mensual en pesos.
10. **Datos de lugares** estilo VOYGR, como agregado del Plan Gestión.

## Ideas para más adelante

- Panel para agencias, con varias marcas.
- Alertas cuando un local deja de aparecer.
- Más rubros (hoy son 22): se agregan en `consultas.py` y, para que no caigan en textos genéricos, en `gestion.py` (`SINGULAR`, `PREGUNTAS` y, si hace falta, `COMPLETAR` y `CUIDADOS`), `recomendaciones.py` (`EJEMPLOS_RESENAS`), `motores/demo.py`, `web/lib/informe.ts` (`SUSTANTIVOS`) y `web/lib/portada.ts` (`PARA_QUIENES`). Si los negocios llevan el rubro en el nombre («Veterinaria Huellas»), también en `OFICIOS` de `nombres.py`: sin eso, dos veterinarias distintas se leen como la misma. `tests/test_rubros.py` avisa si falta algo.
- Medir con IA de verdad los 15 rubros que se sumaron el 26/12/2026: hasta ahora solo se probaron con respuestas de ejemplo.
