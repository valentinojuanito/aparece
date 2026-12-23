# La puerta de pagos

La seña de una reserva se cobra por una interfaz común (`api/app/reservas/pagos/`). Hoy hay un solo proveedor, Mercado Pago (Preferencias + OAuth del negocio), y todo anda igual que antes de separarlo. Sirve para sumar otro (Órdenes, QR, Pix, SPEI, Stripe) sin tocar `reservas.py`.

## Cómo está armado

| Archivo (`api/app/reservas/pagos/`) | Qué hace |
| --- | --- |
| `base.py` | La interfaz (`Proveedor`) y sus tipos. No sabe de ningún proveedor. |
| `mercadopago.py` | El adaptador de Mercado Pago: tokens, OAuth, preferencias, firma de los avisos, estados. Habla por HTTP solo con `../mp_api.py`. |
| `flujo.py` | Lo que es igual con cualquiera: reservar con seña, tomar una oferta, guardar y procesar un aviso, buscar pagos cada 2 minutos, y los controles antes de confirmar. |
| `proveedores.py` | Los proveedores que hay y con cuál se cobra (`RESERVAS_PAGOS_PROVEEDOR`; sin la variable, `mercadopago`). Con un nombre desconocido la API no arranca y el error dice cuáles hay. |

`pagos_mp.py` quedó como el nombre de antes: reenvía a `flujo.py` y `mercadopago.py` para que los tests y los scripts que lo usan anden sin cambios. El código nuevo no lo usa.

### La interfaz

| Método | Qué hace |
| --- | --- |
| `capacidades()` | Países, monedas, cómo se paga (`link`, `qr`, `referencia`), y si cancela, devuelve o sabe cobrar comisión de plataforma. |
| `crear_cobro(reserva, monto, comision_plataforma, vence_en, clave_idempotencia, *, permiso, ahora)` | Crea el cobro en la cuenta del negocio, lo guarda en la reserva y devuelve un `Cobro` (proveedor, id, link, QR o referencia, y vencimiento). Con la misma clave devuelve el mismo. Con una comisión distinta de 0 no crea nada (regla 1). |
| `consultar(id_externo, *, permiso, ahora)` | El pago, preguntado a la API: `EstadoCobro` con el estado normalizado y el crudo aparte. |
| `buscar(reserva_id, *, permiso, ahora)` | Los pagos de una reserva, por si un aviso no llegó. |
| `leer_aviso(encabezados, cuerpo, *, query, ahora)` | Valida la firma y dice qué pago consultar, o `FirmaInvalida`. No habla con el proveedor y no confirma nada. |
| `cancelar`, `devolver` | Opcionales. Mercado Pago no los tiene hechos (`capacidades()` lo dice) y nadie los llama. |
| `conectar_url`, `completar_conexion`, `desconectar` | La cuenta del negocio. Los tokens se guardan cifrados con `RESERVAS_CLAVE_CIFRADO`. |
| `permiso_para_cobrar`, `permiso_guardado`, `conectado`, `faltan`, `puede_cobrar`, `puede_consultar`, `negocios_de`, `cobro_el_negocio`, `es_un_id`, `tareas` | Lo que el flujo necesita saber del permiso y la cuenta sin conocer al proveedor. |

Estados: `pendiente`, `aprobado`, `rechazado`, `vencido`, `devuelto`. Un estado que el adaptador no conoce es `pendiente`: nunca confirma. En Mercado Pago:

| `status` de Mercado Pago | Estado |
| --- | --- |
| `approved` | aprobado |
| `rejected`, `cancelled` | rechazado |
| `cancelled` con `status_detail` = `expired` | vencido |
| `refunded`, `charged_back` | devuelto |
| `pending`, `in_process`, `authorized`, `in_mediation` y cualquier otro | pendiente |

El crudo queda en `res_eventos_mp.resultado` (`no_aprobado:rejected`), como siempre.

### Lo que no cambia con ningún proveedor

- Confirma solo `reservas.registrar_pago`, y lo llama un solo lugar (`flujo._aplicar_pago`) con un pago recién consultado, aprobado, de esa reserva, por el monto y la moneda de la seña, y cobrado por la cuenta de ese negocio. Hay un test que lo mira en todo el módulo. Si el negocio usa una agenda externa, antes se confirma el horario allá ([`agendas.md`](agendas.md)): si ya no está libre, la reserva queda en `conflicto` y no se confirma.
- La plata va a la cuenta del negocio, sin comisión.
- `RESERVAS_SOLO_DEMO` se mira antes que al proveedor (`catalogo.cobra_de_verdad`).
- La seña simulada del demo no pasa por acá: no hay cobro. No es el proveedor «simulado» de los tests, que vive en `api/tests/reservas/pagos_simulado.py` y la app no tiene.
- Al agente le llega el link de pago y nada más de la cuenta.

