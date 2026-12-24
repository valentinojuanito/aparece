"""Muestra la precisión del diagnóstico sobre los casos de tests/datos/diagnostico. No llama a ninguna IA.

    python scripts/medir_precision.py                # las dos partes, solo los números
    python scripts/medir_precision.py --detalle      # además, cada caso de ajuste que sale mal
    python scripts/medir_precision.py --detalle-apartado   # muestra también los del 30 % apartado
    python scripts/medir_precision.py --casos r2-          # solo los casos cuyo nombre empieza así
    python scripts/medir_precision.py --ajuste --detalle   # solo el 70 % de ajuste, sin mostrar el apartado

El 30 % apartado no se mira al ajustar las reglas: sirve para saber si lo que se ajustó vale para casos nuevos.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.precision import cargar, medir  # noqa: E402

FILAS = [
    ("Falsos «aparecés» (el peor error)", "falsos_aparece", "no_aparecen"),
    ("Falsos «no aparecés»", "falsos_no_aparece", "aparecen"),
    ("Puesto equivocado", "puestos_mal", "aparecen"),
    ("Competidores inventados", "inventados", None),
    ("Respuestas con algún competidor inventado", "casos_con_inventados", "casos"),
    ("Competidores que faltan", "faltan", "esperados"),
    ("Respuestas sin ningún error", "perfectos", "casos"),
]


def mostrar(titulo: str, m: dict, detalle: bool) -> None:
    print(f"\n{titulo}: {m['casos']} respuestas ({m['aparecen']} en las que aparece, {m['no_aparecen']} en las que no)")
    for texto, clave, sobre in FILAS:
        print(f"  {texto + ':':<46}{m[clave]:>4}" + (f" de {m[sobre]}" if sobre else ""))
    if not detalle:
        return
    for d in m["detalle"]:
        c, dicho = d["caso"], d["dicho"]
        errores = [nombre for nombre, hay in (
            ("FALSO APARECE", d["falso_aparece"]), ("falso no aparece", d["falso_no_aparece"]),
            (f"puesto {dicho['puesto']} en vez de {c.puesto}", d["puesto_mal"]),
            (f"inventa {d['inventados']}", d["inventados"]), (f"falta {d['faltan']}", d["faltan"])) if hay]
        print(f"  - {c.id} [{c.categoria}] «{c.local}»: " + "; ".join(errores))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--detalle", action="store_true", help="muestra los casos de ajuste que salen mal")
    p.add_argument("--detalle-apartado", action="store_true", help="muestra también los casos apartados que salen mal")
    p.add_argument("--ajuste", action="store_true", help="solo el 70 % de ajuste: no muestra nada del apartado")
    p.add_argument("--casos", default="", metavar="PREFIJO", help="solo los casos cuyo nombre empieza con esto")
    a = p.parse_args()
    casos = [c for c in cargar() if c.id.startswith(a.casos)]
    ajuste = [c for c in casos if not c.apartado]
    apartado = [c for c in casos if c.apartado]
    mostrar("Ajuste (70 %)", medir(ajuste), a.detalle or a.detalle_apartado)
    if a.ajuste:
        return
    mostrar("Apartado (30 %)", medir(apartado), a.detalle_apartado)
    mostrar("Todo", medir(casos), False)


if __name__ == "__main__":
    main()
