"""Regla 5: lo que carga el negocio se limpia y viaja como dato, en su campo. Nunca se pega al texto de una tool."""

import unicodedata

# Caracteres de marcado que ningún nombre necesita y que sirven para simular etiquetas o bloques de código.
_MARCADO = "<>`"
# Invisibles que Unicode no pone en la categoría C (los cuenta como letras, símbolos o marcas): rellenos coreanos, braille
# en blanco, unidor de grafemas y selectores de variación, que detrás de un emoji esconden un byte cada uno.
# U+FE0F queda afuera de la lista: es el que hace que «❤️» se vea como emoji y, siendo uno solo, no esconde nada.
_INVISIBLES = {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180B, 0x180C, 0x180D, 0x180F, 0x2800, 0x3164, 0xFFA0,
               *range(0xFE00, 0xFE0F), *range(0xE0100, 0xE01F0)}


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
        elif categoria[0] == "C" or ord(letra) in _INVISIBLES or letra in _MARCADO:
            continue  # invisibles (formato, uso privado, sin asignar y los de _INVISIBLES) y marcado: afuera
        else:
            visible.append(letra)
    return " ".join("".join(visible).split())[:largo].rstrip()
