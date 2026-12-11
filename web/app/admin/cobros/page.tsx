"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Aviso, BOTON_CHICO, BOTON_PELIGRO, Chip, Confirmar, Copiar, Girando } from "@/components/cobros/ui";
import { linkWhatsApp } from "@/lib/api";
import {
  cobros,
  dia,
  type FacturaPanel,
  linkContratar,
  type Moneda,
  monedaDelPais,
  PAISES,
  type PanelCobros,
  type Periodo,
  type PlanId,
  PLANES,
  type SuscripcionPanel,
} from "@/lib/cobros";

// Cobros: clientes, cobros de afuera para confirmar, Facturas E para hacer, pedidos de baja y facturas con error.
// Cada acción que cambia algo pide confirmación y dice qué pasó.

type Cliente = PanelCobros["clientes"][number];
type Pendiente = PanelCobros["cobros_pendientes"][number];
type Accion =
  | { tipo: "baja"; cliente: Cliente; s: SuscripcionPanel }
  | { tipo: "pago"; p: Pendiente }
  | { tipo: "precios" };
type Filtro = "todos" | "activos" | "pausados" | "bajas";

const METODOS: Record<string, string> = {
  mercadopago: "Mercado Pago",
  tarjeta: "tarjeta (link)",
  payoneer: "Payoneer",
  transferencia: "transferencia",
  demo: "prueba",
};

function Tarjeta({ titulo, contador, children, id }: { titulo: string; contador?: number; children: React.ReactNode; id?: string }) {
  return (
    <section id={id} className="scroll-mt-4 rounded-3xl border border-slate-200 bg-white p-4 sm:p-6">
      <h2 className="flex items-center gap-2 text-[18px] font-semibold">
        {titulo}
        {contador !== undefined && (
          <span className="inline-flex min-w-6 items-center justify-center rounded-full bg-slate-100 px-2 text-[13px] font-semibold text-slate-700">
            {contador}
          </span>
        )}
      </h2>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Numero({ titulo, valor, detalle, tono = "neutro", href }: { titulo: string; valor: React.ReactNode; detalle?: string; tono?: "neutro" | "atencion"; href?: string }) {
  const caja = (
    <div
      className={`h-full rounded-3xl border p-4 sm:p-5 ${tono === "atencion" ? "border-amber-200 bg-amber-50" : "border-slate-200 bg-white"} ${href ? "transition hover:border-marca/40" : ""}`}
    >
      <p className="text-[13px] font-semibold uppercase tracking-wide text-slate-500">{titulo}</p>
      <div className="titular mt-1 text-[26px] font-semibold leading-tight tabular-nums sm:text-[30px]">{valor}</div>
      {detalle && <p className="mt-1 text-[13px] text-slate-600">{detalle}</p>}
    </div>
  );
  return href ? <a href={href}>{caja}</a> : caja;
}

function Config({ ok, texto }: { ok: "si" | "prueba" | "no"; texto: string }) {
  const color = { si: "bg-emerald-500", prueba: "bg-amber-500", no: "bg-red-500" }[ok];
  return (
    <span className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1 text-[13px] text-slate-700">
      <span className={`h-2 w-2 rounded-full ${color}`} aria-hidden />
      {texto}
    </span>
  );
}

function FacturaE({ f, alGuardar, avisar }: { f: FacturaPanel; alGuardar: () => Promise<void>; avisar: (t: string, ok: boolean) => void }) {
  const [numero, setNumero] = useState("");
  const [cae, setCae] = useState("");
  const [guardando, setGuardando] = useState(false);
  const r = (f.datos.receptor ?? {}) as Record<string, string | number | null>;
  const filas: [string, string][] = [
    ["Cliente", String(r.nombre ?? "")],
    ["País de destino", String(r.pais ?? "")],
    ["Id. impositivo", String(r.documento ?? "—")],
    ["Domicilio", String(r.domicilio ?? "—")],
    ["Mail", String(r.email ?? "")],
    ["Concepto", String(f.datos.concepto ?? "")],
    ["Período", `${f.datos.desde ?? ""} al ${f.datos.hasta ?? ""}`],
    ["Importe", f.monto_texto],
    ["Moneda (ARCA)", String(f.datos.moneda_arca ?? "")],
    ["Tipo de exportación", String(f.datos.tipo_exportacion ?? "")],
    ["Forma de pago", String(f.datos.forma_pago ?? "")],
    ["Punto de venta", String(f.punto_venta)],
  ];
  return (
    <div className="rounded-2xl border border-slate-200 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <p className="font-semibold">Factura E para hacer en Comprobantes en línea</p>
        <Chip estado="pendiente" />
      </div>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[14px]">
        {filas.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-slate-500">{k}</dt>
            <dd className="break-words">{v}</dd>
          </div>
        ))}
      </dl>
      <form
        className="mt-4 flex flex-wrap items-end gap-3"
        onSubmit={async (e) => {
          e.preventDefault();
          setGuardando(true);
          try {
            await cobros.facturaEmitida(f.id, Number(numero), cae);
            avisar(`Factura E ${numero} marcada como emitida.`, true);
            await alGuardar();
          } catch (err) {
            avisar(`No se pudo guardar la factura: ${err instanceof Error ? err.message : "error desconocido"}.`, false);
          } finally {
            setGuardando(false);
          }
        }}
      >
        <label className="text-[14px] font-medium">
          Número
          <input
            value={numero}
            onChange={(e) => setNumero(e.target.value.replace(/\D/g, ""))}
            required
            inputMode="numeric"
            className="mt-1 block w-28 rounded-xl border border-slate-300 px-3 py-2 text-[16px] focus:border-marca focus:outline-none"
          />
        </label>
        <label className="text-[14px] font-medium">
          CAE (opcional)
          <input
            value={cae}
            onChange={(e) => setCae(e.target.value)}
            className="mt-1 block w-44 rounded-xl border border-slate-300 px-3 py-2 text-[16px] focus:border-marca focus:outline-none"
          />
        </label>
        <button className={BOTON_CHICO} disabled={guardando || !numero}>
          {guardando && <Girando className="h-4 w-4" />}
          {numero ? "Marcar como emitida" : "Poné el número para guardar"}
        </button>
      </form>
    </div>
  );
}

