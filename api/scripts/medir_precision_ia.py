"""Mide la precisión del diagnóstico CON IA (la lectura que corre en producción cuando hay clave de Anthropic).

ESTE SCRIPT GASTA PLATA: llama a la API de Claude una vez por cada caso. No corre en CI ni en los tests;
lo lanza Valentino a mano, desde la carpeta api/ y con la clave en api/.env:

    python scripts/medir_precision_ia.py            # muestra el costo máximo estimado y pide confirmación
    python scripts/medir_precision_ia.py --si       # sin pedir confirmación
    python scripts/medir_precision_ia.py --apartado # solo el 30 % apartado (cuesta menos)
    python scripts/medir_precision_ia.py --detalle  # además, cada caso que sale mal

Usa los mismos casos que el piso de CI (tests/datos/diagnostico) y el mismo camino que servicio.py:
extraer_negocios (Claude arma la lista y lectura.depurar la filtra) y después buscar_local.
Para comparar, al lado muestra lo que da la lectura sin IA sobre los mismos casos.
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import analisis  # noqa: E402
from app.config import Config, config  # noqa: E402
from app.recomendaciones import competidores  # noqa: E402
from scripts.medir_precision import mostrar  # noqa: E402
from tests.precision import Caso, cargar, medir  # noqa: E402

# Precios de Claude Haiku 5.5 por millón de tokens, en dólares (diciembre de 2026). Si se cambia el modelo
# con CLAUDE_MODELO_EXTRACCION, el costo es otro: mirá los precios vigentes antes de correrlo.
MODELO_ESTIMADO = "claude-haiku-5-5"
USD_ENTRADA, USD_SALIDA = 0.10, 0.50
# Cuenta gruesa y para arriba: en castellano un token son unas 3 letras y el pedido suma unas 150 fijas; de salida
# se cuenta el tope que extraer_con_ia le pone a cada llamada (max_tokens=1024), aunque casi nunca lo usa entero.
LETRAS_POR_TOKEN, TOKENS_FIJOS, TOKENS_SALIDA = 3, 150, 1_024
MARGEN = 2  # el estimado se muestra multiplicado, por si la cuenta de letras por token queda corta


def estimar(casos: list[Caso]) -> float:
    """Costo máximo estimado, en dólares, de leer todos los casos una vez."""
    entrada = sum(len(c.texto) // LETRAS_POR_TOKEN + TOKENS_FIJOS for c in casos)
    salida = TOKENS_SALIDA * len(casos)
    return MARGEN * (entrada * USD_ENTRADA + salida * USD_SALIDA) / 1_000_000


async def leer_todos(casos: list[Caso], cfg: Config) -> tuple[dict[str, dict], int]:
    """Lee cada caso como lo hace servicio.py con clave: devuelve lo leído y cuántas veces falló la IA."""
    limite = asyncio.Semaphore(max(1, cfg.concurrencia))
    fallas = 0

    async def uno(caso: Caso) -> tuple[str, dict]:
        nonlocal fallas
        async with limite:
            try:
                negocios = analisis.lectura.depurar(await analisis.extraer_con_ia(caso.texto, cfg), caso.texto)
            except Exception as e:  # igual que en producción: si falla la IA, lee sin IA
                fallas += 1
                print(f"  ({caso.id}: falló la IA, se lee sin IA: {type(e).__name__})")
                negocios = analisis.extraer_heuristico(caso.texto)
        aparece, puesto = analisis.buscar_local(caso.local, negocios, caso.texto, caso.zona)
        otros = competidores(caso.local, [{"tipo": "base", "negocios": negocios}], maximo=99, zona=caso.zona)
        return caso.id, {"aparece": aparece, "puesto": puesto, "otros": [o["nombre"] for o in otros]}

    return dict(await asyncio.gather(*(uno(c) for c in casos))), fallas


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--si", action="store_true", help="no pide confirmación antes de gastar")
    p.add_argument("--apartado", action="store_true", help="solo el 30 %% apartado")
    p.add_argument("--detalle", action="store_true", help="muestra cada caso que sale mal")
    a = p.parse_args()

    cfg = config()  # lee api/.env
    casos = [c for c in cargar() if c.apartado or not a.apartado]
    casos = [c for c in casos if c.texto.strip()]  # una respuesta vacía no se manda a la IA (servicio.py tampoco)
    if not cfg.ia_disponible:
        sys.exit("\nFalta ANTHROPIC_API_KEY en api/.env. Sin clave no hay nada que medir acá: "
                 "la lectura sin IA se mide con scripts/medir_precision.py, que es gratis.\n")

    costo = estimar(casos)
    print(f"\nSe van a hacer {len(casos)} llamadas a Claude ({cfg.claude_modelo_extraccion}).")
    print(f"Costo máximo estimado: USD {costo:.2f}".replace(".", ",") + f" (calculado con los precios de {MODELO_ESTIMADO}).")
    if cfg.claude_modelo_extraccion != MODELO_ESTIMADO:
        print("OJO: el modelo configurado es otro, así que el costo real puede ser muy distinto.")
    if not a.si and input("¿Seguimos? Escribí «si» para gastar: ").strip().lower() not in ("si", "sí"):
        sys.exit("No se llamó a nadie.")

    leidos, fallas = asyncio.run(leer_todos(casos, cfg))
    titulo = "Apartado (30 %)" if a.apartado else "Todos los casos"
    mostrar(f"{titulo}, con IA", medir(casos, lector=lambda c: leidos[c.id]), a.detalle)
    mostrar(f"{titulo}, sin IA (lo que corre en CI)", medir(casos), False)
    if fallas:
        print(f"\nLa IA falló en {fallas} de {len(casos)} casos: esos se leyeron sin IA, como en producción.")
    print("\nEl gasto real se ve en la consola de Anthropic (Usage).")


if __name__ == "__main__":
    main()
