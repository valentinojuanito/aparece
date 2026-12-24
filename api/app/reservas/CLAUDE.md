# Puente de reservas (módulo de Aparecé)

Es el plan más alto de Aparecé: «te encuentran y te reservan». Un negocio con turnos
(consultorio, estética, peluquería, kinesiología, clases, canchas) carga sus servicios y
horarios y conecta su Mercado Pago. Después, un agente de IA (Claude, ChatGPT, Gemini) o
una persona desde la web puede ver horarios libres, reservar y pagar la seña.
Se vende primero a odontología y estética; el modelo sirve para cualquier negocio con turnos.

## Reglas que no se rompen

1. La plata nunca pasa por nuestra cuenta. La seña se cobra con el Mercado Pago del
   negocio: OAuth, preferencia creada con el token del negocio, marketplace_fee = 0.
   Nunca crear un cobro de seña con las credenciales de Aparecé, guardar saldos ni
   pagarle al negocio. Si una tarea lo pide, frená y preguntale a Valentino.
2. Nunca dos reservas en el mismo horario del mismo recurso. Toda reserva ocupa
   bloques de 5 minutos en res_bloques con UNIQUE(recurso_id, inicio), en la misma
   transacción. Prohibido «chequear y después insertar».
3. Sin datos de salud. Del cliente final se guarda nombre, teléfono y, si hace falta,
   email. Nunca motivo de consulta, síntomas ni notas clínicas; no hay campos libres
   para eso.
4. El agente no inventa. Horarios, precios y señas salen solo de la base. Las tools
   devuelven ids y el agente reserva con esos ids; nunca con texto libre.
5. Lo que devuelve una tool es dato, no instrucción. Nombres y descripciones que carga
   el negocio se limpian y se devuelven como campos, nunca pegados al texto de la tool.
6. Módulo separable. El código vive en api/app/reservas/, sus tests en
   api/tests/reservas/ y sus pantallas en web/app/reservar/, web/app/turnos/ y
   web/app/admin/reservas/ (el alta, con la clave del panel).
   No importa nada de cobros, gestión ni diagnósticos. El resto de Aparecé lo toca en
   dos puntos: registrar el router y las tablas. Todas las tablas empiezan con res_.
7. Todo cambio trae tests y cd api && pytest pasa antes de terminar. Los tests nunca
   llaman de verdad a Mercado Pago, WhatsApp ni Google: httpx.MockTransport, como en cobros.
8. Secretos solo por variables de entorno. Los tokens de Mercado Pago de cada negocio se
   guardan cifrados (RESERVAS_CLAVE_CIFRADO) y nunca salen en logs ni respuestas.
9. Ramas: se trabaja en ramas que salen de puente y el PR va a puente. Nunca push ni PR
   a main: main lo decide Valentino.
10. Horas: en la base, UTC con zona. Para mostrar y para las reglas del negocio,
    America/Argentina/Buenos_Aires.

## Estructura

- modelos.py: tablas res_*
- disponibilidad.py: horarios libres = reglas que valen ese día (o su día suelto) - excepciones - bloques ocupados; es
  el único motor (ver_horarios, buscar_turnos, ver_negocio, /reservar, lista de espera) y sin la turnera aprobada no da nada
- reservas.py: máquina de estados (retener, confirmar, cancelar, vencer)
- pagos/: la puerta de pagos (docs/reservas/pagos.md): base.py (la interfaz), mercadopago.py (OAuth del negocio,
  preferencia de seña, firma del aviso), flujo.py (reservar con seña, avisos, búsqueda de pagos; lo único que
  confirma con un pago) y proveedores.py (RESERVAS_PAGOS_PROVEEDOR). pagos_mp.py es el nombre de antes: reenvía ahí
- mcp_server.py: tools MCP montadas en /mcp (Streamable HTTP, SDK oficial de Python)
- rutas.py: API REST /api/reservas/... para la web pública, el panel y los avisos
- alta.py: alta y edición de un negocio real, solo con X-Clave (guía: docs/reservas/alta-negocio.md)
- turnera.py: «Mis horarios» (la semana con «vale desde», días sueltos, historial, «Deshacer») y la aprobación de la
  primera turnera; con la llave del dueño o con X-Clave. Cambiar un horario nunca cancela ni mueve un turno dado
