"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { API_RESERVAS, FORMA_ID, pesos } from "../_lib/api";
import { IconoDescargar } from "../_lib/iconos";
import { Avisos, BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, Cargando, ETIQUETA, Falla, Marco, Mensaje } from "../_lib/ui";

// Agenda del negocio: /reservar/agenda/?n=ID. Los turnos de hoy y mañana (hora de Argentina) y los números del día,
// sin datos de las personas (solo la inicial). Se actualiza sola cada 15 segundos.
// La del demo se ve sin clave. La de un negocio real, y las acciones (vino o faltó, cancelar, bajar el CSV), piden:
// - el link privado del dueño (/reservar/agenda/?n=ID#k=LLAVE): la llave va después de «#», que no viaja en la
//   dirección, y se manda solo en X-Agenda a la agenda de ese negocio (ver api/app/reservas/llave_agenda.py). Queda en
//   el link para que el dueño lo guarde en el celu y entre sin escribir nada; no se guarda en otro lado.
// - o la clave del panel (el equipo de Aparecé): es la única pantalla del módulo que la manda, solo a la agenda y a
//   /admin, y la guarda solo en sessionStorage (se borra al cerrar la pestaña).
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Cargando la agenda…" />}>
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

// Con qué se abre: la llave del link del dueño o la clave del panel. Nunca las dos en el mismo pedido.
type Acceso = { llave: string; clave: string };

