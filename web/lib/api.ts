// Cliente de la API de Aparecé. La URL se configura con NEXT_PUBLIC_API_URL.
export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
// Número de WhatsApp de Aparecé para el botón "Quiero el plan", solo dígitos (por ejemplo, 5492216065005).
export const WHATSAPP_NUMERO = (process.env.NEXT_PUBLIC_WHATSAPP_NUMERO ?? "").replace(/\D/g, "");

export type Nivel = "rojo" | "amarillo" | "verde";
export type Datos = "correctos" | "un_error" | "varios_errores" | "no_lo_conoce";

export type Motor = {
  id: string;
  nombre: string;
  disponible: boolean;
  simulado: boolean;
  por_defecto: boolean;
};

export type Rubro = {
  id: string;
  nombre: string;
  /** Con qué otros va en el selector del panel. Falta si la API todavía es una versión anterior. */
  grupo?: string;
  consultas: { numero: number; tipo: string; consulta: string }[];
};

export type Fuente = { url: string; titulo: string };

export type Respuesta = {
  numero: number;
  tipo: "base" | "local";
  consulta: string;
  motor: string;
  texto: string;
  negocios: string[];
  fuentes: Fuente[];
  aparece: boolean;
  posicion: number | null;
  error: string | null;
};

export type Resumen = {
  respuestas: number;
  apariciones: number;
  visibilidad: number;
  posicion: number;
  exactitud: number;
  completo: boolean;
  puntaje: number;
  nivel: Nivel;
  competidores: { nombre: string; veces: number }[];
  fuentes: { dominio: string; tipo: string; veces: number }[];
  acciones: { corto: string; detalle: string }[];
  whatsapp: string;
  errores: number;
};

export type Medicion = {
  id: string;
  fecha: string;
  puntaje: number | null;
  nivel: Nivel | null;
  apariciones: number | null;
  respuestas: number | null;
};

export type Oferta = {
  precio_medicion: string;
  precio_gestion: string;
  promo: string;
  contacto_whatsapp: string;
  firma: string;
};

export type Diagnostico = {
  id: string;
  local_id: string | null;
  creado: string;
  local: string;
  zona: string;
  rubro: string;
  rubro_nombre: string;
  direccion: string | null;
  horario: string | null;
  motores: { id: string; nombre: string }[];
  estado: "en_curso" | "listo" | "error";
  progreso: number;
  total: number;
  puntaje: number | null;
  nivel: Nivel | null;
  datos: Datos | null;
  datos_detalle: string | null;
  datos_origen: "ia" | "auto" | "manual" | null;
  error: string | null;
  resumen?: Resumen;
  respuestas?: Respuesta[];
  evolucion?: Medicion[];
  oferta?: Oferta;
  apariciones?: number | null;
  respuestas_base?: number | null;
};

export type LocalResumen = {
  id: string;
  nombre: string;
  zona: string;
  rubro: string;
  rubro_nombre: string;
  mediciones: number;
  ultimo: Medicion | null;
  primero: Medicion | null;
};

export type LocalDetalle = {
  id: string;
  nombre: string;
  zona: string;
  rubro: string;
  rubro_nombre: string;
  direccion: string | null;
  horario: string | null;
  evolucion: Medicion[];
};

export type TareaGestion = { clave: string; area: string; texto: string; hecha: boolean; fecha: string | null };

export type ContenidoGestion = {
  id: string;
  origen: "ia" | "demo";
  creado: string;
  diagnostico_id: string | null;
  descripcion: string;
  faqs: { pregunta: string; respuesta: string }[];
  resenas: { caso: string; texto: string }[];
  aviso?: string | null;
};

export type Gestion = {
  local: { id: string; nombre: string; zona: string; rubro: string; rubro_nombre: string; direccion: string | null; horario: string | null };
  mes: string;
  items: TareaGestion[];
  hechas: number;
  ultimo: { id: string; fecha: string; puntaje: number | null; nivel: Nivel | null } | null;
  fuentes: { dominio: string; tipo: string; veces: number }[];
  evolucion: Medicion[];
  contenido: ContenidoGestion | null;
  ia: boolean;
  costo_contenidos_usd: number;
};

export type Salud = { ok: boolean; modo: "demo" | "real"; motores_reales: string[]; ia: boolean; pide_clave: boolean };

const CLAVE = "aparece_clave";

export function claveGuardada(): string {
  try {
    return localStorage.getItem(CLAVE) ?? "";
  } catch {
    return "";
  }
}

export function guardarClave(clave: string) {
  try {
    if (clave) localStorage.setItem(CLAVE, clave);
    else localStorage.removeItem(CLAVE);
  } catch {
    // sin almacenamiento: se pide la clave de nuevo
  }
}

export class ErrorApi extends Error {
  constructor(public estado: number, mensaje: string) {
    super(mensaje);
  }
}

async function pedir<T>(ruta: string, opciones?: RequestInit): Promise<T> {
  const clave = typeof window === "undefined" ? "" : claveGuardada();
  const r = await fetch(`${API}${ruta}`, {
    ...opciones,
    headers: {
      "content-type": "application/json",
      ...(clave ? { "x-clave": clave } : {}),
      ...(opciones?.headers ?? {}),
    },
    cache: "no-store",
  });
  if (!r.ok) {
    let detalle = `${r.status}`;
    try {
      const cuerpo = await r.json();
      detalle = typeof cuerpo.detail === "string" ? cuerpo.detail : JSON.stringify(cuerpo.detail);
    } catch {
      // sin cuerpo JSON
    }
    throw new ErrorApi(r.status, detalle);
  }
  return r.status === 204 ? (undefined as T) : r.json();
}

