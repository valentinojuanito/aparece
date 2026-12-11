import { pedir } from "./api";

// Cobros: /contratar (checkout), /contratar/listo, /factura y /admin/cobros.
// Los precios que se cobran los calcula la API (api/app/cobros/planes.py). Acá solo se muestran:
// si cambian, cambian juntos (y en lib/portada.ts y el kit).

/** Mientras sea distinto de "1", /contratar muestra «muy pronto» y manda al WhatsApp. Se prende en enero. */
export const COBROS_ACTIVOS = process.env.NEXT_PUBLIC_COBROS_ACTIVOS === "1";

export type PlanId = "medicion" | "gestion";
export type Periodo = "mensual" | "anual";
export type Moneda = "ARS" | "USD" | "EUR";
export type MetodoAfuera = "payoneer" | "transferencia";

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
  estado: "pendiente" | "activa" | "pausada" | "cancelada";
  plan: string;
  periodo: Periodo;
  moneda: Moneda;
  metodo: string;
  negocio: string;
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
  activos: number;
  ingreso_mensual: Record<string, string>;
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
  cobros_pendientes: { id: string; negocio: string; email: string; metodo: string; monto_texto: string; vence: string; referencia: string }[];
  facturas_para_revisar: FacturaPanel[];
  facturas_recientes: FacturaPanel[];
  pedidos_para_revisar: { id: string; tipo: "baja" | "arrepentimiento"; codigo: string; email: string; negocio: string | null; creado: string; detalle: string | null }[];
};

export const cobros = {
  opciones: () => pedir<Opciones>("/api/cobros/opciones"),
  checkout: (p: PedidoCheckout) => pedir<RespuestaCheckout>("/api/cobros/checkout", { method: "POST", body: JSON.stringify(p) }),
  estado: (id: string) => pedir<EstadoSuscripcion>(`/api/cobros/estado/${id}`),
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
