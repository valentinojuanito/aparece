import { fechaCorta, type Medicion } from "@/lib/api";

// Gráfico simple de la evolución del puntaje (0 a 100), con las franjas de los tres niveles de fondo.
// En pantallas angostas se dibuja con un ancho menor para que los textos no queden diminutos.
export function GraficoEvolucion({ mediciones, alto = 200 }: { mediciones: Medicion[]; alto?: number }) {
  return (
    <>
      <div className="hidden sm:block">
        <Lienzo mediciones={mediciones} ancho={640} alto={alto} />
      </div>
      <div className="sm:hidden">
        <Lienzo mediciones={mediciones} ancho={340} alto={Math.round(alto * 0.8)} />
      </div>
    </>
  );
}

function Lienzo({ mediciones, ancho, alto }: { mediciones: Medicion[]; ancho: number; alto: number }) {
  const puntos = mediciones.filter((m) => m.puntaje !== null);
  const margen = { izq: 30, der: 26, arr: 18, aba: 26 };
  const w = ancho - margen.izq - margen.der;
  const h = alto - margen.arr - margen.aba;
  const x = (i: number) => margen.izq + (puntos.length === 1 ? w / 2 : (i / (puntos.length - 1)) * w);
  const y = (v: number) => margen.arr + h - (v / 100) * h;
  const franjas = [
    { desde: 0, hasta: 30, color: "#fef2f2" },
    { desde: 30, hasta: 60, color: "#fffbeb" },
    { desde: 60, hasta: 100, color: "#ecfdf5" },
  ];
  // Con muchas mediciones, se muestran solo algunas fechas para que no se pisen.
  const cadaCuanto = Math.max(1, Math.ceil(puntos.length / Math.floor(w / 56)));
  return (
    <svg viewBox={`0 0 ${ancho} ${alto}`} className="w-full" role="img" aria-label="Evolución del puntaje">
      {franjas.map((f) => (
        <rect key={f.desde} x={margen.izq} y={y(f.hasta)} width={w} height={y(f.desde) - y(f.hasta)} fill={f.color} />
      ))}
      {[0, 30, 60, 100].map((v) => (
        <g key={v}>
          <line x1={margen.izq} x2={margen.izq + w} y1={y(v)} y2={y(v)} stroke="#e2e8f0" />
          <text x={margen.izq - 6} y={y(v) + 4} textAnchor="end" fontSize="11" fill="#64748b">
            {v}
          </text>
        </g>
      ))}
      {puntos.length > 1 && (
        <polyline
          points={puntos.map((p, i) => `${x(i)},${y(p.puntaje ?? 0)}`).join(" ")}
          fill="none"
          stroke="#5b21b6"
          strokeWidth="2.5"
          strokeLinejoin="round"
        />
      )}
      {puntos.map((p, i) => (
        <g key={p.id}>
          <circle cx={x(i)} cy={y(p.puntaje ?? 0)} r="5" fill="#5b21b6" />
          <text x={x(i)} y={y(p.puntaje ?? 0) - 10} textAnchor="middle" fontSize="12" fontWeight="700" fill="#0f172a">
            {p.puntaje}
          </text>
          {(i % cadaCuanto === 0 || i === puntos.length - 1) && (
            <text x={x(i)} y={alto - 8} textAnchor="middle" fontSize="11" fill="#64748b">
              {fechaCorta(p.fecha)}
            </text>
          )}
        </g>
      ))}
    </svg>
  );
}

export function textoEvolucion(mediciones: Medicion[]): string {
  const puntos = mediciones.filter((m) => m.puntaje !== null);
  if (puntos.length < 2) return "Es la primera medición: el mes que viene se compara contra esta.";
  const primero = puntos[0].puntaje ?? 0;
  const ultimo = puntos[puntos.length - 1].puntaje ?? 0;
  const dif = ultimo - primero;
  if (dif > 0) return `El puntaje subió ${dif} puntos desde la primera medición.`;
  if (dif < 0) return `El puntaje bajó ${-dif} puntos desde la primera medición.`;
  return "El puntaje está igual que en la primera medición.";
}
