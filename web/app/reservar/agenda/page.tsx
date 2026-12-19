"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { API_RESERVAS, FORMA_ID, pesos } from "../_lib/api";
import { Avisos, BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, Falla, Marco, Mensaje } from "../_lib/ui";

// Agenda del negocio: /reservar/agenda/?n=ID. Los turnos de hoy y mañana (hora de Argentina) y los números del día,
// sin datos de las personas (solo la inicial). Se actualiza sola cada 15 segundos.
// La del demo se ve sin clave. La de un negocio real, y las acciones (vino o faltó, cancelar, bajar el CSV), piden la
// clave del panel: es la única pantalla del módulo que la manda, solo a la agenda y a /admin, y la guarda solo en
// sessionStorage (se borra al cerrar la pestaña).
export default function Pagina() {
  return (
    <Suspense fallback={<Mensaje texto="Cargando…" />}>
      <Agenda />
    </Suspense>
  );
}

// --- Lo que devuelve la API (api/app/reservas/agenda.py) ---

type Turno = {
  reserva_id: string | null;
  dia: string;
  hora: string;
  hora_fin: string;
  servicio: string;
  profesional: string;
  estado: "retenida" | "confirmada" | "cancelada" | "asistio" | "ausente";
  sena: number;
  sena_pagada: boolean;
  canal: string;
  via: string;
  inicial: string;
  termino: boolean;
};

type DatosDeLaAgenda = {
  negocio_id: string;
  negocio: string;
  demo: boolean;
  con_clave: boolean;
  ahora: string;
  dias: { fecha: string; nombre: string; turnos: Turno[] }[];
  hoy: {
    visitas: number;
    busquedas: number;
    reservas: number;
    confirmadas: number;
    canceladas: number;
    senas_cobradas: number;
    senas_pesos: number;
  };
  avisos: string[];
};

const CADA_MS = 15_000;
const GUARDADA = "aparece-agenda-clave";

class FallaDeLaAgenda extends Error {
  constructor(
    public estado: number,
    mensaje: string,
  ) {
    super(mensaje);
  }
}

async function pedir(ruta: string, clave: string, metodo: "GET" | "POST" = "GET", cuerpo?: unknown) {
  const encabezados: Record<string, string> = {};
  if (clave) encabezados["X-Clave"] = clave;
  if (cuerpo !== undefined) encabezados["Content-Type"] = "application/json";
  let r: Response;
  try {
    r = await fetch(`${API_RESERVAS}/api/reservas${ruta}`, {
      method: metodo,
      headers: encabezados,
      body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
      cache: "no-store",
      credentials: "omit",
      referrerPolicy: "no-referrer",
    });
  } catch {
    throw new FallaDeLaAgenda(0, "No hay respuesta de la API. Si recién se abre, puede tardar hasta un minuto.");
  }
  if (!r.ok) {
    let mensaje = "No pudimos completar el pedido. Probá de nuevo en un minuto.";
    try {
      const datos = await r.json();
      if (typeof datos?.detail === "string") mensaje = datos.detail;
    } catch {
      // sin cuerpo legible
    }
    throw new FallaDeLaAgenda(r.status, mensaje);
  }
  return r;
}

function claveGuardada(): string {
  try {
    return window.sessionStorage.getItem(GUARDADA) ?? "";
  } catch {
    return "";
  }
}

function guardarClave(clave: string) {
  try {
    if (clave) window.sessionStorage.setItem(GUARDADA, clave);
    else window.sessionStorage.removeItem(GUARDADA);
  } catch {
    // queda en memoria mientras dure la página
  }
}

// --- Textos ---

const CANALES: Record<string, string> = {
  claude: "Claude",
  chatgpt: "ChatGPT",
  gemini: "Gemini",
  web: "Web",
  whatsapp: "WhatsApp",
  otro: "Otro",
};
const VIAS: Record<string, string> = {
  qr: "QR",
  instagram: "Instagram",
  whatsapp_link: "link de WhatsApp",
  link: "link",
  otro: "otro link",
};
const ESTADOS: Record<Turno["estado"], { texto: string; clase: string }> = {
  retenida: { texto: "Espera la seña", clase: "bg-amber-100 text-amber-900" },
  confirmada: { texto: "Confirmado", clase: "bg-emerald-100 text-emerald-900" },
  cancelada: { texto: "Cancelado", clase: "bg-slate-200 text-slate-700" },
  asistio: { texto: "Vino", clase: "bg-marca-claro text-marca" },
  ausente: { texto: "Faltó", clase: "bg-red-100 text-red-800" },
};

