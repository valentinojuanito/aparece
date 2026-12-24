import { useState } from "react";
import { BOTON_PRINCIPAL, CAMPO, ETIQUETA, Falla, Marco } from "../../../reservar/_lib/ui";

// La entrada a las pantallas del panel de reservas: pide la clave. Quién la guarda y a dónde va, en panel.ts.
export function Entrada({ titulo, aviso, alEntrar }: { titulo: string; aviso: string | null; alEntrar: (clave: string) => void }) {
  const [valor, setValor] = useState("");
  return (
    <Marco>
      <form
        className="r-tarjeta px-5 py-6"
        onSubmit={(e) => {
          e.preventDefault();
          if (valor.trim()) alEntrar(valor.trim());
        }}
      >
        <p className="r-estado r-estado-marca">Equipo de Aparecé</p>
        <h1 className="titular mt-2 text-[26px] leading-tight font-bold">{titulo}</h1>
        <label className={`${ETIQUETA} mt-4`}>
          Clave del panel
          <input
            type="password"
            autoComplete="current-password"
            className={CAMPO}
            value={valor}
            onChange={(e) => setValor(e.target.value)}
          />
        </label>
        <p className="mt-1.5 text-[14px] text-(--r-texto-2)">Queda guardada solo en esta pestaña.</p>
        <button type="submit" className={`${BOTON_PRINCIPAL} mt-4`}>
          Entrar
        </button>
        <Falla texto={aviso} />
      </form>
    </Marco>
  );
}
