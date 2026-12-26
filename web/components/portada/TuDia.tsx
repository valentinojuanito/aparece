"use client";

// «Tu día entero en una pantalla»: la agenda del dueño, grande, con la ficha del turno al costado (abajo en el celular).
// Se demuestra sola mientras se ve. Al primer toque (o cuando entra el foco del teclado) se queda quieta y manda la
// persona: tocar un horario libre lo ocupa, tocar un turno abre su ficha y un horario ocupado se puede volver a ofrecer.
// Es una demostración con los datos del Consultorio Demo, y lo dice: no llama a la API, no abre WhatsApp y no guarda
// nada. Solo muestra lo que la agenda ya hace.
import { useReducer, useRef } from "react";
import { QUIETO, useConsulta, useReloj } from "./movimiento";

type Turno = { servicio: string; paciente: string; origen: string };
/** Lo que hay en un horario. Si no hay nada, está libre y se ofrece. «ocupado»: el dueño lo dio por teléfono. */
type Casilla = Turno | "ocupado";
type Marca = "Vino" | "Faltó";
type Estado = {
  dia: Record<string, Casilla>;
  /** El horario de la ficha: la hora y la letra del profesional («10:00a»). */
  elegido: string;
  marcas: Record<string, Marca>;
  /** El turno que muestra el recordatorio de WhatsApp. */
  aviso: string;
  paso: number;
  /** El próximo paso de la demostración. */
  demo: number;
  /** Ya la tocó alguien: no se mueve más sola. */
  tocada: boolean;
};

const DIA = "Miércoles 6 de enero";
const HORAS = ["09:00", "10:00", "11:00", "12:00", "15:00"];
const PROFESIONALES = [
  { letra: "a", nombre: "Dra. Ana", con: "la Dra. Ana" },
  { letra: "b", nombre: "Dr. Luis", con: "el Dr. Luis" },
];
const turno = (servicio: string, paciente: string, origen: string): Turno => ({ servicio, paciente, origen });
const BASE: Record<string, Casilla> = {
  "09:00a": turno("Limpieza", "M.", "Instagram"),
  "10:00a": turno("Limpieza", "L.", "Link"),
  "10:00b": turno("Consulta", "P.", "Claude"),
  "11:00b": turno("Consulta", "J.", "QR"),
  "12:00a": "ocupado",
  "15:00a": turno("Control", "S.", "WhatsApp"),
};
const INICIAL: Estado = { dia: BASE, elegido: "10:00a", marcas: {}, aviso: "", paso: 0, demo: 1, tocada: false };

const PASOS = ["Ves quién viene y de dónde llegó", "Ocupás un horario", "Recordás por WhatsApp", "Marcás si vino o faltó"];

/** Lo que la agenda muestra sola, en orden y en ronda. El primero la deja como al principio. */
const DEMO: ((e: Estado) => Partial<Estado>)[] = [
  () => ({ dia: BASE, marcas: {}, aviso: "", elegido: "10:00a", paso: 0 }),
  () => ({ elegido: "10:00b", paso: 0 }),
  (e) => ({ elegido: "11:00a", paso: 1, dia: { ...e.dia, "11:00a": "ocupado" } }),
  () => ({ elegido: "10:00a", paso: 2, aviso: "10:00a" }),
  (e) => ({ elegido: "09:00a", paso: 3, aviso: "", marcas: { ...e.marcas, "09:00a": "Vino" } }),
  (e) => ({ elegido: "11:00b", paso: 3, marcas: { ...e.marcas, "11:00b": "Faltó" } }),
];
/** Lo que muestra cada uno de los cuatro botones de arriba. El primero, además, vuelve a empezar: deja el día como
 * al principio, a propósito, para que siempre haya una forma de volver atrás. */
const AL_ELEGIR_PASO: ((e: Estado) => Partial<Estado>)[] = [
  DEMO[0],
  (e) => ({ elegido: "15:00b", paso: 1, aviso: "", dia: { ...e.dia, "15:00b": "ocupado" } }),
  DEMO[3],
  DEMO[5],
];

type Accion =
  | { tipo: "demo" }
  | { tipo: "frenar" }
  | { tipo: "paso"; paso: number }
  | { tipo: "casilla"; id: string }
  | { tipo: "recordar" }
  | { tipo: "ofrecer" }
  | { tipo: "marcar"; marca: Marca };

