"use client";

// Botón «Pedí tu diagnóstico» de la portada y del 404. El HTML estático trae el mensaje de siempre; si la página
// se abrió con ?r=tiktok (u otra red de ORIGENES), al cargar cambia el mensaje a «vengo de TikTok…».
import { useEffect, useState } from "react";
import { linkWhatsApp } from "@/lib/api";
import { mensajeDiagnostico, ORIGENES, WHATSAPP_PORTADA } from "@/lib/portada";

export function LinkDiagnostico({ className, children }: { className?: string; children: React.ReactNode }) {
  const [href, setHref] = useState(() => linkWhatsApp(mensajeDiagnostico(), WHATSAPP_PORTADA));

  useEffect(() => {
    const r = new URLSearchParams(window.location.search).get("r")?.trim().toLowerCase();
    const red = r ? ORIGENES[r] : undefined;
    if (red) setHref(linkWhatsApp(mensajeDiagnostico(red), WHATSAPP_PORTADA));
  }, []);

  return (
    <a href={href} target="_blank" rel="noreferrer" className={className}>
      {children}
    </a>
  );
}
