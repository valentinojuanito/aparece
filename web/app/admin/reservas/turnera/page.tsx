"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { conDemora, conMayuscula, diaLargo } from "../../../reservar/_lib/api";
import { IconoAlerta, IconoVolver } from "../../../reservar/_lib/iconos";
import { AvisoLento, Cargando, Falla, Marco } from "../../../reservar/_lib/ui";
import { Entrada } from "../_lib/entrada";
import { claveGuardada, FallaDelPanel, guardarClave, pedir, type EstadoDeLaTurnera } from "../_lib/panel";

// «Cambios de los negocios»: /admin/reservas/turnera/. Qué turnera cambió, quién y cuándo, con lo raro arriba (así lo
// manda la API: api/app/reservas/turnera.py, cambios_del_panel), y los negocios que esperan que se apruebe la suya.
// Todo pide la clave del panel, que va solo en X-Clave y queda solo en sessionStorage (../_lib/panel.ts).

type ParaRevisar = { negocio_id: string; negocio: string; estado: EstadoDeLaTurnera };
type Cambio = {
  id: string;
  cuando: string;
  quien: string;
  tipo: string;
  resumen: string;
  raros: string[];
  deshecho: boolean;
  negocio_id: string;
  negocio: string;
  se_puede_deshacer: boolean;
};
type Cambios = { para_revisar: ParaRevisar[]; cambios: Cambio[] };

const PEDIDO = "No pudimos completar el pedido. Probá de nuevo.";
// «21 de diciembre, 10:32», de la hora de Argentina que manda la API.
const cuandoFue = (iso: string) => `${diaLargo(iso)}, ${iso.slice(11, 16)}`;
const horariosDe = (negocioId: string) => `/reservar/agenda/horarios/?n=${encodeURIComponent(negocioId)}`;

export default function Pagina() {
  const [clave, setClave] = useState<string | null>(null);
  const [avisoDeClave, setAvisoDeClave] = useState<string | null>(null);
  useEffect(() => setClave(claveGuardada()), []);

  const alFallar = useCallback((e: unknown): string => {
    const f = e as FallaDelPanel;
    if (f.estado === 401 || f.frenada) {
      guardarClave("");
      setClave("");
      setAvisoDeClave(f.frenada ? f.message : "La clave no es correcta.");
    }
    return f instanceof FallaDelPanel ? f.message : PEDIDO;
  }, []);

  if (clave === null) return <Cargando texto="Cargando…" />;
  if (!clave)
    return (
      <Entrada
        titulo="Cambios de los negocios"
        aviso={avisoDeClave}
        alEntrar={(c) => {
          guardarClave(c);
          setAvisoDeClave(null);
          setClave(c);
        }}
      />
    );
  return <CambiosDeLosNegocios clave={clave} alFallar={alFallar} />;
}

