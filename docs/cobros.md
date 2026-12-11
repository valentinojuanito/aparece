# Cobros de Aparecé

Armado el 11/12/2026 en la rama `cobros`, para prender en enero de 2027 con el monotributo y los puntos de venta de ARCA.
Se puede pasar a `main` antes: sin las claves de abajo no se cobra nada y `/contratar` dice «muy pronto».

## Cómo funciona

| Dónde | Cómo paga | Qué pasa solo | Qué hacés vos |
| --- | --- | --- | --- |
| Argentina | Suscripción de Mercado Pago desde `/contratar` (tarjeta o dinero en cuenta). Se cobra sola cada mes, o cada 12 meses en el anual. | Alta del cliente y su local, primer diagnóstico, Factura C con CAE, mail de bienvenida, baja si cancela en Mercado Pago, precio lleno después del mes de promo. | Nada. Si cambiás los precios en pesos, ver abajo. |
| Afuera (USD o EUR) | Link con tarjeta (Takenos, Payoneer u otro), transferencia a Takenos/Wise o pedido de pago de Payoneer. La moneda sale del país (España en euros, el resto en dólares; se puede cambiar). | Mail con cómo pagar 5 días antes de cada vencimiento, recordatorio el día que vence y a los 3 días, pausa a los 10 días sin pagar y reactivación al pagar. Botón «Ya pagué» para que el cliente avise (te llega un mail y queda primero en el panel). Alta y primer diagnóstico cuando confirmás. Borrador de la Factura E. | Mirar la cuenta cuando alguien avisa que pagó, tocar «Llegó el pago» en `/admin/cobros/` y hacer la Factura E en Comprobantes en línea. Si eligió Payoneer sin link, mandarle el pedido. |
| Plan a medida | WhatsApp | | Cotizar y cobrar por fuera |

- Precios en `api/app/cobros/planes.py` (los que se cobran) y `web/lib/cobros.ts` (los que se muestran): mes a mes sin mínimo, anual = 12 por 10 con precio fijo, primeros 10 con 50% del primer mes (solo mensual).
- Botón de baja y botón de arrepentimiento en `/baja/` (Disposición 954/2025: a la vista en la primera pantalla, sin registrarse, con código en el momento). La baja cancela sola la suscripción de Mercado Pago. Los pedidos que no se resuelven solos (mail sin plan o arrepentimiento con devolución) aparecen en el panel para contestar en 24 horas.
- Panel: `/admin/cobros/` (clientes, cobros de afuera, Facturas E, pedidos de baja, facturas con error).
- Una vez por día (GitHub Actions, `.github/workflows/cobros-tareas-diarias.yml`) la API concilia con Mercado Pago, arma los pedidos de afuera y reintenta las facturas que fallaron.
- Las altas de Mercado Pago que no se pagan en 7 días quedan «vencidas»: las tareas del día cancelan su link (el preapproval o el plan) en Mercado Pago.
- Alta repetida: con el mismo mail y negocio y un plan activo, el formulario dice «Ya tenés el plan X activo» y ofrece WhatsApp. Si hay un alta igual sin pagar de menos de 7 días, devuelve ese mismo link en vez de crear otro.
- Mails al cliente (solo con `RESEND_API_KEY`; sin la clave no sale nada): bienvenida con los próximos pasos, la factura y el link a `/baja/`; pago rechazado con el motivo y el link para reintentar; suscripción pausada; y reactivada.
- El panel muestra altas y bajas del mes, las altas sin pagar, los cupos de la promo y avisa si Mercado Pago está activo sin `MP_WEBHOOK_SECRETO` o sin facturación.
- Altas sin pagar (en pesos o afuera): entre 1 y 6 días después les llega un solo mail de «¿te quedó algo pendiente?» con el link para terminar. Las de afuera que en 14 días no pagaron ni avisaron quedan vencidas.
- El panel muestra lo que se cobra el próximo mes y tiene «Armar el link de pago para un cliente»: elegís plan, país y sus datos, y te da el link a `/contratar` con todo cargado y el mensaje para mandarlo por WhatsApp.
- `/contratar` también acepta esos datos en el link: `?plan=gestion&periodo=mensual&pais=Uruguay&negocio=…&email=…`.

