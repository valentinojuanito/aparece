"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { fecha, linkWhatsApp } from "@/lib/api";
import { cobros, type FacturaPanel, type PanelCobros } from "@/lib/cobros";

// Cobros: clientes, cobros de afuera para confirmar, Facturas E para hacer y facturas con error.
const BOTON = "rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-semibold hover:bg-slate-50 disabled:opacity-50";

function Tarjeta({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5">
      <h2 className="text-lg font-semibold">{titulo}</h2>
      <div className="mt-3">{children}</div>
    </section>
  );
}

function FacturaE({ f, alGuardar }: { f: FacturaPanel; alGuardar: () => void }) {
  const [numero, setNumero] = useState("");
  const [cae, setCae] = useState("");
  const r = (f.datos.receptor ?? {}) as Record<string, string | number | null>;
  const filas: [string, string][] = [
    ["Cliente", String(r.nombre ?? "")],
    ["País de destino", String(r.pais ?? "")],
    ["Id. impositivo", String(r.documento ?? "")],
    ["Domicilio", String(r.domicilio ?? "")],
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
    <div className="rounded-xl border border-slate-200 p-4">
      <p className="font-semibold">Factura E para hacer en Comprobantes en línea</p>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {filas.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-slate-500">{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <form
        className="mt-3 flex flex-wrap items-end gap-2"
        onSubmit={async (e) => {
          e.preventDefault();
          await cobros.facturaEmitida(f.id, Number(numero), cae);
          alGuardar();
        }}
      >
        <label className="text-sm">
          Número
          <input value={numero} onChange={(e) => setNumero(e.target.value)} required inputMode="numeric" className="ml-2 w-24 rounded-lg border border-slate-300 px-2 py-1" />
        </label>
        <label className="text-sm">
          CAE
          <input value={cae} onChange={(e) => setCae(e.target.value)} className="ml-2 w-40 rounded-lg border border-slate-300 px-2 py-1" />
        </label>
        <button className={BOTON}>Marcar como emitida</button>
      </form>
    </div>
  );
}

export default function Pagina() {
  const [p, setP] = useState<PanelCobros | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    try {
      setP(await cobros.panel());
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo cargar.");
    }
  }, []);

  useEffect(() => {
    cargar();
  }, [cargar]);

  async function hacer(accion: () => Promise<unknown>, texto?: string) {
    setOcupado(true);
    setAviso(null);
    try {
      const r = await accion();
      if (texto) setAviso(`${texto}: ${JSON.stringify(r)}`);
      await cargar();
    } catch (e) {
      setAviso(e instanceof Error ? e.message : "No se pudo.");
    } finally {
      setOcupado(false);
    }
  }

  if (error) return <p className="rounded-xl bg-red-50 px-4 py-3 text-red-700">{error}</p>;
  if (!p) return <p className="text-slate-500">Cargando…</p>;

  const c = p.configuracion;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">Cobros</h1>
        <div className="flex flex-wrap gap-2">
          <button className={BOTON} disabled={ocupado} onClick={() => hacer(cobros.tareasDiarias, "Tareas del día")}>
            Correr las tareas del día
          </button>
          <button
            className={BOTON}
            disabled={ocupado}
            title="Después de cambiar COBRO_MEDICION_ARS y COBRO_GESTION_ARS en Render"
            onClick={() => {
              if (confirm("¿Pasar las suscripciones mensuales en pesos a los precios nuevos?")) hacer(cobros.ajustarPrecios, "Ajuste");
            }}
          >
            Aplicar precios nuevos en pesos
          </button>
        </div>
      </div>
      {aviso && <p className="rounded-xl bg-slate-100 px-4 py-2 text-sm">{aviso}</p>}
      <p className="text-sm text-slate-600">
        Mercado Pago: {c.mercadopago ? "conectado" : c.demo ? "modo de prueba" : "sin conectar"} · Facturas C:{" "}
        {c.facturacion === "afipsdk" ? `ARCA (${c.entorno_arca === "prod" ? "producción" : "homologación"})` : "simuladas"} · Mails:{" "}
        {c.avisos_por_mail ? "sí" : "no"}
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Tarjeta titulo="Clientes activos">
          <p className="text-3xl font-bold">{p.activos}</p>
        </Tarjeta>
        <Tarjeta titulo="Ingreso por mes">
          {Object.keys(p.ingreso_mensual).length === 0 ? (
            <p className="text-slate-500">Todavía nada.</p>
          ) : (
            Object.entries(p.ingreso_mensual).map(([m, v]) => (
              <p key={m} className="text-xl font-semibold tabular-nums">
                {v}
              </p>
            ))
          )}
        </Tarjeta>
      </div>

      {p.cobros_pendientes.length > 0 && (
        <Tarjeta titulo="Cobros de afuera por confirmar">
          <ul className="divide-y divide-slate-200">
            {p.cobros_pendientes.map((x) => (
              <li key={x.id} className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
                <span>
                  <strong>{x.negocio}</strong> · {x.monto_texto} por {x.metodo === "payoneer" ? "Payoneer" : "transferencia"} ·
                  vence {fecha(x.vence)} · ref. {x.referencia}
                  {x.metodo === "payoneer" && <span className="block text-slate-500">Pedido de pago a {x.email}</span>}
                </span>
                <button className={BOTON} disabled={ocupado} onClick={() => hacer(() => cobros.confirmarPago(x.id))}>
                  Llegó el pago
                </button>
              </li>
            ))}
          </ul>
        </Tarjeta>
      )}

      {p.pedidos_para_revisar.length > 0 && (
        <Tarjeta titulo="Pedidos de baja o arrepentimiento para revisar (responder en 24 horas)">
          <ul className="divide-y divide-slate-200">
            {p.pedidos_para_revisar.map((x) => (
              <li key={x.id} className="flex flex-wrap items-start justify-between gap-3 py-2 text-sm">
                <span>
                  <strong>{x.codigo}</strong> · {x.tipo} · {x.email}
                  {x.negocio ? ` · ${x.negocio}` : ""} · {fecha(x.creado)}
                  <span className="block whitespace-pre-line text-slate-600">{x.detalle}</span>
                </span>
                <button className={BOTON} disabled={ocupado} onClick={() => hacer(() => cobros.pedidoResuelto(x.id))}>
                  Listo
                </button>
              </li>
            ))}
          </ul>
        </Tarjeta>
      )}

      {p.facturas_para_revisar.length > 0 && (
        <Tarjeta titulo="Facturas para revisar">
          <div className="space-y-3">
            {p.facturas_para_revisar.map((f) =>
              f.tipo === "E" ? (
                <FacturaE key={f.id} f={f} alGuardar={cargar} />
              ) : (
                <p key={f.id} className="rounded-xl bg-red-50 px-4 py-2 text-sm text-red-700">
                  Factura C de {f.monto_texto} sin emitir: {f.error}. Se reintenta sola cada día.
                </p>
              ),
            )}
          </div>
        </Tarjeta>
      )}

      <Tarjeta titulo="Clientes">
        {p.clientes.length === 0 ? (
          <p className="text-slate-500">Todavía no hay clientes que hayan pagado.</p>
        ) : (
          <ul className="divide-y divide-slate-200">
            {p.clientes.map((cl) => (
              <li key={cl.id} className="py-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span>
                    <strong>{cl.negocio}</strong> · {cl.zona} · {cl.nombre} ·{" "}
                    <a className="text-marca underline" href={linkWhatsApp(`Hola ${cl.nombre}!`, cl.whatsapp)} target="_blank" rel="noreferrer">
                      WhatsApp
                    </a>
                    {cl.estado === "baja" && <span className="ml-2 rounded bg-slate-200 px-2 py-0.5">baja</span>}
                  </span>
                  {cl.local_id && (
                    <Link className="text-marca underline" href={`/admin/local/?id=${cl.local_id}`}>
                      Ver local
                    </Link>
                  )}
                </div>
                {cl.suscripciones.map((s) => (
                  <div key={s.id} className="mt-1 flex flex-wrap items-center justify-between gap-2 text-slate-600">
                    <span>
                      {s.plan} {s.periodo} · {s.monto_texto} · {s.estado}
                      {s.proximo_cobro && s.estado === "activa" ? ` · próximo cobro ${fecha(s.proximo_cobro)}` : ""}
                      {s.metodo === "demo" ? " · prueba" : ""}
                    </span>
                    {s.estado === "activa" || s.estado === "pausada" ? (
                      <button
                        className={BOTON}
                        disabled={ocupado}
                        onClick={() => {
                          if (confirm(`¿Dar de baja a ${cl.negocio}? No se le cobra más.`)) hacer(() => cobros.baja(s.id));
                        }}
                      >
                        Dar de baja
                      </button>
                    ) : null}
                  </div>
                ))}
              </li>
            ))}
          </ul>
        )}
      </Tarjeta>

      {p.facturas_recientes.length > 0 && (
        <Tarjeta titulo="Últimas facturas">
          <ul className="space-y-1 text-sm">
            {p.facturas_recientes.map((f) => (
              <li key={f.id}>
                <Link className="text-marca underline" href={`/factura/?id=${f.id}`}>
                  Factura {f.tipo} {String(f.punto_venta).padStart(5, "0")}-{String(f.numero ?? 0).padStart(8, "0")}
                </Link>{" "}
                · {f.monto_texto} · {fecha(f.fecha)}
                {f.estado === "simulada" && " · simulada"}
              </li>
            ))}
          </ul>
        </Tarjeta>
      )}
    </div>
  );
}
