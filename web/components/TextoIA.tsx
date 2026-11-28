import type { ReactNode } from "react";

// Muestra la respuesta de un motor con el formato básico de markdown: negritas, cursivas, enlaces y títulos.
const PATRON = /(\*\*[^*]+\*\*|\[[^\]]+\]\([^)\s]+\)|\b_[^_\s][^_]*_\b|^_[^_\s][^_]*_$)/g;

function formato(linea: string): ReactNode[] {
  return linea.split(PATRON).map((parte, i) => {
    if (parte.startsWith("**") && parte.endsWith("**")) return <strong key={i}>{parte.slice(2, -2)}</strong>;
    const enlace = parte.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/);
    if (enlace) {
      return (
        <a key={i} href={enlace[2]} target="_blank" rel="noreferrer" className="text-marca underline">
          {enlace[1]}
        </a>
      );
    }
    if (parte.length > 2 && parte.startsWith("_") && parte.endsWith("_")) return <em key={i}>{parte.slice(1, -1)}</em>;
    return parte;
  });
}

export function TextoIA({ texto }: { texto: string }) {
  return (
    <div className="space-y-1 text-sm text-slate-700">
      {texto.split("\n").map((linea, i) => {
        if (!linea.trim()) return <div key={i} className="h-1.5" />;
        const titulo = linea.match(/^#{1,6}\s+(.*)$/);
        if (titulo) return <p key={i} className="font-semibold text-slate-900">{formato(titulo[1])}</p>;
        return <p key={i}>{formato(linea)}</p>;
      })}
    </div>
  );
}
