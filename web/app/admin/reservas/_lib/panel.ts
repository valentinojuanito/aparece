import { API_RESERVAS, claveFrenada, nadaSiSeMuda } from "../../../reservar/_lib/api";

// El cliente del panel de reservas: manda la clave (X-Clave) solo a /api/reservas/admin y la guarda solo en
// sessionStorage (se borra al cerrar la pestaña). Nunca va en la dirección ni en localStorage.

const GUARDADA = "aparece-panel-reservas-clave";
const BORRADOR = "aparece-panel-reservas-borrador";

export class FallaDelPanel extends Error {
  constructor(
    public estado: number,
    mensaje: string,
    public frenada = false,
  ) {
    super(mensaje);
  }
}

export async function pedir<T>(
  clave: string,
  ruta: string,
  metodo: "GET" | "POST" | "PUT" | "DELETE" = "GET",
  cuerpo?: unknown,
): Promise<T> {
  await nadaSiSeMuda();
  let r: Response;
  try {
    r = await fetch(`${API_RESERVAS}/api/reservas/admin${ruta}`, {
      method: metodo,
      headers: { "X-Clave": clave, ...(cuerpo === undefined ? {} : { "Content-Type": "application/json" }) },
      body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
      cache: "no-store",
      credentials: "omit",
      referrerPolicy: "no-referrer",
    });
  } catch {
    throw new FallaDelPanel(0, "No pudimos conectarnos. Revisá la conexión y probá de nuevo: lo que cargaste sigue acá.");
  }
  if (!r.ok) {
    let mensaje = "No pudimos completar el pedido. Probá de nuevo en un minuto.";
    try {
      const datos = await r.json();
      if (typeof datos?.detail === "string") mensaje = datos.detail;
    } catch {
      // sin cuerpo legible
    }
    throw new FallaDelPanel(r.status, mensaje, claveFrenada(r));
  }
  return (await r.json()) as T;
}

function leer(nombre: string): string {
  try {
    return window.sessionStorage.getItem(nombre) ?? "";
  } catch {
    return "";
  }
}

function guardar(nombre: string, valor: string) {
  try {
    if (valor) window.sessionStorage.setItem(nombre, valor);
    else window.sessionStorage.removeItem(nombre);
  } catch {
    // queda en memoria mientras dure la página
  }
}

export const claveGuardada = () => leer(GUARDADA);
export const guardarClave = (clave: string) => guardar(GUARDADA, clave);

// El alta a medio cargar: si el celular recarga la página en el medio de la charla, no se pierde.
export function borradorGuardado(): Formulario | null {
  try {
    const borrador = JSON.parse(leer(BORRADOR) || "null") as Formulario | null;
    // Uno de una versión anterior puede no tener los campos nuevos.
    return borrador && { ...formularioVacio(), ...borrador };
  } catch {
    return null;
  }
}
export const guardarBorrador = (f: Formulario | null) => guardar(BORRADOR, f ? JSON.stringify(f) : "");

// --- Lo que devuelve y recibe la API (api/app/reservas/alta.py) ---

export type Tramo = { dia: number; desde: string; hasta: string };
// A qué hora hay alguien para atender el teléfono: solo para el resumen semanal.
export type Mostrador = { desde: string; hasta: string; dias: number[] };
export type Ficha = {
  negocio_id: string;
  nombre: string;
  rubro: string;
  zona: string;
  direccion: string | null;
  direccion_publica: boolean;
  telefono: string | null;
  email: string | null;
  faltas_de_cada_10?: number | null;
  mostrador?: Mostrador;
  activo: boolean;
  prueba: boolean;
  // Falta en una API que todavía no publicó la versión nueva.
  atiende_feriados?: boolean;
  mp_conectado: boolean;
  tiene_link: boolean;
  profesionales: { id: string | null; nombre: string; horario: Tramo[] }[];
  servicios: { id: string | null; nombre: string; duracion_minutos: number; precio: number | null; sena: number }[];
  cierres: { id: string; desde: string; hasta: string }[];
  avisos: string[];
  // En qué está su turnera (api/app/reservas/turnera.py): hasta «aprobada» no se ofrece ningún horario. Faltan en una
  // API que todavía no publicó la versión nueva: entonces es como siempre, aprobada.
  turnera_estado?: EstadoDeLaTurnera;
  grilla_minutos?: number;
};
export type EstadoDeLaTurnera = "borrador" | "para_revisar" | "aprobada";
// La turnera de ejemplo de un rubro (api/app/reservas/turnera_base.py): un punto de partida, sin precios ni señas.
export type TurneraDeBase = {
  rubro: string;
  de_ejemplo: boolean;
  grilla_minutos: number;
  horario: Tramo[];
  servicios: { nombre: string; duracion_minutos: number; precio: null; sena: number }[];
  aviso: string;
};
export type NegocioDelPanel = {
  negocio_id: string;
  nombre: string;
  zona: string;
  activo: boolean;
  prueba: boolean;
  mp_conectado: boolean;
};

