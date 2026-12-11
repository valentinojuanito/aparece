"use client";

import { useState } from "react";
import { Aviso, BOTON_PRINCIPAL, BOTON_SECUNDARIO, Copiar, Girando } from "@/components/cobros/ui";
import { cobros, dia, explicarError, type Instrucciones } from "@/lib/cobros";

// Cómo pagar desde afuera (tarjeta por link, transferencia o Payoneer), en /contratar y en /contratar/listo.
// Lo importante arriba y grande: cuánto, a dónde y con qué referencia. Cada dato se copia con un toque.
// Abajo, «Ya pagué»: nos avisa para confirmar el pago sin que el cliente tenga que mandar un mensaje.
export function PagoAfuera({
  suscripcion,
  i,
  alAvisar,
}: {
  suscripcion: string;
  i: Instrucciones;
  alAvisar?: (i: Instrucciones) => void;
}) {
  const [inst, setInst] = useState(i);
  const [comprobante, setComprobante] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function avisar(e: React.FormEvent) {
    e.preventDefault();
    if (enviando) return;
    setEnviando(true);
    setError(null);
    try {
      const sitio = (document.getElementById("aviso-sitio") as HTMLInputElement | null)?.value;
      const r = await cobros.avisarPago(suscripcion, comprobante.trim(), sitio);
      setInst(r.instrucciones);
      alAvisar?.(r.instrucciones);
    } catch (err) {
      const x = explicarError(err);
      setError(`${x.titulo}. ${x.texto}`);
    } finally {
      setEnviando(false);
    }
  }

  const textoLink = inst.metodo === "tarjeta" ? "Pagar con tarjeta" : "Pagar en Payoneer";

  return (
    <div className="space-y-7">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div>
          <p className="text-[14px] text-slate-500">{inst.primer_pago ? "Primer pago" : `Pago del período que empieza el ${dia(inst.vence)}`}</p>
          <p className="titular text-[40px] font-semibold leading-none tabular-nums">{inst.monto_texto}</p>
        </div>
        <div className="text-[15px]">
          <p className="text-slate-500">Referencia para el concepto</p>
          <p className="mt-1 flex items-center gap-2">
            <span className="font-mono text-[17px] font-semibold tracking-wide">{inst.referencia}</span>
            <Copiar texto={inst.referencia} que="la referencia" />
          </p>
        </div>
      </div>

      {inst.link_pago && (
        <div>
          <a href={inst.link_pago} target="_blank" rel="noreferrer" className={`w-full sm:w-auto ${BOTON_PRINCIPAL}`}>
            {textoLink}
            <span aria-hidden>↗</span>
          </a>
          <p className="mt-2 text-[14px] text-slate-500">Se abre en otra pestaña. Esta página queda abierta para que nos avises.</p>
        </div>
      )}

      {inst.datos.length > 0 && (
        <div>
          <p className="text-[15px] font-semibold">Datos de la cuenta</p>
          <dl className="mt-2 divide-y divide-slate-200 border-y border-slate-200">
            {inst.datos.map((d, n) => (
              <div key={`${d.campo}-${n}`} className="flex items-center justify-between gap-3 py-2.5">
                <div className="min-w-0">
                  {d.campo && <dt className="text-[13px] text-slate-500">{d.campo}</dt>}
                  <dd className="break-words text-[16px] font-medium">{d.valor}</dd>
                </div>
                <Copiar texto={d.valor} que={d.campo || d.valor} />
              </div>
            ))}
          </dl>
        </div>
      )}

      <ol className="space-y-2 text-[16px] leading-relaxed">
        {inst.pasos.map((p, n) => (
          <li key={p} className="grid grid-cols-[1.5rem_1fr]">
            <span className="tabular-nums text-slate-400">{n + 1}.</span>
            <span>{p}</span>
          </li>
        ))}
      </ol>

      {inst.informado ? (
        <Aviso tono="ok" titulo="Listo, nos llegó tu aviso">
          Apenas veamos el pago te confirmamos por mail, en general en el día hábil. No hace falta que hagas nada más.
        </Aviso>
      ) : (
        <form onSubmit={avisar} className="border-t border-slate-200 pt-6">
          <p className="text-[17px] font-semibold">¿Ya pagaste?</p>
          <p className="mt-1 text-[15px] text-slate-600">Avisanos acá y lo buscamos en la cuenta. Si tenés el número de operación, mejor.</p>
          <div className="mt-3 flex flex-col gap-3 sm:flex-row">
            <label className="sr-only" htmlFor="aviso-comprobante">
              Número de operación (opcional)
            </label>
            <input
              id="aviso-comprobante"
              value={comprobante}
              onChange={(e) => setComprobante(e.target.value)}
              maxLength={200}
              placeholder="Número de operación (opcional)"
              className="min-h-12 flex-1 rounded-xl border border-slate-300 bg-white px-3.5 text-[16px] outline-none focus:border-slate-900 focus:ring-4 focus:ring-marca/10"
            />
            <input id="aviso-sitio" name="sitio" tabIndex={-1} autoComplete="off" aria-hidden className="hidden" />
            <button type="submit" disabled={enviando} aria-busy={enviando} className={BOTON_SECUNDARIO}>
              {enviando && <Girando className="h-4 w-4" />}
              {enviando ? "Avisando…" : "Ya pagué"}
            </button>
          </div>
          {error && <p className="mt-2 text-[14px] font-medium text-red-700" role="alert">{error}</p>}
        </form>
      )}
    </div>
  );
}
