// Contenido del informe para el dueño del local. Lo usan la página pública y el PDF, así dicen lo mismo.
import { fecha, NIVELES, WHATSAPP_NUMERO, type Diagnostico, type Medicion, type Nivel, type Oferta } from "@/lib/api";

export type Celda = { texto: string; aparece: boolean; error: boolean };
export type Fila = { numero: number; consulta: string; celdas: Celda[] };

export function nombreMotor(nombre: string): string {
  return nombre.replace(" (simulado)", "");
}

export function esDemo(d: Diagnostico): boolean {
  return d.motores.some((m) => m.id.startsWith("demo"));
}

/** Consultas sobre el rubro × motores: dónde aparece el local y en qué puesto. */
export function matriz(d: Diagnostico): Fila[] {
  const base = (d.respuestas ?? []).filter((x) => x.tipo === "base");
  const numeros = Array.from(new Set(base.map((x) => x.numero))).sort((a, b) => a - b);
  return numeros.map((n) => {
    const fila = base.filter((x) => x.numero === n);
    return {
      numero: n,
      consulta: fila[0]?.consulta ?? "",
      celdas: d.motores.map((m) => {
        const c = fila.find((x) => x.motor === m.id);
        if (!c || c.error) return { texto: "–", aparece: false, error: true };
        if (c.aparece) return { texto: c.posicion ? `Sí, ${c.posicion}.º` : "Sí", aparece: true, error: false };
        return { texto: "No", aparece: false, error: false };
      }),
    };
  });
}

/** Mediciones del local hasta la de este informe (un informe viejo no muestra las posteriores). */
export function evolucionHasta(d: Diagnostico): Medicion[] {
  const hasta = new Date(d.creado).getTime();
  return (d.evolucion ?? []).filter((m) => m.puntaje !== null && new Date(m.fecha).getTime() <= hasta);
}

/** Diferencia contra la medición anterior, si la hay. */
export function contraAnterior(d: Diagnostico): { diferencia: number; fecha: string } | null {
  const evo = evolucionHasta(d);
  if (evo.length < 2 || d.puntaje === null) return null;
  const anterior = evo[evo.length - 2];
  return { diferencia: d.puntaje - (anterior.puntaje ?? 0), fecha: fecha(anterior.fecha) };
}

export function hallazgo(d: Diagnostico): string {
  const r = d.resumen;
  if (!r) return "";
  if (r.apariciones === 0) return `La IA no te nombró en ninguna de las ${r.respuestas} respuestas.`;
  if (r.apariciones === 1) return `La IA te nombró en 1 de ${r.respuestas} respuestas.`;
  return `La IA te nombró en ${r.apariciones} de ${r.respuestas} respuestas.`;
}

export type Ejemplo = { motor: string; consulta: string; negocios: string[]; aparece: boolean; posicion: number | null };

/** Una respuesta real para mostrar: preferimos una de ChatGPT donde el local no aparece y nombra a otros. */
export function ejemplo(d: Diagnostico): Ejemplo | null {
  const base = (d.respuestas ?? []).filter((x) => x.tipo === "base" && !x.error && x.negocios.length >= 2);
  if (base.length === 0) return null;
  const peso = (motor: string) => (motor.endsWith("chatgpt") ? 0 : motor.endsWith("gemini") ? 1 : 2);
  const ausentes = base.filter((x) => !x.aparece);
  const lista = (ausentes.length ? ausentes : base).sort(
    (a, b) => peso(a.motor) - peso(b.motor) || b.negocios.length - a.negocios.length || a.numero - b.numero,
  );
  const x = lista[0];
  const motor = nombreMotor(d.motores.find((m) => m.id === x.motor)?.nombre ?? x.motor);
  return { motor, consulta: x.consulta, negocios: x.negocios.slice(0, 5), aparece: x.aparece, posicion: x.posicion };
}

/** "de" + zona, con la contracción: "del centro de La Plata", "de Palermo". */
export function deZona(zona: string): string {
  return /^el\s/i.test(zona) ? `del ${zona.slice(3)}` : `de ${zona}`;
}