// --- El formulario: todo texto, como se escribe ---

export type Rato = { desde: string; hasta: string };
export type Semana = Rato[][]; // de lunes (0) a domingo (6); un día sin ratos está cerrado
export type Formulario = {
  // En la edición, el id del negocio: no se cambia. En un alta, null.
  editando: string | null;
  id: string;
  idAMano: boolean;
  nombre: string;
  rubro: string;
  zona: string;
  direccion: string;
  direccionPublica: boolean;
  telefono: string;
  email: string;
  // Cuántos faltan de cada 10, según el dueño: "0" a "10", o "" si no lo dijo.
  faltas: string;
  // De Aparecé, para probar: sus números quedan aparte.
  prueba: boolean;
  // Con false no se ofrecen turnos en los feriados nacionales, salvo los que el dueño abra desde su agenda.
  atiendeFeriados: boolean;
  mostrador: Mostrador;
  servicios: { id: string | null; nombre: string; duracion: string; precio: string; sena: string }[];
  profesionales: { id: string | null; nombre: string; semana: Semana }[];
  mismoHorario: boolean;
  cierres: { id: string | null; desde: string; hasta: string }[];
  quitarCierres: string[];
  // true: la turnera es de ejemplo y el negocio no ofrece turnos hasta que el dueño la confirme y Aparecé la apruebe.
  // null: no se dijo nada (en una edición, queda como está).
  turneraDeEjemplo: boolean | null;
  // En una edición, en qué está la turnera del negocio. En un alta, null.
  turneraEstado: EstadoDeLaTurnera | null;
  // Cada cuántos minutos puede empezar un turno. null: lo que tenga el negocio (30 en uno nuevo).
  grilla: number | null;
  // El aviso de la turnera de ejemplo que se cargó, para tenerlo a la vista mientras se corrige. Vacío si no se cargó.
  avisoDeEjemplo: string;
};

const semanaVacia = (): Semana => Array.from({ length: 7 }, () => []);

export const servicioVacio = () => ({ id: null, nombre: "", duracion: "30", precio: "", sena: "" });

export const formularioVacio = (): Formulario => ({
  editando: null,
  id: "",
  idAMano: false,
  nombre: "",
  rubro: "",
  zona: "",
  direccion: "",
  direccionPublica: true,
  telefono: "",
  email: "",
  faltas: "",
  prueba: false,
  atiendeFeriados: false,
  mostrador: { desde: "09:00", hasta: "19:00", dias: [0, 1, 2, 3, 4] },
  servicios: [servicioVacio()],
  profesionales: [{ id: null, nombre: "", semana: semanaVacia() }],
  mismoHorario: true,
  cierres: [],
  quitarCierres: [],
  turneraDeEjemplo: null,
  turneraEstado: null,
  grilla: null,
  avisoDeEjemplo: "",
});

// La medianoche del final del día es «24:00» en la API y «00:00» en un campo de hora.
const aCampo = (hora: string) => (hora === "24:00" ? "00:00" : hora);
const deCampo = (hora: string) => (hora === "00:00" ? "24:00" : hora);

