// Prueba del lector del CSV de «turnos que ya tenías dados» (app/reservar/_lib/csv-turnos.ts), sin navegador.
// Lo central: de una planilla con nombres y teléfonos sale solo la fecha, la hora, la duración y el profesional.
//
// Uso (desde web/, con Node 22.6 o más nuevo): node --experimental-strip-types scripts/probar-csv.mjs
import { leerCsvDeTurnos, textoDelArchivo } from "../app/reservar/_lib/csv-turnos.ts";

const PROFESIONALES = [
  { id: "paz", nombre: "Dra. Laura Paz" },
  { id: "sosa", nombre: "Dr. Martín Sosa" },
];
let fallas = 0;
function prueba(nombre, fn) {
  try {
    fn();
    console.log(`ok     ${nombre}`);
  } catch (e) {
    fallas += 1;
    console.log(`FALLA  ${nombre}\n       ${e.message}`);
  }
}
function igual(leido, esperado, que) {
  if (JSON.stringify(leido) !== JSON.stringify(esperado)) {
    throw new Error(`${que}: salió ${JSON.stringify(leido)} y se esperaba ${JSON.stringify(esperado)}`);
  }
}

prueba("de una planilla con paciente y teléfono salen solo los cuatro datos del turno", () => {
  const csv = [
    "Paciente,Teléfono,Fecha,Hora,Duración,Profesional,Motivo",
    'Juana Pérez,221 555-0101,2026-12-28,09:00,30,Dra. Laura Paz,"control, trae estudios"',
    "Carlos Gómez,221 555-0102,29/12/2026,10:30,45,sosa,limpieza",
  ].join("\n");
  const leido = leerCsvDeTurnos(csv, PROFESIONALES);
  igual(leido.turnos, [
    { dia: "2026-12-28", hora: "09:00", duracion_minutos: 30, recurso_id: "paz" },
    { dia: "2026-12-29", hora: "10:30", duracion_minutos: 45, recurso_id: "sosa" },
  ], "los turnos");
  igual(leido.filas, [2, 3], "las filas");
  const todo = JSON.stringify(leido);
  for (const prohibido of ["Juana", "Pérez", "555", "Carlos", "control", "limpieza"]) {
    if (todo.includes(prohibido)) throw new Error(`quedó «${prohibido}» en lo leído`);
  }
});

prueba("punto y coma, encabezados con otros nombres, comillas y horas como se escriben", () => {
  const csv = '\uFEFFNombre;Día;Inicio;Minutos;Quién atiende\r\n"Pérez; Juana";5/1/2027;9.30 hs;60 min;LAURA PAZ\r\n\r\nGómez;06-01-27;14;30\';Martin Sosa\r\n';
  const leido = leerCsvDeTurnos(csv, PROFESIONALES);
  igual(leido.turnos, [
    { dia: "2027-01-05", hora: "09:30", duracion_minutos: 60, recurso_id: "paz" },
    { dia: "2027-01-06", hora: "14:00", duracion_minutos: 30, recurso_id: "sosa" },
  ], "los turnos");
  igual(leido.filas, [2, 4], "las filas");
});

prueba("las filas que no se entienden se dicen con su número y sin repetir lo que decía la celda", () => {
  const csv = [
    "fecha,hora,duracion,profesional,paciente",
    "31/02/2027,09:00,30,Paz,Ana Secreta",
    "2027-01-05,9:07,30,Paz,Ana Secreta",
    "2027-01-05,09:00,33,Paz,Ana Secreta",
    "2027-01-05,09:00,30,Ana Secreta,Paz",
    "2027-01-05,09:00,30,,Ana Secreta",
    "2027-01-05,a la tarde,30,Paz,Ana Secreta",
    "2027-01-05,09:00,30,Paz,Ana Secreta",
  ].join("\n");
  const leido = leerCsvDeTurnos(csv, PROFESIONALES);
  igual(leido.turnos.length, 1, "cuántos turnos");
  igual(leido.sinLeer.map((f) => f.fila), [2, 3, 4, 5, 6, 7], "las filas sin leer");
  if (JSON.stringify(leido).includes("Secreta")) throw new Error("un motivo repite lo que decía la celda");
  if (!/5 minutos/.test(leido.sinLeer[1].motivo) || !/no coincide/.test(leido.sinLeer[3].motivo)) {
    throw new Error(`motivos: ${JSON.stringify(leido.sinLeer)}`);
  }
});

prueba("sin la columna de la fecha, la hora o la duración no se usa nada, y lo dice", () => {
  const leido = leerCsvDeTurnos("paciente,telefono,hora\nJuana,221,09:00\n", PROFESIONALES);
  igual(leido.turnos, [], "los turnos");
  if (!/la fecha/.test(leido.falla) || !/la duración/.test(leido.falla) || !/el profesional/.test(leido.falla)) {
    throw new Error(`falla: ${leido.falla}`);
  }
  if (leido.falla.includes("Juana")) throw new Error("la falla repite una celda");
  igual(leerCsvDeTurnos("", PROFESIONALES).falla, "El archivo está vacío.", "vacío");
});

prueba("con un solo profesional no hace falta la columna", () => {
  const leido = leerCsvDeTurnos("fecha,hora,minutos\n2027-01-05,09:00,30\n", PROFESIONALES.slice(0, 1));
  igual(leido.turnos, [{ dia: "2027-01-05", hora: "09:00", duracion_minutos: 30, recurso_id: "paz" }], "los turnos");
});

prueba("un CSV de Excel en Windows-1252 se lee con sus tildes", () => {
  const bytes = Uint8Array.from([..."Fecha;Hora;Duraci\u00f3n\n2027-01-05;09:00;30\n"].map((c) => c.charCodeAt(0)));
  const leido = leerCsvDeTurnos(textoDelArchivo(bytes.buffer), PROFESIONALES.slice(0, 1));
  igual(leido.turnos.length, 1, "cuántos turnos");
});

prueba("la hora de fin no se carga como la hora del turno", () => {
  // A las 10:00 quedaría tapado un horario libre, y el de verdad (9:30) se le seguiría ofreciendo a otra persona.
  const uno = leerCsvDeTurnos("Fecha;Hora de fin;Hora de comienzo;Duración\n05/01/2027;10:00;09:30;30\n", PROFESIONALES.slice(0, 1));
  igual(uno.turnos.map((t) => t.hora), ["09:30"], "con las dos columnas");
  const otro = leerCsvDeTurnos("Fecha y hora;Hora fin;Duración\n05/01/2027 09:30;10:00;30\n", PROFESIONALES.slice(0, 1));
  igual(otro.turnos, [], "sin columna de comienzo no se carga nada");
  if (!otro.falla) throw new Error("tenía que decir que falta la columna de la hora");
});

prueba("la fecha de nacimiento no se toma como la fecha del turno", () => {
  const leido = leerCsvDeTurnos("Fecha de nacimiento;Fecha turno;Hora;Duración\n01/02/1980;05/01/2027;09:30;30\n", PROFESIONALES.slice(0, 1));
  igual(leido.turnos.map((t) => t.dia), ["2027-01-05"], "el día");
  if (JSON.stringify(leido).includes("1980")) throw new Error("la fecha de nacimiento quedó en lo leído");
});

console.log(fallas ? `\n${fallas} fallaron` : "\nLector del CSV: todo bien.");
process.exit(fallas ? 1 : 0);
