"""La puerta de pagos: la seña de una reserva se cobra por una interfaz común (docs/reservas/pagos.md).

- base.py: la interfaz y sus tipos. No sabe de ningún proveedor.
- mercadopago.py: el adaptador de Mercado Pago (el único que hay), sobre el cliente HTTP de ../mp_api.py.
- registro.py: qué proveedores hay y con cuál se cobra (RESERVAS_PAGOS_PROVEEDOR).
- flujo.py: lo que es igual con cualquier proveedor: reservar con seña, tomar una oferta, procesar los avisos y buscar
  los pagos cuyo aviso no llegó.

En esta carpeta los imports del módulo van con el nombre entero (app.reservas…): así la guarda de la regla 6 sigue
viendo que no se importa nada de afuera.
"""
