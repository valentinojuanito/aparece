import { useState } from "react";
import { AYUDA, BOTON_PRINCIPAL, BOTON_SECUNDARIO, ETIQUETA, Falla } from "../_lib/ui";
import type { TurnoAfectado } from "./ausencias/turnos";

// «Hoy no llego», en la agenda del dueño: en dos toques (quién y «Confirmar») cierra desde ahora hasta el fin del día,
// para un profesional o para todos. No cancela ningún turno ni le avisa a nadie: después muestra los turnos de hoy que
// quedaron adentro, por hora, para avisarle primero al que viene antes. Qué se hace con cada uno se elige arriba, en
// «Hay que moverlos». Acá no se pide nada a la API: la página pasa `enviar`, que devuelve lo que quedó o la falla.

export type Cerrado = { resumen: string; turnos: TurnoAfectado[] };

export function PanelHoyNoLlego({
  ahora,
  profesionales,
  enviando,
  enviar,
  noAtiendo,
  alVerPendientes,
  alCerrar,
  extra,
}: {
  // La hora de Argentina que dijo la API, HH:MM.
  ahora: string;
  profesionales: { id: string; nombre: string }[];
  enviando: boolean;
  // null = todos. Devuelve lo que quedó cerrado, o la falla como texto.
  enviar: (recursoId: string | null) => Promise<Cerrado | string>;
  // A dónde se va a borrarla si fue un error: «No atiendo».
  noAtiendo: string;
  alVerPendientes: () => void;
  alCerrar: () => void;
  // Lo que la página suma en cada turno («Ver teléfono»).
  extra?: (turno: TurnoAfectado) => React.ReactNode;
}) {
  // Con un solo profesional no hay a quién elegir: es todo el negocio.
  const [quien, setQuien] = useState<string | null>(profesionales.length > 1 ? null : "");
  const [cerrado, setCerrado] = useState<Cerrado | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const nombre = profesionales.find((p) => p.id === quien)?.nombre;

  if (cerrado) {
    const paraMover = cerrado.turnos.filter((t) => t.eleccion === "mover").length;
    return (
      <section aria-label="Hoy no llego" className="r-tarjeta r-aparecer mt-3 px-5 py-5">
        <h2 className="titular text-[20px] font-bold">Hoy no llego</h2>
        <p role="status" className="r-aviso mt-3 bg-(--r-ok-fondo) font-semibold text-(--r-ok)">
          Listo. {cerrado.resumen} Esos horarios ya no se ofrecen.
        </p>
        {cerrado.turnos.length > 0 ? (
          <>
            <h3 className="mt-4 text-[17px] font-bold">
              {cerrado.turnos.length === 1 ? "Quedó 1 turno de hoy adentro" : `Quedaron ${cerrado.turnos.length} turnos de hoy adentro`}
            </h3>
            <p className={AYUDA}>Van por hora: avisale primero a quien viene antes. Siguen en pie hasta que elijas qué hacés.</p>
            <ol className="mt-2 divide-y divide-(--r-borde)">
              {cerrado.turnos.map((t) => (
                <li key={t.reserva_id} className="flex gap-3 py-2.5">
                  <p className="w-[52px] shrink-0 text-[17px] leading-snug font-bold">{t.hora}</p>
                  <div className="min-w-0 flex-1">
                    <p className="text-[16px] leading-snug font-semibold break-words">
                      {t.servicio} <span className="font-normal text-(--r-texto-2)">· {t.inicial}</span>
                    </p>
                    <p className="text-[14px] text-(--r-texto-2)">{t.profesional}</p>
                    {(t.eleccion === "atiendo" || t.estado === "retenida") && (
                      <p className="mt-1.5 flex flex-wrap gap-1.5">
                        {t.eleccion === "atiendo" && <span className="r-estado r-estado-ok">Lo atendés igual</span>}
                        {t.estado === "retenida" && <span className="r-estado r-estado-sena">Está pagando la seña</span>}
                      </p>
                    )}
                    {extra?.(t)}
                  </div>
                </li>
              ))}
            </ol>
            {paraMover > 0 && (
              <button type="button" className={`${BOTON_SECUNDARIO} mt-3`} onClick={alVerPendientes}>
                Elegir qué hago con cada uno
              </button>
            )}
          </>
        ) : (
          <p className="mt-3 text-[15px] leading-snug text-(--r-texto-2)">No quedó ningún turno de hoy adentro: no hay a quién avisar.</p>
        )}
        <p className="mt-3 text-[14px] leading-snug text-(--r-texto-2)">
          ¿Fue un error? Borrala desde{" "}
          <a className="font-semibold text-(--r-marca) underline underline-offset-2" href={noAtiendo}>
            «No atiendo»
          </a>{" "}
          y esos horarios vuelven a ofrecerse.
        </p>
        <button type="button" className="r-enlace mt-1" onClick={alCerrar}>
          Volver a la agenda
        </button>
      </section>
    );
  }

  return (
    <section aria-label="Hoy no llego" className="r-tarjeta r-aparecer mt-3 px-5 py-5">
      <h2 className="titular text-[20px] font-bold">Hoy no llego</h2>
      <p className={AYUDA}>
        Cierra desde ahora ({ahora}) hasta el fin del día. No cancela ningún turno ni le avisa a nadie: te mostramos los de
        hoy para que avises vos.
      </p>
      {profesionales.length > 1 && (
        <div role="group" aria-label="Quién no llega" className="mt-4">
          <p className={ETIQUETA}>¿Quién no llega?</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {profesionales.map((p) => (
              <button key={p.id} type="button" className="r-pildora" aria-pressed={quien === p.id} onClick={() => setQuien(p.id)}>
                {p.nombre}
              </button>
            ))}
            <button type="button" className="r-pildora" aria-pressed={quien === ""} onClick={() => setQuien("")}>
              Todos
            </button>
          </div>
        </div>
      )}
      {quien !== null && (
        <p role="status" className="r-aviso mt-4 bg-(--r-marca-suave)">
          {nombre ? `${nombre} no atiende hoy desde ahora.` : "Hoy no se atiende más desde ahora."}
        </p>
      )}
      <Falla texto={falla} />
      <button
        type="button"
        className={`${BOTON_PRINCIPAL} mt-4`}
        disabled={enviando || quien === null}
        onClick={async () => {
          setFalla(null);
          const r = await enviar(quien || null);
          if (typeof r === "string") setFalla(r);
          else setCerrado(r);
        }}
      >
        {enviando ? "Cerrando…" : "Confirmar"}
      </button>
      <button type="button" className="r-enlace mt-2" onClick={alCerrar}>
        Volver a la agenda
      </button>
    </section>
  );
}