## Facturación: por qué Afip SDK

Recomiendo **Afip SDK** (afipsdk.com) para la Factura C automática:

- Es una API REST sobre el web service oficial de ARCA (wsfe): no hay que lidiar con SOAP ni renovar tokens.
- El plan gratis alcanza para empezar (1 CUIT, 1.000 pedidos por mes; cada factura usa 2). El siguiente es USD 25 por mes.
- Tiene ambiente de prueba con un CUIT de prueba sin certificado, así que se puede probar todo antes de tener el tuyo.
- También cubre la Factura E (wsfex), para automatizarla cuando haya volumen.

La alternativa es **TusFacturasAPP**: hace la factura, el PDF y el mail al cliente en un solo paso, pero cobra un abono mensual en pesos y no tiene ambiente de prueba documentado. El código deja la facturación en un solo archivo (`api/app/cobros/facturacion.py`), así que cambiar de proveedor es reescribir `solicitar_cae`.

La factura se ve en `/factura/?id=…` con el QR de ARCA, y se imprime o se guarda en PDF desde el navegador.

## Qué tenés que hacer en enero

### 1. ARCA

1. Alta en el monotributo (servicios). Declarás tu empleo si seguís en relación de dependencia.
2. Dos puntos de venta en «Administración de puntos de venta y domicilios»:
   - Uno **«RECE para aplicativo y web services»** para la Factura C automática → `AFIP_PUNTO_VENTA_C`.
   - Uno **«Factura en línea»** para la Factura E de afuera, que hacés en Comprobantes en línea → `AFIP_PUNTO_VENTA_E`.
   Un punto de venta de web services no sirve en Comprobantes en línea, y al revés: por eso son dos.
3. Certificado digital para producción y autorizar el servicio «wsfe» a ese certificado. Afip SDK tiene una guía y una automatización que lo hace por vos.

### 2. Afip SDK

1. Crear la cuenta en afipsdk.com y copiar el access token → `AFIPSDK_ACCESS_TOKEN`.
2. Probar primero con `AFIP_ENTORNO=dev` y `AFIP_CUIT=20409378472` (CUIT de prueba).
3. Para facturar de verdad: `AFIP_ENTORNO=prod`, tu CUIT, y el certificado y la clave en `AFIP_CERT` y `AFIP_KEY`.
4. Completar `EMISOR_NOMBRE`, `EMISOR_DOMICILIO` y `EMISOR_INICIO_ACTIVIDADES`: salen impresos en la factura.

### 3. Mercado Pago

1. En «Tus integraciones», crear una aplicación (producto: Suscripciones).
2. Para probar: dos cuentas de prueba y las credenciales de producción del vendedor de prueba (`APP_USR-`) en `MP_ACCESS_TOKEN` y `MP_PUBLIC_KEY`. En diciembre Mercado Pago rechazó las suscripciones de esas cuentas (ver abajo).
3. Webhooks: URL `https://<tu-api>/api/cobros/mercadopago/webhook`, eventos de «Planes y suscripciones». Copiar la clave secreta → `MP_WEBHOOK_SECRETO`. Si el panel no deja configurar webhooks para suscripciones, no pasa nada: la vuelta del cliente a `/contratar/listo` y la tarea diaria traen igual el estado de Mercado Pago.
4. Cuando la prueba ande, pasar a las credenciales de producción (`APP_USR-…`).

### 4. Render

1. Pasar la API al plan de USD 7 por mes: el gratis se duerme y el checkout y los webhooks tardarían un minuto.
2. Cargar las variables de arriba (están en `render.yaml` y en `api/.env.example`).
3. En la web, `NEXT_PUBLIC_COBROS_ACTIVOS=1` para prender `/contratar` y los botones de baja y arrepentimiento de la portada.

