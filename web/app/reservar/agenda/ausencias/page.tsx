"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { API_RESERVAS, FORMA_ID, nadaSiSeMuda } from "../../_lib/api";
import { IconoAlerta, IconoVolver } from "../../_lib/iconos";
import { Avisos, bajarA, BOTON_SECUNDARIO, Cargando, Falla, Marco, Mensaje } from "../../_lib/ui";
import { FormularioDeAusencia, type Ausencia, type DatosDeAusencia, type VistaPrevia } from "./formulario";
import { ListaDeAusencias } from "./lista";
import { cuantosTurnos, HayQueMoverlos, type Eleccion, type TurnoAfectado } from "./turnos";

// «No atiendo»: /reservar/agenda/ausencias/?n=ID#k=LLAVE. Cuándo no atiende el negocio o un profesional: días enteros o
// unas horas, de una vez o repetido, con el resumen y los turnos ya dados antes de guardar; la lista de las que vienen
// (Editar, Acortar, Borrar) y los turnos que hay que mover. La API es api/app/reservas/ausencias.py.
// Cargar, cambiar o borrar una ausencia nunca cancela ni mueve un turno, y no le avisa a nadie.
// Se abre solo con el link privado del dueño: la llave va después de «#», que no viaja en la dirección, se manda solo en
// X-Agenda y no se guarda en ningún lado. La clave del panel acá no entra: el rótulo es del dueño.
export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Cargando…" />}>
      <NoAtiendo />
    </Suspense>
  );
}

// Ausencias, en api/app/reservas/ausencias.py.
type Datos = {
  negocio_id: string;
  negocio: string;
  demo: boolean;
  hoy: string;
  rotulos: { id: string; nombre: string }[];
  profesionales: { recurso_id: string; nombre: string }[];
  ausencias: Ausencia[];
  pendientes: TurnoAfectado[];
  avisos: string[];
};

const LINK_VIEJO = "Este link ya no anda: puede que lo hayan cambiado. Pedile el nuevo a Aparecé.";

class FallaDeAusencias extends Error {
  constructor(
    public estado: number,
    mensaje: string,
  ) {
    super(mensaje);
  }
}

async function pedir(ruta: string, llave: string, metodo: "GET" | "POST" | "PUT" = "GET", cuerpo?: unknown) {
  await nadaSiSeMuda();
  const encabezados: Record<string, string> = { "X-Agenda": llave };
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
    throw new FallaDeAusencias(0, "No pudimos conectarnos. Revisá la conexión y probá de nuevo.");
  }
  if (!r.ok) {
    let mensaje = "No pudimos completar el pedido. Probá de nuevo en un minuto.";
    try {
      const datos = await r.json();
      if (typeof datos?.detail === "string") mensaje = datos.detail;
    } catch {
      // sin cuerpo legible
    }
    throw new FallaDeAusencias(r.status, mensaje);
  }
  return r;
}

// La llave del link: «#k=» y 43 letras, números, «-» o «_». Nada más del fragmento.
function llaveDelLink(): string {
  const m = /^#k=([A-Za-z0-9_-]{43})$/.exec(window.location.hash);
  return m ? m[1] : "";
}

// --- Pantalla ---

