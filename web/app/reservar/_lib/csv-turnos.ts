// Lee en el navegador el CSV de «turnos que ya tenías dados» (/reservar/agenda/horarios). Sin React y sin red, para
// poder probarlo solo.
//
// Del archivo se usan cuatro columnas, que se buscan por el encabezado: la fecha, la hora, la duración y el
// profesional. TODO LO DEMÁS SE DESCARTA ACÁ: el nombre de la persona, el teléfono, el motivo o lo que traiga la
// planilla no sale de esta función, ni siquiera en el texto de una falla (por eso los motivos no repiten lo que decía
// la celda). Lo que devuelve es lo único que después viaja a la API: dia, hora, duracion_minutos y recurso_id.

export type TurnoParaCargar = { dia: string; hora: string; duracion_minutos: number; recurso_id: string };
export type FilaSinLeer = { fila: number; motivo: string };
export type CsvLeido = {
  turnos: TurnoParaCargar[];
  // De qué fila del archivo salió cada turno (el encabezado es la fila 1): para decir cuál no entró.
  filas: number[];
  sinLeer: FilaSinLeer[];
  // Si el archivo entero no se pudo usar (le falta una columna, está vacío), por qué.
  falla: string | null;
};
export type Profesional = { id: string; nombre: string };

export const TOPE_DE_TURNOS = 1000;
export const TOPE_DE_BYTES = 1024 * 1024;

type Campo = "fecha" | "hora" | "duracion" | "profesional";
// Cómo se puede llamar cada columna, ya en minúscula y sin tildes. Va primero la más común.
const NOMBRES: Record<Campo, string[]> = {
  fecha: ["fecha", "dia", "date", "fecha del turno", "dia del turno", "fecha turno", "dia turno"],
  hora: ["hora", "inicio", "hora de inicio", "hora inicio", "hora del turno", "hora turno", "hora de comienzo", "hora comienzo", "horario", "desde",
    "comienzo", "empieza", "time"],
  duracion: ["duracion", "minutos", "duracion minutos", "duracion en minutos", "duracion min", "min", "dura", "tiempo"],
  profesional: ["profesional", "quien", "quien atiende", "doctor", "doctora", "dr", "dra", "medico", "medica", "odontologo",
    "odontologa", "especialista", "atiende", "con", "recurso", "agenda", "prestador"],
};
const TITULOS = /\b(dra|dr|doctora|doctor|lic|licenciada|licenciado|od|odontologa|odontologo)\b\.?/g;

// En minúscula, sin tildes y con un solo espacio entre palabras.
function llano(texto: string): string {
  return texto
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9ñ]+/g, " ")
    .trim();
}

const sinTitulo = (nombre: string) => llano(llano(nombre).replace(TITULOS, " "));

// Los bytes del archivo, como texto. Excel en castellano suele guardar el CSV en Windows-1252: si no es UTF-8 válido,
// se lee así, para que «Duración» no llegue rota.
export function textoDelArchivo(bytes: ArrayBuffer): string {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder("windows-1252").decode(bytes);
  }
}

// Las celdas de un CSV, con comillas (y comillas dobles adentro) y saltos de línea dentro de una celda.
function celdas(texto: string, separador: string): string[][] {
  const filas: string[][] = [];
  let fila: string[] = [];
  let celda = "";
  let entreComillas = false;
  for (let i = 0; i < texto.length; i++) {
    const c = texto[i];
    if (entreComillas) {
      if (c === '"' && texto[i + 1] === '"') {
        celda += '"';
        i++;
      } else if (c === '"') entreComillas = false;
      else celda += c;
    } else if (c === '"' && celda === "") entreComillas = true;
    else if (c === separador) {
      fila.push(celda);
      celda = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && texto[i + 1] === "\n") i++;
      fila.push(celda);
      filas.push(fila);
      fila = [];
      celda = "";
    } else celda += c;
  }
  if (celda !== "" || fila.length) {
    fila.push(celda);
    filas.push(fila);
  }
  return filas;
}

