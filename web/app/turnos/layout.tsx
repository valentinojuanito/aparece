import type { Metadata } from "next";
import { Mudanza } from "../reservar/_lib/mudanza";

// Pantalla de un turno (/turnos/?r=ID o /turnos/#r=ID&c=CODIGO): ver, esperar el pago y cancelar. Nunca se indexa, y
// sin Referer: el link puede llevar el código para ver y cancelar.
export const metadata: Metadata = {
  title: "Tu turno · Aparecé",
  description: "El estado de tu turno.",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default function TurnosLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <>
      <Mudanza />
      {children}
    </>
  );
}
