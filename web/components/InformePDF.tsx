// Versión PDF del informe (A4). Se arma en el navegador con @react-pdf/renderer, así se descarga
// o se comparte por WhatsApp desde el celular sin pasar por "Imprimir".
import { Circle, Document, Line, Link, Page, Path, Polyline, Rect, StyleSheet, Svg, Text, View } from "@react-pdf/renderer";
import { LOGOS } from "@/components/logos-datos";
import { fecha, fechaCorta, linkWhatsApp, NIVELES, telefonoLegible, type Diagnostico } from "@/lib/api";
import {
  contraAnterior,
  ejemplo,
  esDemo,
  evolucionHasta,
  frasePorNivel,
  hallazgo,
  matriz,
  nombreMotor,
  numeroContacto,
  PLAN_PERSONALIZADO,
  SI_DAS_TURNOS,
  planes,
  precioPrimerMes,
  quienReserva,
  textoContratar,
  textoPersonalizado,
  sustantivo,
  textoDatos,
} from "@/lib/informe";
import { ID_EJEMPLO, NOTA_PRECIOS, PRECIOS_AFUERA, RESERVAS_BETA } from "@/lib/portada";

const MARCA = "#5b21b6";
const TINTA = "#0f172a";
const GRIS = "#64748b";
const LINEA = "#e2e8f0";

const s = StyleSheet.create({
  pagina: { paddingTop: 36, paddingBottom: 44, paddingHorizontal: 40, fontFamily: "Helvetica", fontSize: 10, color: TINTA },
  chico: { fontSize: 8.5, color: GRIS },
  titulo: { fontFamily: "Helvetica-Bold", fontSize: 22, marginTop: 4 },
  subtitulo: { fontSize: 10.5, color: "#475569", marginTop: 4, lineHeight: 1.35 },
  seccion: { marginTop: 18 },
  h2: { fontFamily: "Helvetica-Bold", fontSize: 12.5, marginBottom: 6 },
  parrafo: { fontSize: 10, lineHeight: 1.45, color: "#334155" },
  fila: { flexDirection: "row" },
  pie: { position: "absolute", bottom: 20, left: 40, right: 40, fontSize: 7.5, color: GRIS, textAlign: "center" },
});

function arco(cx: number, cy: number, r: number, p: number): string {
  const t = Math.max(0.0001, Math.min(0.9999, p)) * 2 * Math.PI;
  const x = cx + r * Math.sin(t);
  const y = cy - r * Math.cos(t);
  return `M ${cx} ${cy - r} A ${r} ${r} 0 ${p > 0.5 ? 1 : 0} 1 ${x.toFixed(2)} ${y.toFixed(2)}`;
}

function LogoPDF({ alto }: { alto: number }) {
  const l = LOGOS.aparece;
  return (
    <Svg width={(alto * l.ancho) / l.alto} height={alto} viewBox={`0 0 ${l.ancho} ${l.alto}`}>
      {[...l.marca, ...l.palabra].map((t, i) => (
        <Path key={i} d={t.d} fill={t.fill} />
      ))}
    </Svg>
  );
}

function AnilloPDF({ puntaje, color }: { puntaje: number; color: string }) {
  const lado = 92;
  return (
    <View style={{ width: lado, height: lado }}>
      <Svg width={lado} height={lado} viewBox="0 0 120 120">
        <Circle cx={60} cy={60} r={50} stroke={LINEA} strokeWidth={11} fill="none" />
        {puntaje > 0 && <Path d={arco(60, 60, 50, puntaje / 100)} stroke={color} strokeWidth={11} fill="none" />}
      </Svg>
      <View style={{ position: "absolute", top: 0, left: 0, width: lado, height: lado, justifyContent: "center", alignItems: "center" }}>
        <Text style={{ fontFamily: "Helvetica-Bold", fontSize: 24 }}>{puntaje}</Text>
        <Text style={{ fontSize: 7.5, color: GRIS }}>de 100</Text>
      </View>
    </View>
  );
}