// Coma, punto y coma o tabulador: el que más aparece en el encabezado.
function separadorDe(texto: string): string {
  const encabezado = texto.split(/\r?\n/, 1)[0] ?? "";
  const cuenta = (s: string) => encabezado.split(s).length - 1;
  return [";", "\t", ","].reduce((mejor, s) => (cuenta(s) > cuenta(mejor) ? s : mejor), ",");
}

// Columnas que empiezan como la fecha o la hora del turno y son otra cosa: «Hora de fin» cargaría el turno a la hora en
// que termina (y la hora de verdad se seguiría ofreciendo), y «Fecha de nacimiento» es un dato de la persona.
const NO_ES_DEL_COMIENZO =
  /\b(fin|final|finaliza|finalizacion|hasta|termina|termino|cierre|salida|egreso|nac|nacimiento|alta|carga|creacion|registro|emision|aviso|pago)\b/;

// En qué columna está cada cosa. Primero el nombre exacto; si no, una columna que empiece con ese nombre.
function columnas(encabezado: string[]): Record<Campo, number> {
  const llanos = encabezado.map(llano);
  const buscar = (campo: Campo): number => {
    for (const nombre of NOMBRES[campo]) {
      const i = llanos.indexOf(nombre);
      if (i >= 0) return i;
    }
    for (const nombre of NOMBRES[campo]) {
      const i = llanos.findIndex((c) => c.startsWith(`${nombre} `) && !NO_ES_DEL_COMIENZO.test(c));
      if (i >= 0) return i;
    }
    return -1;
  };
  const fecha = buscar("fecha");
  const hora = buscar("hora");
  return { fecha, hora: hora === fecha ? -1 : hora, duracion: buscar("duracion"), profesional: buscar("profesional") };
}

const dosCifras = (n: number) => String(n).padStart(2, "0");

// AAAA-MM-DD o DD/MM/AAAA (también con guiones o puntos, y con el año en dos cifras). null si no es una fecha.
function fechaDe(celda: string): string | null {
  const texto = celda.trim().split(/[ T]/)[0];
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(texto);
  let partes: [number, number, number] | null = m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null;
  if (!partes) {
    m = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})$/.exec(texto);
    if (m) partes = [m[3].length === 2 ? 2000 + Number(m[3]) : Number(m[3]), Number(m[2]), Number(m[1])];
  }
  if (!partes) return null;
  const [anio, mes, dia] = partes;
  const fecha = new Date(Date.UTC(anio, mes - 1, dia));
  if (fecha.getUTCFullYear() !== anio || fecha.getUTCMonth() !== mes - 1 || fecha.getUTCDate() !== dia) return null;
  return `${anio}-${dosCifras(mes)}-${dosCifras(dia)}`;
}

// «9:30», «09.30 hs», «9 hs», «14:00:00». null si no es una hora.
function horaDe(celda: string): string | null {
  const m = /^(\d{1,2})(?:[:.](\d{2}))?(?::\d{2})?\s*(?:hs?|hrs|horas)?\.?$/i.exec(celda.trim());
  if (!m) return null;
  const [h, min] = [Number(m[1]), Number(m[2] ?? 0)];
  return h > 23 || min > 59 ? null : `${dosCifras(h)}:${dosCifras(min)}`;
}

