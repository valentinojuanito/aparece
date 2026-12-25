"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { API_RESERVAS, claveFrenada, conMayuscula, FORMA_ID, nadaSiSeMuda, pesos } from "../_lib/api";
import { destinoDeLosLinks } from "../_lib/direccion";
import { Copiar, Texto } from "../_lib/copiar";
import { IconoDescargar } from "../_lib/iconos";
import { Avisos, bajarA, BOTON_PRINCIPAL, BOTON_SECUNDARIO, CAMPO, Cargando, ETIQUETA, Falla, Marco, Mensaje } from "../_lib/ui";
import { HayQueMoverlos, type Eleccion, type TurnoAfectado } from "./ausencias/turnos";
import { TasaDeFaltas, type Faltas } from "./faltas";
import { PanelHoyNoLlego, type Cerrado } from "./hoy-no-llego";
import { TurnosRecuperados, type Recuperados } from "./recuperados";
import { diaConNombre, PanelCerrar, PanelOcupar, rangoDeDias, ROTULOS } from "./ocupar";
import type { Bloqueo, Cierre, Feriado, ParaOcupar } from "./ocupar";

// Agenda del negocio: /reservar/agenda/?n=ID. Los turnos de hoy y mañana (hora de Argentina) y los números del día,
// sin datos de las personas (solo la inicial). Se actualiza sola cada 15 segundos.
// Con el link del dueño, además: ocupar un horario que dio por fuera, cerrar días y cambiar su link; «No atiendo» (su
// pantalla, /reservar/agenda/ausencias/), «Hoy no llego» y, arriba de todo, los turnos que hay que mover.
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
  estado: "retenida" | "confirmada" | "cancelada" | "asistio" | "ausente" | "conflicto";
  sena: number;
  sena_pagada: boolean;
  canal: string;
  via: string;
  inicial: string;
  termino: boolean;
  // Falta en una API que todavía no publicó la versión nueva, igual que las tres de más abajo.
  se_puede_deshacer?: boolean;
  se_puede_recordar?: boolean;
  // El dueño puede pedir el teléfono de ese turno con «Ver teléfono». El teléfono no viene nunca en esta lista.
  se_puede_llamar?: boolean;
  recordatorio_abierto?: string | null;
  // El turno salió de la lista de espera. Si además está retenida, todavía no lo tomaron: el horario está guardado
  // unos minutos para esa persona.
  de_la_lista_de_espera?: boolean;
  // Con la agenda del negocio en otro sistema: el turno ya no está allá, o cambió de hora. Acá sigue en pie.
  para_revisar?: boolean;
  // Ya estaba dado y cae en un feriado que el negocio no atiende: no se cancela solo.
  es_feriado?: boolean;
  // Solo en un demo: WhatsApp sin número y con un texto de ejemplo.
  ejemplo_de_recordatorio?: string | null;
};

type Vuelta = { texto: string; ruta: string; listo: string; cuerpo?: unknown };

