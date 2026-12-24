import { useState } from "react";
import { conMayuscula, diaSiguiente } from "../../_lib/api";
import {
  aSemana,
  aTramos,
  EditorDeRatos,
  EditorDeSemana,
  loQueFallaEnLaSemana,
  loQueFallaEnLosRatos,
  ratosEnTexto,
  ratosParaLaApi,
  SemanaDibujada,
  semanaEnTexto,
  type Rato,
  type Semana,
  type Tramo,
} from "../../_lib/semana";
import { AYUDA, BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, ETIQUETA, Falla } from "../../_lib/ui";
import { diaConNombre } from "../ocupar";

// La tarjeta de un profesional en «Mis horarios»: su semana dibujada, lo cargado para más adelante, los días sueltos y
// los dos paneles para cambiar. Acá no se pide nada a la API ni se ve la llave: la página pasa las tres acciones, que
// devuelven la falla (o null si salió bien).

export type Profesional = {
  id: string;
  nombre: string;
  horario: Tramo[];
  proximas: { vale_desde: string; horario: Tramo[] }[];
  dias_sueltos: { dia: string; dia_semana: string; horario: Rato[] }[];
};

type Accion = Promise<string | null>;

export function TarjetaDeProfesional({
  profesional: p,
  hoy,
  ocupado,
  guardarSemana,
  guardarDia,
  quitarDia,
}: {
  profesional: Profesional;
  // Hoy en Argentina, AAAA-MM-DD.
  hoy: string;
  ocupado: boolean;
  guardarSemana: (horario: Tramo[], valeDesde: string | null) => Accion;
  guardarDia: (dia: string, horario: Rato[]) => Accion;
  quitarDia: (dia: string) => Accion;
}) {
  const [panel, setPanel] = useState<"semana" | "dia" | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const abrir = (cual: "semana" | "dia") => {
    setFalla(null);
    setPanel(panel === cual ? null : cual);
  };
  return (
    <section className="r-tarjeta mt-4 px-5 py-5" aria-label={`Horario de ${p.nombre}`}>
      <h2 className="mb-3 text-[19px] leading-snug font-bold break-words">{p.nombre}</h2>
      <SemanaDibujada horario={p.horario} />

      {p.proximas.length > 0 && (
        <div className="mt-4">
          <h3 className="text-[16px] font-bold">Para más adelante</h3>
          <ul className="mt-1 grid gap-2">
            {p.proximas.map((s) => (
              <li key={s.vale_desde} className="r-aviso bg-(--r-marca-suave)">
                <span className="font-semibold">Desde el {diaConNombre(s.vale_desde)}:</span>{" "}
                {semanaEnTexto(s.horario).toLowerCase()}
              </li>
            ))}
          </ul>
        </div>
      )}

      {p.dias_sueltos.length > 0 && (
        <div className="mt-4">
          <h3 className="text-[16px] font-bold">Días con otro horario</h3>
          <ul className="mt-1 grid gap-2">
            {p.dias_sueltos.map((d) => (
              <li key={d.dia} className="flex flex-wrap items-center justify-between gap-x-3 rounded-2xl bg-(--r-ocupado-fondo) px-4 py-1">
                <span className="py-2.5 text-[16px]">
                  <span className="font-semibold">{conMayuscula(diaConNombre(d.dia))}:</span> {ratosEnTexto(d.horario)}
                </span>
                <button
                  type="button"
                  className="r-enlace"
                  disabled={ocupado}
                  aria-label={`Quitar el horario del ${diaConNombre(d.dia)}`}
                  onClick={async () => setFalla(await quitarDia(d.dia))}
                >
                  Quitar
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-4 grid gap-2 sm:grid-cols-2">
        <button type="button" className={BOTON_SECUNDARIO} aria-expanded={panel === "semana"} onClick={() => abrir("semana")}>
          Cambiar horario
        </button>
        <button type="button" className={BOTON_SECUNDARIO} aria-expanded={panel === "dia"} onClick={() => abrir("dia")}>
          Un día con otro horario
        </button>
      </div>
      {panel === "semana" && (
        <CambiarLaSemana
          nombre={p.nombre}
          horario={p.horario}
          hoy={hoy}
          ocupado={ocupado}
          guardar={guardarSemana}
          alCerrar={() => setPanel(null)}
        />
      )}
      {panel === "dia" && (
        <OtroHorarioUnDia nombre={p.nombre} hoy={hoy} ocupado={ocupado} guardar={guardarDia} alCerrar={() => setPanel(null)} />
      )}
      <Falla texto={falla} />
    </section>
  );
}

function CambiarLaSemana({
  nombre,
  horario,
  hoy,
  ocupado,
  guardar,
  alCerrar,
}: {
  nombre: string;
  horario: Tramo[];
  hoy: string;
  ocupado: boolean;
  guardar: (horario: Tramo[], valeDesde: string | null) => Accion;
  alCerrar: () => void;
}) {
  const [semana, setSemana] = useState<Semana>(() => aSemana(horario));
  const [otraFecha, setOtraFecha] = useState(false);
  const [fecha, setFecha] = useState("");
  const [falla, setFalla] = useState<string | null>(null);
  const manana = diaSiguiente(hoy);
  const mal = loQueFallaEnLaSemana(semana);

  async function enviar() {
    if (mal) return setFalla(mal);
    if (otraFecha && (!fecha || fecha <= hoy)) return setFalla("Elegí desde qué día vale: tiene que ser de mañana en adelante.");
    setFalla(null);
    const noSalio = await guardar(aTramos(semana), otraFecha ? fecha : null);
    if (noSalio) setFalla(noSalio);
    else alCerrar();
  }

  return (
    <div className="r-aparecer mt-4 border-t border-(--r-borde) pt-3" role="group" aria-label={`Cambiar el horario de ${nombre}`}>
      <h3 className="text-[17px] font-bold">Cambiar el horario</h3>
      <p className="text-[14px] leading-snug text-(--r-texto-2)">
        Es la semana de siempre: se repite sola. Los turnos que ya diste no se tocan.
      </p>
      <EditorDeSemana
        semana={semana}
        cambiar={(nueva) => {
          setFalla(null);
          setSemana(nueva);
        }}
      />
      <div role="group" aria-label="Desde cuándo vale" className="mt-3">
        <p className={ETIQUETA}>¿Desde cuándo vale?</p>
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" className="r-pildora" aria-pressed={!otraFecha} onClick={() => setOtraFecha(false)}>
            Desde hoy
          </button>
          <button type="button" className="r-pildora" aria-pressed={otraFecha} onClick={() => setOtraFecha(true)}>
            Otra fecha
          </button>
        </div>
        {otraFecha && (
          <label className={`${ETIQUETA} mt-3`}>
            Vale desde
            <input
              type="date"
              className={CAMPO}
              min={manana}
              value={fecha}
              onChange={(e) => {
                setFalla(null);
                setFecha(e.target.value);
              }}
            />
            <span className={AYUDA}>Hasta ese día sigue el horario de ahora.</span>
          </label>
        )}
      </div>
      <div role="status" className="r-aviso mt-4 bg-(--r-marca-suave)">
        <p className="font-semibold">Va a quedar así</p>
        {mal ? (
          <p>{mal}</p>
        ) : (
          <p>
            {semanaEnTexto(aTramos(semana))}.{" "}
            {otraFecha ? (fecha ? `Vale desde el ${diaConNombre(fecha)}.` : "Falta elegir desde qué día vale.") : "Vale desde hoy."}
          </p>
        )}
      </div>
      <Falla texto={falla} />
      <div className="mt-4 grid gap-2 sm:grid-cols-2">
        <button type="button" className={BOTON_PRINCIPAL} disabled={ocupado} onClick={() => void enviar()}>
          {ocupado ? "Guardando…" : "Guardar el horario"}
        </button>
        <button type="button" className={BOTON_SECUNDARIO} disabled={ocupado} onClick={alCerrar}>
          No cambiar nada
        </button>
      </div>
    </div>
  );
}

function OtroHorarioUnDia({
  nombre,
  hoy,
  ocupado,
  guardar,
  alCerrar,
}: {
  nombre: string;
  hoy: string;
  ocupado: boolean;
  guardar: (dia: string, horario: Rato[]) => Accion;
  alCerrar: () => void;
}) {
  const [dia, setDia] = useState("");
  const [ratos, setRatos] = useState<Rato[]>([{ desde: "09:00", hasta: "13:00" }]);
  const [falla, setFalla] = useState<string | null>(null);

  async function enviar() {
    if (!dia || dia < hoy) return setFalla("Elegí el día: de hoy en adelante.");
    const mal = loQueFallaEnLosRatos(ratos, "Ese día");
    if (mal) return setFalla(mal);
    setFalla(null);
    const noSalio = await guardar(dia, ratosParaLaApi(ratos));
    if (noSalio) setFalla(noSalio);
    else alCerrar();
  }

  return (
    <div className="r-aparecer mt-4 border-t border-(--r-borde) pt-3" role="group" aria-label={`Un día con otro horario para ${nombre}`}>
      <h3 className="text-[17px] font-bold">Un día con otro horario</h3>
      <p className="text-[14px] leading-snug text-(--r-texto-2)">
        Ese día vale este horario y no el de la semana. Sirve también para abrir un día que normalmente no atendés. Para
        no atender un día, cerralo desde la agenda.
      </p>
      <label className={`${ETIQUETA} mt-3`}>
        ¿Qué día?
        <input
          type="date"
          className={CAMPO}
          min={hoy}
          value={dia}
          onChange={(e) => {
            setFalla(null);
            setDia(e.target.value);
          }}
        />
      </label>
      <p className={`${ETIQUETA} mt-3 mb-1.5`}>¿En qué horario atendés ese día?</p>
      <EditorDeRatos
        ratos={ratos}
        minimo={1}
        dia="ese día"
        cambiar={(nuevos) => {
          setFalla(null);
          setRatos(nuevos);
        }}
      />
      {dia && !loQueFallaEnLosRatos(ratos, "Ese día") && (
        <p role="status" className="r-aviso mt-2 bg-(--r-marca-suave)">
          El {diaConNombre(dia)} atendés {ratosEnTexto(ratos)}.
        </p>
      )}
      <Falla texto={falla} />
      <div className="mt-4 grid gap-2 sm:grid-cols-2">
        <button type="button" className={BOTON_PRINCIPAL} disabled={ocupado} onClick={() => void enviar()}>
          {ocupado ? "Guardando…" : "Guardar ese día"}
        </button>
        <button type="button" className={BOTON_SECUNDARIO} disabled={ocupado} onClick={alCerrar}>
          No cambiar nada
        </button>
      </div>
    </div>
  );
}