// «30», «45 min», «60'». null si no es un número entero de minutos.
function minutosDe(celda: string): number | null {
  const m = /^(\d{1,3})\s*(?:min|mins|minutos|m|')?\.?$/i.exec(celda.trim());
  return m ? Number(m[1]) : null;
}

// A quién corresponde ese nombre: igual (sin tildes, mayúsculas ni «Dra.»), o el único que lo contiene. Lo usa también
// «Pasame tu horario», para saber a quién va cada horario del borrador.
export function recursoDe(celda: string, profesionales: Profesional[]): string | null {
  const buscado = sinTitulo(celda);
  if (!buscado) return null;
  const iguales = profesionales.filter((p) => sinTitulo(p.nombre) === buscado);
  if (iguales.length === 1) return iguales[0].id;
  if (iguales.length > 1) return null;
  const parecidos = profesionales.filter((p) => {
    const suyo = ` ${sinTitulo(p.nombre)} `;
    return suyo.includes(` ${buscado} `) || ` ${buscado} `.includes(suyo);
  });
  return parecidos.length === 1 ? parecidos[0].id : null;
}

const VACIO: CsvLeido = { turnos: [], filas: [], sinLeer: [], falla: null };

export function leerCsvDeTurnos(texto: string, profesionales: Profesional[]): CsvLeido {
  const limpio = texto.replace(/^\uFEFF/, "");
  const filas = celdas(limpio, separadorDe(limpio));
  // El encabezado es la primera fila con algo escrito.
  const primera = filas.findIndex((f) => f.some((c) => c.trim() !== ""));
  if (primera < 0) return { ...VACIO, falla: "El archivo está vacío." };
  const donde = columnas(filas[primera]);
  const faltan = [
    donde.fecha < 0 && "la fecha («fecha» o «día»)",
    donde.hora < 0 && "la hora («hora» o «inicio»)",
    donde.duracion < 0 && "la duración en minutos («duración» o «minutos»)",
    donde.profesional < 0 && profesionales.length !== 1 && "el profesional («profesional»)",
  ].filter(Boolean);
  if (faltan.length) {
    return {
      ...VACIO,
      falla: `No encontramos ${faltan.length === 1 ? "la columna de" : "las columnas de"} ${faltan.join(", ")}. La primera fila del archivo tiene que decir qué es cada columna.`,
    };
  }
  const leido: CsvLeido = { turnos: [], filas: [], sinLeer: [], falla: null };
  for (let i = primera + 1; i < filas.length; i++) {
    const fila = filas[i];
    if (!fila.some((c) => c.trim() !== "")) continue;
    const numero = i + 1;
    const dia = fechaDe(fila[donde.fecha] ?? "");
    const hora = horaDe(fila[donde.hora] ?? "");
    const duracion = minutosDe(fila[donde.duracion] ?? "");
    const recurso =
      donde.profesional < 0 ? profesionales[0].id : recursoDe(fila[donde.profesional] ?? "", profesionales);
    let motivo: string | null = null;
    if (!dia) motivo = "la fecha no se entiende: va como 2026-12-28 o 28/12/2026.";
    else if (!hora) motivo = "la hora no se entiende: va como 9:30.";
    else if (Number(hora.slice(3)) % 5) motivo = "la hora tiene que ir de a 5 minutos (9:00, 9:05, 9:10…).";
    else if (duracion === null) motivo = "la duración no se entiende: va en minutos, por ejemplo 30.";
    else if (duracion <= 0 || duracion > 720 || duracion % 5) motivo = "la duración va de a 5 minutos, hasta 12 horas.";
    else if (!recurso)
      motivo =
        (fila[donde.profesional] ?? "").trim() === ""
          ? "falta el profesional."
          : "el profesional no coincide con ninguno de los que atienden en el negocio.";
    if (motivo || !dia || !hora || duracion === null || !recurso) {
      leido.sinLeer.push({ fila: numero, motivo: motivo ?? "no se pudo leer." });
      continue;
    }
    if (leido.turnos.length >= TOPE_DE_TURNOS) {
      return { ...VACIO, falla: `El archivo tiene más de ${TOPE_DE_TURNOS} turnos: partilo en varios y cargalos de a uno.` };
    }
    // Solo esto sale de acá: las demás columnas de la fila se quedan sin leer.
    leido.turnos.push({ dia, hora, duracion_minutos: duracion, recurso_id: recurso });
    leido.filas.push(numero);
  }
  if (!leido.turnos.length && !leido.sinLeer.length) return { ...VACIO, falla: "El archivo no tiene ningún turno: solo el encabezado." };
  return leido;
}
