"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { API_RESERVAS, claveFrenada, conMayuscula, FORMA_ID, nadaSiSeMuda } from "../../_lib/api";
import type { TurnoParaCargar } from "../../_lib/csv-turnos";
import { IconoAlerta, IconoVolver } from "../../_lib/iconos";
import { PasameTuHorario, type Asignado, type Borrador, type Pedido } from "../../_lib/pasame";
import type { Rato, Tramo } from "../../_lib/semana";
import { Avisos, bajarA, BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, Cargando, ETIQUETA, Falla, Marco, Mensaje } from "../../_lib/ui";
import { diaConNombre } from "../ocupar";
import { TarjetaDeProfesional, type Profesional } from "./profesional";
import { TurnosYaDados, type Resultado } from "./ya-dados";

// «Mis horarios»: /reservar/agenda/horarios/?n=ID. La turnera del negocio: la semana de cada profesional (se carga una
// vez y se repite sola), los cambios para más adelante, los días sueltos, «Pasame tu horario», los turnos que ya tenía
// dados y el historial. La API es api/app/reservas/turnera.py, por las rutas de «Mis horarios» de rutas.py.
// Se abre igual que la agenda, y con lo mismo:
// - el link privado del dueño (…/horarios/?n=ID#k=LLAVE): la llave va después de «#», que no viaja en la dirección, y
//   se manda solo en X-Agenda. No se guarda en ningún lado.
// - o la clave del panel (el equipo de Aparecé), en X-Clave: la que quedó guardada en la pestaña (sessionStorage) al
//   entrar a la agenda o al panel de reservas. Nunca las dos en el mismo pedido.
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Cargando tus horarios…" />}>
      <MisHorarios />
    </Suspense>
  );
}

// --- Lo que devuelve la API (MisHorarios, en api/app/reservas/turnera.py) ---

type Cambio = {
  id: string;
  cuando: string;
  quien: string;
  tipo: string;
  resumen: string;
  raros: string[];
  deshecho: boolean;
};

type Datos = {
  negocio_id: string;
  negocio: string;
  demo: boolean;
  estado: "borrador" | "para_revisar" | "aprobada";
  grilla_minutos: number;
  profesionales: Profesional[];
  historial: Cambio[];
  se_puede_deshacer: boolean;
  avisos: string[];
};

// La clave del panel, donde la dejan la agenda y el panel de reservas. Acá solo se lee la del panel: no se copia.
const DE_LA_AGENDA = "aparece-agenda-clave";
const DEL_PANEL = "aparece-panel-reservas-clave";
const LINK_VIEJO = "Este link ya no anda: puede que lo hayan cambiado. Pedile el nuevo a Aparecé.";
const DE_HORARIOS = ["semana", "dia_suelto", "dia_suelto_quitado"];

class FallaDeHorarios extends Error {
  constructor(
    public estado: number,
    mensaje: string,
    public frenada = false,
  ) {
    super(mensaje);
  }
}

// Con qué se abre: la llave del link del dueño o la clave del panel. Nunca las dos en el mismo pedido.
type Acceso = { llave: string; clave: string };

async function pedir(ruta: string, acceso: Acceso, metodo: "GET" | "POST" | "PUT" = "GET", cuerpo?: unknown) {
  await nadaSiSeMuda();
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
    throw new FallaDeHorarios(0, "No pudimos conectarnos. Revisá la conexión y probá de nuevo.");
  }
  if (!r.ok) {
    let mensaje = "No pudimos completar el pedido. Probá de nuevo en un minuto.";
    try {
      const datos = await r.json();
      if (typeof datos?.detail === "string") mensaje = datos.detail;
    } catch {
      // sin cuerpo legible
    }
    throw new FallaDeHorarios(r.status, mensaje, claveFrenada(r));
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
    return window.sessionStorage.getItem(DE_LA_AGENDA) || window.sessionStorage.getItem(DEL_PANEL) || "";
  } catch {
    return "";
  }
}

function guardarClave(clave: string) {
  try {
    if (clave) window.sessionStorage.setItem(DE_LA_AGENDA, clave);
    else window.sessionStorage.removeItem(DE_LA_AGENDA);
  } catch {
    // queda en memoria mientras dure la página
  }
}

