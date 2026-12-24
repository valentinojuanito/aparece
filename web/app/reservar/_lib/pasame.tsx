import { useState } from "react";
import { recursoDe } from "./csv-turnos";
import { SemanaDibujada, semanaEnTexto, type Tramo } from "./semana";
import { AYUDA, BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, ETIQUETA, Falla } from "./ui";

// «Pasame tu horario»: el horario como lo escribiría el negocio → un borrador dibujado → confirmar. Lo usan «Mis
// horarios» (/reservar/agenda/horarios) y el alta del panel.
// - Acá no se pide nada a la API ni se ve ninguna llave: la pantalla pasa `armar` (que arma el borrador) y `aplicar`.
// - El texto es un dato: viaja tal cual y lo que vuelve se muestra como texto. El borrador no cambia nada: recién al
//   tocar el botón de confirmar se llama a `aplicar`.
// - «Pegar turnera» es lo mismo con el JSON de formato fijo (api/app/reservas/turnera_texto.py, TurneraPegada).

export type ProfesionalDelBorrador = { nombre: string | null; horario: Tramo[] };
export type Borrador = {
  grilla_minutos: number | null;
  profesionales: ProfesionalDelBorrador[];
  preguntas: string[];
  sin_entender: string[];
};
// A quién se le puede poner un horario: los profesionales del negocio (o los del formulario del alta).
export type Destino = { id: string; nombre: string };
export type Asignado = Destino & { horario: Tramo[] };
export type Pedido = { texto: string } | { turnera: unknown };

const LARGO_MAXIMO = 2000;
const EJEMPLO = "Lunes a viernes de 9 a 13 y de 15 a 19, sábados de 9 a 12, cada 30. La Dra. Paz solo martes y jueves.";
const NADIE = "";

// A quién va cada horario del borrador que tiene nombre: el profesional que se llama así, o nadie si no coincide.
// Uno que vino sin horario no se aplica solo: dejaría a esa persona sin atender.
function emparejar(borrador: Borrador, destinos: Destino[]): string[] {
  const usados = new Set<string>();
  return borrador.profesionales.map((p) => {
    if (p.nombre === null || !p.horario.length) return NADIE;
    const id = recursoDe(p.nombre, destinos) ?? NADIE;
    if (!id || usados.has(id)) return NADIE;
    usados.add(id);
    return id;
  });
}

// Qué le queda a cada uno: los que tienen nombre, a quien se eligió; el que no tiene nombre, a todos los demás.
function asignar(borrador: Borrador, destinos: Destino[], eleccion: string[]): { asignados: Asignado[]; repetido: boolean } {
  const horarios = new Map<string, Tramo[]>();
  let repetido = false;
  borrador.profesionales.forEach((p, i) => {
    const id = eleccion[i];
    if (p.nombre === null || !id) return;
    if (horarios.has(id)) repetido = true;
    horarios.set(id, p.horario);
  });
  const general = borrador.profesionales.find((p) => p.nombre === null);
  if (general?.horario.length) {
    for (const d of destinos) if (!horarios.has(d.id)) horarios.set(d.id, general.horario);
  }
  const asignados = destinos.flatMap((d) => {
    const horario = horarios.get(d.id);
    return horario ? [{ ...d, horario }] : [];
  });
  return { asignados, repetido };
}

