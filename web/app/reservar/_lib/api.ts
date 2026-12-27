import { destinoDeLosLinks } from "./direccion";

// Cliente de la API de reservas para /reservar y /turnos. Vive dentro del módulo (regla 6): no usa web/lib/api.ts.
// La URL es la del servicio aparece-reservas-api, fija al compilar con NEXT_PUBLIC_RESERVAS_API_URL.
export const API_RESERVAS = (
  process.env.NEXT_PUBLIC_RESERVAS_API_URL ??
  process.env.NEXT_PUBLIC_API_URL ??
  "http://localhost:8000"
).replace(/\/+$/, "");

/** El 429 de demasiadas claves equivocadas (api/app/intentos.py), y no el de muchos pedidos seguidos: esperar unos
 * segundos no sirve, y la clave que se mandó quedó sin comprobar. */
export const claveFrenada = (r: Response) => r.status === 429 && r.headers.has("X-Intentos-Agotados");

// --- Tipos: espejo de lo que devuelve la API (api/app/reservas) ---

export type FichaDelNegocio = {
  id: string;
  nombre: string;
  demo: boolean;
  rubro: string;
  zona: string;
  direccion: string | null;
  telefono: string | null;
};

export type ServicioOfrecido = {
  servicio_id: string;
  nombre: string;
  descripcion: string | null;
  duracion_minutos: number;
  precio: number | null;
  sena: number;
  pide_sena: boolean;
  se_puede_reservar: boolean;
};

// La política de cancelación del negocio: tres datos, y las frases que arma la API con ellos (no las escribe el negocio).
// «texto» es lo que se muestra antes de reservar y de pagar, tal cual, y lo que queda guardado en la reserva.
export type PoliticaPublica = {
  version: number;
  // false si el negocio todavía no cargó ninguna: el texto lo dice.
  cargada: boolean;
  desde: string | null;
  horas_aviso: number | null;
  sena_descuenta: boolean | null;
  tolerancia_minutos: number | null;
  frases: string[];
  texto: string;
};

// La que la persona tuvo delante al reservar: no cambia aunque el negocio cambie la suya.
export type PoliticaAceptada = { version: number; texto: string };

export type ServiciosDelNegocio = {
  negocio: FichaDelNegocio;
  toma_senas: boolean;
  // true en un demo cuya seña es simulada: no se paga nada ni hay link de pago (la página no promete Mercado Pago).
  sena_simulada: boolean;
  servicios: ServicioOfrecido[];
  // Si a quien deja su email le llega la confirmación con el link: si es false, la página no lo promete.
  avisa_por_mail: boolean;
  // Si el negocio anota gente en su lista de espera cuando no hay horarios. La web y la API se publican por separado:
  // una API de antes no lo manda, y entonces no se ofrece.
  lista_de_espera?: boolean;
  politica: PoliticaPublica;
  avisos: string[];
};

// --- La página del negocio (GET /negocios/{id}/pagina): su ficha pública, y lo que va en el <head> ---

export type PreguntaFrecuente = { pregunta: string; respuesta: string };

export type FichaPublica = {
  negocio: FichaDelNegocio;
  localidad: string | null;
  barrio: string | null;
  matricula_verificada: boolean;
  matricula: string | null;
  politica: PoliticaPublica;
  asistencia: { porcentaje: number | null; turnos_marcados: number | null; dias: number; texto: string };
  en_la_red_desde: string;
  antiguedad: string;
  toma_senas: boolean;
  sena_simulada: boolean;
  avisa_por_mail: boolean;
  coberturas: string[];
  horario_de_atencion: { dia: number; dia_semana: string; desde: string; hasta: string }[];
  servicios: {
    servicio_id: string;
    nombre: string;
    duracion_minutos: number;
    precio: number | null;
    sena: number;
    se_puede_reservar: boolean;
    primer_horario_hoy: HorarioLibre | null;
    primer_horario_manana: HorarioLibre | null;
  }[];
  zona_horaria: string;
  hoy: string;
  // Lo único que escribe el negocio: se muestra como texto, nunca como HTML.
  texto_del_negocio: { nota: string; preguntas_frecuentes: PreguntaFrecuente[] };
  avisos: string[];
};

export type PaginaDelNegocio = {
  ficha: FichaPublica;
  titulo: string;
  descripcion: string;
  // false en un negocio de demostración o de prueba: la página lleva noindex y no tiene datos estructurados.
  indexable: boolean;
  json_ld: Record<string, unknown> | null;
};

export type Recurso = { id: string; nombre: string };

export type HorarioLibre = {
  horario_id: string;
  inicio: string;
  fin: string;
  dia_semana: string;
  recurso: Recurso;
};