/** Cómo se le dice al negocio según el rubro: a un estudio jurídico no se le dice "local". Con `femenino`, las
 * frases concuerdan («una óptica como la tuya», «otras ópticas»). */
type Sustantivo = { uno: string; varios: string; femenino?: boolean };
const SUSTANTIVOS: Record<string, Sustantivo> = {
  gastronomia: { uno: "local", varios: "locales" },
  odontologia: { uno: "consultorio", varios: "consultorios" },
  estetica: { uno: "centro", varios: "centros" },
  ropa: { uno: "local", varios: "locales" },
  alojamiento: { uno: "alojamiento", varios: "alojamientos" },
  abogados: { uno: "estudio", varios: "estudios" },
  suplementos: { uno: "local", varios: "locales" },
  accesorios: { uno: "local", varios: "locales" },
  opticas: { uno: "óptica", varios: "ópticas", femenino: true },
  florerias: { uno: "florería", varios: "florerías", femenino: true },
  petshops: { uno: "local", varios: "locales" },
  librerias: { uno: "librería", varios: "librerías", femenino: true },
  peluquerias: { uno: "local", varios: "locales" }, // también son barberías
  unas: { uno: "salón", varios: "salones" },
  gimnasios: { uno: "gimnasio", varios: "gimnasios" },
  psicologia: { uno: "consultorio", varios: "consultorios" },
  kinesiologia: { uno: "consultorio", varios: "consultorios" },
  veterinarias: { uno: "veterinaria", varios: "veterinarias", femenino: true },
  escribanias: { uno: "escribanía", varios: "escribanías", femenino: true },
  contadores: { uno: "estudio", varios: "estudios" },
  inmobiliarias: { uno: "inmobiliaria", varios: "inmobiliarias", femenino: true },
  talleres: { uno: "taller", varios: "talleres" },
};

export function sustantivo(rubro: string): Sustantivo {
  return SUSTANTIVOS[rubro] ?? { uno: "negocio", varios: "negocios" };
}

export function frasePorNivel(nivel: Nivel, zona: string, rubro: string): string {
  const s = sustantivo(rubro);
  if (nivel === "rojo")
    return `Cuando alguien le pide a la IA ${s.femenino ? "una" : "un"} ${s.uno} como ${s.femenino ? "la tuya" : "el tuyo"} en ${zona}, casi nunca te nombra: recomienda a ${s.femenino ? "otras" : "otros"}.`;
  if (nivel === "amarillo")
    return `La IA te nombra en algunas respuestas, pero en la mayoría recomienda a ${s.femenino ? "otras" : "otros"} ${s.varios} ${deZona(zona)}.`;
  return "La IA te nombra seguido. El trabajo ahora es sostenerlo y subir de puesto en las respuestas.";
}

function etiquetaDatos(datos: string, rubro: string): string {
  const etiquetas: Record<string, string> = {
    correctos: "La IA da bien tus datos.",
    un_error: "La IA tiene un error en tus datos.",
    varios_errores: "La IA tiene varios errores en tus datos.",
    no_lo_conoce: `La IA no conoce tu ${sustantivo(rubro).uno} cuando le preguntan por ${sustantivo(rubro).femenino ? "ella" : "él"}.`,
  };
  return etiquetas[datos] ?? "";
}

