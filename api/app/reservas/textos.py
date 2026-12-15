"""Regla 5: lo que carga el negocio se limpia y viaja como dato, en su campo. Nunca se pega al texto de una tool."""

import unicodedata

# Caracteres de marcado que ningún nombre necesita y que sirven para simular etiquetas o bloques de código.
_MARCADO = "<>`"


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
        elif categoria[0] == "C" or letra in _MARCADO:  # invisibles (formato, uso privado, sin asignar) y marcado: afuera
            continue
        else:
            visible.append(letra)
    return " ".join("".join(visible).split())[:largo].rstrip()
