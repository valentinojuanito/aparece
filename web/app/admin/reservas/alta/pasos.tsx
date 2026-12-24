import { useEffect, useRef, useState } from "react";
import { RUBROS } from "../../../reservar/_lib/api";
import { PasameTuHorario, type Asignado, type Borrador, type Pedido } from "../../../reservar/_lib/pasame";
import { aSemana, semanaEnTexto } from "../../../reservar/_lib/semana";
import { AYUDA, BOTON_SECUNDARIO, CAMPO, ETIQUETA, TituloDePaso } from "../../../reservar/_lib/ui";
import {
  DIAS,
  esDeEjemplo,
  pedir,
  servicioVacio,
  sinTurnera,
  type Formulario,
  type Rato,
  type Semana,
  type TurneraDeBase,
} from "../_lib/panel";

// Los tres pasos del alta. Pocos campos por pantalla y valores ya puestos: se completa con el dueño al lado.

type Paso = { f: Formulario; cambiar: (cambio: Partial<Formulario>) => void };

const TARJETA = "r-tarjeta px-5 py-5";
const cambiarEn = <T,>(lista: T[], i: number, cambio: Partial<T>): T[] =>
  lista.map((x, j) => (j === i ? { ...x, ...cambio } : x));

// El aviso de la turnera de ejemplo que se cargó: queda a la vista en los tres pasos, mientras se corrige.
function AvisoDeEjemplo({ f }: { f: Formulario }) {
  if (!f.avisoDeEjemplo) return null;
  return (
    <p role="status" className="r-aviso mb-4 bg-(--r-sena-fondo) text-(--r-sena)">
      {f.avisoDeEjemplo}
    </p>
  );
}

// --- 1. Negocio ---

