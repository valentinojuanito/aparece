import { ErrorApi, pedir } from "./api";

// Cobros: /contratar (checkout), /contratar/listo, /factura y /admin/cobros.
// Los precios que se cobran los calcula la API (api/app/cobros/planes.py). Acá solo se muestran:
// si cambian, cambian juntos (y en lib/portada.ts y el kit).

/** Mientras sea distinto de "1", /contratar muestra «muy pronto» y manda al WhatsApp. Se prende en enero. */
export const COBROS_ACTIVOS = process.env.NEXT_PUBLIC_COBROS_ACTIVOS === "1";

export type PlanId = "medicion" | "gestion";
export type Periodo = "mensual" | "anual";
export type Moneda = "ARS" | "USD" | "EUR";
export type MetodoAfuera = "tarjeta" | "transferencia" | "payoneer";

export const PLANES: Record<PlanId, { nombre: string; resumen: string; mensual: Record<Moneda, number> }> = {
  medicion: {
    nombre: "Medición",
    resumen: "Cada mes medimos qué responden ChatGPT, Gemini y Claude sobre tu negocio y te mandamos el informe.",
    mensual: { ARS: 45000, USD: 29, EUR: 27 },
  },
  gestion: {
    nombre: "Gestión",
    resumen: "La medición, más el trabajo en tu ficha de Google, reseñas, preguntas frecuentes y directorios.",
    mensual: { ARS: 150000, USD: 99, EUR: 92 },
  },
};

export function precioLista(plan: PlanId, periodo: Periodo, moneda: Moneda): number {
  const mes = PLANES[plan].mensual[moneda];
  return periodo === "anual" ? mes * 10 : mes;
}

export function formatoMonto(monto: number, moneda: Moneda): string {
  const texto = monto.toLocaleString("es-AR", {
    minimumFractionDigits: Number.isInteger(monto) ? 0 : 2,
    maximumFractionDigits: 2,
  });
  return `${moneda === "ARS" ? "$" : moneda === "USD" ? "US$" : "€"}${texto}`;
}

export const MENSAJE_A_MEDIDA = "Hola, quiero consultar por el Plan a medida de Aparecé.";

export type Opciones = {
  mercadopago: boolean;
  demo: boolean;
  payoneer: boolean;
  tarjeta_usd: boolean;
  tarjeta_eur: boolean;
  transferencia_usd: boolean;
  transferencia_eur: boolean;
  promo: boolean;
  rubros: { id: string; nombre: string }[];
};

export type Instrucciones = {
  metodo: MetodoAfuera;
  monto: number;
  moneda: Moneda;
  monto_texto: string;
  referencia: string;
  pasos: string[];
  datos_transferencia: string;
  /** Los datos de la cuenta, uno por renglón, para copiar cada uno con un toque. */
  datos: { campo: string; valor: string }[];
  /** Link de cobro con tarjeta (o el de Payoneer), si hay. */
  link_pago: string;
  /** Desde cuándo corre el período que se paga (AAAA-MM-DD). */
  vence: string;
  primer_pago: boolean;
  /** El cliente ya tocó «Ya pagué»: falta que lo confirmemos. */
  informado: boolean;
};

export type PedidoCheckout = {
  plan: PlanId;
  periodo: Periodo;
  moneda: Moneda;
  metodo?: MetodoAfuera;
  negocio: string;
  zona: string;
  rubro: string;
  nombre: string;
  email: string;
  whatsapp: string;
  pais?: string;
  documento?: string;
  condicion_iva?: "consumidor_final" | "responsable_inscripto" | "monotributo" | "exento";
  razon_social?: string;
  sitio?: string;
};

export type RespuestaCheckout = {
  suscripcion: string;
  monto: number;
  monto_texto: string;
  lista_texto: string;
  promo: boolean;
  ir_a?: string;
  instrucciones?: Instrucciones;
};

