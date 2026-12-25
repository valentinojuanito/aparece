import { useState } from "react";
import { conMayuscula } from "../../_lib/api";
import {
  leerCsvDeTurnos,
  textoDelArchivo,
  TOPE_DE_BYTES,
  type CsvLeido,
  type Profesional,
  type TurnoParaCargar,
} from "../../_lib/csv-turnos";
import { AYUDA, BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, ETIQUETA, Falla } from "../../_lib/ui";
import { diaConNombre } from "../ocupar";

// «Turnos que ya tenías dados»: los que el negocio dio antes de usar el puente entran como horarios ocupados, para que
// no se ofrezcan. De a varios a mano, o con un CSV.
// - El CSV se lee ACÁ, en el navegador (../../_lib/csv-turnos.ts): de cada fila quedan la fecha, la hora, la duración y
//   el profesional. El nombre de la persona, el teléfono y cualquier otra columna se descartan al leer: no quedan en el
//   estado de la página, no se muestran y no viajan.
// - No hay ningún campo para anotar de quién es el turno ni por qué.
// - Acá no se pide nada a la API ni se ve la llave: la página pasa `subir`, que manda una tanda.

export type Resultado = {
  cargados: number;
  ya_estaban: number;
  con_problemas: number;
  filas: { fila: number; ok: boolean; ya_estaba: boolean; motivo: string | null }[];
};

const TANDA = 100;
// Cuánto se espera, y cuántas veces por tanda, cuando la API pide ir más despacio (su ventana es de un minuto).
const SEGUNDOS_DE_ESPERA = 15;
const ESPERAS_POR_TANDA = 5;
const DURACIONES = [15, 20, 30, 40, 45, 60, 75, 90, 120, 150, 180, 240];
const A_LA_VISTA = 6;

type Fila = { dia: string; hora: string; duracion: string; recurso: string };
type Hecho = { cargados: number; yaEstaban: number; conProblemas: { donde: string; motivo: string }[] };

