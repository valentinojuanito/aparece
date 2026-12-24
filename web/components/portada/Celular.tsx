// Las piezas con las que la portada dibuja el producto: el celular, la agenda del dueño y sus turnos. Es todo HTML y
// CSS (app/portada.css), sin imágenes. Los datos son los del Consultorio Demo: inventados, y la agenda lo dice («Demo»).
import type { ReactNode } from "react";

export type Turno = { hora: string; servicio: string; quien: string; origen: string; nuevo?: boolean };

export const DIA = "Miércoles 6 de enero";

/** La agenda de ejemplo, sin el turno que entra por el chat. «Ocupado» es un horario que el dueño dio por teléfono. */
export const TURNOS: Turno[] = [
  { hora: "09:00", servicio: "Limpieza", quien: "M. · Dra. Ana", origen: "Instagram" },
  { hora: "11:00", servicio: "Consulta", quien: "J. · Dr. Luis", origen: "QR" },
  { hora: "11:30", servicio: "Ocupado", quien: "Dr. Luis", origen: "Teléfono" },
  { hora: "15:00", servicio: "Blanqueamiento", quien: "S. · Dra. Ana", origen: "WhatsApp" },
  { hora: "16:00", servicio: "Consulta", quien: "R. · Dr. Luis", origen: "Link" },
];

/** El turno que reserva la IA: entra a la agenda en la hora que se elija, ordenado con los demás. */
export function conTurnoNuevo(hora: string): Turno[] {
  const nuevo: Turno = { hora, servicio: "Limpieza", quien: "L. · Dra. Ana", origen: "Claude", nuevo: true };
  return [...TURNOS, nuevo].sort((a, b) => a.hora.localeCompare(b.hora));
}

/** El destello del logo de Aparecé. */
export function Destello({ color, className }: { color: string; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={className}>
      <path fill={color} d="M12 2l2.6 7.4L22 12l-7.4 2.6L12 22l-2.6-7.4L2 12l7.4-2.6z" />
    </svg>
  );
}

/** Con `etiqueta`, el celular entero es una imagen para los lectores de pantalla. Sin ella, se lee lo de adentro. */
export function Celular({ etiqueta, children }: { etiqueta?: string; children: ReactNode }) {
  return (
    <div className="p-celu" role={etiqueta ? "img" : undefined} aria-label={etiqueta}>
      <div className="p-celu-pantalla">
        {children}
        <div className="p-celu-camara" />
      </div>
    </div>
  );
}

export function Etiqueta({ className, children }: { className: string; children: ReactNode }) {
  return <span className={`p-etiqueta ${className}`}>{children}</span>;
}

/** La agenda del día. `rayado`: el horario ocupado se dibuja como un hueco rayado, sin etiqueta de origen.
 * `debajo`: lo que se suma dentro de un turno (por ejemplo, los botones «Vino» y «Faltó»). */
export function Agenda({
  turnos,
  rayado = false,
  debajo,
}: {
  turnos: Turno[];
  rayado?: boolean;
  debajo?: (t: Turno) => ReactNode;
}) {
  const cuantos = turnos.filter((t) => t.servicio !== "Ocupado").length;
  return (
    <div className="p-agenda">
      <div className="flex items-center justify-between gap-[0.6em]">
        <div className="p-agenda-dia">{DIA}</div>
        <Etiqueta className="bg-amber-100 text-amber-800">Demo</Etiqueta>
      </div>
      <div className="p-chico">{cuantos} turnos hoy. Se actualiza sola.</div>
      <div className="grid gap-[0.5em]">
        {turnos.map((t) => {
          const ocupado = t.servicio === "Ocupado";
          return (
            <div key={t.hora} className="p-fila">
              <div className="p-fila-hora">{t.hora}</div>
              {ocupado && rayado ? (
                <div className="p-turno p-turno-rayado">
                  {t.servicio} · {t.quien}
                </div>
              ) : (
                <div className={`p-turno ${t.nuevo ? "p-turno-nuevo" : ocupado ? "p-turno-ocupado" : ""}`}>
                  <div className="p-turno-arriba">
                    <span>{t.servicio}</span>
                    <Etiqueta className={t.nuevo ? "bg-white text-marca" : "bg-slate-100 text-slate-600"}>{t.origen}</Etiqueta>
                  </div>
                  <div className="p-chico">{t.quien}</div>
                  {debajo?.(t)}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
