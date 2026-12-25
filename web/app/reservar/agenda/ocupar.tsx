import { useMemo, useState } from "react";
import { conMayuscula, diaLargo, entreDias, duracion } from "../_lib/api";
import { AYUDA, BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, ETIQUETA, Falla } from "../_lib/ui";

// Los dos paneles del dueño en su agenda: «Ocupar horario» (un turno que dio por fuera) y «Cerrar días». Acá no se
// pide nada a la API: la página pasa `enviar`, que manda la llave y devuelve la falla, si hubo.

export type Bloqueo = {
  id: string | null;
  dia: string;
  hora: string;
  hora_fin: string;
  recurso_id: string | null;
  profesional: string;
  rotulo: string | null;
};
export type Cierre = {
  id: string | null;
  desde: string;
  hasta: string;
  recurso_id: string | null;
  profesional: string | null;
};
export type ParaOcupar = {
  grilla_minutos: number;
  profesionales: { id: string; nombre: string; atencion: { dia: number; desde: number; hasta: number }[] }[];
  servicios: { id: string; nombre: string; duracion_minutos: number }[];
};
// Un feriado nacional que viene y si el negocio atiende ese día. «solo»: si atienden algunos y no todos (cargaron
// «otro horario un día»), quiénes; los demás siguen cerrados por el feriado.
export type Feriado = {
  dia: string;
  nombre: string;
  atiende: boolean;
  solo?: { recurso_id: string; profesional: string }[];
};
// Un rato ya tomado en la agenda de alguien, por un turno o por un bloqueo.
export type Tomado = { dia: string; hora: string; hora_fin: string; profesional: string };

export const ROTULOS: Record<string, string> = { whatsapp: "WhatsApp", telefono: "Teléfono", mostrador: "Mostrador" };
const DURACIONES = [15, 20, 30, 40, 45, 60, 90, 120, 180, 240];

export const minutosDe = (hora: string) => Number(hora.slice(0, 2)) * 60 + Number(hora.slice(3, 5));
const horaDeMinutos = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
// 0 = lunes … 6 = domingo, como en la API.
const diaDeLaSemana = (fecha: string) => (new Date(`${fecha}T12:00:00Z`).getUTCDay() + 6) % 7;
const NOMBRES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"];
// «miércoles 16 de diciembre»
export const diaConNombre = (fecha: string) => `${NOMBRES[diaDeLaSemana(fecha)]} ${diaLargo(fecha)}`;
export const rangoDeDias = (c: { desde: string; hasta: string }) =>
  c.desde === c.hasta ? conMayuscula(diaConNombre(c.desde)) : `Del ${diaConNombre(c.desde)} al ${diaConNombre(c.hasta)}`;
const estaCerrado = (cierres: Cierre[], dia: string, recurso: string) =>
  cierres.some((c) => c.desde <= dia && dia <= c.hasta && (c.recurso_id === null || c.recurso_id === recurso));

function Pildora({ elegida, alTocar, children }: { elegida: boolean; alTocar: () => void; children: React.ReactNode }) {
  return (
    <button type="button" className="r-pildora" aria-pressed={elegida} onClick={alTocar}>
      {children}
    </button>
  );
}

function ElegirDia({
  hoy,
  manana,
  dia,
  alElegir,
}: {
  hoy: string;
  manana: string;
  dia: string;
  alElegir: (dia: string) => void;
}) {
  const [otro, setOtro] = useState(false);
  return (
    <div role="group" aria-label="Día" className="mt-4">
      <p className={ETIQUETA}>¿Qué día?</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {[
          { valor: hoy, texto: "Hoy" },
          { valor: manana, texto: "Mañana" },
        ].map((d) => (
          <Pildora
            key={d.valor}
            elegida={!otro && dia === d.valor}
            alTocar={() => {
              setOtro(false);
              alElegir(d.valor);
            }}
          >
            {d.texto}
          </Pildora>
        ))}
        <Pildora elegida={otro} alTocar={() => setOtro(true)}>
          Otro día
        </Pildora>
      </div>
      {otro && (
        <label className={`${ETIQUETA} mt-3`}>
          Fecha
          <input
            type="date"
            className={CAMPO}
            min={hoy}
            value={dia}
            onChange={(e) => e.target.value && alElegir(e.target.value)}
          />
        </label>
      )}
    </div>
  );
}