export function PasoNegocio({ f, cambiar, clave }: Paso & { clave: string }) {
  const { nombre, idAMano, editando } = f;
  const cambio = useRef(cambiar);
  cambio.current = cambiar;

  // El nombre del link lo propone la API (sin acentos y sin repetir), mientras no se corrija a mano.
  useEffect(() => {
    if (editando || idAMano || !nombre.trim()) return;
    let vivo = true;
    const t = window.setTimeout(() => {
      pedir<{ negocio_id: string }>(clave, `/id-de-negocio?nombre=${encodeURIComponent(nombre.trim())}`)
        .then((r) => vivo && cambio.current({ id: r.negocio_id }))
        // Si no se pudo, queda vacío y la API lo arma al guardar.
        .catch(() => vivo && cambio.current({ id: "" }));
    }, 400);
    return () => {
      vivo = false;
      window.clearTimeout(t);
    };
  }, [nombre, idAMano, editando, clave]);

  // Las turneras de ejemplo por rubro: se piden una vez, al elegir el rubro. Si no llegan, el alta sigue como siempre.
  const [bases, setBases] = useState<TurneraDeBase[] | null>(null);
  const pedirBases = !editando && f.rubro !== "" && bases === null;
  useEffect(() => {
    if (!pedirBases) return;
    let vivo = true;
    pedir<{ turneras?: unknown } | null>(clave, "/turnera/bases")
      .then((r) => {
        const turneras = Array.isArray(r?.turneras) ? (r.turneras as TurneraDeBase[]) : [];
        if (vivo) setBases(turneras.filter((t) => typeof t?.rubro === "string" && Array.isArray(t.horario) && Array.isArray(t.servicios)));
      })
      .catch(() => vivo && setBases([]));
    return () => {
      vivo = false;
    };
  }, [pedirBases, clave]);
  // Se ofrece solo con el formulario sin servicios ni horarios: no pisa nada de lo que ya esté escrito.
  const base = !editando && sinTurnera(f) ? bases?.find((t) => t.rubro === f.rubro) : undefined;
  const cargarLaDeEjemplo = (t: TurneraDeBase) =>
    cambiar({
      servicios: t.servicios.map((s) => ({ id: null, nombre: s.nombre, duracion: String(s.duracion_minutos), precio: "", sena: "" })),
      // El horario va al primer profesional (con «todos atienden en el mismo horario», es el de todos).
      profesionales: f.profesionales.map((p, i) => (i === 0 ? { ...p, semana: aSemana(t.horario) } : p)),
      turneraDeEjemplo: true,
      grilla: t.grilla_minutos,
      avisoDeEjemplo: t.aviso,
    });

  return (
    <section aria-labelledby="paso" className={TARJETA}>
      <TituloDePaso id="paso" paso={1} de={3} titulo={editando ? `Editar ${f.nombre || "el negocio"}` : "El negocio"} />
      <div className="grid gap-4">
        <label className={ETIQUETA}>
          Nombre
          <input
            className={CAMPO}
            value={nombre}
            maxLength={120}
            autoComplete="off"
            placeholder="Consultorio Dra. Pérez"
            onChange={(e) => cambiar(idAMano ? { nombre: e.target.value } : { nombre: e.target.value, id: "" })}
          />
        </label>
        {editando ? (
          <p className="text-[14px] break-all text-(--r-texto-2)">
            Su link termina en <strong>{editando}</strong> y no cambia: lo usan los links y los QR impresos.
          </p>
        ) : (
          <label className={ETIQUETA}>
            Nombre para el link
            <input
              className={CAMPO}
              value={f.id}
              maxLength={32}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              onChange={(e) => {
                const id = e.target.value.toLowerCase();
                // Si lo borran entero, vuelve a salir del nombre.
                cambiar({ id, idAMano: id !== "" });
              }}
            />
            <span className={AYUDA}>Sale del nombre. Corregilo ahora si hace falta: después no se puede cambiar.</span>
          </label>
        )}
        <label className={ETIQUETA}>
          Rubro
          <select className={CAMPO} value={f.rubro} onChange={(e) => cambiar({ rubro: e.target.value })}>
            <option value="">Elegí uno</option>
            {Object.entries(RUBROS).map(([valor, texto]) => (
              <option key={valor} value={valor}>
                {texto}
              </option>
            ))}
          </select>
        </label>
        {base && (
          <div className="r-aviso r-aparecer bg-(--r-marca-suave)">
            <p>
              Para no arrancar de cero, hay una turnera de ejemplo de {RUBROS[base.rubro] ?? base.rubro}:{" "}
              {semanaEnTexto(base.horario).toLowerCase()}, turnos cada {base.grilla_minutos} minutos y {base.servicios.length}{" "}
              servicios típicos, sin precios ni señas.
            </p>
            <button type="button" className={`${BOTON_SECUNDARIO} mt-2`} onClick={() => cargarLaDeEjemplo(base)}>
              Cargar la turnera de ejemplo de {RUBROS[base.rubro] ?? base.rubro}
            </button>
          </div>
        )}
        {f.avisoDeEjemplo && (
          <p role="status" className="r-aviso r-aparecer bg-(--r-sena-fondo) text-(--r-sena)">
            {f.avisoDeEjemplo}
          </p>
        )}
        <label className={ETIQUETA}>
          Zona
          <input
            className={CAMPO}
            value={f.zona}
            maxLength={120}
            autoComplete="off"
            placeholder="La Plata"
            onChange={(e) => cambiar({ zona: e.target.value })}
          />
        </label>
        <div>
          <label className={ETIQUETA}>
            Dirección (opcional)
            <input
              className={CAMPO}
              value={f.direccion}
              maxLength={200}
              autoComplete="off"
              onChange={(e) => cambiar({ direccion: e.target.value })}
            />
          </label>
          <label className="mt-1 flex min-h-12 items-center gap-3 text-[16px]">
            <input
              type="checkbox"
              className="size-6 accent-(--r-marca)"
              checked={f.direccionPublica}
              onChange={(e) => cambiar({ direccionPublica: e.target.checked })}
            />
            Mostrarla a la gente
          </label>
          {!f.direccionPublica && (
            <p className="text-[14px] leading-snug text-(--r-texto-2)">
              No va a salir en ningún lado, tampoco en el mail del turno: el negocio la pasa por su cuenta.
            </p>
          )}
        </div>
        <label className={ETIQUETA}>
          Teléfono de contacto (opcional)
          <input
            className={CAMPO}
            type="tel"
            value={f.telefono}
            maxLength={40}
            autoComplete="off"
            onChange={(e) => cambiar({ telefono: e.target.value })}
          />
          <span className={AYUDA}>Lo ve la gente. Si no lo publica, dejalo vacío.</span>
        </label>
        <label className={ETIQUETA}>
          Mail del dueño
          <input
            className={CAMPO}
            type="email"
            value={f.email}
            maxLength={200}
            autoComplete="off"
            onChange={(e) => cambiar({ email: e.target.value })}
          />
          <span className={AYUDA}>Ahí le llegan los avisos de cada turno. No se publica.</span>
        </label>
        <label className={ETIQUETA}>
          Cuántos le faltan hoy (opcional)
          <select className={CAMPO} value={f.faltas} onChange={(e) => cambiar({ faltas: e.target.value })}>
            <option value="">No lo dijo</option>
            {Array.from({ length: 11 }, (_, n) => (
              <option key={n} value={String(n)}>
                {n} de cada 10
              </option>
            ))}
          </select>
          <span className={AYUDA}>
            Lo que te dijo el dueño, a ojo. En su agenda sale al lado de la tasa medida, como «antes, según el negocio».
          </span>
        </label>
        <div>
          <label className="flex min-h-11 items-center gap-3 text-[16px]">
            <input
              type="checkbox"
              className="size-6 accent-(--r-marca)"
              checked={f.prueba}
              onChange={(e) => cambiar({ prueba: e.target.checked })}
            />
            Es un negocio de prueba
          </label>
          <p className="text-[14px] leading-snug text-(--r-texto-2)">
            Solo para probar vos. Sus números quedan aparte. En el negocio de un cliente, dejalo sin marcar.
          </p>
        </div>
      </div>
    </section>
  );
}

