"use client";

import { useEffect, useState } from "react";
import { linkParaLeer } from "./compartir";
import { IconoCheck, IconoCopiar } from "./iconos";
import { BOTON_PRINCIPAL } from "./ui";

// Lo que se copia y se pega: lo usan /reservar/compartir y la pantalla «Listo» del alta (/admin/reservas/alta).

// La dirección de la web todavía no es la definitiva: que nadie imprima el QR ni publique los links.
export function AvisoDePrueba({ base }: { base: string }) {
  return (
    <div role="alert" className="mb-5 rounded-2xl border-4 border-(--r-error) bg-(--r-error-fondo) px-5 py-5 text-(--r-error)">
      <p className="titular text-[24px] leading-tight font-bold">
        Este QR apunta a una dirección de prueba. No lo imprimas para un negocio real.
      </p>
      <p className="mt-2 text-[16px] leading-snug">
        Apunta a {linkParaLeer(base)}, que puede no abrir en el celular de tus clientes. Pedile a Aparecé el link
        definitivo antes de imprimir o publicar. El cartel y la imagen para historia también lo dicen.
      </p>
    </div>
  );
}

export function Bloque({
  titulo,
  ayuda,
  destacado = false,
  children,
}: {
  titulo: string;
  ayuda: string;
  destacado?: boolean;
  children: React.ReactNode;
}) {
  return (
    <section className={`r-tarjeta mt-4 px-5 py-5 ${destacado ? "border-(--r-marca) border-2" : ""}`}>
      <h2 className="text-[19px] font-bold">{titulo}</h2>
      <p className="mt-1 text-[14px] text-(--r-texto-2)">{ayuda}</p>
      <div className="mt-4">{children}</div>
    </section>
  );
}

export function Texto({ children }: { children: string }) {
  return (
    <p className="mb-3 rounded-xl border border-(--r-borde) bg-(--r-fondo) px-4 py-3 text-[15px] leading-snug break-all select-all">
      {children}
    </p>
  );
}

export function Copiar({ texto, que }: { texto: string; que: string }) {
  const [estado, setEstado] = useState<"" | "ok" | "falla">("");
  useEffect(() => {
    if (!estado) return;
    const t = setTimeout(() => setEstado(""), 2500);
    return () => clearTimeout(t);
  }, [estado]);
  return (
    <div className="flex flex-col">
      <button
        type="button"
        className={BOTON_PRINCIPAL}
        aria-label={`Copiar ${que}`}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(texto);
            setEstado("ok");
          } catch {
            setEstado("falla");
          }
        }}
      >
        {estado === "ok" ? <IconoCheck className="size-5" /> : <IconoCopiar className="size-5" />}
        {estado === "ok" ? "¡Copiado!" : "Copiar"}
      </button>
      {estado === "falla" && (
        <p role="status" className="mt-2 text-[14px] text-(--r-texto-2)">
          No se pudo copiar: mantené apretado el texto de arriba para copiarlo.
        </p>
      )}
    </div>
  );
}