type Panel = {
  hoy: string;
  manana: string;
  para: ParaOcupar;
  cierres: Cierre[];
  enviando: boolean;
  alCerrar: () => void;
};

export function PanelOcupar({
  hoy,
  manana,
  ahora,
  para,
  tomados,
  cierres,
  enviando,
  enviar,
  alCerrar,
}: Panel & {
  ahora: string;
  tomados: Tomado[];
  enviar: (cuerpo: Record<string, unknown>) => Promise<string | null>;
}) {
  const [dia, setDia] = useState(hoy);
  const [recurso, setRecurso] = useState(para.profesionales[0]?.id ?? "");
  const [servicio, setServicio] = useState(para.servicios[0]?.id ?? "");
  const [minutos, setMinutos] = useState(30);
  const [rotulo, setRotulo] = useState("");
  const [otraHora, setOtraHora] = useState("");
  const [falla, setFalla] = useState<string | null>(null);
  const quien = para.profesionales.find((p) => p.id === recurso);
  const dura = para.servicios.find((s) => s.id === servicio)?.duracion_minutos ?? minutos;
  const cerrado = estaCerrado(cierres, dia, recurso);

  // Las horas de su horario de atención que se ven libres. Es solo para no tipear: si está libre lo decide la API.
  const horas = useMemo(() => {
    if (!quien || cerrado) return [];
    const ocupados = tomados.filter((t) => t.dia === dia && t.profesional === quien.nombre);
    const salida: number[] = [];
    for (const rato of quien.atencion.filter((a) => a.dia === diaDeLaSemana(dia))) {
      for (let m = rato.desde; m < rato.hasta; m += para.grilla_minutos) {
        if (dia === hoy && m + dura <= minutosDe(ahora)) continue;
        if (ocupados.some((t) => m < minutosDe(t.hora_fin) && m + dura > minutosDe(t.hora))) continue;
        salida.push(m);
      }
    }
    return salida;
  }, [quien, cerrado, tomados, dia, hoy, ahora, dura, para.grilla_minutos]);

  async function ocupar(hora: string) {
    setFalla(null);
    setFalla(
      await enviar({
        dia,
        hora,
        recurso_id: recurso,
        ...(servicio ? { servicio_id: servicio } : { duracion_minutos: minutos }),
        ...(rotulo ? { rotulo } : {}),
      }),
    );
  }

  return (
    <section aria-label="Ocupar horario" className="r-tarjeta r-aparecer mt-3 px-5 py-5">
      <h2 className="titular text-[20px] font-bold">Ocupar un horario</h2>
      <p className={AYUDA}>Para un turno que diste por fuera. Tocá la hora y deja de ofrecerse.</p>
      <ElegirDia hoy={hoy} manana={manana} dia={dia} alElegir={setDia} />
      {para.profesionales.length > 1 && (
        <label className={`${ETIQUETA} mt-4`}>
          ¿Con quién?
          <select className={CAMPO} value={recurso} onChange={(e) => setRecurso(e.target.value)}>
            {para.profesionales.map((p) => (
              <option key={p.id} value={p.id}>
                {p.nombre}
              </option>
            ))}
          </select>
        </label>
      )}
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <label className={ETIQUETA}>
          ¿Cuánto dura?
          <select className={CAMPO} value={servicio} onChange={(e) => setServicio(e.target.value)}>
            {para.servicios.map((s) => (
              <option key={s.id} value={s.id}>
                {s.nombre} ({duracion(s.duracion_minutos)})
              </option>
            ))}
            <option value="">Otra duración</option>
          </select>
        </label>
        {!servicio && (
          <label className={ETIQUETA}>
            Duración
            <select className={CAMPO} value={minutos} onChange={(e) => setMinutos(Number(e.target.value))}>
              {DURACIONES.map((m) => (
                <option key={m} value={m}>
                  {duracion(m)}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <div role="group" aria-label="Por dónde lo diste" className="mt-4">
        <p className={ETIQUETA}>¿Por dónde lo diste? (opcional)</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {Object.entries(ROTULOS).map(([codigo, texto]) => (
            <Pildora key={codigo} elegida={rotulo === codigo} alTocar={() => setRotulo(rotulo === codigo ? "" : codigo)}>
              {texto}
            </Pildora>
          ))}
        </div>
      </div>
      <div role="group" aria-label="Hora" className="mt-4">
        <p className={ETIQUETA}>¿A qué hora empieza?</p>
        {horas.length ? (
          <div className="mt-2 grid grid-cols-4 gap-2">
            {horas.map((m) => (
              <button
                key={m}
                type="button"
                className="r-pildora px-0"
                disabled={enviando}
                aria-label={`Ocupar a las ${horaDeMinutos(m)}`}
                onClick={() => void ocupar(horaDeMinutos(m))}
              >
                {horaDeMinutos(m)}
              </button>
            ))}
          </div>
        ) : (
          <p className="mt-2 text-[15px] text-(--r-texto-2)">
            {cerrado ? "Ese día está cerrado: no se ofrecen turnos." : "No queda ninguna hora libre de tu horario ese día."}
          </p>
        )}
        <form
          className="mt-3 flex items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (otraHora) void ocupar(otraHora);
          }}
        >
          <label className={`${ETIQUETA} flex-1`}>
            Otra hora
            <input
              type="time"
              step={300}
              className={CAMPO}
              value={otraHora}
              onChange={(e) => setOtraHora(e.target.value)}
            />
          </label>
          <button type="submit" className={`${BOTON_SECUNDARIO} w-auto`} disabled={enviando || !otraHora}>
            Ocupar
          </button>
        </form>
      </div>
      <Falla texto={falla} />
      <button type="button" className="r-enlace mt-2" onClick={alCerrar}>
        Volver a la agenda
      </button>
    </section>
  );
}

export function PanelCerrar({
  hoy,
  manana,
  para,
  cierres,
  enviando,
  enviar,
  alCerrar,
}: Panel & { enviar: (cuerpo: Record<string, unknown>) => Promise<string | null> }) {
  const [desde, setDesde] = useState(hoy);
  const [hasta, setHasta] = useState("");
  const [recurso, setRecurso] = useState("");
  const [falla, setFalla] = useState<string | null>(null);
  const yaCerrado = !hasta && cierres.some((c) => c.recurso_id === null && c.desde <= desde && desde <= c.hasta);
  return (
    <section aria-label="Cerrar días" className="r-tarjeta r-aparecer mt-3 px-5 py-5">
      <h2 className="titular text-[20px] font-bold">Cerrar días</h2>
      <p className={AYUDA}>
        Un día o las vacaciones. Los turnos que ya diste siguen en pie y te quedan arriba, en «Hay que moverlos». Para
        unas horas o algo que se repite, usá «No atiendo».
      </p>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setFalla(null);
          setFalla(
            await enviar({ desde, ...(hasta ? { hasta } : {}), ...(recurso ? { recurso_id: recurso } : {}) }),
          );
        }}
      >
        <ElegirDia
          hoy={hoy}
          manana={manana}
          dia={desde}
          alElegir={(d) => {
            setDesde(d);
            if (hasta && hasta < d) setHasta("");
          }}
        />
        <label className={`${ETIQUETA} mt-4`}>
          Hasta (si son varios días)
          <input type="date" className={CAMPO} min={desde} value={hasta} onChange={(e) => setHasta(e.target.value)} />
        </label>
        {para.profesionales.length > 1 && (
          <label className={`${ETIQUETA} mt-4`}>
            ¿La agenda de quién?
            <select className={CAMPO} value={recurso} onChange={(e) => setRecurso(e.target.value)}>
              <option value="">Todo el negocio</option>
              {para.profesionales.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.nombre}
                </option>
              ))}
            </select>
          </label>
        )}
        {yaCerrado && <p className="mt-3 text-[15px] text-(--r-texto-2)">Ese día ya está cerrado.</p>}
        <Falla texto={falla} />
        <button type="submit" className={`${BOTON_PRINCIPAL} mt-4`} disabled={enviando || yaCerrado}>
          {hasta && hasta !== desde ? `Cerrar ${entreDias(desde, hasta)}` : "Cerrar el día"}
        </button>
      </form>
      <button type="button" className="r-enlace mt-2" onClick={alCerrar}>
        Volver a la agenda
      </button>
    </section>
  );
}
