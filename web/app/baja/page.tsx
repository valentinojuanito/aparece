"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Aviso, BOTON_PRINCIPAL, Girando, Icono } from "@/components/cobros/ui";
import { errorEmail, explicarError, cobros, type ErrorExplicado } from "@/lib/cobros";

// Botón de baja y botón de arrepentimiento (Disposición 954/2025): sin registrarse y con código en el momento.
export default function Pagina() {
  return (
    <Suspense fallback={<p role="status" className="text-slate-500">Cargando…</p>}>
      <Baja />
    </Suspense>
  );
}

const CAMPO =
  "mt-1.5 block w-full rounded-xl border bg-white px-3.5 py-3 text-[16px] outline-none transition focus:ring-4";
const CAMPO_OK = "border-slate-300 focus:border-marca focus:ring-marca/15";
const CAMPO_MAL = "border-red-400 focus:border-red-500 focus:ring-red-500/15";

function Baja() {
  const inicial = useSearchParams().get("tipo") === "arrepentimiento" ? "arrepentimiento" : "baja";
  const [tipo, setTipo] = useState<"baja" | "arrepentimiento">(inicial);
  const [codigo, setCodigo] = useState<string | null>(null);
  const [error, setError] = useState<ErrorExplicado | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [email, setEmail] = useState("");
  const [tocado, setTocado] = useState(false);
  const emailRef = useRef<HTMLInputElement>(null);
  const listoRef = useRef<HTMLHeadingElement>(null);

  const malEmail = errorEmail(email);
  const verEmail = tocado ? malEmail : null;

  // Con el pedido hecho, el foco va al título: el lector de pantalla lee el código sin buscarlo.
  useEffect(() => {
    if (codigo) listoRef.current?.focus();
  }, [codigo]);

  if (codigo) {
    return (
      <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-[0_8px_30px_rgba(15,23,42,0.06)] sm:p-9">
        <Icono tipo="ok" grande />
        <h1 ref={listoRef} tabIndex={-1} className="titular mt-4 text-[28px] font-semibold leading-tight !outline-none">
          Recibimos tu pedido
        </h1>
        <div role="status" className="mt-3 space-y-3 text-[17px] leading-relaxed text-slate-700">
          <p>
            Tu código es <strong className="tabular-nums text-slate-900">{codigo}</strong>. Guardalo: también te lo mandamos por mail.
          </p>
          <p>
            {tipo === "baja"
              ? "Si tenías un plan activo con ese mail, ya no se te va a cobrar más."
              : "Cancelamos el plan y te devolvemos lo que pagaste. Te escribimos dentro de las 24 horas."}
          </p>
        </div>
      </section>
    );
  }

  return (
    <form
      noValidate
      className="space-y-6"
      onSubmit={async (e) => {
        e.preventDefault();
        if (enviando) return;
        setTocado(true);
        if (malEmail) {
          emailRef.current?.focus();
          return;
        }
        const f = new FormData(e.currentTarget);
        setEnviando(true);
        setError(null);
        try {
          const r = await cobros.pedirBaja({
            tipo,
            email: email.trim(),
            negocio: String(f.get("negocio") ?? "").trim() || undefined,
            sitio: String(f.get("sitio") ?? "") || undefined,
          });
          setCodigo(r.codigo);
        } catch (err) {
          setError(explicarError(err));
        } finally {
          setEnviando(false);
        }
      }}
    >
      <h1 className="titular text-[28px] font-semibold leading-tight">
        {tipo === "baja" ? "Botón de baja" : "Botón de arrepentimiento"}
      </h1>
      <p className="-mt-3 text-[16px] text-slate-600">Sin vueltas: con el mail con el que contrataste alcanza, y te damos un código en el momento.</p>

      <fieldset>
        <legend className="mb-2 text-[15px] font-medium text-slate-800">¿Qué querés hacer?</legend>
        <div className="grid gap-3 sm:grid-cols-2">
          {(["baja", "arrepentimiento"] as const).map((t) => (
            <button
              key={t}
              type="button"
              aria-pressed={tipo === t}
              onClick={() => setTipo(t)}
              className={`min-h-14 rounded-2xl border-2 px-4 py-3 text-left text-[16px] transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-marca ${
                tipo === t ? "border-slate-900 bg-white font-semibold text-slate-900" : "border-slate-200 bg-white hover:border-slate-400"
              }`}
            >
              {t === "baja" ? "Dar de baja mi plan" : "Me arrepiento de la compra"}
            </button>
          ))}
        </div>
        <p className="mt-3 text-[15px] leading-relaxed text-slate-600" aria-live="polite">
          {tipo === "baja"
            ? "No se te cobra más desde el próximo período. El servicio sigue hasta el final de lo que ya pagaste."
            : "Tenés 10 días corridos desde que contrataste para arrepentirte: cancelamos el plan y te devolvemos lo que pagaste."}
        </p>
      </fieldset>

      <div>
        <label htmlFor="baja-email" className="text-[15px] font-medium text-slate-800">
          Mail con el que contrataste
        </label>
        <input
          ref={emailRef}
          id="baja-email"
          name="email"
          type="email"
          inputMode="email"
          required
          aria-required
          maxLength={200}
          autoComplete="email"
          value={email}
          onChange={(e) => {
            setEmail(e.target.value);
            if (error) setError(null);
          }}
          onBlur={() => setTocado(true)}
          aria-invalid={!!verEmail}
          aria-describedby="baja-email-ayuda"
          className={`${CAMPO} ${verEmail ? CAMPO_MAL : CAMPO_OK}`}
        />
        <p id="baja-email-ayuda" className={`mt-1.5 text-[14px] ${verEmail ? "font-medium text-red-700" : "text-slate-500"}`}>
          {verEmail ?? "Te mandamos ahí el código del pedido."}
        </p>
      </div>

      <div>
        <label htmlFor="baja-negocio" className="text-[15px] font-medium text-slate-800">
          Nombre del negocio <span className="font-normal text-slate-500">(opcional)</span>
        </label>
        <input id="baja-negocio" name="negocio" maxLength={120} autoComplete="organization" className={`${CAMPO} ${CAMPO_OK}`} />
      </div>
      <input name="sitio" tabIndex={-1} autoComplete="off" aria-hidden className="hidden" />

      {error && (
        <Aviso titulo={error.titulo}>
          <p>{error.texto}</p>
        </Aviso>
      )}

      <button type="submit" disabled={enviando} aria-busy={enviando} className={`${BOTON_PRINCIPAL} w-full`}>
        {enviando && <Girando />}
        {enviando ? "Enviando…" : tipo === "baja" ? "Pedir la baja" : "Pedir el arrepentimiento"}
      </button>
    </form>
  );
}
