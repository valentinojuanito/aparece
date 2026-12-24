"use client";

// Un botón que abre el WhatsApp de Aparecé con el mensaje ya escrito. El HTML estático trae el mensaje tal cual; si la
// página se abrió con ?r=tiktok (u otra red de ORIGENES), al cargar le suma «vengo de TikTok…».
import { useEffect, useState } from "react";
import { linkWhatsApp } from "@/lib/api";
import { mensajeConOrigen, ORIGENES, WHATSAPP_PORTADA } from "@/lib/portada";

export function LinkWhatsApp({
  mensaje,
  className,
  children,
}: {
  mensaje: string;
  className?: string;
  children: React.ReactNode;
}) {
  const [red, setRed] = useState<string>();

  useEffect(() => {
    const r = new URLSearchParams(window.location.search).get("r")?.trim().toLowerCase();
    if (r && ORIGENES[r]) setRed(ORIGENES[r]);
  }, []);

  return (
    <a
      href={linkWhatsApp(mensajeConOrigen(mensaje, red), WHATSAPP_PORTADA)}
      target="_blank"
      rel="noreferrer"
      className={className}
    >
      {children}
    </a>
  );
}