// Hoy en Argentina, AAAA-MM-DD: para el mínimo de los campos de fecha. La API vuelve a mirar cada fecha.
function hoyEnArgentina(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Argentina/Buenos_Aires" }).format(new Date());
}

// Un horario, siempre en el mismo orden: para saber si dos son el mismo.
const enOrden = (horario: Tramo[]) => horario.map((t) => `${t.dia} ${t.desde} ${t.hasta}`).sort().join("|");

// «lunes 21 de diciembre, 10:32», de la hora de Argentina que manda la API.
const cuandoFue = (iso: string) => `${diaConNombre(iso.slice(0, 10))}, ${iso.slice(11, 16)}`;

const ESTADOS: Record<Datos["estado"], { chip: string; clase: string; aviso: string; texto: string | null }> = {
  borrador: {
    chip: "Turnera de ejemplo",
    clase: "r-estado-sena",
    aviso: "bg-(--r-sena-fondo) text-(--r-sena)",
    texto: "Esta turnera es de ejemplo. Revisá los horarios y tocá “Confirmar mi turnera”. Hasta que Aparecé la apruebe no se ofrece ningún turno.",
  },
  para_revisar: {
    chip: "Lista para revisar",
    clase: "r-estado-marca",
    aviso: "bg-(--r-marca-suave) text-(--r-texto)",
    texto: "Lista para revisar. Aparecé la aprueba y ahí se empiezan a ofrecer turnos.",
  },
  aprobada: { chip: "", clase: "", aviso: "", texto: null },
};

// --- Pantalla ---