export function PasameTuHorario({
  destinos,
  armar,
  aplicar,
  confirmar,
  antes,
  despues,
  sobreLaGrilla,
}: {
  destinos: Destino[];
  // Pide el borrador a la API. Si falla, tira un Error con el texto para mostrar.
  armar: (pedido: Pedido) => Promise<Borrador>;
  // Publica (o carga en el formulario) lo que se confirmó. Devuelve la falla, o null si salió bien.
  aplicar: (asignados: Asignado[], borrador: Borrador) => Promise<string | null>;
  // El texto del botón que confirma: «Confirmar», «Usar este horario».
  confirmar: string;
  // Qué pasa hasta que se confirma, en una línea.
  antes: string;
  // Qué decir cuando salió bien, con los nombres de a quiénes les tocó.
  despues: (nombres: string) => string;
  // Qué decir de «cada cuántos minutos», si el texto lo trae.
  sobreLaGrilla: (minutos: number) => string | null;
}) {
  const [texto, setTexto] = useState("");
  const [pegada, setPegada] = useState("");
  const [borrador, setBorrador] = useState<Borrador | null>(null);
  const [eleccion, setEleccion] = useState<string[]>([]);
  const [falla, setFalla] = useState<string | null>(null);
  const [listo, setListo] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState<"armar" | "aplicar" | null>(null);

  async function pedirBorrador(pedido: Pedido) {
    setOcupado("armar");
    setFalla(null);
    setListo(null);
    setBorrador(null);
    try {
      const nuevo = await armar(pedido);
      setBorrador(nuevo);
      setEleccion(emparejar(nuevo, destinos));
    } catch (e) {
      setFalla((e as Error).message);
    } finally {
      setOcupado(null);
    }
  }

  function armarConLaPegada() {
    let turnera: unknown;
    try {
      turnera = JSON.parse(pegada);
    } catch {
      turnera = null;
    }
    // Lo que no es un JSON con forma de objeto no se manda.
    if (turnera === null || typeof turnera !== "object" || Array.isArray(turnera)) {
      setBorrador(null);
      setListo(null);
      setFalla("Eso no es una turnera con el formato fijo: tiene que ser un JSON, que empieza con { y termina con }. No se mandó nada.");
      return;
    }
    void pedirBorrador({ turnera });
  }

  const { asignados, repetido } = borrador ? asignar(borrador, destinos, eleccion) : { asignados: [], repetido: false };

  async function confirmarBorrador() {
    if (!borrador || repetido || !asignados.length) return;
    setOcupado("aplicar");
    setFalla(null);
    const noSalio = await aplicar(asignados, borrador);
    setOcupado(null);
    if (noSalio) return setFalla(noSalio);
    setBorrador(null);
    setTexto("");
    setPegada("");
    setListo(despues(asignados.map((a) => a.nombre).join(", ")));
  }

  return (
    <section className="r-tarjeta mt-4 px-5 py-5" aria-labelledby="pasame">
      <h2 id="pasame" className="text-[19px] font-bold">
        Pasame tu horario
      </h2>
      <p className="mt-1 text-[15px] leading-snug text-(--r-texto-2)">
        Escribilo como se lo dirías a alguien y armamos un borrador para que lo mires. {antes}
      </p>
      <label className={`${ETIQUETA} mt-3`}>
        Tu horario, en palabras
        <textarea
          className={`${CAMPO} min-h-28`}
          rows={4}
          maxLength={LARGO_MAXIMO}
          placeholder={EJEMPLO}
          value={texto}
          onChange={(e) => setTexto(e.target.value)}
        />
        <span className={AYUDA}>Solo días, horas y quién atiende. Hasta {LARGO_MAXIMO} letras.</span>
      </label>
      <button
        type="button"
        className={`${BOTON_SECUNDARIO} mt-3`}
        disabled={ocupado !== null || !texto.trim()}
        onClick={() => void pedirBorrador({ texto })}
      >
        {ocupado === "armar" ? "Armando el borrador…" : "Armar borrador"}
      </button>
      <details className="mt-1">
        <summary className="r-enlace cursor-pointer">Pegar turnera</summary>
        <p className="text-[14px] leading-snug text-(--r-texto-2)">
          Si te pasaron la turnera con el formato fijo (un texto que empieza con una llave), pegala acá. Se dibuja igual,
          para mirarla antes de confirmar.
        </p>
        <label className={`${ETIQUETA} mt-3`}>
          Turnera con formato fijo
          <textarea
            className={`${CAMPO} min-h-28 font-mono text-[14px]`}
            rows={4}
            spellCheck={false}
            autoCapitalize="none"
            autoCorrect="off"
            value={pegada}
            onChange={(e) => setPegada(e.target.value)}
          />
        </label>
        <button
          type="button"
          className={`${BOTON_SECUNDARIO} mt-3 mb-2`}
          disabled={ocupado !== null || !pegada.trim()}
          onClick={armarConLaPegada}
        >
          Armar borrador con la turnera
        </button>
      </details>
      {listo && (
        <p role="status" className="r-aviso r-aparecer mt-3 bg-(--r-ok-fondo) text-(--r-ok)">
          {listo}
        </p>
      )}
      {borrador && (
        <div className="r-aparecer mt-4 border-t border-(--r-borde) pt-4" role="group" aria-label="Borrador del horario">
          <p className="r-estado r-estado-sena">Borrador: todavía no cambió nada</p>
          {borrador.preguntas.length > 0 && (
            <div className="r-aviso mt-3 bg-(--r-sena-fondo) text-(--r-sena)">
              <p className="font-semibold">Antes de confirmar, falta saber:</p>
              <ul className="mt-1 list-disc pl-5">
                {borrador.preguntas.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            </div>
          )}
          {borrador.sin_entender.length > 0 && (
            <div className="r-aviso mt-3 bg-(--r-neutro-fondo) text-(--r-neutro)">
              <p className="font-semibold">Esto no lo usé:</p>
              <ul className="mt-1 list-disc pl-5">
                {borrador.sin_entender.map((p) => (
                  <li key={p} className="break-words">
                    {p}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {borrador.grilla_minutos !== null && sobreLaGrilla(borrador.grilla_minutos) && (
            <p className="mt-3 text-[15px] leading-snug">{sobreLaGrilla(borrador.grilla_minutos)}</p>
          )}
          <ul className="mt-3 grid gap-4">
            {borrador.profesionales.map((p, i) => {
              // El que no tiene nombre va a los que no se eligieron para ningún otro.
              const libres = destinos.filter((d) => !eleccion.some((id, j) => id === d.id && borrador.profesionales[j]?.nombre !== null));
              return (
                <li key={p.nombre ?? "todos"} className="rounded-2xl border border-(--r-borde) px-4 py-4">
                  <h3 className="mb-2 text-[17px] font-bold break-words">
                    {p.nombre ?? (borrador.profesionales.length > 1 ? "Todos los demás" : "El horario")}
                  </h3>
                  <SemanaDibujada horario={p.horario} />
                  {p.nombre === null ? (
                    <p className="mt-2 text-[15px] leading-snug text-(--r-texto-2)">
                      {!p.horario.length
                        ? "No se entendió ningún horario: no se aplica."
                        : libres.length
                          ? `Va a: ${libres.map((d) => d.nombre).join(", ")}.`
                          : "No queda nadie sin nombrar aparte: no se aplica."}
                    </p>
                  ) : (
                    <label className={`${ETIQUETA} mt-3`}>
                      ¿A quién va?
                      <select
                        className={CAMPO}
                        value={eleccion[i] ?? NADIE}
                        onChange={(e) => setEleccion(eleccion.map((x, j) => (j === i ? e.target.value : x)))}
                      >
                        <option value={NADIE}>No aplicar</option>
                        {destinos.map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.nombre}
                          </option>
                        ))}
                      </select>
                      {!eleccion[i] && (
                        <span className={AYUDA}>
                          {p.horario.length
                            ? "No encontramos a nadie con ese nombre: elegí a quién va, o dejalo sin aplicar."
                            : "Vino sin horario. Si lo aplicás, esa persona queda sin atender."}
                        </span>
                      )}
                    </label>
                  )}
                </li>
              );
            })}
          </ul>
          <div className="mt-4">
            <p className="text-[15px] font-semibold">Al tocar «{confirmar}»:</p>
            <ul className="mt-1 grid gap-1 text-[15px] leading-snug">
              {destinos.map((d) => {
                const suyo = asignados.find((a) => a.id === d.id);
                return (
                  <li key={d.id} className="break-words">
                    <span className="font-semibold">{d.nombre}:</span>{" "}
                    {suyo ? semanaEnTexto(suyo.horario).toLowerCase() : <span className="text-(--r-texto-2)">queda como está</span>}
                  </li>
                );
              })}
            </ul>
          </div>
          {repetido && <Falla texto="Dos horarios del borrador van a la misma persona: elegí a quién va cada uno." />}
          <div className="mt-4 grid gap-2 sm:grid-cols-2">
            <button
              type="button"
              className={BOTON_PRINCIPAL}
              disabled={ocupado !== null || repetido || !asignados.length}
              onClick={() => void confirmarBorrador()}
            >
              {ocupado === "aplicar" ? "Guardando…" : confirmar}
            </button>
            <button type="button" className={BOTON_SECUNDARIO} disabled={ocupado !== null} onClick={() => setBorrador(null)}>
              Descartar el borrador
            </button>
          </div>
        </div>
      )}
      <Falla texto={falla} />
    </section>
  );
}
