# Ensayo general en Render

El puente de reservas publicado en Render y probado de punta a punta, hasta la primera seña pagada con plata real. Los pasos son los de [`deploy.md`](deploy.md); acá queda qué se probó y qué dio cada cosa.

Sin datos personales: no hay nombres, mails, teléfonos ni ids de cuentas de Mercado Pago. Tampoco claves: van solo en los paneles.

**Estado: en curso.** Empezó el sábado 19/12/2026. Cada paso se marca cuando se prueba; lo que dice «pendiente» todavía no se hizo.

## Cómo se hizo

- Los paneles (Render, Neon, Mercado Pago, Resend, Claude, ChatGPT) los manejó Valentino, de a un paso. El asistente guió y no vio ningún panel ni ninguna clave.
- Desde el entorno del asistente no se llega a `onrender.com` (la red de esa sesión no lo permite): el chequeo (`api/scripts/chequeo_render.py`) se corre desde la compu de Valentino, o desde la sesión si se habilitan esas dos direcciones.
- Código de partida: `puente` en `4a3bb0e` (PR 13). No se tocaron `aparece-api`, `aparece-web` ni `render.yaml`.

## Antes de empezar

| Qué | Resultado |
| --- | --- |
| `pytest` entero con SQLite | ✔ 1532 pasan |
| `pytest` entero con Postgres 16 local | ✔ 1532 pasan |
| `npm run build` | ✔ |

## Los pasos del ensayo

| Paso | Qué | Resultado |
| --- | --- | --- |
| B.1 | Las dos claves inventadas (`ADMIN_CLAVE` y `RESERVAS_CLAVE_CIFRADO`), en el gestor de contraseñas | ✔ |
| B.2 | Base en Neon: proyecto `aparece-reservas`, Postgres 16, US East 1, conexión directa (sin `-pooler`) | ✔ |
| B.3 | `aparece-reservas-api` en Render desde `puente`, con `RESERVAS_SOLO_DEMO=1` | pendiente |
| B.3 | El límite por IP ve la IP de cada cliente y no la del proxy de Render | pendiente |
| B.4 | `aparece-reservas-web`, `RESERVAS_WEB_URL` y `CORS_ORIGINS` | pendiente |
| B.5 | Resend con el remitente de prueba; reserva sin seña desde el celular, cuatro mails «[Prueba]» | pendiente |
| B.6 | Aplicación de Mercado Pago: credenciales, redirección, PKCE, permisos, Webhooks, Simular | pendiente |
| B.7 | Conector en Claude: reserva con origen `claude` | pendiente |
| B.8 | ChatGPT: reserva con origen `chatgpt` (15 minutos como máximo) | pendiente |
| B.9 | Cuentas de prueba de Mercado Pago (30 minutos como máximo) | pendiente |
| B.10 | Seña real chica: confirmación, plata en la cuenta correcta, mails, `/turnos`, vencimiento y cancelación | pendiente |
| B.11 | El demo queda conectado y cobrando para grabar el video | pendiente |

## La seña real (B.10)

Pendiente. Acá van: cuántos segundos tardó en confirmar, si confirmó el aviso de Mercado Pago o la búsqueda de pagos, y el resultado de cada verificación.

## Qué falló y cómo se arregló

Nada todavía.

## Lo que dijo ChatGPT

Pendiente.

## Volver el demo a seña simulada (después de grabar el video)

Pendiente de confirmar con lo que quede hecho en B.11. Los pasos son los de [`demo.md`](demo.md), «Volver el demo a seña simulada».

## Qué queda para habilitar negocios reales

Pendiente: depende de que todo B.10 dé bien. `RESERVAS_SOLO_DEMO` sigue en `1`.

## Para el Prompt 7

Pendiente.