type DatosDeLaAgenda = {
  negocio_id: string;
  negocio: string;
  demo: boolean;
  con_clave: boolean;
  // Con el link del dueño y en un negocio que no es un demo: se puede pedir el teléfono de un turno, de a uno.
  // Falta en una API que todavía no publicó la versión nueva: entonces no se ofrece.
  se_puede_llamar?: boolean;
  ahora: string;
  dias: { fecha: string; nombre: string; turnos: Turno[] }[];
  despues: Turno[];
  anteriores?: Turno[];
  ayer_sin_marcar?: number | null;
  faltas?: Faltas | null;
  recuperados?: Recuperados | null;
  bloqueos: Bloqueo[];
  // Hay más turnos u horarios ocupados más adelante que los que vinieron.
  hay_mas?: boolean;
  cierres: Cierre[];
  // Falta en una API que todavía no publicó la versión nueva.
  feriados?: Feriado[];
  para_ocupar: ParaOcupar | null;
  // Los turnos que hay que mover: caen en una ausencia y nadie dijo que se atienden igual. null sin clave; falta en una
  // API que todavía no publicó la versión nueva.
  por_mover?: TurnoAfectado[] | null;
  // Reprogramar: a qué turnos ya se les mandó el link para cambiar el horario, y las señas que hay que devolver porque la
  // persona canceló un turno que el negocio no podía atender. null sin clave.
  cambios_avisados?: string[] | null;
  devoluciones?: Devolucion[] | null;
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
// Al abrir, si el servidor está arrancando puede contestar mal o cortar: se espera un rato antes de decir que falló.
const ARRANCANDO_MS = 75_000; // más que el minuto que dice el aviso de demora
const REINTENTO_MS = 4_000;
const GUARDADA = "aparece-agenda-clave";

class FallaDeLaAgenda extends Error {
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

async function pedir(ruta: string, acceso: Acceso, metodo: "GET" | "POST" = "GET", cuerpo?: unknown) {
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
    throw new FallaDeLaAgenda(r.status, mensaje, claveFrenada(r));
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

// De dónde vino el turno, como lo diría el dueño: por un asistente o por cuál de sus links.
const CANALES: Record<string, string> = {
  claude: "Por Claude",
  chatgpt: "Por ChatGPT",
  gemini: "Por Gemini",
  web: "Por la web",
  whatsapp: "Por WhatsApp",
};
const VIAS: Record<string, string> = {
  qr: "Por el QR",
  instagram: "Por Instagram",
  google: "Por Google",
  whatsapp_link: "Por WhatsApp",
  link: "Por tu link",
};
const ESTADOS: Record<Turno["estado"], { texto: string; clase: string; punto: string }> = {
  retenida: { texto: "Espera la seña", clase: "r-estado-sena", punto: "bg-(--r-sena)" },
  confirmada: { texto: "Confirmado", clase: "r-estado-ok", punto: "bg-(--r-ok)" },
  cancelada: { texto: "Cancelado", clase: "r-estado-neutro", punto: "bg-(--r-neutro)" },
  asistio: { texto: "Vino", clase: "r-estado-marca", punto: "bg-(--r-marca)" },
  ausente: { texto: "Faltó", clase: "r-estado-error", punto: "bg-(--r-error)" },
  conflicto: { texto: "Horario ocupado: sin turno", clase: "r-estado-error", punto: "bg-(--r-error)" },
};

// Para reconocer un turno de un refresco al otro, también sin la clave (sin número de reserva).
function claveDelTurno(t: Turno): string {
  return t.reserva_id ?? [t.dia, t.hora, t.servicio, t.profesional, t.inicial, t.canal, t.via].join("|");
}

function deDonde(t: Turno): string {
  return (t.canal === "web" && VIAS[t.via]) || CANALES[t.canal] || "Por otro asistente";
}

function sena(t: Turno): string | null {
  // La que falta pagar la dice el estado («Espera la seña de $5.000»): no se repite.
  if (!t.sena || (!t.sena_pagada && t.estado !== "conflicto")) return null;
  if (t.estado === "conflicto") return `Seña ${pesos(t.sena)} pagada, sin turno`;
  return `Seña ${pesos(t.sena)} paga`;
}

const ofrecidoYSinTomar = (t: Turno) => t.estado === "retenida" && !!t.de_la_lista_de_espera && !t.sena_pagada;

// Lo primero que se lee: cuántos turnos quedan hoy y a qué hora es el próximo.
function comoVieneHoy(turnos: Turno[], ahora: string): string {
  // Uno ofrecido a la lista de espera que todavía nadie tomó no es un turno.
  const enPie = turnos.filter(
    (t) => ["retenida", "confirmada", "asistio", "ausente"].includes(t.estado) && !ofrecidoYSinTomar(t),
  );
  if (!enPie.length) return "Hoy no tenés turnos";
  const cuantos = enPie.length === 1 ? "Hoy tenés 1 turno" : `Hoy tenés ${enPie.length} turnos`;
  const proximo = enPie.map((t) => t.hora).filter((h) => h >= ahora).sort()[0];
  if (!proximo) return cuantos;
  return enPie.length === 1 ? `${cuantos}, a las ${proximo}` : `${cuantos}. El próximo, a las ${proximo}`;
}

const DESHECHO = "Listo: el turno quedó sin marcar.";
const LIBERADO = "Listo: ese horario vuelve a ofrecerse.";
const ABIERTO = "Listo: esos días vuelven a ofrecerse.";
const FERIADO_ABIERTO = "Listo: ese feriado atendés. Se ofrecen turnos en tu horario de siempre.";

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
  const [verAnteriores, setVerAnteriores] = useState(false);
  const refAnteriores = useRef<HTMLDetailsElement>(null);
  // Lo último que ocupó, cerró o marcó, para deshacerlo con un toque desde el mismo aviso.
  const [deshacer, setDeshacer] = useState<Vuelta | null>(null);
  const [panel, setPanel] = useState<"ocupar" | "cerrar" | "hoy" | null>(null);
  const refPorMover = useRef<HTMLDivElement>(null);
  const [linkNuevo, setLinkNuevo] = useState<string | null>(null);
  // Cada pedido lleva su número: solo vale la respuesta del último. Así un refresco que salió antes (con otra clave, o
  // antes de marcar o cancelar) no pisa lo que pasó después.
  const ultimo = useRef(0);
  // Mientras cambia el link no se refresca: un pedido con la llave vieja daría «ya no anda».
  const cambiandoLink = useRef(false);
  // Lo nuevo de cada refresco se resalta 2 segundos. En la primera carga no hay nada «nuevo».
  const vistos = useRef<Set<string> | null>(null);
  const [nuevos, setNuevos] = useState<Set<string>>(new Set());
  const [lento, setLento] = useState(false);
  const abierta = useRef(0);

  useEffect(() => {
    setClave(claveGuardada());
    setLlave(llaveDelLink());
    setLista(true);
    // Si se abre otro link de la agenda en la misma pestaña, cambia solo el fragmento: se lee de nuevo.
    const alCambiar = () => setLlave(llaveDelLink());
    window.addEventListener("hashchange", alCambiar);
    return () => window.removeEventListener("hashchange", alCambiar);
  }, []);

  const cargar = useCallback(async (): Promise<DatosDeLaAgenda | undefined> => {
    if (!FORMA_ID.test(negocioId) || cambiandoLink.current) return;
    const este = ++ultimo.current;
    try {
      const r = await pedir(`/negocios/${encodeURIComponent(negocioId)}/agenda`, { llave, clave });
      const leidos = (await r.json()) as DatosDeLaAgenda;
      if (este !== ultimo.current) return leidos;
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
      return leidos;
    } catch (e) {
      if (este !== ultimo.current) return;
      const f = e as FallaDeLaAgenda;
      if (f.estado === 401 && llave) {
        // El link ya no anda (sacaron uno nuevo o lo borraron): sin él, el demo se sigue viendo y uno real pide entrar.
        setLlave("");
        setAviso("Este link de la agenda ya no anda: puede que lo hayan cambiado. Pedile el nuevo a Aparecé.");
      } else if ((f.estado === 401 || f.frenada) && clave) {
        // Clave equivocada, o sin comprobar porque hubo demasiados intentos: se borra y se vuelve a pedir sin ella (el demo se sigue viendo; uno real pide la clave).
        guardarClave("");
        setClave("");
        setAviso(f.frenada ? f.message : "La clave no es correcta.");
      } else if (f.estado === 401) {
        setDatos(null);
        setPideClave(true);
      } else if (f.estado === 404) {
        setDatos(null);
        setFalla("No encontramos ese negocio. Revisá que el link esté completo.");
      } else if (
        !vistos.current &&
        [0, 502, 503, 504].includes(f.estado) &&
        navigator.onLine &&
        Date.now() - abierta.current < ARRANCANDO_MS
      ) {
        setLento(true);
        window.setTimeout(() => {
          if (este === ultimo.current) void cargar();
        }, REINTENTO_MS);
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
    abierta.current ||= Date.now();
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

  const rutaAgenda = `/negocios/${encodeURIComponent(negocioId)}/agenda`;

  // Con «vuelta», el aviso ofrece deshacer lo que se acaba de hacer.
  // «alLeer» dice qué más contar según cómo quedó la agenda, y no según lo que había en la pantalla.
  async function actuar(marca: string, texto: string, ruta: string, cuerpo?: unknown, vuelta?: Vuelta, alLeer?: (quedo: DatosDeLaAgenda) => string) {
    setOcupado(marca);
    setAviso(null);
    setDeshacer(null);
    try {
      await pedir(ruta, { llave, clave }, "POST", cuerpo ?? {});
      setAviso(texto);
      if (vuelta) setDeshacer(vuelta);
      const quedo = await cargar();
      if (quedo && alLeer) setAviso(texto + alLeer(quedo));
    } catch (e) {
      setAviso((e as Error).message);
    } finally {
      setOcupado(null);
    }
  }

  // Ocupar y cerrar: si sale bien, se cierra el panel y el aviso ofrece deshacerlo; si no, devuelve la falla para que
  // el panel la muestre al lado de lo que se tocó.
  async function enviar(ruta: string, cuerpo: unknown, alSalirBien: (r: unknown) => void): Promise<string | null> {
    setOcupado(ruta);
    setAviso(null);
    setDeshacer(null);
    try {
      alSalirBien(await (await pedir(ruta, { llave, clave }, "POST", cuerpo)).json());
      setPanel(null);
      return null;
    } catch (e) {
      return (e as Error).message;
    } finally {
      await cargar();
      setOcupado(null);
    }
  }

  const ocupar = (cuerpo: Record<string, unknown>) =>
    enviar(`${rutaAgenda}/bloqueos`, cuerpo, (r) => {
      const b = r as Bloqueo;
      setAviso(`Listo: ocupaste el ${diaConNombre(b.dia)} de ${b.hora} a ${b.hora_fin}. Ya no se ofrece.`);
      if (b.id) setDeshacer({ texto: "Liberar", ruta: `${rutaAgenda}/bloqueos/${b.id}/liberacion`, listo: LIBERADO });
    });

  const cerrar = (cuerpo: Record<string, unknown>) =>
    enviar(`${rutaAgenda}/cierres`, cuerpo, (r) => {
      const { cierre: c, turnos_en_pie: n } = r as { cierre: Cierre; turnos_en_pie: number };
      const quedan =
        n === 1 ? " Queda 1 turno en pie: está arriba, en «Hay que moverlos»." : ` Quedan ${n} turnos en pie: están arriba, en «Hay que moverlos».`;
      const dias = rangoDeDias(c);
      setAviso(`Listo, cerrado: ${dias[0].toLowerCase()}${dias.slice(1)}.${n ? quedan : ""}`);
      if (c.id) setDeshacer({ texto: "Volver a abrir", ruta: `${rutaAgenda}/cierres/${c.id}/apertura`, listo: ABIERTO });
    });

  // «Hoy no llego»: el panel queda abierto con lo que se cerró y los turnos de hoy que quedaron adentro.
  async function noLlego(recursoId: string | null): Promise<Cerrado | string> {
    setOcupado("hoy");
    setAviso(null);
    setDeshacer(null);
    try {
      const r = await pedir(`${rutaAgenda}/ausencias/hoy`, { llave, clave }, "POST", recursoId ? { recurso_id: recursoId } : {});
      const { ausencia, turnos_de_hoy: turnos } = (await r.json()) as { ausencia: { resumen: string }; turnos_de_hoy: TurnoAfectado[] };
      return { resumen: ausencia.resumen, turnos };
    } catch (e) {
      return (e as Error).message;
    } finally {
      await cargar();
      setOcupado(null);
    }
  }

  // Qué se hace con un turno que hay que mover: vale al instante. «Lo atiendo igual» se puede deshacer desde el aviso.
  function resolver(t: TurnoAfectado, eleccion: Eleccion) {
    const ruta = `${rutaAgenda}/reservas/${encodeURIComponent(t.reserva_id)}/ausencia`;
    if (eleccion.eleccion === "otro") {
      const quien = t.otros.find((o) => o.recurso_id === eleccion.recurso_id)?.nombre ?? "otro profesional";
      const listo = `Listo: el turno de las ${t.hora} lo atiende ${quien}. A la persona no le llega ningún aviso: avisale vos.`;
      void actuar(`${t.reserva_id}-otro`, listo, ruta, eleccion);
    } else {
      const vuelta = { texto: "Deshacer", ruta, listo: "Listo: quedó para mover.", cuerpo: { reserva_id: t.reserva_id, eleccion: "mover" } };
      void actuar(`${t.reserva_id}-atiendo`, `Listo: el turno de las ${t.hora} lo atendés igual.`, ruta, eleccion, vuelta);
    }
  }

  async function cambiarLink() {
    if (!window.confirm("¿Cambiar tu link? El de ahora deja de andar al instante, también en otros celulares.")) return;
    setOcupado("link");
    cambiandoLink.current = true;
    ultimo.current++;
    setAviso(null);
    setDeshacer(null);
    try {
      const nuevo = (await (await pedir(`${rutaAgenda}/link`, { llave, clave }, "POST")).json()) as { llave: string; link: string };
      // Sin RESERVAS_WEB_URL en la API, el link viene desde «/reservar»: se completa con la dirección de la web.
      setLinkNuevo(nuevo.link.startsWith("/") ? destinoDeLosLinks(window.location.origin).base + nuevo.link : nuevo.link);
      // La página sigue con la llave nueva y la dirección queda lista para guardar; la vieja no queda en el historial.
      window.history.replaceState(window.history.state, "", `#k=${nuevo.llave}`);
      setLlave(nuevo.llave);
    } catch (e) {
      setAviso((e as Error).message);
    } finally {
      cambiandoLink.current = false;
      setOcupado(null);
    }
  }

  // Entre una charla y otra: solo en un negocio de demostración y con el link del dueño (en otro, la API responde 403).
  async function dejarComoNueva() {
    if (!window.confirm("¿Dejar la demo como nueva? Se borran las reservas de prueba, la lista de espera y lo que ocupaste o cerraste."))
      return;
    setOcupado("demo");
    setAviso(null);
    setDeshacer(null);
    setPanel(null);
    try {
      const { quedan } = (await (await pedir(`${rutaAgenda}/demo/reinicio`, { llave, clave }, "POST")).json()) as { quedan: number };
      const resto = quedan === 1 ? " Quedó 1 turno con un pago de verdad: ese no se borra." : ` Quedaron ${quedan} turnos con un pago de verdad: esos no se borran.`;
      setAviso(`Listo: la demo quedó como nueva.${quedan ? resto : ""}`);
      setVerAnteriores(false);
      await cargar();
    } catch (e) {
      setAviso(`No se pudo dejar la demo como nueva. ${(e as Error).message}`);
    } finally {
      setOcupado(null);
      window.scrollTo({ top: 0 }); // salga bien o mal: el botón está al final y el aviso, arriba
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
      <Cargando texto="Cargando la agenda…" lento={lento} que="la agenda" filas={2} />
    );
  }

  const n = datos.hoy;
  const anteriores = datos.anteriores ?? [];
  const sinMarcar = anteriores.filter((t) => t.estado === "confirmada").length;
  const [hoy, manana] = datos.dias.map((d) => d.fecha);
  // Ocupar, cerrar y cambiar el link son del dueño: solo con su link, no con la clave del panel.
  const para = llave && datos.con_clave ? datos.para_ocupar : null;
  const porMover = datos.con_clave ? (datos.por_mover ?? []) : [];
  const idsPorMover = new Set(porMover.map((t) => t.reserva_id));
  const noAtiendo = `/reservar/agenda/ausencias/?n=${encodeURIComponent(datos.negocio_id)}#k=${llave}`;
  // «Ver teléfono» en un turno que hay que mover, si ese turno lo permite (nunca en un demo): para avisarle.
  const telefonoDe = (t: TurnoAfectado) =>
    llave && [...datos.dias.flatMap((d) => d.turnos), ...datos.despues].some((x) => x.reserva_id === t.reserva_id && x.se_puede_llamar) ? (
      <VerTelefono ruta={`${rutaAgenda}/reservas/${encodeURIComponent(t.reserva_id)}`} llave={llave} />
    ) : null;
  // En un turno confirmado que hay que mover: «Avisar por WhatsApp», con el link para que la persona elija otro horario.
  const avisados = new Set(datos.con_clave ? (datos.cambios_avisados ?? []) : []);
  const paraAvisar = (t: TurnoAfectado) => (
    <>
      {llave && t.estado === "confirmada" && (
        <AvisarElCambio ruta={`${rutaAgenda}/reservas/${encodeURIComponent(t.reserva_id)}`} llave={llave} avisado={avisados.has(t.reserva_id)} />
      )}
      {telefonoDe(t)}
    </>
  );
  const devoluciones = datos.con_clave ? (datos.devoluciones ?? []) : [];
  const fila = (t: Turno, i: number) => (
    <FilaDeTurno
      key={t.reserva_id ?? `${t.dia}-${t.hora}-${i}`}
      turno={t}
      nuevo={nuevos.has(claveDelTurno(t))}
      paraMover={!!t.reserva_id && idsPorMover.has(t.reserva_id)}
      conClave={datos.con_clave}
      rutas={llave ? `${rutaAgenda}/reservas/` : `/admin/reservas/`}
      llave={llave}
      ocupado={ocupado}
      actuar={actuar}
    />
  );
  // La línea de tiempo de un día: los turnos y lo que ocupó el negocio, por hora.
  const lineaDelDia = (fecha: string, turnos: Turno[]) => {
    const filas = [
      ...turnos.map((t, i) => ({ hora: t.hora, orden: 0, fila: fila(t, i) })),
      ...datos.bloqueos
        .filter((b) => b.dia === fecha)
        .map((b, i) => ({
          hora: b.hora,
          orden: 1,
          fila: (
            <FilaDeBloqueo
              key={b.id ?? `bloqueo-${b.hora}-${i}`}
              bloqueo={b}
              // Quien atiende solo suele llamarse como el negocio: no se repite.
              conQuien={b.profesional !== datos.negocio}
              ocupado={ocupado}
              alLiberar={
                para && b.id
                  ? () => void actuar(`${b.id}`, LIBERADO, `${rutaAgenda}/bloqueos/${b.id}/liberacion`)
                  : undefined
              }
            />
          ),
        })),
    ].sort((a, b) => a.hora.localeCompare(b.hora) || a.orden - b.orden);
    if (!filas.length) {
      const cerrado = cerradoEl(fecha) || feriadoEl(fecha)?.atiende === false;
      return (
        <div className="r-tarjeta mt-2 px-5 py-4 text-[15px] leading-snug text-(--r-texto-2)">
          <p>
            {cerrado
              ? "Está cerrado: no se ofrecen turnos."
              : "Todavía no hay turnos. Compartí tu link o el QR: cuando alguien reserva, aparece acá solo."}
          </p>
          {!cerrado && (
            <a className="r-enlace text-[15px]" href={`/reservar/compartir/?n=${encodeURIComponent(datos.negocio_id)}`}>
              Compartir mi link
            </a>
          )}
        </div>
      );
    }
    return (
      // La hora a la izquierda, un punto del color del estado y la tarjeta.
      <ol className="relative mt-3 grid gap-2.5 before:absolute before:top-2 before:bottom-2 before:left-[67px] before:w-0.5 before:bg-(--r-borde)">
        {filas.map((f) => f.fila)}
      </ol>
    );
  };
  const feriados = datos.feriados ?? [];
  const feriadoEl = (fecha: string) => feriados.find((f) => f.dia === fecha);
  // Para los paneles, un feriado que no atiende es un día cerrado más.
  const cierresYFeriados: Cierre[] = [
    ...datos.cierres,
    ...feriados
      .filter((f) => !f.atiende)
      .map((f) => ({ id: null, desde: f.dia, hasta: f.dia, recurso_id: null, profesional: null })),
    // Y uno que atienden solo algunos es un día cerrado para los demás.
    ...feriados
      .filter((f) => f.solo?.length)
      .flatMap((f) =>
        (para?.profesionales ?? [])
          .filter((p) => !f.solo?.some((q) => q.recurso_id === p.id))
          .map((p) => ({ id: null, desde: f.dia, hasta: f.dia, recurso_id: p.id, profesional: p.nombre })),
      ),
  ];
  const cerradoEl = (fecha: string) =>
    datos.cierres.some((c) => c.profesional === null && c.desde <= fecha && fecha <= c.hasta);
  const masAdelante = [
    ...new Set([...datos.despues.map((t) => t.dia), ...datos.bloqueos.map((b) => b.dia).filter((d) => d > manana)]),
  ].sort();
  return (
    <Marco>
      <Avisos demo={datos.demo} avisos={datos.avisos} />
      <header className="r-tarjeta mb-4 px-5 py-5">
        <p className="r-estado r-estado-marca">Agenda</p>
        <h1 className="titular mt-2 text-[26px] leading-[1.1] font-bold sm:text-[34px]">{datos.negocio}</h1>
        <p className="mt-2 text-[18px] leading-snug font-semibold">{comoVieneHoy(datos.dias[0]?.turnos ?? [], datos.ahora)}</p>
        <p className="mt-1.5 flex items-center gap-2 text-[14px] text-(--r-texto-2)" aria-live="polite">
          <span className="size-2.5 rounded-full bg-(--r-ok)" aria-hidden="true" />
          Actualizada a las {datos.ahora} · se actualiza sola
        </p>
        {(datos.ayer_sin_marcar ?? 0) > 0 && (
          <p className="r-aviso mt-3 bg-(--r-marca-suave)">
            {datos.ayer_sin_marcar === 1 ? "Ayer quedó 1 turno sin marcar." : `Ayer quedaron ${datos.ayer_sin_marcar} turnos sin marcar.`}{" "}
            <button
              type="button"
              className="r-enlace"
              onClick={() => {
                setVerAnteriores(true);
                bajarA(refAnteriores.current);
              }}
            >
              Marcar ahora
            </button>
          </p>
        )}
      </header>

      {/* Los turnos que hay que mover van arriba de todo hasta resolverlos. Elegir es del dueño: solo con su link. */}
      <div ref={refPorMover} className={datos.demo ? "scroll-mt-28" : "scroll-mt-4"}>
        <HayQueMoverlos turnos={porMover} ocupado={ocupado !== null} alElegir={llave ? resolver : undefined} extra={paraAvisar} />
      </div>
      <SenasParaDevolver
        devoluciones={devoluciones}
        ocupado={ocupado}
        alMarcar={
          llave
            ? (d) =>
                void actuar(`${d.pago_id}-devuelta`, "Listo: quedó marcada como devuelta.", `${rutaAgenda}/devoluciones/${encodeURIComponent(d.pago_id)}/hecha`)
            : undefined
        }
      />

      <Falla texto={falla} accion={{ texto: "Probar de nuevo", alTocar: () => void cargar() }} />
      {para && (
        <div className="mt-4 grid grid-cols-2 gap-2">
          {(
            [
              ["ocupar", "Ocupar horario"],
              ["cerrar", "Cerrar días"],
            ] as const
          ).map(([cual, texto]) => (
            <button
              key={cual}
              type="button"
              aria-expanded={panel === cual}
              className={`${cual === "ocupar" ? BOTON_PRINCIPAL : BOTON_SECUNDARIO} w-full px-3`}
              onClick={() => {
                setPanel(panel === cual ? null : cual);
                setAviso(null);
                setDeshacer(null);
              }}
            >
              {texto}
            </button>
          ))}
          {/* «No atiendo» tiene su pantalla; la llave sigue después de «#», que no viaja en la dirección. */}
          <a className={`${BOTON_SECUNDARIO} w-full px-3`} href={noAtiendo}>
            No atiendo
          </a>
          <button
            type="button"
            aria-expanded={panel === "hoy"}
            className={`${BOTON_SECUNDARIO} w-full px-3`}
            onClick={() => {
              setPanel(panel === "hoy" ? null : "hoy");
              setAviso(null);
              setDeshacer(null);
            }}
          >
            Hoy no llego
          </button>
        </div>
      )}
      {datos.con_clave && (llave || clave) && (
        // Con el link del dueño o con la clave: la llave sigue después de «#», que no viaja en la dirección.
        <a
          className={`${BOTON_SECUNDARIO} mt-2 w-full`}
          href={`/reservar/agenda/horarios/?n=${encodeURIComponent(datos.negocio_id)}${llave ? `#k=${llave}` : ""}`}
        >
          Mis horarios
        </a>
      )}
      {para && panel === "ocupar" && (
        <PanelOcupar
          hoy={hoy}
          manana={manana}
          ahora={datos.ahora}
          para={para}
          tomados={[
            ...[...datos.dias.flatMap((d) => d.turnos), ...datos.despues].filter((t) => t.estado !== "cancelada" && t.estado !== "conflicto"),
            ...datos.bloqueos,
          ]}
          cierres={cierresYFeriados}
          enviando={ocupado !== null}
          enviar={ocupar}
          alCerrar={() => setPanel(null)}
        />
      )}
      {para && panel === "cerrar" && (
        <PanelCerrar
          hoy={hoy}
          manana={manana}
          para={para}
          cierres={cierresYFeriados}
          enviando={ocupado !== null}
          enviar={cerrar}
          alCerrar={() => setPanel(null)}
        />
      )}
      {para && panel === "hoy" && (
        <PanelHoyNoLlego
          ahora={datos.ahora}
          profesionales={para.profesionales}
          enviando={ocupado !== null}
          enviar={noLlego}
          noAtiendo={noAtiendo}
          alVerPendientes={() => bajarA(refPorMover.current)}
          alCerrar={() => setPanel(null)}
          extra={telefonoDe}
        />
      )}
      {aviso && (
        <div role="status" className="r-aviso r-aparecer mt-4 bg-(--r-marca-suave)">
          <p>{aviso}</p>
          {deshacer && (
            <button
              type="button"
              className="r-enlace"
              disabled={ocupado !== null}
              onClick={() => void actuar(deshacer.ruta, deshacer.listo, deshacer.ruta, deshacer.cuerpo)}
            >
              {deshacer.texto}
            </button>
          )}
        </div>
      )}
      {linkNuevo && (
        <section aria-label="Tu link nuevo" className="r-tarjeta r-aparecer mt-4 border-2 border-(--r-marca) px-5 py-5">
          <h2 className="titular text-[20px] font-bold">Este es tu link nuevo</h2>
          <p className="mt-1 mb-3 text-[15px] leading-snug text-(--r-texto-2)">
            Copialo y guardalo ahora: no se vuelve a mostrar. El anterior ya no anda.
          </p>
          <Texto>{linkNuevo}</Texto>
          <Copiar texto={linkNuevo} que="tu link nuevo" />
          <button type="button" className="r-enlace mt-1" onClick={() => setLinkNuevo(null)}>
            Ya lo guardé
          </button>
        </section>
      )}

      {datos.dias.map((dia) => (
        <section key={dia.fecha} className="mt-7" aria-label={dia.nombre}>
          <h2 className="flex flex-wrap items-center gap-2 text-[18px] font-bold">
            {dia.nombre}
            {feriadoEl(dia.fecha) && <span className="r-estado r-estado-neutro">Feriado</span>}
            {(cerradoEl(dia.fecha) || feriadoEl(dia.fecha)?.atiende === false) && (
              <span className="r-estado r-estado-ocupado">Cerrado</span>
            )}
          </h2>
          {lineaDelDia(dia.fecha, dia.turnos)}
        </section>
      ))}

      {anteriores.length > 0 && (
        <details
          ref={refAnteriores}
          className={`mt-7 ${datos.demo ? "scroll-mt-28" : "scroll-mt-4"}`}
          open={verAnteriores}
          onToggle={(e) => setVerAnteriores(e.currentTarget.open)}
        >
          <summary className="cursor-pointer py-2 text-[18px] font-bold">
            Días anteriores{sinMarcar > 0 && ` · ${sinMarcar} sin marcar`}
          </summary>
          {[...new Set(anteriores.map((t) => t.dia))].map((fecha) => (
            <div key={fecha} className="mt-3">
              <h3 className="text-[16px] font-semibold">{conMayuscula(diaConNombre(fecha))}</h3>
              {lineaDelDia(
                fecha,
                anteriores.filter((t) => t.dia === fecha),
              )}
            </div>
          ))}
        </details>
      )}

      {masAdelante.length > 0 && (
        <section className="mt-7" aria-label="Más adelante">
          <h2 className="text-[18px] font-bold">Más adelante</h2>
          {datos.hay_mas && (
            <p className="r-aviso mt-3 border border-[#f3d27a] bg-(--r-sena-fondo) text-(--r-sena)">
              Tenés más de lo que entra en esta lista: se ven los primeros, por fecha. Los demás siguen guardados y van
              apareciendo a medida que pasan los días.
            </p>
          )}
          <div className="mt-3 grid gap-2">
            {masAdelante.map((fecha) => {
              const turnos = datos.despues.filter((t) => t.dia === fecha);
              const ocupados = datos.bloqueos.filter((b) => b.dia === fecha).length;
              const resumen = [
                turnos.length && (turnos.length === 1 ? "1 turno" : `${turnos.length} turnos`),
                ocupados && (ocupados === 1 ? "1 horario ocupado" : `${ocupados} horarios ocupados`),
              ].filter(Boolean);
              return (
                // Un día sin turnos va plegado: lo que se busca al bajar son los turnos.
                <details key={fecha} className="r-tarjeta px-4 py-1" open={turnos.length > 0}>
                  <summary className="cursor-pointer py-3 text-[16px] font-semibold">
                    {conMayuscula(diaConNombre(fecha))}
                    <span className="block text-[14px] font-normal text-(--r-texto-2)">{resumen.join(" y ")}</span>
                  </summary>
                  <div className="pb-3">{lineaDelDia(fecha, turnos)}</div>
                </details>
              );
            })}
          </div>
        </section>
      )}

      <section className="mt-7" aria-label="Cómo venís">
        <h2 className="text-[18px] font-bold">Cómo venís</h2>
        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Numero valor={n.reservas} texto={n.reservas === 1 ? "reserva que entró hoy" : "reservas que entraron hoy"} />
          <Numero valor={n.confirmadas} texto={n.confirmadas === 1 ? "confirmada hoy" : "confirmadas hoy"} />
          <Numero valor={pesos(n.senas_pesos)} texto="en señas cobradas hoy" />
          <Numero valor={n.visitas + n.busquedas} texto="veces que te miraron hoy" />
        </div>
        {datos.faltas && <TasaDeFaltas faltas={datos.faltas} />}
        {datos.recuperados && <TurnosRecuperados recuperados={datos.recuperados} />}
      </section>

      {datos.cierres.length > 0 && (
        <section className="mt-7" aria-label="Días cerrados">
          <h2 className="text-[18px] font-bold">Días cerrados</h2>
          <ul className="mt-3 grid gap-2">
            {datos.cierres.map((c, i) => (
              <li
                key={c.id ?? i}
                className="flex flex-wrap items-center justify-between gap-x-3 rounded-2xl bg-(--r-ocupado-fondo) px-4 py-1"
              >
                <span className="py-2.5 text-[16px] font-semibold">
                  {rangoDeDias(c)}
                  {c.profesional && <span className="font-normal text-(--r-texto-2)"> · {c.profesional}</span>}
                </span>
                {para && c.id && (
                  <button
                    type="button"
                    className="r-enlace"
                    disabled={ocupado !== null}
                    onClick={() => void actuar(`${c.id}`, ABIERTO, `${rutaAgenda}/cierres/${c.id}/apertura`)}
                  >
                    Volver a abrir
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {feriados.length > 0 && (
        <section className="mt-7" aria-label="Feriados">
          <h2 className="text-[18px] font-bold">Feriados que vienen</h2>
          <ul className="mt-3 grid gap-2">
            {feriados.map((f) => (
              <li
                key={f.dia}
                className="flex items-center justify-between gap-x-3 rounded-2xl bg-(--r-ocupado-fondo) px-4 py-1"
              >
                <span className="min-w-0 flex-1 py-2.5 text-[16px] font-semibold">
                  {conMayuscula(diaConNombre(f.dia))}
                  <span className="block text-[15px] font-normal text-(--r-texto-2)">
                    {f.nombre} ·{" "}
                    {f.solo?.length ? `atiende solo ${f.solo.map((q) => q.profesional).join(" y ")}` : f.atiende ? "atendés" : "cerrado"}
                  </span>
                </span>
                {/* Si además lo cerró a mano, se abre desde «Días cerrados», arriba. */}
                {/* Si atienden solo algunos, el feriado sigue cerrado para el resto: se puede abrir para todos. */}
                {para && ((f.atiende && !f.solo?.length) || !cerradoEl(f.dia)) && (
                  <button
                    type="button"
                    className="r-enlace"
                    disabled={ocupado !== null}
                    onClick={() =>
                      f.atiende && !f.solo?.length
                        ? void cerrar({ desde: f.dia }).then((falla) => falla && setAviso(falla))
                        : void actuar(`feriado-${f.dia}`, FERIADO_ABIERTO, `${rutaAgenda}/feriados/${f.dia}/apertura`)
                    }
                  >
                    {f.atiende && !f.solo?.length ? "Cerrar ese día" : "Abrir ese día"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {llave && datos.se_puede_llamar && <BuscarTelefono rutas={`${rutaAgenda}/reservas/`} llave={llave} />}

      {datos.demo && llave && (
        <section className="r-tarjeta mt-8 px-5 py-4" aria-label="Reiniciar la demo">
          <h2 className="text-[18px] font-bold">Para la próxima charla</h2>
          <p className="mt-1 mb-3 text-[15px] leading-snug text-(--r-texto-2)">
            Borra las reservas de prueba, la lista de espera y lo que ocupaste o cerraste en este negocio de demostración.
          </p>
          <button
            type="button"
            className={BOTON_SECUNDARIO}
            disabled={ocupado !== null}
            onClick={() => void dejarComoNueva()}
          >
            {ocupado === "demo" ? "Limpiando…" : "Dejar la demo como nueva"}
          </button>
        </section>
      )}

      <section className="mt-8">
        {datos.con_clave ? (
          <details className="r-tarjeta px-5 py-1">
            <summary className="r-enlace cursor-pointer">
              {llave ? "Bajar la agenda o cambiar mi link" : "Bajar la agenda o salir"}
            </summary>
            <div className="grid gap-2 pt-2 pb-4 sm:grid-cols-2">
              <button type="button" className={BOTON_SECUNDARIO} onClick={() => bajar("csv_ar")}>
                <IconoDescargar className="size-5" />
                Bajar para Excel
              </button>
              <button type="button" className={BOTON_SECUNDARIO} onClick={() => bajar("csv")}>
                <IconoDescargar className="size-5" />
                Bajar para Google Sheets
              </button>
              {llave ? (
                <>
                  <p className="text-[14px] leading-snug text-(--r-texto-2) sm:col-span-2">
                    Este link es la llave de tu agenda: no lo compartas ni la dejes abierta en una pantalla que vean
                    los clientes. Si se filtró, cambialo y el de ahora deja de andar.
                  </p>
                  <button
                    type="button"
                    className={BOTON_SECUNDARIO}
                    disabled={ocupado !== null}
                    onClick={() => void cambiarLink()}
                  >
                    Cambiar mi link
                  </button>
                </>
              ) : (
                <button type="button" className="r-enlace" onClick={salir}>
                  Salir
                </button>
              )}
            </div>
          </details>
        ) : (
          <details className="r-tarjeta px-5 py-1">
            <summary className="r-enlace cursor-pointer">Entrar con la clave del equipo de Aparecé</summary>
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

function FilaDeBloqueo({
  bloqueo: b,
  conQuien,
  ocupado,
  alLiberar,
}: {
  bloqueo: Bloqueo;
  conQuien: boolean;
  ocupado: string | null;
  alLiberar?: () => void;
}) {
  return (
    <li className="relative flex gap-3">
      <div className="w-[52px] shrink-0 pt-3 text-right">
        <p className="text-[17px] leading-tight font-bold">{b.hora}</p>
        <p className="text-[13px] text-(--r-texto-2)">{b.hora_fin}</p>
      </div>
      <span
        aria-hidden="true"
        className="relative z-10 mt-4 size-3.5 shrink-0 rounded-full bg-(--r-ocupado) ring-4 ring-(--r-fondo)"
      />
      <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-3 rounded-2xl border border-(--r-ocupado) bg-(--r-ocupado-fondo) px-4 py-1.5">
        <div className="py-1.5">
          <p className="text-[16px] leading-snug font-semibold text-(--r-ocupado)">
            Ocupado{b.rotulo && ` · ${ROTULOS[b.rotulo] ?? "Otro"}`}
          </p>
          {conQuien && <p className="text-[14px] text-(--r-texto-2)">{b.profesional}</p>}
        </div>
        {alLiberar && (
          <button type="button" className="r-enlace" disabled={ocupado !== null} onClick={alLiberar}>
            Liberar
          </button>
        )}
      </div>
    </li>
  );
}

function FilaDeTurno({
  turno: t,
  nuevo,
  paraMover,
  conClave,
  rutas,
  llave,
  ocupado,
  actuar,
}: {
  turno: Turno;
  nuevo: boolean;
  // Cae en una ausencia y nadie dijo que se atiende igual: está también arriba, en «Hay que moverlos».
  paraMover: boolean;
  conClave: boolean;
  rutas: string;
  llave: string;
  ocupado: string | null;
  actuar: (marca: string, texto: string, ruta: string, cuerpo?: unknown, vuelta?: Vuelta, alLeer?: (quedo: DatosDeLaAgenda) => string) => Promise<void>;
}) {
  const delEstado = ESTADOS[t.estado] ?? { texto: t.estado, clase: "r-estado-neutro", punto: "bg-(--r-neutro)" };
  // Un turno que se le ofreció a la lista de espera y todavía nadie tomó: no es una reserva que espera la seña.
  const ofrecido = t.estado === "retenida" && !!t.de_la_lista_de_espera;
  // Ya pagó la seña y falta que conteste la agenda del negocio, si usa la de otro sistema.
  const faltaConfirmar = t.estado === "retenida" && t.sena_pagada;
  const estado = faltaConfirmar
    ? { ...delEstado, texto: "Falta confirmar" }
    : ofrecido
      ? { ...delEstado, texto: "Guardado para la lista de espera" }
      : t.estado === "retenida" && t.sena > 0
        ? { ...delEstado, texto: `Espera la seña de ${pesos(t.sena)}` }
        : delEstado;
  const laSena = sena(t);
  const id = t.reserva_id;
  const ruta = id ? rutas + encodeURIComponent(id) : "";
  const puedeMarcar = conClave && id && t.estado === "confirmada" && t.termino;
  const puedeCancelar = conClave && id && (t.estado === "confirmada" || t.estado === "retenida") && !t.termino;
  const cancelada = t.estado === "cancelada" || t.estado === "conflicto";
  const vuelta = { texto: "Deshacer", ruta: `${ruta}/asistencia/deshacer`, listo: DESHECHO };
  const marcar = (estado: "asistio" | "ausente", texto: string) =>
    void actuar(`${id}-${estado}`, texto, `${ruta}/asistencia`, { estado }, vuelta);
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
          {t.es_feriado && <span className="r-estado r-estado-sena">Es feriado</span>}
          {paraMover && <span className="r-estado r-estado-sena">Hay que moverlo</span>}
          {t.para_revisar && <span className="r-estado r-estado-sena">Revisá tu agenda</span>}
          {t.de_la_lista_de_espera && !ofrecido && <span className="r-estado r-estado-marca">Lista de espera</span>}
        </div>
        {t.se_puede_deshacer && id && (
          <button
            type="button"
            className="r-enlace mt-1 text-[15px]"
            disabled={ocupado !== null}
            onClick={() => void actuar(`${id}-deshacer`, DESHECHO, vuelta.ruta)}
          >
            Deshacer
          </button>
        )}
        {/* Recordar es del dueño: solo con su link, no con la clave del panel. */}
        {llave && id && t.se_puede_recordar && <Recordar ruta={ruta} llave={llave} abierto={t.recordatorio_abierto} />}
        {/* Ver el teléfono, también: de a un turno y solo cuando lo pide. */}
        {llave && id && t.se_puede_llamar && <VerTelefono ruta={ruta} llave={llave} />}
        {t.ejemplo_de_recordatorio && (
          <a
            href={t.ejemplo_de_recordatorio}
            target="_blank"
            rel="noopener noreferrer"
            className={`${BOTON_SECUNDARIO} mt-2.5`}
          >
            Recordar por WhatsApp
          </a>
        )}
        {(puedeMarcar || puedeCancelar) && (
          // Las acciones, plegadas: la agenda queda limpia y se abren solo para el turno que hace falta.
          <details className="mt-1">
            <summary className="r-enlace cursor-pointer text-[15px]">{puedeMarcar ? "¿Vino o faltó?" : "Más opciones"}</summary>
            <div className="mt-1 flex flex-wrap gap-2 pb-1">
              {puedeMarcar && (
                <>
                  <button
                    type="button"
                    disabled={ocupado !== null}
                    className={`${BOTON_PRINCIPAL} w-auto flex-1`}
                    onClick={() => marcar("asistio", "Listo: quedó que vino.")}
                  >
                    Vino
                  </button>
                  <button
                    type="button"
                    disabled={ocupado !== null}
                    className={`${BOTON_SECUNDARIO} w-auto flex-1`}
                    onClick={() => marcar("ausente", "Listo: quedó que faltó.")}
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
                      void actuar(`${id}-cancelar`, "Turno cancelado.", `${ruta}/cancelacion`, undefined, undefined, (quedo) =>
                        quedo.devoluciones?.some((d) => d.reserva_id === id) ? " Falta devolver la seña: quedó anotada arriba." : "",
                      );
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

// Un formulario que se abre en otra pestaña, y no un pedido de la página: la API responde con la redirección a WhatsApp, y
// el teléfono y el nombre van solo ahí. La página no los lee nunca. La llave va en el cuerpo, no en la dirección.
function Recordar({ ruta, llave, abierto }: { ruta: string; llave: string; abierto?: string | null }) {
  return (
    <form
      method="post"
      action={`${API_RESERVAS}/api/reservas${ruta}/recordatorio`}
      target="_blank"
      rel="noopener noreferrer"
      className="mt-2.5"
    >
      <input type="hidden" name="llave" value={llave} />
      <button type="submit" className={BOTON_SECUNDARIO}>
        {abierto ? "Recordar de nuevo" : "Recordar por WhatsApp"}
      </button>
      {abierto && <p className="mt-1 text-[14px] text-(--r-texto-2)">Abriste el recordatorio el {abierto}.</p>}
    </form>
  );
}

// «Avisar por WhatsApp»: cuando el que no puede atender es el negocio. Igual que «Recordar»: un formulario que se abre en
// otra pestaña; la API responde con la redirección a WhatsApp, con el mensaje ya escrito y un link de ese turno solo para
// que la persona lo pase a otro horario o lo cancele. La página no lee ni el teléfono ni ese link. No se manda solo: lo
// manda el dueño, de a un turno.
function AvisarElCambio({ ruta, llave, avisado }: { ruta: string; llave: string; avisado: boolean }) {
  return (
    <form method="post" action={`${API_RESERVAS}/api/reservas${ruta}/aviso-de-cambio`} target="_blank" rel="noopener noreferrer" className="mt-2.5">
      <input type="hidden" name="llave" value={llave} />
      <button type="submit" className={BOTON_SECUNDARIO}>
        {avisado ? "Avisar de nuevo" : "Avisar por WhatsApp"}
      </button>
      <p className="mt-1 text-[14px] leading-snug text-(--r-texto-2)">
        {avisado
          ? "Ya le armaste el aviso y todavía no eligió. Si avisás de nuevo, el link anterior deja de andar."
          : "Se abre WhatsApp con el mensaje escrito y un link para que elija otro horario o cancele. Lo mandás vos."}
      </p>
    </form>
  );
}

// Las señas para devolver: canceló el negocio, la persona canceló con el link del aviso, o entró un pago de más por el
// link de antes de mover el turno. Aparecé no mueve plata: el dueño la devuelve desde su Mercado Pago y acá la marca.
type Devolucion = {
  pago_id: string;
  reserva_id: string;
  monto: number;
  texto: string;
  por_que?: string;
  dia: string;
  hora: string;
  servicio: string;
  inicial: string;
};

function SenasParaDevolver({
  devoluciones,
  ocupado,
  alMarcar,
}: {
  devoluciones: Devolucion[];
  ocupado: string | null;
  alMarcar?: (d: Devolucion) => void;
}) {
  if (!devoluciones.length) return null;
  return (
    <section aria-labelledby="senas-para-devolver" className="mb-4 rounded-2xl border border-[#f3d27a] bg-(--r-sena-fondo) px-4 py-4">
      <h2 id="senas-para-devolver" className="text-[18px] font-bold text-(--r-sena)">
        {devoluciones.length === 1 ? "Una seña para devolver" : `${devoluciones.length} señas para devolver`}
      </h2>
      <p className="mt-1 text-[15px] leading-snug text-(--r-sena)">
        La devolución la hacés vos, desde tu Mercado Pago; acá solo la marcás.
      </p>
      <ul className="mt-3 grid gap-2">
        {devoluciones.map((d) => (
          <li key={d.pago_id} className="rounded-xl border border-(--r-borde) bg-white px-3.5 py-3">
            <p className="text-[17px] leading-snug font-semibold">{d.texto}</p>
            <p className="mt-0.5 text-[14px] text-(--r-texto-2)">
              {d.servicio} · {conMayuscula(diaConNombre(d.dia))}, {d.hora}
              {d.inicial && ` · ${d.inicial}`}
            </p>
            {d.por_que && <p className="mt-0.5 text-[15px] leading-snug">{d.por_que}</p>}
            {alMarcar && (
              <button type="button" className={`${BOTON_SECUNDARIO} mt-2.5`} disabled={ocupado !== null} onClick={() => alMarcar(d)}>
                {ocupado === `${d.pago_id}-devuelta` ? "Marcando…" : "Ya la devolví"}
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

// --- «Ver teléfono» ---
// El teléfono de la persona no viene en la agenda ni va en los mails: el dueño lo pide de a un turno, con la llave de su
// link (la clave del panel no alcanza). Queda solo en la memoria de esta página, nunca en el navegador, y se oculta solo
// al minuto: la agenda suele quedar abierta en el mostrador.
const TELEFONO_A_LA_VISTA_MS = 60_000;

function useTelefono(llave: string) {
  const [telefono, setTelefono] = useState<string | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [pidiendo, setPidiendo] = useState(false);
  const reloj = useRef<number | null>(null);
  const pedido = useRef(0);

  const ocultar = useCallback(() => {
    pedido.current++; // una respuesta que todavía viaja ya no se muestra
    if (reloj.current !== null) window.clearTimeout(reloj.current);
    reloj.current = null;
    setTelefono(null);
    setFalla(null);
  }, []);

  // Con otra llave (o al irse de la página) lo que se veía se olvida.
  useEffect(() => ocultar, [llave, ocultar]);

  async function ver(ruta: string) {
    ocultar();
    const este = pedido.current;
    setPidiendo(true);
    try {
      const r = await pedir(`${ruta}/telefono`, { llave, clave: "" }, "POST");
      const { telefono: numero } = (await r.json()) as { telefono: string };
      if (este !== pedido.current) return;
      setTelefono(numero);
      reloj.current = window.setTimeout(ocultar, TELEFONO_A_LA_VISTA_MS);
    } catch (e) {
      if (este === pedido.current) setFalla((e as Error).message);
    } finally {
      setPidiendo(false);
    }
  }

  return { telefono, falla, pidiendo, ver, ocultar };
}

function TelefonoALaVista({ telefono, ocultar }: { telefono: string; ocultar: () => void }) {
  // Para llamar con un toque, solo con lo que es número: lo que escribió la persona se muestra como texto.
  const paraLlamar = telefono.replace(/[^+\d]/g, "");
  return (
    <p className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[16px]" role="status">
      <span className="text-(--r-texto-2)">Teléfono:</span>
      {paraLlamar.length >= 6 ? (
        <a className="r-enlace font-semibold" href={`tel:${paraLlamar}`}>
          {telefono}
        </a>
      ) : (
        <strong>{telefono}</strong>
      )}
      <button type="button" className="r-enlace text-[15px]" onClick={ocultar}>
        Ocultar
      </button>
    </p>
  );
}

function VerTelefono({ ruta, llave }: { ruta: string; llave: string }) {
  const { telefono, falla, pidiendo, ver, ocultar } = useTelefono(llave);
  if (telefono) return <TelefonoALaVista telefono={telefono} ocultar={ocultar} />;
  return (
    <div className="mt-1">
      <button type="button" className="r-enlace text-[15px]" disabled={pidiendo} onClick={() => void ver(ruta)}>
        {pidiendo ? "Buscando…" : "Ver teléfono"}
      </button>
      {falla && <p className="mt-1 text-[14px] text-(--r-error)" role="alert">{falla}</p>}
    </div>
  );
}

// El mail de un turno trae el número de reserva y no el teléfono. Con ese número se lo busca acá, también si el turno
// ya no está en la lista (uno cancelado, o una seña que entró sin turno).
function BuscarTelefono({ rutas, llave }: { rutas: string; llave: string }) {
  const [numero, setNumero] = useState("");
  const { telefono, falla, pidiendo, ver, ocultar } = useTelefono(llave);
  const [mal, setMal] = useState(false);
  return (
    <section className="mt-8" aria-label="Buscar el teléfono de un turno">
      <details className="r-tarjeta px-5 py-1">
        <summary className="r-enlace cursor-pointer">Buscar el teléfono de un turno</summary>
        <form
          className="pt-2 pb-4"
          onSubmit={(e) => {
            e.preventDefault();
            const limpio = numero.trim();
            if (!FORMA_ID.test(limpio)) {
              ocultar();
              setMal(true);
              return;
            }
            setMal(false);
            void ver(rutas + encodeURIComponent(limpio));
          }}
        >
          <p className="text-[14px] leading-snug text-(--r-texto-2)">
            El teléfono no va en los mails. Copiá el número de reserva del mail del turno y lo ves acá. En los turnos de
            la lista, tocá «Ver teléfono».
          </p>
          <label className={`${ETIQUETA} mt-3`}>
            Número de reserva
            <input
              className={CAMPO}
              value={numero}
              onChange={(e) => setNumero(e.target.value)}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              inputMode="text"
            />
          </label>
          <button type="submit" className={`${BOTON_SECUNDARIO} mt-3`} disabled={pidiendo || !numero.trim()}>
            {pidiendo ? "Buscando…" : "Ver teléfono"}
          </button>
          {mal && (
            <p className="mt-2 text-[14px] text-(--r-error)" role="alert">
              Ese número de reserva no es válido: copialo entero del mail, sin espacios.
            </p>
          )}
          {falla && <p className="mt-2 text-[14px] text-(--r-error)" role="alert">{falla}</p>}
          {telefono && <TelefonoALaVista telefono={telefono} ocultar={ocultar} />}
        </form>
      </details>
    </section>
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