/** Qué tan bien da la IA los datos del local, sin repetir lo mismo dos veces. */
export function textoDatos(d: Diagnostico): string {
  if (!d.datos) return "Todavía no revisamos tus datos.";
  const apariciones = d.resumen?.apariciones ?? 0;
  // Si la IA lo nombra en recomendaciones, sabe que existe: lo que falla son sus datos.
  if (d.datos === "no_lo_conoce" && apariciones > 0) {
    const veces = apariciones === 1 ? "1 recomendación" : `${apariciones} recomendaciones`;
    return `La IA te nombra en ${veces}, pero cuando le preguntan directamente por tu ${sustantivo(d.rubro).uno} no da tu dirección ni tu horario.`;
  }
  const etiqueta = etiquetaDatos(d.datos, d.rubro);
  const detalle = d.datos_detalle ?? "";
  const repetido = d.datos === "no_lo_conoce" && d.datos_origen !== "ia";
  if (!detalle || detalle === "Marcado a mano." || repetido) return etiqueta;
  // «La IA tiene un error en tus datos. La IA da mal el horario.» → «La IA tiene un error en tus datos: da mal el horario.»
  if (detalle.startsWith("La IA ") && etiqueta.endsWith(".")) return `${etiqueta.slice(0, -1)}: ${detalle.slice(6)}`;
  return `${etiqueta} ${detalle}`;
}

/** Etiqueta corta del panel: «No lo conoce» solo si tampoco lo nombra en las recomendaciones. */
export function etiquetaCortaDatos(d: Diagnostico): string {
  const etiquetas: Record<string, string> = {
    correctos: "Correctos",
    un_error: "Un error",
    varios_errores: "Varios errores",
    no_lo_conoce: (d.resumen?.apariciones ?? 0) > 0 ? "No da sus datos" : "No lo conoce",
  };
  return d.datos ? etiquetas[d.datos] : "Sin revisar";
}

/** Número para el botón de contratar: el de la web (NEXT_PUBLIC_WHATSAPP_NUMERO) o, si no está, el de la API. */
export function numeroContacto(o: Oferta): string {
  return WHATSAPP_NUMERO || o.contacto_whatsapp.replace(/\D/g, "");
}

/** Precio del primer mes con la promo del 50%: «$45.000» -> «$22.500». Si el precio no es un número cerrado, nada. */
export function precioPrimerMes(precio: string): string | null {
  if (!/^\$?\s*[\d.]+$/.test(precio.trim())) return null;
  const valor = Number(precio.replace(/\D/g, ""));
  if (!valor) return null;
  return `$${Math.round(valor / 2).toLocaleString("es-AR")}`;
}

/** Precio del año (12 meses por el precio de 10, precio fijo): «$45.000» -> «$450.000». Si el precio no es un número
 * cerrado, nada. */
export function precioAnual(precio: string): string | null {
  if (!/^\$?\s*[\d.]+$/.test(precio.trim())) return null;
  const valor = Number(precio.replace(/\D/g, ""));
  if (!valor) return null;
  return `$${(valor * 10).toLocaleString("es-AR")}`;
}

/** `clave`: el nombre del plan en el código, que no cambia (con ella se buscan sus precios de afuera). `nombre`: el que
 * ve el cliente; «Aparecer» es el plan que antes se llamaba «Medición».
 * `condicion`: lo que hay que saber antes de contratar («Mes a mes, sin mínimo»). `anual`: el precio pagando el año.
 * `siDasTurnos`: los puntos de las reservas, que a un negocio sin turnos no le sirven; van aparte, con SI_DAS_TURNOS.
 * `nota`: lo que el plan no incluye.
 * Los usan el informe, el PDF y la portada: dicen lo mismo en los tres lados. */
export type Plan = {
  clave: "Medición" | "Gestión";
  nombre: string;
  precio: string;
  anual: string | null;
  puntos: string[];
  siDasTurnos?: string[];
  condicion?: string;
  nota?: string;
};

/** Lo que encabeza los puntos de las reservas: el plan también es para negocios que no dan turnos. */
export const SI_DAS_TURNOS = "Y si das turnos:";

/** Cómo se le dice a quien reserva en cada rubro: en un consultorio es un paciente; en el resto, un cliente. */
export function quienReserva(rubro: string): "paciente" | "cliente" {
  return ["odontologia", "psicologia", "kinesiologia"].includes(rubro) ? "paciente" : "cliente";
}

/** En Aparecer la ficha de Google se ordena una sola vez, el primer mes; en Gestión se mantiene todos los meses. */
const FICHA_PRIMER_MES = "El primer mes te ordenamos la ficha de Google";

