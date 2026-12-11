"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { BOTON_PRINCIPAL } from "@/components/cobros/ui";
import { ErrorApi } from "@/lib/api";
import { cobros, type FacturaPublica } from "@/lib/cobros";

// Factura C para ver e imprimir (o guardar en PDF desde el navegador), con el código QR de ARCA.
export default function Pagina() {
  return (
    <Suspense fallback={<p role="status" className="text-slate-500">Cargando la factura…</p>}>
      <Factura />
    </Suspense>
  );
}

const CONDICIONES: Record<string, string> = {
  consumidor_final: "Consumidor final",
  monotributo: "Responsable Monotributo",
  responsable_inscripto: "IVA Responsable Inscripto",
  exento: "IVA Exento",
};

function fechaAr(iso: string | null): string {
  if (!iso) return "";
  const [a, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}/${a}`;
}

function Factura() {
  const id = useSearchParams().get("id") ?? "";
  const [f, setF] = useState<FacturaPublica | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return setError("Falta el código de la factura en la dirección.");
    cobros
      .factura(id)
      .then(setF)
      .catch((e) =>
        setError(
          e instanceof ErrorApi && e.estado === 404
            ? "No encontramos esa factura. Revisá que el link esté completo o escribinos por WhatsApp."
            : "No se pudo cargar la factura. Revisá tu conexión y recargá la página.",
        ),
      );
  }, [id]);

  useEffect(() => {
    if (!f?.qr) return;
    import("qrcode").then((QR) => QR.toDataURL(f.qr!, { margin: 1, width: 180 })).then(setQr);
  }, [f]);

  if (error)
    return (
      <p role="alert" className="rounded-2xl border border-red-200 bg-red-50 px-4 py-3.5 text-[16px] text-red-900">
        {error}
      </p>
    );
  if (!f)
    return (
      <p role="status" className="text-slate-500">
        Cargando la factura…
      </p>
    );

  const numero = `${String(f.punto_venta).padStart(5, "0")}-${String(f.numero ?? 0).padStart(8, "0")}`;
  const simulada = f.estado === "simulada";

  return (
    <article aria-labelledby="factura-titulo" className="rounded-2xl border border-slate-300 bg-white p-4 text-[15px] sm:p-6 print:border-0 print:p-0">
      {simulada && (
        <p role="note" className="mb-4 rounded-xl bg-amber-50 px-4 py-2 font-semibold text-amber-800">
          Comprobante de prueba, simulado. No es una factura válida.
        </p>
      )}
      <header className="grid grid-cols-[1fr_auto] items-start gap-4 border-b border-slate-300 pb-4 sm:grid-cols-[1fr_auto_1fr] print:grid-cols-[1fr_auto_1fr]">
        <div className="min-w-0">
          <p className="text-lg font-bold">{f.emisor.nombre || "Emisor"}</p>
          <p>{f.emisor.domicilio}</p>
          <p>{f.emisor.condicion}</p>
        </div>
        <div className="rounded-lg border-2 border-slate-900 px-4 py-1 text-center" aria-label={`Comprobante tipo ${f.tipo}`}>
          <p className="text-3xl font-bold" aria-hidden>
            {f.tipo}
          </p>
          <p className="text-[11px]">Cód. {f.tipo === "C" ? "011" : "019"}</p>
        </div>
        <div className="col-span-2 sm:col-span-1 sm:text-right print:col-span-1 print:text-right">
          <h1 id="factura-titulo" className="text-lg font-bold">
            Factura {f.tipo}
          </h1>
          <p>N.º {numero}</p>
          <p>Fecha: {fechaAr(f.fecha)}</p>
          <p>CUIT: {f.emisor.cuit}</p>
          {f.emisor.inicio_actividades && <p>Inicio de actividades: {f.emisor.inicio_actividades}</p>}
        </div>
      </header>

      <section className="border-b border-slate-300 py-4">
        <p>
          <span className="text-slate-500">Cliente:</span> {f.receptor.nombre}
          {f.receptor.negocio && f.receptor.negocio !== f.receptor.nombre ? ` (${f.receptor.negocio})` : ""}
        </p>
        {f.receptor.documento && (
          <p>
            <span className="text-slate-500">Documento:</span> {f.receptor.documento}
          </p>
        )}
        <p>
          <span className="text-slate-500">Condición frente al IVA:</span>{" "}
          {CONDICIONES[f.receptor.condicion_iva] ?? f.receptor.condicion_iva}
        </p>
        <p>
          <span className="text-slate-500">Condición de venta:</span> Contado
        </p>
      </section>

      <section className="py-4">
        <div className="flex justify-between gap-4">
          <p className="min-w-0">
            {f.concepto}
            <span className="block text-sm text-slate-500">
              Período: del {fechaAr(f.desde)} al {fechaAr(f.hasta)}
            </span>
          </p>
          <p className="font-semibold tabular-nums">{f.monto_texto}</p>
        </div>
        <p className="mt-4 flex justify-between border-t border-slate-300 pt-3 text-lg font-bold">
          <span>Total</span>
          <span className="tabular-nums">{f.monto_texto}</span>
        </p>
      </section>

      <footer className="flex items-end justify-between gap-4 border-t border-slate-300 pt-4">
        <div>
          {f.cae && !simulada && (
            <>
              <p>CAE: {f.cae}</p>
              <p>Vencimiento del CAE: {fechaAr(f.cae_vto)}</p>
            </>
          )}
          {!simulada && <p className="mt-2 text-xs text-slate-500">Comprobante autorizado por ARCA.</p>}
        </div>
        {qr && !simulada && (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={qr} alt="Código QR de ARCA" width={120} height={120} />
        )}
      </footer>

      <button type="button" onClick={() => window.print()} className={`no-imprimir mt-6 w-full sm:w-auto ${BOTON_PRINCIPAL}`}>
        Imprimir o guardar en PDF
      </button>
    </article>
  );
}