export function deLaFicha(f: Ficha): Formulario {
  const profesionales = f.profesionales.map((p) => {
    const semana = semanaVacia();
    for (const t of p.horario) semana[t.dia].push({ desde: t.desde, hasta: aCampo(t.hasta) });
    // Si atiende una sola persona y no se cargó quién, se llama como el negocio (paraLaApi): se muestra vacío, así sigue
    // al nombre del negocio cuando se corrige.
    const nombre = f.profesionales.length === 1 && p.nombre === f.nombre ? "" : p.nombre;
    return { id: p.id, nombre, semana };
  });
  const primera = JSON.stringify(profesionales[0]?.semana);
  return {
    ...formularioVacio(),
    editando: f.negocio_id,
    id: f.negocio_id,
    idAMano: true,
    nombre: f.nombre,
    rubro: f.rubro,
    zona: f.zona,
    direccion: f.direccion ?? "",
    direccionPublica: f.direccion_publica,
    telefono: f.telefono ?? "",
    email: f.email ?? "",
    faltas: f.faltas_de_cada_10 == null ? "" : String(f.faltas_de_cada_10),
    prueba: f.prueba,
    atiendeFeriados: f.atiende_feriados ?? false,
    mostrador: f.mostrador
      ? { ...f.mostrador, hasta: aCampo(f.mostrador.hasta) }
      : formularioVacio().mostrador,
    servicios: f.servicios.map((s) => ({
      id: s.id,
      nombre: s.nombre,
      duracion: String(s.duracion_minutos),
      precio: s.precio === null ? "" : String(s.precio),
      sena: s.sena ? String(s.sena) : "",
    })),
    profesionales: profesionales.length ? profesionales : formularioVacio().profesionales,
    mismoHorario: profesionales.every((p) => JSON.stringify(p.semana) === primera),
    cierres: f.cierres,
    turneraEstado: f.turnera_estado ?? "aprobada",
    grilla: f.grilla_minutos ?? null,
  };
}

// «20.000» o «$ 20000» → 20000. Vacío, null. Lo que no es un número entero, NaN: el punto vale solo para los miles
// («5000.00» no es quinientos mil).
export function plata(texto: string): number | null {
  const limpio = texto.replace(/[$\s]/g, "");
  if (!limpio) return null;
  return /^(\d{1,9}|\d{1,3}(\.\d{3}){1,2})$/.test(limpio) ? Number(limpio.replaceAll(".", "")) : NaN;
}

export const DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];

// Qué falta en cada paso, en palabras. La API vuelve a mirar todo: esto es para no llegar al final con algo vacío.
// ¿La casilla «Es una turnera de ejemplo» está tildada? Lo que se dijo; si no se dijo nada, lo que tiene el negocio.
export const esDeEjemplo = (f: Formulario): boolean =>
  f.turneraDeEjemplo ?? (f.turneraEstado !== null && f.turneraEstado !== "aprobada");

// Todavía no hay ningún servicio ni ningún horario escrito: cargar la turnera de ejemplo no pisa nada.
export const sinTurnera = (f: Formulario): boolean =>
  f.servicios.every((s) => !s.nombre.trim()) && f.profesionales.every((p) => p.semana.every((ratos) => !ratos.length));

export function loQueFalta(f: Formulario, paso: number): string | null {
  if (paso === 1) {
    if (!f.nombre.trim()) return "Falta el nombre del negocio.";
    if (!f.rubro) return "Elegí el rubro.";
    if (!f.zona.trim()) return "Falta la zona (barrio o ciudad).";
    if (!f.email.trim()) return "Falta el mail del dueño: ahí le llegan los avisos.";
    if (!f.editando && f.id && !/^[a-z0-9]+(-[a-z0-9]+)*$/.test(f.id))
      return "El nombre del link lleva solo minúsculas sin acento, números y guiones.";
    return null;
  }
  if (paso === 2) {
    if (!f.servicios.length) return "Cargá al menos un servicio.";
    for (const s of f.servicios) {
      if (!s.nombre.trim()) return "A un servicio le falta el nombre.";
      const precio = plata(s.precio);
      const sena = plata(s.sena);
      if (Number.isNaN(precio) || Number.isNaN(sena))
        return `En «${s.nombre}», el precio y la seña van en pesos, sin centavos: por ejemplo, 20.000.`;
      if (precio !== null && (sena ?? 0) > precio) return `En «${s.nombre}», la seña es más que el precio.`;
    }
    if (f.profesionales.length > 1 && f.profesionales.some((p) => !p.nombre.trim()))
      return "A un profesional le falta el nombre.";
    return null;
  }
  for (const p of f.mismoHorario ? f.profesionales.slice(0, 1) : f.profesionales) {
    const de = f.mismoHorario || f.profesionales.length === 1 ? "" : ` de ${p.nombre}`;
    if (p.semana.every((ratos) => !ratos.length)) return `Marcá al menos un día de atención${de}.`;
    for (const [dia, ratos] of p.semana.entries()) {
      for (const r of ratos) {
        if (!r.desde || !r.hasta) return `Falta una hora en el ${DIAS[dia].toLowerCase()}${de}.`;
        if (r.desde >= deCampo(r.hasta)) return `En el ${DIAS[dia].toLowerCase()}${de}, el horario termina antes de empezar.`;
      }
    }
  }
  const m = f.mostrador;
  if (!m.dias.length) return "Marcá al menos un día en el horario del mostrador.";
  if (!m.desde || !m.hasta || m.desde >= deCampo(m.hasta)) return "Revisá las horas del mostrador.";
  if (f.cierres.some((c) => !c.desde)) return "A un cierre le falta la fecha.";
  return null;
}

