import { LOGOS, type DatosLogo } from "@/components/logos-datos";

// Logos de Oblicua Labs y sus productos, dibujados con los mismos trazos que los SVG de brand/.
export function SvgLogo({
  datos,
  alto,
  soloMarca = false,
  className,
}: {
  datos: DatosLogo;
  alto: number;
  soloMarca?: boolean;
  className?: string;
}) {
  const ancho = soloMarca ? 64 : datos.ancho;
  const trazos = soloMarca ? datos.marca : [...datos.marca, ...datos.palabra];
  return (
    <svg
      viewBox={`0 0 ${ancho} ${datos.alto}`}
      height={alto}
      width={Math.round((alto * ancho) / datos.alto)}
      role="img"
      aria-label={datos.nombre}
      className={className}
    >
      {trazos.map((t, i) => (
        <path key={i} d={t.d} fill={t.fill} />
      ))}
    </svg>
  );
}

export function LogoOblicua({ alto = 16, blanco = false }: { alto?: number; blanco?: boolean }) {
  return <SvgLogo datos={blanco ? LOGOS.oblicua_labs_blanco : LOGOS.oblicua_labs} alto={alto} />;
}

export function LogoAparece({ alto = 28, blanco = false, soloMarca = false }: { alto?: number; blanco?: boolean; soloMarca?: boolean }) {
  return <SvgLogo datos={blanco ? LOGOS.aparece_blanco : LOGOS.aparece} alto={alto} soloMarca={soloMarca} />;
}