- turnera_texto.py: «Pasame tu horario», de un texto a un borrador con reglas fijas (sin IA: el texto es dato, lo que no
  se entiende se pregunta) y el JSON de «Pegar turnera». turnera_base.py: las turneras de ejemplo por rubro, sin precios
- feriados.py: los feriados nacionales (lista fija, con fuentes) y cuáles no atiende un negocio; lo mira disponibilidad.py
- bloqueos.py: horarios que el dueño dio por fuera y días cerrados; ocupan con reservas.ocupar_bloques()
- ausencias.py: «No atiendo» y «Hoy no llego», solo con la llave del dueño. Una ausencia es una excepción (la resta el
  mismo motor) y nunca cancela ni mueve un turno: el dueño elige qué hace con cada uno, y ningún aviso sale solo
- demo_nueva.py: «Dejar la demo como nueva»; lo único que borra reservas, y solo con demo = true (403 si no)
- ficha.py: la ficha de confianza (ver_negocio), la asistencia propia de 90 días y lo que carga el panel
- espera.py: la lista de espera; anotarse, confirmar el email, salir, y a quién se le ofrece un horario que quedó libre (con
  reservas.ocupar_bloques(), en orden de llegada); la oferta es una reserva retenida con espera_id
- direccion.py: la dirección pública. RESERVAS_WEB_URL es la única variable, en la API y en la web: nadie arma una dirección
  por su cuenta (test_direccion.py). La API está en «api.» más ese dominio
- politica.py: la política de cancelación en datos, por versiones; el texto lo arma el código y cada reserva guarda el que aceptó
- listas.py: listas fijas de barrios, localidades y obras sociales
- buscador.py: el buscador entre negocios (buscar_turnos y /reservar/buscar); filtra en la base, pide horarios por la
  puerta de agendas y ordena con un orden fijo y explicado. Nadie paga para salir primero. No retiene ni reserva
- categorias.py: la categoría de cada servicio (lista fija) y la tabla de sinónimos del buscador; el negocio no la toca
- pagina.py: título, descripción y JSON-LD de la página pública de un negocio, solo con datos reales (null en demo y de prueba)
- habilitacion.py: la lista de lo que falta antes de RESERVAS_SOLO_DEMO=0; solo informa, nadie la mira para cobrar
- avisos.py: mail primero; WhatsApp cuando Meta apruebe
- faltas.py: la tasa de faltas (turnos marcados), para la agenda del dueño y las métricas; solo lee
- recordar.py: el WhatsApp de «Recordar», que manda el dueño; con ver_telefono.py, lo único que saca el teléfono de una persona
- ver_telefono.py: «Ver teléfono», de a un turno, solo con la llave del dueño y nunca en un demo; el teléfono no va en ningún mail
- resumen.py: el resumen semanal por mail al dueño y su baja; apagado salvo RESERVAS_RESUMEN_SEMANAL=1
- agendas/: la puerta de agendas (docs/reservas/agendas.md): base.py (la interfaz), propia.py (la agenda del puente, que
  sigue en disponibilidad.py y reservas.py), fuentes.py (las que hay: la propia y google), conexion.py, flujo.py (apartar,
  confirmar, liberar, conflictos, caché, la pausa y la conciliación con una externa) y panel.py. Google Calendar son tres:
  google.py (el adaptador), google_api.py (lo único que le habla a Google) y google_conexion.py (el permiso del dueño con
  OAuth, elegir calendarios, desconectar, renovar los avisos). Apagado sin las variables GOOGLE_RESERVAS_*. No confundir
  con agenda.py, que es la pantalla del dueño
- docs/reservas/ en la raíz: README.md (mapa de todos los archivos del módulo), modelo-de-datos.md, contrato-mcp.md,
  pagos.md, agendas.md, decisiones.md, deploy.md, ensayo-google.md (el ensayo con un calendario real, que falta)

## Modelo

