import type { Metadata } from "next";
import { Mudanza } from "./_lib/mudanza";

// Página pública de reservas de un negocio (/reservar/?n=ID). Mientras viva en el puente, sin indexar: cuando llegue a
// main lo decide Valentino. El título, la descripción, el link canónico y el JSON-LD de cada negocio se ponen en el
// navegador, con lo que manda la API (page.tsx); esto es lo que queda si no llegan.
export const metadata: Metadata = {
  title: "Reservá tu turno · Aparecé",
  description: "Elegí el servicio, el día y el horario, y reservá tu turno.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
  // Para scripts/chequeo_render.py: la web publicada es la que muestra la política de cancelación antes de reservar y de
  // pagar (y manda su versión con la reserva). api/tests/reservas/test_web_pantallas.py controla que siga siendo cierto.
  other: { "politica-antes-de-pagar": "si" },
};

export default function ReservarLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <>
      <Mudanza />
      {children}
    </>
  );
}
