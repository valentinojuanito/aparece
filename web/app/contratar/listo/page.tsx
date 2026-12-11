"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { PagoAfuera } from "@/components/cobros/PagoAfuera";
import { Aviso, BOTON_CHICO, BOTON_PRINCIPAL, BOTON_SECUNDARIO, Girando, NotaPersonal } from "@/components/cobros/ui";
import { ErrorApi, linkWhatsApp } from "@/lib/api";
import { cobros, dia, type EstadoSuscripcion } from "@/lib/cobros";
import { WHATSAPP_PORTADA } from "@/lib/portada";

// Vuelta de Mercado Pago (back_url). Pregunta a la API cada pocos segundos hasta que el pago entra: el alta es
// automática. Pantallas: confirmando (se actualiza sola), aprobado, rechazado, no se completó, pausada y errores.
export default function Pagina() {
  return (
    <Suspense fallback={<Buscando />}>
      <Listo />
    </Suspense>
  );
}

const CADA_MS = 4000;
const MAXIMO_MS = 3 * 60 * 1000; // después de 3 minutos deja de preguntar sola y ofrece revisar de nuevo

function Buscando() {
  return (
    <Pantalla tono="espera" etiqueta="Buscando tu pago" titulo="Un segundo…">
      <p className="flex items-center gap-2">
        <Girando className="h-4 w-4 text-marca" /> Estamos mirando si ya entró.
      </p>
    </Pantalla>
  );
}

const PUNTOS = {
  ok: "bg-emerald-500",
  error: "bg-red-500",
  espera: "bg-amber-500",
  info: "bg-slate-400",
} as const;

function Pantalla({
  tono,
  etiqueta,
  titulo,
  children,
}: {
  tono: keyof typeof PUNTOS;
  etiqueta: string;
  titulo: string;
  children: React.ReactNode;
}) {
  // Cada vez que cambia el estado (esperando → pagado, rechazado…), el foco va al título y se anuncia.
  const ref = useRef<HTMLHeadingElement>(null);
  const primera = useRef(true);
  useEffect(() => {
    if (primera.current) {
      primera.current = false;
      return;
    }
    ref.current?.focus();
  }, [titulo]);
  return (
    <section className="max-w-[640px]" aria-live="polite" aria-atomic="true">
      <p className="flex items-center gap-2 text-[14px] font-medium text-slate-600">
        <span className={`h-2 w-2 rounded-full ${PUNTOS[tono]}`} aria-hidden />
        {etiqueta}
      </p>
      <h1 ref={ref} tabIndex={-1} className="titular mt-2 text-[30px] font-semibold leading-[1.1] !outline-none sm:text-[38px]">
        {titulo}
      </h1>
      <div className="mt-4 space-y-4 text-[17px] leading-relaxed text-slate-700">{children}</div>
    </section>
  );
}