export type HorariosLibres = {
  negocio: { id: string; nombre: string; demo: boolean };
  servicio: { id: string; nombre: string; duracion_minutos: number; precio: number | null; sena: number };
  zona_horaria: string;
  hoy: string;
  desde: string;
  hasta: string;
  reservable_hasta: string;
  hay_mas: boolean;
  avisos: string[];
  horarios: HorarioLibre[];
};

// --- El buscador entre negocios (/reservar/buscar): lo que devuelve POST /api/reservas/buscar ---

// Una opción: un servicio de un negocio, con sus primeros horarios libres. Todo sale de la agenda y de la base.
export type OpcionDeTurno = {
  negocio_id: string;
  nombre: string;
  demo: boolean;
  localidad: string | null;
  barrio: string | null;
  // Solo si se buscó con una ubicación. En kilómetros, en línea recta.
  distancia_km: number | null;
  servicio: { id: string; nombre: string; categoria: string; duracion_minutos: number };
  precio: number | null;
  sena: number;
  pide_sena: boolean;
  toma_senas: boolean;
  // false: pide seña y el negocio todavía no las toma por acá. Viene sin horarios.
  se_puede_reservar: boolean;
  sena_simulada: boolean;
  avisa_por_mail: boolean;
  horarios: HorarioLibre[];
  hay_mas_horarios: boolean;
  politica: string;
  politica_version: number;
  matricula_verificada: boolean;
  asistencia: string;
  asistencia_porcentaje: number | null;
  lista_de_espera: boolean;
  cumple_todo: boolean;
  // Por qué va en ese lugar: el orden es fijo y nadie paga para salir primero.
  por_que: string;
};

// Sin resultados: qué filtro cambiar para encontrar algo. «probar_con» son los filtros a cambiar (null = sacarlo).
export type Sugerencia = { filtro: string; texto: string; probar_con: Record<string, string | number | null> };

export type ConListaDeEspera = {
  negocio_id: string;
  nombre: string;
  servicio_id: string;
  servicio: string;
  barrio: string | null;
  precio: number | null;
  sena: number;
  pide_sena: boolean;
  sena_simulada: boolean;
  demo: boolean;
};

export type TurnosEncontrados = {
  zona_horaria: string;
  hoy: string;
  desde: string;
  hasta: string;
  entendido: {
    categoria: string | null;
    servicio: string | null;
    palabras: string[];
    localidad: string | null;
    barrio: string | null;
    franja: string | null;
    // «19:00»: si el pedido dijo una hora que no coincide justo con una franja. Faltan en una API de antes.
    hora_desde?: string | null;
    hora_hasta?: string | null;
    // «A partir del lunes a las 18»: esa hora vale solo para el primer día, y esta otra para el último.
    primer_dia_desde?: string | null;
    ultimo_dia_hasta?: string | null;
    // Días salteados que nombró el pedido («el lunes o el jueves»): se buscó solo en esos.
    dias?: string[] | null;
    // El pedido dice que algún día u hora no le sirve y no se entendió cuál: se buscó sin filtrar por eso.
    sin_filtrar?: boolean;
    // La hora que se escribió es de un día que no es el de los campos: no se usó.
    hora_sin_usar?: boolean;
    // Se pidieron más de 14 días: se buscó solo hasta «hasta».
    se_corto?: boolean;
    demo: boolean;
  };
  opciones: OpcionDeTurno[];
  // Se parecen por el nombre, pero pueden ser otro servicio: van aparte y rotulados. Falta en una API de antes.
  parecidos?: OpcionDeTurno[];
  sin_resultados: boolean;
  sugerencias: Sugerencia[];
  lista_de_espera: ConListaDeEspera[];
  // Negocios cuya agenda no contestó: no se ofrece nada de ellos, y no quiere decir que no tengan horarios.
  omitidos: { negocio_id: string; nombre: string }[];
  negocios_mirados: number;
  negocios_omitidos: number;
  hay_mas: boolean;
  orden: string;
  avisos: string[];
};

// Los filtros de la búsqueda. Van en el cuerpo de un POST: lo que escribe la persona y su ubicación no quedan en la
// dirección ni en el registro de accesos.
export type FiltrosDeBusqueda = {
  que?: string;
  categoria?: string;
  barrio?: string;
  lat?: number;
  lng?: number;
  radio_km?: number;
  desde?: string;
  hasta?: string;
  franja?: string;
  precio_maximo?: number;
  limite?: number;
};

type OpcionDeLista = { id: string; nombre: string };