export function TurnosYaDados({
  profesionales,
  hoy,
  subir,
}: {
  profesionales: Profesional[];
  hoy: string;
  // Manda una tanda (hasta 100). Si falla, tira un Error con el texto para mostrar y, en `estado`, el código HTTP.
  subir: (turnos: TurnoParaCargar[]) => Promise<Resultado>;
}) {
  const unico = profesionales.length === 1 ? profesionales[0].id : "";
  const filaVacia = (): Fila => ({ dia: "", hora: "", duracion: "30", recurso: unico });
  const [modo, setModo] = useState<"mano" | "csv">("mano");
  const [filas, setFilas] = useState<Fila[]>(() => [filaVacia()]);
  const [leido, setLeido] = useState<CsvLeido | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [hecho, setHecho] = useState<Hecho | null>(null);
  const [subiendo, setSubiendo] = useState<string | null>(null);
  const nombreDe = (id: string) => profesionales.find((p) => p.id === id)?.nombre ?? "";

  // Si la API dice que llegaron muchos pedidos seguidos (429), espera y manda la misma tanda de nuevo: un archivo largo
  // no se corta por la mitad ni hay que empezarlo de cero. El límite se renueva en un minuto.
  async function subirConPaciencia(tanda: TurnoParaCargar[]): Promise<Resultado> {
    for (let intento = 0; ; intento++) {
      try {
        return await subir(tanda);
      } catch (e) {
        const f = e as { estado?: number; frenada?: boolean };
        if (f.estado !== 429 || f.frenada || intento >= ESPERAS_POR_TANDA) throw e;
        setSubiendo("Son muchos turnos juntos: esperamos unos segundos y seguimos solos…");
        await new Promise((listo) => setTimeout(listo, SEGUNDOS_DE_ESPERA * 1000));
      }
    }
  }

  // De a 100. «donde» dice de dónde salió cada turno, para nombrar el que no entró: «Fila 7 del archivo», «Turno 2».
  async function cargar(turnos: TurnoParaCargar[], donde: (i: number) => string): Promise<boolean> {
    const total: Hecho = { cargados: 0, yaEstaban: 0, conProblemas: [] };
    setFalla(null);
    setHecho(null);
    try {
      for (let desde = 0; desde < turnos.length; desde += TANDA) {
        setSubiendo(turnos.length > TANDA ? `Cargando ${Math.min(desde + TANDA, turnos.length)} de ${turnos.length}…` : "Cargando…");
        const r = await subirConPaciencia(turnos.slice(desde, desde + TANDA));
        total.cargados += r.cargados;
        total.yaEstaban += r.ya_estaban;
        for (const f of r.filas) {
          if (!f.ok && !f.ya_estaba) total.conProblemas.push({ donde: donde(desde + f.fila - 1), motivo: f.motivo ?? "No entró." });
        }
      }
      setHecho(total);
      return true;
    } catch (e) {
      const parte = total.cargados + total.yaEstaban ? " Una parte ya entró: si cargás todo de nuevo, no se duplica nada." : "";
      setFalla(`${(e as Error).message}${parte}`);
      return false;
    } finally {
      setSubiendo(null);
    }
  }

  async function cargarAMano() {
    const turnos: TurnoParaCargar[] = [];
    for (let i = 0; i < filas.length; i++) {
      const f = filas[i];
      if (!f.dia || !f.hora) return setFalla(`Al turno ${i + 1} le falta la fecha o la hora.`);
      if (Number(f.hora.slice(3, 5)) % 5) return setFalla(`En el turno ${i + 1}, la hora va de a 5 minutos (9:00, 9:05, 9:10…).`);
      if (!f.recurso) return setFalla(`En el turno ${i + 1}, elegí con quién es.`);
      turnos.push({ dia: f.dia, hora: f.hora, duracion_minutos: Number(f.duracion), recurso_id: f.recurso });
    }
    if (await cargar(turnos, (i) => `Turno ${i + 1}`)) setFilas([filaVacia()]);
  }

  async function elegirArchivo(archivo: File | undefined) {
    setFalla(null);
    setHecho(null);
    setLeido(null);
    if (!archivo) return;
    if (archivo.size > TOPE_DE_BYTES) return setFalla("El archivo es muy grande (más de 1 MB). Partilo en varios y cargalos de a uno.");
    try {
      // El texto del archivo vive solo dentro de esta función: lo que queda es lo que devuelve el lector.
      setLeido(leerCsvDeTurnos(textoDelArchivo(await archivo.arrayBuffer()), profesionales));
    } catch {
      setFalla("No pudimos leer ese archivo. Guardalo como CSV y probá de nuevo.");
    }
  }

  async function cargarElArchivo() {
    if (!leido?.turnos.length) return;
    if (await cargar(leido.turnos, (i) => `Fila ${leido.filas[i]} del archivo`)) setLeido(null);
  }

  const cambiarFila = (i: number, cambio: Partial<Fila>) => {
    setFalla(null);
    setFilas(filas.map((f, j) => (j === i ? { ...f, ...cambio } : f)));
  };

  return (
    <section className="r-tarjeta mt-4 px-5 py-5" aria-labelledby="ya-dados">
      <h2 id="ya-dados" className="text-[19px] font-bold">
        Turnos que ya tenías dados
      </h2>
      <p className="mt-1 text-[15px] leading-snug text-(--r-texto-2)">
        Los que diste antes de usar Aparecé: cargalos y esos horarios dejan de ofrecerse. Van sin nombre ni teléfono: solo
        el día, la hora, cuánto dura y con quién.
      </p>
      <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Cómo cargarlos">
        <button type="button" className="r-pildora" aria-pressed={modo === "mano"} onClick={() => setModo("mano")}>
          A mano
        </button>
        <button type="button" className="r-pildora" aria-pressed={modo === "csv"} onClick={() => setModo("csv")}>
          Con un archivo CSV
        </button>
      </div>

      {modo === "mano" && (
        <>
          <div className="mt-3 grid gap-3">
            {filas.map((f, i) => (
              <fieldset key={i} className="min-w-0 rounded-2xl border border-(--r-borde) px-4 pt-1 pb-3">
                <legend className="px-1 text-[15px] font-semibold">Turno {i + 1}</legend>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className={`${ETIQUETA} min-w-0`}>
                    Fecha
                    <input type="date" className={CAMPO} min={hoy} value={f.dia} onChange={(e) => cambiarFila(i, { dia: e.target.value })} />
                  </label>
                  <label className={`${ETIQUETA} min-w-0`}>
                    Hora
                    <input type="time" step={300} className={CAMPO} value={f.hora} onChange={(e) => cambiarFila(i, { hora: e.target.value })} />
                  </label>
                </div>
                <label className={`${ETIQUETA} mt-3`}>
                  Duración
                  <select className={CAMPO} value={f.duracion} onChange={(e) => cambiarFila(i, { duracion: e.target.value })}>
                    {DURACIONES.map((d) => (
                      <option key={d} value={d}>
                        {d} minutos
                      </option>
                    ))}
                  </select>
                </label>
                {profesionales.length > 1 && (
                  <label className={`${ETIQUETA} mt-3`}>
                    Profesional
                    <select className={CAMPO} value={f.recurso} onChange={(e) => cambiarFila(i, { recurso: e.target.value })}>
                      <option value="">Elegí con quién</option>
                      {profesionales.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.nombre}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {filas.length > 1 && (
                  <button type="button" className="r-enlace" onClick={() => setFilas(filas.filter((_, j) => j !== i))}>
                    Sacar este turno
                  </button>
                )}
              </fieldset>
            ))}
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            <button
              type="button"
              className={BOTON_SECUNDARIO}
              disabled={subiendo !== null || filas.length >= TANDA}
              onClick={() => setFilas([...filas, { ...filaVacia(), dia: filas[filas.length - 1].dia, recurso: filas[filas.length - 1].recurso }])}
            >
              Agregar otro
            </button>
            <button type="button" className={BOTON_PRINCIPAL} disabled={subiendo !== null} onClick={() => void cargarAMano()}>
              {subiendo ?? "Cargar"}
            </button>
          </div>
        </>
      )}

      {modo === "csv" && (
        <>
          <label className={`${ETIQUETA} mt-3`}>
            Archivo CSV
            <input
              type="file"
              accept=".csv,text/csv,text/plain"
              className={`${CAMPO} py-2.5 text-[15px]`}
              onChange={(e) => {
                const archivo = e.target.files?.[0];
                // Se vacía el campo: elegir el mismo archivo de nuevo lo vuelve a leer.
                e.target.value = "";
                void elegirArchivo(archivo);
              }}
            />
            <span className={AYUDA}>
              Una planilla guardada como CSV, con una fila por turno. La primera fila dice qué es cada columna: fecha,
              hora, duración y profesional. Por ejemplo, un turno: 28/12/2026, 9:30, 30, Dra. Paz. Se lee acá, en tu
              celular.
            </span>
          </label>
          {leido?.falla && <Falla texto={leido.falla} />}
          {leido && !leido.falla && (
            <div className="r-aparecer mt-3" role="group" aria-label="Vista previa del archivo">
              <p role="status" className="r-aviso bg-(--r-marca-suave)">
                <span className="font-semibold">
                  {leido.turnos.length === 1 ? "1 turno para cargar." : `${leido.turnos.length} turnos para cargar.`}
                </span>{" "}
                Del archivo se usan solo la fecha, la hora, la duración y el profesional: lo demás no sale de tu celular.
              </p>
              {leido.turnos.length > 0 && (
                <ul className="mt-2 divide-y divide-(--r-borde) text-[15px] leading-snug">
                  {leido.turnos.slice(0, A_LA_VISTA).map((t, i) => (
                    <li key={i} className="py-2">
                      <span className="font-semibold">
                        {conMayuscula(diaConNombre(t.dia))}, {t.hora}
                      </span>
                      <span className="block text-(--r-texto-2)">
                        {t.duracion_minutos} minutos
                        {profesionales.length > 1 && ` · ${nombreDe(t.recurso_id)}`}
                      </span>
                    </li>
                  ))}
                  {leido.turnos.length > A_LA_VISTA && (
                    <li className="py-2 text-(--r-texto-2)">Y {leido.turnos.length - A_LA_VISTA} más.</li>
                  )}
                </ul>
              )}
              {leido.sinLeer.length > 0 && (
                <div className="r-aviso mt-2 bg-(--r-sena-fondo) text-(--r-sena)">
                  <p className="font-semibold">
                    {leido.sinLeer.length === 1 ? "1 fila no se pudo leer y no se carga:" : `${leido.sinLeer.length} filas no se pudieron leer y no se cargan:`}
                  </p>
                  <ul className="mt-1 list-disc pl-5">
                    {leido.sinLeer.slice(0, 20).map((f) => (
                      <li key={f.fila}>
                        Fila {f.fila}: {f.motivo}
                      </li>
                    ))}
                    {leido.sinLeer.length > 20 && <li>Y {leido.sinLeer.length - 20} más.</li>}
                  </ul>
                </div>
              )}
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                <button
                  type="button"
                  className={BOTON_PRINCIPAL}
                  disabled={subiendo !== null || !leido.turnos.length}
                  onClick={() => void cargarElArchivo()}
                >
                  {subiendo ?? "Cargar"}
                </button>
                <button type="button" className={BOTON_SECUNDARIO} disabled={subiendo !== null} onClick={() => setLeido(null)}>
                  No cargar nada
                </button>
              </div>
            </div>
          )}
        </>
      )}

      <Falla texto={falla} />
      {hecho && (
        <div role="status" className="r-aviso r-aparecer mt-3 bg-(--r-ok-fondo) text-(--r-ok)">
          <p className="font-semibold">
            Cargados: {hecho.cargados} · Ya estaban: {hecho.yaEstaban} · Con problemas: {hecho.conProblemas.length}
          </p>
          {hecho.conProblemas.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-(--r-texto)">
              {hecho.conProblemas.map((f) => (
                <li key={f.donde}>
                  {f.donde}: {f.motivo}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