// --- 2. Servicios y profesionales ---

const DURACIONES = [10, 15, 20, 30, 40, 45, 60, 75, 90, 120, 150, 180, 240];

export function PasoServicios({ f, cambiar }: Paso) {
  return (
    <>
      <AvisoDeEjemplo f={f} />
      <section aria-labelledby="paso" className={TARJETA}>
        <TituloDePaso id="paso" paso={2} de={3} titulo="Servicios" />
        <div className="grid gap-4">
          {f.servicios.map((s, i) => {
            const cambiarServicio = (cambio: Partial<typeof s>) => cambiar({ servicios: cambiarEn(f.servicios, i, cambio) });
            const duraciones = [...new Set([...DURACIONES, Number(s.duracion)])].sort((a, b) => a - b);
            return (
              <fieldset key={s.id ?? `nuevo-${i}`} className="rounded-2xl border border-(--r-borde) px-4 pt-2 pb-4">
                <legend className="px-1 text-[15px] font-semibold">Servicio {i + 1}</legend>
                <label className={ETIQUETA}>
                  Nombre
                  <input
                    className={CAMPO}
                    value={s.nombre}
                    maxLength={120}
                    autoComplete="off"
                    placeholder="Consulta"
                    onChange={(e) => cambiarServicio({ nombre: e.target.value })}
                  />
                </label>
                <label className={`${ETIQUETA} mt-3`}>
                  Duración
                  <select className={CAMPO} value={s.duracion} onChange={(e) => cambiarServicio({ duracion: e.target.value })}>
                    {duraciones.map((d) => (
                      <option key={d} value={d}>
                        {d} minutos
                      </option>
                    ))}
                  </select>
                </label>
                <div className="mt-3 grid grid-cols-2 gap-3">
                  <label className={ETIQUETA}>
                    Precio
                    <input
                      className={CAMPO}
                      inputMode="numeric"
                      value={s.precio}
                      autoComplete="off"
                      placeholder="No lo publica"
                      onChange={(e) => cambiarServicio({ precio: e.target.value })}
                    />
                  </label>
                  <label className={ETIQUETA}>
                    Seña
                    <input
                      className={CAMPO}
                      inputMode="numeric"
                      value={s.sena}
                      autoComplete="off"
                      placeholder="Sin seña"
                      onChange={(e) => cambiarServicio({ sena: e.target.value })}
                    />
                  </label>
                </div>
                {f.servicios.length > 1 && (
                  <button
                    type="button"
                    className="r-enlace mt-1"
                    onClick={() => cambiar({ servicios: f.servicios.filter((_, j) => j !== i) })}
                  >
                    Sacar este servicio
                  </button>
                )}
              </fieldset>
            );
          })}
        </div>
        <p className="mt-3 text-[14px] leading-snug text-(--r-texto-2)">
          En pesos. Vacío es «no publica el precio» o «sin seña». Con seña, el servicio se reserva recién cuando el
          negocio conecta su Mercado Pago.
          {f.editando && " Los turnos ya dados conservan el servicio, el precio y la seña que tenían."}
        </p>
        <button
          type="button"
          className={`${BOTON_SECUNDARIO} mt-3`}
          onClick={() => cambiar({ servicios: [...f.servicios, servicioVacio()] })}
        >
          Agregar otro servicio
        </button>
      </section>

      <section className={`${TARJETA} mt-4`} aria-labelledby="quienes">
        <h2 id="quienes" className="text-[19px] font-bold">
          Quién atiende
        </h2>
        <p className="mt-1 text-[14px] leading-snug text-(--r-texto-2)">
          Si atiende una sola persona, podés dejarlo vacío. Con más de una, cada una tiene su agenda y la gente elige.
        </p>
        <div className="mt-3 grid gap-3">
          {f.profesionales.map((p, i) => (
            <div key={p.id ?? `nuevo-${i}`}>
              <label className={ETIQUETA}>
                {f.profesionales.length > 1 ? `Profesional ${i + 1}` : "Nombre (opcional)"}
                <input
                  className={CAMPO}
                  value={p.nombre}
                  maxLength={120}
                  autoComplete="off"
                  placeholder="Dra. Ana Pérez"
                  onChange={(e) => cambiar({ profesionales: cambiarEn(f.profesionales, i, { nombre: e.target.value }) })}
                />
              </label>
              {f.profesionales.length > 1 && (
                <button
                  type="button"
                  className="r-enlace"
                  onClick={() => {
                    const quedan = f.profesionales.filter((_, j) => j !== i);
                    // Con el horario en común, lo lleva el primero: si se saca ese, pasa al que sigue.
                    if (f.mismoHorario && i === 0) quedan[0] = { ...quedan[0], semana: p.semana };
                    cambiar({ profesionales: quedan });
                  }}
                >
                  Sacar
                </button>
              )}
            </div>
          ))}
        </div>
        <button
          type="button"
          className={`${BOTON_SECUNDARIO} mt-3`}
          onClick={() =>
            cambiar({
              profesionales: [...f.profesionales, { id: null, nombre: "", semana: f.profesionales[0].semana }],
            })
          }
        >
          Agregar profesional
        </button>
      </section>
    </>
  );
}

