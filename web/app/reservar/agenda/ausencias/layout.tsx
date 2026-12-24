import type { Metadata } from "next";

// «No atiendo» (/reservar/agenda/ausencias/?n=ID): cuándo no atiende el negocio o un profesional, para el dueño. Sin
// indexar y sin referrer, igual que la agenda: el link lleva la llave después de «#» y no puede llegar a otro sitio.
export const metadata: Metadata = {
  title: "No atiendo · Aparecé",
  description: "Los días y las horas en que el negocio no atiende.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function AusenciasLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
