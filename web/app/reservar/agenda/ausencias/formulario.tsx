import { useState } from "react";
import { AYUDA, BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, ETIQUETA, Falla } from "../../_lib/ui";
import { cuantosTurnos, TurnoPorResolver, type Eleccion, type TurnoAfectado } from "./turnos";

// El formulario de «No atiendo»: quién, desde, hasta, todo el día o unas horas, si se repite y el rótulo. Antes de
// guardar pide la vista a la API y muestra SU resumen («Dr. Luis no atiende del 11 al 22 de enero.») y los turnos ya
// dados que caen adentro, para elegir qué se hace con cada uno. Recién ahí, «Guardar».
// Acá no se pide nada a la API: la página pasa `verAntes` y `guardar`. No hay ningún campo para escribir: el rótulo sale
// de la lista fija que manda la API y solo lo ve el dueño.

// Ausencia, en api/app/reservas/ausencias.py.
export type Ausencia = {
  id: string;
  recurso_id: string | null;
  profesional: string | null;
  desde: string;
  hasta: string;
  hora_desde: string | null;
  hora_hasta: string | null;
  repite_cada_dias: number;
  repite_hasta: string | null;
  rotulo: string | null;
  resumen: string;
  se_puede_acortar: boolean;
  // Cambia si cambia la ausencia: se manda al editarla o acortarla, para no pisar lo que cambió otra persona.
  huella: string;
};

// AusenciaNueva, en la API: lo que no va, no viaja.
export type DatosDeAusencia = {
  recurso_id?: string;
  desde: string;
  hasta?: string;
  hora_desde?: string;
  hora_hasta?: string;
  repite_cada_dias: 0 | 7 | 14;
  repite_hasta?: string;
  rotulo?: string;
};

export type VistaPrevia = { resumen: string; turnos: TurnoAfectado[] };

const REPETICIONES: { cada: 0 | 7 | 14; texto: string }[] = [
  { cada: 0, texto: "No se repite" },
  { cada: 7, texto: "Cada semana" },
  { cada: 14, texto: "Cada dos semanas" },
];

// Días entre dos fechas AAAA-MM-DD, contados en UTC para que el horario de verano del teléfono no los corra.
const diasEntre = (desde: string, hasta: string) =>
  Math.round((Date.parse(`${hasta}T00:00:00Z`) - Date.parse(`${desde}T00:00:00Z`)) / 86_400_000);

