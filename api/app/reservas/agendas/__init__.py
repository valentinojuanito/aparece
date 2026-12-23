"""La puerta de agendas: de dónde salen los horarios y dónde se anota el turno (docs/reservas/agendas.md).

- base.py: la interfaz y sus tipos. No sabe de ningún sistema.
- propia.py: la agenda del puente, el único adaptador que hay.
- fuentes.py: qué agendas hay y cuál usa cada negocio.
- conexion.py: la conexión de cada negocio, cifrada, y los vínculos con sus servicios.
- flujo.py: lo común a cualquier agenda externa: mirar (con caché), apartar, confirmar, soltar y conciliar.
- panel.py: lo que carga Aparecé con X-Clave.
"""