/** Un id dentro de la ruta. Va codificado: el del informe llega en el link (?id=…) y lo puede escribir cualquiera;
 * con «../» adentro, el pedido terminaba en otra ruta de la API. Un «.» o un «..» a secas no se pueden codificar (el
 * navegador los toma igual por «esta carpeta» y «la de arriba»): van como un id que no existe. */
const enRuta = (id: string) => (id === "." || id === ".." ? "-" : encodeURIComponent(id));

export const api = {
  salud: () => pedir<Salud>("/api/salud"),
  acceso: () => pedir<{ ok: boolean }>("/api/acceso"),
  motores: () => pedir<Motor[]>("/api/motores"),
  rubros: () => pedir<Rubro[]>("/api/rubros"),
  diagnosticos: () => pedir<Diagnostico[]>("/api/diagnosticos"),
  diagnostico: (id: string) => pedir<Diagnostico>(`/api/diagnosticos/${enRuta(id)}`),
  crear: (datos: {
    local: string;
    zona: string;
    rubro: string;
    direccion?: string;
    horario?: string;
    motores?: string[];
  }) => pedir<{ id: string }>("/api/diagnosticos", { method: "POST", body: JSON.stringify(datos) }),
  marcarDatos: (id: string, datos: Datos) =>
    pedir<Diagnostico>(`/api/diagnosticos/${enRuta(id)}/datos`, { method: "PATCH", body: JSON.stringify({ datos }) }),
  borrar: (id: string) => pedir<void>(`/api/diagnosticos/${enRuta(id)}`, { method: "DELETE" }),
  locales: () => pedir<LocalResumen[]>("/api/locales"),
  local: (id: string) => pedir<LocalDetalle>(`/api/locales/${enRuta(id)}`),
  gestion: (localId: string, mes?: string) =>
    pedir<Gestion>(`/api/locales/${enRuta(localId)}/gestion${mes ? `?mes=${enRuta(mes)}` : ""}`),
  marcarTarea: (localId: string, mes: string, clave: string, hecha: boolean) =>
    pedir<Gestion>(`/api/locales/${enRuta(localId)}/gestion/${enRuta(mes)}/${enRuta(clave)}`, { method: "PUT", body: JSON.stringify({ hecha }) }),
  generarContenidos: (localId: string) =>
    pedir<ContenidoGestion>(`/api/locales/${enRuta(localId)}/gestion/contenidos`, { method: "POST" }),
  repetir: (localId: string, motores?: string[]) =>
    pedir<{ id: string }>(`/api/locales/${enRuta(localId)}/diagnosticos`, {
      method: "POST",
      body: JSON.stringify({ motores: motores ?? null }),
    }),
};

export const NIVELES: Record<Nivel, { etiqueta: string; texto: string; fondo: string; borde: string; color: string }> =
  {
    rojo: { etiqueta: "Casi invisible", texto: "text-red-700", fondo: "bg-red-50", borde: "border-red-200", color: "#dc2626" },
    amarillo: {
      etiqueta: "Aparece a veces",
      texto: "text-amber-700",
      fondo: "bg-amber-50",
      borde: "border-amber-200",
      color: "#d97706",
    },
    verde: {
      etiqueta: "Bien posicionado",
      texto: "text-emerald-700",
      fondo: "bg-emerald-50",
      borde: "border-emerald-200",
      color: "#059669",
    },
  };

export const DATOS: Record<Datos, string> = {
  correctos: "Correctos",
  un_error: "Un error",
  varios_errores: "Varios errores",
  no_lo_conoce: "No lo conoce",
};

export function fecha(iso: string): string {
  return new Date(iso).toLocaleDateString("es-AR", { day: "numeric", month: "long", year: "numeric" });
}

export function fechaCorta(iso: string): string {
  return new Date(iso).toLocaleDateString("es-AR", { day: "numeric", month: "short" });
}

/** Link público del informe, para mandarle al dueño. */
export function linkInforme(id: string): string {
  const base = typeof window === "undefined" ? "" : window.location.origin;
  return `${base}/informe/?id=${id}`;
}

/** Número argentino para mostrar: 5492216065005 -> +54 9 221 606-5005. */
export function telefonoLegible(numero: string): string {
  const d = numero.replace(/\D/g, "");
  if (/^549\d{10}$/.test(d)) {
    const resto = d.slice(3);
    const area = resto.startsWith("11") ? resto.slice(0, 2) : resto.slice(0, 3);
    const abonado = resto.slice(area.length);
    return `+54 9 ${area} ${abonado.slice(0, abonado.length - 4)}-${abonado.slice(-4)}`;
  }
  return d ? `+${d}` : numero;
}

/** Link de WhatsApp con un texto ya escrito. Sin número, WhatsApp deja elegir el contacto. */
export function linkWhatsApp(texto: string, numero = ""): string {
  const limpio = numero.replace(/\D/g, "");
  return `https://wa.me/${limpio}?text=${encodeURIComponent(texto)}`;
}