/** Arma el link a /contratar con el plan y los datos del cliente, para mandárselo por WhatsApp después del diagnóstico. */
function ArmarLink() {
  const [plan, setPlan] = useState<PlanId>("gestion");
  const [periodo, setPeriodo] = useState<Periodo>("mensual");
  const [pais, setPais] = useState("Argentina");
  const [moneda, setMoneda] = useState<Moneda>("ARS");
  const [d, setD] = useState({ negocio: "", zona: "", nombre: "", email: "", whatsapp: "" });
  const [base, setBase] = useState("https://aparece.com.ar");
  useEffect(() => setBase(window.location.origin), []);
  const link = linkContratar(base, { plan, periodo, moneda, pais, ...d });
  const mensaje = `Hola${d.nombre ? ` ${d.nombre.split(" ")[0]}` : ""}, te dejo el link para contratar el plan ${PLANES[plan].nombre} de Aparecé${
    d.negocio ? ` para ${d.negocio}` : ""
  }. Ya tiene tus datos cargados, solo revisalos y pagás: ${link}`;
  const campo = "mt-1 block w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-[15px] outline-none focus:border-slate-900";
  return (
    <Tarjeta id="armar-link" titulo="Armar el link de pago para un cliente">
      <p className="text-[14px] text-slate-600">
        Después del diagnóstico, completá lo que sepas y mandale el link: le llega el formulario con el plan y sus datos ya cargados.
      </p>
      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        <label className="text-[14px] font-medium">
          Plan
          <select className={campo} value={plan} onChange={(e) => setPlan(e.target.value as PlanId)}>
            {(Object.keys(PLANES) as PlanId[]).map((p) => (
              <option key={p} value={p}>
                {PLANES[p].nombre}
              </option>
            ))}
          </select>
        </label>
        <label className="text-[14px] font-medium">
          Período
          <select className={campo} value={periodo} onChange={(e) => setPeriodo(e.target.value as Periodo)}>
            <option value="mensual">Mensual</option>
            <option value="anual">Anual</option>
          </select>
        </label>
        <label className="text-[14px] font-medium">
          País
          <select
            className={campo}
            value={pais}
            onChange={(e) => {
              setPais(e.target.value);
              setMoneda(e.target.value === "Argentina" ? "ARS" : monedaDelPais(e.target.value));
            }}
          >
            {PAISES.map((p) => (
              <option key={p.nombre} value={p.nombre}>
                {p.nombre}
              </option>
            ))}
          </select>
        </label>
        {(
          [
            ["negocio", "Negocio"],
            ["zona", "Barrio y ciudad"],
            ["nombre", "Nombre"],
            ["email", "Mail"],
            ["whatsapp", "WhatsApp"],
          ] as const
        ).map(([k, t]) => (
          <label key={k} className="text-[14px] font-medium">
            {t}
            <input className={campo} value={d[k]} onChange={(e) => setD((x) => ({ ...x, [k]: e.target.value }))} maxLength={120} />
          </label>
        ))}
      </div>
      <p className="mt-4 break-all rounded-xl bg-slate-50 px-3 py-2 font-mono text-[13px] text-slate-700">{link}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Copiar texto={link} etiqueta="Copiar link" />
        <Copiar texto={mensaje} etiqueta="Copiar mensaje" />
        {d.whatsapp && (
          <a className={BOTON_CHICO} href={linkWhatsApp(mensaje, d.whatsapp.replace(/\D/g, ""))} target="_blank" rel="noreferrer">
            Mandárselo por WhatsApp
          </a>
        )}
      </div>
    </Tarjeta>
  );
}

