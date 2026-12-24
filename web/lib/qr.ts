// Código QR sin dependencias, para el QR de la portada: modo byte, corrección de errores M y versiones 1 a 6
// (hasta 106 bytes, de sobra para un link). Se arma al compilar; al navegador le llega solo el dibujo.
// Lo controla scripts/probar-qr.mjs contra un QR ya verificado con un lector.

/** Por versión (M): códigos de corrección por bloque y cuántos códigos de datos lleva cada bloque. */
const VERSIONES = [
  { correccion: 10, bloques: [16] },
  { correccion: 16, bloques: [28] },
  { correccion: 26, bloques: [44] },
  { correccion: 18, bloques: [32, 32] },
  { correccion: 24, bloques: [43, 43] },
  { correccion: 16, bloques: [27, 27, 27, 27] },
];

// Cuerpo de Galois de 256 elementos (polinomio 0x11d), para Reed-Solomon.
const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
for (let i = 0, x = 1; i < 255; i++) {
  EXP[i] = EXP[i + 255] = x;
  LOG[x] = i;
  x <<= 1;
  if (x & 0x100) x ^= 0x11d;
}
const por = (a: number, b: number) => (a && b ? EXP[LOG[a] + LOG[b]] : 0);

/** Los códigos de corrección de un bloque: el resto de dividir por el polinomio generador. */
function codigosDeCorreccion(datos: number[], cuantos: number): number[] {
  let generador = [1];
  for (let i = 0; i < cuantos; i++) {
    const siguiente = new Array<number>(generador.length + 1).fill(0);
    generador.forEach((coeficiente, j) => {
      siguiente[j] ^= coeficiente;
      siguiente[j + 1] ^= por(coeficiente, EXP[i]);
    });
    generador = siguiente;
  }
  const resto = new Array<number>(cuantos).fill(0);
  for (const dato of datos) {
    const factor = dato ^ resto[0];
    resto.shift();
    resto.push(0);
    for (let j = 0; j < cuantos; j++) resto[j] ^= por(generador[j + 1], factor);
  }
  return resto;
}

/** Todos los códigos, en el orden en que van al dibujo: datos intercalados entre bloques y después la corrección. */
function codigos(bytes: number[], version: number): number[] {
  const { correccion, bloques } = VERSIONES[version - 1];
  const capacidad = bloques.reduce((a, b) => a + b, 0);
  const bits: number[] = [];
  const sumar = (valor: number, largo: number) => {
    for (let i = largo - 1; i >= 0; i--) bits.push((valor >> i) & 1);
  };
  sumar(0b0100, 4); // modo byte
  sumar(bytes.length, 8);
  for (const b of bytes) sumar(b, 8);
  sumar(0, Math.min(4, capacidad * 8 - bits.length));
  while (bits.length % 8) bits.push(0);
  const datos: number[] = [];
  for (let i = 0; i < bits.length; i += 8) datos.push(parseInt(bits.slice(i, i + 8).join(""), 2));
  for (let relleno = 0xec; datos.length < capacidad; relleno ^= 0xec ^ 0x11) datos.push(relleno);

  const partes: number[][] = [];
  let desde = 0;
  for (const largo of bloques) {
    partes.push(datos.slice(desde, desde + largo));
    desde += largo;
  }
  const correcciones = partes.map((p) => codigosDeCorreccion(p, correccion));
  const salida: number[] = [];
  for (let i = 0; i < Math.max(...bloques); i++) for (const p of partes) if (i < p.length) salida.push(p[i]);
  for (let i = 0; i < correccion; i++) for (const c of correcciones) salida.push(c[i]);
  return salida;
}

const MASCARAS: ((y: number, x: number) => boolean)[] = [
  (y, x) => (y + x) % 2 === 0,
  (y) => y % 2 === 0,
  (_, x) => x % 3 === 0,
  (y, x) => (y + x) % 3 === 0,
  (y, x) => (Math.floor(y / 2) + Math.floor(x / 3)) % 2 === 0,
  (y, x) => ((y * x) % 2) + ((y * x) % 3) === 0,
  (y, x) => (((y * x) % 2) + ((y * x) % 3)) % 2 === 0,
  (y, x) => (((y + x) % 2) + ((y * x) % 3)) % 2 === 0,
];

/** Qué tan difícil de leer queda el dibujo (las cuatro reglas del estándar): se elige la máscara que menos suma. */
function penalidad(m: boolean[][]): number {
  const n = m.length;
  let total = 0;
  const lineas = [...m, ...m.map((_, x) => m.map((fila) => fila[x]))];
  for (const linea of lineas) {
    let racha = 1;
    for (let i = 1; i <= n; i++) {
      if (i < n && linea[i] === linea[i - 1]) racha++;
      else {
        if (racha >= 5) total += racha - 2;
        racha = 1;
      }
    }
    const texto = linea.map((v) => (v ? "1" : "0")).join("");
    for (const patron of ["10111010000", "00001011101"]) {
      for (let i = texto.indexOf(patron); i >= 0; i = texto.indexOf(patron, i + 1)) total += 40;
    }
  }
  for (let y = 0; y < n - 1; y++) {
    for (let x = 0; x < n - 1; x++) {
      if (m[y][x] === m[y][x + 1] && m[y][x] === m[y + 1][x] && m[y][x] === m[y + 1][x + 1]) total += 3;
    }
  }
  const oscuros = m.flat().filter(Boolean).length;
  total += Math.floor(Math.abs((oscuros * 100) / (n * n) - 50) / 5) * 10;
  return total;
}