function CambiosDeLosNegocios({ clave, alFallar }: { clave: string; alFallar: (e: unknown) => string }) {
  const [datos, setDatos] = useState<Cambios | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [lento, setLento] = useState(false);
  const [ocupado, setOcupado] = useState(false);

  const cargar = useCallback(async () => {
    setFalla(null);
    try {
      const r = await conDemora(pedir<Cambios>(clave, "/turnera/cambios"), setLento);
      setDatos({ para_revisar: r?.para_revisar ?? [], cambios: r?.cambios ?? [] });
    } catch (e) {
      setFalla(alFallar(e));
    }
  }, [clave, alFallar]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  async function hacer(listo: string, pedido: () => Promise<unknown>) {
    setOcupado(true);
    setFalla(null);
    setAviso(null);
    try {
      await pedido();
      setAviso(listo);
      await cargar();
    } catch (e) {
      setFalla(alFallar(e));
    } finally {
      setOcupado(false);
      window.scrollTo(0, 0);
    }
  }

  function aprobar(n: ParaRevisar) {
    const pregunta =
      n.estado === "borrador"
        ? `El dueño de ${n.negocio} todavía no confirmó su turnera. ¿Aprobarla igual? El negocio empieza a ofrecer turnos.`
        : `¿Aprobar la turnera de ${n.negocio}? El negocio empieza a ofrecer turnos.`;
    if (!window.confirm(pregunta)) return;
    void hacer(`Listo: la turnera de ${n.negocio} quedó aprobada. Ya se ofrecen sus horarios.`, () =>
      pedir(clave, `/negocios/${encodeURIComponent(n.negocio_id)}/turnera/aprobacion`, "POST"),
    );
  }

  function deshacer(c: Cambio) {
    if (!window.confirm(`¿Deshacer este cambio de ${c.negocio}? ${c.resumen} Los turnos ya dados no se tocan.`)) return;
    // Por /admin: la clave del panel no viaja a ninguna otra ruta. Queda anotado como de Aparecé.
    void hacer(`Listo: se deshizo el cambio de ${c.negocio}.`, () =>
      pedir(clave, `/negocios/${encodeURIComponent(c.negocio_id)}/turnera/deshacer`, "POST"),
    );
  }

  return (
    <Marco>
      <header className="r-tarjeta mb-4 px-5 pt-5 pb-2">
        <p className="r-estado r-estado-marca">Equipo de Aparecé</p>
        <h1 className="titular mt-2 text-[26px] leading-tight font-bold">Cambios de los negocios</h1>
        <p className="mt-2 text-[15px] leading-snug text-(--r-texto-2)">
          Las turneras que esperan aprobación y lo que cambió cada negocio en los últimos 30 días. Lo raro va arriba.
        </p>
        <Link className="r-enlace" href="/admin/reservas/alta/">
          <IconoVolver className="size-4" />
          Volver a los negocios
        </Link>
      </header>
      <Falla texto={falla} accion={{ texto: "Probar de nuevo", alTocar: () => void cargar() }} />
      <AvisoLento lento={lento} />
      {aviso && (
        <p role="status" className="r-aviso r-aparecer mt-4 bg-(--r-ok-fondo) text-(--r-ok)">
          {aviso}
        </p>
      )}
      {datos === null && !falla && (
        <p role="status" className="text-[15px] text-(--r-texto-2)">
          Cargando los cambios…
        </p>
      )}
      {datos && (
        <>
          <section className="mt-6" aria-labelledby="para-aprobar">
            <h2 id="para-aprobar" className="text-[19px] font-bold">
              Para aprobar
            </h2>
            {datos.para_revisar.length === 0 ? (
              <p className="mt-2 text-[15px] text-(--r-texto-2)">No hay ninguna turnera esperando.</p>
            ) : (
              <ul className="mt-3 grid gap-3">
                {datos.para_revisar.map((n) => (
                  <li key={n.negocio_id} className="r-tarjeta px-5 pt-4 pb-1.5">
                    <h3 className="text-[18px] leading-snug font-bold break-words">{n.negocio}</h3>
                    <p className={`r-estado mt-1.5 ${n.estado === "para_revisar" ? "r-estado-marca" : "r-estado-sena"}`}>
                      {n.estado === "para_revisar" ? "Lista para revisar" : "De ejemplo: el dueño todavía no la confirmó"}
                    </p>
                    <div className="mt-1 flex flex-wrap items-center gap-x-5">
                      <a className="r-enlace" href={horariosDe(n.negocio_id)} aria-label={`Ver los horarios de ${n.negocio}`}>
                        Ver sus horarios
                      </a>
                      <button
                        type="button"
                        className="r-enlace"
                        disabled={ocupado}
                        aria-label={`Aprobar la turnera de ${n.negocio}`}
                        onClick={() => aprobar(n)}
                      >
                        Aprobar
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="mt-7" aria-labelledby="cambios">
            <h2 id="cambios" className="text-[19px] font-bold">
              Cambios
            </h2>
            {datos.cambios.length === 0 ? (
              <p className="mt-2 text-[15px] text-(--r-texto-2)">Ningún negocio cambió su turnera en los últimos 30 días.</p>
            ) : (
              <ol className="mt-3 grid gap-3">
                {datos.cambios.map((c) => {
                  const raro = c.raros.length > 0 && !c.deshecho;
                  return (
                    <li key={c.id} className={`r-tarjeta px-5 pt-4 pb-1.5 ${raro ? "border-2 border-(--r-sena)" : ""}`}>
                      {raro && (
                        <div className="mb-2 flex flex-wrap gap-1.5">
                          {c.raros.map((r) => (
                            <span key={r} className="r-estado r-estado-sena">
                              <IconoAlerta className="size-4" />
                              {r}
                            </span>
                          ))}
                        </div>
                      )}
                      <h3 className="text-[16px] leading-snug font-bold break-words">{c.negocio}</h3>
                      <p className={`mt-0.5 text-[16px] leading-snug break-words ${c.deshecho ? "text-(--r-texto-2) line-through" : ""}`}>
                        {c.resumen}
                      </p>
                      <p className="mt-1 text-[14px] text-(--r-texto-2)">
                        {c.quien === "aparece" ? "Aparecé" : "El dueño"} · {conMayuscula(cuandoFue(c.cuando))}
                      </p>
                      {c.deshecho && (
                        <div className="mt-1.5 flex flex-wrap gap-1.5">
                          <span className="r-estado r-estado-neutro">Deshecho</span>
                          {c.raros.map((r) => (
                            <span key={r} className="r-estado r-estado-neutro">
                              {r}
                            </span>
                          ))}
                        </div>
                      )}
                      <div className="mt-1 flex flex-wrap items-center gap-x-5">
                        <a className="r-enlace" href={horariosDe(c.negocio_id)} aria-label={`Ver los horarios de ${c.negocio}`}>
                          Ver sus horarios
                        </a>
                        {c.se_puede_deshacer && (
                          <button
                            type="button"
                            className="r-enlace"
                            disabled={ocupado}
                            aria-label={`Deshacer el cambio de ${c.negocio}`}
                            onClick={() => deshacer(c)}
                          >
                            Deshacer
                          </button>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>
        </>
      )}
    </Marco>
  );
}