// --- 3. Horario de atención y días cerrados ---

const GRILLAS = [5, 10, 15, 20, 30, 40, 45, 60, 90, 120];

export function PasoHorario({ f, cambiar, clave }: Paso & { clave: string }) {
  const varios = f.profesionales.length > 1;
  const conSemana = varios && !f.mismoHorario ? f.profesionales : f.profesionales.slice(0, 1);
  // A quién le puede tocar un horario de «Pasame tu horario»: los profesionales del formulario, por su lugar.
  const destinos = f.profesionales.map((p, i) => ({
    id: String(i),
    nombre: p.nombre.trim() || (varios ? `Profesional ${i + 1}` : f.nombre.trim() || "El negocio"),
  }));
  const armar = (pedido: Pedido) => pedir<Borrador>(clave, "/turnera/borrador", "POST", pedido);
  // No guarda nada: deja el horario del borrador en el formulario, para corregirlo.
  async function usar(asignados: Asignado[], borrador: Borrador): Promise<string | null> {
    const profesionales = f.profesionales.map((p, i) => {
      const suyo = asignados.find((a) => a.id === String(i));
      // Con el horario en común, el que no recibe uno nuevo se queda con el que se veía.
      return suyo ? { ...p, semana: aSemana(suyo.horario) } : f.mismoHorario ? { ...p, semana: f.profesionales[0].semana } : p;
    });
    const primera = JSON.stringify(profesionales[0].semana);
    cambiar({
      profesionales,
      mismoHorario: profesionales.every((p) => JSON.stringify(p.semana) === primera),
      ...(borrador.grilla_minutos ? { grilla: borrador.grilla_minutos } : {}),
    });
    return null;
  }
  const grillas = [...new Set([...GRILLAS, f.grilla ?? 30])].sort((a, b) => a - b);
  // En una edición, la casilla está mientras la turnera no se haya aprobado: una aprobada no vuelve atrás.
  const original = f.turneraEstado !== null && f.turneraEstado !== "aprobada";
  return (
    <>
      <AvisoDeEjemplo f={f} />
      <section aria-labelledby="paso" className={TARJETA}>
        <TituloDePaso id="paso" paso={3} de={3} titulo="Horario de atención" />
        {varios && (
          <label className="mb-3 flex min-h-12 items-center gap-3 text-[16px]">
            <input
              type="checkbox"
              className="size-6 accent-(--r-marca)"
              checked={f.mismoHorario}
              onChange={(e) =>
                cambiar({
                  mismoHorario: e.target.checked,
                  // Al separarlos, cada uno arranca con el horario que se veía.
                  profesionales: f.profesionales.map((p) => ({ ...p, semana: f.profesionales[0].semana })),
                })
              }
            />
            Todos atienden en el mismo horario
          </label>
        )}
        <div className="grid gap-6">
          {conSemana.map((p, i) => (
            <div key={p.id ?? `nuevo-${i}`} className="min-w-0">
              {conSemana.length > 1 && <h3 className="mb-1 text-[17px] font-bold">{p.nombre || `Profesional ${i + 1}`}</h3>}
              <LaSemana
                semana={p.semana}
                de={conSemana.length > 1 ? ` de ${p.nombre || `profesional ${i + 1}`}` : ""}
                cambiar={(semana) => cambiar({ profesionales: cambiarEn(f.profesionales, i, { semana }) })}
              />
            </div>
          ))}
        </div>
        <label className={`${ETIQUETA} mt-4`}>
          Cada cuánto empieza un turno
          <select className={CAMPO} value={String(f.grilla ?? 30)} onChange={(e) => cambiar({ grilla: Number(e.target.value) })}>
            {grillas.map((g) => (
              <option key={g} value={g}>
                Cada {g} minutos
              </option>
            ))}
          </select>
        </label>
        {(!f.editando || original) && (
          <div className="mt-3">
            <label className="flex min-h-12 items-start gap-3 py-2 text-[16px] leading-snug">
              <input
                type="checkbox"
                className="mt-0.5 size-6 shrink-0 accent-(--r-marca)"
                checked={esDeEjemplo(f)}
                // En una edición, volver a como estaba es no decir nada: la turnera queda en el estado que tenía.
                onChange={(e) => cambiar({ turneraDeEjemplo: f.editando && e.target.checked === original ? null : e.target.checked })}
              />
              Es una turnera de ejemplo: no ofrecer turnos hasta que el dueño la confirme y yo la apruebe
            </label>
            {f.editando && original && !esDeEjemplo(f) && (
              <p className="text-[14px] leading-snug text-(--r-texto-2)">
                Al guardar, la turnera queda aprobada y el negocio empieza a ofrecer turnos.
              </p>
            )}
          </div>
        )}
      </section>
      <PasameTuHorario
        destinos={destinos}
        armar={armar}
        aplicar={usar}
        confirmar="Usar este horario"
        antes="No guarda nada: deja el horario cargado acá arriba, para corregirlo."
        despues={() => `Listo: el horario quedó cargado acá arriba. Se guarda recién al ${f.editando ? "guardar los cambios" : "dar de alta"}.`}
        sobreLaGrilla={(minutos) => `Turnos cada ${minutos} minutos.`}
      />
      <section className={`${TARJETA} mt-4`} aria-labelledby="mostrador">
        <h2 id="mostrador" className="text-[19px] font-bold">
          Horario del mostrador
        </h2>
        <p className="mt-1 text-[14px] leading-snug text-(--r-texto-2)">
          Cuándo hay alguien para atender el teléfono. Es solo para contarle al dueño, en el resumen de los lunes, cuántas
          reservas entraron fuera de ese horario: no cambia cuándo hay turnos.
        </p>
        <div className="mt-3 grid grid-cols-2 gap-3">
          {(["desde", "hasta"] as const).map((cual) => (
            <label key={cual} className={ETIQUETA}>
              {cual === "desde" ? "Abre" : "Cierra"}
              <input
                type="time"
                step={300}
                className={CAMPO}
                value={f.mostrador[cual]}
                onChange={(e) => cambiar({ mostrador: { ...f.mostrador, [cual]: e.target.value } })}
              />
            </label>
          ))}
        </div>
        <div className="mt-2 grid grid-cols-2 gap-x-3" role="group" aria-label="Días del mostrador">
          {DIAS.map((dia, n) => (
            <label key={dia} className="flex min-h-12 items-center gap-3 text-[16px]">
              <input
                type="checkbox"
                className="size-6 accent-(--r-marca)"
                aria-label={`Mostrador: ${dia.toLowerCase()}`}
                checked={f.mostrador.dias.includes(n)}
                onChange={(e) =>
                  cambiar({
                    mostrador: {
                      ...f.mostrador,
                      dias: e.target.checked
                        ? [...f.mostrador.dias, n].sort((a, b) => a - b)
                        : f.mostrador.dias.filter((d) => d !== n),
                    },
                  })
                }
              />
              {dia}
            </label>
          ))}
        </div>
      </section>
      <section className={`${TARJETA} mt-4`} aria-labelledby="cerrados">
        <h2 id="cerrados" className="text-[19px] font-bold">
          Días cerrados
        </h2>
        <label className="mt-2 flex min-h-12 items-center gap-3 text-[16px]">
          <input
            type="checkbox"
            className="size-6 shrink-0 accent-(--r-marca)"
            checked={f.atiendeFeriados}
            onChange={(e) => cambiar({ atiendeFeriados: e.target.checked })}
          />
          Atiende los feriados
        </label>
        <p className="text-[14px] leading-snug text-(--r-texto-2)">
          Sin marcar, no se ofrecen turnos en los feriados nacionales. Si un feriado sí atiende, el dueño lo abre desde su
          agenda.
        </p>
        <p className="mt-3 text-[14px] leading-snug text-(--r-texto-2)">
          Vacaciones y otros días que ya se saben, cargalos acá. Después, el dueño los marca desde su agenda.
        </p>
        <ul className="mt-3 grid gap-3">
          {f.cierres.map((c, i) => (
            <li key={c.id ?? `nuevo-${i}`} className="rounded-2xl border border-(--r-borde) px-4 py-3">
              {c.id ? (
                <p className="text-[16px] font-semibold">
                  {fecha(c.desde)}
                  {c.hasta !== c.desde && ` al ${fecha(c.hasta)}`}
                </p>
              ) : (
                <div className="grid grid-cols-2 gap-3">
                  <label className={ETIQUETA}>
                    Desde
                    <input
                      type="date"
                      className={CAMPO}
                      value={c.desde}
                      onChange={(e) => cambiar({ cierres: cambiarEn(f.cierres, i, { desde: e.target.value }) })}
                    />
                  </label>
                  <label className={ETIQUETA}>
                    Hasta
                    <input
                      type="date"
                      className={CAMPO}
                      value={c.hasta || c.desde}
                      min={c.desde}
                      onChange={(e) => cambiar({ cierres: cambiarEn(f.cierres, i, { hasta: e.target.value }) })}
                    />
                  </label>
                </div>
              )}
              <button
                type="button"
                className="r-enlace"
                onClick={() =>
                  cambiar({
                    cierres: f.cierres.filter((_, j) => j !== i),
                    quitarCierres: c.id ? [...f.quitarCierres, c.id] : f.quitarCierres,
                  })
                }
              >
                Sacar este cierre
              </button>
            </li>
          ))}
        </ul>
        <button
          type="button"
          className={`${BOTON_SECUNDARIO} mt-3`}
          onClick={() => cambiar({ cierres: [...f.cierres, { id: null, desde: "", hasta: "" }] })}
        >
          Agregar días cerrados
        </button>
      </section>
    </>
  );
}