function NoAtiendo() {
  const negocioId = useSearchParams().get("n") ?? "";
  const [llave, setLlave] = useState("");
  const [lista, setLista] = useState(false);
  const [datos, setDatos] = useState<Datos | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  // El link ya no anda: se dice y no se muestra nada más.
  const [vencido, setVencido] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState<string | null>(null);
  const [lento, setLento] = useState(false);
  const [editando, setEditando] = useState<Ausencia | null>(null);
  // Cada vez que se guarda o se deja de editar, el formulario empieza de cero.
  const [vuelta, setVuelta] = useState(0);
  const resultado = useRef<HTMLDivElement>(null);
  const formulario = useRef<HTMLDivElement>(null);
  // Solo vale la respuesta del último pedido de lectura.
  const ultimo = useRef(0);

  useEffect(() => {
    setLlave(llaveDelLink());
    setLista(true);
    const alCambiar = () => {
      setVencido(false);
      setLlave(llaveDelLink());
    };
    window.addEventListener("hashchange", alCambiar);
    return () => window.removeEventListener("hashchange", alCambiar);
  }, []);

  const sinPermiso = useCallback(() => {
    setDatos(null);
    setLlave("");
    setVencido(true);
  }, []);

  const cargar = useCallback(async (): Promise<Datos | undefined> => {
    if (!FORMA_ID.test(negocioId) || !llave) return;
    const este = ++ultimo.current;
    try {
      const r = await pedir(`/negocios/${encodeURIComponent(negocioId)}/agenda/ausencias`, llave);
      const leidos = (await r.json()) as Datos;
      if (este !== ultimo.current) return;
      setDatos(leidos);
      setFalla(null);
      return leidos;
    } catch (e) {
      if (este !== ultimo.current) return;
      const f = e as FallaDeAusencias;
      if (f.estado === 401) sinPermiso();
      else if (f.estado === 404) setFalla("No encontramos ese negocio. Revisá que el link esté completo.");
      else setFalla(f.message);
    }
  }, [negocioId, llave, sinPermiso]);

  useEffect(() => {
    if (datos || falla || !llave) return setLento(false);
    const t = window.setTimeout(() => setLento(true), 3000);
    return () => window.clearTimeout(t);
  }, [datos, falla, llave]);

  useEffect(() => {
    if (!lista) return;
    if (!FORMA_ID.test(negocioId)) {
      setFalla("Al link le falta el negocio.");
      return;
    }
    void cargar();
  }, [lista, negocioId, cargar]);

  const ruta = `/negocios/${encodeURIComponent(negocioId)}/agenda`;

  // Lo que se estaba editando de esa ausencia ya no vale. Lo escrito para otra, o para una nueva, queda.
  const dejarDeEditar = (id: string) => {
    if (editando?.id !== id) return;
    setEditando(null);
    setVuelta((v) => v + 1);
  };

  // Un cambio: la API responde cómo quedó todo. Devuelve la falla, o null si salió bien o si ya se dijo arriba.
  async function cambiar(
    marca: string,
    listo: (quedo: Datos) => string,
    donde: string,
    metodo: "POST" | "PUT",
    cuerpo?: unknown,
    // La ausencia que se estaba viendo, si es un cambio sobre una.
    vista?: Ausencia,
  ): Promise<string | null> {
    setOcupado(marca);
    setAviso(null);
    setFalla(null);
    try {
      const r = await pedir(donde, llave, metodo, cuerpo ?? {});
      ultimo.current++;
      const quedo = (await r.json()) as Datos;
      setDatos(quedo);
      setAviso(listo(quedo));
      // El resultado, y lo que avise la API, se ve arriba.
      window.setTimeout(() => bajarA(resultado.current), 0);
      return null;
    } catch (e) {
      const f = e as FallaDeAusencias;
      if (f.estado === 401) sinPermiso();
      if (vista && (f.estado === 409 || f.estado === 404)) {
        // Puede que la hayan cambiado o borrado en otro lado: se vuelve a leer y se muestra cómo quedó.
        const hoy = await cargar();
        if (hoy && hoy.ausencias.find((a) => a.id === vista.id)?.huella !== vista.huella) {
          dejarDeEditar(vista.id);
          setFalla(f.message);
          window.setTimeout(() => bajarA(resultado.current), 0);
          return null; // ya se dijo arriba
        }
      }
      return f.message;
    } finally {
      setOcupado(null);
    }
  }

  async function verAntes(cuerpo: DatosDeAusencia): Promise<VistaPrevia | string> {
    const donde = editando ? `${ruta}/ausencias/${encodeURIComponent(editando.id)}/vista` : `${ruta}/ausencias/vista`;
    try {
      return (await (await pedir(donde, llave, "POST", cuerpo)).json()) as VistaPrevia;
    } catch (e) {
      const f = e as FallaDeAusencias;
      if (f.estado === 401) sinPermiso();
      return f.message;
    }
  }

  const paraMover = (quedo: Datos) =>
    quedo.pendientes.length
      ? ` Tenés ${cuantosTurnos(quedo.pendientes.length)} para mover: ${quedo.pendientes.length === 1 ? "está" : "están"} acá arriba y en tu agenda.`
      : "";

  async function guardar(cuerpo: DatosDeAusencia, turnos: Eleccion[]): Promise<string | null> {
    const noSalio = editando
      ? await cambiar("guardar", (q) => `Listo: quedó cambiada.${paraMover(q)}`, `${ruta}/ausencias/${encodeURIComponent(editando.id)}`, "PUT", { ...cuerpo, turnos, huella: editando.huella }, editando)
      : await cambiar("guardar", (q) => `Listo: quedó cargada. Esos horarios ya no se ofrecen.${paraMover(q)}`, `${ruta}/ausencias`, "POST", { ...cuerpo, turnos });
    if (!noSalio) {
      setEditando(null);
      setVuelta((v) => v + 1);
    }
    return noSalio;
  }

  // Desde los pendientes: vale al instante. Si falla, se dice arriba.
  async function elegir(turno: TurnoAfectado, eleccion: Eleccion) {
    const quien = turno.otros.find((o) => o.recurso_id === eleccion.recurso_id)?.nombre ?? "otro profesional";
    const listo =
      eleccion.eleccion === "otro"
        ? `Listo: el turno de las ${turno.hora} lo atiende ${quien}. A la persona no le llega ningún aviso: avisale vos.`
        : `Listo: el turno de las ${turno.hora} lo atendés igual.`;
    const noSalio = await cambiar(turno.reserva_id, () => listo, `${ruta}/reservas/${encodeURIComponent(turno.reserva_id)}/ausencia`, "POST", eleccion);
    if (noSalio) {
      setFalla(noSalio);
      window.scrollTo({ top: 0 });
    }
  }

  if (!lista) return <Cargando texto="Cargando…" />;
  if (FORMA_ID.test(negocioId) && (!llave || vencido)) {
    return (
      <Marco>
        <div className="r-tarjeta px-5 py-6">
          <p className="r-estado r-estado-marca">No atiendo</p>
          <h1 className="titular mt-2 text-[26px] leading-tight font-bold">Cuándo no atendés</h1>
          <p className="mt-3 text-[16px] leading-relaxed text-(--r-texto-2)">
            Para cargar los días o las horas en que no atendés, abrí el link privado que te pasó Aparecé y tocá «No
            atiendo» desde tu agenda.
          </p>
          <Falla texto={vencido ? LINK_VIEJO : null} />
        </div>
      </Marco>
    );
  }
  if (!datos) {
    return falla ? (
      <Mensaje titulo="No pudimos abrir «No atiendo»" texto={falla} tono="error">
        {FORMA_ID.test(negocioId) && (
          <button type="button" className={`${BOTON_SECUNDARIO} mt-5`} onClick={() => void cargar()}>
            Probar de nuevo
          </button>
        )}
      </Mensaje>
    ) : (
      <Cargando texto="Cargando…" lento={lento} que="tus ausencias" filas={2} />
    );
  }

  return (
    <Marco>
      <Avisos demo={datos.demo} avisos={[]} />
      <header className="r-tarjeta mb-4 px-5 pt-5 pb-2">
        <p className="r-estado r-estado-marca">No atiendo</p>
        <h1 className="titular mt-2 text-[26px] leading-[1.1] font-bold break-words sm:text-[34px]">{datos.negocio}</h1>
        <a className="r-enlace" href={`/reservar/agenda/?n=${encodeURIComponent(datos.negocio_id)}#k=${llave}`}>
          <IconoVolver className="size-4" />
          Volver a la agenda
        </a>
      </header>

      <div ref={resultado} className={datos.demo ? "scroll-mt-28" : "scroll-mt-4"}>
        <Falla texto={falla} />
        {aviso && (
          <p role="status" className="r-aviso r-aparecer mb-4 bg-(--r-ok-fondo) text-(--r-ok)">
            {aviso}
          </p>
        )}
        {datos.avisos.map((a) => (
          <p key={a} role="alert" className="r-aviso r-aparecer mb-4 flex items-start gap-2 border border-[#f3d27a] bg-(--r-sena-fondo) font-semibold text-(--r-sena)">
            <IconoAlerta className="mt-0.5 size-5" />
            <span>{a}</span>
          </p>
        ))}
      </div>

      <HayQueMoverlos turnos={datos.pendientes} ocupado={ocupado !== null} alElegir={(t, e) => void elegir(t, e)} />

      <div ref={formulario} className={datos.demo ? "scroll-mt-28" : "scroll-mt-4"}>
        <FormularioDeAusencia
          key={`${editando?.id ?? "nueva"}-${vuelta}`}
          hoy={datos.hoy}
          profesionales={datos.profesionales}
          rotulos={datos.rotulos}
          editando={editando}
          ocupado={ocupado !== null}
          verAntes={verAntes}
          guardar={guardar}
          alCerrar={() => {
            setEditando(null);
            setVuelta((v) => v + 1);
          }}
        />
      </div>

      <ListaDeAusencias
        ausencias={datos.ausencias}
        rotulos={datos.rotulos}
        ocupado={ocupado !== null}
        editando={editando?.id ?? null}
        alEditar={(a) => {
          setAviso(null);
          setEditando(a);
          window.setTimeout(() => bajarA(formulario.current), 0);
        }}
        acortar={async (a, hasta) => {
          const noSalio = await cambiar(a.id, () => "Listo: quedó más corta. Lo que se abrió vuelve a ofrecerse.", `${ruta}/ausencias/${encodeURIComponent(a.id)}/acortar`, "POST", { hasta, huella: a.huella }, a);
          if (!noSalio) dejarDeEditar(a.id);
          return noSalio;
        }}
        borrar={async (a) => {
          const noSalio = await cambiar(a.id, () => "Listo: la borraste. Esos horarios vuelven a ofrecerse.", `${ruta}/ausencias/${encodeURIComponent(a.id)}/baja`, "POST");
          if (!noSalio) dejarDeEditar(a.id);
          return noSalio;
        }}
      />
    </Marco>
  );
}