function GraficoPDF({ d }: { d: Diagnostico }) {
  const puntos = evolucionHasta(d);
  const ancho = 515;
  const alto = 130;
  const m = { izq: 24, der: 12, arr: 14, aba: 20 };
  const w = ancho - m.izq - m.der;
  const h = alto - m.arr - m.aba;
  const x = (i: number) => m.izq + (puntos.length === 1 ? w / 2 : (i / (puntos.length - 1)) * w);
  const y = (v: number) => m.arr + h - (v / 100) * h;
  return (
    <Svg width={ancho} height={alto}>
      <Rect x={m.izq} y={y(30)} width={w} height={y(0) - y(30)} fill="#fef2f2" />
      <Rect x={m.izq} y={y(60)} width={w} height={y(30) - y(60)} fill="#fffbeb" />
      <Rect x={m.izq} y={y(100)} width={w} height={y(60) - y(100)} fill="#ecfdf5" />
      {[0, 30, 60, 100].map((v) => (
        <Line key={v} x1={m.izq} x2={m.izq + w} y1={y(v)} y2={y(v)} stroke={LINEA} strokeWidth={0.6} />
      ))}
      {[0, 30, 60, 100].map((v) => (
        <Text key={`t${v}`} x={m.izq - 4} y={y(v) + 2.5} style={{ fontSize: 6.5 }} fill={GRIS} textAnchor="end">
          {String(v)}
        </Text>
      ))}
      {puntos.length > 1 && (
        <Polyline
          points={puntos.map((p, i) => `${x(i)},${y(p.puntaje ?? 0)}`).join(" ")}
          stroke={MARCA}
          strokeWidth={1.8}
          fill="none"
        />
      )}
      {puntos.map((p, i) => (
        <Circle key={p.id} cx={x(i)} cy={y(p.puntaje ?? 0)} r={3.2} fill={MARCA} />
      ))}
      {puntos.map((p, i) => (
        <Text key={`v${p.id}`} x={x(i)} y={y(p.puntaje ?? 0) - 6} style={{ fontSize: 7.5 }} fill={TINTA} textAnchor="middle">
          {String(p.puntaje)}
        </Text>
      ))}
      {puntos.map((p, i) => (
        <Text key={`f${p.id}`} x={x(i)} y={alto - 6} style={{ fontSize: 6.5 }} fill={GRIS} textAnchor="middle">
          {fechaCorta(p.fecha)}
        </Text>
      ))}
    </Svg>
  );
}