export function sumarDias(fecha: string, dias: number): string {
  const d = new Date(`${fecha}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + dias);
  return d.toISOString().slice(0, 10);
}

function Pildora({ elegida, alTocar, children }: { elegida: boolean; alTocar: () => void; children: React.ReactNode }) {
  return (
    <button type="button" className="r-pildora" aria-pressed={elegida} onClick={alTocar}>
      {children}
    </button>
  );
}

export function FormularioDeAusencia({
  hoy,
  profesionales,
  rotulos,
  editando,
  ocupado,
  verAntes,
  guardar,
  alCerrar,
}: {
  // Hoy en Argentina, AAAA-MM-DD: lo dice la API.
  hoy: string;
  profesionales: { recurso_id: string; nombre: string }[];
  rotulos: { id: string; nombre: string }[];
  // La ausencia que se está editando; null si es una nueva.
  editando: Ausencia | null;
  ocupado: boolean;
  // Devuelve la vista de la API, o la falla como texto.
  verAntes: (datos: DatosDeAusencia) => Promise<VistaPrevia | string>;
  // Devuelve la falla, o null si salió bien.
  guardar: (datos: DatosDeAusencia, turnos: Eleccion[]) => Promise<string | null>;
  alCerrar: () => void;
}) {
  const [quien, setQuien] = useState(editando?.recurso_id ?? "");
  const [desde, setDesde] = useState(editando?.desde ?? hoy);
  const [hasta, setHasta] = useState(editando && editando.hasta !== editando.desde && !editando.hora_desde ? editando.hasta : "");
  const [porHoras, setPorHoras] = useState(!!editando?.hora_desde);
  const [horaDesde, setHoraDesde] = useState(editando?.hora_desde ?? "");
  // «24:00» (hasta el fin del día) se elige como 00:00: un campo de hora no tiene otra forma de decirlo.
  const [horaHasta, setHoraHasta] = useState(editando?.hora_hasta === "24:00" ? "00:00" : (editando?.hora_hasta ?? ""));
  const [repite, setRepite] = useState<0 | 7 | 14>(editando?.repite_cada_dias === 7 ? 7 : editando?.repite_cada_dias === 14 ? 14 : 0);
  const [repiteHasta, setRepiteHasta] = useState(editando?.repite_hasta ?? "");
  const [rotulo, setRotulo] = useState(editando?.rotulo ?? "");
  const [vista, setVista] = useState<VistaPrevia | null>(null);
  const [elegidos, setElegidos] = useState<Record<string, Eleccion>>({});
  const [falla, setFalla] = useState<string | null>(null);
  const [mirando, setMirando] = useState(false);

  // Una que ya empezó se puede editar: su primer día queda como está.
  const primerDia = editando && editando.desde < hoy ? editando.desde : hoy;
  const ultimoDia = sumarDias(hoy, 365);
  const hastaElFin = horaHasta === "00:00" ? "24:00" : horaHasta;
  const ultimo = !porHoras && hasta ? hasta : desde;

  function loQueFalta(): string | null {
    if (!desde) return "Elegí desde qué día.";
    if (desde < primerDia) return "Elegí un día de hoy en adelante.";
    if (ultimo < desde) return "El último día no puede ser anterior al primero.";
    if (porHoras) {
      if (!horaDesde || !horaHasta) return "Elegí desde qué hora y hasta qué hora.";
      if ([horaDesde, horaHasta].some((h) => Number(h.slice(3, 5)) % 5)) return "Las horas van de a 5 minutos: 14:00, 14:05, 14:10…";
      if (horaDesde >= hastaElFin) return "La hora de fin tiene que ser posterior a la de inicio.";
    }
    if (repite) {
      if (diasEntre(desde, ultimo) >= repite)
        return repite === 7
          ? "Si se repite cada semana, puede durar hasta 7 días seguidos."
          : "Si se repite cada dos semanas, puede durar hasta 14 días seguidos.";
      if (repiteHasta && repiteHasta < desde) return "La repetición no puede terminar antes de empezar.";
    }
    return null;
  }

  function datos(): DatosDeAusencia {
    return {
      ...(quien ? { recurso_id: quien } : {}),
      desde,
      ...(ultimo !== desde ? { hasta: ultimo } : {}),
      ...(porHoras ? { hora_desde: horaDesde, hora_hasta: hastaElFin } : {}),
      repite_cada_dias: repite,
      ...(repite && repiteHasta ? { repite_hasta: repiteHasta } : {}),
      ...(rotulo ? { rotulo } : {}),
    };
  }

  // Cambiar cualquier dato deja la vista vieja sin valor: hay que mirarla de nuevo.
  const cambiar = <T,>(poner: (valor: T) => void) => (valor: T) => {
    setFalla(null);
    setVista(null);
    poner(valor);
  };

  async function mirar() {
    const mal = loQueFalta();
    if (mal) return setFalla(mal);
    setFalla(null);
    setMirando(true);
    const r = await verAntes(datos());
    setMirando(false);
    if (typeof r === "string") return setFalla(r);
    setElegidos({});
    setVista(r);
  }

  async function enviar() {
    if (!vista) return;
    setFalla(null);
    // De cada turno viaja lo elegido; el que no se tocó, como lo tiene la API (para mover, salvo que ya se atendiera).
    const turnos = vista.turnos.map((t) => elegidos[t.reserva_id] ?? { reserva_id: t.reserva_id, eleccion: t.eleccion });
    const noSalio = await guardar(datos(), turnos);
    if (noSalio) setFalla(noSalio);
  }

  const titulo = editando ? "Cambiar esta ausencia" : "Cargar una ausencia";
  return (
    <section className="r-tarjeta mt-4 px-5 py-5" aria-label={titulo}>
      <h2 className="text-[19px] font-bold">{titulo}</h2>
      {vista ? (
        <div className="r-aparecer">
          <div role="status" className="r-aviso mt-3 bg-(--r-marca-suave)">
            <p className="text-[14px] font-semibold text-(--r-marca)">Va a quedar así</p>
            <p className="text-[17px] leading-snug font-semibold">{vista.resumen}</p>
          </div>
          {vista.turnos.length > 0 ? (
            <div role="group" aria-label="Turnos ya dados" className="mt-4">
              <h3 className="text-[17px] font-bold">
                {vista.turnos.length === 1 ? "Hay 1 turno ya dado" : `Hay ${cuantosTurnos(vista.turnos.length)} ya dados`}
              </h3>
              <p className={AYUDA}>Ninguno se cancela ni se mueve solo. Elegí qué hacés con cada uno:</p>
              <ul className="mt-2 grid gap-2">
                {vista.turnos.map((t) => (
                  <TurnoPorResolver
                    key={t.reserva_id}
                    turno={t}
                    elegido={elegidos[t.reserva_id]}
                    ocupado={ocupado}
                    alElegir={(e) => setElegidos({ ...elegidos, [t.reserva_id]: e })}
                  />
                ))}
              </ul>
              <p className="mt-3 text-[14px] leading-snug text-(--r-texto-2)">
                A nadie le llega un aviso: avisales vos. Los que queden en «Hay que moverlo» los vas a ver arriba de todo en
                tu agenda.
              </p>
            </div>
          ) : (
            <p className="mt-3 text-[15px] leading-snug text-(--r-texto-2)">No tenés turnos dados en ese tiempo.</p>
          )}
          <Falla texto={falla} />
          <div className="mt-4 grid gap-2 sm:grid-cols-2">
            <button type="button" className={BOTON_PRINCIPAL} disabled={ocupado} onClick={() => void enviar()}>
              {ocupado ? "Guardando…" : "Guardar"}
            </button>
            <button type="button" className={BOTON_SECUNDARIO} disabled={ocupado} onClick={() => setVista(null)}>
              Cambiar algo
            </button>
          </div>
        </div>
      ) : (
        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void mirar();
          }}
        >
          <p className={AYUDA}>Los turnos que ya diste no se cancelan ni se mueven solos: antes de guardar te los mostramos.</p>
          {profesionales.length > 1 && (
            <div role="group" aria-label="Quién no atiende" className="mt-4">
              <p className={ETIQUETA}>¿Quién no atiende?</p>
              <div className="mt-2 flex flex-wrap gap-2">
                <Pildora elegida={quien === ""} alTocar={() => cambiar(setQuien)("")}>
                  Todos
                </Pildora>
                {profesionales.map((p) => (
                  <Pildora key={p.recurso_id} elegida={quien === p.recurso_id} alTocar={() => cambiar(setQuien)(p.recurso_id)}>
                    {p.nombre}
                  </Pildora>
                ))}
              </div>
            </div>
          )}
          <div role="group" aria-label="Todo el día o unas horas" className="mt-4">
            <p className={ETIQUETA}>¿Cuánto tiempo?</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <Pildora elegida={!porHoras} alTocar={() => cambiar(setPorHoras)(false)}>
                Todo el día
              </Pildora>
              <Pildora elegida={porHoras} alTocar={() => cambiar(setPorHoras)(true)}>
                Unas horas
              </Pildora>
            </div>
          </div>
          <div className="mt-4 grid grid-cols-2 gap-3">
            <label className={porHoras ? `${ETIQUETA} col-span-2` : ETIQUETA}>
              {porHoras ? "¿Qué día?" : "Desde"}
              <input
                type="date"
                className={CAMPO}
                min={primerDia}
                max={ultimoDia}
                value={desde}
                onChange={(e) => {
                  cambiar(setDesde)(e.target.value);
                  if (hasta && hasta < e.target.value) setHasta("");
                }}
              />
            </label>
            {porHoras ? (
              <>
                <label className={ETIQUETA}>
                  Desde las
                  <input type="time" step={300} className={CAMPO} value={horaDesde} onChange={(e) => cambiar(setHoraDesde)(e.target.value)} />
                </label>
                <label className={ETIQUETA}>
                  Hasta las
                  <input type="time" step={300} className={CAMPO} value={horaHasta} onChange={(e) => cambiar(setHoraHasta)(e.target.value)} />
                </label>
                <p className="col-span-2 text-[14px] leading-snug text-(--r-texto-2)">
                  Unas horas son de un solo día. Para cerrar hasta el fin del día, poné 00:00 en «Hasta las».
                </p>
              </>
            ) : (
              <label className={ETIQUETA}>
                Hasta
                <input
                  type="date"
                  className={CAMPO}
                  min={desde || primerDia}
                  max={ultimoDia}
                  value={hasta}
                  onChange={(e) => cambiar(setHasta)(e.target.value)}
                />
                <span className={AYUDA}>Si es un solo día, dejalo vacío.</span>
              </label>
            )}
          </div>
          <div role="group" aria-label="Si se repite" className="mt-4">
            <p className={ETIQUETA}>¿Se repite?</p>
            <div className="mt-2 flex flex-wrap gap-2">
              {REPETICIONES.map((r) => (
                <Pildora key={r.cada} elegida={repite === r.cada} alTocar={() => cambiar(setRepite)(r.cada)}>
                  {r.texto}
                </Pildora>
              ))}
            </div>
            {repite > 0 && (
              <label className={`${ETIQUETA} mt-3`}>
                Se repite hasta (opcional)
                <input
                  type="date"
                  className={CAMPO}
                  min={desde || primerDia}
                  value={repiteHasta}
                  onChange={(e) => cambiar(setRepiteHasta)(e.target.value)}
                />
                <span className={AYUDA}>Vacío, se repite sin fecha de fin: la borrás cuando quieras.</span>
              </label>
            )}
          </div>
          {rotulos.length > 0 && (
            <div role="group" aria-label="Rótulo" className="mt-4">
              <p className={ETIQUETA}>Rótulo (opcional)</p>
              <p className={AYUDA}>Es para vos: no lo ve nadie más, ni quien reserva ni el asistente.</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {rotulos.map((r) => (
                  <Pildora key={r.id} elegida={rotulo === r.id} alTocar={() => cambiar(setRotulo)(rotulo === r.id ? "" : r.id)}>
                    {r.nombre}
                  </Pildora>
                ))}
              </div>
            </div>
          )}
          <Falla texto={falla} />
          <div className="mt-5 grid gap-2 sm:grid-cols-2">
            <button type="submit" className={BOTON_PRINCIPAL} disabled={ocupado || mirando}>
              {mirando ? "Mirando tus turnos…" : "Ver el resumen"}
            </button>
            {editando && (
              <button type="button" className={BOTON_SECUNDARIO} disabled={ocupado || mirando} onClick={alCerrar}>
                No cambiar nada
              </button>
            )}
          </div>
        </form>
      )}
    </section>
  );
}