function MisHorarios() {
  const negocioId = useSearchParams().get("n") ?? "";
  const [clave, setClave] = useState("");
  const [llave, setLlave] = useState("");
  const [lista, setLista] = useState(false);
  const [datos, setDatos] = useState<Datos | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [pideClave, setPideClave] = useState(false);
  // Lo que se acaba de hacer («Listo: …») y lo que no entró de la clave o del link.
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState<string | null>(null);
  const [lento, setLento] = useState(false);
  const [hoy, setHoy] = useState("");
  const resultado = useRef<HTMLDivElement>(null);
  // Solo vale la respuesta del último pedido de lectura.
  const ultimo = useRef(0);

  useEffect(() => {
    setClave(claveGuardada());
    setLlave(llaveDelLink());
    setHoy(hoyEnArgentina());
    setLista(true);
    const alCambiar = () => setLlave(llaveDelLink());
    window.addEventListener("hashchange", alCambiar);
    return () => window.removeEventListener("hashchange", alCambiar);
  }, []);

  // Una llave o una clave que la API no acepta: se deja de usar y se pide entrar de nuevo.
  const sinPermiso = useCallback((f: FallaDeHorarios) => {
    setDatos(null);
    setPideClave(true);
    if (llave) {
      setLlave("");
      setAviso(LINK_VIEJO);
    } else if (clave) {
      guardarClave("");
      setClave("");
      setAviso(f.frenada ? f.message : "La clave no es correcta.");
    }
  }, [llave, clave]);

  const cargar = useCallback(async () => {
    if (!FORMA_ID.test(negocioId)) return;
    const este = ++ultimo.current;
    try {
      const r = await pedir(`/negocios/${encodeURIComponent(negocioId)}/agenda/horarios`, { llave, clave });
      const leidos = (await r.json()) as Datos;
      if (este !== ultimo.current) return;
      setDatos(leidos);
      setFalla(null);
      setPideClave(false);
    } catch (e) {
      if (este !== ultimo.current) return;
      const f = e as FallaDeHorarios;
      if (f.estado === 401 || f.frenada) sinPermiso(f);
      else if (f.estado === 404) setFalla("No encontramos ese negocio. Revisá que el link esté completo.");
      else setFalla(f.message);
    }
  }, [negocioId, llave, clave, sinPermiso]);

  useEffect(() => {
    if (datos || falla || pideClave) return setLento(false);
    const t = window.setTimeout(() => setLento(true), 3000);
    return () => window.clearTimeout(t);
  }, [datos, falla, pideClave]);

  useEffect(() => {
    if (!lista) return;
    if (!FORMA_ID.test(negocioId)) {
      setFalla("Al link le falta el negocio.");
      return;
    }
    // Sin la llave ni la clave no hay nada para pedir: se pide entrar.
    if (!llave && !clave) {
      setDatos(null);
      setPideClave(true);
      return;
    }
    void cargar();
  }, [lista, negocioId, llave, clave, cargar]);

  const ruta = `/negocios/${encodeURIComponent(negocioId)}/agenda`;

  // Un cambio de la turnera: la API responde cómo quedó todo. Devuelve la falla, o null si salió bien.
  async function cambiar(marca: string, listo: string, donde: string, metodo: "POST" | "PUT", cuerpo?: unknown): Promise<string | null> {
    setOcupado(marca);
    setAviso(null);
    setFalla(null);
    try {
      const r = await pedir(donde, { llave, clave }, metodo, cuerpo ?? {});
      ultimo.current++;
      setDatos((await r.json()) as Datos);
      setAviso(listo);
      // El resultado, y lo que avise la API (turnos que quedaron fuera del horario), se ve arriba.
      window.setTimeout(() => bajarA(resultado.current), 0);
      return null;
    } catch (e) {
      const f = e as FallaDeHorarios;
      if (f.estado === 401 || f.frenada) sinPermiso(f);
      return f.message;
    } finally {
      setOcupado(null);
    }
  }

  // Lo que se toca arriba de todo (confirmar, aprobar, deshacer): si falla, se dice ahí mismo.
  async function hacer(marca: string, listo: string, donde: string) {
    setFalla(null);
    const noSalio = await cambiar(marca, listo, donde, "POST");
    if (noSalio) {
      setFalla(noSalio);
      window.scrollTo({ top: 0 });
    }
  }

  async function armarBorrador(pedido: Pedido): Promise<Borrador> {
    return (await (await pedir(`${ruta}/horarios/borrador`, { llave, clave }, "POST", pedido)).json()) as Borrador;
  }

  // Un PUT por profesional, uno tras otro. Si uno falla, se dice cuál quedó y cuál no.
  async function publicarBorrador(asignados: Asignado[]): Promise<string | null> {
    const guardados: string[] = [];
    for (const a of asignados) {
      // El que ya tiene ese mismo horario no se toca: al reintentar después de una falla, no se guarda dos veces.
      const actual = datos?.profesionales.find((p) => p.id === a.id);
      if (actual && !actual.proximas.length && enOrden(actual.horario) === enOrden(a.horario)) {
        guardados.push(a.nombre);
        continue;
      }
      const noSalio = await cambiar("borrador", "Listo: quedó el horario nuevo.", `${ruta}/horarios/profesionales/${encodeURIComponent(a.id)}/semana`, "PUT", {
        horario: a.horario,
      });
      if (noSalio) {
        const antes = guardados.length ? `Ya quedó guardado el horario de ${guardados.join(", ")}. ` : "";
        return `${antes}El de ${a.nombre} no se pudo guardar: ${noSalio}`;
      }
      guardados.push(a.nombre);
    }
    return null;
  }

  async function subirTurnos(turnos: TurnoParaCargar[]): Promise<Resultado> {
    return (await (await pedir(`${ruta}/bloqueos/varios`, { llave, clave }, "POST", { turnos })).json()) as Resultado;
  }

  if (!lista) return <Cargando texto="Cargando tus horarios…" />;
  if (pideClave) {
    return (
      <Marco>
        <div className="r-tarjeta px-5 py-6">
          <p className="r-estado r-estado-marca">Mis horarios</p>
          <h1 className="titular mt-2 text-[26px] leading-tight font-bold">Los horarios del negocio</h1>
          <p className="mt-3 text-[16px] leading-relaxed text-(--r-texto-2)">
            Para ver y cambiar tus horarios, abrí el link privado que te pasó Aparecé y tocá «Mis horarios» desde tu
            agenda.
          </p>
          <p className="mt-3 text-[15px] leading-relaxed text-(--r-texto-2)">
            Si sos del equipo de Aparecé, ingresá la clave del panel.
          </p>
          <FormularioDeClave
            alEntrar={(c) => {
              guardarClave(c);
              setAviso(null);
              setPideClave(false);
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
      <Mensaje titulo="No pudimos abrir tus horarios" texto={falla} tono="error">
        {FORMA_ID.test(negocioId) && (
          <button type="button" className={`${BOTON_SECUNDARIO} mt-5`} onClick={() => void cargar()}>
            Probar de nuevo
          </button>
        )}
      </Mensaje>
    ) : (
      <Cargando texto="Cargando tus horarios…" lento={lento} que="tus horarios" filas={2} />
    );
  }

  const id = encodeURIComponent(datos.negocio_id);
  const estado = ESTADOS[datos.estado] ?? ESTADOS.aprobada;
  // Con el link habla el dueño; con la clave, el equipo de Aparecé.
  const quien = (c: Cambio) => (c.quien === "aparece" ? "Aparecé" : llave ? "Vos" : "El dueño");
  const paraDeshacer = datos.historial.find((c) => DE_HORARIOS.includes(c.tipo) && !c.deshecho);
  const profesionales = datos.profesionales.map((p) => ({ id: p.id, nombre: p.nombre }));

  return (
    <Marco
      barra={
        datos.estado === "borrador" ? (
          <>
            <p className="mb-2 text-[14px] leading-snug text-(--r-texto-2)">
              Cuando los horarios estén bien, confirmala: queda lista para que Aparecé la revise.
            </p>
            <button
              type="button"
              className={`${BOTON_PRINCIPAL} w-full`}
              disabled={ocupado !== null}
              onClick={() => void hacer("confirmar", "Listo: confirmaste tu turnera. Aparecé la revisa y te avisa.", `${ruta}/horarios/confirmacion`)}
            >
              {ocupado === "confirmar" ? "Confirmando…" : "Confirmar mi turnera"}
            </button>
          </>
        ) : undefined
      }
    >
      <Avisos demo={datos.demo} avisos={[]} />
      <header className={`r-tarjeta mb-4 px-5 pt-5 ${datos.estado === "aprobada" ? "pb-2" : "pb-5"}`}>
        <div className="flex flex-wrap items-center gap-2">
          <p className="r-estado r-estado-marca">Mis horarios</p>
          {estado.chip && <p className={`r-estado ${estado.clase}`}>{estado.chip}</p>}
        </div>
        <h1 className="titular mt-2 text-[26px] leading-[1.1] font-bold break-words sm:text-[34px]">{datos.negocio}</h1>
        <a className="r-enlace" href={`/reservar/agenda/?n=${id}${llave ? `#k=${llave}` : ""}`}>
          <IconoVolver className="size-4" />
          Volver a la agenda
        </a>
        {estado.texto && <p className={`r-aviso mt-1 ${estado.aviso}`}>{estado.texto}</p>}
        {clave && !llave && datos.estado !== "aprobada" && (
          <button
            type="button"
            className={`${BOTON_SECUNDARIO} mt-3`}
            disabled={ocupado !== null}
            onClick={() => void hacer("aprobar", "Listo: la turnera quedó aprobada. Ya se ofrecen sus horarios.", `/admin/negocios/${id}/turnera/aprobacion`)}
          >
            {ocupado === "aprobar" ? "Aprobando…" : "Aprobar la turnera"}
          </button>
        )}
      </header>

      <Falla texto={falla} />
      <div ref={resultado} className={datos.demo ? "scroll-mt-28" : "scroll-mt-4"}>
        {aviso && (
          <p role="status" className="r-aviso r-aparecer mt-4 bg-(--r-ok-fondo) text-(--r-ok)">
            {aviso}
          </p>
        )}
        {datos.avisos.map((a) => (
          <p key={a} role="alert" className="r-aviso r-aparecer mt-3 flex items-start gap-2 border border-[#f3d27a] bg-(--r-sena-fondo) font-semibold text-(--r-sena)">
            <IconoAlerta className="mt-0.5 size-5" />
            <span>{a}</span>
          </p>
        ))}
      </div>

      {datos.profesionales.length === 0 && (
        <p className="r-aviso mt-4 bg-(--r-neutro-fondo) text-(--r-neutro)">
          Este negocio todavía no tiene a nadie cargado para atender. Pedile a Aparecé que lo cargue.
        </p>
      )}
      {datos.profesionales.map((p) => {
        const deEse = `${ruta}/horarios/profesionales/${encodeURIComponent(p.id)}`;
        return (
          <TarjetaDeProfesional
            key={p.id}
            profesional={p}
            hoy={hoy}
            ocupado={ocupado !== null}
            guardarSemana={(horario: Tramo[], valeDesde: string | null) =>
              cambiar(
                p.id,
                valeDesde ? `Listo: el horario nuevo de ${p.nombre} vale desde el ${diaConNombre(valeDesde)}.` : `Listo: cambió el horario de ${p.nombre}.`,
                `${deEse}/semana`,
                "PUT",
                valeDesde ? { horario, vale_desde: valeDesde } : { horario },
              )
            }
            guardarDia={(dia: string, horario: Rato[]) =>
              cambiar(p.id, `Listo: el ${diaConNombre(dia)}, ${p.nombre} atiende en ese horario.`, `${deEse}/dias/${dia}`, "PUT", { horario })
            }
            quitarDia={(dia: string) =>
              cambiar(p.id, `Listo: el ${diaConNombre(dia)} vuelve al horario de siempre.`, `${deEse}/dias/${dia}/baja`, "POST")
            }
          />
        );
      })}

      {profesionales.length > 0 && (
        <>
          <PasameTuHorario
            destinos={profesionales}
            armar={armarBorrador}
            aplicar={publicarBorrador}
            confirmar="Confirmar"
            antes="Nada cambia hasta que toques «Confirmar»."
            despues={(nombres) => `Listo: quedó guardado el horario de ${nombres}.`}
            sobreLaGrilla={(minutos) =>
              minutos === datos.grilla_minutos
                ? null
                : `El texto dice turnos cada ${minutos} minutos y hoy empiezan cada ${datos.grilla_minutos}: eso no se cambia desde acá, pedíselo a Aparecé.`
            }
          />
          <TurnosYaDados profesionales={profesionales} hoy={hoy} subir={subirTurnos} />
        </>
      )}

      <section className="r-tarjeta mt-4 px-5 py-5" aria-labelledby="historial">
        <h2 id="historial" className="text-[19px] font-bold">
          Historial
        </h2>
        {datos.se_puede_deshacer && (
          <button
            type="button"
            className={`${BOTON_SECUNDARIO} mt-3`}
            disabled={ocupado !== null}
            onClick={() => {
              const cual = paraDeshacer ? ` ${paraDeshacer.resumen}` : "";
              if (window.confirm(`¿Deshacer el último cambio?${cual} Los turnos ya dados no se tocan.`))
                void hacer("deshacer", "Listo: se deshizo el último cambio.", `${ruta}/horarios/deshacer`);
            }}
          >
            {ocupado === "deshacer" ? "Deshaciendo…" : "Deshacer el último cambio"}
          </button>
        )}
        {datos.historial.length === 0 ? (
          <p className="mt-2 text-[15px] text-(--r-texto-2)">Todavía no hay cambios en los últimos 30 días.</p>
        ) : (
          <ol className="mt-2 divide-y divide-(--r-borde)">
            {datos.historial.map((c) => (
              <li key={c.id} className="py-3">
                <p className={`text-[16px] leading-snug break-words ${c.deshecho ? "text-(--r-texto-2) line-through" : ""}`}>{c.resumen}</p>
                <p className="mt-1 text-[14px] text-(--r-texto-2)">
                  {quien(c)} · {conMayuscula(cuandoFue(c.cuando))}
                </p>
                {(c.deshecho || c.raros.length > 0) && (
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {c.deshecho && <span className="r-estado r-estado-neutro">Deshecho</span>}
                    {c.raros.map((r) => (
                      <span key={r} className="r-estado r-estado-sena">
                        <IconoAlerta className="size-4" />
                        {r}
                      </span>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
      </section>
    </Marco>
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
