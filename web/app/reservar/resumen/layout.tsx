import type { Metadata } from "next";

// Dejar de recibir el resumen semanal (/reservar/resumen/?n=ID#k=LLAVE): se llega desde el mail. Sin indexar y
// no-referrer: el link lleva la llave.
export const metadata: Metadata = {
  title: "Resumen semanal · Aparecé",
  description: "Dejá de recibir el resumen semanal o volvé a recibirlo.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function ResumenLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