function Listo() {
  const q = useSearchParams();
  const id = q.get("s") ?? "";
  const preapprovalId = q.get("preapproval_id");
  const [estado, setEstado] = useState<EstadoSuscripcion | null>(null);
  const [error, setError] = useState<"no_existe" | "conexion" | null>(null);
  const [desde, setDesde] = useState(() => Date.now());
  const [ultima, setUltima] = useState<Date | null>(null);
  const [agotado, setAgotado] = useState(false);
  const vivo = useRef(true);

  const consultar = useCallback(async () => {
    try {
      const e = await cobros.estado(id, preapprovalId);
      if (!vivo.current) return null;
      setEstado(e);
      setError(null);
      setUltima(new Date());
      return e;
    } catch (err) {
      if (!vivo.current) return null;
      setError(err instanceof ErrorApi && err.estado === 404 ? "no_existe" : "conexion");
      return null;
    }
  }, [id, preapprovalId]);

  useEffect(() => {
    vivo.current = true;
    return () => {
      vivo.current = false;
    };
  }, []);

  // Pregunta mientras siga pendiente (o activa sin factura todavía), hasta MAXIMO_MS.
  useEffect(() => {
    if (!id) return;
    let t: ReturnType<typeof setTimeout>;
    let cortado = false;
    const vuelta = async () => {
      const e = await consultar();
      if (cortado) return;
      const sigue = !e || (e.estado === "pendiente" && !e.rechazo && !e.instrucciones) || (e.estado === "activa" && !e.factura);
      if (!sigue) return;
      if (Date.now() - desde > MAXIMO_MS) return setAgotado(true);
      t = setTimeout(vuelta, CADA_MS);
    };
    vuelta();
    return () => {
      cortado = true;
      clearTimeout(t);
    };
  }, [id, desde, consultar]);

  const revisarDeNuevo = () => {
    setAgotado(false);
    setDesde(Date.now());
  };

  const ayuda = (motivo: string) =>
    linkWhatsApp(`Hola, ${motivo} (código ${id || "sin código"}).`, WHATSAPP_PORTADA);
  const BotonWhatsApp = ({ motivo, texto = "Escribir por WhatsApp" }: { motivo: string; texto?: string }) => (
    <a href={ayuda(motivo)} target="_blank" rel="noreferrer" className={BOTON_SECUNDARIO}>
      {texto}
    </a>
  );

  if (!id) {
    return (
      <Pantalla tono="info" etiqueta="Sin código" titulo="Falta el código de tu pago">
        <p>Esta página se abre sola cuando volvés de Mercado Pago. Si llegaste desde un link, puede estar incompleto.</p>
        <div className="flex flex-wrap gap-3 pt-2">
          <Link href="/contratar/" className={BOTON_PRINCIPAL}>
            Ir a contratar
          </Link>
          <BotonWhatsApp motivo="volví de pagar Aparecé y no veo la confirmación" />
        </div>
      </Pantalla>
    );
  }

  if (error === "no_existe") {
    return (
      <Pantalla tono="error" etiqueta="No lo encontramos" titulo="No encontramos ese pago">
        <p>
          El código <strong className="break-all">{id}</strong> no corresponde a ninguna suscripción. Si pagaste, escribinos y lo
          revisamos.
        </p>
        <div className="flex flex-wrap gap-3 pt-2">
          <BotonWhatsApp motivo="pagué Aparecé pero la página no encuentra mi pago" />
          <Link href="/contratar/" className={BOTON_SECUNDARIO}>
            Volver a contratar
          </Link>
        </div>
      </Pantalla>
    );
  }

  if (!estado) {
    if (error === "conexion") {
      return (
        <Pantalla tono="error" etiqueta="Sin conexión" titulo="No pudimos revisar tu pago">
          <p>Parece un problema de conexión. Si ya pagaste, quedate tranquilo: el pago está en Mercado Pago y lo vamos a ver igual.</p>
          <div className="flex flex-wrap gap-3 pt-2">
            <button type="button" className={BOTON_PRINCIPAL} onClick={revisarDeNuevo}>
              Probar de nuevo
            </button>
            <BotonWhatsApp motivo="volví de pagar Aparecé y la página no carga" />
          </div>
        </Pantalla>
      );
    }
    return <Buscando />;
  }

  const volverAContratar = `/contratar/?plan=${estado.plan_id}&periodo=${estado.periodo}&moneda=${estado.moneda}`;
  const prueba = estado.metodo === "demo";

  const afuera = estado.moneda !== "ARS";

  // ---------- Aprobado ----------
  if (estado.estado === "activa") {
    return (
      <Pantalla tono="ok" etiqueta={prueba ? "Pago de prueba" : "Pago confirmado"} titulo={`Listo, ${estado.negocio} ya está adentro`}>
        <p>
          Quedó dado de alta en el plan {estado.plan} {estado.periodo}. Gracias por la confianza.
        </p>
        {prueba && <p className="rounded-lg bg-sky-50 px-3 py-2 text-[15px] font-semibold text-sky-800">Modo de prueba: no se cobró nada.</p>}
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 border-y border-slate-200 py-3 text-[15px]">
          <dt className="text-slate-500">Pagaste</dt>
          <dd className="font-semibold tabular-nums">{estado.monto_texto}</dd>
          {estado.proximo_cobro && (
            <>
              <dt className="text-slate-500">{afuera ? "Próximo pago" : "Próximo cobro"}</dt>
              <dd>{dia(estado.proximo_cobro)}</dd>
            </>
          )}
          <dt className="text-slate-500">Código</dt>
          <dd className="break-all text-slate-600">{id}</dd>
        </dl>
        <h2 className="pt-2 text-[18px] font-semibold text-slate-900">Lo que viene</h2>
        <ol className="space-y-2">
          {[
            "En las próximas horas hábiles te escribo por WhatsApp para arrancar.",
            "Hacemos la primera medición de tu negocio y te mandamos el informe.",
            afuera
              ? "Unos días antes de cada vencimiento te llega un mail con cómo pagar. Te das de baja cuando quieras."
              : `Mercado Pago lo cobra solo cada ${estado.periodo === "anual" ? "año" : "mes"}. Te das de baja cuando quieras.`,
          ].map((t, n) => (
            <li key={t} className="grid grid-cols-[1.5rem_1fr]">
              <span className="tabular-nums text-slate-400">{n + 1}.</span>
              <span>{t}</span>
            </li>
          ))}
        </ol>
        <div className="flex flex-wrap items-center gap-3 pt-2">
          {estado.factura ? (
            <Link href={`/factura/?id=${estado.factura}`} className={BOTON_PRINCIPAL}>
              Ver la factura
            </Link>
          ) : (
            <p className="flex items-center gap-2 text-[15px] text-slate-600">
              {agotado ? null : <Girando className="h-4 w-4" />}
              {agotado ? "La factura te llega por mail en cuanto esté." : "Estamos haciendo tu factura…"}
            </p>
          )}
          <BotonWhatsApp motivo="acabo de contratar Aparecé" texto="Escribirme ahora" />
        </div>
        {estado.instrucciones && (
          <div className="border-t border-slate-200 pt-8">
            <h2 className="text-[20px] font-semibold text-slate-900">Tu próximo pago</h2>
            <div className="mt-4">
              <PagoAfuera suscripcion={id} i={estado.instrucciones} />
            </div>
          </div>
        )}
        <NotaPersonal className="pt-4">
          <p>Cualquier cosa que necesites, me escribís por WhatsApp. Lo atiendo yo.</p>
        </NotaPersonal>
      </Pantalla>
    );
  }

  // ---------- Pausada afuera: falta el pago del período ----------
  if (estado.estado === "pausada" && estado.instrucciones) {
    return (
      <Pantalla tono="espera" etiqueta="En pausa" titulo="Tu plan está en pausa">
        <p>
          No nos llegó el último pago de {estado.negocio}. En cuanto entra, el plan sigue como siempre: no se pierde nada de lo que ya hicimos.
        </p>
        <div className="pt-4">
          <PagoAfuera suscripcion={id} i={estado.instrucciones} />
        </div>
      </Pantalla>
    );
  }

  // ---------- Pausada: el cobro de este período no pasó ----------
  if (estado.estado === "pausada") {
    return (
      <Pantalla tono="espera" etiqueta="En pausa" titulo="Tu suscripción está en pausa">
        <p>Mercado Pago no pudo hacer el último cobro (por ejemplo, la tarjeta venció o no tenía saldo).</p>
        <p>Entrá a Mercado Pago → Suscripciones, actualizá el medio de pago y se reactiva sola. Si querés, te ayudamos.</p>
        <div className="flex flex-wrap gap-3 pt-2">
          <a href="https://www.mercadopago.com.ar/subscriptions" target="_blank" rel="noreferrer" className={BOTON_PRINCIPAL}>
            Ir a Mercado Pago
          </a>
          <BotonWhatsApp motivo="mi suscripción de Aparecé está pausada" />
        </div>
      </Pantalla>
    );
  }

  // ---------- Cancelada ----------
  if (estado.estado === "cancelada") {
    if (estado.pagado) {
      return (
        <Pantalla tono="info" etiqueta="De baja" titulo="Esta suscripción está dada de baja">
          <p>
            {estado.negocio} ya no tiene cobros automáticos.
            {estado.proximo_cobro ? ` El servicio sigue hasta el ${dia(estado.proximo_cobro)}.` : ""}
          </p>
          <div className="flex flex-wrap gap-3 pt-2">
            <Link href={volverAContratar} className={BOTON_PRINCIPAL}>
              Volver a contratar
            </Link>
            <BotonWhatsApp motivo="tengo una consulta sobre mi baja de Aparecé" />
          </div>
        </Pantalla>
      );
    }
    return (
      <Pantalla tono="info" etiqueta="Sin pagar" titulo="El pago no se completó">
        <p>La suscripción se canceló antes de pagar, así que no se te cobró nada.</p>
        <p>Si fue sin querer, podés empezar de nuevo: completar el formulario lleva un minuto.</p>
        <div className="flex flex-wrap gap-3 pt-2">
          <Link href={volverAContratar} className={BOTON_PRINCIPAL}>
            Empezar de nuevo
          </Link>
          <BotonWhatsApp motivo="quise contratar Aparecé y el pago no se completó" />
        </div>
      </Pantalla>
    );
  }

  // ---------- Vencida: pasaron 7 días sin pagar y el link se canceló ----------
  if (estado.estado === "vencida") {
    return (
      <Pantalla tono="info" etiqueta="Link vencido" titulo="Este link de pago venció">
        <p>Pasaron más de 7 días sin que se complete el pago, así que lo cancelamos. No se te cobró nada.</p>
        <p>Si todavía querés contratar, empezá de nuevo: completar el formulario lleva un minuto.</p>
        <div className="flex flex-wrap gap-3 pt-2">
          <Link href={volverAContratar} className={BOTON_PRINCIPAL}>
            Empezar de nuevo
          </Link>
          <BotonWhatsApp motivo="quise contratar Aparecé y el link de pago venció" />
        </div>
      </Pantalla>
    );
  }

  // ---------- Pendiente: afuera (tarjeta por link, transferencia o Payoneer) ----------
  if (estado.instrucciones) {
    return (
      <Pantalla
        tono="espera"
        etiqueta={estado.instrucciones.informado ? "Avisaste que pagaste" : "Esperando el pago"}
        titulo={estado.instrucciones.informado ? "Estamos buscando tu pago" : "Falta solo el pago"}
      >
        <p>
          Plan {estado.plan} {estado.periodo} para {estado.negocio}.
        </p>
        <div className="pt-4">
          <PagoAfuera suscripcion={id} i={estado.instrucciones} alAvisar={() => void consultar()} />
        </div>
      </Pantalla>
    );
  }

  // ---------- Rechazado ----------
  if (estado.rechazo) {
    return (
      <Pantalla tono="error" etiqueta="Pago rechazado" titulo="El pago no pasó">
        <p className="rounded-2xl bg-red-50 px-4 py-3 font-medium text-red-900">{estado.rechazo}</p>
        <p>No se te cobró nada. Podés probar de nuevo con la misma tarjeta (si corregís el dato) o con otra.</p>
        <div className="flex flex-wrap gap-3 pt-2">
          {estado.ir_a ? (
            <a href={estado.ir_a} className={BOTON_PRINCIPAL}>
              Probar de nuevo en Mercado Pago
            </a>
          ) : (
            <Link href={volverAContratar} className={BOTON_PRINCIPAL}>
              Empezar de nuevo
            </Link>
          )}
          <BotonWhatsApp motivo="Mercado Pago me rechazó el pago de Aparecé" />
        </div>
      </Pantalla>
    );
  }

  // ---------- Pendiente: Mercado Pago todavía no confirmó ----------
  if (agotado) {
    return (
      <Pantalla tono="espera" etiqueta="Esperando a Mercado Pago" titulo="Todavía no vemos tu pago">
        <p>Si pagaste, a veces Mercado Pago tarda unos minutos más en avisar. No hace falta que pagues de nuevo.</p>
        <p>Si saliste de Mercado Pago sin terminar, podés volver y completar el pago.</p>
        <div className="flex flex-wrap gap-3 pt-2">
          <button type="button" className={BOTON_PRINCIPAL} onClick={revisarDeNuevo}>
            Revisar de nuevo
          </button>
          {estado.ir_a && (
            <a href={estado.ir_a} className={BOTON_SECUNDARIO}>
              Terminar el pago
            </a>
          )}
        </div>
        <p className="pt-1 text-[15px]">
          ¿Ya pagaste y sigue igual?{" "}
          <a href={ayuda("pagué Aparecé y la página no confirma el pago")} target="_blank" rel="noreferrer" className="font-semibold text-marca underline">
            Escribinos por WhatsApp
          </a>
          .
        </p>
      </Pantalla>
    );
  }

  return (
    <Pantalla tono="espera" etiqueta="Confirmando" titulo="Estamos confirmando tu pago">
      <p>Suele tardar menos de un minuto. Esta página se actualiza sola: no hace falta que la recargues ni que pagues de nuevo.</p>
      <p className="flex items-center gap-2 text-[14px] text-slate-500" aria-live="polite">
        <span className="relative flex h-2.5 w-2.5">
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-marca opacity-60" />
          <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-marca" />
        </span>
        {ultima ? `Última revisión: ${ultima.toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}` : "Revisando…"}
      </p>
      {error === "conexion" && (
        <Aviso tono="atencion" titulo="Se cortó la conexión">
          Seguimos intentando. Si ya pagaste, el pago está en Mercado Pago igual.
        </Aviso>
      )}
      {estado.ir_a && (
        <p className="pt-2 text-[15px]">
          ¿Saliste de Mercado Pago sin terminar?{" "}
          <a href={estado.ir_a} className="font-semibold text-marca underline">
            Volver a Mercado Pago
          </a>
        </p>
      )}
      <div className="pt-1">
        <a href={ayuda("volví de pagar Aparecé y quiero confirmar el alta")} target="_blank" rel="noreferrer" className={BOTON_CHICO}>
          ¿Dudas? Escribinos
        </a>
      </div>
    </Pantalla>
  );
}
