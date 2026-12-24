import { CAMPO } from "./ui";

// La semana de un profesional, dibujada y para editar. La usan «Mis horarios» (/reservar/agenda/horarios) y el alta.
// - SemanaDibujada: siete columnas, de lunes a domingo, y cada franja un bloque ubicado según la hora. Abajo va lo
//   mismo en palabras («Lunes a viernes de 9 a 13 y de 15 a 19»): es lo que lee un lector de pantalla.
// - EditorDeSemana: por día, sus franjas con dos campos de hora.
// Acá no se pide nada a la API. Lo que se valida es lo mismo que valida ella (api/app/reservas/turnera.py): que cada
// franja termine después de empezar, que no se pisen y que las horas vayan de a 5 minutos. La API tiene la última palabra.

export type Rato = { desde: string; hasta: string };
// Como en la API: dia 0 = lunes … 6 = domingo; «24:00» es la medianoche del final del día.
export type Tramo = Rato & { dia: number };
// De lunes (0) a domingo (6), con las horas como las da un campo de hora; un día sin franjas no atiende.
export type Semana = Rato[][];

export const DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
const LETRAS = ["L", "M", "M", "J", "V", "S", "D"];
const FRANJAS_POR_DIA = 6;
const FORMA_HORA = /^([01]\d|2[0-3]):[0-5]\d$|^24:00$/;

export const minutosDe = (hora: string) => Number(hora.slice(0, 2)) * 60 + Number(hora.slice(3, 5));
const horaDe = (minutos: number) => `${String(Math.floor(minutos / 60)).padStart(2, "0")}:${String(minutos % 60).padStart(2, "0")}`;
// «9» o «9:30»: como se dice.
const horaCorta = (minutos: number) => (minutos % 60 ? `${Math.floor(minutos / 60)}:${String(minutos % 60).padStart(2, "0")}` : `${minutos / 60}`);

// La medianoche del final del día es «24:00» en la API y «00:00» en un campo de hora.
const aCampo = (hora: string) => (hora === "24:00" ? "00:00" : hora);
const deCampo = (hora: string) => (hora === "00:00" ? "24:00" : hora);

export const semanaVacia = (): Semana => Array.from({ length: 7 }, () => []);

export function aSemana(horario: Tramo[]): Semana {
  const semana = semanaVacia();
  for (const t of [...horario].sort((a, b) => a.dia - b.dia || a.desde.localeCompare(b.desde))) {
    if (semana[t.dia]) semana[t.dia].push({ desde: t.desde, hasta: aCampo(t.hasta) });
  }
  return semana;
}

export const ratosParaLaApi = (ratos: Rato[]): Rato[] =>
  ratos.map((r) => ({ desde: r.desde, hasta: deCampo(r.hasta) })).sort((a, b) => a.desde.localeCompare(b.desde));

export const aTramos = (semana: Semana): Tramo[] =>
  semana.flatMap((ratos, dia) => ratosParaLaApi(ratos).map((r) => ({ dia, ...r })));

// --- En palabras ---

// «de 9 a 13 y de 15 a 19»
export function ratosEnTexto(ratos: Rato[]): string {
  return ratosParaLaApi(ratos)
    .map((r) => `de ${horaCorta(minutosDe(r.desde))} a ${horaCorta(minutosDe(r.hasta))}`)
    .join(" y ");
}

function diasEnTexto(dias: number[]): string {
  const nombres = dias.map((d) => DIAS[d].toLowerCase());
  const seguidos = dias.every((d, i) => i === 0 || d === dias[i - 1] + 1);
  if (dias.length > 2 && seguidos) return `${nombres[0]} a ${nombres[nombres.length - 1]}`;
  return nombres.length === 1 ? nombres[0] : `${nombres.slice(0, -1).join(", ")} y ${nombres[nombres.length - 1]}`;
}

// «Lunes a viernes de 9 a 13 y de 15 a 19; sábado de 9 a 12». Sin franjas, «No atiende».
export function semanaEnTexto(horario: Tramo[]): string {
  const semana = aSemana(horario);
  const grupos: { dias: number[]; ratos: string }[] = [];
  semana.forEach((ratos, dia) => {
    if (!ratos.length) return;
    const texto = ratosEnTexto(ratos);
    const igual = grupos.find((g) => g.ratos === texto);
    if (igual) igual.dias.push(dia);
    else grupos.push({ dias: [dia], ratos: texto });
  });
  if (!grupos.length) return "No atiende";
  const todo = grupos.map((g) => `${diasEnTexto(g.dias)} ${g.ratos}`).join("; ");
  return todo.charAt(0).toUpperCase() + todo.slice(1);
}

// --- Lo que no puede entrar (lo mismo que mira la API) ---