export type EstadoSuscripcion = {
  estado: "pendiente" | "activa" | "pausada" | "cancelada" | "vencida";
  plan: string;
  plan_id: PlanId;
  periodo: Periodo;
  moneda: Moneda;
  metodo: string;
  negocio: string;
  /** Si ya entró al menos un pago aprobado. */
  pagado: boolean;
  monto_texto: string;
  proximo_cobro: string | null;
  /** Link de Mercado Pago para pagar o reintentar, mientras siga sin pagar. */
  ir_a: string | null;
  /** Por qué se rechazó el último cobro, si se rechazó. */
  rechazo: string | null;
  factura: string | null;
  instrucciones?: Instrucciones;
};

export type FacturaPublica = {
  id: string;
  tipo: "C" | "E";
  estado: "emitida" | "simulada";
  punto_venta: number;
  numero: number | null;
  cae: string | null;
  cae_vto: string | null;
  fecha: string;
  monto: number;
  moneda: Moneda;
  monto_texto: string;
  concepto: string;
  desde: string;
  hasta: string;
  receptor: { nombre: string; negocio: string; documento: string | null; condicion_iva: string; pais: string; domicilio: string | null };
  emisor: { nombre: string; cuit: string; domicilio: string; inicio_actividades: string; condicion: string };
  qr: string | null;
};

export type SuscripcionPanel = {
  id: string;
  plan: string;
  periodo: Periodo;
  moneda: Moneda;
  metodo: string;
  estado: string;
  monto_texto: string;
  promo: boolean;
  proximo_cobro: string | null;
  creado: string;
  mp: boolean;
};

export type FacturaPanel = {
  id: string;
  tipo: "C" | "E";
  estado: "emitida" | "simulada" | "pendiente" | "error";
  origen: string;
  numero: number | null;
  punto_venta: number;
  fecha: string;
  monto_texto: string;
  moneda: Moneda;
  error: string | null;
  datos: Record<string, unknown> & { receptor?: Record<string, unknown>; concepto?: string; desde?: string; hasta?: string };
};

export type PanelCobros = {
  configuracion: { mercadopago: boolean; demo: boolean; facturacion: string; entorno_arca: string; avisos_por_mail: boolean };
  /** Lo que hay que arreglar en la configuración antes de cobrar de verdad. */
  alertas: string[];
  activos: number;
  mes: { altas: number; bajas: number };
  promo: { cupos: number; usados: number; libres: number };
  pendientes_de_pago: {
    id: string; negocio: string; email: string; whatsapp: string; plan: string; periodo: string; metodo: string;
    monto_texto: string; creado: string; link: string | null;
  }[];
  ingreso_mensual: Record<string, string>;
  /** Lo que se cobra en los próximos 31 días, por moneda. */
  proximo_mes: Record<string, string>;
  clientes: {
    id: string;
    negocio: string;
    zona: string;
    nombre: string;
    email: string;
    whatsapp: string;
    pais: string;
    estado: "activo" | "baja";
    local_id: string | null;
    alta: string | null;
    suscripciones: SuscripcionPanel[];
  }[];
  cobros_pendientes: {
    id: string; negocio: string; nombre: string; email: string; whatsapp: string; pais: string; metodo: string;
    monto_texto: string; vence: string; referencia: string; primer_pago: boolean; pausada: boolean; atraso: number;
    /** Cuándo avisó el cliente que pagó, si avisó. */
    informado: string | null; comprobante: string | null; link: string;
  }[];
  facturas_para_revisar: FacturaPanel[];
  facturas_recientes: FacturaPanel[];
  pedidos_para_revisar: { id: string; tipo: "baja" | "arrepentimiento"; codigo: string; email: string; negocio: string | null; creado: string; detalle: string | null }[];
};

