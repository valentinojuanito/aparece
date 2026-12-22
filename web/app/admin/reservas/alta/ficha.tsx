import { useEffect, useState } from "react";
import { conDemora } from "../../../reservar/_lib/api";
import {
  AvisoLento,
  AYUDA,
  BOTON_PRINCIPAL,
  BOTON_SECUNDARIO,
  CAMPO,
  Cargando,
  ETIQUETA,
  Falla,
  Marco,
} from "../../../reservar/_lib/ui";
import {
  deLaFichaDeConfianza,
  fichaParaLaApi,
  loQueFaltaEnLaFicha,
  pedir,
  PREGUNTAS_MAXIMAS,
  type FichaDeConfianza,
  type FormularioDeFicha,
  type ListasDeFicha,
} from "../_lib/panel";

// «Ficha y política» de un negocio: su barrio, su ubicación, su matrícula, sus coberturas, su política de cancelación y
// sus preguntas frecuentes. Es parte del alta (misma pantalla, misma clave): se abre desde la lista de negocios.
// Todo son listas y números, salvo las preguntas frecuentes, que es lo único que escribe el negocio.
// «Matrícula verificada» no es un campo: la marca Aparecé con su botón, después de comprobarla.

const TARJETA = "r-tarjeta px-5 py-5";
const TITULO = "text-[18px] leading-snug font-bold";
const MARCA = "mt-1 flex min-h-12 items-center gap-3 text-[16px]";