/** `quien`: a quién nombran los textos de las reservas. La portada habla de clientes; el informe, según el rubro. */
export function planes(o: Oferta, quien: "paciente" | "cliente" = "cliente"): Plan[] {
  return [
    {
      clave: "Medición",
      nombre: "Aparecer",
      precio: o.precio_medicion,
      anual: precioAnual(o.precio_medicion),
      condicion: "Garantía: si el primer informe no te sirve, te devolvemos el primer mes",
      puntos: [
        "Qué dicen ChatGPT, Gemini y Claude de tu negocio, cada mes",
        "Tu puntaje y 5 recomendaciones concretas",
        FICHA_PRIMER_MES,
      ],
      siDasTurnos: [
        "Página de reservas con link y QR",
        "Agenda para vos y tu recepción",
        "Recordatorio por WhatsApp en un toque",
        `Tu ${quien} cancela sin llamar`,
      ],
    },
    {
      clave: "Gestión",
      nombre: "Gestión",
      precio: o.precio_gestion,
      anual: precioAnual(o.precio_gestion),
      condicion: "Mes a mes, sin mínimo",
      puntos: [
        "Todo lo de Aparecer",
        "Tu ficha de Google, al día todos los meses",
        "Tus reseñas, respondidas",
        "Directorios y Bing Places al día",
        "Preguntas frecuentes que la IA puede leer",
      ],
      nota: "No incluye armar webs ni manejar redes.",
    },
  ];
}

/** El tercer plan es para quien quiere que le hagamos todo, dé turnos o no. No es software a medida: eso es un proyecto
 * aparte (SISTEMA_A_MEDIDA en lib/portada.ts). No tiene precio de lista: se arma y se presupuesta con cada negocio, por
 * WhatsApp. Por eso no es un `Plan`: no tiene precio, y las cuentas del primer mes, del año y de afuera no se le aplican.
 * `enLugarDelPrecio`: lo que se lee donde los otros planes muestran el precio. Acá no va ningún importe. */
export type PlanAMedida = {
  clave: "Personalizado";
  nombre: string;
  enLugarDelPrecio: string;
  paraQuien: string;
  puntos: string[];
};

export const PLAN_PERSONALIZADO: PlanAMedida = {
  clave: "Personalizado",
  nombre: "Personalizado",
  enLugarDelPrecio: "Lo armamos con vos",
  paraQuien: "Para negocios que quieren que nos ocupemos de todo. El precio lo vemos con vos.",
  puntos: [
    "Todo lo de Gestión",
    "Contenido nuevo cada mes para tu web: respuestas a lo que la gente le pregunta a la IA",
    "Si hace falta, armamos tu página web",
  ],
};

/** Mensaje que el dueño le manda a Aparecé para arrancar. */
export function textoContratar(local: string, plan?: string): string {
  return plan
    ? `Hola, vi el diagnóstico de ${local} y quiero arrancar con el plan ${plan}.`
    : `Hola, vi el diagnóstico de ${local} y quiero saber cómo seguimos.`;
}

/** Lo mismo para el plan Personalizado, que no se elige: se arma charlando. */
export function textoPersonalizado(local: string): string {
  return `Hola, vi el diagnóstico de ${local} y quiero armar un plan Personalizado.`;
}

/** Mensaje de Valentino al local, con el link al informe antes de la firma. */
export function mensajeConLink(d: Diagnostico, link: string): string {
  const texto = d.resumen?.whatsapp ?? "";
  const partes = texto.split("\n\n");
  if (partes.length < 2) return `${texto}\n\nInforme completo: ${link}`;
  const firma = partes.pop();
  return [...partes, `Informe completo: ${link}`, firma].join("\n\n");
}

export function colorNivel(nivel: Nivel): string {
  return NIVELES[nivel].color;
}

export function nombreArchivo(d: Diagnostico): string {
  const limpio = d.local
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-zA-Z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  return `Diagnostico-Aparece-${limpio || "local"}.pdf`;
}