export default function Pagina() {
  const [p, setP] = useState<PanelCobros | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState<string | null>(null);
  const [aviso, setAviso] = useState<{ texto: string; ok: boolean } | null>(null);
  const [accion, setAccion] = useState<Accion | null>(null);
  const [filtro, setFiltro] = useState<Filtro>("todos");
  const [busqueda, setBusqueda] = useState("");

  const cargar = useCallback(async () => {
    try {
      setP(await cobros.panel());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo cargar.");
    }
  }, []);

  useEffect(() => {
    cargar();
  }, [cargar]);

  const avisar = useCallback((texto: string, ok: boolean) => setAviso({ texto, ok }), []);

  async function hacer(clave: string, accionApi: () => Promise<unknown>, exito: (r: unknown) => string) {
    setOcupado(clave);
    setAviso(null);
    try {
      const r = await accionApi();
      setAviso({ texto: exito(r), ok: true });
      await cargar();
    } catch (e) {
      setAviso({ texto: `No se pudo: ${e instanceof Error ? e.message : "error desconocido"}.`, ok: false });
    } finally {
      setOcupado(null);
      setAccion(null);
    }
  }

  const clientes = useMemo(() => {
    if (!p) return [];
    const t = busqueda.trim().toLowerCase();
    return p.clientes.filter((c) => {
      const estados = c.suscripciones.map((s) => s.estado);
      const pasa =
        filtro === "todos" ||
        (filtro === "activos" && estados.includes("activa")) ||
        (filtro === "pausados" && estados.includes("pausada")) ||
        (filtro === "bajas" && c.estado === "baja");
      return pasa && (!t || `${c.negocio} ${c.nombre} ${c.email} ${c.zona}`.toLowerCase().includes(t));
    });
  }, [p, filtro, busqueda]);

  if (error)
    return (
      <Aviso
        titulo="No se pudo cargar el panel de cobros"
        acciones={
          <button className={BOTON_CHICO} onClick={cargar}>
            Reintentar
          </button>
        }
      >
        {error}
      </Aviso>
    );
  if (!p)
    return (
      <p className="flex items-center gap-2 text-slate-500">
        <Girando /> Cargando cobros…
      </p>
    );

  const c = p.configuracion;
  const paraRevisar = p.facturas_para_revisar.length + p.pedidos_para_revisar.length;
  const cuenta = (f: Filtro) =>
    p.clientes.filter((cl) =>
      f === "todos"
        ? true
        : f === "activos"
          ? cl.suscripciones.some((s) => s.estado === "activa")
          : f === "pausados"
            ? cl.suscripciones.some((s) => s.estado === "pausada")
            : cl.estado === "baja",
    ).length;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="titular text-[28px] font-semibold leading-tight">Cobros</h1>
          <div className="mt-2 flex flex-wrap gap-2">
            <Config ok={c.mercadopago ? "si" : c.demo ? "prueba" : "no"} texto={`Mercado Pago: ${c.mercadopago ? "conectado" : c.demo ? "modo de prueba" : "sin conectar"}`} />
            <Config
              ok={c.facturacion === "afipsdk" ? (c.entorno_arca === "prod" ? "si" : "prueba") : "prueba"}
              texto={`Facturas C: ${c.facturacion === "afipsdk" ? `ARCA ${c.entorno_arca === "prod" ? "producción" : "homologación"}` : "simuladas"}`}
            />
            <Config ok={c.avisos_por_mail ? "si" : "no"} texto={`Mails: ${c.avisos_por_mail ? "sí" : "no"}`} />
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            className={BOTON_CHICO}
            disabled={!!ocupado}
            onClick={() =>
              hacer("tareas", cobros.tareasDiarias, (r) => {
                const x = r as Record<string, unknown>;
                const partes = Object.entries(x)
                  .filter(([, v]) => typeof v === "number" || (Array.isArray(v) && v.length))
                  .map(([k, v]) => `${k.replaceAll("_", " ")}: ${Array.isArray(v) ? v.length : v}`);
                return partes.length ? `Tareas del día corridas. ${partes.join(" · ")}.` : "Tareas del día corridas: no había nada para hacer.";
              })
            }
          >
            {ocupado === "tareas" && <Girando className="h-4 w-4" />}
            Correr las tareas del día
          </button>
          <button className={BOTON_CHICO} disabled={!!ocupado} onClick={() => setAccion({ tipo: "precios" })} title="Después de cambiar COBRO_MEDICION_ARS y COBRO_GESTION_ARS en Render">
            Aplicar precios nuevos en pesos
          </button>
        </div>
      </div>

      {p.alertas.length > 0 && (
        <Aviso tono="atencion" titulo={p.alertas.length === 1 ? "Falta configurar algo antes de cobrar de verdad" : `Faltan configurar ${p.alertas.length} cosas antes de cobrar de verdad`}>
          <ul className="list-disc space-y-1 pl-5">
            {p.alertas.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </Aviso>
      )}

      {aviso && (
        <Aviso
          tono={aviso.ok ? "ok" : "error"}
          titulo={aviso.ok ? "Hecho" : "Algo falló"}
          acciones={
            <button className={BOTON_CHICO} onClick={() => setAviso(null)}>
              Cerrar
            </button>
          }
        >
          {aviso.texto}
        </Aviso>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Numero titulo="Clientes activos" valor={p.activos} />
        <Numero
          titulo="Ingreso por mes"
          valor={
            Object.keys(p.ingreso_mensual).length === 0 ? (
              <span className="text-slate-400">—</span>
            ) : (
              Object.values(p.ingreso_mensual).map((v) => (
                <span key={v} className="block">
                  {v}
                </span>
              ))
            )
          }
          detalle="Suscripciones activas, sin promo"
        />
        <Numero
          titulo="Se cobra el próximo mes"
          valor={
            Object.keys(p.proximo_mes).length === 0 ? (
              <span className="text-slate-400">—</span>
            ) : (
              Object.values(p.proximo_mes).map((v) => (
                <span key={v} className="block">
                  {v}
                </span>
              ))
            )
          }
          detalle="Renovaciones de los próximos 31 días"
        />
        <Numero
          titulo="Cobros por confirmar"
          valor={p.cobros_pendientes.length}
          tono={p.cobros_pendientes.length ? "atencion" : "neutro"}
          detalle={(() => {
            const avisaron = p.cobros_pendientes.filter((x) => x.informado).length;
            return avisaron ? `${avisaron} ${avisaron === 1 ? "avisó" : "avisaron"} que ya pagó` : "Tarjeta, transferencias y Payoneer";
          })()}
          href={p.cobros_pendientes.length ? "#por-confirmar" : undefined}
        />
        <Numero
          titulo="Para revisar"
          valor={paraRevisar}
          tono={paraRevisar ? "atencion" : "neutro"}
          detalle="Facturas y pedidos de baja"
          href={paraRevisar ? "#para-revisar" : undefined}
        />
        <Numero titulo="Altas del mes" valor={p.mes.altas} detalle="Clientes que pagaron por primera vez" />
        <Numero titulo="Bajas del mes" valor={p.mes.bajas} />
        <Numero
          titulo="Sin pagar"
          valor={p.pendientes_de_pago.length}
          detalle="Empezaron a contratar y no pagaron (vencen a los 7 días)"
          href={p.pendientes_de_pago.length ? "#sin-pagar" : undefined}
        />
        <Numero
          titulo="Promo 50%"
          valor={
            <>
              {p.promo.usados} <span className="text-[18px] font-normal text-slate-500">de {p.promo.cupos}</span>
            </>
          }
          tono={p.promo.libres === 0 ? "atencion" : "neutro"}
          detalle={p.promo.libres === 0 ? "No quedan lugares: se cobra precio de lista" : `Quedan ${p.promo.libres} lugares`}
        />
      </div>

      {p.cobros_pendientes.length > 0 && (
        <Tarjeta id="por-confirmar" titulo="Cobros de afuera por confirmar" contador={p.cobros_pendientes.length}>
          <ul className="divide-y divide-slate-100">
            {p.cobros_pendientes.map((x) => (
              <li key={x.id} className="flex flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0 text-[15px]">
                  <p className="flex flex-wrap items-center gap-2">
                    <strong>{x.negocio}</strong>
                    {x.informado ? (
                      <Chip estado="activa" texto={`Avisó que pagó · ${dia(x.informado)}`} />
                    ) : x.pausada ? (
                      <Chip estado="pausada" texto={`Pausado · ${x.atraso} días de atraso`} />
                    ) : x.atraso > 0 ? (
                      <Chip estado="error" texto={`Venció hace ${x.atraso} ${x.atraso === 1 ? "día" : "días"}`} />
                    ) : (
                      <Chip estado="pendiente" texto={x.primer_pago ? "Primer pago" : `Vence ${dia(x.vence)}`} />
                    )}
                  </p>
                  <p className="mt-0.5 text-slate-600">
                    <span className="font-semibold tabular-nums text-slate-900">{x.monto_texto}</span> por {METODOS[x.metodo] ?? x.metodo} · ref.{" "}
                    <span className="font-mono">{x.referencia}</span> · {x.pais}
                  </p>
                  {x.comprobante && <p className="text-[14px] text-slate-700">Comprobante: {x.comprobante}</p>}
                  {x.metodo === "payoneer" && !x.informado && <p className="text-[14px] text-slate-500">Pedido de pago a {x.email}</p>}
                </div>
                <div className="flex flex-wrap gap-2">
                  {!x.informado && (
                    <a
                      className={BOTON_CHICO}
                      href={linkWhatsApp(
                        `Hola ${x.nombre.split(" ")[0]}, soy Valentino de Aparecé. Te escribo por el pago de ${x.monto_texto} de ${x.negocio}. Acá tenés los datos para pagar y el botón para avisarme: ${x.link}`,
                        x.whatsapp.replace(/\D/g, ""),
                      )}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Escribirle
                    </a>
                  )}
                  <button className={BOTON_CHICO} disabled={!!ocupado} onClick={() => setAccion({ tipo: "pago", p: x })}>
                    Llegó el pago
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </Tarjeta>
      )}

      {p.pendientes_de_pago.length > 0 && (
        <Tarjeta id="sin-pagar" titulo="Empezaron a contratar y no pagaron" contador={p.pendientes_de_pago.length}>
          <p className="mb-2 text-[14px] text-slate-600">
            A los 7 días se cancelan solas en Mercado Pago (con las tareas del día). Si alguien se trabó, escribile: el link sigue sirviendo hasta entonces.
          </p>
          <ul className="divide-y divide-slate-100">
            {p.pendientes_de_pago.map((x) => (
              <li key={x.id} className="flex flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0 text-[15px]">
                  <p className="flex flex-wrap items-center gap-2">
                    <strong>{x.negocio}</strong>
                    <Chip estado="pendiente" texto={`Desde ${dia(x.creado)}`} />
                  </p>
                  <p className="mt-0.5 break-words text-slate-600">
                    {x.plan} {x.periodo} · <span className="font-semibold tabular-nums text-slate-900">{x.monto_texto}</span> ·{" "}
                    {METODOS[x.metodo] ?? x.metodo} · {x.email}
                  </p>
                </div>
                <a
                  className={BOTON_CHICO}
                  href={linkWhatsApp(
                    `Hola, soy Valentino de Aparecé. Vi que empezaste a contratar el plan ${x.plan} para ${x.negocio} y no se completó el pago. ¿Te ayudo?${x.link ? ` Este es tu link: ${x.link}` : ""}`,
                    x.whatsapp,
                  )}
                  target="_blank"
                  rel="noreferrer"
                >
                  Escribirle por WhatsApp
                </a>
              </li>
            ))}
          </ul>
        </Tarjeta>
      )}

      <ArmarLink />

      {paraRevisar > 0 && (
        <div id="para-revisar" className="scroll-mt-4 space-y-5">
          {p.pedidos_para_revisar.length > 0 && (
            <Tarjeta titulo="Pedidos de baja o arrepentimiento (responder en 24 horas)" contador={p.pedidos_para_revisar.length}>
              <ul className="divide-y divide-slate-100">
                {p.pedidos_para_revisar.map((x) => (
                  <li key={x.id} className="flex flex-col gap-3 py-3 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0 text-[15px]">
                      <p className="flex flex-wrap items-center gap-2">
                        <Chip estado={x.tipo === "baja" ? "baja" : "arrepentimiento"} />
                        <strong>{x.codigo}</strong>
                        <span className="text-slate-500">{dia(x.creado)}</span>
                      </p>
                      <p className="mt-1 break-words text-slate-700">
                        {x.email}
                        {x.negocio ? ` · ${x.negocio}` : ""}
                      </p>
                      {x.detalle && <p className="mt-1 whitespace-pre-line text-[14px] text-slate-600">{x.detalle}</p>}
                    </div>
                    <button
                      className={BOTON_CHICO}
                      disabled={!!ocupado}
                      onClick={() => hacer(`pedido-${x.id}`, () => cobros.pedidoResuelto(x.id), () => `Pedido ${x.codigo} marcado como resuelto.`)}
                    >
                      {ocupado === `pedido-${x.id}` && <Girando className="h-4 w-4" />}
                      Marcar como resuelto
                    </button>
                  </li>
                ))}
              </ul>
            </Tarjeta>
          )}

          {p.facturas_para_revisar.length > 0 && (
            <Tarjeta titulo="Facturas para revisar" contador={p.facturas_para_revisar.length}>
              <div className="space-y-3">
                {p.facturas_para_revisar.map((f) =>
                  f.tipo === "E" ? (
                    <FacturaE key={f.id} f={f} alGuardar={cargar} avisar={avisar} />
                  ) : (
                    <div key={f.id} className="rounded-2xl border border-red-200 bg-red-50 px-4 py-3 text-[15px] text-red-900">
                      <p className="flex flex-wrap items-center gap-2 font-semibold">
                        <Chip estado="error" /> Factura C de {f.monto_texto} sin emitir
                      </p>
                      <p className="mt-1">{f.error}</p>
                      <p className="mt-1 text-[14px] text-red-800">Se reintenta sola cada día. Si sigue, revisá Afip SDK y ARCA.</p>
                    </div>
                  ),
                )}
              </div>
            </Tarjeta>
          )}
        </div>
      )}

      <Tarjeta titulo="Clientes" contador={p.clientes.length}>
        {p.clientes.length === 0 ? (
          <p className="text-slate-500">Todavía no hay clientes que hayan pagado.</p>
        ) : (
          <>
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="-mx-1 flex gap-1.5 overflow-x-auto px-1 pb-1" role="tablist" aria-label="Filtrar clientes">
                {(
                  [
                    ["todos", "Todos"],
                    ["activos", "Activos"],
                    ["pausados", "Pausados"],
                    ["bajas", "De baja"],
                  ] as const
                ).map(([f, t]) => (
                  <button
                    key={f}
                    role="tab"
                    aria-selected={filtro === f}
                    onClick={() => setFiltro(f)}
                    className={`shrink-0 rounded-full px-3.5 py-1.5 text-[14px] font-semibold transition ${
                      filtro === f ? "bg-marca text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                    }`}
                  >
                    {t} <span className={filtro === f ? "text-white/80" : "text-slate-500"}>{cuenta(f)}</span>
                  </button>
                ))}
              </div>
              <input
                type="search"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar negocio, nombre o mail"
                aria-label="Buscar clientes"
                className="w-full rounded-full border border-slate-300 px-4 py-2 text-[16px] focus:border-marca focus:outline-none sm:w-72"
              />
            </div>
            {clientes.length === 0 ? (
              <p className="mt-4 text-slate-500">Ningún cliente coincide.</p>
            ) : (
              <ul className="mt-4 space-y-3">
                {clientes.map((cl) => (
                  <li key={cl.id} className="rounded-2xl border border-slate-200 p-4">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="flex flex-wrap items-center gap-2 text-[16px]">
                          <strong className="break-words">{cl.negocio}</strong>
                          <Chip estado={cl.estado} />
                        </p>
                        <p className="mt-0.5 break-words text-[14px] text-slate-600">
                          {cl.zona} · {cl.nombre} · {cl.email}
                          {cl.alta ? ` · alta ${dia(cl.alta)}` : ""}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <a className={BOTON_CHICO} href={linkWhatsApp(`Hola ${cl.nombre}!`, cl.whatsapp)} target="_blank" rel="noreferrer">
                          WhatsApp
                        </a>
                        {cl.local_id && (
                          <Link className={BOTON_CHICO} href={`/admin/local/?id=${cl.local_id}`}>
                            Ver local
                          </Link>
                        )}
                      </div>
                    </div>
                    <ul className="mt-3 space-y-2">
                      {cl.suscripciones.map((s) => (
                        <li key={s.id} className="flex flex-col gap-2 rounded-xl bg-slate-50 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between">
                          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[14px]">
                            <Chip estado={s.estado} />
                            {s.metodo === "demo" && <Chip estado="prueba" />}
                            <span className="font-semibold">
                              {s.plan} {s.periodo}
                            </span>
                            <span className="tabular-nums">{s.monto_texto}</span>
                            <span className="text-slate-500">· {METODOS[s.metodo] ?? s.metodo}</span>
                            {s.promo && <span className="text-marca">· con promo</span>}
                            {s.proximo_cobro && s.estado === "activa" && <span className="text-slate-500">· próximo cobro {dia(s.proximo_cobro)}</span>}
                          </div>
                          {(s.estado === "activa" || s.estado === "pausada") && (
                            <button className={BOTON_PELIGRO} disabled={!!ocupado} onClick={() => setAccion({ tipo: "baja", cliente: cl, s })}>
                              Dar de baja
                            </button>
                          )}
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </Tarjeta>

      {p.facturas_recientes.length > 0 && (
        <Tarjeta titulo="Últimas facturas" contador={p.facturas_recientes.length}>
          <ul className="divide-y divide-slate-100">
            {p.facturas_recientes.map((f) => (
              <li key={f.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-[15px]">
                <Link className="font-semibold text-marca underline-offset-2 hover:underline" href={`/factura/?id=${f.id}`}>
                  Factura {f.tipo} {String(f.punto_venta).padStart(5, "0")}-{String(f.numero ?? 0).padStart(8, "0")}
                </Link>
                <span className="flex flex-wrap items-center gap-2 text-slate-600">
                  <span className="tabular-nums text-slate-900">{f.monto_texto}</span> · {dia(f.fecha)}
                  <Chip estado={f.estado} />
                </span>
              </li>
            ))}
          </ul>
        </Tarjeta>
      )}

      <Confirmar
        abierto={accion?.tipo === "baja"}
        titulo={accion?.tipo === "baja" ? `¿Dar de baja a ${accion.cliente.negocio}?` : ""}
        textoConfirmar="Sí, dar de baja"
        peligro
        ocupado={!!ocupado}
        alCancelar={() => setAccion(null)}
        alConfirmar={() => {
          if (accion?.tipo !== "baja") return;
          const { cliente, s } = accion;
          hacer(`baja-${s.id}`, () => cobros.baja(s.id), () => `${cliente.negocio} quedó dado de baja. No se le cobra más.`);
        }}
      >
        {accion?.tipo === "baja" && (
          <>
            <p>
              Plan {accion.s.plan} {accion.s.periodo}, {accion.s.monto_texto}, por {METODOS[accion.s.metodo] ?? accion.s.metodo}.
            </p>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              <li>{accion.s.metodo === "mercadopago" ? "Se cancela la suscripción en Mercado Pago: no se le cobra más." : "No se le cobra más."}</li>
              <li>{accion.s.proximo_cobro ? `El servicio sigue hasta el ${dia(accion.s.proximo_cobro)}.` : "El servicio sigue hasta el final del período pagado."}</li>
              <li className="font-semibold text-red-700">No se puede deshacer: para volver, tiene que contratar de nuevo.</li>
            </ul>
          </>
        )}
      </Confirmar>

      <Confirmar
        abierto={accion?.tipo === "pago"}
        titulo="¿Llegó este pago?"
        textoConfirmar="Sí, llegó"
        ocupado={!!ocupado}
        alCancelar={() => setAccion(null)}
        alConfirmar={() => {
          if (accion?.tipo !== "pago") return;
          const x = accion.p;
          hacer(`pago-${x.id}`, () => cobros.confirmarPago(x.id), () => `Pago de ${x.negocio} confirmado. Quedó activo y se armó la factura.`);
        }}
      >
        {accion?.tipo === "pago" && (
          <p>
            {accion.p.monto_texto} de <strong>{accion.p.negocio}</strong> por {METODOS[accion.p.metodo] ?? accion.p.metodo} (ref. {accion.p.referencia}).
            Al confirmar, el cliente queda activo y se arma la factura. Confirmalo solo si ya ves la plata en la cuenta.
          </p>
        )}
      </Confirmar>

      <Confirmar
        abierto={accion?.tipo === "precios"}
        titulo="¿Aplicar los precios nuevos en pesos?"
        textoConfirmar="Sí, aplicar"
        ocupado={!!ocupado}
        alCancelar={() => setAccion(null)}
        alConfirmar={() =>
          hacer("precios", cobros.ajustarPrecios, (r) => {
            const x = r as { cambiadas: number; errores: string[] };
            return `${x.cambiadas} suscripciones pasaron al precio nuevo.${x.errores.length ? ` Errores: ${x.errores.join("; ")}` : ""}`;
          })
        }
      >
        <p>
          Las suscripciones mensuales en pesos pasan a los precios de COBRO_MEDICION_ARS y COBRO_GESTION_ARS. Mercado Pago les cobra el monto nuevo
          desde el próximo cobro. Hacelo después de cambiar esos valores en Render.
        </p>
      </Confirmar>
    </div>
  );
}
