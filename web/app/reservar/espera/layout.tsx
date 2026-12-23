import type { Metadata } from "next";

// Salir de la lista de espera (/reservar/espera/?e=ID#k=LLAVE): se llega desde el link que se da al anotarse y desde
// cada aviso. Sin indexar y no-referrer: el link lleva la llave.
export const metadata: Metadata = {
  title: "Lista de espera · Aparecé",
  description: "Salí de la lista de espera de un negocio.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function EsperaLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