// Las listas fijas de la API para armar los desplegables: no se copian en la web.
export type FiltrosDelBuscador = {
  categorias: OpcionDeLista[];
  localidades: (OpcionDeLista & { barrios: OpcionDeLista[] })[];
  franjas: OpcionDeLista[];
  radio_por_defecto_km: number;
  radio_maximo_km: number;
  dias_maximos: number;
  limite_maximo: number;
};

export type ReservaPublica = {
  reserva_id: string;
  // conflicto: se pagó la seña, pero en la agenda del negocio el horario ya lo tenía otra persona. No hay turno.
  estado: "retenida" | "confirmada" | "vencida" | "cancelada" | "asistio" | "ausente" | "conflicto";
  ya_existia: boolean;
  negocio: { id: string; nombre: string; direccion: string | null; zona: string; telefono: string | null; demo: boolean };
  servicio: { id: string; nombre: string; duracion_minutos: number; precio: number | null; sena: number };
  recurso: Recurso;
  inicio: string;
  fin: string;
  dia_semana: string;
  // null si se abrió con el código del link que manda el negocio para mover un turno.
  cliente: { nombre: string; telefono: string; email: string | null } | null;
  vence: string | null;
  falta_pagar_sena: boolean;
  link_pago: string | null;
  pago_hasta: string | null;
  sena_pagada: boolean;
  pago_sin_turno: boolean;
  // El negocio dejó de tomar señas mientras la reserva esperaba el pago: ya no se confirma, no hay que pagar.
  sin_cobro: boolean;
  recibe_codigo: boolean;
  proximo_paso: string;
  // null en las reservas de antes de que se guardara.
  politica: PoliticaAceptada | null;
  // true si es un turno que se le ofreció a alguien de la lista de espera y todavía no lo tomó.
  oferta?: boolean;
  // Si la oferta (sin seña) ya se tomó: el número de la reserva que quedó hecha.
  oferta_tomada_en?: string | null;
  // Reprogramar. La web y la API se publican por separado: una API de antes no los manda, y entonces no se ofrece.
  // Si este turno es otro que se pasó de horario: el número de la reserva de antes.
  reemplaza_a?: string | null;
  // Si esta reserva se pasó a otro horario: el número de la nueva (se ve con el mismo código). No es una cancelación.
  reemplazada_por?: string | null;
  // Hasta cuándo la persona puede cambiar el horario por su cuenta (hora de Argentina). null: no puede.
  cambio_hasta?: string | null;
  avisos: string[];
};

// La lista de espera (POST /negocios/{id}/espera): no es una reserva, y falta confirmar el email. La respuesta es la misma
// si la persona ya estaba: el link para salir y todo lo demás le llega solo por mail.
export type EsperaPublica = {
  estado: "pendiente";
  negocio: { id: string; nombre: string; demo: boolean };
  servicio: { id: string; nombre: string; duracion_minutos: number; precio: number | null; sena: number };
  desde: string;
  hasta: string;
  minutos_para_tomarlo: number;
  horas_para_confirmar: number;
  email: string;
  telefono: string | null;
  // false en el negocio de demostración: no se le promete el mail.
  avisa: boolean;
  proximo_paso: string;
  avisos: string[];
};

// El link del mail de confirmación (POST /espera/{id}/confirmacion). en_la_lista: false si ese lugar ya no está.
export type EsperaConfirmada = {
  en_la_lista: boolean;
  negocio: { id: string; nombre: string; demo: boolean };
  servicio: string;
  desde: string;
  hasta: string;
  minutos_para_tomarlo: number;
};

export type ReservaDeLaWeb = ReservaPublica & { codigo_vale: boolean | null };

// --- Reprogramar con el link que manda el negocio (/turnos/cambiar): api/app/reservas/reprogramar.py ---

// Lo que ve la persona al abrir ese link: su turno y nada más.
export type TurnoParaCambiar = {
  negocio_id: string;
  negocio: string;
  demo: boolean;
  reserva_id: string;
  servicio_id: string;
  servicio: string;
  profesional: string;
  inicio: string;
  dia_semana: string;
  sena: number;
  sena_pagada: boolean;
  // A cuántos días de hoy, como mucho, puede quedar el turno nuevo.
  dias_adelante: number;
};

// El turno nuevo. codigo_vale: si el código que armó la página quedó registrado para verlo y cancelarlo.
// Con el link del negocio la respuesta no trae ningún dato de la persona (cliente: null).
export type TurnoPorElLink = Omit<ReservaPublica, "cliente"> & { cliente: null };
export type TurnoCambiado = TurnoPorElLink & { codigo_vale: boolean };

// --- Pedidos ---

export class ErrorApi extends Error {
  constructor(
    public estado: number,
    mensaje: string,
  ) {
    super(mensaje);
  }
}