function reducir(e: Estado, a: Accion): Estado {
  if (a.tipo === "demo") return e.tocada ? e : { ...e, ...DEMO[e.demo % DEMO.length](e), demo: e.demo + 1 };
  const con = (cambio: Partial<Estado>): Estado => ({ ...e, ...cambio, tocada: true });
  switch (a.tipo) {
    case "frenar":
      return e.tocada ? e : con({});
    case "paso":
      return con(AL_ELEGIR_PASO[a.paso](e));
    case "casilla": {
      const hay = e.dia[a.id];
      if (!hay) return con({ dia: { ...e.dia, [a.id]: "ocupado" }, elegido: a.id, paso: 1, aviso: "" });
      return con({ elegido: a.id, paso: hay === "ocupado" ? 1 : 0, aviso: "" });
    }
    // «Recordar», «Vino» y «Faltó» se sacan tocándolos de nuevo.
    case "recordar":
      return con({ aviso: e.aviso === e.elegido ? "" : e.elegido, paso: 2 });
    case "ofrecer": {
      const dia = { ...e.dia };
      delete dia[e.elegido];
      return con({ dia });
    }
    case "marcar": {
      const marcas = { ...e.marcas, [e.elegido]: a.marca };
      if (e.marcas[e.elegido] === a.marca) delete marcas[e.elegido];
      return con({ marcas, paso: 3, aviso: "" });
    }
  }
}

const NOTA_WHATSAPP = "Se abre tu WhatsApp con el mensaje escrito. Lo mandás vos, desde tu número.";
const recordatorio = (hora: string, con: string) =>
  `Hola. Te recordamos tu turno en Consultorio Demo: ${DIA.toLowerCase()}, ${hora}, con ${con}.`;

