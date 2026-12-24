"""Mide cómo entiende el buscador lo que pide una persona, y «Pasame tu horario» lo que escribe un negocio.

Uso, desde api/:

    python scripts/medir_precision.py              # la tabla del 70 % con el que se ajusta
    python scripts/medir_precision.py --detalle    # además, cada caso que no acierta (solo del 70 %)
    python scripts/medir_precision.py --apartado   # también el 30 % apartado y la tanda 2 (sin el detalle: no se miran)
    python scripts/medir_precision.py --errores    # los errores que quedan en lo apartado, para el PR
    python scripts/medir_precision.py --apartado --codigo ../otro-checkout/api   # lo mismo, con el código de antes

No usa IA, no gasta y no sale a internet: arma una base SQLite temporal con un catálogo de negocios inventados
(tests/reservas/precision.py) y le pasa cada pedido entero a buscador.buscar_turnos. Los datos están en
tests/reservas/datos/. Lo mismo corre en CI con un piso que no puede bajar (tests/reservas/test_precision.py).
"""
import importlib.util
import os
import sys
import tempfile
from pathlib import Path

API = Path(__file__).resolve().parent.parent
# --codigo RUTA: mide el código de otro checkout (su carpeta api/) con los datos y el medidor de este. Así se sacó la
# columna «antes» de docs/reservas/precision.md.
CODIGO = Path(sys.argv[sys.argv.index("--codigo") + 1]).resolve() if "--codigo" in sys.argv else API
sys.path.insert(0, str(CODIGO))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/precision.db"
for variable in [v for v in os.environ if v.startswith(("RESERVAS_", "MP_", "GOOGLE_"))]:
    del os.environ[variable]  # nada de la configuración de esta computadora: la medición es siempre la misma

from app import db  # noqa: E402
from app.reservas import modelos  # noqa: E402,F401

_medidor = importlib.util.spec_from_file_location("precision", API / "tests" / "reservas" / "precision.py")
precision = importlib.util.module_from_spec(_medidor)
sys.modules["precision"] = precision  # los dataclass lo buscan por nombre
_medidor.loader.exec_module(precision)


def main(argumentos: list[str]) -> int:
    db.iniciar(os.environ["DATABASE_URL"])
    with db.sesion() as s:
        precision.sembrar_catalogo(s)
        s.commit()
    partes = [("el 70 % con el que se ajusta", False, 1)]
    if "--apartado" in argumentos or "--errores" in argumentos:
        partes += [("el 30 % apartado", True, 1), ("la tanda 2 (más difíciles, sin ajustar con ellos)", True, 2)]
    for nombre, apartado, tanda in partes:
        pedidos = precision.medir(precision.pedidos(apartado, tanda))
        horarios = precision.medir_horarios(precision.horarios(apartado)) if tanda == 1 else []
        print(f"\nPedidos de turno, {nombre}\n")
        print(precision.en_markdown(precision.tabla(pedidos)))
        if horarios:
            print(f"\n«Pasame tu horario», {nombre}\n")
            print(precision.en_markdown(precision.tabla(horarios)))
        if ("--detalle" in argumentos and not apartado) or ("--errores" in argumentos and apartado):
            print(f"\nLo que no acierta en {nombre}\n")
            for r in [*pedidos, *horarios]:
                if r.veredicto != "acierto":
                    print(f"- {r.caso['id']} ({r.caso['tipo']}, {r.veredicto}): «{r.caso['texto']}» → "
                          f"{r.entendido if r.entendido is not None else 'rechazado: ' + r.aviso}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