### Qué se guarda

En `res_reservas`: `proveedor_pago`, `id_externo` (en Mercado Pago, la preferencia; el id del pago sigue en `res_pagos.mp_payment_id`) y `clave_idempotencia` (`sena-<id de la reserva>`). En `res_conexiones_mp` y `res_eventos_mp`: `proveedor`. Lo que ya estaba es de Mercado Pago. Cada reserva se consulta con el proveedor que creó su cobro, aunque después cambie `RESERVAS_PAGOS_PROVEEDOR`: por eso un proveedor con reservas o avisos en la base no se saca de `proveedores.py`.

## Sumar un proveedor en 5 pasos

1. **Leer su documentación y anotar en `decisiones.md`:** cómo cobra el negocio en SU cuenta con un permiso que se pueda quitar (si la plata pasa por Aparecé, no sirve: regla 1), cómo se firma un aviso, cómo se consulta un pago y qué rubros prohíbe.
2. **El adaptador:** `pagos/<nombre>.py` con una clase que herede de `Proveedor`. Los tokens, cifrados y en columnas o tabla propias (`res_…`), con su migración en `db.py`. `crear_cobro` guarda con `reservas.guardar_link`; si el proveedor acepta clave de idempotencia, se le manda la misma.
3. **Los tests:** un servidor de mentira con `httpx.MockTransport` y un banco más en la fixture `p` de `tests/reservas/test_puerta_de_pagos.py`. La batería entera tiene que pasar sin cambiarla.
4. **Registrarlo** en `PROVEEDORES` (`pagos/proveedores.py`), con sus rutas de aviso y de conexión en `rutas.py` (la de avisos llama a `flujo.recibir_aviso(..., proveedor="<nombre>")`), y sus variables en `.env.example` y `deploy.md`.
5. **Probarlo con el demo** y cuentas de prueba, con `RESERVAS_SOLO_DEMO=1`, y recién después poner `RESERVAS_PAGOS_PROVEEDOR=<nombre>`.

Lo que todavía no está, porque hoy no hace falta: la variable elige un proveedor para todas las señas nuevas, no uno por negocio; `Pago.monto` y la moneda de la seña son pesos (`flujo.MONEDA`); y la reserva pública muestra solo un link (`link_pago`). Un proveedor que cobre con QR o con una referencia, o en otra moneda, suma además un campo al contrato (`contrato-mcp.md`) o al modelo. `reservas.py` no cambia en su máquina de estados.

## Candidatos (nada de esto está hecho)

| Proveedor | Para qué | Cómo se paga | Qué mirar antes |
| --- | --- | --- | --- |
| Orders de Mercado Pago (Argentina) | Reemplazar Preferencias, que Mercado Pago va a discontinuar (sin fecha; decidimos seguir con ella hasta el 31/1/2027) | Link, y QR interoperable que paga cualquier billetera | Que Checkout Pro con Orders ande con el token OAuth del negocio y `marketplace_fee` 0: el día 3 la única guía de marketplace era la de Preferencias. El QR es de la familia de [pagos presenciales](https://www.mercadopago.com.ar/developers/es/reference/in-person-payments/qr-code/orders/create-order/post): ver si sirve para una seña a distancia. |
| Mercado Pago Brasil | Negocios de Brasil | Pix | Mismo OAuth que hoy. A verificar: si hace falta una aplicación por país. Cobra en BRL. |
| Mercado Pago México | Negocios de México | SPEI (transferencia con referencia) | Lo mismo, en MXN. |
| Stripe Connect | Solo negocios de EE. UU., Brasil o México (no hay cuentas de Argentina) | Link; Pix en Brasil | Su doc no deja usar Pix a quienes venden telemedicina o medicina ([Pix en Stripe](https://docs.stripe.com/payments/pix)): deja afuera a buena parte de los consultorios. Cobro directo en la cuenta conectada, sin comisión nuestra. |
| Transferencias con conciliación (Talo) | Seña por transferencia, con un CVU por cobro | Referencia bancaria (CVU o alias) | A evaluar. No encontramos documentación pública de su API ni de sus avisos (23/12/2026). Lo primero: que la plata entre a la cuenta del negocio y no a la nuestra. |

## Mapa: dónde se usaba Mercado Pago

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

Las funciones de estas tablas conservan su nombre: las que hablan con Mercado Pago están ahora en `pagos/mercadopago.py`, y `tomar_oferta`, `_con_link`, `procesar_pago`, `_aplicar_pago`, `_conciliar`, `_buscar_pagos_de`, `recibir_aviso` y `procesar_evento`, en `pagos/flujo.py`. `_ver_pago` es ahora `MercadoPago.consultar`.
