# Próximos pasos de Aparecé

En orden. Cada uno es una tarea para pedirle a Claude Code.

## Esta semana

1. **Probar con claves reales.** Cargar `ANTHROPIC_API_KEY` (y las de OpenAI y Gemini si las hay) y correr 3 diagnósticos de locales reales de La Plata. Comparar con lo que responde la app de cada motor y anotar las diferencias.
2. **Login simple.** Antes de publicarlo, una contraseña única (variable de entorno) para que solo entre Valentino.
3. **Publicarlo.** Web en Vercel, API en Railway o Render, base Postgres en Neon o Supabase (`DATABASE_URL`).

## Diciembre (v0 y v1)

4. **Informe como imagen o PDF** generado en el servidor, para mandarlo por WhatsApp sin imprimir.
5. **Exportar a la planilla.** Bajar las respuestas en CSV con las columnas de la pestaña Respuestas.
6. **Cliente y local.** Pasar de diagnósticos sueltos a clientes con uno o más locales.
7. **Medición mensual.** Un diagnóstico programado por mes y comparación con el mes anterior en el informe.

## Enero y febrero (v2)

8. **Acciones con IA, con aprobación humana:** descripción de la ficha de Google, preguntas frecuentes para la web y borradores de respuestas a reseñas.
9. **Cobro con Mercado Pago**, con suscripción mensual en pesos.
10. **Datos de lugares** estilo VOYGR, como agregado del Plan Gestión.

## Ideas para más adelante

- Panel para agencias, con varias marcas.
- Alertas cuando un local deja de aparecer.
- Más rubros: los de `consultas.py` se agregan sin tocar el resto del código.
