import type { Metadata } from "next";

// «Mis horarios» (/reservar/agenda/horarios/?n=ID): la turnera del negocio, para el dueño. Sin indexar y sin referrer,
// igual que la agenda: el link lleva la llave después de «#» y no puede llegar a otro sitio.
export const metadata: Metadata = {
  title: "Mis horarios · Aparecé",
  description: "Los días y los horarios en que atiende el negocio.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function HorariosLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