export function paraLaApi(f: Formulario) {
  const datos = {
    nombre: f.nombre.trim(),
    rubro: f.rubro,
    zona: f.zona.trim(),
    direccion: f.direccion.trim() || null,
    direccion_publica: f.direccionPublica,
    telefono: f.telefono.trim() || null,
    email: f.email.trim(),
    faltas_de_cada_10: f.faltas === "" ? null : Number(f.faltas),
    prueba: f.prueba,
    atiende_feriados: f.atiendeFeriados,
    mostrador: { ...f.mostrador, hasta: deCampo(f.mostrador.hasta) },
    servicios: f.servicios.map((s) => ({
      id: s.id,
      nombre: s.nombre.trim(),
      duracion_minutos: Number(s.duracion),
      precio: plata(s.precio),
      sena: plata(s.sena) ?? 0,
    })),
    profesionales: f.profesionales.map((p) => ({
      id: p.id,
      // Si atiende una sola persona y no se cargó quién, el turno es «con» el negocio.
      nombre: p.nombre.trim() || f.nombre.trim(),
      horario: (f.mismoHorario ? f.profesionales[0] : p).semana.flatMap((ratos, dia) =>
        ratos.map((r) => ({ dia, desde: r.desde, hasta: deCampo(r.hasta) })),
      ),
    })),
    cierres: f.cierres.filter((c) => !c.id).map((c) => ({ desde: c.desde, hasta: c.hasta || c.desde })),
    // Solo si se dijo algo: una API que todavía no publicó la turnera no acepta campos que no conoce.
    ...(f.turneraDeEjemplo === null ? {} : { turnera_de_ejemplo: f.turneraDeEjemplo }),
    ...(f.grilla === null ? {} : { grilla_minutos: f.grilla }),
  };
  return f.editando ? { ...datos, quitar_cierres: f.quitarCierres } : { ...datos, id: f.id || null };
}

// --- Ficha y política (api/app/reservas/ficha.py): barrio, ubicación, matrícula, coberturas, política y preguntas ---

export type Opcion = { id: string; nombre: string };
export type ListasDeFicha = { localidades: (Opcion & { barrios: Opcion[] })[]; coberturas: Opcion[] };
export type DatosDePolitica = { horas_aviso: number; sena_descuenta: boolean; tolerancia_minutos: number | null };
export type Pregunta = { pregunta: string; respuesta: string };
export type FichaDeConfianza = {
  negocio_id: string;
  nombre: string;
  demo: boolean;
  prueba: boolean;
  localidad: string | null;
  barrio: string | null;
  lat: number | null;
  lng: number | null;
  matricula: string | null;
  // La cambia solo Aparecé, con su botón: no es un campo de la ficha.
  matricula_verificada: boolean;
  coberturas: string[];
  politica: DatosDePolitica | null;
  politica_version: number;
  politica_texto: string;
  preguntas: Pregunta[];
};

