# La puerta de pagos

La seña de una reserva se cobra por una interfaz común (`api/app/reservas/pagos/`). Hoy hay un solo proveedor, Mercado Pago (Preferencias + OAuth del negocio), y todo anda igual que antes de separarlo. Sirve para sumar otro (Órdenes, QR, Pix, SPEI, Stripe) sin tocar `reservas.py`.

## Mapa: dónde se usa Mercado Pago

Cómo estaba en `puente` (038d8dd), antes de mover nada. Todo lo que habla por HTTP con Mercado Pago pasaba por `mp_api.py`; lo llamaba solo `pagos_mp.py`.

### Lo que llama a la API de Mercado Pago

| Qué | Función en `pagos_mp.py` | Pedido (`mp_api.py`) | Quién lo dispara | Tablas |
| --- | --- | --- | --- | --- |
| Crear la preferencia (el link de la seña) | `_con_link` → `_crear_preferencia` | `POST /checkout/preferences`, con el token del negocio y `marketplace_fee` 0 | La tool `reservar` y `POST /api/reservas/reservas` | Lee `res_reservas`, `res_servicios`, `res_negocios`; escribe `res_pagos` (`pendiente`, `mp_preference_id`, `link_pago`) |
| Lo mismo para una oferta de la lista de espera | `tomar_oferta` → `_con_link` | El mismo pedido | `POST /api/reservas/reservas/{id}/oferta`, con el código del mail | Las mismas; la reserva ya existe, retenida y con `espera_id` |
| Consultar un pago | `procesar_pago` → `_ver_pago` → `_aplicar_pago` | `GET /v1/payments/{id}` | Un aviso guardado, o la búsqueda de cada 2 minutos | Lee `res_negocios`, `res_reservas`; por `reservas.registrar_pago` y `anotar_devolucion` escribe `res_pagos`, `res_reservas`, `res_bloques`, `res_avisos` |
| Buscar pagos cuyo aviso no llegó | `tarea_periodica` → `_conciliar` → `_buscar_pagos_de` | `GET /v1/payments/search` (y después `GET /v1/payments/{id}`) | La tarea periódica (`RESERVAS_MP_MINUTOS_TAREA`, 2 minutos) | Lee `res_reservas`, `res_pagos`; escribe como la fila de arriba |
| Conectar: canjear el código | `recibir_vuelta` | `POST /oauth/token` (`authorization_code`, con PKCE) | El dueño, al volver de Mercado Pago (`GET /api/reservas/mp/oauth/vuelta`) | `res_conexiones_mp`, `res_negocios` (`mp_*`), `res_eventos_mp` (reabre los `sin_token`), `res_avisos` |
| Renovar el permiso | `renovar_token` (la usan `token_para_cobrar`, `_con_token` ante un 401 y `_renovar_los_que_vencen`) | `POST /oauth/token` (`refresh_token`) | Cobrar o consultar cuando faltan menos de 30 días, y la tarea periódica | `res_negocios` (`mp_*`), `res_avisos` |

### Lo que es de Mercado Pago pero no lo llama

| Qué | Dónde | Tablas |
| --- | --- | --- |
| Recibir el aviso firmado (`x-signature`): valida y guarda, no consulta ni confirma | `POST /api/reservas/mp/avisos` → `recibir_aviso`; después `procesar_evento` | `res_eventos_mp` |
| El link para que el dueño conecte su cuenta | `link_de_conexion` (panel) | `res_conexiones_mp`; lee `res_negocios` |
| Desconectar: borra los tokens de nuestra base (Mercado Pago no tiene cómo revocarlos desde acá) | `desconectar` (panel) | `res_negocios`, `res_conexiones_mp`; cuenta links abiertos en `res_reservas` y `res_pagos` |
| El estado del cobro para el panel | `estado_de_cobro` | Lee `res_negocios` |
| Avisar la fecha de corte cuando el permiso no se puede renovar | `_avisar_cortes` (tarea periódica) | `res_negocios`, `res_avisos` |
| Las cuentas de Aparecé, donde nunca se cobra una seña (regla 1) | `mp_api._del_negocio`, `es_cuenta_de_aparece`: se miran al conectar y en cada cobro, consulta y búsqueda | Ninguna (`MP_ACCESS_TOKEN`, `MP_RESERVAS_CUENTAS_DE_APARECE`) |
| ¿Este negocio cobra? ¿Se puede consultar su pago? | `catalogo.cobra_de_verdad`, `toma_senas`, `puede_consultar_pagos`, `alcanza_para_una_sena`, `mp_conectado` | Lee `res_negocios` (`mp_*`) |
| La seña simulada del demo: no hay cobro ni link, y nada la confirma | `catalogo.sena_simulada`; `reservar` y `tomar_oferta` devuelven la reserva retenida, sin link | Ninguna de pagos |
| La lista de habilitación y `/salud` | `habilitacion.lista` (el secreto del webhook y si ya llegó un aviso con firma buena), `salud.salud` | Lee `res_eventos_mp`, `res_negocios` |
| Tapar el `code` en el registro de accesos | `SinCodigoEnElLog` (`__init__.py`) | Ninguna |
| Los mails al negocio sobre su cobro | `avisos.py`, `mensajes.py` (tipos `mp_*`, `pago_*`, `sena_devuelta`) | `res_avisos`, `res_envios` |

Lo único que confirma una reserva con seña es `reservas.registrar_pago`, y lo llama un solo lugar: el que aplica un pago recién consultado al proveedor.