### 5. Afuera

1. Cuenta de Payoneer verificada (para mandar pedidos de pago que se pagan con tarjeta).
2. Cuentas para recibir USD y EUR (Takenos o Wise). Sus datos van en `DATOS_TRANSFERENCIA_USD` y `DATOS_TRANSFERENCIA_EUR`, un dato por renglón como `Banco: …` o `IBAN: …`; vacías, esa opción no aparece.
3. Link de cobro con tarjeta: si Takenos o Payoneer te dan un link reutilizable para cobrar con tarjeta, ponelo en `LINK_TARJETA_USD` y `LINK_TARJETA_EUR` (con https). Es la opción más rápida para el cliente y la que aparece primero. Antes de cargarlo, probá vos que se pueda poner el monto y un concepto.
4. Caja de ahorro en dólares en un banco argentino: la plata cobrada afuera tiene que entrar dentro de los 20 días hábiles.

### 6. Avisos y tarea diaria

1. Resend (resend.com, gratis hasta 3.000 mails por mes): verificar el dominio aparece.com.ar en Cloudflare, copiar la clave → `RESEND_API_KEY`, y tu mail → `AVISOS_ADMIN`.
2. En GitHub, Settings > Secrets and variables > Actions: `API_URL` (la dirección de la API en Render) y `ADMIN_CLAVE`.

### 7. Prender

1. Publicar la grilla nueva de precios en la portada (otra tarea la tiene lista) y poner en cada tarjeta `<BotonContratar plan="medicion" />` o `"gestion"` (en `components/BotonesCobro.tsx`). En la tarjeta del Plan a medida, `<BotonPlanAMedida />`.
2. Hacer una compra real chica con tu propia tarjeta y darte de baja desde `/baja/`.

## Si cambiás los precios en pesos

1. Cambiar `COBRO_MEDICION_ARS` y `COBRO_GESTION_ARS` en Render (y los textos de la portada).
2. En `/admin/cobros/`, «Aplicar precios nuevos en pesos»: pasa las suscripciones mensuales al precio nuevo. El anual no se toca.
3. Avisar a los clientes antes: Mercado Pago les cobra el monto nuevo en el siguiente débito.

## Para probar en tu compu

```
cd api
COBROS_DEMO=1 uvicorn app.main:app --reload --port 8000
cd ../web
NEXT_PUBLIC_COBROS_ACTIVOS=1 npm run dev
```

Con `COBROS_DEMO=1` y sin `MP_ACCESS_TOKEN`, el pago en pesos se simula entero: alta, diagnóstico y factura marcada como simulada. Nunca lo uses en producción.

Los tests (`cd api && pytest`) prueban todo el recorrido con Mercado Pago, Afip SDK y Resend simulados, sin llamar a nada real.

## Qué quedó probado y qué se confirma en enero

- Probado el 11/12 con cuentas de prueba: el checkout lleva a Mercado Pago y, si no acepta el mail (400 «User bad request»), el alta va por un plan propio; el anual se crea cada 12 meses ($450.000, sin promo); PUT de monto al plan funciona; afuera, Payoneer y transferencia muestran instrucciones y quedan pendientes en el panel.
- No se pudo probar: Mercado Pago rechaza toda suscripción del Vendedor de prueba (400, también con tarjeta tokenizada y mail inventado) y el botón «Pagar suscripción» queda gris. Los tests lo cubren simulado. Se confirma con la compra chica real de enero:
  1. El pago entra y el cliente queda activo con factura.
  2. Después del primer pago pasa a precio de lista.
  3. El webhook llega con firma válida.
  4. ARCA devuelve el CAE de la Factura C (antes en homologación).
  5. La baja desde `/baja/` cancela en Mercado Pago.