// Sin conexión, o una respuesta que el navegador no deja leer (un 502 de Render mientras despierta llega sin CORS).
// No se sabe si el pedido llegó: quien reserva tiene que reintentar con el mismo código.
export class SinRespuesta extends Error {}

// Mientras el navegador pasa de la dirección vieja a la nueva (_lib/mudanza.tsx), esta página no pide nada: la misma
// visita se contaría dos veces y se abriría la agenda en las dos.
export const nadaSiSeMuda = (): Promise<void> =>
  "aparece_mudanza" in window ? new Promise<void>(() => undefined) : Promise.resolve();

async function pedir<T>(ruta: string, cuerpo?: unknown): Promise<T> {
  await nadaSiSeMuda();
  let r: Response;
  try {
    r = await fetch(`${API_RESERVAS}/api/reservas${ruta}`, {
      // GET sin content-type: no hace falta preflight. Nunca va la clave del panel.
      method: cuerpo === undefined ? "GET" : "POST",
      headers: cuerpo === undefined ? undefined : { "Content-Type": "application/json" },
      body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
      cache: "no-store",
      credentials: "omit",
      referrerPolicy: "no-referrer",
    });
  } catch {
    throw new SinRespuesta("Sin respuesta de la API");
  }
  if (!r.ok) {
    let mensaje = "No pudimos completar el pedido. Probá de nuevo en un minuto.";
    try {
      const datos = await r.json();
      if (typeof datos?.detail === "string") mensaje = datos.detail;
    } catch {
      // sin cuerpo legible: queda el mensaje general
    }
    throw new ErrorApi(r.status, mensaje);
  }
  return (await r.json()) as T;
}

const enc = encodeURIComponent;

export const apiReservas = {
  // Con via (solo la página para reservar), la API cuenta una visita: solo el número, por día y via. Sin via, no cuenta.
  servicios: (negocio: string, via?: Via) =>
    pedir<ServiciosDelNegocio>(`/negocios/${enc(negocio)}/servicios${via ? `?via=${enc(via)}` : ""}`),
  // La presentación del negocio. «url» es la dirección pública de su página (va en los datos estructurados): la API la
  // acepta solo si es exactamente la de ese negocio, así que se manda solo cuando es https o de esta máquina.
  pagina: (negocio: string, url?: string) =>
    pedir<PaginaDelNegocio>(`/negocios/${enc(negocio)}/pagina${url ? `?url=${enc(url)}` : ""}`),
  horarios: (negocio: string, servicio: string, desde?: string, hasta?: string) =>
    pedir<HorariosLibres>(
      `/negocios/${enc(negocio)}/horarios?servicio_id=${enc(servicio)}${desde ? `&desde=${enc(desde)}` : ""}` +
        (hasta ? `&hasta=${enc(hasta)}` : ""),
    ),
  reservar: (pedido: {
    horario_id: string;
    nombre: string;
    telefono: string;
    email: string | null;
    codigo: string;
    via: Via;
    // La versión de la política que la página le mostró: si el negocio la cambió mientras tanto, la API no reserva (409).
    politica_version: number;
  }) =>
    pedir<ReservaDeLaWeb>("/reservas", pedido),
  // POST para que el código y el teléfono no viajen en la dirección.
  ver: (reserva: string, dato: { codigo: string } | { telefono: string }) =>
    pedir<ReservaPublica>(`/reservas/${enc(reserva)}/consulta`, dato),
  cancelar: (reserva: string, codigo: string) =>
    pedir<ReservaPublica>(`/reservas/${enc(reserva)}/cancelacion`, { codigo }),
  // Pasar el turno a otro horario del mismo servicio, con el mismo código de ver y cancelar. Devuelve la reserva nueva
  // (otro número; el mismo código la abre). Si el horario ya no está (409), el turno queda como estaba.
  cambiar: (reserva: string, codigo: string, horario_id: string) =>
    pedir<ReservaPublica>(`/reservas/${enc(reserva)}/cambio`, { codigo, horario_id }),
  // El mail de los lunes al dueño: dejar de recibirlo, o volver. La llave es la del link del mail y solo sirve para eso.
  resumenPorMail: (negocio: string, llave: string, recibir: boolean) =>
    pedir<{ recibir: boolean }>(`/negocios/${enc(negocio)}/resumen`, { llave, recibir }),
  // La lista de espera: anotarse cuando no hay horarios (el email es obligatorio: es el único aviso), confirmar el email
  // con el código del link del mail, salir con la llave del link y tomar el turno que se ofreció, con el número y el código del link del mail.
  anotarEspera: (
    negocio: string,
    pedido: { servicio_id: string; desde: string; hasta: string; nombre: string; email: string; telefono?: string },
  ) => pedir<EsperaPublica>(`/negocios/${enc(negocio)}/espera`, pedido),
  confirmarEspera: (espera: string, codigo: string) =>
    pedir<EsperaConfirmada>(`/espera/${enc(espera)}/confirmacion`, { codigo }),
  salirDeLaEspera: (espera: string, llave: string) =>
    pedir<{ en_la_lista: boolean }>(`/espera/${enc(espera)}/baja`, { llave }),
  // El buscador entre negocios. No retiene ni reserva nada: para reservar se va a /reservar del negocio elegido.
  filtrosDelBuscador: () => pedir<FiltrosDelBuscador>("/buscar/filtros"),
  buscar: (filtros: FiltrosDeBusqueda, via: Via) => pedir<TurnosEncontrados>("/buscar", { ...filtros, via }),
  tomarOferta: (reserva: string, codigo: string, telefono?: string) =>
    pedir<ReservaPublica>(`/reservas/${enc(reserva)}/oferta`, telefono ? { codigo, telefono } : { codigo }),
};

