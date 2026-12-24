import { conMayuscula, diaCorto, diaLargo, fechaDe, horaDe, type HorarioLibre } from "./api";

// Los horarios libres, dibujados: con quién (si hay más de un profesional), el día y las horas por franja. Lo usan el
// paso 2 de /reservar y el cambio de horario de /turnos y /turnos/cambiar. No pide nada a la API ni guarda nada: dibuja
// los horarios que le pasan y avisa qué se tocó.

const FRANJAS = [
  ["Mañana", (h: number) => h < 13],
  ["Tarde", (h: number) => h >= 13 && h < 19],
  ["Noche", (h: number) => h >= 19],
] as const;

// El primer horario de cada hora, en el orden en que llegan.
function primeroPorHora(horarios: HorarioLibre[]): HorarioLibre[] {
  const vistos = new Set<string>();
  return horarios.filter((h) => !vistos.has(h.inicio) && vistos.add(h.inicio));
}

// Agrupa por día (la fecha de la hora argentina que manda la API), en el orden en que llegan.
function agruparPorDia(horarios: HorarioLibre[]): [string, HorarioLibre[]][] {
  const dias = new Map<string, HorarioLibre[]>();
  for (const h of horarios) {
    const dia = fechaDe(h.inicio);
    dias.set(dia, [...(dias.get(dia) ?? []), h]);
  }
  return Array.from(dias);
}

export function GrillaDeHorarios({
  horarios,
  dia,
  quien,
  elegido,
  alElegirDia,
  alElegirQuien,
  alElegirHorario,
}: {
  horarios: HorarioLibre[];
  // El día a la vista (AAAA-MM-DD); null o uno que ya no está: el primero con horarios.
  dia: string | null;
  // El id del profesional elegido; "" es «Cualquiera».
  quien: string;
  elegido: HorarioLibre | null;
  alElegirDia: (dia: string) => void;
  alElegirQuien: (quien: string) => void;
  alElegirHorario: (h: HorarioLibre) => void;
}) {
  const recursos = Array.from(new Map(horarios.map((h) => [h.recurso.id, h.recurso.nombre])));
  // Si quien estaba elegido ya no tiene horarios (se recargaron), vuelve a «Cualquiera».
  const conQuien = recursos.some(([id]) => id === quien) ? quien : "";
  const dias = agruparPorDia(horarios);
  const diaElegido = dias.find(([fecha]) => fecha === dia) ?? dias[0];
  const delDia = diaElegido?.[1] ?? [];
  // Con cualquiera: un botón por hora, con el primer profesional libre (la API los ordena). Si no, los de esa persona.
  const visibles = conQuien ? delDia.filter((h) => h.recurso.id === conQuien) : primeroPorHora(delDia);
  const nombreDeQuien = recursos.find(([id]) => id === conQuien)?.[1];

  return (
    <>
      {recursos.length > 1 && (
        <div className="mb-4">
          <p className="text-[14px] font-semibold text-(--r-texto-2)">Con quién</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {[["", "Cualquiera"], ...recursos].map(([id, nombre]) => (
              <button
                key={id || "cualquiera"}
                type="button"
                aria-pressed={conQuien === id}
                onClick={() => alElegirQuien(id)}
                className="r-pildora"
              >
                {nombre}
              </button>
            ))}
          </div>
        </div>
      )}

      {dias.length > 0 && (
        <div>
          <p className="text-[14px] font-semibold text-(--r-texto-2)">Día</p>
          <div className="-mx-4 mt-2 flex gap-2 overflow-x-auto px-4 pb-1">
            {dias.map(([fecha, del_dia]) => (
              <button
                key={fecha}
                type="button"
                aria-pressed={diaElegido?.[0] === fecha}
                onClick={() => alElegirDia(fecha)}
                className="r-pildora min-h-16 min-w-[4.5rem] shrink-0 flex-col px-3"
              >
                <span className="text-[14px] font-medium">{del_dia[0].dia_semana.slice(0, 3)}</span>
                <span className="text-[17px] font-bold">{diaCorto(del_dia[0].inicio)}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {diaElegido && (
        <div className="mt-4">
          <h3 className="text-[16px] font-bold">
            {conMayuscula(delDia[0].dia_semana)} {diaLargo(delDia[0].inicio)}
          </h3>
          {visibles.length ? (
            FRANJAS.map(([franja, entra]) => {
              const de = visibles.filter((h) => entra(Number(horaDe(h.inicio).slice(0, 2))));
              if (!de.length) return null;
              return (
                <div key={franja} className="mt-3">
                  <p className="text-[14px] font-semibold text-(--r-texto-2)">{franja}</p>
                  <div className="mt-2 grid grid-cols-4 gap-2 sm:grid-cols-6">
                    {de.map((h) => (
                      <button
                        key={h.horario_id}
                        type="button"
                        onClick={() => alElegirHorario(h)}
                        aria-pressed={elegido?.horario_id === h.horario_id}
                        aria-label={`${horaDe(h.inicio)}, ${h.dia_semana} ${diaLargo(h.inicio)}${conQuien ? `, con ${h.recurso.nombre}` : ""}`}
                        className="r-pildora px-1"
                      >
                        {horaDe(h.inicio)}
                      </button>
                    ))}
                  </div>
                </div>
              );
            })
          ) : (
            <p className="mt-2 text-[15px] text-(--r-texto-2)">
              Con {nombreDeQuien} no quedan horarios libres este día. Probá otro día o elegí «Cualquiera».
            </p>
          )}
          {recursos.length > 1 && !conQuien && visibles.length > 0 && (
            <p className="mt-3 text-[14px] text-(--r-texto-2)">Con «Cualquiera» te toca quien esté libre a esa hora.</p>
          )}
        </div>
      )}
    </>
  );
}
