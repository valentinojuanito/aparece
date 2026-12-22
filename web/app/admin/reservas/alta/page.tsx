"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { conDemora } from "../../../reservar/_lib/api";
import {
  AvisoLento,
  BOTON_PRINCIPAL,
  BOTON_SECUNDARIO,
  CAMPO,
  Cargando,
  ETIQUETA,
  Falla,
  Marco,
} from "../../../reservar/_lib/ui";
import {
  claveGuardada,
  borradorGuardado,
  deLaFicha,
  FallaDelPanel,
  formularioVacio,
  guardarBorrador,
  guardarClave,
  loQueFalta,
  NEGOCIOS_DEMO,
  paraLaApi,
  pedir,
  type Ficha,
  type Formulario,
  type NegocioDelPanel,
} from "../_lib/panel";
import { FichaYPolitica } from "./ficha";
import { Listo } from "./listo";
import { PasoHorario, PasoNegocio, PasoServicios } from "./pasos";

// Alta y edición de un negocio real: /admin/reservas/alta/. La usa el equipo de Aparecé, con el dueño al lado.
// Todo pide la clave del panel, que va solo en X-Clave y queda solo en sessionStorage (../_lib/panel.ts).

const PASOS = 3;
const PEDIDO = "No pudimos completar el pedido. Probá de nuevo.";
type Vista =
  | { cual: "lista" }
  | { cual: "formulario"; paso: number }
  | { cual: "listo"; ficha: Ficha; nuevo: boolean }
  // La ficha de confianza y la política de un negocio (también de uno de demostración).
  | { cual: "ficha"; negocioId: string };

export default function Pagina() {
  const [clave, setClave] = useState<string | null>(null);
  const [avisoDeClave, setAvisoDeClave] = useState<string | null>(null);
  useEffect(() => setClave(claveGuardada()), []);

  const alFallar = useCallback((e: unknown): string => {
    const f = e as FallaDelPanel;
    if (f.estado === 401) {
      // La clave no era: se borra y se vuelve a pedir. Lo cargado queda en el borrador.
      guardarClave("");
      setClave("");
      setAvisoDeClave("La clave no es correcta.");
    }
    return f instanceof FallaDelPanel ? f.message : PEDIDO;
  }, []);

  if (clave === null) return <Cargando texto="Cargando…" />;
  if (!clave)
    return (
      <Entrada
        aviso={avisoDeClave}
        alEntrar={(c) => {
          guardarClave(c);
          setAvisoDeClave(null);
          setClave(c);
        }}
      />
    );
  return (
    <Panel
      clave={clave}
      alFallar={alFallar}
      alSalir={() => {
        guardarClave("");
        guardarBorrador(null);
        setClave("");
      }}
    />
  );
}