export function InformePDF({ d }: { d: Diagnostico }) {
  const r = d.resumen!;
  const nivel = d.nivel ?? "rojo";
  const color = NIVELES[nivel].color;
  const filas = matriz(d);
  const ej = ejemplo(d);
  const evo = evolucionHasta(d);
  const anterior = contraAnterior(d);
  const oferta = d.oferta;
  const contacto = oferta ? numeroContacto(oferta) : "";
  const motores = d.motores.map((m) => nombreMotor(m.nombre));
  const listaMotores = motores.length > 1 ? `${motores.slice(0, -1).join(", ")} y ${motores[motores.length - 1]}` : motores[0];
  const anchoMotor = 62;
  // Los precios de afuera van solo en el informe de ejemplo, igual que en la página: los reales no cambian.
  const esEjemplo = d.id === ID_EJEMPLO;

  return (
    <Document title={`Diagnóstico de ${d.local}`} author="Aparecé" language="es-AR">
      <Page size="A4" style={s.pagina}>
        <View style={[s.fila, { justifyContent: "space-between", alignItems: "center" }]}>
          <LogoPDF alto={22} />
          <Text style={s.chico}>Diagnóstico de visibilidad en IA</Text>
        </View>

        <Text style={s.titulo}>{d.local}</Text>
        <Text style={s.subtitulo}>
          {d.rubro_nombre} en {d.zona}. Medido el {fecha(d.creado)} en {listaMotores}.
        </Text>

        <View
          wrap={false}
          style={[s.fila, s.seccion, { borderTopWidth: 1, borderBottomWidth: 1, borderColor: LINEA, paddingVertical: 14, alignItems: "center" }]}
        >
          <View style={{ flex: 1, paddingRight: 16 }}>
            <Text style={{ fontFamily: "Helvetica-Bold", fontSize: 15, lineHeight: 1.25 }}>{hallazgo(d)}</Text>
            <Text style={[s.parrafo, { marginTop: 5 }]}>{frasePorNivel(nivel, d.zona, d.rubro)}</Text>
            {anterior && (
              <Text style={[s.parrafo, { marginTop: 4, fontFamily: "Helvetica-Bold" }]}>
                {anterior.diferencia > 0
                  ? `Subiste ${anterior.diferencia} puntos desde la medición del ${anterior.fecha}.`
                  : anterior.diferencia < 0
                    ? `Bajaste ${-anterior.diferencia} puntos desde la medición del ${anterior.fecha}.`
                    : `Mismo puntaje que en la medición del ${anterior.fecha}.`}
              </Text>
            )}
            <View style={[s.fila, { marginTop: 10 }]}>
              {(
                [
                  ["Visibilidad", r.visibilidad, 60],
                  ["Posición", r.posicion, 20],
                  ["Exactitud", r.exactitud, 20],
                ] as const
              ).map(([nombre, valor, maximo]) => (
                <View key={nombre} style={{ flex: 1, marginRight: 12 }}>
                  <Text style={{ fontFamily: "Helvetica-Bold", fontSize: 8.5 }}>{nombre}</Text>
                  <Text style={{ fontSize: 8.5, color: "#334155", marginTop: 1 }}>
                    {Math.round(valor)} de {maximo}
                  </Text>
                  <View style={{ height: 3.5, backgroundColor: "#f1f5f9", borderRadius: 2, marginTop: 3 }}>
                    <View style={{ height: 3.5, width: `${(valor / maximo) * 100}%`, backgroundColor: MARCA, borderRadius: 2 }} />
                  </View>
                </View>
              ))}
            </View>
          </View>
          <View style={{ alignItems: "center" }}>
            <AnilloPDF puntaje={d.puntaje ?? 0} color={color} />
            <Text style={{ fontFamily: "Helvetica-Bold", fontSize: 8.5, color, marginTop: 4 }}>{NIVELES[nivel].etiqueta}</Text>
          </View>
        </View>

        {ej && (
          <View wrap={false} style={[s.seccion, { backgroundColor: "#f8fafc", borderRadius: 8, padding: 12 }]}>
            <Text style={s.h2}>Lo que ve un cliente cuando pregunta</Text>
            <Text style={s.chico}>Le preguntamos a {ej.motor}:</Text>
            <Text style={{ fontFamily: "Helvetica-Bold", fontSize: 11, marginTop: 2 }}>«{ej.consulta}»</Text>
            <Text style={[s.chico, { marginTop: 8 }]}>Respondió recomendando, en este orden:</Text>
            {ej.negocios.map((n, i) => (
              <View key={`${n}-${i}`} style={[s.fila, { marginTop: 3 }]}>
                <Text style={{ width: 14, fontSize: 9, color: GRIS }}>{i + 1}</Text>
                <Text
                  style={{
                    fontSize: 10,
                    fontFamily: ej.aparece && ej.posicion === i + 1 ? "Helvetica-Bold" : "Helvetica",
                    color: ej.aparece && ej.posicion === i + 1 ? MARCA : TINTA,
                  }}
                >
                  {n}
                </Text>
              </View>
            ))}
            {!ej.aparece && (
              <Text style={{ fontFamily: "Helvetica-Bold", fontSize: 10.5, color: "#b91c1c", marginTop: 8 }}>
                {d.local} no aparece en la respuesta.
              </Text>
            )}
          </View>
        )}

        <View style={s.seccion}>
          <Text style={s.h2}>Las {r.respuestas} respuestas, una por una</Text>
          <View style={[s.fila, { borderBottomWidth: 1, borderColor: "#cbd5e1", paddingBottom: 3 }]}>
            <Text style={[s.chico, { flex: 1 }]}>Pregunta</Text>
            {motores.map((m) => (
              <Text key={m} style={[s.chico, { width: anchoMotor, textAlign: "center" }]}>
                {m}
              </Text>
            ))}
          </View>
          {filas.map((f) => (
            <View key={f.numero} wrap={false} style={[s.fila, { borderBottomWidth: 0.6, borderColor: "#f1f5f9", paddingVertical: 3.5 }]}>
              <Text style={{ flex: 1, fontSize: 9, paddingRight: 6, lineHeight: 1.3 }}>{f.consulta}</Text>
              {f.celdas.map((c, i) => (
                <Text
                  key={i}
                  style={{
                    width: anchoMotor,
                    textAlign: "center",
                    fontSize: 9,
                    fontFamily: c.aparece ? "Helvetica-Bold" : "Helvetica",
                    color: c.aparece ? "#047857" : c.error ? "#94a3b8" : "#b91c1c",
                  }}
                >
                  {c.texto}
                </Text>
              ))}
            </View>
          ))}
        </View>

        <View wrap={false} style={[s.fila, s.seccion]}>
          <View style={{ flex: 1, paddingRight: 14 }}>
            <Text style={s.h2}>Quién aparece en tu lugar</Text>
            {r.competidores.length ? (
              r.competidores.slice(0, 5).map((c) => (
                <View key={c.nombre} style={[s.fila, { justifyContent: "space-between", marginTop: 2.5 }]}>
                  <Text style={{ fontSize: 9.5, flex: 1, paddingRight: 6 }}>{c.nombre}</Text>
                  <Text style={s.chico}>
                    {c.veces} {c.veces === 1 ? "respuesta" : "respuestas"}
                  </Text>
                </View>
              ))
            ) : (
              <Text style={s.parrafo}>Ningún local se repite en las respuestas.</Text>
            )}
          </View>
          <View style={{ flex: 1, paddingLeft: 14 }}>
            <Text style={s.h2}>De dónde saca la información</Text>
            {r.fuentes.length ? (
              Array.from(
                r.fuentes.reduce((mapa, f) => mapa.set(f.tipo, (mapa.get(f.tipo) ?? 0) + f.veces), new Map<string, number>()),
              )
                .sort((a, b) => b[1] - a[1])
                .slice(0, 5)
                .map(([tipo, veces]) => (
                  <View key={tipo} style={[s.fila, { justifyContent: "space-between", marginTop: 2.5 }]}>
                    <Text style={{ fontSize: 9.5, flex: 1, paddingRight: 6 }}>{tipo}</Text>
                    <Text style={s.chico}>
                      {veces} {veces === 1 ? "cita" : "citas"}
                    </Text>
                  </View>
                ))
            ) : (
              <Text style={s.parrafo}>Las respuestas no citaron fuentes.</Text>
            )}
          </View>
        </View>

        <View wrap={false} style={s.seccion}>
          <Text style={s.h2}>Lo que la IA dice de tu {sustantivo(d.rubro).uno}</Text>
          <Text style={s.parrafo}>{textoDatos(d)}</Text>
        </View>

        <View wrap={false} style={s.seccion}>
          <Text style={s.h2}>Lo que más te sumaría, en orden</Text>
          {r.acciones.map((a, i) => (
            <View key={a.corto} style={[s.fila, { marginTop: 4 }]}>
              <Text style={{ width: 16, fontFamily: "Helvetica-Bold", color: MARCA }}>{i + 1}.</Text>
              <Text style={[s.parrafo, { flex: 1 }]}>{a.detalle}</Text>
            </View>
          ))}
        </View>

        <View wrap={false} style={s.seccion}>
          <Text style={s.h2}>Evolución del puntaje</Text>
          <Text style={s.parrafo}>
            {evo.length > 1
              ? `Cada punto es una medición mensual ${sustantivo(d.rubro).femenino ? "de la misma" : "del mismo"} ${sustantivo(d.rubro).uno}.`
              : "Es la primera medición: el mes que viene se compara contra esta."}
          </Text>
          {evo.length > 1 && (
            <View style={{ marginTop: 6 }}>
              <GraficoPDF d={d} />
            </View>
          )}
        </View>

        {oferta && (
          <View wrap={false} style={[s.seccion, { backgroundColor: MARCA, borderRadius: 10, padding: 16 }]}>
            <Text style={{ fontFamily: "Helvetica-Bold", fontSize: 15, color: "#ffffff" }}>Cómo seguimos</Text>
            <Text style={{ fontSize: 9.5, color: "#ede9fe", marginTop: 3, lineHeight: 1.4 }}>
              Medimos todos los meses y trabajamos las señales que usa la IA para recomendar.
            </Text>
            {oferta.promo ? (
              <Text
                style={{
                  alignSelf: "flex-start",
                  marginTop: 8,
                  backgroundColor: "#ffffff",
                  color: MARCA,
                  fontFamily: "Helvetica-Bold",
                  fontSize: 9,
                  paddingVertical: 4,
                  paddingHorizontal: 9,
                  borderRadius: 10,
                }}
              >
                {oferta.promo}
              </Text>
            ) : null}
            <View style={[s.fila, { marginTop: 10 }]}>
              {planes(oferta, quienReserva(d.rubro)).map((p, i) => (
                <View
                  key={p.nombre}
                  style={{ flex: 1, backgroundColor: "#6d3cc4", borderRadius: 8, padding: 10, marginLeft: i ? 10 : 0 }}
                >
                  <Text style={{ fontFamily: "Helvetica-Bold", fontSize: 11, color: "#ffffff" }}>Plan {p.nombre}</Text>
                  <Text style={{ fontFamily: "Helvetica-Bold", fontSize: 13, color: "#ffffff", marginTop: 3 }}>{p.precio}</Text>
                  <Text style={{ fontSize: 8, color: "#ddd6fe" }}>por mes</Text>
                  {p.anual ? (
                    <Text style={{ fontSize: 8.5, color: "#ffffff", marginTop: 2 }}>o {p.anual} pagando el año</Text>
                  ) : null}
                  {oferta.promo && precioPrimerMes(p.precio) ? (
                    <Text style={{ fontSize: 8.5, color: "#ffffff", marginTop: 2 }}>
                      Primer mes: {precioPrimerMes(p.precio)} con la promo
                    </Text>
                  ) : null}
                  {esEjemplo && PRECIOS_AFUERA[p.clave] ? (
                    <Text style={{ fontSize: 8, color: "#ddd6fe", marginTop: 3, lineHeight: 1.35 }}>
                      Fuera de Argentina: {PRECIOS_AFUERA[p.clave].mes} por mes. Primer mes:{" "}
                      {PRECIOS_AFUERA[p.clave].primerMes} con el 50% de descuento
                    </Text>
                  ) : null}
                  {p.condicion ? (
                    <Text style={{ fontSize: 8.5, color: "#ffffff", fontFamily: "Helvetica-Bold", marginTop: 2 }}>
                      {p.condicion}
                    </Text>
                  ) : null}
                  {p.puntos.map((x) => (
                    <Text key={x} style={{ fontSize: 8.5, color: "#f5f3ff", marginTop: 4, lineHeight: 1.35 }}>
                      · {x}
                    </Text>
                  ))}
                  {p.siDasTurnos ? (
                    <Text style={{ fontSize: 8.5, color: "#ffffff", fontFamily: "Helvetica-Bold", marginTop: 6 }}>
                      {SI_DAS_TURNOS}
                    </Text>
                  ) : null}
                  {(p.siDasTurnos ?? []).map((x) => (
                    <Text key={x} style={{ fontSize: 8.5, color: "#f5f3ff", marginTop: 4, lineHeight: 1.35 }}>
                      · {x}
                    </Text>
                  ))}
                  {p.nota ? (
                    <Text style={{ fontSize: 7.5, color: "#ddd6fe", marginTop: 5, lineHeight: 1.35 }}>{p.nota}</Text>
                  ) : null}
                  {contacto ? (
                    <Link
                      src={linkWhatsApp(textoContratar(d.local, p.nombre), contacto)}
                      style={{ fontSize: 8.5, color: "#ffffff", fontFamily: "Helvetica-Bold", marginTop: 7 }}
                    >
                      Quiero el plan {p.nombre}
                    </Link>
                  ) : null}
                </View>
              ))}
            </View>
            {/* El tercer plan no tiene precio: se arma con cada negocio. */}
            <View style={{ backgroundColor: "#6d3cc4", borderRadius: 8, padding: 10, marginTop: 10 }}>
              <Text style={{ fontFamily: "Helvetica-Bold", fontSize: 11, color: "#ffffff" }}>
                Plan {PLAN_PERSONALIZADO.nombre}: {PLAN_PERSONALIZADO.enLugarDelPrecio.toLowerCase()}
              </Text>
              <Text style={{ fontSize: 8.5, color: "#ffffff", marginTop: 3, lineHeight: 1.35 }}>
                {PLAN_PERSONALIZADO.paraQuien}
              </Text>
              {PLAN_PERSONALIZADO.puntos.map((x) => (
                <Text key={x} style={{ fontSize: 8.5, color: "#f5f3ff", marginTop: 4, lineHeight: 1.35 }}>
                  · {x}
                </Text>
              ))}
              {contacto ? (
                <Link
                  src={linkWhatsApp(textoPersonalizado(d.local), contacto)}
                  style={{ fontSize: 8.5, color: "#ffffff", fontFamily: "Helvetica-Bold", marginTop: 7 }}
                >
                  Quiero armar mi plan
                </Link>
              ) : null}
            </View>
            <Text style={{ fontSize: 8, color: "#ede9fe", marginTop: 8, lineHeight: 1.35 }}>
              {RESERVAS_BETA.titulo}. {RESERVAS_BETA.detalle}
            </Text>
            {esEjemplo ? (
              <Text style={{ fontSize: 8, color: "#ddd6fe", marginTop: 4, lineHeight: 1.35 }}>
                {NOTA_PRECIOS}
              </Text>
            ) : null}
            <Text style={{ fontSize: 9, color: "#ede9fe", marginTop: 9 }}>
              {contacto
                ? `Escribinos por WhatsApp al ${telefonoLegible(contacto)} para arrancar.`
                : "Para arrancar, respondé el mensaje con el que te llegó este informe."}
            </Text>
          </View>
        )}

        <View style={[s.seccion, { marginTop: 14 }]}>
          {esDemo(d) && (
            <Text style={{ fontSize: 8.5, color: "#92400e", marginBottom: 4 }}>
              Informe de ejemplo: las respuestas son simuladas y los negocios, inventados.
            </Text>
          )}
          <Text style={[s.chico, { lineHeight: 1.4 }]}>
            Las respuestas de la IA cambian con el tiempo: este diagnóstico es una foto del {fecha(d.creado)}. No podemos
            prometer que la IA te nombre; medimos y mejoramos las señales que suele usar.
          </Text>
          {oferta?.firma ? <Text style={[s.chico, { marginTop: 4, fontFamily: "Helvetica-Bold" }]}>{oferta.firma}</Text> : null}
        </View>

        <Text
          style={s.pie}
          fixed
          render={({ pageNumber, totalPages }) => `Aparecé · ${d.local} · página ${pageNumber} de ${totalPages}`}
        />
      </Page>
    </Document>
  );
}