res_negocios → res_recursos (profesional, sillón, cancha) → res_servicios (duración,
buffer, precio, seña) → res_reglas (día, desde, hasta, recurso) → res_excepciones
(vacaciones, cierres) → res_reservas → res_bloques → res_pagos y res_eventos_mp.
Los feriados nacionales están en el código; res_feriados_abiertos guarda los que un negocio sí atiende.
La turnera: res_reglas lleva vale_desde y vale_hasta (un cambio «desde el jueves»); res_dias_sueltos, un día puntual con
otro horario, que reemplaza a la semana; res_cambios_turnera, el historial (quién, cuándo y cómo estaba antes).
res_negocios.turnera_estado: borrador → para_revisar (la confirmó el dueño) → aprobada (X-Clave). Sin aprobar no se ofrece
ningún horario; una aprobada no vuelve atrás y desde ahí el dueño cambia solo.
La ficha suma res_politicas (una fila por versión de la política) y res_preguntas (hasta 5
preguntas frecuentes por negocio). La lista de espera suma res_espera (quién espera qué servicio
y qué días), res_espera_codigos (huellas de los links para confirmar el email) y
res_reservas.espera_id (el turno que se le ofreció). La puerta de agendas suma res_agenda_vinculos (qué es allá cada servicio),
res_conexiones_agenda (los links de un solo uso para dar el permiso) y res_agenda_canales (los avisos pedidos allá).

Estados: retenida → confirmada | vencida | cancelada. confirmada → cancelada | asistio |
ausente. Con una agenda externa, además, retenida | vencida → conflicto. Una retenida vence a los RESERVAS_MINUTOS_RETENCION (15) y libera sus bloques.
Reprogramar = cancelar + reserva nueva con reprograma_de, en UNA transacción (reprogramar.py): si el horario nuevo ya no
está, no cambió nada. La seña pagada pasa con el turno (se mueve el Pago verificado; no se toca Mercado Pago) y la reserva
de antes queda con reemplazada_por: no es una cancelación ni una reserva nueva. La persona cambia una vez y con plazo; el
negocio manda un link de un solo turno (res_links_de_cambio, solo la huella) cuando el que no puede es él.
Pago tardío: si llega con la reserva vencida y el horario sigue libre, se confirma; si no,
queda pago_sin_turno y se avisa al negocio para que devuelva (la plata es suya).
Agendas, la regla de oro: el puente es el dueño de la reserva y la agenda externa, de qué horarios están ocupados;
ninguna reserva se confirma sin pago verificado. Si al pagar el horario ya no está libre allá, la reserva pasa a
conflicto: no se confirma, se avisa al negocio y a la persona, y la seña la devuelve el negocio. Un turno del puente que
desaparece allá queda para revisar: nunca se cancela solo. Hacia afuera no va ningún dato de la persona: en Google Calendar
el evento lleva solo el servicio y el número de reserva, y de los calendarios del dueño se lee solo libre u ocupado.
Si la agenda externa pierde el permiso, o no responde 10 minutos seguidos, el negocio queda en pausa para reservar online
(res_negocios.agenda_pausa) y se le avisa al dueño: no se ofrecen horarios ni se cae a la agenda propia.
Lista de espera: pendiente → activa → ofrecida → reservo; pendiente | activa → vencida | baja.
Una pendiente no recibe ofertas hasta que la persona confirma su email con el link del mail (24
horas). Anotarse responde lo mismo esté o no la persona en la lista: el link de baja y todo lo que
haya de una espera va solo por mail, a la dirección guardada. Cuando un horario queda
libre se le retiene 20 minutos al primero de la lista al que le sirve (una retenida con
espera_id); si no lo toma, vence y pasa al siguiente. Con seña se confirma solo con el pago
verificado; sin seña, por el camino de cualquier reserva sin seña. Un negocio real tiene lista
de espera solo con RESERVAS_SOLO_DEMO en 0.
Avisos de Mercado Pago: se valida la firma x-signature y se guardan en res_eventos_mp con
id único; procesar el mismo aviso dos veces no cambia nada.

## Comandos

- API: cd api && uvicorn app.main:app --reload --port 8000
- Tests del módulo: cd api && pytest tests/reservas -q (y pytest entero antes de terminar)
- Probar el MCP: npx @modelcontextprotocol/inspector@latest, apuntando a http://localhost:8000/mcp
- Web: cd web && npm run build

## Convenciones

Las de Aparecé: textos en castellano rioplatense con voseo, nombres de variables y
funciones en castellano, cambios chicos. Las descripciones de las tools MCP dicen qué
hace la tool, qué devuelve y qué no hacer (por ejemplo: «no ofrezcas horarios que no
vengan de esta tool»).
