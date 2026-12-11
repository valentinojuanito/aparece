"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { BotonPlanAMedida } from "@/components/BotonesCobro";
import { Aviso, BOTON_CHICO, BOTON_PRINCIPAL, Girando } from "@/components/cobros/ui";
import { linkWhatsApp } from "@/lib/api";
import {
  cobros,
  COBROS_ACTIVOS,
  errorEmail,
  type ErrorExplicado,
  errorWhatsApp,
  explicarError,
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
  sugerenciaEmail,
} from "@/lib/cobros";
import { mensajeDiagnostico, WHATSAPP_PORTADA } from "@/lib/portada";

// Checkout: el cliente elige plan, período y moneda, completa sus datos y paga.
// En pesos va a Mercado Pago (suscripción que se cobra sola). Afuera, Payoneer o transferencia.
// El resumen del precio está siempre a la vista: al costado en la compu y abajo, fijo, en el celular.
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando />}>
      <Contratar />
    </Suspense>
  );
}

function Cargando() {
  return (
    <p className="flex items-center gap-2 text-slate-500">
      <Girando /> Cargando…
    </p>
  );
}

type Datos = {
  negocio: string;
  zona: string;
  rubro: string;
  nombre: string;
  email: string;
  whatsapp: string;
  pais: string;
  documento: string;
  razon_social: string;
  condicion_iva: "consumidor_final" | "responsable_inscripto" | "monotributo" | "exento";
};
type Campo = keyof Datos;

const VACIO: Datos = {
  negocio: "",
  zona: "",
  rubro: "",
  nombre: "",
  email: "",
  whatsapp: "",
  pais: "",
  documento: "",
  razon_social: "",
  condicion_iva: "consumidor_final",
};

const ORDEN: Campo[] = ["negocio", "zona", "rubro", "pais", "nombre", "email", "whatsapp", "documento"];

function validar(d: Datos, afuera: boolean): Partial<Record<Campo, string>> {
  const e: Partial<Record<Campo, string>> = {};
  if (d.negocio.trim().length < 2) e.negocio = "Escribí el nombre de tu negocio.";
  if (d.zona.trim().length < 2) e.zona = "Escribí el barrio y la ciudad.";
  if (!d.rubro) e.rubro = "Elegí un rubro (o «Otro»).";
  if (afuera && !d.pais.trim()) e.pais = "Escribí el país de tu negocio.";
  if (d.nombre.trim().length < 2) e.nombre = "Escribí tu nombre.";
  const mail = errorEmail(d.email);
  if (mail) e.email = mail;
  const wa = errorWhatsApp(d.whatsapp, !afuera);
  if (wa) e.whatsapp = wa;
  if (d.documento && !/^[0-9.\- ]*$/.test(d.documento)) e.documento = "Usá solo números, puntos o guiones.";
  return e;
}

const CAMPO =
  "mt-1.5 block w-full rounded-xl border bg-white px-3.5 py-3 text-[16px] outline-none transition placeholder:text-slate-400 focus:ring-4";
const CAMPO_OK = "border-slate-300 focus:border-marca focus:ring-marca/15";
const CAMPO_MAL = "border-red-400 focus:border-red-500 focus:ring-red-500/15";

function Opcion({
  activa,
  onClick,
  children,
  className = "",
  marca = true,
}: {
  activa: boolean;
  onClick: () => void;
  children: React.ReactNode;
  className?: string;
  /** El tilde de la esquina: en las opciones angostas (país) no entra y alcanza con el borde violeta. */
  marca?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={activa}
      className={`relative min-h-12 rounded-2xl border-2 px-4 py-3.5 text-left text-[15px] transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-marca ${
        activa ? "border-marca bg-marca-claro/70 text-slate-900" : "border-slate-200 bg-white hover:border-slate-300"
      } ${className}`}
    >
      {activa && marca && (
        <span className="absolute right-3 top-3 inline-flex h-5 w-5 items-center justify-center rounded-full bg-marca text-white" aria-hidden>
          <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="3.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M5 12.5l4.5 4.5L19 7.5" />
          </svg>
        </span>
      )}
      {children}
    </button>
  );
}