export function FichaYPolitica({
  clave,
  negocioId,
  alFallar,
  alVolver,
}: {
  clave: string;
  negocioId: string;
  alFallar: (e: unknown) => string;
  alVolver: () => void;
}) {
  const ruta = `/negocios/${encodeURIComponent(negocioId)}`;
  const [listas, setListas] = useState<ListasDeFicha | null>(null);
  const [guardada, setGuardada] = useState<FichaDeConfianza | null>(null);
  const [f, setF] = useState<FormularioDeFicha | null>(null);
  const [falla, setFalla] = useState<string | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [lento, setLento] = useState(false);
  const [ocupado, setOcupado] = useState(false);

  useEffect(() => {
    let vivo = true;
    conDemora(
      Promise.all([pedir<ListasDeFicha>(clave, "/listas-de-ficha"), pedir<FichaDeConfianza>(clave, `${ruta}/ficha`)]),
      (l) => vivo && setLento(l),
    )
      .then(([lasListas, ficha]) => {
        if (!vivo) return;
        setListas(lasListas);
        setGuardada(ficha);
        setF(deLaFichaDeConfianza(ficha));
      })
      .catch((e) => vivo && setFalla(alFallar(e)));
    return () => {
      vivo = false;
    };
  }, [clave, ruta, alFallar]);

  function cambiar(cambio: Partial<FormularioDeFicha>) {
    setFalla(null);
    setAviso(null);
    setF((antes) => antes && { ...antes, ...cambio });
  }

  // conElFormulario: después de guardar, el formulario queda como lo dejó la API. Al marcar la matrícula no: lo que se
  // estaba cargando sin guardar sigue ahí.
  async function mandar(
    pedido: () => Promise<FichaDeConfianza>,
    listo: (ficha: FichaDeConfianza) => string,
    conElFormulario = true,
  ) {
    if (ocupado) return;
    setOcupado(true);
    setFalla(null);
    setAviso(null);
    try {
      const ficha = await conDemora(pedido(), setLento);
      setGuardada(ficha);
      if (conElFormulario) setF(deLaFichaDeConfianza(ficha));
      setAviso(listo(ficha));
    } catch (e) {
      setFalla(alFallar(e));
    } finally {
      setOcupado(false);
    }
  }

  function guardar() {
    if (!f || !guardada) return;
    const falta = loQueFaltaEnLaFicha(f);
    if (falta) return setFalla(falta);
    const antes = guardada.politica_version;
    void mandar(
      () => pedir<FichaDeConfianza>(clave, `${ruta}/ficha`, "PUT", fichaParaLaApi(f)),
      (ficha) =>
        ficha.politica_version !== antes
          ? `Guardado. La política quedó en la versión ${ficha.politica_version}: vale para las reservas nuevas; las que ya estaban hechas conservan la que aceptaron.`
          : "Guardado.",
    );
  }

  function verificar(verificada: boolean) {
    void mandar(
      () => pedir<FichaDeConfianza>(clave, `${ruta}/matricula-verificada`, "POST", { verificada }),
      () => (verificada ? "La matrícula quedó marcada como verificada." : "Se sacó la marca de verificada."),
      false,
    );
  }

  if (!f || !guardada || !listas) {
    return (
      <Marco>
        {falla ? (
          <>
            <Falla texto={falla} />
            <button type="button" className={`${BOTON_SECUNDARIO} mt-4`} onClick={alVolver}>
              Volver
            </button>
          </>
        ) : (
          <Cargando texto="Cargando la ficha…" lento={lento} />
        )}
      </Marco>
    );
  }

  const barrios = listas.localidades.find((l) => l.id === f.localidad)?.barrios ?? [];
  // El botón de verificar vale para el número guardado: con uno sin guardar, primero se guarda.
  const numeroGuardado = (guardada.matricula ?? "") === f.matricula.trim() && !!guardada.matricula;

  return (
    <Marco
      barra={
        <div className="flex gap-2">
          <button type="button" className={`${BOTON_SECUNDARIO} w-auto`} disabled={ocupado} onClick={alVolver}>
            Volver
          </button>
          <button type="button" className={`${BOTON_PRINCIPAL} flex-1`} disabled={ocupado} onClick={guardar}>
            {ocupado ? "Guardando…" : "Guardar la ficha"}
          </button>
        </div>
      }
    >
      <header className="r-tarjeta mb-4 px-5 py-5">
        <p className="r-estado r-estado-marca">Ficha y política</p>
        <h1 className="titular mt-2 text-[26px] leading-tight font-bold break-words">{guardada.nombre}</h1>
        <p className="mt-1 text-[14px] leading-snug text-(--r-texto-2)">
          Es lo que ven las personas y los asistentes para comparar negocios: todo sale de lo que se carga acá, nada se
          inventa.
          {guardada.demo ? " Este es un negocio de demostración: se carga para mostrar cómo queda." : ""}
        </p>
      </header>

      <div className="grid gap-4">
        <section aria-labelledby="ficha-lugar" className={TARJETA}>
          <h2 id="ficha-lugar" className={TITULO}>
            Dónde queda
          </h2>
          <div className="mt-3 grid gap-4">
            <label className={ETIQUETA}>
              Localidad
              <select
                className={CAMPO}
                value={f.localidad}
                onChange={(e) => cambiar({ localidad: e.target.value, barrio: "" })}
              >
                <option value="">Sin cargar</option>
                {listas.localidades.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.nombre}
                  </option>
                ))}
              </select>
            </label>
            <label className={ETIQUETA}>
              Barrio
              <select
                className={CAMPO}
                value={f.barrio}
                disabled={!f.localidad}
                onChange={(e) => cambiar({ barrio: e.target.value })}
              >
                <option value="">{f.localidad ? "Sin cargar" : "Elegí primero la localidad"}</option>
                {barrios.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.nombre}
                  </option>
                ))}
              </select>
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className={ETIQUETA}>
                Latitud (opcional)
                <input
                  className={CAMPO}
                  inputMode="decimal"
                  autoComplete="off"
                  placeholder="-34.921"
                  value={f.lat}
                  onChange={(e) => cambiar({ lat: e.target.value })}
                />
              </label>
              <label className={ETIQUETA}>
                Longitud (opcional)
                <input
                  className={CAMPO}
                  inputMode="decimal"
                  autoComplete="off"
                  placeholder="-57.954"
                  value={f.lng}
                  onChange={(e) => cambiar({ lng: e.target.value })}
                />
              </label>
            </div>
            <p className="-mt-2 text-[14px] leading-snug text-(--r-texto-2)">
              La ubicación se guarda redondeada (unos 100 metros) y no se muestra: va a servir para decir a qué distancia
              queda. La dirección exacta sale solo si en el alta está marcada «Mostrarla a la gente».
            </p>
          </div>
        </section>

        <section aria-labelledby="ficha-matricula" className={TARJETA}>
          <h2 id="ficha-matricula" className={TITULO}>
            Matrícula y coberturas
          </h2>
          <label className={`${ETIQUETA} mt-3`}>
            Número de matrícula (opcional)
            <input
              className={CAMPO}
              maxLength={40}
              autoComplete="off"
              placeholder="MP 12345"
              value={f.matricula}
              onChange={(e) => cambiar({ matricula: e.target.value })}
            />
            <span className={AYUDA}>
              La gente lo ve solo cuando Aparecé lo verificó. Si se cambia el número, hay que verificarlo de nuevo.
            </span>
          </label>
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
            <span className={`r-estado ${guardada.matricula_verificada ? "r-estado-ok" : "r-estado-neutro"}`}>
              {guardada.matricula_verificada ? "Verificada por Aparecé" : "Sin verificar"}
            </span>
            {!guardada.demo && numeroGuardado && (
              <button
                type="button"
                className="r-enlace"
                disabled={ocupado}
                onClick={() => verificar(!guardada.matricula_verificada)}
              >
                {guardada.matricula_verificada ? "Sacar la marca" : "La comprobamos: marcarla como verificada"}
              </button>
            )}
          </div>
          <fieldset className="mt-4">
            <legend className={ETIQUETA}>Obras sociales y prepagas con las que trabaja</legend>
            <div className="mt-1 grid gap-x-4 sm:grid-cols-2">
              {listas.coberturas.map((c) => (
                <label key={c.id} className={MARCA}>
                  <input
                    type="checkbox"
                    className="size-6 accent-(--r-marca)"
                    checked={f.coberturas.includes(c.id)}
                    onChange={(e) =>
                      cambiar({
                        coberturas: e.target.checked ? [...f.coberturas, c.id] : f.coberturas.filter((x) => x !== c.id),
                      })
                    }
                  />
                  {c.nombre}
                </label>
              ))}
            </div>
          </fieldset>
        </section>

        <section aria-labelledby="ficha-politica" className={TARJETA}>
          <h2 id="ficha-politica" className={TITULO}>
            Política de cancelación
          </h2>
          <p className="mt-1 text-[14px] leading-snug text-(--r-texto-2)">
            Son tres datos: con ellos armamos el texto que la persona lee antes de reservar y de pagar la seña. Cada
            cambio es una versión nueva; cada reserva guarda la que aceptó.
          </p>
          <div className="mt-3 grid gap-4">
            <label className={ETIQUETA}>
              Horas de aviso para cancelar y que se devuelva la seña
              <input
                className={CAMPO}
                inputMode="numeric"
                autoComplete="off"
                placeholder="24"
                value={f.horasAviso}
                onChange={(e) => cambiar({ horasAviso: e.target.value })}
              />
              <span className={AYUDA}>0 = la seña no se devuelve nunca. Hasta 720 (30 días).</span>
            </label>
            <label className={MARCA}>
              <input
                type="checkbox"
                className="size-6 accent-(--r-marca)"
                checked={f.senaDescuenta}
                onChange={(e) => cambiar({ senaDescuenta: e.target.checked })}
              />
              La seña se descuenta del precio
            </label>
            <label className={ETIQUETA}>
              Minutos de tolerancia por llegar tarde (opcional)
              <input
                className={CAMPO}
                inputMode="numeric"
                autoComplete="off"
                placeholder="10"
                value={f.tolerancia}
                onChange={(e) => cambiar({ tolerancia: e.target.value })}
              />
            </label>
          </div>
          <div className="r-aviso mt-4 bg-(--r-marca-suave)">
            <p className="font-bold">
              {guardada.politica_version
                ? `Así la lee hoy una persona (versión ${guardada.politica_version})`
                : "Todavía no cargó ninguna. Hoy una persona lee:"}
            </p>
            <p className="mt-1">{guardada.politica_texto}</p>
          </div>
          <p className="mt-2 text-[14px] leading-snug text-(--r-texto-2)">
            La devolución la hace el negocio desde su Mercado Pago: Aparecé no devuelve plata.
          </p>
        </section>

        <section aria-labelledby="ficha-preguntas" className={TARJETA}>
          <h2 id="ficha-preguntas" className={TITULO}>
            Preguntas frecuentes
          </h2>
          <p className="mt-1 text-[14px] leading-snug text-(--r-texto-2)">
            Hasta {PREGUNTAS_MAXIMAS}, para la página del negocio. Sin links, sin datos de pacientes y sin prometer
            resultados.
          </p>
          <div className="mt-3 grid gap-5">
            {f.preguntas.map((p, i) => (
              <div key={i} className="grid gap-2">
                <label className={ETIQUETA}>
                  Pregunta {i + 1}
                  <input
                    className={CAMPO}
                    maxLength={120}
                    autoComplete="off"
                    value={p.pregunta}
                    onChange={(e) =>
                      cambiar({ preguntas: f.preguntas.map((x, j) => (j === i ? { ...x, pregunta: e.target.value } : x)) })
                    }
                  />
                </label>
                <label className={ETIQUETA}>
                  Respuesta
                  <textarea
                    className={`${CAMPO} min-h-24`}
                    maxLength={400}
                    value={p.respuesta}
                    onChange={(e) =>
                      cambiar({ preguntas: f.preguntas.map((x, j) => (j === i ? { ...x, respuesta: e.target.value } : x)) })
                    }
                  />
                  <span className={AYUDA}>{p.respuesta.length} de 400</span>
                </label>
                <div>
                  <button
                    type="button"
                    className="r-enlace"
                    onClick={() => cambiar({ preguntas: f.preguntas.filter((_, j) => j !== i) })}
                  >
                    Quitar esta pregunta
                  </button>
                </div>
              </div>
            ))}
          </div>
          {f.preguntas.length < PREGUNTAS_MAXIMAS && (
            <button
              type="button"
              className={`${BOTON_SECUNDARIO} mt-4`}
              onClick={() => cambiar({ preguntas: [...f.preguntas, { pregunta: "", respuesta: "" }] })}
            >
              Agregar una pregunta
            </button>
          )}
        </section>
      </div>

      {aviso && (
        <p role="status" className="r-aviso mt-4 bg-(--r-marca-suave)">
          {aviso}
        </p>
      )}
      <Falla texto={falla} />
      <AvisoLento lento={lento} />
    </Marco>
  );
}
