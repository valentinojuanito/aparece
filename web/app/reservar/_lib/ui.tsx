import Link from "next/link";
import { LogoAparece } from "@/components/Logo";
import { avisosParaPersonas } from "./api";
import "./diseno.css";
import { IconoAlerta, IconoInfo, IconoTelefono, IconoUbicacion } from "./iconos";

// Piezas de pantalla de /reservar, /turnos, /reservar/compartir y /reservar/agenda, con el sistema de diseño de
// diseno.css (colores, botones, píldoras y estados en un solo lugar; ver docs/reservas/diseno.md).

export const BOTON_PRINCIPAL = "r-boton";
export const BOTON_SECUNDARIO = "r-boton-sec";
export const BOTON_PELIGRO = "r-boton-peligro";
export const CAMPO = "r-campo";
export const ETIQUETA = "block text-[15px] font-semibold text-(--r-texto)";
export const AYUDA = "mt-1 block text-[14px] font-normal leading-snug text-(--r-texto-2)";

// Si la persona pidió menos movimiento, la página baja de golpe y no deslizándose.
export function bajarA(elemento: HTMLElement | null, bloque: ScrollLogicalPosition = "start") {
  if (!elemento) return;
  const quieto = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  elemento.scrollIntoView({ behavior: quieto ? "auto" : "smooth", block: bloque });
}

export function Marco({ children, barra }: { children: React.ReactNode; barra?: React.ReactNode }) {
  return (
    <div className={`reservas ${barra ? "pb-40" : "pb-8"}`}>
      <div className="mx-auto flex max-w-[640px] items-center justify-between gap-3 px-4 pt-4">
        <LogoAparece alto={24} />
        <span className="text-[14px] font-medium text-(--r-texto-2)">Reservas</span>
      </div>
      <main className="mx-auto mt-4 max-w-[640px] px-4">{children}</main>
      <Pie />
      {barra && <BarraFija>{barra}</BarraFija>}
    </div>
  );
}

function Pie() {
  return (
    <footer className="mx-auto mt-10 flex max-w-[640px] flex-wrap items-center gap-x-2 px-4 text-[14px] text-(--r-texto-2)">
      <span>Reservas con Aparecé</span>
      <span aria-hidden="true">·</span>
      <Link href="/reservar/privacidad/" className="r-enlace text-[14px]">
        Privacidad
      </Link>
    </footer>
  );
}

// El botón de la acción que sigue, fijo abajo: siempre a mano con el pulgar, diga lo que diga la página.
export function BarraFija({ children }: { children: React.ReactNode }) {
  return (
    <div className="fixed inset-x-0 bottom-0 z-30 border-t border-(--r-borde) bg-white/95 backdrop-blur-sm">
      <div className="mx-auto max-w-[640px] px-4 pt-3 pb-[max(12px,env(safe-area-inset-bottom))]">{children}</div>
    </div>
  );
}

// Lo simulado se dice: en un negocio de demostración, una píldora fija arriba que se ve siempre, aunque se baje.
export function Avisos({ demo, avisos }: { demo: boolean; avisos: string[] }) {
  // De los avisos de la API, solo los que son para la persona; si no queda ninguno, no hay recuadro.
  const paraLeer = avisosParaPersonas(avisos);
  // La API ya manda su aviso de demostración en «avisos»; si no viniera, lo pone la pantalla igual.
  const lineas = demo && !paraLeer.some((a) => /demostraci[oó]n/i.test(a))
    ? ["Negocio de demostración: los datos son inventados.", ...paraLeer]
    : paraLeer;
  if (!lineas.length) return null;
  if (demo) {
    return (
      <div
        role="note"
        className="sticky top-2 z-20 mb-4 flex items-start gap-2 rounded-2xl border border-[#f3d27a] bg-(--r-sena-fondo) px-4 py-2.5 text-[15px] leading-snug text-(--r-sena) shadow-[0_4px_14px_rgba(120,53,15,0.12)]"
      >
        <IconoInfo className="mt-0.5 size-5" />
        <div>
          {lineas.map((a, i) => (
            <p key={i} className={i ? "mt-1" : "font-semibold"}>
              {a}
            </p>
          ))}
        </div>
      </div>
    );
  }
  return (
    <div role="note" className="r-aviso mb-4 flex items-start gap-2 bg-(--r-marca-suave) text-(--r-texto)">
      <IconoInfo className="mt-0.5 size-5 text-(--r-marca)" />
      <div>
        {lineas.map((a, i) => (
          <p key={i} className={i ? "mt-1" : ""}>
            {a}
          </p>
        ))}
      </div>
    </div>
  );
}

export function Cabecera({
  negocio,
  rubro,
  arriba,
  lugar,
}: {
  negocio: { nombre: string; zona: string; direccion: string | null; telefono: string | null };
  rubro?: string;
  arriba?: string;
  // El barrio y la localidad de la ficha («Tolosa, La Plata»), si el negocio los cargó: van en lugar de la zona.
  lugar?: string;
}) {
  const donde = [negocio.direccion, lugar || negocio.zona].filter(Boolean).join(", ");
  const etiqueta = arriba ?? rubro;
  return (
    <header className="r-tarjeta mb-4 px-5 py-5">
      {etiqueta && <p className="r-estado r-estado-marca">{etiqueta}</p>}
      <h1 className="titular mt-2 text-[28px] leading-[1.1] font-bold sm:text-[34px]">{negocio.nombre}</h1>
      {donde && (
        <p className="mt-2 flex items-start gap-1.5 text-[15px] text-(--r-texto-2)">
          <IconoUbicacion className="mt-0.5 size-4" />
          {donde}
        </p>
      )}
      {negocio.telefono && (
        <a className="r-enlace text-[15px]" href={`tel:${negocio.telefono.replace(/[^\d+]/g, "")}`}>
          <IconoTelefono className="size-4" />
          {negocio.telefono}
        </a>
      )}
    </header>
  );
}