// Un pedido que tarda: el plan gratis de Render tarda cerca de un minuto en despertar. A los 3 segundos se avisa.
export async function conDemora<T>(pedido: Promise<T>, avisar: (lento: boolean) => void, ms = 3000): Promise<T> {
  const t = setTimeout(() => avisar(true), ms);
  try {
    return await pedido;
  } finally {
    clearTimeout(t);
    avisar(false);
  }
}

// --- De qué link llegó la persona (via) ---
// La misma lista fija que la API (api/app/reservas/metricas.py, VIAS). Sale del parámetro «via» de la dirección de
// /reservar: lo que no es de la lista cuenta como «otro» y, sin parámetro, «link». Es una pista para contar: no cambia
// nada de la reserva. No se usa «r», que en /turnos/ es el número de reserva.

export const VIAS = ["qr", "instagram", "google", "whatsapp_link", "link", "otro"] as const;
export type Via = (typeof VIAS)[number];

export function viaDeLaDireccion(valor: string | null): Via {
  const limpio = (valor ?? "").trim().toLowerCase();
  if (!limpio) return "link";
  return (VIAS as readonly string[]).includes(limpio) ? (limpio as Via) : "otro";
}

// --- Ids y código para ver y cancelar ---

export const FORMA_ID = /^[A-Za-z0-9_-]{1,32}$/;
// Un horario_id, como lo arma la API («h1_…»): del buscador llega en la dirección de /reservar y se compara, tal cual,
// con los que devuelve la lista de horarios. Con otra forma, se ignora.
export const FORMA_HORARIO = /^h1_[A-Za-z0-9_-]{8,160}$/;
export const FORMA_FECHA = /^\d{4}-\d{2}-\d{2}$/;

// El link del buscador a la página del negocio, con el servicio y el horario elegidos: /reservar/?n=…&s=…&h=…&d=…
// Solo ids y la fecha del horario: nada de lo que escribió la persona.
export function linkParaReservar(negocio: string, servicio: string, horario?: HorarioLibre, via?: Via): string {
  const partes = [`n=${enc(negocio)}`, `s=${enc(servicio)}`];
  if (horario) partes.push(`h=${enc(horario.horario_id)}`, `d=${fechaDe(horario.inicio)}`);
  if (via && via !== "link") partes.push(`via=${enc(via)}`);
  return `/reservar/?${partes.join("&")}`;
}
export const FORMA_CODIGO = /^[A-Za-z0-9_-]{32}$/;

