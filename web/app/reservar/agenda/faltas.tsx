// La tasa de faltas, en la cabecera de la agenda. Los números son de la API (faltas.py): acá no se calcula nada.

type Semana = {
  semana: number;
  desde: string;
  hasta: string;
  en_curso: boolean;
  ausente: number;
  marcados: number;
  porcentaje: number | null;
};

export type Faltas = {
  segun_el_negocio: number | null;
  minimo: number;
  semanas: Semana[];
  semana_del_alta: Semana;
  semana_4: Semana | null;
};

const corta = (dia: string) => `${Number(dia.slice(8))}/${Number(dia.slice(5, 7))}`;
const enTexto = (p: number) => `${p.toLocaleString("es-AR")}%`;

/** Lo que se dice de una semana: la tasa con sus números, o cuánto falta marcar para tenerla. */
const detalle = (s: Semana, minimo: number) =>
  s.porcentaje !== null
    ? `${enTexto(s.porcentaje)} (${s.ausente} de ${s.marcados})`
    : `sin datos suficientes (${s.marcados} de ${minimo} marcados)`;

/** El día que empieza la semana 4, para decir desde cuándo hay con qué comparar. */
function arrancaLaCuarta(alta: string): string {
  const dia = new Date(`${alta}T12:00:00Z`);
  dia.setUTCDate(dia.getUTCDate() + 21);
  return corta(dia.toISOString());
}

export function TasaDeFaltas({
  faltas: f,
  sinMarcar,
  alMarcar,
}: {
  faltas: Faltas;
  sinMarcar: number;
  alMarcar?: () => void;
}) {
  // La última semana que ya tiene datos; si no hay ninguna, la de hoy.
  const conDatos = f.semanas.filter((s) => s.porcentaje !== null);
  const ultima = conDatos.at(-1) ?? f.semanas[f.semanas.length - 1];
  const cual = ultima.en_curso ? "esta semana" : `semana del ${corta(ultima.desde)} al ${corta(ultima.hasta)}`;
  return (
    <div className="mt-4 border-t border-(--r-borde) pt-4" role="group" aria-label="Faltas">
      <p className="flex flex-wrap items-baseline gap-x-2">
        <strong className="text-[26px] leading-none font-bold">
          {ultima.porcentaje !== null ? enTexto(ultima.porcentaje) : "Faltas"}
        </strong>
        <span className="text-[15px] text-(--r-texto-2)">
          {ultima.porcentaje !== null
            ? `de faltas, ${cual} (${ultima.ausente} de ${ultima.marcados} turnos marcados)`
            : `${cual}: ${detalle(ultima, f.minimo)}`}
        </span>
      </p>
      <dl className="mt-3 grid gap-1 text-[15px]">
        {f.segun_el_negocio !== null && (
          <Renglon que="Antes, según el negocio">{f.segun_el_negocio} de cada 10</Renglon>
        )}
        <Renglon que="Semana del alta">{detalle(f.semana_del_alta, f.minimo)}</Renglon>
        <Renglon que="Semana 4">
          {f.semana_4 ? detalle(f.semana_4, f.minimo) : `empieza el ${arrancaLaCuarta(f.semana_del_alta.desde)}`}
        </Renglon>
      </dl>
      {f.semanas.length > 1 && (
        <details className="mt-1">
          <summary className="r-enlace cursor-pointer text-[15px]">Semana por semana</summary>
          <dl className="grid gap-1 pb-1 text-[15px]">
            {[...f.semanas].reverse().map((s) => (
              <Renglon key={s.semana} que={`${corta(s.desde)} al ${corta(s.hasta)}`}>
                {detalle(s, f.minimo)}
              </Renglon>
            ))}
          </dl>
        </details>
      )}
      {sinMarcar > 0 && (
        <p className="r-aviso mt-3 bg-(--r-marca-suave)">
          {sinMarcar === 1 ? "Ayer quedó 1 turno sin marcar." : `Ayer quedaron ${sinMarcar} turnos sin marcar.`}{" "}
          {alMarcar && (
            <button type="button" className="r-enlace" onClick={alMarcar}>
              Marcar ahora
            </button>
          )}
        </p>
      )}
    </div>
  );
}

function Renglon({ que, children }: { que: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap justify-between gap-x-3">
      <dt className="text-(--r-texto-2)">{que}</dt>
      <dd className="font-semibold">{children}</dd>
    </div>
  );
}