export const cobros = {
  opciones: () => pedir<Opciones>("/api/cobros/opciones"),
  checkout: (p: PedidoCheckout) => pedir<RespuestaCheckout>("/api/cobros/checkout", { method: "POST", body: JSON.stringify(p) }),
  /** preapprovalId: el que agrega Mercado Pago a la vuelta, cuando el alta fue por plan (ayuda a encontrar el pago). */
  estado: (id: string, preapprovalId?: string | null) =>
    pedir<EstadoSuscripcion>(
      `/api/cobros/estado/${id}${preapprovalId ? `?preapproval_id=${encodeURIComponent(preapprovalId)}` : ""}`,
    ),
  avisarPago: (id: string, comprobante?: string, sitio?: string) =>
    pedir<{ ok: boolean; instrucciones: Instrucciones }>(`/api/cobros/aviso-de-pago/${id}`, {
      method: "POST",
      body: JSON.stringify({ comprobante: comprobante || null, sitio: sitio || null }),
    }),
  factura: (id: string) => pedir<FacturaPublica>(`/api/cobros/facturas/${id}`),
  panel: () => pedir<PanelCobros>("/api/cobros/panel"),
  confirmarPago: (id: string, fecha?: string) =>
    pedir<{ ok: boolean }>(`/api/cobros/pagos/${id}/confirmar`, { method: "POST", body: JSON.stringify({ fecha: fecha || null }) }),
  facturaEmitida: (id: string, numero: number, cae?: string) =>
    pedir<FacturaPanel>(`/api/cobros/facturas/${id}/emitida`, { method: "POST", body: JSON.stringify({ numero, cae: cae || null }) }),
  baja: (id: string) => pedir<SuscripcionPanel>(`/api/cobros/suscripciones/${id}/baja`, { method: "POST" }),
  pedirBaja: (p: { tipo: "baja" | "arrepentimiento"; email: string; negocio?: string; sitio?: string }) =>
    pedir<{ codigo: string; tipo: string; creado: string }>("/api/cobros/baja", { method: "POST", body: JSON.stringify(p) }),
  pedidoResuelto: (id: string) => pedir<{ ok: boolean }>(`/api/cobros/pedidos/${id}/resuelto`, { method: "POST" }),
  ajustarPrecios: () => pedir<{ cambiadas: number; errores: string[] }>("/api/cobros/ajustar-precios", { method: "POST" }),
  tareasDiarias: () => pedir<Record<string, unknown>>("/api/cobros/tareas-diarias", { method: "POST" }),
};

// ---------- Validación de los datos del checkout (la API valida lo mismo) ----------

const DOMINIOS_CON_ERRORES: Record<string, string> = {
  "gmial.com": "gmail.com", "gmai.com": "gmail.com", "gamil.com": "gmail.com", "gmal.com": "gmail.com",
  "gmail.co": "gmail.com", "gmail.con": "gmail.com", "gnail.com": "gmail.com", "gmaill.com": "gmail.com",
  "hotmial.com": "hotmail.com", "hotmal.com": "hotmail.com", "hotmail.con": "hotmail.com", "hotmai.com": "hotmail.com",
  "outlok.com": "outlook.com", "outlook.con": "outlook.com", "yaho.com": "yahoo.com", "yahoo.con": "yahoo.com",
  "yahoo.com.ar.": "yahoo.com.ar", "icloud.con": "icloud.com",
};

/** null si el mail está bien; si no, qué corregir. */
export function errorEmail(email: string): string | null {
  const e = email.trim();
  if (!e) return "Escribí tu mail.";
  if (/\s/.test(e)) return "El mail no puede tener espacios.";
  if (!e.includes("@")) return "Al mail le falta la @.";
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(e)) return "Revisá el mail: tiene que ser como nombre@gmail.com.";
  return null;
}

/** Si el dominio parece mal escrito (gmial.com), el mail corregido. */
export function sugerenciaEmail(email: string): string | null {
  const [usuario, dominio] = email.trim().toLowerCase().split("@");
  if (!usuario || !dominio) return null;
  const bien = DOMINIOS_CON_ERRORES[dominio];
  return bien ? `${usuario}@${bien}` : null;
}