async function pedir(ruta: string, acceso: Acceso, metodo: "GET" | "POST" = "GET", cuerpo?: unknown) {
  const encabezados: Record<string, string> = {};
  if (acceso.llave) encabezados["X-Agenda"] = acceso.llave;
  else if (acceso.clave) encabezados["X-Clave"] = acceso.clave;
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
    throw new FallaDeLaAgenda(0, "No pudimos conectarnos. Revisá la conexión: probamos de nuevo solos en unos segundos.");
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

// La llave del link: «#k=» y 43 letras, números, «-» o «_». Nada más del fragmento.
function llaveDelLink(): string {
  const m = /^#k=([A-Za-z0-9_-]{43})$/.exec(window.location.hash);
  return m ? m[1] : "";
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
  google: "Google",
  whatsapp_link: "link de WhatsApp",
  link: "link",
  otro: "otro link",
};
const ESTADOS: Record<Turno["estado"], { texto: string; clase: string; punto: string }> = {
  retenida: { texto: "Espera la seña", clase: "r-estado-sena", punto: "bg-(--r-sena)" },
  confirmada: { texto: "Confirmado", clase: "r-estado-ok", punto: "bg-(--r-ok)" },
  cancelada: { texto: "Cancelado", clase: "r-estado-neutro", punto: "bg-(--r-neutro)" },
  asistio: { texto: "Vino", clase: "r-estado-marca", punto: "bg-(--r-marca)" },
  ausente: { texto: "Faltó", clase: "r-estado-error", punto: "bg-(--r-error)" },
};

// Para reconocer un turno de un refresco al otro, también sin la clave (sin número de reserva).
function claveDelTurno(t: Turno): string {
  return t.reserva_id ?? [t.dia, t.hora, t.servicio, t.profesional, t.inicial, t.canal, t.via].join("|");
}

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
  const [llave, setLlave] = useState("");
  const [lista, setLista] = useState(false);
  const [datos, setDatos] = useState<DatosDeLaAgenda | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [pideClave, setPideClave] = useState(false);
  const [ocupado, setOcupado] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  // Cada pedido lleva su número: solo vale la respuesta del último. Así un refresco que salió antes (con otra clave, o
  // antes de marcar o cancelar) no pisa lo que pasó después.
  const ultimo = useRef(0);
  // Lo nuevo de cada refresco se resalta 2 segundos. En la primera carga no hay nada «nuevo».
  const vistos = useRef<Set<string> | null>(null);
  const [nuevos, setNuevos] = useState<Set<string>>(new Set());
  const [lento, setLento] = useState(false);

  useEffect(() => {
    setClave(claveGuardada());
    setLlave(llaveDelLink());
    setLista(true);
    // Si se abre otro link de la agenda en la misma pestaña, cambia solo el fragmento: se lee de nuevo.
    const alCambiar = () => setLlave(llaveDelLink());
    window.addEventListener("hashchange", alCambiar);
    return () => window.removeEventListener("hashchange", alCambiar);
  }, []);

  const cargar = useCallback(async () => {
    if (!FORMA_ID.test(negocioId)) return;
    const este = ++ultimo.current;
    try {
      const r = await pedir(`/negocios/${encodeURIComponent(negocioId)}/agenda`, { llave, clave });
      const leidos = (await r.json()) as DatosDeLaAgenda;
      if (este !== ultimo.current) return;
      const ahora = new Set(leidos.dias.flatMap((d) => d.turnos.map(claveDelTurno)));
      if (vistos.current) {
        const antes = vistos.current;
        const recien = new Set([...ahora].filter((k) => !antes.has(k)));
        if (recien.size) {
          setNuevos(recien);
          window.setTimeout(() => setNuevos((n) => (n === recien ? new Set() : n)), 2000);
        }
      }
      vistos.current = ahora;
      setDatos(leidos);
      setFalla(null);
      setPideClave(false);
    } catch (e) {
      if (este !== ultimo.current) return;
      const f = e as FallaDeLaAgenda;
      if (f.estado === 401 && llave) {
        // El link ya no anda (sacaron uno nuevo o lo borraron): sin él, el demo se sigue viendo y uno real pide entrar.
        setLlave("");
        setAviso("Este link de la agenda ya no anda: puede que lo hayan cambiado. Pedile el nuevo a Aparecé.");
      } else if (f.estado === 401 && clave) {
        // Clave equivocada: se borra y se vuelve a pedir sin ella (el demo se sigue viendo; uno real pide la clave).
        guardarClave("");
        setClave("");
        setAviso("La clave no es correcta.");
      } else if (f.estado === 401) {
        setDatos(null);
        setPideClave(true);
      } else if (f.estado === 404) {
        setDatos(null);
        setFalla("No encontramos ese negocio. Revisá que el link esté completo.");
      } else {
        // Si ya había una agenda, queda la anterior con el aviso: el próximo intento puede andar.
        setFalla(f.message);
      }
    }
  }, [negocioId, clave, llave]);

  // Con otra clave o llave cambia cómo se reconoce cada turno: lo que llegue no cuenta como nuevo.
  useEffect(() => {
    vistos.current = null;
  }, [clave, llave]);

  useEffect(() => {
    if (datos) return setLento(false);
    const t = window.setTimeout(() => setLento(true), 3000);
    return () => window.clearTimeout(t);
  }, [datos]);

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
      await pedir(ruta, { llave, clave }, "POST", cuerpo ?? {});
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
      const r = await pedir(`/negocios/${encodeURIComponent(negocioId)}/agenda?formato=${formato}`, { llave, clave });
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

  if (!lista) return <Cargando texto="Cargando la agenda…" />;
  if (pideClave) {
    return (
      <Marco>
        <div className="r-tarjeta px-5 py-6">
          <p className="r-estado r-estado-marca">Agenda</p>
          <h1 className="titular mt-2 text-[26px] leading-tight font-bold">Agenda del negocio</h1>
          <p className="mt-3 text-[16px] leading-relaxed text-(--r-texto-2)">
            Para ver la agenda de tu negocio, abrí el link privado que te pasó Aparecé. Guardalo en el celu y entrás
            directo, sin escribir nada.
          </p>
          <p className="mt-3 text-[15px] leading-relaxed text-(--r-texto-2)">
            Si sos del equipo de Aparecé, ingresá la clave del panel.
          </p>
          <FormularioDeClave
            alEntrar={(c) => {
              guardarClave(c);
              setAviso(null);
              setClave(c);
            }}
          />
          <Falla texto={aviso} />
        </div>
      </Marco>
    );
  }
  if (!datos) {
    return falla ? (
      <Mensaje titulo="No pudimos abrir la agenda" texto={falla} tono="error">
        {FORMA_ID.test(negocioId) && (
          <button type="button" className={`${BOTON_SECUNDARIO} mt-5`} onClick={() => void cargar()}>
            Probar de nuevo
          </button>
        )}
      </Mensaje>
    ) : (
      <Cargando texto="Cargando la agenda…" lento={lento} filas={2} />
    );
  }

  const n = datos.hoy;
  return (
    <Marco>
      <Avisos demo={datos.demo} avisos={datos.avisos} />
      <header className="r-tarjeta mb-4 px-5 py-5">
        <p className="r-estado r-estado-marca">Agenda</p>
        <h1 className="titular mt-2 text-[26px] leading-[1.1] font-bold sm:text-[34px]">{datos.negocio}</h1>
        <p className="mt-2 flex items-center gap-2 text-[14px] text-(--r-texto-2)" aria-live="polite">
          <span className="size-2.5 rounded-full bg-(--r-ok)" aria-hidden="true" />
          Actualizada a las {datos.ahora} · se actualiza sola
        </p>
      </header>

      <section aria-label="Números de hoy" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Numero valor={n.reservas} texto="reservas hechas hoy" />
        <Numero valor={n.confirmadas} texto="confirmadas hoy" />
        <Numero valor={n.senas_cobradas ? pesos(n.senas_pesos) : "—"} texto="en señas cobradas" />
        <Numero valor={n.visitas + n.busquedas} texto="visitas y consultas de IA" />
      </section>

      <Falla texto={falla} accion={{ texto: "Probar de nuevo", alTocar: () => void cargar() }} />
      {aviso && (
        <p role="status" className="r-aviso r-aparecer mt-4 bg-(--r-marca-suave)">
          {aviso}
        </p>
      )}

      {datos.dias.map((dia) => (
        <section key={dia.fecha} className="mt-7" aria-label={dia.nombre}>
          <h2 className="text-[18px] font-bold">{dia.nombre}</h2>
          {dia.turnos.length === 0 ? (
            <p className="r-tarjeta mt-2 px-5 py-4 text-[15px] text-(--r-texto-2)">Sin turnos.</p>
          ) : (
            // La línea de tiempo: la hora a la izquierda, un punto del color del estado y la tarjeta del turno.
            <ol className="relative mt-3 grid gap-3 before:absolute before:top-2 before:bottom-2 before:left-[67px] before:w-0.5 before:bg-(--r-borde)">
              {dia.turnos.map((t, i) => (
                <FilaDeTurno
                  key={t.reserva_id ?? `${t.hora}-${i}`}
                  turno={t}
                  nuevo={nuevos.has(claveDelTurno(t))}
                  conClave={datos.con_clave}
                  rutas={
                    llave
                      ? `/negocios/${encodeURIComponent(negocioId)}/agenda/reservas/`
                      : `/admin/reservas/`
                  }
                  ocupado={ocupado}
                  actuar={actuar}
                />
              ))}
            </ol>
          )}
        </section>
      ))}

      <section className="mt-8">
        {datos.con_clave ? (
          <details className="r-tarjeta px-5 py-1">
            <summary className="r-enlace cursor-pointer">Bajar la agenda o salir</summary>
            <div className="grid gap-2 pt-2 pb-4 sm:grid-cols-2">
              <button type="button" className={BOTON_SECUNDARIO} onClick={() => bajar("csv")}>
                <IconoDescargar className="size-5" />
                Bajar CSV
              </button>
              <button type="button" className={BOTON_SECUNDARIO} onClick={() => bajar("csv_ar")}>
                <IconoDescargar className="size-5" />
                CSV para Excel
              </button>
              {llave ? (
                <p className="text-[14px] leading-snug text-(--r-texto-2) sm:col-span-2">
                  Este link es la llave de tu agenda: no lo compartas ni la dejes abierta en una pantalla que vean
                  los clientes. Si se filtró, pedile uno nuevo a Aparecé y el de ahora deja de andar.
                </p>
              ) : (
                <button type="button" className="r-enlace" onClick={salir}>
                  Salir
                </button>
              )}
            </div>
          </details>
        ) : (
          <details className="r-tarjeta px-5 py-1">
            <summary className="r-enlace cursor-pointer">Marcar quién vino, cancelar o bajar el CSV (con la clave)</summary>
            <div className="pb-4">
              <FormularioDeClave
                alEntrar={(c) => {
                  guardarClave(c);
                  setAviso(null);
                  setClave(c);
                }}
              />
            </div>
          </details>
        )}
      </section>
    </Marco>
  );
}