function Entrada({ aviso, alEntrar }: { aviso: string | null; alEntrar: (clave: string) => void }) {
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
        <h1 className="titular mt-2 text-[26px] leading-tight font-bold">Alta de negocios</h1>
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

function Panel({
  clave,
  alFallar,
  alSalir,
}: {
  clave: string;
  alFallar: (e: unknown) => string;
  alSalir: () => void;
}) {
  const [vista, setVista] = useState<Vista>({ cual: "lista" });
  const [negocios, setNegocios] = useState<NegocioDelPanel[] | null>(null);
  const [borrador, setBorrador] = useState<Formulario | null>(null);
  const [f, setF] = useState<Formulario>(formularioVacio);
  const [falla, setFalla] = useState<string | null>(null);
  const [lento, setLento] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const titulo = useRef<HTMLDivElement>(null);
  // Un segundo toque antes de que la pantalla se actualice no manda el alta dos veces.
  const enviando = useRef(false);

  const cargarLista = useCallback(async () => {
    setFalla(null);
    try {
      const r = await conDemora(pedir<{ negocios: NegocioDelPanel[] }>(clave, "/negocios"), setLento);
      setNegocios(r.negocios);
    } catch (e) {
      setFalla(alFallar(e));
    }
  }, [clave, alFallar]);

  useEffect(() => {
    setBorrador(borradorGuardado());
    void cargarLista();
  }, [cargarLista]);

  function ir(v: Vista) {
    setFalla(null);
    setVista(v);
    window.scrollTo(0, 0);
    // El foco va al título del paso nuevo, para el teclado y los lectores de pantalla.
    window.setTimeout(() => titulo.current?.focus(), 0);
  }

  function cambiar(cambio: Partial<Formulario>) {
    setFalla(null);
    setF((antes) => {
      const nuevo = { ...antes, ...cambio };
      guardarBorrador(nuevo);
      return nuevo;
    });
  }

  function empezar(con: Formulario) {
    setF(con);
    ir({ cual: "formulario", paso: 1 });
  }

  function volver() {
    setBorrador(borradorGuardado());
    ir({ cual: "lista" });
    void cargarLista();
  }

  async function abrir(id: string, donde: "editar" | "links") {
    setOcupado(true);
    setFalla(null);
    try {
      const ficha = await pedir<Ficha>(clave, `/negocios/${encodeURIComponent(id)}`);
      if (donde === "editar") empezar(deLaFicha(ficha));
      else ir({ cual: "listo", ficha, nuevo: false });
    } catch (e) {
      setFalla(alFallar(e));
    } finally {
      setOcupado(false);
    }
  }

  async function cambiarEstado(n: NegocioDelPanel) {
    const pregunta = n.activo
      ? `¿Desactivar ${n.nombre}? Deja de salir en la web y en los asistentes, y no toma turnos nuevos. Los que ya tiene siguen en su agenda.`
      : `¿Volver a activar ${n.nombre}? Vuelve a salir en la web y en los asistentes, y toma turnos.`;
    if (!window.confirm(pregunta)) return;
    setOcupado(true);
    setFalla(null);
    try {
      const ficha = await pedir<Ficha>(clave, `/negocios/${encodeURIComponent(n.negocio_id)}/estado`, "POST", {
        activo: !n.activo,
      });
      await cargarLista();
      if (ficha.avisos.length) window.alert(ficha.avisos.join("\n"));
    } catch (e) {
      setFalla(alFallar(e));
    } finally {
      setOcupado(false);
    }
  }

  const editar = (id: string) => pedir<Ficha>(clave, `/negocios/${encodeURIComponent(id)}`, "PUT", paraLaApi(f));

  // El id queda fijo antes de mandar: si la respuesta se pierde, el reintento lleva el mismo y la API devuelve el que ya
  // entró, en vez de crear otro con -2.
  async function darDeAlta(): Promise<Ficha> {
    const id =
      f.id ||
      (await pedir<{ negocio_id: string }>(clave, `/id-de-negocio?nombre=${encodeURIComponent(f.nombre.trim())}`)).negocio_id;
    cambiar({ id, idAMano: true });
    return pedir<Ficha>(clave, "/negocios", "POST", paraLaApi({ ...f, id }));
  }

  async function seguir(paso: number) {
    const falta = loQueFalta(f, paso);
    if (falta) return setFalla(falta);
    if (paso < PASOS) return ir({ cual: "formulario", paso: paso + 1 });
    if (enviando.current) return;
    enviando.current = true;
    setOcupado(true);
    setFalla(null);
    try {
      const ficha = await conDemora(f.editando ? editar(f.editando) : darDeAlta(), setLento);
      guardarBorrador(null);
      ir({ cual: "listo", ficha, nuevo: !f.editando });
    } catch (e) {
      setFalla(alFallar(e));
    } finally {
      enviando.current = false;
      setOcupado(false);
    }
  }

  if (vista.cual === "ficha")
    return <FichaYPolitica clave={clave} negocioId={vista.negocioId} alFallar={alFallar} alVolver={volver} />;

  if (vista.cual === "listo")
    return <Listo clave={clave} ficha={vista.ficha} nuevo={vista.nuevo} alFallar={alFallar} alVolver={volver} />;

  if (vista.cual === "formulario") {
    const { paso } = vista;
    return (
      <Marco
        barra={
          <div className="flex gap-2">
            <button
              type="button"
              className={`${BOTON_SECUNDARIO} w-auto`}
              disabled={ocupado}
              onClick={() => (paso === 1 ? volver() : ir({ cual: "formulario", paso: paso - 1 }))}
            >
              Volver
            </button>
            <button
              type="button"
              className={`${BOTON_PRINCIPAL} flex-1`}
              disabled={ocupado}
              onClick={() => void seguir(paso)}
            >
              {ocupado ? "Guardando…" : paso < PASOS ? "Seguir" : f.editando ? "Guardar los cambios" : "Dar de alta"}
            </button>
          </div>
        }
      >
        <div ref={titulo} tabIndex={-1} className="outline-none">
          {paso === 1 && <PasoNegocio f={f} cambiar={cambiar} clave={clave} />}
          {paso === 2 && <PasoServicios f={f} cambiar={cambiar} />}
          {paso === 3 && <PasoHorario f={f} cambiar={cambiar} />}
        </div>
        <Falla texto={falla} />
        <AvisoLento lento={lento} />
      </Marco>
    );
  }

  return (
    <Marco>
      <header className="r-tarjeta mb-4 px-5 py-5">
        <p className="r-estado r-estado-marca">Equipo de Aparecé</p>
        <h1 className="titular mt-2 text-[26px] leading-tight font-bold">Negocios con reservas</h1>
        <button type="button" className={`${BOTON_PRINCIPAL} mt-4`} onClick={() => empezar(formularioVacio())}>
          Dar de alta un negocio
        </button>
        {borrador && (
          <button type="button" className={`${BOTON_SECUNDARIO} mt-2`} onClick={() => empezar(borrador)}>
            Seguir con lo que quedó a medias{borrador.nombre ? `: ${borrador.nombre}` : ""}
          </button>
        )}
      </header>
      <Falla texto={falla} accion={{ texto: "Probar de nuevo", alTocar: () => void cargarLista() }} />
      <AvisoLento lento={lento} />
      {negocios === null && !falla && (
        <p role="status" className="text-[15px] text-(--r-texto-2)">
          Cargando los negocios…
        </p>
      )}
      {negocios?.length === 0 && (
        <p className="text-[15px] text-(--r-texto-2)">Todavía no hay ninguno. El primero tarda unos 10 minutos.</p>
      )}
      <ul className="mt-4 grid gap-3">
        {negocios?.map((n) => (
          <li key={n.negocio_id} className="r-tarjeta px-5 py-4">
            <h2 className="text-[18px] leading-snug font-bold break-words">{n.nombre}</h2>
            <p className="text-[14px] break-all text-(--r-texto-2)">
              {n.zona} · {n.negocio_id}
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              <span className={`r-estado ${n.activo ? "r-estado-ok" : "r-estado-neutro"}`}>
                {n.activo ? "Activo" : "Desactivado"}
              </span>
              <span className={`r-estado ${n.mp_conectado ? "r-estado-ok" : "r-estado-sena"}`}>
                {n.mp_conectado ? "Mercado Pago conectado" : "Sin Mercado Pago"}
              </span>
              {n.prueba && <span className="r-estado r-estado-neutro">De prueba</span>}
            </div>
            <div className="mt-2 flex flex-wrap gap-x-5">
              <button type="button" className="r-enlace" disabled={ocupado} onClick={() => void abrir(n.negocio_id, "editar")}>
                Editar
              </button>
              <button
                type="button"
                className="r-enlace"
                disabled={ocupado}
                onClick={() => ir({ cual: "ficha", negocioId: n.negocio_id })}
              >
                Ficha y política
              </button>
              <button type="button" className="r-enlace" disabled={ocupado} onClick={() => void abrir(n.negocio_id, "links")}>
                Sus links
              </button>
              <button type="button" className="r-enlace" disabled={ocupado} onClick={() => void cambiarEstado(n)}>
                {n.activo ? "Desactivar" : "Activar"}
              </button>
            </div>
          </li>
        ))}
      </ul>
      <section aria-labelledby="demos" className="r-tarjeta mt-4 px-5 py-4">
        <h2 id="demos" className="text-[16px] font-bold">
          Negocios de demostración
        </h2>
        <p className="text-[14px] leading-snug text-(--r-texto-2)">
          No se editan acá, pero su ficha y su política sí se cargan, para mostrar cómo quedan.
        </p>
        <div className="mt-1 flex flex-wrap gap-x-5">
          {NEGOCIOS_DEMO.map((n) => (
            <button
              key={n.negocio_id}
              type="button"
              className="r-enlace"
              disabled={ocupado}
              onClick={() => ir({ cual: "ficha", negocioId: n.negocio_id })}
            >
              Ficha de {n.nombre}
            </button>
          ))}
        </div>
      </section>
      <button type="button" className="r-enlace mt-6" onClick={alSalir}>
        Salir
      </button>
    </Marco>
  );
}