function deDonde(t: Turno): string {
  const canal = CANALES[t.canal] ?? "Otro";
  return t.canal === "web" && t.via ? `${canal} · ${VIAS[t.via] ?? "otro link"}` : canal;
}

function sena(t: Turno): string | null {
  if (!t.sena) return null;
  return t.sena_pagada ? `Seña ${pesos(t.sena)} paga` : `Seña ${pesos(t.sena)} sin pagar`;
}

// --- Pantalla ---

function Agenda() {
  const negocioId = useSearchParams().get("n") ?? "";
  const [clave, setClave] = useState("");
  const [lista, setLista] = useState(false);
  const [datos, setDatos] = useState<DatosDeLaAgenda | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [pideClave, setPideClave] = useState(false);
  const [ocupado, setOcupado] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  // Cada pedido lleva su número: solo vale la respuesta del último. Así un refresco que salió antes (con otra clave, o
  // antes de marcar o cancelar) no pisa lo que pasó después.
  const ultimo = useRef(0);

  useEffect(() => {
    setClave(claveGuardada());
    setLista(true);
  }, []);

  const cargar = useCallback(async () => {
    if (!FORMA_ID.test(negocioId)) return;
    const este = ++ultimo.current;
    try {
      const r = await pedir(`/negocios/${encodeURIComponent(negocioId)}/agenda`, clave);
      const leidos = (await r.json()) as DatosDeLaAgenda;
      if (este !== ultimo.current) return;
      setDatos(leidos);
      setFalla(null);
      setPideClave(false);
    } catch (e) {
      if (este !== ultimo.current) return;
      const f = e as FallaDeLaAgenda;
      if (f.estado === 401 && clave) {
        // Clave equivocada: se borra y se vuelve a pedir sin ella (el demo se sigue viendo; uno real pide la clave).
        guardarClave("");
        setClave("");
        setAviso("La clave no es correcta.");
      } else if (f.estado === 401) {
        setDatos(null);
        setPideClave(true);
      } else if (f.estado === 404) {
        setDatos(null);
        setFalla("No existe ese negocio.");
      } else {
        // Si ya había una agenda, queda la anterior con el aviso: el próximo intento puede andar.
        setFalla(f.message);
      }
    }
  }, [negocioId, clave]);

  useEffect(() => {
    if (!lista) return;
    if (!FORMA_ID.test(negocioId)) {
      setFalla("Al link le falta el negocio.");
      return;
    }
    void cargar();
    const intervalo = window.setInterval(() => {
      if (!document.hidden) void cargar();
    }, CADA_MS);
    const alVolver = () => {
      if (!document.hidden) void cargar();
    };
    document.addEventListener("visibilitychange", alVolver);
    return () => {
      window.clearInterval(intervalo);
      document.removeEventListener("visibilitychange", alVolver);
    };
  }, [lista, negocioId, cargar]);

  async function actuar(marca: string, texto: string, ruta: string, cuerpo?: unknown) {
    setOcupado(marca);
    setAviso(null);
    try {
      await pedir(ruta, clave, "POST", cuerpo ?? {});
      setAviso(texto);
      await cargar();
    } catch (e) {
      setAviso((e as Error).message);
    } finally {
      setOcupado(null);
    }
  }

  async function bajar(formato: "csv" | "csv_ar") {
    setAviso(null);
    try {
      const r = await pedir(`/negocios/${encodeURIComponent(negocioId)}/agenda?formato=${formato}`, clave);
      const url = URL.createObjectURL(await r.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `agenda-${datos?.dias[0]?.fecha ?? "hoy"}${formato === "csv_ar" ? "-excel" : ""}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setAviso((e as Error).message);
    }
  }

  function salir() {
    guardarClave("");
    setClave("");
    setAviso(null);
    // Sin esperar la próxima respuesta: los botones que piden la clave se van ya.
    setDatos((d) => (d ? { ...d, con_clave: false } : d));
  }

  if (!lista) return <Mensaje texto="Cargando…" />;
  if (pideClave) {
    return (
      <Marco>
        <h1 className="titular text-2xl font-bold">Agenda</h1>
        <p className="mt-3 text-[16px] text-slate-700">Para ver la agenda de este negocio, ingresá la clave del panel de Aparecé. Es solo para el equipo de Aparecé: no se le pasa al negocio.</p>
        <FormularioDeClave
          alEntrar={(c) => {
            guardarClave(c);
            setAviso(null);
            setClave(c);
          }}
        />
        <Falla texto={aviso} />
      </Marco>
    );
  }
  if (!datos) return falla ? <Mensaje titulo="Agenda" texto={falla} /> : <Mensaje texto="Cargando la agenda…" />;

  const n = datos.hoy;
  return (
    <Marco>
      <Avisos demo={datos.demo} avisos={datos.avisos} />
      <header className="mb-5">
        <p className="text-sm font-semibold text-marca">Agenda</p>
        <h1 className="titular mt-1 text-[26px] font-bold leading-[1.1] sm:text-[34px]">{datos.negocio}</h1>
        <p className="mt-1.5 text-[14px] text-slate-500" aria-live="polite">
          Actualizada a las {datos.ahora} · se actualiza sola
        </p>
      </header>

      <section aria-label="Números de hoy" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Numero valor={n.reservas} texto="reservas hechas hoy" />
        <Numero valor={n.confirmadas} texto="confirmadas hoy" />
        <Numero valor={n.senas_cobradas ? pesos(n.senas_pesos) : "—"} texto="en señas cobradas" />
        <Numero valor={n.visitas + n.busquedas} texto="visitas y consultas de IA" />
      </section>

      <Falla texto={falla} />
      {aviso && (
        <p role="status" className="mt-4 rounded-xl bg-marca-claro px-4 py-3 text-[15px] text-slate-800">
          {aviso}
        </p>
      )}

      {datos.dias.map((dia) => (
        <section key={dia.fecha} className="mt-7" aria-label={dia.nombre}>
          <h2 className="text-[18px] font-bold text-slate-900">{dia.nombre}</h2>
          {dia.turnos.length === 0 ? (
            <p className="mt-2 text-[15px] text-slate-500">Sin turnos.</p>
          ) : (
            <ul className="mt-2 divide-y divide-slate-100 rounded-2xl border border-slate-200">
              {dia.turnos.map((t, i) => (
                <FilaDeTurno
                  key={t.reserva_id ?? `${t.hora}-${i}`}
                  turno={t}
                  conClave={datos.con_clave}
                  ocupado={ocupado}
                  actuar={actuar}
                />
              ))}
            </ul>
          )}
        </section>
      ))}

      <section className="mt-8 border-t border-slate-100 pt-6">
        {datos.con_clave ? (
          <div className="flex flex-col gap-2 sm:flex-row">
            <button type="button" className={BOTON_SECUNDARIO} onClick={() => bajar("csv")}>
              Bajar CSV
            </button>
            <button type="button" className={BOTON_SECUNDARIO} onClick={() => bajar("csv_ar")}>
              CSV para Excel
            </button>
            <button type="button" className="min-h-11 px-4 text-[15px] font-medium text-slate-500 underline" onClick={salir}>
              Salir
            </button>
          </div>
        ) : (
          <details>
            <summary className="cursor-pointer text-[15px] font-medium text-marca">
              Marcar quién vino, cancelar o bajar el CSV (con la clave)
            </summary>
            <FormularioDeClave
              alEntrar={(c) => {
                guardarClave(c);
                setAviso(null);
                setClave(c);
              }}
            />
          </details>
        )}
      </section>
    </Marco>
  );
}

function Numero({ valor, texto }: { valor: number | string; texto: string }) {
  return (
    <div className="rounded-2xl bg-papel px-3.5 py-3">
      <p className="text-[22px] font-bold leading-none text-slate-900">{valor}</p>
      <p className="mt-1 text-[13px] leading-tight text-slate-600">{texto}</p>
    </div>
  );
}

function FilaDeTurno({
  turno: t,
  conClave,
  ocupado,
  actuar,
}: {
  turno: Turno;
  conClave: boolean;
  ocupado: string | null;
  actuar: (marca: string, texto: string, ruta: string, cuerpo?: unknown) => Promise<void>;
}) {
  const estado = ESTADOS[t.estado] ?? { texto: t.estado, clase: "bg-slate-100 text-slate-700" };
  const laSena = sena(t);
  const id = t.reserva_id;
  const ruta = id ? `/admin/reservas/${encodeURIComponent(id)}` : "";
  const puedeMarcar = conClave && id && t.estado === "confirmada" && t.termino;
  const puedeCancelar = conClave && id && (t.estado === "confirmada" || t.estado === "retenida") && !t.termino;
  return (
    <li className={`flex gap-3 px-4 py-3.5 ${t.estado === "cancelada" ? "opacity-60" : ""}`}>
      <div className="w-[52px] shrink-0">
        <p className="text-[18px] font-bold leading-tight text-slate-900">{t.hora}</p>
        <p className="text-[12px] text-slate-500">{t.hora_fin}</p>
      </div>
      <div className="min-w-0 flex-1">
        <p className={`text-[16px] font-semibold leading-snug text-slate-900 ${t.estado === "cancelada" ? "line-through" : ""}`}>
          {t.servicio} <span className="font-normal text-slate-500">· {t.inicial}</span>
        </p>
        <p className="text-[14px] text-slate-600">{t.profesional}</p>
        <div className="mt-1.5 flex flex-wrap gap-1.5 text-[12.5px] font-medium">
          <span className={`rounded-full px-2.5 py-0.5 ${estado.clase}`}>{estado.texto}</span>
          {laSena && (
            <span
              className={`rounded-full px-2.5 py-0.5 ${t.sena_pagada ? "bg-emerald-50 text-emerald-800" : "bg-slate-100 text-slate-700"}`}
            >
              {laSena}
            </span>
          )}
          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-slate-700">{deDonde(t)}</span>
        </div>
        {(puedeMarcar || puedeCancelar) && (
          <div className="mt-2.5 flex flex-wrap gap-2">
            {puedeMarcar && (
              <>
                <button
                  type="button"
                  disabled={ocupado !== null}
                  className="min-h-10 rounded-full bg-marca px-4 text-[14px] font-semibold text-white disabled:opacity-60"
                  onClick={() => actuar(`${id}-asistio`, "Listo: quedó que vino.", `${ruta}/asistencia`, { estado: "asistio" })}
                >
                  Vino
                </button>
                <button
                  type="button"
                  disabled={ocupado !== null}
                  className="min-h-10 rounded-full border border-slate-300 px-4 text-[14px] font-semibold text-slate-700 disabled:opacity-60"
                  onClick={() => actuar(`${id}-ausente`, "Listo: quedó que faltó.", `${ruta}/asistencia`, { estado: "ausente" })}
                >
                  Faltó
                </button>
              </>
            )}
            {puedeCancelar && (
              <button
                type="button"
                disabled={ocupado !== null}
                className="min-h-10 rounded-full border border-red-200 px-4 text-[14px] font-semibold text-red-700 disabled:opacity-60"
                onClick={() => {
                  if (window.confirm(`¿Cancelar el turno de las ${t.hora} (${t.servicio})?`))
                    void actuar(`${id}-cancelar`, "Turno cancelado.", `${ruta}/cancelacion`);
                }}
              >
                Cancelar
              </button>
            )}
          </div>
        )}
      </div>
    </li>
  );
}

function FormularioDeClave({ alEntrar }: { alEntrar: (clave: string) => void }) {
  const [valor, setValor] = useState("");
  return (
    <form
      className="mt-4"
      onSubmit={(e) => {
        e.preventDefault();
        const limpia = valor.trim();
        if (limpia) alEntrar(limpia);
        setValor("");
      }}
    >
      <label className="block text-[15px] font-medium text-slate-800">
        Clave del panel
        <input
          type="password"
          autoComplete="current-password"
          className={CAMPO}
          value={valor}
          onChange={(e) => setValor(e.target.value)}
        />
      </label>
      <p className="mt-1.5 text-[13px] text-slate-500">Queda guardada solo en esta pestaña.</p>
      <button type="submit" className={`${BOTON_PRINCIPAL} mt-3`}>
        Entrar
      </button>
    </form>
  );
}
