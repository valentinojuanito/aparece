"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { BotonPlanAMedida } from "@/components/BotonesCobro";
import { linkWhatsApp } from "@/lib/api";
import {
  cobros,
  COBROS_ACTIVOS,
  formatoMonto,
  type Instrucciones,
  type MetodoAfuera,
  type Moneda,
  type Opciones,
  type Periodo,
  type PlanId,
  PLANES,
  precioLista,
  type RespuestaCheckout,
} from "@/lib/cobros";
import { mensajeDiagnostico, WHATSAPP_PORTADA } from "@/lib/portada";

// Checkout: el cliente elige plan, período y moneda, completa sus datos y paga.
// En pesos va a Mercado Pago (suscripción que se cobra sola). Afuera, Payoneer o transferencia.
export default function Pagina() {
  return (
    <Suspense fallback={<p className="text-slate-500">Cargando…</p>}>
      <Contratar />
    </Suspense>
  );
}

const CAMPO = "mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-[16px] outline-none focus:border-marca";

function Opcion({ activa, onClick, children }: { activa: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={activa}
      className={`rounded-xl border px-4 py-3 text-left text-[15px] ${
        activa ? "border-marca bg-marca-claro font-semibold text-marca" : "border-slate-300 bg-white hover:border-slate-400"
      }`}
    >
      {children}
    </button>
  );
}

