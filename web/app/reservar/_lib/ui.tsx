import { LogoAparece } from "@/components/Logo";
import { avisosParaPersonas } from "./api";

// Piezas de pantalla de /reservar y /turnos/, con el estilo de la portada y del informe (copiadas acá: el módulo no
// toca las de Aparecé).

export const BOTON_PRINCIPAL =
  "inline-flex min-h-12 w-full items-center justify-center rounded-full bg-marca px-6 py-3.5 text-center text-[16px] font-semibold text-white shadow-[0_6px_18px_rgba(91,33,182,0.22)] hover:opacity-90 disabled:opacity-60 sm:w-auto";

export const BOTON_SECUNDARIO =
  "inline-flex min-h-11 w-full items-center justify-center rounded-full border border-marca/30 bg-white px-5 py-3 text-center text-[15px] font-semibold text-marca hover:bg-marca-claro disabled:opacity-60 sm:w-auto";

export const CAMPO =
  "mt-1 block w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-[16px] text-slate-900 placeholder:text-slate-400 focus:border-marca focus:outline-none";

export function Marco({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-papel pb-10">
      <div className="mx-auto flex max-w-[800px] items-center justify-between gap-3 px-4 pt-5">
        <LogoAparece alto={26} />
        <span className="text-sm font-medium text-slate-500">Reservas</span>
      </div>
      <main className="mx-auto mt-4 max-w-[800px] bg-white px-5 py-7 sm:rounded-3xl sm:px-10 sm:py-10 sm:shadow-[0_1px_2px_rgba(15,23,42,0.05),0_12px_32px_rgba(91,33,182,0.07)]">
        {children}
      </main>
    </div>
  );
}

// Lo simulado se dice: el negocio de demostración lo aclara en cada pantalla, con los avisos de la API.
export function Avisos({ demo, avisos }: { demo: boolean; avisos: string[] }) {
  // De los avisos de la API, solo los que son para la persona; si no queda ninguno, no hay recuadro.
  const paraLeer = avisosParaPersonas(avisos);
  // La API ya manda su aviso de demostración en «avisos»; si no viniera, lo pone la pantalla igual.
  const lineas = demo && !paraLeer.some((a) => /demostraci[oó]n/i.test(a))
    ? ["Negocio de demostración: los datos son inventados.", ...paraLeer]
    : paraLeer;
  if (!lineas.length) return null;
  return (
    // En un demo el aviso queda fijo arriba al bajar: en un video o una captura se ve siempre que es de prueba.
    <div
      role="note"
      className={`mb-6 rounded-2xl text-[15px] leading-snug ${
        demo
          ? "sticky top-2 z-20 border border-amber-200 bg-amber-50 px-4 py-3 text-amber-900 shadow-[0_4px_14px_rgba(120,53,15,0.10)] sm:px-5 sm:py-4"
          : "bg-marca-claro px-5 py-4 text-slate-800"
      }`}
    >
      {lineas.map((a, i) => (
        <p key={i} className={`${i ? "mt-1" : ""} ${demo && !i ? "font-semibold" : ""}`}>
          {a}
        </p>
      ))}
    </div>
  );
}

export function Cabecera({
  negocio,
  rubro,
}: {
  negocio: { nombre: string; zona: string; direccion: string | null; telefono: string | null };
  rubro?: string;
}) {
  const donde = [negocio.direccion, negocio.zona].filter(Boolean).join(", ");
  return (
    <header className="mb-6">
      {rubro && <p className="text-sm font-semibold text-marca">{rubro}</p>}
      <h1 className="titular mt-1 text-[28px] font-bold leading-[1.1] sm:text-[36px]">{negocio.nombre}</h1>
      <p className="mt-2 text-[15px] text-slate-600">
        {donde}
        {negocio.telefono && (
          <>
            {donde ? " · " : ""}
            <a className="font-medium text-marca underline-offset-2 hover:underline" href={`tel:${negocio.telefono.replace(/[^\d+]/g, "")}`}>
              {negocio.telefono}
            </a>
          </>
        )}
      </p>
    </header>
  );
}

export function Mensaje({ titulo, texto, children }: { titulo?: string; texto: string; children?: React.ReactNode }) {
  return (
    <Marco>
      {titulo && <h1 className="titular text-2xl font-bold">{titulo}</h1>}
      <p role="status" className={`text-[16px] leading-relaxed text-slate-700 ${titulo ? "mt-3" : ""}`}>
        {texto}
      </p>
      {children}
    </Marco>
  );
}

export function Falla({ texto }: { texto: string | null }) {
  if (!texto) return null;
  return (
    <p role="alert" className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-[15px] text-red-800">
      {texto}
    </p>
  );
}