// Encabezado de un paso: «Paso 1 de 3», una barrita de avance y el título.
export function TituloDePaso({ id, paso, de, titulo }: { id: string; paso: number; de: number; titulo: string }) {
  return (
    <div className="mb-4">
      <p className="text-[14px] font-semibold text-(--r-marca)">
        Paso {paso} de {de}
      </p>
      <div className="mt-2 flex gap-1.5" aria-hidden="true">
        {Array.from({ length: de }, (_, i) => (
          <span key={i} className={`h-1.5 flex-1 rounded-full ${i < paso ? "bg-(--r-marca)" : "bg-(--r-borde)"}`} />
        ))}
      </div>
      <h2 id={id} className="titular mt-3 text-[22px] leading-tight font-bold">
        {titulo}
      </h2>
    </div>
  );
}

const TONOS = {
  marca: "bg-(--r-marca-suave) text-(--r-marca)",
  error: "bg-(--r-error-fondo) text-(--r-error)",
  neutro: "bg-(--r-neutro-fondo) text-(--r-neutro)",
} as const;

export function Mensaje({
  titulo,
  texto,
  tono = "marca",
  children,
}: {
  titulo?: string;
  texto: string;
  tono?: keyof typeof TONOS;
  children?: React.ReactNode;
}) {
  return (
    <Marco>
      <div className="r-tarjeta r-aparecer px-5 py-6">
        <span className={`inline-flex size-11 items-center justify-center rounded-full ${TONOS[tono]}`}>
          {tono === "error" ? <IconoAlerta className="size-6" /> : <IconoInfo className="size-6" />}
        </span>
        {titulo && <h1 className="titular mt-3 text-[24px] leading-tight font-bold">{titulo}</h1>}
        <p role="status" className={`text-[16px] leading-relaxed text-(--r-texto-2) ${titulo ? "mt-2" : "mt-3"}`}>
          {texto}
        </p>
        {children}
      </div>
    </Marco>
  );
}

// Una falla, en castellano y con lo que se puede hacer: si hay acción, un botón para probar de nuevo.
export function Falla({
  texto,
  accion,
}: {
  texto: string | null;
  accion?: { texto: string; alTocar: () => void };
}) {
  if (!texto) return null;
  return (
    <div role="alert" className="r-aviso mt-4 border border-[#f3c4c4] bg-(--r-error-fondo) text-(--r-error)">
      <p className="flex items-start gap-2">
        <IconoAlerta className="mt-0.5 size-5" />
        <span>{texto}</span>
      </p>
      {accion && (
        <button type="button" className="r-enlace mt-1 text-(--r-error)" onClick={accion.alTocar}>
          {accion.texto}
        </button>
      )}
    </div>
  );
}

// Si el servidor tarda más de 3 segundos (cuando estuvo un rato sin uso, arranca de cero), se avisa. Al abrir una
// pantalla se dice qué se está abriendo; al mandar algo, que no hay que cerrar.
export const TARDA = "Está tardando un poco más de lo normal: puede ser hasta un minuto. No cierres la página.";
const ABRIENDO = (que: string) => `Estamos abriendo ${que}, tarda unos segundos. La primera vez del día puede ser hasta un minuto.`;

export function AvisoLento({ lento, abriendo }: { lento: boolean; abriendo?: string }) {
  if (!lento) return null;
  return (
    <p className="r-aviso r-aparecer mt-4 flex items-start gap-2 bg-(--r-neutro-fondo) text-(--r-neutro)">
      <IconoInfo className="mt-0.5 size-5" />
      <span>{abriendo ? ABRIENDO(abriendo) : TARDA}</span>
    </p>
  );
}

export function Esqueleto({ className = "" }: { className?: string }) {
  return <span aria-hidden="true" className={`r-esqueleto block ${className}`} />;
}

// Mientras carga la página: la forma de lo que va a llegar, sin saltos, y el texto para lectores de pantalla.
export function Cargando({
  texto,
  lento = false,
  que = "la página",
  filas = 3,
  children,
}: {
  texto: string;
  lento?: boolean;
  // Qué se está abriendo, para el aviso de demora: «la agenda», «tu turno».
  que?: string;
  filas?: number;
  children?: React.ReactNode;
}) {
  return (
    <Marco>
      <p role="status" className="mb-3 text-[15px] text-(--r-texto-2)">
        {texto}
      </p>
      {/* Arriba de todo: es lo único que hay para leer mientras tanto. */}
      {lento && (
        <div role="status" className="mb-4 [&>*]:mt-0">
          <AvisoLento lento abriendo={que} />
        </div>
      )}
      <div className="r-tarjeta px-5 py-5">
        <Esqueleto className="h-6 w-24 rounded-full" />
        <Esqueleto className="mt-3 h-8 w-3/4" />
        <Esqueleto className="mt-3 h-5 w-1/2" />
      </div>
      <div className="mt-4 grid gap-3">
        {Array.from({ length: filas }, (_, i) => (
          <div key={i} className="r-tarjeta px-5 py-4">
            <Esqueleto className="h-5 w-2/3" />
            <Esqueleto className="mt-2 h-4 w-1/3" />
          </div>
        ))}
      </div>
      {children}
    </Marco>
  );
}
