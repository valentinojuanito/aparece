"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { cobros } from "@/lib/cobros";

// Botón de baja y botón de arrepentimiento (Disposición 954/2025): sin registrarse y con código en el momento.
export default function Pagina() {
  return (
    <Suspense fallback={<p className="text-slate-500">Cargando…</p>}>
      <Baja />
    </Suspense>
  );
}

const CAMPO = "mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-[16px] outline-none focus:border-marca";

function Baja() {
  const inicial = useSearchParams().get("tipo") === "arrepentimiento" ? "arrepentimiento" : "baja";
  const [tipo, setTipo] = useState<"baja" | "arrepentimiento">(inicial);
  const [codigo, setCodigo] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  if (codigo) {
    return (
      <section>
        <h1 className="titular text-[28px] font-semibold">Recibimos tu pedido</h1>
        <p className="mt-3 text-[17px]">
          Tu código es <strong className="tabular-nums">{codigo}</strong>. Guardalo: también te lo mandamos por mail.
        </p>
        <p className="mt-2 text-slate-600">
          {tipo === "baja"
            ? "Si tenías un plan activo con ese mail, ya no se te va a cobrar más."
            : "Cancelamos el plan y te devolvemos lo que pagaste. Te escribimos dentro de las 24 horas."}
        </p>
      </section>
    );
  }

  return (
    <form
      className="space-y-5"
      onSubmit={async (e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        setEnviando(true);
        setError(null);
        try {
          const r = await cobros.pedirBaja({
            tipo,
            email: String(f.get("email") ?? "").trim(),
            negocio: String(f.get("negocio") ?? "").trim() || undefined,
            sitio: String(f.get("sitio") ?? "") || undefined,
          });
          setCodigo(r.codigo);
        } catch (err) {
          setError(err instanceof Error ? err.message : "No se pudo enviar. Probá de nuevo.");
        } finally {
          setEnviando(false);
        }
      }}
    >
      <h1 className="titular text-[28px] font-semibold">{tipo === "baja" ? "Botón de baja" : "Botón de arrepentimiento"}</h1>
      <div className="grid grid-cols-2 gap-3">
        {(["baja", "arrepentimiento"] as const).map((t) => (
          <button
            key={t}
            type="button"
            aria-pressed={tipo === t}
            onClick={() => setTipo(t)}
            className={`rounded-xl border px-4 py-3 text-[15px] ${tipo === t ? "border-marca bg-marca-claro font-semibold text-marca" : "border-slate-300 bg-white"}`}
          >
            {t === "baja" ? "Dar de baja mi plan" : "Me arrepiento de la compra"}
          </button>
        ))}
      </div>
      <p className="text-[15px] text-slate-600">
        {tipo === "baja"
          ? "No se te cobra más desde el próximo período. El servicio sigue hasta el final de lo que ya pagaste."
          : "Tenés 10 días corridos desde que contrataste para arrepentirte: cancelamos el plan y te devolvemos lo que pagaste."}
      </p>
      <label className="block text-sm">
        Mail con el que contrataste
        <input name="email" type="email" required maxLength={200} autoComplete="email" className={CAMPO} />
      </label>
      <label className="block text-sm">
        Nombre del negocio (opcional)
        <input name="negocio" maxLength={120} className={CAMPO} />
      </label>
      <input name="sitio" tabIndex={-1} autoComplete="off" aria-hidden className="hidden" />
      {error && <p className="rounded-xl bg-red-50 px-4 py-3 text-red-700">{error}</p>}
      <button disabled={enviando} className="w-full rounded-xl bg-marca px-5 py-3.5 font-semibold text-white disabled:opacity-60">
        {enviando ? "Enviando…" : tipo === "baja" ? "Pedir la baja" : "Pedir el arrepentimiento"}
      </button>
    </form>
  );
}
