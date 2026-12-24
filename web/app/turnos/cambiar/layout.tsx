import type { Metadata } from "next";

// El link que el negocio le manda a una persona cuando no va a poder atenderla (/turnos/cambiar/?n=NEGOCIO&r=RESERVA#t=LLAVE):
// para pasar ese turno a otro horario o cancelarlo. Sin indexar y sin referrer, como las demás páginas privadas: el link
// lleva la llave después de «#» y no puede llegar a otro sitio.
export const metadata: Metadata = {
  title: "Cambiar tu turno · Aparecé",
  description: "Pasá tu turno a otro horario o cancelalo.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function CambiarLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return children;
}
