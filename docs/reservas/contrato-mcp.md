# Contrato MCP del puente de reservas

El servidor MCP vive en `/mcp` de la API (por ejemplo `http://localhost:8000/mcp`, sin barra al final: `/mcp/` responde con una redirección). Transporte: Streamable HTTP, solo POST, sin estado y con respuestas JSON (sin SSE). Código: `api/app/reservas/mcp_server.py`.

Para probarlo a mano, con la API andando en el puerto 8000:

```bash
npx @modelcontextprotocol/inspector --transport http --server-url http://localhost:8000/mcp
```

La primera vez pregunta «Ok to proceed? (y)»: Enter. Se abre el navegador con el servidor `localhost:8000` ya cargado: se prende su interruptor (queda «Connected»), y en la pestaña «Tools» aparece «Ver horarios libres». Probado con el inspector 2.19.0, que pide Node 22 (22.23.4 o más nuevo) o Node 24 (24.22.1 o más nuevo).

## Reglas para todas las tools

- Devuelven ids; el agente reserva con esos ids, nunca con texto libre.
- Los horarios, los precios y las señas salen solo de la base.
- Los nombres de negocios, servicios y profesionales son datos que cargó el negocio: van limpios y siempre como campos.
- Cada descripción dice qué hace la tool, qué devuelve y qué no hacer.

## ver_horarios

Muestra los horarios libres para reservar un servicio. No reserva nada.

| Argumento | Obligatorio | Qué es |
| --- | --- | --- |
| `negocio_id` | sí | Id del negocio. |
| `servicio_id` | sí | Id del servicio de ese negocio. |
| `desde` | no | Primer día, `AAAA-MM-DD` (día de Argentina). Si falta, hoy. |
| `hasta` | no | Último día, incluido. Si falta, 6 días después de `desde`. |

Devuelve:

```json
{
  "negocio": {"id": "consultorio-demo", "nombre": "Consultorio Demo", "demo": true},
  "servicio": {"id": "demo-consulta", "nombre": "Consulta", "duracion_minutos": 30, "precio": null, "sena": 5000},
  "zona_horaria": "America/Argentina/Buenos_Aires",
  "hoy": "2026-12-15",
  "desde": "2026-12-16",
  "hasta": "2026-12-16",
  "reservable_hasta": "2027-01-14",
  "hay_mas": false,
  "avisos": ["Negocio de demostración: los datos y los horarios son inventados, para probar."],
  "horarios": [
    {
      "horario_id": "h1_WyJkZW1vLWNvbnN1bHRhIiwiZGVtby1kcmEtYW5hIiwyOTk1NzA0MF31lUKZ",
      "inicio": "2026-12-16T09:00:00-03:00",
      "fin": "2026-12-16T09:30:00-03:00",
      "dia_semana": "miércoles",
      "recurso": {"id": "demo-dra-ana", "nombre": "Dra. Ana Demo"}
    }
  ]
}
```

- `horarios` es la lista de `{horario_id, inicio, fin, recurso}` (más `dia_semana`), ordenada por inicio. Son los únicos horarios que el agente puede ofrecer.
- `horario_id` se pasa tal cual para reservar (la tool de reservar llega después).
- `precio` y `sena` están en pesos. `precio: null` = el negocio no lo publica. `sena: 0` = se reserva sin seña.
- `hasta` es el último día que cubre la respuesta. Si `hay_mas` es `true`, la respuesta se cortó (tope de 120 horarios, en días enteros) y un aviso dice desde qué día seguir.
- `avisos` son aclaraciones del sistema: negocio de demostración, rango que ya pasó, rango más allá de `reservable_hasta`, respuesta cortada.

Errores (llegan con `isError: true` y este texto, tal cual, para el agente):

- «No existe ese negocio.»
- «Ese negocio no tiene ese servicio.»
- ««desde» tiene que ser una fecha AAAA-MM-DD, por ejemplo 2026-12-16.» (igual para «hasta»)
- ««hasta» no puede ser anterior a «desde».»

Las fechas van solo como `AAAA-MM-DD`: `16/12/2026`, `20261216` o una fecha con hora dan error.

Si falta un argumento obligatorio o viene con otro tipo (un número en `negocio_id`, por ejemplo), el pedido no llega a la tool: el error lo arma el SDK y también llega con `isError: true`, pero en inglés y empezando con «Error executing tool ver_horarios: ».

## Lo mismo por REST

`GET /api/reservas/negocios/{negocio_id}/horarios?servicio_id=…&desde=AAAA-MM-DD&hasta=AAAA-MM-DD` devuelve el mismo JSON. Errores: 404 si no existe el negocio o el servicio, 422 si una fecha está mal.
