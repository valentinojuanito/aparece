import { useState } from "react";
import { AYUDA, BOTON_SECUNDARIO, CAMPO, ETIQUETA, Falla } from "../../_lib/ui";
import { diaConNombre } from "../ocupar";
import { sumarDias, type Ausencia } from "./formulario";

// La lista de «No atiendo»: las ausencias que vienen y las que están en curso, con Editar, Acortar y Borrar. El texto de
// cada una es el resumen que arma la API. Acá no se pide nada a la API: la página pasa las acciones, que devuelven la
// falla (o null si salió bien). El rótulo se ve solo acá, en la pantalla del dueño.

type Accion = Promise<string | null>;

export function ListaDeAusencias({
  ausencias,
  rotulos,
  ocupado,
  editando,
  alEditar,
  acortar,
  borrar,
}: {
  ausencias: Ausencia[];
  rotulos: { id: string; nombre: string }[];
  ocupado: boolean;
  // El id de la que está abierta en el formulario, para marcarla.
  editando: string | null;
  alEditar: (ausencia: Ausencia) => void;
  acortar: (ausencia: Ausencia, hasta: string) => Accion;
  borrar: (ausencia: Ausencia) => Accion;
}) {
  return (
    <section className="r-tarjeta mt-4 px-5 py-5" aria-labelledby="las-que-vienen">
      <h2 id="las-que-vienen" className="text-[19px] font-bold">
        Las que vienen
      </h2>
      {ausencias.length === 0 ? (
        <p className="mt-2 text-[15px] leading-snug text-(--r-texto-2)">
          No tenés ninguna ausencia cargada: se ofrecen turnos en tu horario de siempre.
        </p>
      ) : (
        <ul className="mt-3 grid gap-2">
          {ausencias.map((a) => (
            <UnaAusencia
              key={a.id}
              ausencia={a}
              rotulo={rotulos.find((r) => r.id === a.rotulo)?.nombre ?? null}
              ocupado={ocupado}
              abierta={editando === a.id}
              alEditar={() => alEditar(a)}
              acortar={(hasta) => acortar(a, hasta)}
              borrar={() => borrar(a)}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

function UnaAusencia({
  ausencia: a,
  rotulo,
  ocupado,
  abierta,
  alEditar,
  acortar,
  borrar,
}: {
  ausencia: Ausencia;
  rotulo: string | null;
  ocupado: boolean;
  abierta: boolean;
  alEditar: () => void;
  acortar: (hasta: string) => Accion;
  borrar: () => Accion;
}) {
  const [acortando, setAcortando] = useState(false);
  const [hasta, setHasta] = useState("");
  const [falla, setFalla] = useState<string | null>(null);
  // Acortar una que se repite es ponerle fin a la repetición; una de varios días, volver antes.
  const tope = a.repite_cada_dias ? a.repite_hasta : a.hasta;
  const maximo = tope ? sumarDias(tope, -1) : undefined;
  return (
    <li className={`rounded-2xl bg-(--r-ocupado-fondo) px-4 py-3 ${abierta ? "outline-2 outline-(--r-marca)" : ""}`}>
      <p className="text-[16px] leading-snug font-semibold break-words">{a.resumen}</p>
      {rotulo && (
        <p className="mt-1.5">
          <span className="r-estado bg-white text-(--r-neutro)">{rotulo}</span>
        </p>
      )}
      <div className="mt-1 flex flex-wrap gap-x-5">
        <button type="button" className="r-enlace" disabled={ocupado} aria-label={`Editar: ${a.resumen}`} onClick={alEditar}>
          Editar
        </button>
        {a.se_puede_acortar && (
          <button
            type="button"
            className="r-enlace"
            disabled={ocupado}
            aria-expanded={acortando}
            aria-label={`Acortar: ${a.resumen}`}
            onClick={() => {
              setFalla(null);
              setAcortando(!acortando);
            }}
          >
            Acortar
          </button>
        )}
        <button
          type="button"
          className="r-enlace text-(--r-error)"
          disabled={ocupado}
          aria-label={`Borrar: ${a.resumen}`}
          onClick={async () => {
            if (window.confirm(`¿Borrar esta ausencia? ${a.resumen} Esos horarios vuelven a ofrecerse.`)) setFalla(await borrar());
          }}
        >
          Borrar
        </button>
      </div>
      {acortando && (
        <form
          className="r-aparecer mt-1 border-t border-(--r-borde) pt-3"
          noValidate
          onSubmit={async (e) => {
            e.preventDefault();
            if (!hasta || hasta < a.desde || (maximo && hasta > maximo))
              return setFalla(`Elegí un día anterior al último que tenía${tope ? ` (el ${diaConNombre(tope)})` : ""}.`);
            setFalla(null);
            const noSalio = await acortar(hasta);
            if (noSalio) setFalla(noSalio);
            else setAcortando(false);
          }}
        >
          <label className={ETIQUETA}>
            {a.repite_cada_dias ? "¿Hasta qué día se repite?" : "¿Cuál es el último día que no atendés?"}
            <input
              type="date"
              className={CAMPO}
              min={a.desde}
              max={maximo}
              value={hasta}
              onChange={(e) => {
                setHasta(e.target.value);
                setFalla(null);
              }}
            />
            <span className={AYUDA}>Lo que se abre vuelve a ofrecerse, también a la lista de espera.</span>
          </label>
          <button type="submit" className={`${BOTON_SECUNDARIO} mt-3`} disabled={ocupado}>
            {ocupado ? "Guardando…" : "Acortar"}
          </button>
        </form>
      )}
      <Falla texto={falla} />
    </li>
  );
}