export const PREGUNTAS_MAXIMAS = 5;
// Los negocios de demostración no salen en la lista del alta, pero su ficha se carga igual, para mostrar cómo queda.
export const NEGOCIOS_DEMO = [
  { negocio_id: "consultorio-demo", nombre: "Consultorio Demo" },
  { negocio_id: "estetica-demo", nombre: "Estética Demo" },
  { negocio_id: "dental-demo", nombre: "Dental Palermo Demo" },
  { negocio_id: "sonrisas-demo", nombre: "Sonrisas Belgrano Demo" },
];

export type FormularioDeFicha = {
  localidad: string;
  barrio: string;
  lat: string;
  lng: string;
  matricula: string;
  coberturas: string[];
  // Vacío mientras no se cargue una política: sin horas de aviso, no se manda ninguna.
  horasAviso: string;
  senaDescuenta: boolean;
  tolerancia: string;
  preguntas: Pregunta[];
};

export const deLaFichaDeConfianza = (f: FichaDeConfianza): FormularioDeFicha => ({
  localidad: f.localidad ?? "",
  barrio: f.barrio ?? "",
  lat: f.lat === null ? "" : String(f.lat),
  lng: f.lng === null ? "" : String(f.lng),
  matricula: f.matricula ?? "",
  coberturas: f.coberturas,
  horasAviso: f.politica ? String(f.politica.horas_aviso) : "",
  senaDescuenta: f.politica ? f.politica.sena_descuenta : true,
  tolerancia: f.politica?.tolerancia_minutos == null ? "" : String(f.politica.tolerancia_minutos),
  preguntas: f.preguntas,
});

// «-34,921» o «-34.921» → -34.921. Vacío, null. Lo que no es un número, NaN.
function coordenada(texto: string): number | null {
  const limpio = texto.trim().replace(",", ".");
  if (!limpio) return null;
  return /^-?\d{1,3}(\.\d+)?$/.test(limpio) ? Number(limpio) : NaN;
}

const entero = (texto: string): number | null => (/^\d{1,4}$/.test(texto.trim()) ? Number(texto.trim()) : null);

// Qué falta, en palabras. La API vuelve a mirar todo.
export function loQueFaltaEnLaFicha(f: FormularioDeFicha): string | null {
  const lat = coordenada(f.lat);
  const lng = coordenada(f.lng);
  if (Number.isNaN(lat) || Number.isNaN(lng)) return "La latitud y la longitud son números, por ejemplo -34.921 y -57.954.";
  if ((lat === null) !== (lng === null)) return "La ubicación va con latitud y longitud, o sin ninguna de las dos.";
  if (f.horasAviso.trim() === "") {
    if (f.tolerancia.trim()) return "Para cargar la tolerancia, cargá también las horas de aviso de la política.";
  } else {
    const horas = entero(f.horasAviso);
    if (horas === null || horas > 720) return "Las horas de aviso van en un número de 0 a 720.";
    if (f.tolerancia.trim() && (entero(f.tolerancia) === null || entero(f.tolerancia)! > 180))
      return "La tolerancia va en minutos, de 0 a 180.";
  }
  for (const [i, p] of f.preguntas.entries()) {
    if (!p.pregunta.trim() || !p.respuesta.trim())
      return `A la pregunta ${i + 1} le falta ${p.pregunta.trim() ? "la respuesta" : "el texto"}: completala o quitala.`;
  }
  return null;
}

export function fichaParaLaApi(f: FormularioDeFicha) {
  return {
    localidad: f.localidad || null,
    barrio: f.barrio || null,
    lat: coordenada(f.lat),
    lng: coordenada(f.lng),
    matricula: f.matricula.trim() || null,
    coberturas: f.coberturas,
    // Sin horas de aviso no va política: la API deja la que estaba (una cargada no se borra).
    politica:
      f.horasAviso.trim() === ""
        ? null
        : {
            horas_aviso: Number(f.horasAviso.trim()),
            sena_descuenta: f.senaDescuenta,
            tolerancia_minutos: f.tolerancia.trim() === "" ? null : Number(f.tolerancia.trim()),
          },
    preguntas: f.preguntas.map((p) => ({ pregunta: p.pregunta.trim(), respuesta: p.respuesta.trim() })),
  };
}