// El mismo formato que accesos.nuevo() de la API: 24 bytes al azar en base64 para URL (32 caracteres).
// Un código al azar casi nunca tiene menos de 12 caracteres distintos; la API rechaza los que sí, así que se sortea otro.
export function codigoNuevo(): string {
  for (;;) {
    const bytes = crypto.getRandomValues(new Uint8Array(24));
    let binario = "";
    bytes.forEach((b) => (binario += String.fromCharCode(b)));
    const codigo = btoa(binario).replace(/\+/g, "-").replace(/\//g, "_");
    if (new Set(codigo).size >= 12) return codigo;
  }
}

// El link para ver y cancelar: el código va en el fragmento (#), que no llega a ningún servidor ni sale en el Referer.
export function linkDelTurno(reserva: string, codigo: string): string {
  return `${destinoDeLosLinks(window.location.origin).base}/turnos/#r=${reserva}&c=${codigo}`;
}

// Lee «#r=…&c=…» (el link del mail o el de esta página). Nada más: ni la dirección ni lo que agrega Mercado Pago.
export function leerFragmento(fragmento: string): { reserva: string; codigo: string } | null {
  const m = /^#r=([A-Za-z0-9_-]{1,32})&c=([A-Za-z0-9_-]{32})$/.exec(fragmento);
  return m ? { reserva: m[1], codigo: m[2] } : null;
}

// Lee «#o=…&c=…»: el link del mail de la lista de espera (/reservar/?n=ID#o=NUMERO&c=CODIGO). Nada más. El código
// pasa a la pestaña y la barra queda en «#o=NUMERO» (así se lee al recargar): no queda en el historial.
export function leerOferta(fragmento: string): { reserva: string; codigo: string; delLink: boolean } | null {
  const m = /^#o=([A-Za-z0-9_-]{1,32})&c=([A-Za-z0-9_-]{32})$/.exec(fragmento);
  if (m) return { reserva: m[1], codigo: m[2], delLink: true };
  const sinCodigo = /^#o=([A-Za-z0-9_-]{1,32})$/.exec(fragmento);
  const guardado = sinCodigo ? codigoDeLaPestana(sinCodigo[1]) : null;
  return sinCodigo && guardado ? { reserva: sinCodigo[1], codigo: guardado, delLink: false } : null;
}

// --- Lo que guarda el navegador ---
// localStorage: el código de las reservas hechas desde este navegador, hasta que termina el turno, y el del pedido en
// curso (para reintentar con el mismo). sessionStorage: el código que llegó por el link del mail, solo en esta pestaña.
// Todo con try/catch: Safari con el almacenamiento bloqueado tira SecurityError.

const CLAVE = "aparece-reservas";
const CLAVE_PESTANA = "aparece-reservas-codigo:";
const CLAVE_NUEVA = "aparece-reservas-nueva:";
const CLAVE_AVISO = "aparece-reservas-aviso:";
const VIDA_PEDIDO_MS = 30 * 60 * 1000;

// conLink: si este navegador vio un link de pago de esta reserva. Sin link (el demo, o un negocio que dejó de cobrar),
// al vencer no hay ningún pago que esperar.
type Guardada = { codigo: string; fin: string; vence: string | null; conLink?: boolean };
type Pedido = { codigo: string; creado: number };
type LoGuardado = { reservas: Record<string, Guardada>; pedidos: Record<string, Pedido> };

// Si el navegador no deja guardar, queda en memoria mientras no se recargue la página (la navegación de /reservar a
// /turnos/ no la recarga).
const memoria: LoGuardado = { reservas: {}, pedidos: {} };
// El teléfono para ver sin código no se guarda nunca: queda en memoria. Si el navegador no deja usar sessionStorage,
// lo de la pestaña también queda en memoria.
const telefonos = new Map<string, string>();
const enLaPestana = new Map<string, string>();

function dePestana(clave: string, sacar = false): string | null {
  let valor: string | null = enLaPestana.get(clave) ?? null;
  try {
    valor = window.sessionStorage.getItem(clave) ?? valor;
    if (sacar) window.sessionStorage.removeItem(clave);
  } catch {
    // sin almacenamiento: queda lo de memoria
  }
  if (sacar) enLaPestana.delete(clave);
  return valor;
}

function aPestana(clave: string, valor: string) {
  enLaPestana.set(clave, valor);
  try {
    window.sessionStorage.setItem(clave, valor);
  } catch {
    // queda en memoria
  }
}

function leer(): LoGuardado {
  try {
    const texto = window.localStorage.getItem(CLAVE);
    const datos = texto ? (JSON.parse(texto) as Partial<LoGuardado>) : {};
    return {
      reservas: { ...memoria.reservas, ...(datos.reservas ?? {}) },
      pedidos: { ...memoria.pedidos, ...(datos.pedidos ?? {}) },
    };
  } catch {
    return { reservas: { ...memoria.reservas }, pedidos: { ...memoria.pedidos } };
  }
}

function escribir(datos: LoGuardado) {
  memoria.reservas = datos.reservas;
  memoria.pedidos = datos.pedidos;
  try {
    window.localStorage.setItem(CLAVE, JSON.stringify(datos));
  } catch {
    // queda en memoria
  }
}

// Borra lo vencido: el código de un turno que ya terminó no sirve, y en un celular compartido no tiene que quedar.
export function limpiarGuardado(ahora = Date.now()) {
  const datos = leer();
  for (const [id, r] of Object.entries(datos.reservas)) {
    if (!(Date.parse(r.fin) > ahora)) delete datos.reservas[id];
  }
  for (const [id, p] of Object.entries(datos.pedidos)) {
    if (!(ahora - p.creado < VIDA_PEDIDO_MS)) delete datos.pedidos[id];
  }
  escribir(datos);
}

// El código del pedido para este horario: el mismo si se reintenta (la API lo resuelve con ya_existia), uno nuevo si no.
export function codigoDelPedido(horario: string): string {
  const datos = leer();
  const previo = datos.pedidos[horario];
  if (previo && Date.now() - previo.creado < VIDA_PEDIDO_MS && FORMA_CODIGO.test(previo.codigo)) return previo.codigo;
  const codigo = codigoNuevo();
  datos.pedidos[horario] = { codigo, creado: Date.now() };
  escribir(datos);
  return codigo;
}

export function olvidarPedido(horario: string) {
  const datos = leer();
  delete datos.pedidos[horario];
  escribir(datos);
}

// Solo usa el número, hasta cuándo vale y si hay un link de pago: sirve también para un turno que llegó sin los
// datos de la persona (por el link del negocio).
export function guardarReserva(r: Pick<ReservaPublica, "reserva_id" | "fin" | "vence" | "link_pago">, codigo: string) {
  const datos = leer();
  const previa = datos.reservas[r.reserva_id];
  const conLink = Boolean(previa?.conLink || r.link_pago);
  datos.reservas[r.reserva_id] = { ...previa, codigo, fin: r.fin, vence: r.vence, conLink };
  escribir(datos);
  aPestana(CLAVE_NUEVA + r.reserva_id, "1");
}

// El turno se pasó a otro horario: es otra reserva, que se abre con el mismo código. Queda en la pestaña y, si este
// navegador tenía guardada la de antes (se reservó acá), también guardada, para verla después de cerrar la pestaña.
export function codigoAlTurnoNuevo(anterior: string, nueva: Pick<ReservaPublica, "reserva_id" | "fin">, codigo: string) {
  aPestana(CLAVE_PESTANA + nueva.reserva_id, codigo);
  const datos = leer();
  if (!datos.reservas[anterior]) return;
  datos.reservas[nueva.reserva_id] = { codigo, fin: nueva.fin, vence: null, conLink: false };
  escribir(datos);
}

export function reservaGuardada(reserva: string): Guardada | null {
  const r = leer().reservas[reserva];
  return r && FORMA_CODIGO.test(r.codigo) && Date.parse(r.fin) > Date.now() ? r : null;
}

export function anotarVence(reserva: string, vence: string) {
  const datos = leer();
  const r = datos.reservas[reserva];
  if (r && r.vence !== vence) {
    r.vence = vence;
    escribir(datos);
  }
}

export function anotarLink(reserva: string) {
  const datos = leer();
  const r = datos.reservas[reserva];
  if (r && !r.conLink) {
    r.conLink = true;
    escribir(datos);
  }
}

// Se tocó «Pagar la seña»: a la vuelta, el link de pago va como acción secundaria, con el aviso de no pagar dos veces.
export function anotarQueFueAPagar(reserva: string) {
  dePestana(CLAVE_NUEVA + reserva, true);
}

export function codigoDeLaPestana(reserva: string): string | null {
  const codigo = dePestana(CLAVE_PESTANA + reserva);
  return codigo && FORMA_CODIGO.test(codigo) ? codigo : null;
}

export function guardarEnLaPestana(reserva: string, codigo: string) {
  aPestana(CLAVE_PESTANA + reserva, codigo);
}

// Recién reservada en esta pestaña, sin haber ido a pagar: el botón de pago es el principal. En sessionStorage (no en
// memoria) por si el paso de /reservar a /turnos/ recarga la página.
export const recienReservada = (reserva: string) => dePestana(CLAVE_NUEVA + reserva) === "1";

export const telefonoEnMemoria = {
  poner: (reserva: string, telefono: string) => telefonos.set(reserva, telefono),
  leer: (reserva: string) => telefonos.get(reserva) ?? null,
};

// Un texto para la pantalla siguiente (por ejemplo, «esta reserva ya estaba hecha desde otro navegador»).
export const avisoDePaso = {
  poner: (reserva: string, texto: string) => aPestana(CLAVE_AVISO + reserva, texto),
  tomar: (reserva: string) => dePestana(CLAVE_AVISO + reserva, true),
};

// --- Avisos ---
// «avisos» lo leen también los agentes, y algunos textos la API los escribe para ellos: nombran campos y dan órdenes
// («No los ofrezcas…», «pedilos de nuevo con desde = …»). Esos no se le muestran a la persona: la página ya lo dice a
// su modo. La API no los marca, así que se reconocen por cómo empiezan; esta lista es el único lugar donde se
// comparan textos, y api/tests/reservas/test_web_pantallas.py controla que siga al día con los de la API.
const AVISOS_PARA_AGENTES = [
  // catalogo.SIN_SENAS (api/app/reservas/catalogo.py): cada servicio que no se puede reservar lo dice en su botón.
  "Este negocio todavía no toma reservas con seña",
  // consultar_horarios (api/app/reservas/disponibilidad.py), cuando hay_mas: acá está el botón «Ver más días».
  "Hay más horarios",
];

export const avisosParaPersonas = (avisos: string[]) =>
  avisos.filter((a) => !AVISOS_PARA_AGENTES.some((comienzo) => a.startsWith(comienzo)));

// La agenda del negocio no contestó (disponibilidad.AVISO_AGENDA_CAIDA): la lista llega vacía, pero eso no quiere decir
// que no haya horarios. El mismo test controla el comienzo.
const AGENDA_CAIDA = "No pudimos consultar la agenda del negocio";

export const agendaCaida = (avisos: string[]) => avisos.find((a) => a.startsWith(AGENDA_CAIDA)) ?? null;

// Al reservar un horario que otra persona tomó recién (reservas._NO_LIBRE): la API le dice a un asistente que pida los
// horarios de nuevo; la página ya tiene el botón, así que lo dice a su modo. El mismo test controla el comienzo.
const HORARIO_OCUPADO = "Ese horario ya no está libre";

export const horarioRecienOcupado = (mensaje: string) => mensaje.startsWith(HORARIO_OCUPADO);

// Lo mismo cuando el horario ya pasó o quedó demasiado cerca (disponibilidad.HorarioPasado, también 409): le pasa a
// quien dejó la página abierta. La API dice «pedí los horarios de nuevo», que es para un asistente.
const HORARIO_PASADO = ["Ese horario ya pasó", "Ese horario ya quedó muy cerca", "Ese horario empieza muy pronto"];

export const horarioYaPaso = (mensaje: string) => HORARIO_PASADO.some((comienzo) => mensaje.startsWith(comienzo));

// --- Formatos ---
// La API manda las horas en hora de Argentina con su desfase (2026-12-21T09:00:00-03:00): se muestran tal cual llegan,
// sin pasarlas por la zona horaria del teléfono.

export const fechaDe = (iso: string) => iso.slice(0, 10);
export const horaDe = (iso: string) => iso.slice(11, 16);

export function diaCorto(iso: string): string {
  const [, mes, dia] = fechaDe(iso).split("-");
  return `${Number(dia)}/${Number(mes)}`;
}

const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
  "noviembre", "diciembre"];

