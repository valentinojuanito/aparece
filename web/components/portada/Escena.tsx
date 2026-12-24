"use client";

// La escena del encabezado: el chat del paciente con su IA, la tarjeta «Turno nuevo» y la agenda del dueño. Al tocar otro
// horario en el chat cambian la tarjeta y la agenda. No llama a la API: es una demostración con los datos del
// Consultorio Demo, y el estado inicial (10:00) ya viene dibujado en el HTML.
import { useState } from "react";
import { Agenda, Celular, conTurnoNuevo, Destello, DIA, Etiqueta } from "./Celular";

const HORAS = ["10:00", "12:30", "17:15"];

export function Escena() {
  const [hora, setHora] = useState(HORAS[0]);
  return (
    <div className="p-escena">
      <div className="p-escena-celu">
        <Celular>
          <div className="flex items-center gap-[0.6em] border-b border-borde bg-white px-[1.1em] pt-[2.5em] pb-[0.8em] font-bold">
            <span className="grid size-[2em] place-items-center rounded-full bg-tinta">
              <Destello color="#ffffff" className="block size-[1.15em]" />
            </span>
            Tu asistente de IA
          </div>
          <div className="flex flex-1 flex-col gap-[0.75em] px-[1.1em] py-[1em]">
            <p className="p-globo p-globo-mio">Buscame turno para una limpieza dental en Palermo, el miércoles</p>
            <div className="p-globo">
              <span>
                <strong>Consultorio Demo</strong> tiene lugar el miércoles 6. Limpieza, 45 minutos, $35.000, sin seña.
              </span>
              <span id="p-pregunta-hora">¿A qué hora te queda bien?</span>
              <div role="group" aria-labelledby="p-pregunta-hora" className="grid grid-cols-3 gap-[0.5em]">
                {HORAS.map((h) => (
                  <button key={h} type="button" className="p-hora" aria-pressed={h === hora} onClick={() => setHora(h)}>
                    {h}
                  </button>
                ))}
              </div>
            </div>
            <p className="p-globo p-globo-mio">A las {hora}, a nombre de Lucía</p>
            <div className="p-globo">
              <span>
                <strong>Listo, Lucía.</strong> {DIA}, {hora}, con la Dra. Ana.
              </span>
              <Etiqueta className="justify-self-start bg-emerald-50 text-emerald-800">Turno confirmado</Etiqueta>
            </div>
          </div>
          <div aria-hidden="true" className="px-[1.1em] pb-[1.4em]">
            <div className="rounded-[2em] border border-borde bg-white px-[1.1em] py-[0.75em] text-[#6d6681]">
              Escribí un mensaje
            </div>
          </div>
        </Celular>
      </div>

      {/* La tarjeta se vuelve a montar con cada horario (key): así cae de nuevo y el lector de pantalla la anuncia. */}
      <div className="p-ticket" aria-live="polite">
        <div key={hora} className="p-ticket-tarjeta">
          <div className="flex items-center justify-between text-[15px] font-bold">
            <span>Turno nuevo</span>
            <Destello color="#1c1530" className="block size-[22px]" />
          </div>
          <div className="mt-4 mb-1.5 text-[68px] leading-none font-[780] tracking-[-0.04em] tabular-nums">{hora}</div>
          <div className="text-[17px] leading-[1.4] font-semibold">
            {DIA}
            <br />
            Limpieza, Dra. Ana
          </div>
        </div>
      </div>

      <div className="p-escena-celu p-escena-corte">
        <Celular etiqueta="La agenda del consultorio con el turno nuevo">
          <Agenda turnos={conTurnoNuevo(hora)} />
        </Celular>
      </div>
    </div>
  );
}
