"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import {
  apiReservas,
  conDemora,
  cuando,
  diaLargo,
  entreDias,
  duracion,
  ErrorApi,
  linkParaReservar,
  pesos,
  viaDeLaDireccion,
  type ConListaDeEspera,
  type FiltrosDeBusqueda,
  type FiltrosDelBuscador,
  type OpcionDeTurno,
  type Sugerencia,
  type TurnosEncontrados,
  type Via,
} from "../_lib/api";
import { IconoCheck, IconoInfo, IconoReloj, IconoSeguir, IconoUbicacion } from "../_lib/iconos";
import {
  AvisoLento,
  Avisos,
  AYUDA,
  bajarA,
  BOTON_PRINCIPAL,
  BOTON_SECUNDARIO,
  CAMPO,
  Cargando,
  Esqueleto,
  ETIQUETA,
  Falla,
  Marco,
} from "../_lib/ui";
import { AvisameSiSeLibera, type DatosDeContacto } from "../avisame";

// El buscador entre negocios: la persona dice qué busca, dónde, cuándo y hasta cuánto, y ve opciones de varios negocios
// para comparar. Acá no se retiene ni se reserva nada: cada horario lleva a /reservar del negocio, con el servicio y
// el horario ya elegidos. Los filtros van en el cuerpo del pedido (lo que se escribe no queda en ninguna dirección) y
// nada se guarda en el navegador. Los horarios y los precios son los que devuelve la API: la página no calcula ninguno.

export default function Pagina() {
  return (
    <Suspense fallback={<Cargando texto="Cargando el buscador…" />}>
      <Buscar />
    </Suspense>
  );
}

// Lo que está elegido en el formulario. «donde»: "" (en cualquier lado), "cerca" (con la ubicación del teléfono) o el
// lugar como lo entiende la API: «Palermo, Ciudad de Buenos Aires» o «La Plata».
type Formulario = {
  que: string;
  categoria: string;
  donde: string;
  radio: number;
  desde: string;
  hasta: string;
  franja: string;
  precio: string;
};

const VACIO: Formulario = {
  que: "",
  categoria: "",
  donde: "",
  radio: 5,
  desde: "",
  hasta: "",
  franja: "",
  precio: "",
};
const CERCA = "cerca";
const RADIOS = [1, 2, 3, 5, 8, 10, 15];
// Si la API tarda en mandar sus listas, las franjas ya están: son tres y no cambian.
const FRANJAS = [
  { id: "manana", nombre: "A la mañana" },
  { id: "tarde", nombre: "A la tarde" },
  { id: "noche", nombre: "Después de las 18" },
];

// El precio máximo, en pesos enteros: sin signos ni puntos, y sin los centavos de un precio pegado («$ 40.000,00» son
// 40000, no 4000000). Como mucho 9 dígitos, que es el máximo de la API.
const soloPesos = (texto: string) =>
  texto
    .trim()
    .replace(/[.,]\d{1,2}$/, "")
    .replace(/\D/g, "")
    .slice(0, 9);

type Punto = { lat: number; lng: number };

// La ubicación del teléfono, redondeada a tres decimales (unos 100 metros): alcanza para calcular la distancia a cada
// negocio. Se usa en el pedido y queda solo en la memoria de la página.
function dondeEstoy(): Promise<Punto> {
  return new Promise((resolver, rechazar) => {
    if (!("geolocation" in navigator)) return rechazar(new Error("sin geolocalización"));
    navigator.geolocation.getCurrentPosition(
      (p) =>
        resolver({
          lat: Math.round(p.coords.latitude * 1000) / 1000,
          lng: Math.round(p.coords.longitude * 1000) / 1000,
        }),
      () => rechazar(new Error("sin permiso")),
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 },
    );
  });
}