function Contratar() {
  const q = useSearchParams();
  const [plan, setPlan] = useState<PlanId>(q.get("plan") === "gestion" ? "gestion" : "medicion");
  const [periodo, setPeriodo] = useState<Periodo>(q.get("periodo") === "anual" ? "anual" : "mensual");
  const [moneda, setMoneda] = useState<Moneda>(q.get("moneda") === "USD" ? "USD" : q.get("moneda") === "EUR" ? "EUR" : "ARS");
  const [metodo, setMetodo] = useState<MetodoAfuera>("payoneer");
  const [opciones, setOpciones] = useState<Opciones | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultado, setResultado] = useState<RespuestaCheckout | null>(null);

  useEffect(() => {
    if (COBROS_ACTIVOS)
      cobros
        .opciones()
        .then(setOpciones)
        .catch(() => setError("No pudimos cargar los medios de pago. Probá de nuevo en un minuto o escribinos por WhatsApp."));
  }, []);

  if (!COBROS_ACTIVOS) {
    return (
      <section>
        <h1 className="titular text-[28px] font-semibold leading-tight">Muy pronto vas a poder pagar online</h1>
        <p className="mt-3 text-[17px] leading-relaxed text-slate-600">
          Mientras tanto, escribinos por WhatsApp y te damos de alta en el día.
        </p>
        <a
          href={linkWhatsApp(mensajeDiagnostico(), WHATSAPP_PORTADA)}
          target="_blank"
          rel="noreferrer"
          className="mt-6 inline-flex rounded-xl bg-marca px-5 py-3 font-semibold text-white"
        >
          Escribir por WhatsApp
        </a>
      </section>
    );
  }

  if (resultado?.instrucciones) return <InstruccionesAfuera r={resultado} i={resultado.instrucciones} />;

  const afuera = moneda !== "ARS";
  const lista = precioLista(plan, periodo, moneda);
  const conPromo = periodo === "mensual" && !!opciones?.promo;
  const transferenciaLista = moneda === "USD" ? opciones?.transferencia_usd : opciones?.transferencia_eur;

  async function enviar(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const texto = (k: string) => String(f.get(k) ?? "").trim();
    setEnviando(true);
    setError(null);
    try {
      const r = await cobros.checkout({
        plan,
        periodo,
        moneda,
        metodo: afuera ? metodo : undefined,
        negocio: texto("negocio"),
        zona: texto("zona"),
        rubro: texto("rubro"),
        nombre: texto("nombre"),
        email: texto("email"),
        whatsapp: texto("whatsapp"),
        pais: afuera ? texto("pais") : "Argentina",
        documento: texto("documento") || undefined,
        condicion_iva: (texto("condicion_iva") || "consumidor_final") as "consumidor_final",
        razon_social: texto("razon_social") || undefined,
        sitio: texto("sitio") || undefined,
      });
      if (r.ir_a) window.location.href = r.ir_a;
      else setResultado(r);
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo seguir. Probá de nuevo o escribinos por WhatsApp.");
    } finally {
      setEnviando(false);
    }
  }

  return (
    <form onSubmit={enviar} className="space-y-8">
      <section>
        <h1 className="titular text-[28px] font-semibold leading-tight">Contratá Aparecé</h1>
        <p className="mt-2 text-[16px] text-slate-600">Mes a mes, sin mínimo. Pagando el año, 12 meses por el precio de 10.</p>
      </section>

      <fieldset>
        <legend className="font-semibold">Plan</legend>
        <div className="mt-2 grid gap-3 sm:grid-cols-2">
          {(Object.keys(PLANES) as PlanId[]).map((p) => (
            <Opcion key={p} activa={plan === p} onClick={() => setPlan(p)}>
              <span className="block">Plan {PLANES[p].nombre}</span>
              <span className="mt-1 block text-sm font-normal text-slate-600">{PLANES[p].resumen}</span>
            </Opcion>
          ))}
        </div>
      </fieldset>

      <fieldset>
        <legend className="font-semibold">¿Dónde está tu negocio?</legend>
        <div className="mt-2 grid grid-cols-3 gap-3">
          <Opcion activa={moneda === "ARS"} onClick={() => setMoneda("ARS")}>Argentina</Opcion>
          <Opcion activa={moneda === "USD"} onClick={() => setMoneda("USD")}>Afuera, en dólares</Opcion>
          <Opcion activa={moneda === "EUR"} onClick={() => setMoneda("EUR")}>Afuera, en euros</Opcion>
        </div>
      </fieldset>

      <fieldset>
        <legend className="font-semibold">¿Cómo querés pagar?</legend>
        <div className="mt-2 grid gap-3 sm:grid-cols-2">
          <Opcion activa={periodo === "mensual"} onClick={() => setPeriodo("mensual")}>
            Por mes: {formatoMonto(precioLista(plan, "mensual", moneda), moneda)}
          </Opcion>
          <Opcion activa={periodo === "anual"} onClick={() => setPeriodo("anual")}>
            Por año: {formatoMonto(precioLista(plan, "anual", moneda), moneda)}
            <span className="block text-sm font-normal text-slate-600">2 meses gratis y el precio fijo todo el año</span>
          </Opcion>
        </div>
        {afuera && (
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <Opcion activa={metodo === "payoneer"} onClick={() => setMetodo("payoneer")}>
              Tarjeta o transferencia por Payoneer
              <span className="block text-sm font-normal text-slate-600">Te llega un pedido de pago por mail</span>
            </Opcion>
            {transferenciaLista && (
              <Opcion activa={metodo === "transferencia"} onClick={() => setMetodo("transferencia")}>
                Transferencia bancaria en {moneda === "USD" ? "dólares" : "euros"}
              </Opcion>
            )}
          </div>
        )}
      </fieldset>

      <fieldset className="grid gap-4 sm:grid-cols-2">
        <legend className="mb-2 font-semibold">Tus datos</legend>
        <label className="text-sm">
          Nombre del negocio
          <input name="negocio" required minLength={2} maxLength={120} className={CAMPO} />
        </label>
        <label className="text-sm">
          Zona (barrio y ciudad)
          <input name="zona" required minLength={2} maxLength={120} placeholder="Por ejemplo, Palermo, CABA" className={CAMPO} />
        </label>
        <label className="text-sm">
          Rubro
          <select name="rubro" required className={CAMPO} defaultValue="">
            <option value="" disabled>
              Elegí uno
            </option>
            {opciones?.rubros.map((r) => (
              <option key={r.id} value={r.id}>
                {r.nombre}
              </option>
            ))}
            <option value="otro">Otro</option>
          </select>
        </label>
        {afuera && (
          <label className="text-sm">
            País
            <input name="pais" required maxLength={60} className={CAMPO} />
          </label>
        )}
        <label className="text-sm">
          Tu nombre
          <input name="nombre" required minLength={2} maxLength={120} autoComplete="name" className={CAMPO} />
        </label>
        <label className="text-sm">
          {afuera ? "Mail" : "Mail (el de tu cuenta de Mercado Pago, si tenés)"}
          <input name="email" type="email" required maxLength={200} autoComplete="email" className={CAMPO} />
        </label>
        <label className="text-sm">
          WhatsApp
          <input name="whatsapp" type="tel" required minLength={6} maxLength={40} autoComplete="tel" className={CAMPO} />
        </label>
        <details className="text-sm sm:col-span-2">
          <summary className="cursor-pointer text-slate-600">¿Necesitás la factura a nombre de una empresa?</summary>
          <div className="mt-3 grid gap-4 sm:grid-cols-2">
            <label>
              {afuera ? "Número fiscal (opcional)" : "CUIT o DNI (opcional)"}
              <input name="documento" maxLength={20} inputMode="numeric" pattern="[0-9.\- ]*" className={CAMPO} />
            </label>
            <label>
              Razón social (opcional)
              <input name="razon_social" maxLength={200} className={CAMPO} />
            </label>
            {!afuera && (
              <label>
                Condición frente al IVA
                <select name="condicion_iva" className={CAMPO} defaultValue="consumidor_final">
                  <option value="consumidor_final">Consumidor final</option>
                  <option value="monotributo">Monotributo</option>
                  <option value="responsable_inscripto">Responsable inscripto</option>
                  <option value="exento">Exento</option>
                </select>
              </label>
            )}
          </div>
        </details>
        <input name="sitio" tabIndex={-1} autoComplete="off" aria-hidden className="hidden" />
      </fieldset>

      <section className="rounded-2xl bg-papel p-5">
        <p className="text-[17px]">
          Plan {PLANES[plan].nombre} {periodo}: <strong className="tabular-nums">{formatoMonto(lista, moneda)}</strong>
          {periodo === "mensual" ? " por mes" : " por año"}
        </p>
        {conPromo && (
          <p className="mt-1 text-[15px] text-marca">
            Sos de los primeros 10: el primer mes pagás <strong>{formatoMonto(lista / 2, moneda)}</strong>.
          </p>
        )}
        {!afuera && (
          <p className="mt-1 text-sm text-slate-600">
            Pagás con Mercado Pago (tarjeta o dinero en cuenta) y se cobra solo cada {periodo === "anual" ? "año" : "mes"}.
            {periodo === "mensual" && " El precio en pesos se ajusta por inflación cada 3 meses."}
          </p>
        )}
        {opciones?.demo && <p className="mt-2 text-sm font-semibold text-amber-700">Modo de prueba: no se cobra nada.</p>}
      </section>

      {error && <p className="rounded-xl bg-red-50 px-4 py-3 text-red-700">{error}</p>}

      <button
        type="submit"
        disabled={enviando || !opciones || (!afuera && !opciones.mercadopago)}
        className="w-full rounded-xl bg-marca px-5 py-3.5 text-[17px] font-semibold text-white disabled:opacity-60"
      >
        {enviando ? "Un momento…" : afuera ? "Seguir" : "Pagar con Mercado Pago"}
      </button>

      <p className="text-center text-sm text-slate-600">
        ¿Necesitás algo más, como otra sede o una página web? <BotonPlanAMedida className="mt-2 text-marca" />
      </p>
    </form>
  );
}

function InstruccionesAfuera({ r, i }: { r: RespuestaCheckout; i: Instrucciones }) {
  return (
    <section>
      <h1 className="titular text-[28px] font-semibold leading-tight">¡Listo! Falta el pago</h1>
      <p className="mt-2 text-[17px]">
        Total: <strong>{r.monto_texto}</strong>
        {r.promo && " (primer mes con el 50%)"}
      </p>
      <ol className="mt-5 list-decimal space-y-2 pl-5 text-[16px] leading-relaxed">
        {i.pasos.map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ol>
      {i.datos_transferencia && (
        <pre className="mt-4 whitespace-pre-wrap rounded-2xl bg-papel p-4 font-sans text-[15px]">{i.datos_transferencia}</pre>
      )}
      <p className="mt-5 text-sm text-slate-600">
        Referencia: <strong>{i.referencia}</strong>. Te mandamos estos datos también por mail.
      </p>
    </section>
  );
}