function Paso({ n, titulo, children }: { n: number; titulo: string; children: React.ReactNode }) {
  return (
    <fieldset className="min-w-0">
      <legend className="flex items-center gap-2.5 text-[17px] font-semibold">
        <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-marca text-[14px] text-white">{n}</span>
        {titulo}
      </legend>
      <div className="mt-3">{children}</div>
    </fieldset>
  );
}

function Contratar() {
  const q = useSearchParams();
  const [plan, setPlan] = useState<PlanId>(q.get("plan") === "gestion" ? "gestion" : "medicion");
  const [periodo, setPeriodo] = useState<Periodo>(q.get("periodo") === "anual" ? "anual" : "mensual");
  const [moneda, setMoneda] = useState<Moneda>(q.get("moneda") === "USD" ? "USD" : q.get("moneda") === "EUR" ? "EUR" : "ARS");
  const [metodo, setMetodo] = useState<MetodoAfuera>("payoneer");
  const [opciones, setOpciones] = useState<Opciones | null>(null);
  const [opcionesFallaron, setOpcionesFallaron] = useState(false);
  const [d, setD] = useState<Datos>(VACIO);
  const [tocados, setTocados] = useState<Partial<Record<Campo, boolean>>>({});
  const [intento, setIntento] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [yendo, setYendo] = useState(false);
  const [error, setError] = useState<ErrorExplicado | null>(null);
  const [resultado, setResultado] = useState<RespuestaCheckout | null>(null);
  const resumenRef = useRef<HTMLElement>(null);
  const [resumenVisible, setResumenVisible] = useState(false);

  const cargarOpciones = useCallback(() => {
    setOpcionesFallaron(false);
    cobros
      .opciones()
      .then(setOpciones)
      .catch(() => setOpcionesFallaron(true));
  }, []);

  useEffect(() => {
    if (COBROS_ACTIVOS) cargarOpciones();
  }, [cargarOpciones]);

  // Si vuelve con «atrás» desde Mercado Pago, el botón no tiene que quedar en «Abriendo Mercado Pago…».
  useEffect(() => {
    const alVolver = (e: PageTransitionEvent) => {
      if (e.persisted) {
        setYendo(false);
        setEnviando(false);
      }
    };
    window.addEventListener("pageshow", alVolver);
    return () => window.removeEventListener("pageshow", alVolver);
  }, []);

  // En el celular, la barra fija de abajo se esconde cuando el resumen completo ya está a la vista.
  useEffect(() => {
    const el = resumenRef.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const o = new IntersectionObserver(([x]) => setResumenVisible(x.isIntersecting), { threshold: 0.15 });
    o.observe(el);
    return () => o.disconnect();
  }, [resultado]);

  if (!COBROS_ACTIVOS) {
    return (
      <section className="mx-auto max-w-[640px]">
        <h1 className="titular text-[30px] font-semibold leading-tight">Muy pronto vas a poder pagar online</h1>
        <p className="mt-3 text-[17px] leading-relaxed text-slate-600">Mientras tanto, escribinos por WhatsApp y te damos de alta en el día.</p>
        <a href={linkWhatsApp(mensajeDiagnostico(), WHATSAPP_PORTADA)} target="_blank" rel="noreferrer" className={`mt-6 ${BOTON_PRINCIPAL}`}>
          Escribir por WhatsApp
        </a>
      </section>
    );
  }

  if (resultado?.instrucciones) return <InstruccionesAfuera r={resultado} i={resultado.instrucciones} />;

  const afuera = moneda !== "ARS";
  const lista = precioLista(plan, periodo, moneda);
  const conPromo = periodo === "mensual" && !!opciones?.promo;
  const hoy = conPromo ? lista / 2 : lista;
  const transferenciaLista = moneda === "USD" ? opciones?.transferencia_usd : opciones?.transferencia_eur;
  const sinCobroEnPesos = !afuera && !!opciones && !opciones.mercadopago && !opciones.demo;
  const errores = validar(d, afuera);
  const cantidadErrores = Object.keys(errores).length;
  // Si Mercado Pago rechazó el mail, se marca el campo para que se vea qué corregir.
  const mailRechazado = !!error && /mail/i.test(error.texto) ? "Mercado Pago no aceptó este mail: usá el de tu cuenta de Mercado Pago." : undefined;
  const ver = (c: Campo) => (c === "email" && mailRechazado) || (tocados[c] || intento ? errores[c] : undefined);
  const sugerencia = !errores.email ? sugerenciaEmail(d.email) : null;
  const cargandoOpciones = !opciones && !opcionesFallaron;
  const ocupado = enviando || yendo;

  const cambiar = (c: Campo) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setD((x) => ({ ...x, [c]: e.target.value }));
    if (error) setError(null);
  };
  const tocar = (c: Campo) => () => setTocados((t) => (t[c] ? t : { ...t, [c]: true }));

  async function enviar(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (ocupado) return;
    setIntento(true);
    setError(null);
    const primero = ORDEN.find((c) => errores[c]);
    if (primero) {
      const el = document.getElementById(`campo-${primero}`);
      el?.scrollIntoView({ behavior: "smooth", block: "center" });
      el?.focus({ preventScroll: true });
      return;
    }
    setEnviando(true);
    try {
      const r = await cobros.checkout({
        plan,
        periodo,
        moneda,
        metodo: afuera ? metodo : undefined,
        negocio: d.negocio.trim(),
        zona: d.zona.trim(),
        rubro: d.rubro,
        nombre: d.nombre.trim(),
        email: d.email.trim(),
        whatsapp: d.whatsapp.trim(),
        pais: afuera ? d.pais.trim() : "Argentina",
        documento: d.documento.trim() || undefined,
        condicion_iva: afuera ? "consumidor_final" : d.condicion_iva,
        razon_social: d.razon_social.trim() || undefined,
        sitio: (document.getElementById("campo-sitio") as HTMLInputElement | null)?.value || undefined,
      });
      if (r.ir_a) {
        setYendo(true);
        window.location.href = r.ir_a;
      } else {
        setResultado(r);
        window.scrollTo({ top: 0 });
      }
    } catch (err) {
      setError(explicarError(err));
    } finally {
      setEnviando(false);
    }
  }

  const textoBoton = cargandoOpciones
    ? "Cargando medios de pago…"
    : yendo
      ? "Abriendo Mercado Pago…"
      : enviando
        ? afuera
          ? "Preparando tu pedido…"
          : "Creando tu pago…"
        : afuera
          ? "Seguir: ver cómo pagar"
          : `Pagar ${formatoMonto(hoy, moneda)} con Mercado Pago`;

  const ayuda = linkWhatsApp(
    `Hola, quiero contratar el Plan ${PLANES[plan].nombre} de Aparecé${error ? ` y me apareció este error: «${error.titulo}»` : ""}.`,
    WHATSAPP_PORTADA,
  );

  const boton = sinCobroEnPesos ? (
    <a href={ayuda} target="_blank" rel="noreferrer" className={`w-full ${BOTON_PRINCIPAL}`}>
      Contratar por WhatsApp
    </a>
  ) : (
    <button type="submit" form="contratar" disabled={ocupado || cargandoOpciones} aria-busy={ocupado} className={`w-full ${BOTON_PRINCIPAL}`}>
      {(ocupado || cargandoOpciones) && <Girando />}
      {textoBoton}
    </button>
  );

  function campo(
    c: Campo,
    etiqueta: string,
    props: React.InputHTMLAttributes<HTMLInputElement> & { ayuda?: React.ReactNode } = {},
  ) {
    const { ayuda: textoAyuda, ...resto } = props;
    const mal = ver(c);
    const bien = (c === "email" || c === "whatsapp") && tocados[c] && !mal;
    return (
      <div>
        <label htmlFor={`campo-${c}`} className="text-[15px] font-medium text-slate-800">
          {etiqueta}
        </label>
        <div className="relative">
          <input
            id={`campo-${c}`}
            name={c}
            value={d[c]}
            onChange={cambiar(c)}
            onBlur={tocar(c)}
            aria-invalid={!!mal}
            aria-describedby={`ayuda-${c}`}
            className={`${CAMPO} ${mal ? CAMPO_MAL : CAMPO_OK} ${bien ? "pr-10" : ""}`}
            {...resto}
          />
          {bien && (
            <span className="pointer-events-none absolute right-3 top-1/2 mt-[3px] -translate-y-1/2 text-emerald-600" aria-hidden>
              <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                <path d="M5 12.5l4.5 4.5L19 7.5" />
              </svg>
            </span>
          )}
        </div>
        <div id={`ayuda-${c}`} className="mt-1.5 text-[14px] leading-snug">
          {mal ? <p className="font-medium text-red-700">{mal}</p> : textoAyuda ? <div className="text-slate-500">{textoAyuda}</div> : null}
          {c === "email" && sugerencia && (
            <p className="mt-1 text-slate-700">
              ¿Quisiste decir{" "}
              <button type="button" className="font-semibold text-marca underline" onClick={() => setD((x) => ({ ...x, email: sugerencia }))}>
                {sugerencia}
              </button>
              ?
            </p>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="pb-28 lg:pb-0">
      <section>
        <h1 className="titular text-[30px] font-semibold leading-tight sm:text-[36px]">Contratá Aparecé</h1>
        <p className="mt-2 text-[16px] leading-relaxed text-slate-600 sm:text-[17px]">
          Mes a mes, sin mínimo: te das de baja cuando quieras. Pagando el año, 12 meses por el precio de 10.
        </p>
      </section>

      {opcionesFallaron && (
        <div className="mt-6">
          <Aviso
            tono="atencion"
            titulo="No pudimos cargar los medios de pago"
            acciones={
              <>
                <button type="button" className={BOTON_CHICO} onClick={cargarOpciones}>
                  Reintentar
                </button>
                <a className={BOTON_CHICO} href={ayuda} target="_blank" rel="noreferrer">
                  Escribir por WhatsApp
                </a>
              </>
            }
          >
            Puede ser tu conexión o un problema nuestro. Probá de nuevo en un momento.
          </Aviso>
        </div>
      )}

      <div className="mt-8 grid gap-8 lg:grid-cols-[minmax(0,1fr)_360px] lg:items-start lg:gap-10">
        <form id="contratar" onSubmit={enviar} noValidate className="space-y-9">
          <Paso n={1} titulo="Elegí tu plan">
            <div className="grid gap-3 sm:grid-cols-2">
              {(Object.keys(PLANES) as PlanId[]).map((p) => (
                <Opcion key={p} activa={plan === p} onClick={() => setPlan(p)}>
                  <span className="block pr-7 text-[17px] font-semibold">Plan {PLANES[p].nombre}</span>
                  <span className="mt-0.5 block text-[15px] font-semibold text-marca tabular-nums">
                    {formatoMonto(precioLista(p, "mensual", moneda), moneda)} por mes
                  </span>
                  <span className="mt-1.5 block text-[14px] leading-snug text-slate-600">{PLANES[p].resumen}</span>
                </Opcion>
              ))}
            </div>
          </Paso>

          <Paso n={2} titulo="¿Dónde está tu negocio?">
            <div className="grid grid-cols-3 gap-2 sm:gap-3">
              {(
                [
                  ["ARS", "Argentina", "en pesos"],
                  ["USD", "Afuera", "en dólares"],
                  ["EUR", "Afuera", "en euros"],
                ] as const
              ).map(([m, t, s]) => (
                <Opcion key={m} activa={moneda === m} onClick={() => setMoneda(m)} className="px-3 sm:px-4" marca={false}>
                  <span className="block font-semibold">{t}</span>
                  <span className="block text-[14px] text-slate-600">{s}</span>
                </Opcion>
              ))}
            </div>
          </Paso>

          <Paso n={3} titulo="¿Cada cuánto pagás?">
            <div className="grid gap-3 sm:grid-cols-2">
              <Opcion activa={periodo === "mensual"} onClick={() => setPeriodo("mensual")}>
                <span className="block font-semibold">Por mes</span>
                <span className="block tabular-nums">{formatoMonto(precioLista(plan, "mensual", moneda), moneda)} por mes</span>
                {opciones?.promo && <span className="mt-1 block text-[14px] font-medium text-marca">El primer mes, 50% menos</span>}
              </Opcion>
              <Opcion activa={periodo === "anual"} onClick={() => setPeriodo("anual")}>
                <span className="block font-semibold">Por año</span>
                <span className="block tabular-nums">{formatoMonto(precioLista(plan, "anual", moneda), moneda)} por año</span>
                <span className="mt-1 block text-[14px] text-slate-600">2 meses gratis y el precio fijo todo el año</span>
              </Opcion>
            </div>
            {afuera && (
              <div className="mt-4">
                <p className="text-[15px] font-medium text-slate-800">Cómo pagás desde afuera</p>
                <div className="mt-2 grid gap-3 sm:grid-cols-2">
                  <Opcion activa={metodo === "payoneer"} onClick={() => setMetodo("payoneer")}>
                    <span className="block pr-7 font-semibold">Tarjeta o transferencia por Payoneer</span>
                    <span className="block text-[14px] text-slate-600">Te llega un pedido de pago por mail</span>
                  </Opcion>
                  {transferenciaLista ? (
                    <Opcion activa={metodo === "transferencia"} onClick={() => setMetodo("transferencia")}>
                      <span className="block pr-7 font-semibold">Transferencia bancaria en {moneda === "USD" ? "dólares" : "euros"}</span>
                      <span className="block text-[14px] text-slate-600">Te pasamos los datos de la cuenta</span>
                    </Opcion>
                  ) : null}
                </div>
              </div>
            )}
          </Paso>

          <Paso n={4} titulo="Tus datos">
            <div className="grid gap-x-4 gap-y-5 sm:grid-cols-2">
              {campo("negocio", "Nombre del negocio", { autoComplete: "organization", maxLength: 120 })}
              {campo("zona", "Zona (barrio y ciudad)", { placeholder: "Por ejemplo, Palermo, CABA", maxLength: 120 })}
              <div>
                <label htmlFor="campo-rubro" className="text-[15px] font-medium text-slate-800">
                  Rubro
                </label>
                <select
                  id="campo-rubro"
                  value={d.rubro}
                  onChange={cambiar("rubro")}
                  onBlur={tocar("rubro")}
                  aria-invalid={!!ver("rubro")}
                  aria-required
                  aria-describedby={ver("rubro") ? "ayuda-rubro" : undefined}
                  className={`${CAMPO} ${ver("rubro") ? CAMPO_MAL : CAMPO_OK} ${d.rubro ? "" : "text-slate-400"}`}
                >
                  <option value="" disabled>
                    {cargandoOpciones ? "Cargando rubros…" : "Elegí uno"}
                  </option>
                  {opciones?.rubros.map((r) => (
                    <option key={r.id} value={r.id} className="text-slate-900">
                      {r.nombre}
                    </option>
                  ))}
                  <option value="otro" className="text-slate-900">
                    Otro
                  </option>
                </select>
                {ver("rubro") && <p id="ayuda-rubro" className="mt-1.5 text-[14px] font-medium text-red-700">{ver("rubro")}</p>}
              </div>
              {afuera && campo("pais", "País", { autoComplete: "country-name", maxLength: 60 })}
              {campo("nombre", "Tu nombre", { autoComplete: "name", maxLength: 120 })}
              {campo("email", "Mail", {
                type: "email",
                inputMode: "email",
                autoComplete: "email",
                autoCapitalize: "none",
                spellCheck: false,
                maxLength: 200,
                placeholder: "nombre@gmail.com",
                ayuda: afuera
                  ? "Te mandamos ahí el pedido de pago y la factura."
                  : "Te mandamos ahí la factura. Mejor si es el de tu cuenta de Mercado Pago.",
              })}
              {campo("whatsapp", "WhatsApp", {
                type: "tel",
                inputMode: "tel",
                autoComplete: "tel",
                maxLength: 40,
                placeholder: afuera ? "+34 612 345 678" : "221 555 1234",
                ayuda: afuera ? "Con el código de país." : "Con código de área, sin 0 ni 15.",
              })}
            </div>
            <details className="group mt-5 rounded-2xl border border-slate-200 bg-white px-4 py-3">
              <summary className="cursor-pointer list-none text-[15px] font-medium text-slate-700 marker:hidden">
                <span className="mr-1 inline-block transition group-open:rotate-90">›</span> ¿Necesitás la factura a nombre de una empresa? (opcional)
              </summary>
              <div className="mt-4 grid gap-x-4 gap-y-5 sm:grid-cols-2">
                {campo("documento", afuera ? "Número fiscal" : "CUIT o DNI", { inputMode: "numeric", maxLength: 20 })}
                {campo("razon_social", "Razón social", { maxLength: 200 })}
                {!afuera && (
                  <div>
                    <label htmlFor="campo-condicion_iva" className="text-[15px] font-medium text-slate-800">
                      Condición frente al IVA
                    </label>
                    <select
                      id="campo-condicion_iva"
                      value={d.condicion_iva}
                      onChange={cambiar("condicion_iva")}
                      className={`${CAMPO} ${CAMPO_OK}`}
                    >
                      <option value="consumidor_final">Consumidor final</option>
                      <option value="monotributo">Monotributo</option>
                      <option value="responsable_inscripto">Responsable inscripto</option>
                      <option value="exento">Exento</option>
                    </select>
                  </div>
                )}
              </div>
            </details>
            <input id="campo-sitio" name="sitio" tabIndex={-1} autoComplete="off" aria-hidden className="hidden" />
          </Paso>
        </form>

        <aside ref={resumenRef} className="scroll-mt-6 lg:sticky lg:top-6" aria-label="Resumen del pago">
          <div className="rounded-3xl border border-slate-200 bg-white p-5 shadow-[0_8px_30px_rgba(15,23,42,0.06)] sm:p-6">
            <p className="text-[13px] font-semibold uppercase tracking-wide text-slate-500">Tu plan</p>
            <p className="titular mt-1 text-[22px] font-semibold leading-tight">
              Plan {PLANES[plan].nombre} {periodo === "anual" ? "anual" : "mensual"}
            </p>
            <dl className="mt-4 space-y-2 text-[15px]">
              <div className="flex items-baseline justify-between gap-3">
                <dt className="text-slate-600">Precio</dt>
                <dd className="tabular-nums">
                  {formatoMonto(lista, moneda)} {periodo === "mensual" ? "por mes" : "por año"}
                </dd>
              </div>
              {conPromo && (
                <div className="flex items-baseline justify-between gap-3 text-marca">
                  <dt>Promo de lanzamiento</dt>
                  <dd className="tabular-nums">−{formatoMonto(lista - hoy, moneda)}</dd>
                </div>
              )}
              <div className="flex items-baseline justify-between gap-3 border-t border-slate-200 pt-3">
                <dt className="font-semibold">{afuera ? "Primer pago" : "Hoy pagás"}</dt>
                <dd className="titular text-[26px] font-semibold tabular-nums">{formatoMonto(hoy, moneda)}</dd>
              </div>
            </dl>
            <ul className="mt-4 space-y-1.5 text-[14px] leading-snug text-slate-600">
              {conPromo && <li>Desde el segundo mes, {formatoMonto(lista, moneda)} por mes.</li>}
              {!afuera ? (
                <>
                  <li>Pagás con Mercado Pago (tarjeta o dinero en cuenta) y se cobra solo cada {periodo === "anual" ? "año" : "mes"}.</li>
                </>
              ) : (
                <li>{metodo === "payoneer" ? "Te mandamos un pedido de pago de Payoneer por mail." : "Te pasamos los datos de la cuenta para transferir."}</li>
              )}
              <li>Sin mínimo: te das de baja cuando quieras.</li>
            </ul>
            {opciones?.demo && (
              <p className="mt-3 rounded-xl bg-sky-50 px-3 py-2 text-[14px] font-semibold text-sky-800">Modo de prueba: no se cobra nada.</p>
            )}

            <div className="mt-5 space-y-3">
              {error && (
                <Aviso
                  titulo={error.titulo}
                  acciones={
                    <a className={BOTON_CHICO} href={ayuda} target="_blank" rel="noreferrer">
                      Escribir por WhatsApp
                    </a>
                  }
                >
                  <p>{error.texto}</p>
                  {error.reintentar && <p className="mt-1">Cuando quieras, tocá el botón de pagar de nuevo.</p>}
                </Aviso>
              )}
              {intento && cantidadErrores > 0 && !error && (
                <Aviso titulo={cantidadErrores === 1 ? "Falta corregir un dato" : `Faltan corregir ${cantidadErrores} datos`}>
                  Están marcados en rojo en «Tus datos».
                </Aviso>
              )}
              {sinCobroEnPesos && (
                <Aviso tono="atencion" titulo="Todavía no cobramos online en pesos">
                  Escribinos por WhatsApp y te damos de alta en el día.
                </Aviso>
              )}
              {boton}
              {!afuera && !sinCobroEnPesos && (
                <p className="flex items-center justify-center gap-1.5 text-center text-[13px] text-slate-500">
                  <svg viewBox="0 0 24 24" className="h-4 w-4 shrink-0" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
                    <rect x="5" y="11" width="14" height="9" rx="2" />
                    <path d="M8 11V8a4 4 0 0 1 8 0v3" />
                  </svg>
                  Pagás en Mercado Pago: nunca vemos los datos de tu tarjeta.
                </p>
              )}
            </div>
          </div>
          <p className="mt-5 text-center text-[14px] text-slate-600">
            ¿Necesitás algo más, como otra sede o una página web?
            <br />
            <BotonPlanAMedida className="mt-2 text-marca" />
          </p>
        </aside>
      </div>

      {/* Celular: el total y el botón siempre a mano, hasta que se ve el resumen completo. */}
      <div
        className={`fixed inset-x-0 bottom-0 z-20 border-t border-slate-200 bg-white/95 px-4 pb-[max(env(safe-area-inset-bottom),12px)] pt-3 shadow-[0_-8px_24px_rgba(15,23,42,0.08)] backdrop-blur transition lg:hidden ${
          resumenVisible ? "pointer-events-none translate-y-full opacity-0" : ""
        }`}
        aria-hidden={resumenVisible}
      >
        <div className="mx-auto flex max-w-[640px] items-center gap-3">
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] text-slate-600">
              Plan {PLANES[plan].nombre} {periodo}
              {conPromo ? " · primer mes 50% menos" : ""}
            </p>
            <p className="titular text-[20px] font-semibold leading-tight tabular-nums">
              {formatoMonto(hoy, moneda)}
              <span className="text-[13px] font-normal text-slate-500"> {afuera ? "primer pago" : "hoy"}</span>
            </p>
          </div>
          <button
            type="button"
            tabIndex={resumenVisible ? -1 : 0}
            onClick={() => resumenRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })}
            className="inline-flex min-h-12 shrink-0 items-center justify-center rounded-full bg-marca px-5 text-[15px] font-semibold text-white shadow-[0_6px_18px_rgba(91,33,182,0.22)]"
          >
            {afuera ? "Seguir" : "Ir a pagar"}
          </button>
        </div>
      </div>
    </div>
  );
}

function InstruccionesAfuera({ r, i }: { r: RespuestaCheckout; i: Instrucciones }) {
  return (
    <section className="mx-auto max-w-[640px]">
      <h1 className="titular text-[30px] font-semibold leading-tight">¡Listo! Falta el pago</h1>
      <p className="mt-3 text-[17px]">
        Total: <strong className="tabular-nums">{r.monto_texto}</strong>
        {r.promo && " (primer mes con el 50% menos)"}
      </p>
      <ol className="mt-6 space-y-3">
        {i.pasos.map((p, n) => (
          <li key={p} className="flex gap-3 text-[16px] leading-relaxed">
            <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-marca-claro text-[14px] font-semibold text-marca">
              {n + 1}
            </span>
            <span>{p}</span>
          </li>
        ))}
      </ol>
      {i.datos_transferencia && (
        <pre className="mt-5 whitespace-pre-wrap rounded-2xl bg-papel p-4 font-sans text-[15px]">{i.datos_transferencia}</pre>
      )}
      <p className="mt-6 text-[15px] text-slate-600">
        Referencia: <strong className="text-slate-900">{i.referencia}</strong>. Te mandamos estos datos también por mail.
      </p>
    </section>
  );
}
