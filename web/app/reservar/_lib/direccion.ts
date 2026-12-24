// La dirección pública de la web del puente: RESERVAS_WEB_URL, la misma variable (y el mismo valor) que en la API
// (api/app/reservas/direccion.py). La pone next.config.ts y queda fija al compilar. Es la que va adentro del QR: un QR
// impreso no se puede cambiar, así que tiene que ser la definitiva (el dominio propio), nunca la de prueba de Render.
const WEB_PUBLICA = (process.env.RESERVAS_WEB_URL ?? "").trim().replace(/\/+$/, "");

export type Destino = {
  base: string;
  // true si no es la dirección definitiva: falta la variable, no es https o es de onrender.com.
  deprueba: boolean;
};

export function destinoDeLosLinks(origenDeLaPagina: string): Destino {
  let url: URL | null = null;
  try {
    url = WEB_PUBLICA ? new URL(WEB_PUBLICA) : null;
  } catch {
    url = null;
  }
  // Como en la API (direccion.py): «https://nuestro-dominio@otro.com» se lee como nuestro y el host es lo que sigue a la
  // arroba. Una dirección pública no lleva usuario ni clave: se toma como si la variable no estuviera.
  if (url && (url.username || url.password)) url = null;
  if (!url) return { base: origenDeLaPagina.replace(/\/+$/, ""), deprueba: true };
  const deprueba = url.protocol !== "https:" || url.hostname === "onrender.com" || url.hostname.endsWith(".onrender.com");
  return { base: `${url.origin}${url.pathname.replace(/\/+$/, "")}`, deprueba };
}
