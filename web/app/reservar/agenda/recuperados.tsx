// Los turnos que recuperó la lista de espera, en la cabecera de la agenda, con el mismo estilo que la tasa de faltas
// (faltas.tsx). Los números son de la API (espera.py): acá no se calcula nada.

export type Recuperados = {
  dias: number;
  turnos: number;
  senas_pesos: number;
  esperando: number;
};

export function TurnosRecuperados({ recuperados: r }: { recuperados: Recuperados }) {
  // Un negocio que todavía no usó la lista de espera no tiene nada que leer acá.
  if (r.turnos === 0 && r.esperando === 0) return null;
  const turnos = r.turnos === 1 ? "turno recuperado" : "turnos recuperados";
  return (
    <div className="mt-4 border-t border-(--r-borde) pt-4" role="group" aria-label="Lista de espera">
      <p className="flex flex-wrap items-baseline gap-x-2">
        <strong className="text-[26px] leading-none font-bold">{r.turnos}</strong>
        <span className="text-[15px] text-(--r-texto-2)">
          {turnos} por la lista de espera, en los últimos {r.dias} días
        </span>
      </p>
      <dl className="mt-3 grid gap-1 text-[15px]">
        {r.senas_pesos > 0 && (
          <div className="flex flex-wrap justify-between gap-x-3">
            <dt className="text-(--r-texto-2)">Señas de esos turnos</dt>
            <dd className="font-semibold">${r.senas_pesos.toLocaleString("es-AR")}</dd>
          </div>
        )}
        <div className="flex flex-wrap justify-between gap-x-3">
          <dt className="text-(--r-texto-2)">En la lista de espera hoy</dt>
          <dd className="font-semibold">{r.esperando === 1 ? "1 persona" : `${r.esperando} personas`}</dd>
        </div>
      </dl>
    </div>
  );
}
