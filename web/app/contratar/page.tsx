"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { PagoAfuera } from "@/components/cobros/PagoAfuera";
import { Aviso, BOTON_CHICO, BOTON_PRINCIPAL, Girando, LINK, NotaPersonal } from "@/components/cobros/ui";
import { linkWhatsApp } from "@/lib/api";
import {
  cobros,
  COBROS_ACTIVOS,
  errorEmail,
  type ErrorExplicado,
  ejemplosDelPais,
  errorWhatsApp,
  explicarError,
  formatoMonto,
  MENSAJE_A_MEDIDA,
  type MetodoAfuera,
  type Moneda,
  monedaDelPais,
  type Opciones,
  OTRO_PAIS,
  PAISES,
  type Periodo,
  type PlanId,
  PLANES,
  precioLista,
  type RespuestaCheckout,
  sugerenciaEmail,
} from "@/lib/cobros";
import { mensajeDiagnostico, WHATSAPP_PORTADA } from "@/lib/portada";

// Checkout: el cliente elige plan, país (que define la moneda) y período, completa sus datos y paga.
// En pesos va a Mercado Pago (suscripción que se cobra sola). Afuera: link con tarjeta, transferencia o Payoneer.
// Los datos pueden venir en el link (?plan=…&negocio=…&email=…): así se lo mandamos armado por WhatsApp.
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
  const wa = errorWhatsApp(d.whatsapp, !afuera, d.pais.trim());
  if (wa) e.whatsapp = wa;
  if (d.documento && !/^[0-9.\- ]*$/.test(d.documento)) e.documento = "Usá solo números, puntos o guiones.";
  return e;
}

const CAMPO =
  "mt-1.5 block w-full rounded-xl border bg-white px-3.5 py-3 text-[16px] outline-none transition placeholder:text-slate-400 focus:ring-4";
const CAMPO_OK = "border-slate-300 focus:border-marca focus:ring-marca/15";
const CAMPO_MAL = "border-red-400 focus:border-red-500 focus:ring-red-500/15";

function Eleccion({
  activa,
  onClick,
  children,
  className = "",
}: {
  activa: boolean;
  onClick: () => void;
  children: React.ReactNode;
  className?: string;
}) {
  // Una opción como renglón con su círculo, igual que un formulario en papel: se ve cuál está marcada sin adornos.
  return (
    <button
      type="button"
      role="radio"
      onClick={onClick}
      aria-checked={activa}
      className={`flex w-full min-h-12 items-start gap-3 rounded-2xl border bg-white px-4 py-3.5 text-left text-[15px] transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-marca ${
        activa ? "border-slate-900 ring-1 ring-slate-900" : "border-slate-200 hover:border-slate-400"
      } ${className}`}
    >
      <span
        className={`mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border-2 ${activa ? "border-marca" : "border-slate-300"}`}
        aria-hidden
      >
        {activa && <span className="h-2.5 w-2.5 rounded-full bg-marca" />}
      </span>
      <span className="min-w-0 flex-1">{children}</span>
    </button>
  );
}

function Bloque({ titulo, ayuda, radios = true, children }: { titulo: string; ayuda?: string; radios?: boolean; children: React.ReactNode }) {
  return (
    <fieldset className="min-w-0 border-t border-slate-300 pt-5">
      <legend className="float-left w-full text-[18px] font-semibold">{titulo}</legend>
      {ayuda && <p className="clear-left pt-1 text-[15px] text-slate-600">{ayuda}</p>}
      <div className="clear-left pt-3" role={radios ? "radiogroup" : undefined} aria-label={radios ? titulo : undefined}>
        {children}
      </div>
    </fieldset>
  );
}