// «donde» es cómo se nombra el día en el mensaje: «El lunes», «Ese día».
export function loQueFallaEnLosRatos(ratos: Rato[], donde: string): string | null {
  if (ratos.length > FRANJAS_POR_DIA) return `${donde} tiene más de ${FRANJAS_POR_DIA} franjas: juntá algunas.`;
  const enMinutos: [number, number][] = [];
  for (const r of ratos) {
    if (!r.desde || !r.hasta) return `${donde} falta una hora: completá «desde» y «hasta», o quitá esa franja.`;
    const hasta = deCampo(r.hasta);
    if (!FORMA_HORA.test(r.desde) || !FORMA_HORA.test(hasta)) return `${donde} hay una hora que no se entiende.`;
    const [d, h] = [minutosDe(r.desde), minutosDe(hasta)];
    if (d % 5 || h % 5) return `${donde} hay una hora que no va de a 5 minutos: probá con 9:00, 9:05, 9:10…`;
    if (h <= d) return `${donde} una franja termina antes de empezar: «hasta» tiene que ser más tarde que «desde».`;
    enMinutos.push([d, h]);
  }
  enMinutos.sort((a, b) => a[0] - b[0]);
  for (let i = 1; i < enMinutos.length; i++) {
    if (enMinutos[i][0] < enMinutos[i - 1][1]) return `${donde} dos franjas se pisan: una empieza antes de que termine la otra.`;
  }
  return null;
}

export function loQueFallaEnLaSemana(semana: Semana): string | null {
  for (let dia = 0; dia < semana.length; dia++) {
    const falla = loQueFallaEnLosRatos(semana[dia], `El ${DIAS[dia].toLowerCase()}`);
    if (falla) return falla;
  }
  return null;
}

// --- La semana dibujada ---

export function SemanaDibujada({ horario }: { horario: Tramo[] }) {
  const texto = semanaEnTexto(horario);
  const validos = horario.filter((t) => FORMA_HORA.test(t.desde) && FORMA_HORA.test(t.hasta) && t.dia >= 0 && t.dia <= 6);
  if (!validos.length) {
    return <p className="r-aviso bg-(--r-neutro-fondo) text-(--r-neutro)">No atiende ningún día.</p>;
  }
  // De la primera hora a la última, en horas enteras.
  const abre = Math.floor(Math.min(...validos.map((t) => minutosDe(t.desde))) / 60) * 60;
  const cierra = Math.max(abre + 60, Math.ceil(Math.max(...validos.map((t) => minutosDe(t.hasta))) / 60) * 60);
  const total = cierra - abre;
  const horas = total / 60;
  const alto = Math.min(280, Math.max(150, horas * 22));
  const cada = horas <= 6 ? 1 : horas <= 12 ? 2 : horas <= 18 ? 3 : 4;
  const marcas: number[] = [];
  for (let m = abre; m <= cierra; m += cada * 60) marcas.push(m);
  const lugar = (minutos: number) => `${((minutos - abre) / total) * 100}%`;
  return (
    <figure>
      <div aria-hidden="true" className="grid grid-cols-[26px_repeat(7,minmax(0,1fr))] gap-x-0.5">
        <span />
        {LETRAS.map((letra, dia) => {
          const atiende = validos.some((t) => t.dia === dia);
          return (
            <span
              key={dia}
              className={`pb-1 text-center text-[14px] ${atiende ? "font-bold text-(--r-texto)" : "font-medium text-(--r-texto-2)"}`}
            >
              {letra}
            </span>
          );
        })}
        <div className="relative my-2" style={{ height: alto }}>
          {marcas.map((m) => (
            <span
              key={m}
              className="absolute right-1 -translate-y-1/2 text-[13px] leading-none text-(--r-texto-2) tabular-nums"
              style={{ top: lugar(m) }}
            >
              {m / 60}
            </span>
          ))}
        </div>
        {LETRAS.map((_, dia) => (
          <div key={dia} className="relative my-2 rounded-md bg-(--r-fondo)" style={{ height: alto }}>
            {marcas.slice(1, -1).map((m) => (
              <span key={m} className="absolute inset-x-0 border-t border-(--r-borde)" style={{ top: lugar(m) }} />
            ))}
            {validos
              .filter((t) => t.dia === dia)
              .map((t) => {
                const [d, h] = [minutosDe(t.desde), minutosDe(t.hasta)];
                // Las horas se escriben adentro si el bloque da para dos renglones.
                const entran = ((h - d) / total) * alto >= 40;
                return (
                  <div
                    key={t.desde}
                    className="absolute inset-x-0 flex flex-col items-center justify-between overflow-hidden rounded-md border border-(--r-marca) bg-(--r-marca-suave) py-1 text-[13px] leading-none font-semibold tracking-tight text-(--r-marca) tabular-nums"
                    style={{ top: lugar(d), height: lugar(abre + h - d) }}
                  >
                    {entran && (
                      <>
                        <span>{horaCorta(d)}</span>
                        <span>{horaCorta(h)}</span>
                      </>
                    )}
                  </div>
                );
              })}
          </div>
        ))}
      </div>
      <figcaption className="mt-2 text-[15px] leading-snug text-(--r-texto)">{texto}</figcaption>
    </figure>
  );
}

