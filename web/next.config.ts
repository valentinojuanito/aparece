import type { NextConfig } from "next";

// Sitio estático (next build genera la carpeta out/): se publica gratis en Render Static Sites o en
// cualquier hosting de archivos. Todas las páginas leen los datos de la API desde el navegador.
const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
  // La dirección pública del puente de reservas: la misma variable que en la API, sin NEXT_PUBLIC_ (no es secreta). Queda
  // fija al compilar; la usa web/app/reservar/_lib/direccion.ts.
  env: { RESERVAS_WEB_URL: process.env.RESERVAS_WEB_URL ?? "" },
};

export default nextConfig;