function Contratar() {
  const q = useSearchParams();
  const [plan, setPlan] = useState<PlanId>(q.get("plan") === "gestion" ? "gestion" : "medicion");
  const [periodo, setPeriodo] = useState<Periodo>(q.get("periodo") === "anual" ? "anual" : "mensual");
  // País y moneda: Argentina paga en pesos; afuera, en dólares o euros (España en euros por defecto).
  const paisInicial = q.get("pais") || (q.get("moneda") === "EUR" ? "España" : q.get("moneda") === "USD" ? "" : "Argentina");
  const [moneda, setMoneda] = useState<Moneda>(
    q.get("moneda") === "USD" || q.get("moneda") === "EUR" ? (q.get("moneda") as Moneda) : paisInicial && paisInicial !== "Argentina" ? monedaDelPais(paisInicial) : "ARS",
  );
  const [metodo, setMetodo] = useState<MetodoAfuera | null>(null);
  const [otroPais, setOtroPais] = useState(!!paisInicial && !PAISES.some((p) => p.nombre === paisInicial));
  const [opciones, setOpciones] = useState<Opciones | null>(null);
  const [opcionesFallaron, setOpcionesFallaron] = useState(false);
  const [d, setD] = useState<Datos>(() => ({
    ...VACIO,
    pais: paisInicial,
    ...Object.fromEntries(
      (["negocio", "zona", "rubro", "nombre", "email", "whatsapp"] as const).map((c) => [c, (q.get(c) ?? "").slice(0, 200)]),
    ),
  }));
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
      <section className="max-w-[620px]">
        <h1 className="titular text-[32px] font-semibold leading-tight">Todavía no cobramos online</h1>
        <p className="mt-3 text-[17px] leading-relaxed text-slate-700">
          Mientras lo dejamos andando, el alta la hacemos por WhatsApp y en el día. Escribinos y arrancamos.
        </p>
        <a href={linkWhatsApp(mensajeDiagnostico(), WHATSAPP_PORTADA)} target="_blank" rel="noreferrer" className={`mt-6 ${BOTON_PRINCIPAL}`}>
          Escribir por WhatsApp
        </a>
      </section>
    );
  }

  if (resultado?.instrucciones) {
    return (
      <section className="max-w-[640px]">
        <p className="text-[15px] font-medium text-marca">Plan {PLANES[plan].nombre} {periodo === "anual" ? "anual" : "mensual"} · {d.negocio}</p>
        <h1 className="titular mt-1 text-[32px] font-semibold leading-tight">Falta solo el pago</h1>
        <p className="mt-2 text-[17px] text-slate-700">
          Te mandamos esto mismo a <strong className="font-semibold">{d.email}</strong>, así lo tenés a mano.
          {resultado.promo && " El primer mes va con el 50% menos."}
        </p>
        <div className="mt-8">
          <PagoAfuera suscripcion={resultado.suscripcion} i={resultado.instrucciones} />
        </div>
      </section>
    );
  }

  const afuera = moneda !== "ARS";
  const ejemplos = ejemplosDelPais(afuera ? d.pais.trim() : "Argentina");
  const lista = precioLista(plan, periodo, moneda);
  const conPromo = periodo === "mensual" && !!opciones?.promo;
  const hoy = conPromo ? lista / 2 : lista;
  const tarjetaLista = moneda === "USD" ? !!opciones?.tarjeta_usd : moneda === "EUR" ? !!opciones?.tarjeta_eur : false;
  const transferenciaLista = moneda === "USD" ? !!opciones?.transferencia_usd : moneda === "EUR" ? !!opciones?.transferencia_eur : false;
  const metodosAfuera: MetodoAfuera[] = [...(tarjetaLista ? ["tarjeta" as const] : []), ...(transferenciaLista ? ["transferencia" as const] : []), "payoneer"];
  const metodoElegido: MetodoAfuera = metodo && metodosAfuera.includes(metodo) ? metodo : metodosAfuera[0];
  const sinCobroEnPesos = !afuera && !!opciones && !opciones.mercadopago && !opciones.demo;
  const errores = validar(d, afuera);
  const cantidadErrores = Object.keys(errores).length;
  // Si Mercado Pago rechazó el mail, se marca el campo para que se vea qué corregir.
  const mailRechazado = !!error && /mail/i.test(error.texto) ? "Mercado Pago no aceptó este mail: usá el de tu cuenta de Mercado Pago." : undefined;
  const ver = (c: Campo) => (c === "email" && mailRechazado) || (tocados[c] || intento ? errores[c] : undefined);
  const sugerencia = !errores.email ? sugerenciaEmail(d.email) : null;
  const cargandoOpciones = !opciones && !opcionesFallaron;
  const ocupado = enviando || yendo;
  const nombreMoneda = moneda === "USD" ? "dólares" : moneda === "EUR" ? "euros" : "pesos";

  const cambiar = (c: Campo) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setD((x) => ({ ...x, [c]: e.target.value }));
    if (error) setError(null);
  };
  const tocar = (c: Campo) => () => setTocados((t) => (t[c] ? t : { ...t, [c]: true }));

  function elegirPais(valor: string) {
    const otro = valor === OTRO_PAIS;
    const pais = otro ? "" : valor;
    setOtroPais(otro);
    setD((x) => ({ ...x, pais }));
    if (pais === "Argentina") setMoneda("ARS");
    else setMoneda(otro ? (moneda === "ARS" ? "USD" : moneda) : monedaDelPais(pais));
    if (error) setError(null);
  }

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
        metodo: afuera ? metodoElegido : undefined,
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
    ? "Cargando…"
    : yendo
      ? "Abriendo Mercado Pago…"
      : enviando
        ? "Un segundo…"
        : afuera
          ? "Seguir y ver cómo pagar"
          : `Pagar ${formatoMonto(hoy, moneda)} con Mercado Pago`;

  const ayuda = linkWhatsApp(
    `Hola, quiero contratar el plan ${PLANES[plan].nombre} de Aparecé${error ? ` y me apareció este error: «${error.titulo}»` : ""}.`,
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
    return (
      <div>
        <label htmlFor={`campo-${c}`} className="text-[15px] font-medium text-slate-800">
          {etiqueta}
        </label>
        <input
          id={`campo-${c}`}
          name={c}
          value={d[c]}
          onChange={cambiar(c)}
          onBlur={tocar(c)}
          aria-invalid={!!mal}
          aria-describedby={`ayuda-${c}`}
          className={`${CAMPO} ${mal ? CAMPO_MAL : CAMPO_OK}`}
          {...resto}
        />
        <div id={`ayuda-${c}`} className="mt-1.5 text-[14px] leading-snug">
          {mal ? <p className="font-medium text-red-700">{mal}</p> : textoAyuda ? <div className="text-slate-500">{textoAyuda}</div> : null}
          {c === "email" && sugerencia && (
            <p className="mt-1 text-slate-700">
              ¿No será{" "}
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

  const descripcionMetodo: Record<MetodoAfuera, [string, string]> = {
    tarjeta: ["Con tarjeta, ahora", "Te damos un link de pago. Es lo más rápido."],
    transferencia: [`Transferencia en ${nombreMoneda}`, "Te pasamos los datos de la cuenta para copiar."],
    payoneer: ["Pedido de pago por Payoneer", "Te llega por mail y lo pagás con tarjeta o transferencia."],
  };

  return (
    <div className="pb-28 lg:pb-0">
      <section className="max-w-[640px]">
        <h1 className="titular text-[32px] font-semibold leading-[1.1] sm:text-[40px]">Contratar Aparecé</h1>
        <p className="mt-3 text-[17px] leading-relaxed text-slate-700">
          Se paga mes a mes y no hay permanencia: si un mes no te sirve, te das de baja desde la web. Si pagás el año, son 12 meses por el
          precio de 10.
        </p>
      </section>

      {opcionesFallaron && (
        <div className="mt-6 max-w-[640px]">
          <Aviso
            tono="atencion"
            titulo="No pudimos cargar las formas de pago"
            acciones={
              <>
                <button type="button" className={BOTON_CHICO} onClick={cargarOpciones}>
                  Probar de nuevo
                </button>
                <a className={BOTON_CHICO} href={ayuda} target="_blank" rel="noreferrer">
                  Escribir por WhatsApp
                </a>
              </>
            }
          >
            Puede ser la conexión o algo nuestro. Probá en un momento; si sigue, escribinos.
          </Aviso>
        </div>
      )}

      <div className="mt-10 grid gap-10 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start lg:gap-14">
        <form id="contratar" onSubmit={enviar} noValidate className="space-y-10">
          <Bloque titulo="El plan">
            <div className="grid gap-3 sm:grid-cols-2">
              {(Object.keys(PLANES) as PlanId[]).map((p) => (
                <Eleccion key={p} activa={plan === p} onClick={() => setPlan(p)}>
                  <span className="flex flex-wrap items-baseline justify-between gap-x-3">
                    <span className="text-[17px] font-semibold">{PLANES[p].nombre}</span>
                    <span className="tabular-nums text-slate-700">{formatoMonto(precioLista(p, "mensual", moneda), moneda)}/mes</span>
                  </span>
                  <span className="mt-1 block text-[14px] leading-snug text-slate-600">{PLANES[p].resumen}</span>
                </Eleccion>
              ))}
            </div>
          </Bloque>

          <Bloque titulo="Dónde está tu negocio" radios={false}>
            <div className="grid gap-x-4 gap-y-4 sm:grid-cols-2">
              <div>
                <label htmlFor={otroPais ? "campo-pais-lista" : "campo-pais"} className="text-[15px] font-medium text-slate-800">
                  País
                </label>
                <select
                  id={otroPais ? "campo-pais-lista" : "campo-pais"}
                  value={otroPais ? OTRO_PAIS : d.pais}
                  onChange={(e) => elegirPais(e.target.value)}
                  onBlur={tocar("pais")}
                  aria-invalid={!otroPais && !!ver("pais")}
                  aria-describedby={!otroPais && ver("pais") ? "ayuda-pais-lista" : undefined}
                  className={`${CAMPO} ${!otroPais && ver("pais") ? CAMPO_MAL : CAMPO_OK} ${d.pais || otroPais ? "" : "text-slate-400"}`}
                >
                  <option value="" disabled>
                    Elegí el país
                  </option>
                  {PAISES.map((p) => (
                    <option key={p.nombre} value={p.nombre}>
                      {p.nombre}
                    </option>
                  ))}
                  <option value={OTRO_PAIS}>{OTRO_PAIS}</option>
                </select>
                {!otroPais && ver("pais") && (
                  <p id="ayuda-pais-lista" className="mt-1.5 text-[14px] font-medium text-red-700">
                    Elegí el país de tu negocio.
                  </p>
                )}
              </div>
              {otroPais && (
                campo("pais", "¿Cuál?", { autoComplete: "country-name", maxLength: 60, placeholder: "Por ejemplo, Italia" })
              )}
              {afuera && (
                <div className="sm:col-span-2">
                  <p className="text-[15px] font-medium text-slate-800">Pagás en</p>
                  <div className="mt-1.5 inline-flex rounded-full border border-slate-300 bg-white p-1" role="radiogroup" aria-label="Moneda">
                    {(["USD", "EUR"] as const).map((m) => (
                      <button
                        key={m}
                        type="button"
                        role="radio"
                        aria-checked={moneda === m}
                        onClick={() => setMoneda(m)}
                        className={`min-h-10 rounded-full px-4 text-[15px] font-semibold transition ${moneda === m ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100"}`}
                      >
                        {m === "USD" ? "Dólares" : "Euros"}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
            {!afuera && <p className="mt-3 text-[14px] text-slate-500">En Argentina se paga en pesos con Mercado Pago. Precio fijo, sin ajustes sorpresa.</p>}
          </Bloque>

          <Bloque titulo="Cada cuánto pagás">
            <div className="grid gap-3 sm:grid-cols-2">
              <Eleccion activa={periodo === "mensual"} onClick={() => setPeriodo("mensual")}>
                <span className="block font-semibold">Todos los meses</span>
                <span className="block tabular-nums text-slate-700">{formatoMonto(precioLista(plan, "mensual", moneda), moneda)} por mes</span>
                {opciones?.promo && <span className="mt-1 block text-[14px] text-marca">El primero, a mitad de precio</span>}
              </Eleccion>
              <Eleccion activa={periodo === "anual"} onClick={() => setPeriodo("anual")}>
                <span className="block font-semibold">Una vez por año</span>
                <span className="block tabular-nums text-slate-700">{formatoMonto(precioLista(plan, "anual", moneda), moneda)} por año</span>
                <span className="mt-1 block text-[14px] text-slate-600">Dos meses de regalo</span>
              </Eleccion>
            </div>
          </Bloque>

          {afuera && (
            <Bloque titulo="Cómo pagás desde afuera">
              <div className="grid gap-3">
                {metodosAfuera.map((m) => (
                  <Eleccion key={m} activa={metodoElegido === m} onClick={() => setMetodo(m)}>
                    <span className="block font-semibold">{descripcionMetodo[m][0]}</span>
                    <span className="block text-[14px] text-slate-600">{descripcionMetodo[m][1]}</span>
                  </Eleccion>
                ))}
              </div>
            </Bloque>
          )}

          <Bloque titulo="Tus datos" ayuda="Para el alta, la factura y para escribirte cuando esté el primer informe." radios={false}>
            <div className="grid gap-x-4 gap-y-5 sm:grid-cols-2">
              {campo("negocio", "Nombre del negocio", { autoComplete: "organization", maxLength: 120 })}
              {campo("zona", "Barrio y ciudad", { placeholder: `Por ejemplo, ${ejemplos.zona}`, maxLength: 120 })}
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
              {campo("nombre", "Tu nombre", { autoComplete: "name", maxLength: 120 })}
              {campo("email", "Mail", {
                type: "email",
                inputMode: "email",
                autoComplete: "email",
                autoCapitalize: "none",
                spellCheck: false,
                maxLength: 200,
                placeholder: "nombre@gmail.com",
                ayuda: afuera ? "Ahí te llegan los datos para pagar y la factura." : "Ahí te llega la factura. Si es el de tu Mercado Pago, mejor.",
              })}
              {campo("whatsapp", "WhatsApp", {
                type: "tel",
                inputMode: "tel",
                autoComplete: "tel",
                maxLength: 40,
                placeholder: ejemplos.whatsapp,
                ayuda: afuera ? "Con el código de país." : "Con código de área, sin 0 ni 15.",
              })}
            </div>
            <details className="group mt-6 border-t border-slate-200 pt-4">
              <summary className="cursor-pointer list-none text-[15px] font-medium text-slate-700 marker:hidden">
                <span className="mr-1.5 inline-block text-slate-400 transition group-open:rotate-90">›</span>
                ¿La factura va a nombre de una empresa? (opcional)
              </summary>
              <div className="mt-4 grid gap-x-4 gap-y-5 sm:grid-cols-2">
                {campo("documento", afuera ? "Número fiscal" : "CUIT o DNI", { inputMode: "numeric", maxLength: 20 })}
                {campo("razon_social", "Razón social", { maxLength: 200 })}
                {!afuera && (
                  <div>
                    <label htmlFor="campo-condicion_iva" className="text-[15px] font-medium text-slate-800">
                      Condición frente al IVA
                    </label>
                    <select id="campo-condicion_iva" value={d.condicion_iva} onChange={cambiar("condicion_iva")} className={`${CAMPO} ${CAMPO_OK}`}>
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
          </Bloque>
        </form>

        <aside ref={resumenRef} className="scroll-mt-6 lg:sticky lg:top-6" aria-label="Resumen del pago">
          <div className="rounded-2xl border border-slate-300 bg-white p-5 sm:p-6">
            <p className="text-[14px] text-slate-500">Resumen</p>
            <p className="titular mt-0.5 text-[21px] font-semibold leading-tight">
              Plan {PLANES[plan].nombre}, {periodo === "anual" ? "anual" : "mensual"}
            </p>
            <dl className="mt-4 space-y-2 text-[15px]">
              <div className="flex items-baseline justify-between gap-3">
                <dt className="text-slate-600">Precio</dt>
                <dd className="tabular-nums">
                  {formatoMonto(lista, moneda)} {periodo === "mensual" ? "por mes" : "por año"}
                </dd>
              </div>
              {conPromo && (
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="text-slate-600">Primer mes a mitad de precio</dt>
                  <dd className="tabular-nums text-marca">−{formatoMonto(lista - hoy, moneda)}</dd>
                </div>
              )}
              <div className="flex items-baseline justify-between gap-3 border-t border-dashed border-slate-300 pt-3">
                <dt className="font-semibold">{afuera ? "Primer pago" : "Hoy pagás"}</dt>
                <dd className="titular text-[28px] font-semibold tabular-nums">{formatoMonto(hoy, moneda)}</dd>
              </div>
            </dl>
            <p className="mt-3 text-[14px] leading-snug text-slate-600">
              {conPromo && `Después, ${formatoMonto(lista, moneda)} por mes. `}
              {afuera
                ? `Antes de cada vencimiento te avisamos por mail cómo pagar.`
                : `Mercado Pago lo cobra solo cada ${periodo === "anual" ? "año" : "mes"}, con tarjeta o dinero en cuenta.`}
            </p>
            {opciones?.demo && <p className="mt-3 rounded-lg bg-sky-50 px-3 py-2 text-[14px] font-semibold text-sky-800">Modo de prueba: no se cobra nada.</p>}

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
                  {error.reintentar && <p className="mt-1">Cuando quieras, probá de nuevo con el mismo botón.</p>}
                </Aviso>
              )}
              {intento && cantidadErrores > 0 && !error && (
                <Aviso titulo={cantidadErrores === 1 ? "Falta un dato" : `Faltan ${cantidadErrores} datos`}>Están marcados en rojo, más arriba.</Aviso>
              )}
              {sinCobroEnPesos && (
                <Aviso tono="atencion" titulo="Todavía no cobramos online en pesos">
                  Escribinos por WhatsApp y te damos de alta en el día.
                </Aviso>
              )}
              {boton}
              {!afuera && !sinCobroEnPesos && (
                <p className="text-center text-[13px] text-slate-500">El pago lo hacés en Mercado Pago: nunca vemos tu tarjeta.</p>
              )}
            </div>
          </div>
          <NotaPersonal className="mt-6 px-1">
            <p>
              ¿Preferís hablarlo antes de pagar?{" "}
              <a href={ayuda} target="_blank" rel="noreferrer" className={LINK}>
                Escribime por WhatsApp
              </a>
              . Contesto yo.
            </p>
            <p className="mt-2">
              Si necesitás algo distinto, como otra sede o una página web,{" "}
              <a href={linkWhatsApp(MENSAJE_A_MEDIDA, WHATSAPP_PORTADA)} target="_blank" rel="noreferrer" className={LINK}>
                armamos un plan a medida
              </a>
              .
            </p>
          </NotaPersonal>
        </aside>
      </div>

      {/* Celular: el total y el botón siempre a mano, hasta que se ve el resumen completo. */}
      <div
        className={`fixed inset-x-0 bottom-0 z-20 border-t border-slate-300 bg-papel/95 px-4 pb-[max(env(safe-area-inset-bottom),12px)] pt-3 backdrop-blur transition lg:hidden ${
          resumenVisible ? "pointer-events-none translate-y-full opacity-0" : ""
        }`}
        aria-hidden={resumenVisible}
      >
        <div className="mx-auto flex max-w-[640px] items-center gap-3">
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] text-slate-600">
              {PLANES[plan].nombre}, {periodo === "anual" ? "anual" : "mensual"}
              {conPromo ? " · primer mes a mitad de precio" : ""}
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
            className="inline-flex min-h-12 shrink-0 items-center justify-center rounded-full bg-marca px-5 text-[15px] font-semibold text-white"
          >
            {afuera ? "Seguir" : "Ir a pagar"}
          </button>
        </div>
      </div>
    </div>
  );
}