/** null si el WhatsApp está bien; si no, qué corregir. En Argentina, con código de área (10 a 13 cifras). */
/** Ejemplos de barrio y de WhatsApp según el país: que alguien de Uruguay no vea un barrio de México ni un número de España. */
const EJEMPLOS_PAIS: Record<string, { zona: string; whatsapp: string }> = {
  Argentina: { zona: "Palermo, CABA", whatsapp: "221 555 1234" },
  Uruguay: { zona: "Pocitos, Montevideo", whatsapp: "+598 99 123 456" },
  Chile: { zona: "Providencia, Santiago", whatsapp: "+56 9 1234 5678" },
  Paraguay: { zona: "Villa Morra, Asunción", whatsapp: "+595 981 123 456" },
  Bolivia: { zona: "Sopocachi, La Paz", whatsapp: "+591 712 34567" },
  Perú: { zona: "Miraflores, Lima", whatsapp: "+51 912 345 678" },
  Colombia: { zona: "Chapinero, Bogotá", whatsapp: "+57 301 234 5678" },
  Ecuador: { zona: "La Mariscal, Quito", whatsapp: "+593 99 123 4567" },
  México: { zona: "Polanco, CDMX", whatsapp: "+52 55 1234 5678" },
  "Estados Unidos": { zona: "Brickell, Miami", whatsapp: "+1 305 555 0123" },
  España: { zona: "Malasaña, Madrid", whatsapp: "+34 612 345 678" },
};

export function ejemplosDelPais(pais: string): { zona: string; whatsapp: string } {
  return EJEMPLOS_PAIS[pais] ?? { zona: "el barrio y la ciudad", whatsapp: "+ código de país y número" };
}

export function errorWhatsApp(numero: string, enArgentina: boolean, pais = ""): string | null {
  const t = numero.trim();
  if (!t) return "Escribí tu WhatsApp.";
  if (/[^\d\s()+.-]/.test(t)) return "Usá solo números (podés poner +, espacios o guiones).";
  const cifras = t.replace(/\D/g, "");
  if (enArgentina) {
    if (cifras.length < 10) return "Faltan números: poné el código de área, sin 0 ni 15. Por ejemplo, 221 555 1234.";
    if (cifras.length > 13) return "Sobran números: revisá que esté bien escrito.";
    return null;
  }
  if (cifras.length < 8) {
    const ej = EJEMPLOS_PAIS[pais]?.whatsapp;
    return `Faltan números: poné el código de país${ej ? `. Por ejemplo, ${ej}` : ", con el signo +"}.`;
  }
  if (cifras.length > 15) return "Sobran números: revisá que esté bien escrito.";
  return null;
}

// ---------- Errores: la causa real y qué hacer ----------

export type ErrorExplicado = { titulo: string; texto: string; reintentar: boolean };

const CAMPOS: Record<string, string> = {
  negocio: "Nombre del negocio", zona: "Zona", rubro: "Rubro", nombre: "Tu nombre", email: "Mail",
  whatsapp: "WhatsApp", pais: "País", documento: "CUIT o DNI", razon_social: "Razón social",
};

