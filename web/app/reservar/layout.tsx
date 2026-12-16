import type { Metadata } from "next";

// Página pública de reservas de un negocio (/reservar/?n=ID). Mientras viva en el puente, sin indexar: cuando llegue a
// main lo decide Valentino. El JSON-LD del negocio se agrega en el navegador, con los datos que cargó.
export const metadata: Metadata = {
  title: "Reservá tu turno · Aparecé",
  description: "Elegí el servicio, el día y el horario, y reservá tu turno.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function ReservarLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