// --- Para editar ---

// La franja que sigue: la primera, de 9 a 13; después, dos horas más tarde que la anterior y por cuatro horas.
function franjaQueSigue(ratos: Rato[]): Rato {
  if (!ratos.length) return { desde: "09:00", hasta: "13:00" };
  const ultima = ratos[ratos.length - 1];
  if (!FORMA_HORA.test(ultima.hasta) || ultima.hasta === "00:00") return { desde: "", hasta: "" };
  const desde = minutosDe(ultima.hasta) + 120;
  if (desde >= 23 * 60) return { desde: "", hasta: "" };
  return { desde: horaDe(desde), hasta: aCampo(horaDe(Math.min(desde + 240, 24 * 60))) };
}

// Las franjas de un día. «dia» es cómo se lo nombra a quien no ve la pantalla: «el lunes», «ese día».
export function EditorDeRatos({
  ratos,
  cambiar,
  dia,
  minimo = 0,
  children,
}: {
  ratos: Rato[];
  cambiar: (ratos: Rato[]) => void;
  dia: string;
  // Cuántas franjas tienen que quedar: un día suelto lleva al menos una.
  minimo?: number;
  // Otras acciones del día, al lado de «Agregar franja».
  children?: React.ReactNode;
}) {
  const nombre = dia.charAt(0).toUpperCase() + dia.slice(1);
  return (
    <>
      {ratos.map((r, i) => (
        <div key={i} className="mb-2 flex items-center gap-2">
          {(["desde", "hasta"] as const).map((punta) => (
            <input
              key={punta}
              type="time"
              step={300}
              aria-label={`${nombre}, ${punta}${ratos.length > 1 ? ` (${i + 1})` : ""}`}
              // Con menos margen a los costados: en un celular que muestra «03:00 PM», la hora entra entera.
              className={`${CAMPO} mt-0 min-w-0 flex-1 px-2`}
              value={r[punta]}
              onChange={(e) => cambiar(ratos.map((x, j) => (j === i ? { ...x, [punta]: e.target.value } : x)))}
            />
          ))}
          {ratos.length > minimo && (
            <button
              type="button"
              className="r-enlace shrink-0"
              aria-label={`Quitar la franja ${i + 1}, ${dia}`}
              onClick={() => cambiar(ratos.filter((_, j) => j !== i))}
            >
              Quitar
            </button>
          )}
        </div>
      ))}
      <div className="flex flex-wrap gap-x-5">
        {ratos.length < FRANJAS_POR_DIA && (
          <button
            type="button"
            className="r-enlace"
            aria-label={`Agregar franja, ${dia}`}
            onClick={() => cambiar([...ratos, franjaQueSigue(ratos)])}
          >
            Agregar franja
          </button>
        )}
        {children}
      </div>
    </>
  );
}

export function EditorDeSemana({ semana, cambiar }: { semana: Semana; cambiar: (semana: Semana) => void }) {
  const ponerDia = (dia: number, ratos: Rato[]) => cambiar(semana.map((r, d) => (d === dia ? ratos : r)));
  return (
    <ul className="divide-y divide-(--r-borde)">
      {DIAS.map((nombre, d) => {
        const ratos = semana[d] ?? [];
        const dia = `el ${nombre.toLowerCase()}`;
        return (
          <li key={nombre} className="py-2">
            <div className="flex min-h-12 items-center justify-between gap-3">
              <h4 className="text-[16px] font-bold">{nombre}</h4>
              {ratos.length ? (
                <button type="button" className="r-enlace" aria-label={`No atiende ${dia}`} onClick={() => ponerDia(d, [])}>
                  No atiende
                </button>
              ) : (
                <span className="text-[15px] text-(--r-texto-2)">No atiende</span>
              )}
            </div>
            <EditorDeRatos ratos={ratos} cambiar={(nuevos) => ponerDia(d, nuevos)} dia={dia}>
              {d < 5 && ratos.length > 0 && (
                <button
                  type="button"
                  className="r-enlace text-left"
                  aria-label={`Copiar a los demás días de semana el horario del ${nombre.toLowerCase()}`}
                  onClick={() => cambiar(semana.map((r, otro) => (otro < 5 ? ratos.map((x) => ({ ...x })) : r)))}
                >
                  Copiar a los demás días de semana
                </button>
              )}
            </EditorDeRatos>
          </li>
        );
      })}
    </ul>
  );
}
