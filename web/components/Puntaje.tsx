import { NIVELES, type Nivel } from "@/lib/api";

const COLOR: Record<Nivel, string> = { rojo: "#dc2626", amarillo: "#d97706", verde: "#059669" };

// Anillo con el puntaje de 0 a 100, pintado según el nivel.
export function Anillo({ puntaje, nivel, tamano = 132 }: { puntaje: number; nivel: Nivel; tamano?: number }) {
  const radio = 52;
  const circ = 2 * Math.PI * radio;
  const lleno = Math.max(0, Math.min(100, puntaje)) / 100;
  return (
    <svg width={tamano} height={tamano} viewBox="0 0 120 120" role="img" aria-label={`Puntaje ${puntaje} de 100`}>
      <circle cx="60" cy="60" r={radio} fill="none" stroke="#e2e8f0" strokeWidth="10" />
      <circle
        cx="60"
        cy="60"
        r={radio}
        fill="none"
        stroke={COLOR[nivel]}
        strokeWidth="10"
        strokeLinecap="round"
        strokeDasharray={`${circ * lleno} ${circ}`}
        transform="rotate(-90 60 60)"
      />
      <text x="60" y="62" textAnchor="middle" fontSize="30" fontWeight="800" fill="#0f172a">
        {puntaje}
      </text>
      <text x="60" y="80" textAnchor="middle" fontSize="10" fill="#64748b">
        de 100
      </text>
    </svg>
  );
}

export function PildoraNivel({ nivel }: { nivel: Nivel }) {
  const n = NIVELES[nivel];
  return (
    <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-semibold ${n.fondo} ${n.borde} ${n.texto}`}>
      {n.etiqueta}
    </span>
  );
}
