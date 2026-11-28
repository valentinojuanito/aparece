// Cliente de la API de Aparecé. La URL se configura con NEXT_PUBLIC_API_URL.
export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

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
  precio_medicion: string;
  precio_gestion: string;
};

export type Diagnostico = {
  id: string;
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
  apariciones?: number | null;
  respuestas_base?: number | null;
};

export type Salud = { ok: boolean; modo: "demo" | "real"; motores_reales: string[]; ia: boolean };

async function pedir<T>(ruta: string, opciones?: RequestInit): Promise<T> {
  const r = await fetch(`${API}${ruta}`, {
    ...opciones,
    headers: { "content-type": "application/json", ...(opciones?.headers ?? {}) },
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
    throw new Error(detalle);
  }
  return r.status === 204 ? (undefined as T) : r.json();
}

export const api = {
  salud: () => pedir<Salud>("/api/salud"),
  motores: () => pedir<Motor[]>("/api/motores"),
  rubros: () => pedir<Rubro[]>("/api/rubros"),
  diagnosticos: () => pedir<Diagnostico[]>("/api/diagnosticos"),
  diagnostico: (id: string) => pedir<Diagnostico>(`/api/diagnosticos/${id}`),
  crear: (datos: {
    local: string;
    zona: string;
    rubro: string;
    direccion?: string;
    horario?: string;
    motores?: string[];
  }) => pedir<{ id: string }>("/api/diagnosticos", { method: "POST", body: JSON.stringify(datos) }),
  marcarDatos: (id: string, datos: Datos) =>
    pedir<Diagnostico>(`/api/diagnosticos/${id}/datos`, { method: "PATCH", body: JSON.stringify({ datos }) }),
  borrar: (id: string) => pedir<void>(`/api/diagnosticos/${id}`, { method: "DELETE" }),
};

export const NIVELES: Record<Nivel, { etiqueta: string; texto: string; fondo: string; borde: string }> = {
  rojo: { etiqueta: "Casi invisible", texto: "text-red-700", fondo: "bg-red-50", borde: "border-red-200" },
  amarillo: { etiqueta: "Aparece a veces", texto: "text-amber-700", fondo: "bg-amber-50", borde: "border-amber-200" },
  verde: { etiqueta: "Bien posicionado", texto: "text-emerald-700", fondo: "bg-emerald-50", borde: "border-emerald-200" },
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