const fecha = (iso: string) => iso.split("-").reverse().join("/");

function LaSemana({ semana, de, cambiar }: { semana: Semana; de: string; cambiar: (s: Semana) => void }) {
  const ponerDia = (dia: number, ratos: Rato[]) => cambiar(semana.map((r, d) => (d === dia ? ratos : r)));
  const primero = semana.findIndex((r) => r.length > 0);
  return (
    <>
      {primero < 0 && (
        <button
          type="button"
          className={`${BOTON_SECUNDARIO} mb-3`}
          onClick={() =>
            cambiar(
              semana.map((_, d) =>
                d < 5
                  ? [
                      { desde: "09:00", hasta: "13:00" },
                      { desde: "15:00", hasta: "19:00" },
                    ]
                  : [],
              ),
            )
          }
        >
          Arrancar con lunes a viernes, 9 a 13 y 15 a 19
        </button>
      )}
      <ul className="divide-y divide-(--r-borde)">
        {DIAS.map((dia, d) => {
          const ratos = semana[d];
          const abierto = ratos.length > 0;
          return (
            <li key={dia} className="py-2">
              <label className="flex min-h-12 items-center gap-3 text-[16px] font-semibold">
                <input
                  type="checkbox"
                  className="size-6 accent-(--r-marca)"
                  checked={abierto}
                  onChange={(e) =>
                    // Un día que se abre copia el horario del primero abierto: casi siempre es el mismo.
                    ponerDia(d, e.target.checked ? (primero >= 0 ? semana[primero] : [{ desde: "09:00", hasta: "18:00" }]) : [])
                  }
                />
                {dia}
                {!abierto && <span className="font-normal text-(--r-texto-2)">Cerrado</span>}
              </label>
              {ratos.map((r, i) => (
                <div key={i} className="mb-2 flex items-center gap-2">
                  {(["desde", "hasta"] as const).map((punta) => (
                    <input
                      key={punta}
                      type="time"
                      step={300}
                      aria-label={`${dia}${de}, ${punta}${ratos.length > 1 ? ` (${i + 1})` : ""}`}
                      className={`${CAMPO} min-w-0 flex-1`}
                      value={r[punta]}
                      onChange={(e) => ponerDia(d, cambiarEn(ratos, i, { [punta]: e.target.value }))}
                    />
                  ))}
                  {ratos.length > 1 && (
                    <button
                      type="button"
                      className="r-enlace shrink-0"
                      aria-label={`Sacar el horario ${i + 1} del ${dia.toLowerCase()}${de}`}
                      onClick={() => ponerDia(d, ratos.filter((_, j) => j !== i))}
                    >
                      Sacar
                    </button>
                  )}
                </div>
              ))}
              {ratos.length === 1 && (
                <button
                  type="button"
                  className="r-enlace"
                  aria-label={`Agregar un corte al mediodía el ${dia.toLowerCase()}${de}`}
                  onClick={() => {
                    const { desde, hasta } = ratos[0];
                    const tarde = desde < "13:00" && (hasta > "15:00" || hasta === "00:00");
                    ponerDia(
                      d,
                      tarde
                        ? [
                            { desde, hasta: "13:00" },
                            { desde: "15:00", hasta },
                          ]
                        : [...ratos, { desde: "", hasta: "" }],
                    );
                  }}
                >
                  Corta al mediodía
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}
