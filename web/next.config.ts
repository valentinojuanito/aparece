import type { NextConfig } from "next";

// Sitio estático (next build genera la carpeta out/): se publica gratis en Render Static Sites o en
// cualquier hosting de archivos. Todas las páginas leen los datos de la API desde el navegador.
const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
};

export default nextConfig;