export function explicarError(e: unknown): ErrorExplicado {
  if (!(e instanceof ErrorApi)) {
    return {
      titulo: "No pudimos conectarnos",
      texto: "Revisá tu conexión a internet y probá de nuevo. No se te cobró nada.",
      reintentar: true,
    };
  }
  if (e.estado === 422) {
    let campos: string[] = [];
    try {
      const detalle = JSON.parse(e.message) as { loc?: (string | number)[] }[];
      campos = detalle.map((d) => CAMPOS[String(d.loc?.at(-1))] ?? "").filter(Boolean);
    } catch {
      // vino un texto, no una lista: es el mensaje para mostrar
    }
    return {
      titulo: "Revisá tus datos",
      texto: campos.length ? `Corregí: ${[...new Set(campos)].join(", ")}.` : e.message,
      reintentar: false,
    };
  }
  if (e.estado === 409) return { titulo: "Ya tenés este negocio dado de alta", texto: e.message, reintentar: false };
  if (e.estado === 502) return { titulo: "Mercado Pago no creó el pago", texto: e.message, reintentar: true };
  if (e.estado === 503) return { titulo: "Todavía no podemos cobrar así", texto: e.message, reintentar: false };
  if (e.estado === 429) {
    return { titulo: "Demasiados intentos seguidos", texto: "Esperá un minuto y probá de nuevo.", reintentar: true };
  }
  if (e.estado === 400) {
    return { titulo: "No pudimos procesar el pedido", texto: "Recargá la página y probá de nuevo.", reintentar: true };
  }
  return {
    titulo: "Algo falló de nuestro lado",
    texto: "No se te cobró nada. Probá de nuevo en un rato o escribinos por WhatsApp y lo resolvemos.",
    reintentar: true,
  };
}

/** Fecha para mostrar. Las fechas sin hora (2027-01-11) se leen como día local: si no, en Argentina se ven un día antes. */
export function dia(iso: string): string {
  const d = /^\d{4}-\d{2}-\d{2}$/.test(iso) ? new Date(`${iso}T12:00:00`) : new Date(iso);
  return d.toLocaleDateString("es-AR", { day: "numeric", month: "long", year: "numeric" });
}

// ---------- Países: de dónde es el negocio define la moneda ----------

/** Países que más aparecen (habla hispana primero). España en euros; el resto de afuera, en dólares. */
export const PAISES: { nombre: string; moneda: Moneda }[] = [
  { nombre: "Argentina", moneda: "ARS" },
  { nombre: "Uruguay", moneda: "USD" },
  { nombre: "Chile", moneda: "USD" },
  { nombre: "Paraguay", moneda: "USD" },
  { nombre: "Bolivia", moneda: "USD" },
  { nombre: "Perú", moneda: "USD" },
  { nombre: "Colombia", moneda: "USD" },
  { nombre: "Ecuador", moneda: "USD" },
  { nombre: "Venezuela", moneda: "USD" },
  { nombre: "México", moneda: "USD" },
  { nombre: "Guatemala", moneda: "USD" },
  { nombre: "Honduras", moneda: "USD" },
  { nombre: "El Salvador", moneda: "USD" },
  { nombre: "Nicaragua", moneda: "USD" },
  { nombre: "Costa Rica", moneda: "USD" },
  { nombre: "Panamá", moneda: "USD" },
  { nombre: "Cuba", moneda: "USD" },
  { nombre: "República Dominicana", moneda: "USD" },
  { nombre: "Puerto Rico", moneda: "USD" },
  { nombre: "Estados Unidos", moneda: "USD" },
  { nombre: "España", moneda: "EUR" },
];

export const OTRO_PAIS = "Otro país";

export function monedaDelPais(pais: string): Moneda {
  return PAISES.find((p) => p.nombre === pais)?.moneda ?? "USD";
}

/** Link a /contratar con el plan y los datos del cliente ya cargados (para mandarlo por WhatsApp). */
export function linkContratar(
  base: string,
  p: Partial<{ plan: PlanId; periodo: Periodo; moneda: Moneda; pais: string; negocio: string; zona: string; rubro: string; nombre: string; email: string; whatsapp: string }>,
): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(p)) if (v && String(v).trim()) q.set(k, String(v).trim());
  return `${base.replace(/\/$/, "")}/contratar/?${q.toString()}`;
}

export const NOMBRES_METODO: Record<string, string> = {
  tarjeta: "tarjeta (link de pago)",
  transferencia: "transferencia",
  payoneer: "Payoneer",
  mercadopago: "Mercado Pago",
  demo: "prueba",
};