export function TuDia() {
  const [e, hacer] = useReducer(reducir, INICIAL);
  const quieto = useConsulta(QUIETO);
  const agenda = useRef<HTMLDivElement>(null);
  const ficha = useRef<HTMLDivElement>(null);

  useReloj(agenda, !quieto && !e.tocada, 2200, () => hacer({ tipo: "demo" }));

  /** Lo que hace la persona. En el celular la ficha queda abajo de la agenda: al tocar un horario se trae a la vista,
   * para que vea qué pasó. Con los pasos de arriba no: la página se correría y los taparía. */
  const tocar = (a: Accion) => {
    hacer(a);
    if (a.tipo !== "paso") ficha.current?.scrollIntoView({ block: "nearest", behavior: quieto ? "auto" : "smooth" });
  };

  const casillas = Object.values(e.dia);
  const turnos = casillas.filter((c) => c !== "ocupado").length;
  const ocupados = casillas.length - turnos;

  const hora = e.elegido.slice(0, 5);
  const profesional = PROFESIONALES.find((p) => p.letra === e.elegido[5]) ?? PROFESIONALES[0];
  const elegida = e.dia[e.elegido];
  const esTurno = !!elegida && elegida !== "ocupado";
  const marca = e.marcas[e.elegido];
  const conAviso = esTurno && e.aviso === e.elegido;
  const nota = conAviso
    ? NOTA_WHATSAPP
    : !esTurno
      ? ""
      : marca
        ? "Así sabés cuántos turnos se pierden de verdad."
        : e.paso === 0
          ? "Instagram, QR, WhatsApp o una IA. Los turnos nuevos entran solos."
          : "";

  return (
    // Con el teclado, la agenda se queda quieta apenas entra el foco: nada cambia debajo de quien la está recorriendo.
    <div onFocusCapture={() => hacer({ tipo: "frenar" })}>
      <h2 id="agenda-titulo" className="p-ag-h2">
        Tu día entero en una pantalla.
      </h2>

      <div className="p-ag-pasos">
        {PASOS.map((titulo, i) => (
          <button key={titulo} type="button" className="p-paso" aria-pressed={i === e.paso} onClick={() => tocar({ tipo: "paso", paso: i })}>
            {titulo}
          </button>
        ))}
      </div>

      <div ref={agenda} className="p-ag" data-demo={e.tocada ? "quieta" : "sola"}>
        <div className="p-ag-dia">
          <div className="p-ag-cabeza">
            <p className="p-ag-fecha">{DIA}</p>
            <p className="p-ag-cuenta">
              {turnos} turnos y {ocupados} {ocupados === 1 ? "horario ocupado" : "horarios ocupados"}
            </p>
          </div>
          <div className="p-ag-fila p-ag-quienes" aria-hidden="true">
            {/* Una hora que no se ve: le da a esta fila el mismo ancho de columna que a las de abajo. */}
            <span className="p-ag-hora p-ag-molde">{HORAS[0]}</span>
            {PROFESIONALES.map((p) => (
              <span key={p.letra}>{p.nombre}</span>
            ))}
          </div>
          <div className="grid gap-[9px]">
            {HORAS.map((h) => (
              <div key={h} className="p-ag-fila">
                <span className="p-ag-hora" aria-hidden="true">
                  {h}
                </span>
                {PROFESIONALES.map((p) => {
                  const id = h + p.letra;
                  const hay = e.dia[id];
                  const suMarca = e.marcas[id];
                  const clase = !hay ? "p-ag-libre" : hay === "ocupado" ? "p-ag-ocupado" : "p-ag-turno";
                  return (
                    <button key={id} type="button" className={`p-ag-c ${clase}`} aria-pressed={id === e.elegido} onClick={() => tocar({ tipo: "casilla", id })}>
                      <span className="min-w-0">
                        <span className="sr-only">
                          {h}, {p.nombre}:{" "}
                        </span>
                        <b>{!hay ? "Libre" : hay === "ocupado" ? "Ocupado" : hay.servicio}</b>
                        <small>{!hay ? "" : hay === "ocupado" ? "Por teléfono" : `${hay.paciente}${suMarca ? ` ${suMarca}` : ""}`}</small>
                        {!hay && <span className="sr-only">. Tocá para ocuparlo</span>}
                      </span>
                      {hay && hay !== "ocupado" && <span className="p-ag-e">{suMarca ?? hay.origen}</span>}
                    </button>
                  );
                })}
              </div>
            ))}
          </div>
        </div>

        {/* La ficha se anuncia recién cuando la persona toca: mientras la agenda se mueve sola, los lectores no la leen. */}
        <div ref={ficha} className="p-ag-ficha p-oscuro" aria-live={e.tocada ? "polite" : "off"}>
          <div>
            <p className="p-ag-ficha-hora">
              {hora}, {profesional.nombre}
            </p>
            <p className="p-ag-ficha-titulo">{!elegida ? "Libre" : esTurno ? elegida.servicio : "Ocupado"}</p>
            <p className="p-ag-ficha-detalle">
              {!elegida
                ? "Este horario se está ofreciendo."
                : esTurno
                  ? `A nombre de ${elegida.paciente} Reservó por ${elegida.origen}.`
                  : "Lo diste por teléfono. Ya no se ofrece en ningún lado."}
            </p>
          </div>

          <div className="p-ag-acciones">
            {esTurno && (
              <>
                <button type="button" className="p-ag-b" aria-pressed={conAviso} onClick={() => tocar({ tipo: "recordar" })}>
                  Recordar por WhatsApp
                </button>
                <div className="grid grid-cols-2 gap-2.5">
                  {(["Vino", "Faltó"] as const).map((m) => (
                    <button key={m} type="button" className="p-ag-b p-ag-b-contorno" aria-pressed={marca === m} onClick={() => tocar({ tipo: "marcar", marca: m })}>
                      {m}
                    </button>
                  ))}
                </div>
              </>
            )}
            {elegida === "ocupado" && (
              <button type="button" className="p-ag-b" onClick={() => tocar({ tipo: "ofrecer" })}>
                Volver a ofrecerlo
              </button>
            )}
          </div>

          {/* El recordatorio más largo ocupa su lugar aunque no se vea: la ficha mide siempre lo mismo y nada salta. */}
          <div className="p-ag-pie">
            <div className="invisible" aria-hidden="true">
              <p className="p-ag-mensaje">{recordatorio("00:00", PROFESIONALES[1].con)}</p>
              <p className="p-ag-nota">{NOTA_WHATSAPP}</p>
            </div>
            <div>
              {conAviso && <p className="p-ag-mensaje">{recordatorio(hora, profesional.con)}</p>}
              {nota && <p className="p-ag-nota">{nota}</p>}
            </div>
          </div>
        </div>
      </div>

      <p className="mt-[18px] mb-0 text-[16px] text-tinta-2">
        Es la agenda de un consultorio de ejemplo, con datos inventados: en la tuya van tus servicios y tus horarios. Tocá un horario libre para ocuparlo, o un turno para ver qué podés hacer.
      </p>
    </div>
  );
}