function Buscar() {
  // De qué link llegó (QR, Instagram…): solo para contar, como en /reservar. Es lo único que se lee de la dirección.
  const via = viaDeLaDireccion(useSearchParams().get("via"));

  const [listas, setListas] = useState<FiltrosDelBuscador | null>(null);
  const [f, setF] = useState<Formulario>(VACIO);
  const [punto, setPunto] = useState<Punto | null>(null);
  const [ubicando, setUbicando] = useState(false);
  const [buscando, setBuscando] = useState(false);
  const [lento, setLento] = useState(false);
  const [falla, setFalla] = useState<string | null>(null);
  const [resultado, setResultado] = useState<TurnosEncontrados | null>(null);
  // Lo que se escribe para la lista de espera vale para todos los negocios de la página.
  const [datos, setDatos] = useState<DatosDeContacto>({
    nombre: "",
    telefono: "",
    email: "",
  });

  // Cada búsqueda lleva un número: una respuesta que llega tarde no pisa a la de la búsqueda siguiente.
  const pedido = useRef(0);
  const resultados = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let vivo = true;
    // Si no llegan, la página busca igual: quedan «En cualquier lado» y «Cerca de mí».
    apiReservas
      .filtrosDelBuscador()
      .then((l) => vivo && setListas(l))
      .catch(() => undefined);
    return () => {
      vivo = false;
    };
  }, []);

  const cambiar = (cambios: Partial<Formulario>) => setF((antes) => ({ ...antes, ...cambios }));

  async function buscar(form: Formulario, desdeDonde: Punto | null = punto) {
    const que = form.que.trim();
    if (!que && !form.categoria) {
      setFalla("Escribí qué servicio buscás o elegí un rubro.");
      return;
    }
    if (form.desde && form.hasta && form.hasta < form.desde) {
      setFalla("«Hasta» no puede ser anterior a «Desde».");
      return;
    }
    const numero = ++pedido.current;
    const vigente = () => numero === pedido.current;
    setFalla(null);
    let lugar = desdeDonde;
    if (form.donde === CERCA && !lugar) {
      setUbicando(true);
      try {
        lugar = await dondeEstoy();
        if (vigente()) setPunto(lugar);
      } catch {
        if (vigente()) {
          setFalla(
            "No pudimos saber dónde estás: el teléfono no compartió la ubicación. Elegí un barrio o una localidad.",
          );
          setUbicando(false);
        }
        return;
      }
      if (!vigente()) return;
      setUbicando(false);
    }
    const precio = Number(form.precio);
    const filtros: FiltrosDeBusqueda = {
      ...(que ? { que } : {}),
      ...(form.categoria ? { categoria: form.categoria } : {}),
      ...(form.donde === CERCA && lugar
        ? { lat: lugar.lat, lng: lugar.lng, radio_km: form.radio }
        : form.donde
          ? { barrio: form.donde }
          : {}),
      ...(form.desde ? { desde: form.desde } : {}),
      ...(form.hasta ? { hasta: form.hasta } : {}),
      ...(form.franja ? { franja: form.franja } : {}),
      ...(form.precio.trim() && Number.isInteger(precio) && precio > 0 ? { precio_maximo: precio } : {}),
      limite: 10,
    };
    setBuscando(true);
    try {
      const r = await conDemora(apiReservas.buscar(filtros, via), (l) => vigente() && setLento(l));
      if (!vigente()) return;
      setResultado(r);
      // Los resultados quedan a la vista aunque el formulario sea largo.
      window.requestAnimationFrame(() => bajarA(resultados.current));
    } catch (e) {
      if (!vigente()) return;
      setResultado(null);
      setFalla(e instanceof ErrorApi ? e.message : "No pudimos buscar. Revisá la conexión y probá de nuevo.");
    } finally {
      if (vigente()) setBuscando(false);
    }
  }

  // Una sugerencia dice qué filtros cambiar (null = sacarlo): se cambian en el formulario y se busca de nuevo.
  function probarCon(sugerencia: Sugerencia) {
    const nuevo = { ...f };
    for (const [filtro, valor] of Object.entries(sugerencia.probar_con)) {
      if (filtro === "franja") nuevo.franja = typeof valor === "string" ? valor : "";
      else if (filtro === "desde" || filtro === "hasta") nuevo[filtro] = typeof valor === "string" ? valor : "";
      else if (filtro === "precio_maximo") nuevo.precio = typeof valor === "number" ? String(valor) : "";
      else if (filtro === "radio_km" && typeof valor === "number") nuevo.radio = RADIOS.find((km) => km >= valor) ?? 15;
      else if (filtro === "barrio") nuevo.donde = typeof valor === "string" ? valor : "";
    }
    setF(nuevo);
    void buscar(nuevo);
  }

  const ocupado = buscando || ubicando;

  return (
    <Marco>
      {resultado?.entendido.demo && <Avisos demo avisos={[]} />}
      <header className="mb-4">
        <h1 className="titular text-[28px] leading-[1.1] font-bold sm:text-[34px]">Buscá un turno</h1>
        <p className="mt-2 text-[16px] leading-snug text-(--r-texto-2)">
          Compará horarios y precios de varios negocios y reservá en el que elijas.
        </p>
      </header>

      <form
        method="post"
        aria-label="Qué turno buscás"
        className="r-tarjeta grid gap-4 px-5 py-5"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ocupado) void buscar(f);
        }}
      >
        <label className={ETIQUETA}>
          ¿Qué servicio buscás?
          <input
            className={CAMPO}
            name="que"
            value={f.que}
            maxLength={120}
            autoComplete="off"
            placeholder="Limpieza dental, corte de pelo…"
            onChange={(e) => cambiar({ que: e.target.value })}
          />
          <span className={AYUDA}>
            Solo el nombre del servicio. No hace falta contar el motivo: lo que escribís acá no se guarda.
          </span>
        </label>

        <label className={ETIQUETA}>
          Rubro
          <select
            className={CAMPO}
            name="categoria"
            value={f.categoria}
            onChange={(e) => cambiar({ categoria: e.target.value })}
          >
            <option value="">Cualquiera</option>
            {listas?.categorias.map((c) => (
              <option key={c.id} value={c.id}>
                {c.nombre}
              </option>
            ))}
          </select>
        </label>

        <label className={ETIQUETA}>
          Dónde
          <select
            className={CAMPO}
            name="donde"
            value={f.donde}
            onChange={(e) => {
              cambiar({ donde: e.target.value });
              if (e.target.value !== CERCA) setPunto(null);
            }}
          >
            <option value="">En cualquier lado</option>
            <option value={CERCA}>Cerca de mí</option>
            {listas?.localidades.map((l) => (
              <optgroup key={l.id} label={l.nombre}>
                <option value={l.nombre}>Toda {l.nombre}</option>
                {l.barrios.map((b) => (
                  <option key={b.id} value={`${b.nombre}, ${l.nombre}`}>
                    {b.nombre}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>

        {f.donde === CERCA && (
          <label className={ETIQUETA}>
            Hasta qué distancia
            <select
              className={CAMPO}
              name="radio"
              value={f.radio}
              onChange={(e) => cambiar({ radio: Number(e.target.value) })}
            >
              {RADIOS.map((km) => (
                <option key={km} value={km}>
                  {km} km
                </option>
              ))}
            </select>
            <span className={AYUDA}>
              Al buscar, el teléfono te pide permiso para usar tu ubicación. La usamos, redondeada a unos 100 metros,
              solo para calcular la distancia en esta búsqueda: no se guarda.
            </span>
          </label>
        )}

        <div className="grid grid-cols-2 gap-3">
          <label className={ETIQUETA}>
            Desde
            <input
              className={CAMPO}
              type="date"
              name="desde"
              value={f.desde}
              onChange={(e) => cambiar({ desde: e.target.value })}
            />
          </label>
          <label className={ETIQUETA}>
            Hasta
            <input
              className={CAMPO}
              type="date"
              name="hasta"
              value={f.hasta}
              min={f.desde || undefined}
              onChange={(e) => cambiar({ hasta: e.target.value })}
            />
          </label>
          <p className={`${AYUDA} col-span-2 -mt-2`}>
            Sin fechas, los próximos 7 días. Como mucho {listas?.dias_maximos ?? 14} días por búsqueda.
          </p>
        </div>

        <fieldset>
          <legend className={ETIQUETA}>A qué hora</legend>
          <div className="mt-2 flex flex-wrap gap-2">
            {[{ id: "", nombre: "Cualquiera" }, ...FRANJAS].map((franja) => (
              <button
                key={franja.id || "cualquiera"}
                type="button"
                aria-pressed={f.franja === franja.id || (!franja.id && f.franja === CUALQUIER_HORA)}
                // «Cualquiera» ya apretado por una sugerencia se queda así: no vuelve a la hora del texto.
                onClick={() =>
                  cambiar({ franja: !franja.id && f.franja === CUALQUIER_HORA ? CUALQUIER_HORA : franja.id })
                }
                className="r-pildora"
              >
                {franja.nombre}
              </button>
            ))}
          </div>
        </fieldset>

        <label className={ETIQUETA}>
          Precio máximo (opcional)
          <input
            className={CAMPO}
            name="precio"
            inputMode="numeric"
            pattern="[0-9]*"
            value={f.precio}
            placeholder="40.000"
            onChange={(e) => cambiar({ precio: soloPesos(e.target.value) })}
          />
          <span className={AYUDA}>En pesos. Es el precio del servicio que publica cada negocio.</span>
        </label>

        <button type="submit" disabled={ocupado} className={`${BOTON_PRINCIPAL} sm:w-full`}>
          {ubicando ? "Buscando dónde estás…" : buscando ? "Buscando…" : "Buscar turnos"}
        </button>
        {falla && (
          <div className="[&>*]:mt-0">
            <Falla texto={falla} />
          </div>
        )}
        <AvisoLento lento={lento} />
      </form>

      <div ref={resultados} className={resultado?.entendido.demo ? "scroll-mt-28" : "scroll-mt-4"} />
      {buscando && !resultado && (
        <div className="mt-6 grid gap-3" aria-hidden="true">
          {[0, 1, 2].map((i) => (
            <div key={i} className="r-tarjeta px-5 py-4">
              <Esqueleto className="h-5 w-2/3" />
              <Esqueleto className="mt-2 h-4 w-1/3" />
              <Esqueleto className="mt-3 h-11 w-full" />
            </div>
          ))}
        </div>
      )}
      {resultado && (
        <Resultados
          r={resultado}
          via={via}
          ocupado={ocupado}
          datos={datos}
          alCambiarDatos={(d) => setDatos((antes) => ({ ...antes, ...d }))}
          alProbar={probarCon}
        />
      )}
    </Marco>
  );
}

// En «franja»: a cualquier hora, aunque lo que se escribió diga una. Lo manda una sugerencia de la API.
const CUALQUIER_HORA = "cualquiera";

/** Lo que se pidió y no se pudo tener en cuenta: se dice, para que nadie elija creyendo que sí. */
function loQueNoSeUso(r: TurnosEncontrados): string[] {
  const textos: string[] = [];
  if (r.entendido.sin_filtrar) {
    textos.push(
      "No entendimos qué día u hora no te sirve, así que buscamos sin tenerlo en cuenta. Fijate antes de elegir, o usá los campos de fecha y horario.",
    );
  }
  if (r.entendido.hora_sin_usar) {
    textos.push("La hora que escribiste es de otro día que el de los campos de fecha, así que no la usamos. Fijate antes de elegir.");
  }
  if (r.entendido.se_corto) {
    textos.push("Buscamos en 14 días por vez. Para ver los que siguen, buscá de nuevo con otra fecha en «Desde».");
  }
  return textos;
}

/** La hora que se entendió del pedido, para que la persona vea con qué se buscó: «, después de las 19:00». */
function aQueHora(e: TurnosEncontrados["entendido"]): string {
  if (e.hora_desde && e.hora_hasta) return `, de ${e.hora_desde} a ${e.hora_hasta}`;
  if (e.hora_desde) return `, desde las ${e.hora_desde}`;
  if (e.hora_hasta) return `, antes de las ${e.hora_hasta}`;
  const bordes =
    (e.primer_dia_desde ? `, el primer día desde las ${e.primer_dia_desde}` : "") +
    (e.ultimo_dia_hasta ? `, el último día antes de las ${e.ultimo_dia_hasta}` : "");
  return ({ manana: ", a la mañana", tarde: ", a la tarde", noche: ", a la noche" }[e.franja ?? ""] ?? "") + bordes;
}

function Resultados({
  r,
  via,
  ocupado,
  datos,
  alCambiarDatos,
  alProbar,
}: {
  r: TurnosEncontrados;
  via: Via;
  ocupado: boolean;
  datos: DatosDeContacto;
  alCambiarDatos: (datos: Partial<DatosDeContacto>) => void;
  alProbar: (sugerencia: Sugerencia) => void;
}) {
  // Con días salteados («el lunes o el jueves») se dicen esos, no «del lunes al jueves».
  const salteados = r.entendido.dias ?? [];
  const dias = salteados.length
    ? salteados.map((dia) => `el ${diaLargo(dia)}`).join(salteados.length === 2 ? " y " : ", ")
    : entreDias(r.desde, r.hasta);
  const conHorarios = r.opciones.filter((o) => o.horarios.length).length;
  return (
    <section aria-labelledby="titulo-resultados" className="r-aparecer mt-6">
      {/* El lector de pantalla anuncia el resultado apenas llega. */}
      <div role="status">
        <h2 id="titulo-resultados" className="titular text-[22px] leading-tight font-bold">
          {r.sin_resultados
            ? "No encontramos turnos con todo lo que pediste"
            : conHorarios === 1
              ? "1 opción con turnos libres"
              : `${conHorarios} opciones con turnos libres`}
        </h2>
        <p className="mt-1 text-[15px] text-(--r-texto-2)">
          Turnos {dias}
          {aQueHora(r.entendido)}
          {r.entendido.barrio || r.entendido.localidad
            ? `, en ${[r.entendido.barrio, r.entendido.localidad].filter(Boolean).join(", ")}`
            : ""}
          .
        </p>
        {loQueNoSeUso(r).map((texto) => (
          <p key={texto} className="r-aviso mt-3 flex items-start gap-2 bg-(--r-neutro-fondo) text-(--r-neutro)">
            <IconoInfo className="mt-0.5 size-5" />
            <span>{texto}</span>
          </p>
        ))}
      </div>

      {r.omitidos.length > 0 && (
        <p role="note" className="r-aviso mt-3 flex items-start gap-2 bg-(--r-neutro-fondo) text-(--r-neutro)">
          <IconoInfo className="mt-0.5 size-5" />
          <span>
            No pudimos consultar la agenda de {r.omitidos.map((n) => n.nombre).join(", ")}. No quiere decir que no{" "}
            {r.omitidos.length === 1 ? "tenga" : "tengan"} horarios: probá de nuevo en unos minutos.
          </span>
        </p>
      )}

      {r.sin_resultados && (
        <SinResultados r={r} ocupado={ocupado} datos={datos} alCambiarDatos={alCambiarDatos} alProbar={alProbar} />
      )}

      {r.opciones.length > 0 && (
        <>
          <ol className="mt-4 grid gap-3">
            {r.opciones.map((o) => (
              <li key={`${o.negocio_id}:${o.servicio.id}`}>
                <TarjetaDeOpcion opcion={o} via={via} />
              </li>
            ))}
          </ol>
          <details className="mt-4 text-[15px] text-(--r-texto-2)">
            <summary className="r-enlace cursor-pointer">Cómo se ordenan los resultados</summary>
            <p className="mt-2 leading-snug">{r.orden}</p>
          </details>
        </>
      )}
      {(r.parecidos ?? []).length > 0 && (
        <section aria-labelledby="titulo-parecidos" className="mt-7">
          <h2 id="titulo-parecidos" className="titular text-[20px] leading-tight font-bold">
            Parecidos a lo que buscás
          </h2>
          <p className="mt-1 text-[15px] text-(--r-texto-2)">
            El nombre se parece, pero pueden ser otro servicio. Fijate antes de reservar.
          </p>
          <ul className="mt-4 grid gap-3">
            {r.parecidos?.map((o) => (
              <li key={`${o.negocio_id}:${o.servicio.id}`}>
                <TarjetaDeOpcion opcion={o} via={via} parecido />
              </li>
            ))}
          </ul>
        </section>
      )}
      {r.hay_mas && (
        <p className="mt-3 text-[15px] text-(--r-texto-2)">
          Hay más negocios que coinciden: para verlos, elegí un barrio, acercá las fechas o poné un precio máximo.
        </p>
      )}
    </section>
  );
}

function TarjetaDeOpcion({ opcion: o, via, parecido }: { opcion: OpcionDeTurno; via: Via; parecido?: boolean }) {
  const lugar = [o.barrio, o.localidad].filter(Boolean).join(", ");
  return (
    <article className="r-tarjeta px-5 py-4" data-negocio={o.negocio_id}>
      <div className="flex flex-wrap items-center gap-2">
        {parecido && <span className="r-estado r-estado-neutro">Parecido</span>}
        {o.demo && <span className="r-estado r-estado-sena">Demostración</span>}
        {o.matricula_verificada && (
          <span className="r-estado r-estado-ok">
            <IconoCheck className="size-4" />
            Matrícula verificada
          </span>
        )}
      </div>
      <h3 className="mt-2 text-[19px] leading-tight font-bold">{o.nombre}</h3>
      {(lugar || o.distancia_km !== null) && (
        <p className="mt-1 flex items-start gap-1.5 text-[15px] text-(--r-texto-2)">
          <IconoUbicacion className="mt-0.5 size-4" />
          {[lugar, o.distancia_km !== null ? `a ${o.distancia_km.toLocaleString("es-AR")} km` : ""]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}

      <p className="mt-3 text-[16px] font-semibold">{o.servicio.nombre}</p>
      <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[15px] text-(--r-texto-2)">
        <span className="inline-flex items-center gap-1">
          <IconoReloj className="size-4" />
          {duracion(o.servicio.duracion_minutos)}
        </span>
        <span className={o.precio !== null ? "font-semibold text-(--r-texto)" : ""}>
          {o.precio !== null ? pesos(o.precio) : "No publica el precio"}
        </span>
        <span className={`r-estado ${o.pide_sena ? "r-estado-sena" : "r-estado-neutro"}`}>
          {o.pide_sena ? `Seña ${pesos(o.sena)}${o.sena_simulada ? " (simulada)" : ""}` : "Sin seña"}
        </span>
      </p>

      {o.se_puede_reservar ? (
        <>
          <p className="mt-3 text-[14px] font-semibold text-(--r-texto-2)">Primeros horarios libres</p>
          <ul className="mt-2 flex flex-wrap gap-2">
            {o.horarios.map((h) => (
              <li key={h.horario_id}>
                <Link
                  href={linkParaReservar(o.negocio_id, o.servicio.id, h, via)}
                  className="r-pildora inline-flex items-center"
                  aria-label={`Reservar en ${o.nombre} el ${cuando(h)}`}
                >
                  {cuando(h)}
                </Link>
              </li>
            ))}
          </ul>
          <Link
            href={linkParaReservar(o.negocio_id, o.servicio.id, undefined, via)}
            className="r-enlace mt-3 text-[15px]"
          >
            {o.hay_mas_horarios ? "Ver más horarios de este negocio" : "Ver el negocio"}
            <IconoSeguir className="size-4" />
          </Link>
        </>
      ) : (
        <p className="mt-3 text-[15px] font-medium text-(--r-texto-2)">
          Este negocio todavía no toma reservas con seña por acá: no se puede reservar este servicio desde esta página.
        </p>
      )}

      <p className="mt-3 flex items-start gap-1.5 text-[14px] leading-snug text-(--r-texto-2)">
        <IconoInfo className="mt-0.5 size-4" />
        <span>{o.por_que}</span>
      </p>
      <details className="mt-2 text-[14px] text-(--r-texto-2)">
        <summary className="r-enlace cursor-pointer text-[14px]">Cancelación y asistencia</summary>
        <p className="mt-2 leading-snug">{o.politica}</p>
        <p className="mt-2 leading-snug">{o.asistencia}</p>
      </details>
    </article>
  );
}

function SinResultados({
  r,
  ocupado,
  datos,
  alCambiarDatos,
  alProbar,
}: {
  r: TurnosEncontrados;
  ocupado: boolean;
  datos: DatosDeContacto;
  alCambiarDatos: (datos: Partial<DatosDeContacto>) => void;
  alProbar: (sugerencia: Sugerencia) => void;
}) {
  return (
    <div className="mt-4 grid gap-3">
      {r.sugerencias.length > 0 ? (
        <div className="r-tarjeta px-5 py-4">
          <p className="text-[16px] font-bold">Cambiando un filtro, sí hay</p>
          <ul className="mt-2 grid gap-3">
            {r.sugerencias.map((s) => (
              <li key={s.filtro}>
                <p className="text-[15px] leading-snug">{s.texto}</p>
                <button
                  type="button"
                  disabled={ocupado}
                  className={`${BOTON_SECUNDARIO} mt-2 sm:w-full`}
                  onClick={() => alProbar(s)}
                >
                  Buscar así
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <p className="r-tarjeta px-5 py-4 text-[15px] leading-snug text-(--r-texto-2)">
          Tampoco aparecen cambiando uno solo de los filtros. Probá con otra zona, otros días u otro servicio.
        </p>
      )}

      {r.lista_de_espera.map((n) => (
        <EnListaDeEspera
          key={`${n.negocio_id}:${n.servicio_id}`}
          negocio={n}
          r={r}
          datos={datos}
          alCambiarDatos={alCambiarDatos}
        />
      ))}
    </div>
  );
}

// Un negocio que coincide, no tiene horarios esos días y tiene lista de espera: el «Avisame si se libera» de siempre.
function EnListaDeEspera({
  negocio: n,
  r,
  datos,
  alCambiarDatos,
}: {
  negocio: ConListaDeEspera;
  r: TurnosEncontrados;
  datos: DatosDeContacto;
  alCambiarDatos: (datos: Partial<DatosDeContacto>) => void;
}) {
  return (
    <div className="r-tarjeta px-5 py-4" data-espera-de={n.negocio_id}>
      {n.demo && <span className="r-estado r-estado-sena">Demostración</span>}
      <p className={`text-[17px] font-bold ${n.demo ? "mt-2" : ""}`}>{n.nombre}</p>
      <p className="mt-1 text-[15px] leading-snug text-(--r-texto-2)">
        {n.barrio ? `${n.barrio} · ` : ""}
        {n.servicio}
        {n.precio != null ? `, ${pesos(n.precio)}` : ""}. No tiene turnos libres esos días, pero tiene lista de espera.
      </p>
      <AvisameSiSeLibera
        negocioId={n.negocio_id}
        demo={n.demo}
        servicio={{
          servicio_id: n.servicio_id,
          nombre: n.servicio,
          pide_sena: n.pide_sena,
          sena: n.sena,
        }}
        dias={{ desde: r.desde, hasta: r.hasta }}
        datos={datos}
        alCambiar={alCambiarDatos}
      />
    </div>
  );
}