// «6 de enero». El corto (6/1) queda para donde no entra: los botones de los días.
export function diaLargo(iso: string): string {
  const [, mes, dia] = fechaDe(iso).split("-");
  return `${Number(dia)} de ${MESES[Number(mes) - 1]}`;
}

// «el 6 de enero», «del 6 al 9 de enero» o «del 30 de diciembre al 2 de enero».
export function entreDias(desde: string, hasta: string): string {
  if (fechaDe(desde) === fechaDe(hasta)) return `el ${diaLargo(desde)}`;
  const mismoMes = desde.slice(0, 7) === hasta.slice(0, 7);
  return `del ${mismoMes ? Number(fechaDe(desde).slice(8)) : diaLargo(desde)} al ${diaLargo(hasta)}`;
}

// «miércoles 6 de enero, 10:30»
export function cuando(r: { inicio: string; dia_semana: string }): string {
  return `${r.dia_semana} ${diaLargo(r.inicio)}, ${horaDe(r.inicio)}`;
}

const DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];

// «martes 29 de diciembre a las 10:00», de una hora de Argentina que la API manda sin el nombre del día. El día de la
// semana sale de la fecha sola (contada en UTC, al mediodía): la zona horaria del teléfono no la corre.
export function cuandoEs(iso: string): string {
  const dia = new Date(`${fechaDe(iso)}T12:00:00Z`).getUTCDay();
  return `${DIAS[dia]} ${diaLargo(iso)} a las ${horaDe(iso)}`;
}

export const conMayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

export const pesos = (n: number) => "$" + n.toLocaleString("es-AR");

export function duracion(minutos: number): string {
  if (minutos < 60) return `${minutos} min`;
  const h = Math.floor(minutos / 60);
  const m = minutos % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

// Una fecha AAAA-MM-DD más unos días, contado en UTC para que el horario de verano del teléfono no lo corra.
export function sumarDias(fecha: string, dias: number): string {
  const d = new Date(`${fecha}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + dias);
  return d.toISOString().slice(0, 10);
}

export const diaSiguiente = (fecha: string) => sumarDias(fecha, 1);

export const RUBROS: Record<string, string> = {
  odontologia: "Odontología",
  estetica: "Estética",
  peluqueria: "Peluquería",
  kinesiologia: "Kinesiología",
  gastronomia: "Gastronomía",
};
