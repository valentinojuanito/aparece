import type { Metadata } from "next";
import { destinoDeLosLinks } from "../_lib/compartir";

// Página para que el negocio comparta su link de reservas (/reservar/compartir/?n=ID): links con su via, QR, cartel e
// imagen para historia. Pública (no muestra nada que no esté ya en /reservar), pero sin indexar.
export const metadata: Metadata = {
  title: "Compartí tu link de reservas · Aparecé",
  description: "Tu link de reservas listo para Instagram, WhatsApp y el mostrador, con su código QR.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
  // Si la dirección que va en los QR es la definitiva: la mira api/scripts/chequeo_render.py --web.
  other: { "direccion-del-qr": destinoDeLosLinks("").deprueba ? "prueba" : "propia" },
};

export default function CompartirLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