function Numero({ valor, texto }: { valor: number | string; texto: string }) {
  return (
    <div className="r-tarjeta px-4 py-3.5">
      <p className="text-[26px] leading-none font-bold">{valor}</p>
      <p className="mt-1.5 text-[14px] leading-tight text-(--r-texto-2)">{texto}</p>
    </div>
  );
}

function FilaDeTurno({
  turno: t,
  nuevo,
  conClave,
  rutas,
  ocupado,
  actuar,
}: {
  turno: Turno;
  nuevo: boolean;
  conClave: boolean;
  rutas: string;
  ocupado: string | null;
  actuar: (marca: string, texto: string, ruta: string, cuerpo?: unknown) => Promise<void>;
}) {
  const estado = ESTADOS[t.estado] ?? { texto: t.estado, clase: "r-estado-neutro", punto: "bg-(--r-neutro)" };
  const laSena = sena(t);
  const id = t.reserva_id;
  const ruta = id ? rutas + encodeURIComponent(id) : "";
  const puedeMarcar = conClave && id && t.estado === "confirmada" && t.termino;
  const puedeCancelar = conClave && id && (t.estado === "confirmada" || t.estado === "retenida") && !t.termino;
  const cancelada = t.estado === "cancelada";
  return (
    <li className="relative flex gap-3">
      <div className="w-[52px] shrink-0 pt-3 text-right">
        <p className="text-[17px] leading-tight font-bold">{t.hora}</p>
        <p className="text-[13px] text-(--r-texto-2)">{t.hora_fin}</p>
      </div>
      <span
        aria-hidden="true"
        className={`relative z-10 mt-4 size-3.5 shrink-0 rounded-full ring-4 ring-(--r-fondo) ${estado.punto}`}
      />
      <div className={`r-tarjeta min-w-0 flex-1 px-4 py-3 ${nuevo ? "r-nuevo" : ""} ${cancelada ? "bg-(--r-fondo)" : ""}`}>
        <p className={`text-[16px] leading-snug font-semibold ${cancelada ? "line-through" : ""}`}>
          {t.servicio} <span className="font-normal text-(--r-texto-2)">· {t.inicial}</span>
        </p>
        <p className="text-[14px] text-(--r-texto-2)">{t.profesional}</p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          <span className={`r-estado ${estado.clase}`}>{estado.texto}</span>
          {laSena && <span className={`r-estado ${t.sena_pagada ? "r-estado-ok" : "r-estado-sena"}`}>{laSena}</span>}
          <span className="r-estado r-estado-neutro">{deDonde(t)}</span>
        </div>
        {(puedeMarcar || puedeCancelar) && (
          // Las acciones, plegadas: la agenda queda limpia y se abren solo para el turno que hace falta.
          <details className="mt-1">
            <summary className="r-enlace cursor-pointer text-[15px]">Acciones</summary>
            <div className="mt-1 flex flex-wrap gap-2 pb-1">
              {puedeMarcar && (
                <>
                  <button
                    type="button"
                    disabled={ocupado !== null}
                    className={`${BOTON_PRINCIPAL} w-auto flex-1`}
                    onClick={() => actuar(`${id}-asistio`, "Listo: quedó que vino.", `${ruta}/asistencia`, { estado: "asistio" })}
                  >
                    Vino
                  </button>
                  <button
                    type="button"
                    disabled={ocupado !== null}
                    className={`${BOTON_SECUNDARIO} w-auto flex-1`}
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
                  className={`${BOTON_SECUNDARIO} w-auto flex-1 border-(--r-error) text-(--r-error)`}
                  onClick={() => {
                    if (window.confirm(`¿Cancelar el turno de las ${t.hora} (${t.servicio})?`))
                      void actuar(`${id}-cancelar`, "Turno cancelado.", `${ruta}/cancelacion`);
                  }}
                >
                  Cancelar
                </button>
              )}
            </div>
          </details>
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
      <label className={ETIQUETA}>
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
      <button type="submit" className={`${BOTON_PRINCIPAL} mt-3`}>
        Entrar
      </button>
    </form>
  );
}
