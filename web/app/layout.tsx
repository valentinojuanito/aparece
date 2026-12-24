import type { Metadata, Viewport } from "next";
import { encodeSans } from "./fuente";
import "./globals.css";

// La portada (/) es pública y puede aparecer en buscadores. El panel (/admin) y los informes de clientes
// (/informe) no: cada uno lo dice en su propio layout.
export const metadata: Metadata = {
  metadataBase: new URL("https://aparece.com.ar"),
  title: "Aparecé · Diagnóstico de visibilidad en IA",
  description: "Medí si tu negocio aparece cuando le preguntan a la IA por tu rubro en tu zona.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#5b21b6" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="es-AR" className={encodeSans.variable}>
      <body className="min-h-screen font-sans antialiased">{children}</body>
    </html>
  );
}
