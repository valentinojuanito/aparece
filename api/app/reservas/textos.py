"""Regla 5: lo que carga el negocio se limpia y viaja como dato, en su campo. Nunca se pega al texto de una tool."""

import unicodedata

# Caracteres de marcado que ningún nombre necesita y que sirven para simular etiquetas o bloques de código.
_MARCADO = "<>`"
# Signos que se ven igual que «<» y «>» y que Unicode no da por equivalentes a ellos: ˂ ˃ (modificadores), ᐸ ᐳ (silabario
# canadiense), ⟨ ⟩ (ángulos matemáticos), 〈 〉 y 〈 〉 (ángulos de CJK y técnicos), ❬ ❭ ❮ ❯ ❰ ❱ (ornamentales) y ⧼ ⧽
# (ángulos curvos); y los que se ven como «`»: ˋ ‵ ˴. Las comillas ‹ › y « », y las de título del chino 《 》, no van
# acá: son de uso normal.
_PARECIDOS_AL_MARCADO = {0x02C2, 0x02C3, 0x1438, 0x1433, 0x27E8, 0x27E9, 0x3008, 0x3009, 0x2329, 0x232A,
                         *range(0x276C, 0x2772), 0x29FC, 0x29FD, 0x02CB, 0x2035, 0x02F4}
# Invisibles que Unicode no pone en la categoría C (los cuenta como letras, símbolos o marcas): rellenos coreanos, braille
# en blanco, unidor de grafemas y selectores de variación, que detrás de un emoji esconden un byte cada uno.
# U+FE0F queda afuera de la lista: es el que hace que «❤️» se vea como emoji y, siendo uno solo, no esconde nada.
_INVISIBLES = {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180B, 0x180C, 0x180D, 0x180F, 0x2800, 0x3164, 0xFFA0,
               *range(0xFE00, 0xFE0F), *range(0xE0100, 0xE01F0)}


def _es_marcado(letra: str) -> bool:
    """Un signo de _MARCADO, escrito como sea: también sus formas anchas y chicas (＜ ＞ ｀ ﹤ ﹥) y con una barra encima
    (≮ ≯), que para Unicode son el mismo signo (su forma de compatibilidad, NFKD, lo contiene), y los que se ven igual.
    Se mira letra por letra: el texto no se pasa a NFKD, que cambiaría «º», «½», «²» o «…»."""
    return (letra in _MARCADO or ord(letra) in _PARECIDOS_AL_MARCADO
            or (not letra.isascii() and any(signo in _MARCADO for signo in unicodedata.normalize("NFKD", letra))))


def limpiar(texto: str | None, largo: int = 120) -> str:
    """Deja el texto en una sola línea, sin caracteres invisibles ni de marcado, y lo corta a «largo».

    No es un filtro de intenciones: un nombre puede seguir diciendo cualquier cosa. Por eso además viaja siempre
    como campo de la respuesta y la descripción de cada tool avisa que esos campos son datos.
    """
    if not texto:
        return ""
    visible = []
    for letra in unicodedata.normalize("NFC", str(texto)):
        categoria = unicodedata.category(letra)
        if categoria == "Cc":  # controles (saltos de línea, tabulaciones, escapes): un espacio
            visible.append(" ")
        elif categoria[0] == "C" or ord(letra) in _INVISIBLES or _es_marcado(letra):
            continue  # invisibles (formato, uso privado, sin asignar y los de _INVISIBLES) y marcado: afuera
        else:
            visible.append(letra)
    return " ".join("".join(visible).split())[:largo].rstrip()


def inicial(nombre: str | None) -> str:
    """La inicial del nombre de una persona, con punto («J.»): lo único de ella que se muestra en la agenda del dueño."""
    limpio = limpiar(nombre or "", 120).strip()
    return f"{limpio[0].upper()}." if limpio else "—"

