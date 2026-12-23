import { useEffect, useState } from "react";

// Los primeros pasos del dueño, con casillas. Lo marcado queda solo en este navegador (localStorage): son los nombres de
// los pasos de abajo, por negocio. Acá no llega la clave del panel ni el link privado, y no se manda nada a la API.

const PASOS = [
  { id: "mercadopago", texto: "Conectar tu Mercado Pago", ayuda: "Para cobrar la seña: el link está más abajo." },
  { id: "instagram", texto: "Pegar tu link en Instagram", ayuda: "En «Editar perfil», en los enlaces de la bio." },
  { id: "google", texto: "Pegar tu link en Google", ayuda: "En tu Perfil de Negocio, con el link «Para Google»." },
  { id: "whatsapp", texto: "Pegar tu link en WhatsApp", ayuda: "En el mensaje de bienvenida o en tu estado." },
  { id: "qr", texto: "Imprimir el QR", ayuda: "Para el mostrador o la vidriera." },
] as const;
type Paso = (typeof PASOS)[number]["id"];

const donde = (negocioId: string) => `aparece-primeros-pasos-${negocioId}`;

function leer(negocioId: string): Paso[] {
  try {
    const guardado: unknown = JSON.parse(window.localStorage.getItem(donde(negocioId)) ?? "[]");
    return Array.isArray(guardado) ? PASOS.map((p) => p.id).filter((id) => guardado.includes(id)) : [];
  } catch {
    return [];
  }
}

export function PrimerosPasos({ negocioId, mpConectado }: { negocioId: string; mpConectado: boolean }) {
  const [hechos, setHechos] = useState<Paso[]>([]);
  useEffect(() => setHechos(leer(negocioId)), [negocioId]);

  function marcar(id: Paso) {
    const nuevos = hechos.includes(id) ? hechos.filter((h) => h !== id) : [...hechos, id];
    setHechos(nuevos);
    try {
      window.localStorage.setItem(donde(negocioId), JSON.stringify(nuevos));
    } catch {
      // sin lugar o bloqueado: queda marcado mientras dure la página
    }
  }

  // Mercado Pago lo sabe la API: conectado, el paso está hecho aunque nadie lo haya marcado.
  const listo = (id: Paso) => hechos.includes(id) || (id === "mercadopago" && mpConectado);
  const cuantos = PASOS.filter((p) => listo(p.id)).length;
  return (
    <section aria-labelledby="primeros-pasos" className="r-tarjeta mt-4 px-5 py-5">
      <h2 id="primeros-pasos" className="text-[19px] font-bold">
        Tus primeros pasos
      </h2>
      <p className="mt-1 text-[14px] text-(--r-texto-2)" aria-live="polite">
        {cuantos === PASOS.length ? "¡Listo! Ya hiciste los 5." : `${cuantos} de ${PASOS.length} hechos.`} Se guarda solo en
        este navegador.
      </p>
      <ul className="mt-2">
        {PASOS.map((p) => (
          <li key={p.id} className="border-t border-(--r-borde) first:border-t-0">
            <label className="flex min-h-12 cursor-pointer items-start gap-3 py-2.5">
              <input
                type="checkbox"
                className="mt-0.5 size-6 shrink-0 accent-(--r-marca)"
                checked={listo(p.id)}
                disabled={p.id === "mercadopago" && mpConectado}
                onChange={() => marcar(p.id)}
              />
              <span>
                <span className={`block text-[16px] font-semibold ${listo(p.id) ? "text-(--r-texto-2) line-through" : ""}`}>
                  {p.texto}
                </span>
                <span className="block text-[14px] leading-snug text-(--r-texto-2)">{p.ayuda}</span>
              </span>
            </label>
          </li>
        ))}
      </ul>
    </section>
  );
}
