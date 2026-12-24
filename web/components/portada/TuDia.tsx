"use client";

// «Tu día entero en una pantalla»: cuatro botones que cambian lo que muestra el celular. Son dibujos de la agenda del
// dueño con los datos del Consultorio Demo; no llama a la API. Solo muestra lo que la agenda ya hace: ver de dónde llegó
// cada turno, ocupar un horario, recordar por WhatsApp y marcar si vino o faltó.
import { useState } from "react";
import { Agenda, Celular, conTurnoNuevo, DIA, Etiqueta, TURNOS } from "./Celular";

const PASOS = [
  {
    titulo: "Ves quién viene y de dónde llegó",
    detalle: "Instagram, QR, WhatsApp o una IA. Los turnos nuevos entran solos.",
    pantalla: "Agenda del día con el origen de cada turno",
  },
  {
    titulo: "Ocupás un horario",
    detalle: "Diste un turno por teléfono: lo marcás y deja de ofrecerse.",
    pantalla: "Ocupar un horario",
  },
  {
    titulo: "Recordás por WhatsApp",
    detalle: "El mensaje ya está escrito. Vos lo mandás desde tu número.",
    pantalla: "Recordatorio por WhatsApp",
  },
  {
    titulo: "Marcás si vino o faltó",
    detalle: "Así sabés cuántos turnos se pierden de verdad.",
    pantalla: "Marcar si vino o faltó",
  },
];

const CON_EL_NUEVO = conTurnoNuevo("10:00");

function Hoja({ children }: { children: React.ReactNode }) {
  return (
    <div className="p-velo">
      <div className="p-hoja">{children}</div>
    </div>
  );
}

function Pantalla({ paso }: { paso: number }) {
  if (paso === 1) {
    return (
      <>
        <Agenda turnos={TURNOS} rayado />
        <Hoja>
          <div className="p-agenda-dia">Ocupar un horario</div>
          <div className="p-chico">Para el turno que diste por teléfono.</div>
          <div className="grid grid-cols-2 gap-[0.5em]">
            <div className="p-opcion p-opcion-elegida">Dra. Ana</div>
            <div className="p-opcion">Dr. Luis</div>
          </div>
          <div className="grid grid-cols-3 gap-[0.5em]">
            <div className="p-opcion">10:00</div>
            <div className="p-opcion p-opcion-elegida">12:30</div>
            <div className="p-opcion">13:30</div>
          </div>
          <div className="p-accion">Ocupar 12:30</div>
        </Hoja>
      </>
    );
  }
  if (paso === 2) {
    return (
      <>
        <Agenda turnos={CON_EL_NUEVO} rayado />
        <Hoja>
          <div className="p-agenda-dia">Recordarle a L.</div>
          <div className="rounded-[1em_1em_0.3em_1em] bg-[#e2f7d5] px-[0.95em] py-[0.85em]">
            Hola, Lucía. Te recordamos tu turno en Consultorio Demo: {DIA.toLowerCase()}, 10:00, con la Dra. Ana.
          </div>
          <div className="p-chico">Se abre tu WhatsApp con el mensaje escrito. Lo mandás vos.</div>
          <div className="p-accion">Abrir WhatsApp</div>
        </Hoja>
      </>
    );
  }
  if (paso === 3) {
    return (
      <Agenda
        turnos={CON_EL_NUEVO}
        rayado
        debajo={(t) =>
          t.nuevo ? (
            <div className="mt-[0.6em] grid grid-cols-2 gap-[0.5em]">
              <div className="p-accion border-white bg-white py-[0.6em] text-marca">Vino</div>
              <div className="p-accion border-[#b99af0] py-[0.6em]">Faltó</div>
            </div>
          ) : t.hora === "09:00" ? (
            <div className="mt-[0.4em]">
              <Etiqueta className="bg-emerald-50 text-emerald-800">Vino</Etiqueta>
            </div>
          ) : null
        }
      />
    );
  }
  return <Agenda turnos={CON_EL_NUEVO} rayado />;
}

export function TuDia() {
  const [paso, setPaso] = useState(0);
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-[72px] gap-y-12">
      <div className="max-w-[620px] min-w-0 flex-[1_1_420px]">
        <h2 id="agenda-titulo" className="p-h2">
          Tu día entero en una pantalla.
        </h2>
        <div className="mx-[-20px] mt-[34px] grid gap-2">
          {PASOS.map((p, i) => (
            <button key={p.titulo} type="button" className="p-paso" aria-pressed={i === paso} onClick={() => setPaso(i)}>
              <span className="p-paso-titulo">{p.titulo}</span>
              <span className="p-paso-detalle">{p.detalle}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="mx-auto max-w-full flex-[0_1_345px]" data-pantalla={paso}>
        <Celular etiqueta={PASOS[paso].pantalla}>
          <Pantalla paso={paso} />
        </Celular>
      </div>
    </div>
  );
}
