import type { Metadata } from "next";

// Confirmar el lugar en la lista de espera (/reservar/espera/?e=ID#c=CODIGO) o salir (…#k=LLAVE): se llega desde los
// mails. Sin indexar y no-referrer: el link lleva el código o la llave.
export const metadata: Metadata = {
  title: "Lista de espera · Aparecé",
  description: "Confirmá tu lugar en la lista de espera de un negocio, o salí de ella.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function EsperaLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
