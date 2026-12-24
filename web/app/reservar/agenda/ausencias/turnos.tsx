import { useState } from "react";
import { conMayuscula } from "../../_lib/api";
import { IconoAlerta } from "../../_lib/iconos";
import { diaConNombre } from "../ocupar";

// Los turnos ya dados que caen en una ausencia y las tres cosas que se pueden hacer con cada uno: «Lo atiendo igual»,
// «Lo atiende otro profesional» (solo si la API dice quién: a esa hora atiende y está libre) o «Hay que moverlo». Lo
// usan «No atiendo» (antes de guardar y en sus pendientes) y la agenda (los pendientes, arriba de todo). Acá no se pide
// nada a la API: la pantalla pasa qué hacer con lo elegido. De la persona llega solo la inicial.

// TurnoAfectado, en api/app/reservas/ausencias.py.
export type TurnoAfectado = {
  reserva_id: string;
  dia: string;
  hora: string;
  hora_fin: string;
  servicio: string;
  profesional: string;
  inicial: string;
  // confirmada, o retenida: está pagando la seña y su lugar se le guarda igual.
  estado: string;
  eleccion: "atiendo" | "mover";
  otros: { recurso_id: string; nombre: string }[];
};

// Eleccion, en la API: el profesional va solo cuando lo atiende otro.
export type Eleccion = { reserva_id: string; eleccion: "atiendo" | "otro" | "mover"; recurso_id?: string };

export const cuantosTurnos = (n: number) => (n === 1 ? "1 turno" : `${n} turnos`);

export function TurnoPorResolver({
  turno: t,
  elegido,
  ocupado,
  alElegir,
  children,
}: {
  turno: TurnoAfectado;
  // Lo elegido en la pantalla para ese turno. Sin esto, lo que dice la API.
  elegido?: Eleccion;
  ocupado: boolean;
  // Sin esto el turno se muestra y nada más (con la clave del panel no se elige: eso es del dueño).
  alElegir?: (eleccion: Eleccion) => void;
  children?: React.ReactNode;
}) {
  // «Lo atiende otro profesional» pide un toque más: a quién.
  const [eligiendoOtro, setEligiendoOtro] = useState(false);
  const cual = elegido?.eleccion ?? t.eleccion;
  const aQuien = elegido?.eleccion === "otro" ? elegido.recurso_id : undefined;
  const elegir = (eleccion: Eleccion) => {
    setEligiendoOtro(false);
    alElegir?.(eleccion);
  };
  return (
    <li className="r-tarjeta px-4 py-3">
      <p className="text-[16px] leading-snug font-semibold break-words">
        {t.hora} a {t.hora_fin} · {t.servicio} <span className="font-normal text-(--r-texto-2)">· {t.inicial}</span>
      </p>
      <p className="text-[14px] text-(--r-texto-2)">
        {conMayuscula(diaConNombre(t.dia))} · {t.profesional}
      </p>
      {t.estado === "retenida" && <p className="r-estado r-estado-sena mt-2">Está pagando la seña</p>}
      {alElegir ? (
        <div role="group" aria-label={`Qué hacés con el turno de las ${t.hora} del ${diaConNombre(t.dia)}`} className="mt-2.5">
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="r-pildora"
              aria-pressed={cual === "atiendo"}
              disabled={ocupado}
              onClick={() => elegir({ reserva_id: t.reserva_id, eleccion: "atiendo" })}
            >
              Lo atiendo igual
            </button>
            {t.otros.length > 0 && (
              <button
                type="button"
                className="r-pildora"
                aria-pressed={cual === "otro" || eligiendoOtro}
                aria-expanded={eligiendoOtro}
                disabled={ocupado}
                onClick={() => setEligiendoOtro(!eligiendoOtro)}
              >
                Lo atiende otro profesional
              </button>
            )}
            <button
              type="button"
              className="r-pildora"
              aria-pressed={cual === "mover" && !eligiendoOtro}
              disabled={ocupado}
              onClick={() => elegir({ reserva_id: t.reserva_id, eleccion: "mover" })}
            >
              Hay que moverlo
            </button>
          </div>
          {eligiendoOtro && (
            <div role="group" aria-label="Quién lo atiende" className="r-aparecer mt-2.5">
              <p className="text-[14px] leading-snug text-(--r-texto-2)">¿Quién lo atiende? A esa hora está libre:</p>
              <div className="mt-1.5 flex flex-wrap gap-2">
                {t.otros.map((o) => (
                  <button
                    key={o.recurso_id}
                    type="button"
                    className="r-pildora"
                    aria-pressed={aQuien === o.recurso_id}
                    disabled={ocupado}
                    onClick={() => elegir({ reserva_id: t.reserva_id, eleccion: "otro", recurso_id: o.recurso_id })}
                  >
                    {o.nombre}
                  </button>
                ))}
              </div>
            </div>
          )}
          {aQuien && !eligiendoOtro && (
            <p className="mt-2 text-[14px] leading-snug text-(--r-texto-2)">
              Pasa a la agenda de {t.otros.find((o) => o.recurso_id === aQuien)?.nombre ?? "otro profesional"}, a la misma hora.
            </p>
          )}
        </div>
      ) : (
        cual === "atiendo" && <p className="r-estado r-estado-ok mt-2">Lo atendés igual</p>
      )}
      {children}
    </li>
  );
}

// Los pendientes: los turnos que caen en una ausencia y nadie dijo que se atienden igual. Van arriba de todo hasta
// resolverlos. Elegir acá vale al instante.
export function HayQueMoverlos({
  turnos,
  ocupado,
  alElegir,
  extra,
}: {
  turnos: TurnoAfectado[];
  ocupado: boolean;
  alElegir?: (turno: TurnoAfectado, eleccion: Eleccion) => void;
  // Lo que la pantalla suma en cada turno (en la agenda, «Ver teléfono»).
  extra?: (turno: TurnoAfectado) => React.ReactNode;
}) {
  if (!turnos.length) return null;
  return (
    <section aria-labelledby="hay-que-moverlos" className="mb-4 rounded-2xl border border-[#f3d27a] bg-(--r-sena-fondo) px-4 py-4">
      <h2 id="hay-que-moverlos" className="flex items-center gap-2 text-[18px] font-bold text-(--r-sena)">
        <IconoAlerta className="size-5" />
        Hay que moverlos
        <span className="r-estado bg-white text-(--r-sena)">{cuantosTurnos(turnos.length)}</span>
      </h2>
      <p className="mt-1 text-[15px] leading-snug text-(--r-sena)">
        {turnos.length === 1
          ? "Este turno cae cuando no atendés. Sigue en pie: nadie lo cancela ni le avisa a la persona por vos."
          : "Estos turnos caen cuando no atendés. Siguen en pie: nadie los cancela ni les avisa a las personas por vos."}
        {alElegir && " Elegí qué hacés con cada uno."}
      </p>
      <ul className="mt-3 grid gap-2">
        {turnos.map((t) => (
          <TurnoPorResolver
            key={t.reserva_id}
            turno={t}
            ocupado={ocupado}
            alElegir={alElegir && ((e) => (e.eleccion === "mover" ? undefined : alElegir(t, e)))}
          >
            {extra?.(t)}
          </TurnoPorResolver>
        ))}
      </ul>
    </section>
  );
}
