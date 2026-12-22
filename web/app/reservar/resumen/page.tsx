"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { apiReservas, conDemora, ErrorApi, FORMA_ID } from "../_lib/api";
import { AvisoLento, BOTON_PRINCIPAL, BOTON_SECUNDARIO, Cargando, Falla, Mensaje } from "../_lib/ui";

// Dejar de recibir el resumen semanal: se llega desde el mail del dueño (/reservar/resumen/?n=ID#k=LLAVE). La llave va
// después de «#», que no viaja en la dirección, y solo sirve para esto. No alcanza con abrir la página: hay que tocar el
// botón, porque los antivirus de correo abren los links solos.
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Cargando…" />}>
      <Resumen />
    </Suspense>
  );
}

function llaveDelLink(): string {
  const m = /^#k=([A-Za-z0-9_-]{32})$/.exec(window.location.hash);
  return m ? m[1] : "";
}

function Resumen() {
  const negocio = useSearchParams().get("n") ?? "";
  const [llave, setLlave] = useState<string | null>(null);
  const [recibe, setRecibe] = useState(true);
  const [tocado, setTocado] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [lento, setLento] = useState(false);
  const [falla, setFalla] = useState<string | null>(null);

  useEffect(() => setLlave(llaveDelLink()), []);

  async function cambiar(recibir: boolean) {
    setEnviando(true);
    setFalla(null);
    try {
      const r = await conDemora(apiReservas.resumenPorMail(negocio, llave ?? "", recibir), setLento);
      setRecibe(r.recibir);
      setTocado(true);
    } catch (e) {
      setFalla(e instanceof ErrorApi ? e.message : "No sabemos si quedó guardado: tocá el botón de nuevo.");
    } finally {
      setEnviando(false);
    }
  }

  if (llave === null) return <Cargando texto="Cargando…" />;
  if (!llave || !FORMA_ID.test(negocio)) {
    return (
      <Mensaje titulo="A este link le falta una parte" texto="Abrilo de nuevo desde el mail del resumen." />
    );
  }
  const titulo = !recibe
    ? "Listo: no te llega más"
    : tocado
      ? "Listo: te vuelve a llegar los lunes"
      : "¿No querés recibir más el resumen semanal?";
  const texto = recibe && !tocado
    ? "Es el mail de los lunes con los números de tu semana. Los avisos de cada turno te siguen llegando."
    : "Los avisos de cada turno te llegan igual que siempre.";
  return (
    <Mensaje titulo={titulo} texto={texto}>
      <Falla texto={falla} />
      <AvisoLento lento={lento} />
      <button
        type="button"
        className={`${recibe ? BOTON_PRINCIPAL : BOTON_SECUNDARIO} mt-4`}
        disabled={enviando}
        onClick={() => void cambiar(!recibe)}
      >
        {recibe ? "No recibirlo más" : "Volver a recibirlo"}
      </button>
    </Mensaje>
  );
}