/** La matriz del QR (true = módulo oscuro), sin el margen blanco. null si el texto no entra en la versión 6. */
export function qr(texto: string): boolean[][] | null {
  const bytes = Array.from(new TextEncoder().encode(texto));
  const version = VERSIONES.findIndex((v) => bytes.length + 2 <= v.bloques.reduce((a, b) => a + b, 0)) + 1;
  if (!version) return null;
  const n = 17 + 4 * version;
  const base = Array.from({ length: n }, () => new Array<boolean>(n).fill(false));
  const fijo = Array.from({ length: n }, () => new Array<boolean>(n).fill(false));
  const poner = (m: boolean[][], x: number, y: number, oscuro: boolean) => {
    if (x < 0 || y < 0 || x >= n || y >= n) return;
    m[y][x] = oscuro;
    fijo[y][x] = true;
  };

  // Los tres ojos, con su borde blanco.
  for (const [ox, oy] of [[0, 0], [n - 7, 0], [0, n - 7]]) {
    for (let dy = -1; dy <= 7; dy++) {
      for (let dx = -1; dx <= 7; dx++) {
        const borde = Math.max(Math.abs(dx - 3), Math.abs(dy - 3));
        poner(base, ox + dx, oy + dy, borde !== 2 && borde <= 3);
      }
    }
  }
  // Las líneas de sincronismo y, desde la versión 2, el ojo chico de abajo a la derecha.
  for (let i = 8; i < n - 8; i++) {
    poner(base, i, 6, i % 2 === 0);
    poner(base, 6, i, i % 2 === 0);
  }
  if (version > 1) {
    for (let dy = -2; dy <= 2; dy++) {
      for (let dx = -2; dx <= 2; dx++) poner(base, n - 7 + dx, n - 7 + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
    }
  }
  // El lugar de los 15 bits de formato (se escriben al final, con cada máscara) y el módulo siempre oscuro.
  for (let i = 0; i < 9; i++) {
    if (!fijo[8][i]) poner(base, i, 8, false);
    if (!fijo[i][8]) poner(base, 8, i, false);
  }
  for (let i = 0; i < 8; i++) {
    poner(base, n - 1 - i, 8, false);
    poner(base, 8, n - 1 - i, false);
  }
  poner(base, 8, n - 8, true);

  // Los datos, en zigzag desde abajo a la derecha, de a dos columnas (la 6 es de sincronismo: se saltea).
  const bits = codigos(bytes, version).flatMap((c) => Array.from({ length: 8 }, (_, i) => ((c >> (7 - i)) & 1) === 1));
  let cual = 0;
  let subiendo = true;
  for (let derecha = n - 1; derecha >= 1; derecha -= 2) {
    if (derecha === 6) derecha = 5;
    for (let paso = 0; paso < n; paso++) {
      const y = subiendo ? n - 1 - paso : paso;
      for (const x of [derecha, derecha - 1]) {
        if (!fijo[y][x]) base[y][x] = bits[cual++] ?? false;
      }
    }
    subiendo = !subiendo;
  }

  let mejor: boolean[][] | null = null;
  let menor = Infinity;
  MASCARAS.forEach((mascara, numero) => {
    const m = base.map((fila, y) => fila.map((v, x) => (fijo[y][x] ? v : v !== mascara(y, x))));
    // Formato: corrección M (00) y el número de máscara, con su código BCH y la máscara fija del estándar.
    let resto = numero << 10;
    for (let i = 14; i >= 10; i--) if ((resto >> i) & 1) resto ^= 0x537 << (i - 10);
    const formato = ((numero << 10) | resto) ^ 0x5412;
    const bit = (i: number) => ((formato >> i) & 1) === 1;
    for (let i = 0; i <= 5; i++) m[i][8] = bit(i);
    m[7][8] = bit(6);
    m[8][8] = bit(7);
    m[8][7] = bit(8);
    for (let i = 9; i < 15; i++) m[8][14 - i] = bit(i);
    for (let i = 0; i < 8; i++) m[8][n - 1 - i] = bit(i);
    for (let i = 8; i < 15; i++) m[n - 15 + i][8] = bit(i);
    const p = penalidad(m);
    if (p < menor) {
      menor = p;
      mejor = m;
    }
  });
  return mejor;
}

/** El dibujo para un <path> de SVG, con un módulo por unidad: una tira por cada tramo oscuro de cada fila. */
export function trazoQr(matriz: boolean[][]): string {
  let d = "";
  matriz.forEach((fila, y) => {
    for (let x = 0; x < fila.length; x++) {
      if (!fila[x]) continue;
      let largo = 1;
      while (fila[x + largo]) largo++;
      d += `M${x} ${y}h${largo}v1H${x}z`;
      x += largo;
    }
  });
  return d;
}
