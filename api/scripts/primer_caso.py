"""Corre un diagnóstico real con las claves de api/.env, mostrando antes el costo máximo estimado.

Uso, desde la carpeta api/ y con el entorno virtual activado:

    python scripts/primer_caso.py casos/estudio-juridico.json             # prueba de costo controlado
    python scripts/primer_caso.py casos/estudio-juridico.json --completo  # las 10 consultas del rubro
    python scripts/primer_caso.py casos/estudio-juridico.json --si        # sin pedir confirmación

El diagnóstico queda guardado en la misma base que usa el panel (DATABASE_URL), así que después se ve
el informe en la web.
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db  # noqa: E402
from app import motores as M  # noqa: E402
from app.config import config  # noqa: E402
from app.consultas import RUBROS, consultas_para  # noqa: E402
from app.db import Diagnostico, buscar_o_crear_local, sesion  # noqa: E402
from app.servicio import ejecutar  # noqa: E402

# Costo máximo por consulta, en dólares, con los precios publicados en noviembre de 2026.
# Claude: hasta 3 búsquedas web (USD 10 cada 1.000) más los tokens de Haiku.
# ChatGPT: búsqueda web (USD 10 cada 1.000 llamadas) más los tokens, con margen por si busca más de una vez.
# Gemini: la búsqueda en Google es gratis hasta 5.000 por mes; quedan los tokens de Flash.
COSTO_POR_CONSULTA = {"claude": 0.04, "chatgpt": 0.03, "gemini": 0.01}
COSTO_LECTURA = 0.001  # Claude Haiku lee cada respuesta para sacar los negocios que nombra
COSTO_DATOS = 0.002  # Claude Haiku compara la dirección y el horario que da la IA con los reales


def plata(valor: float) -> str:
    return f"USD {valor:.2f}".replace(".", ",")


def salir(mensaje: str) -> None:
    print(f"\n{mensaje}\n")
    sys.exit(1)


def cargar_caso(ruta: str) -> dict:
    archivo = Path(ruta)
    if not archivo.exists():
        salir(f"No encuentro {ruta}. Corré el script desde la carpeta api/.")
    caso = json.loads(archivo.read_text(encoding="utf-8"))
    faltan = [k for k, v in caso.items() if isinstance(v, str) and v.startswith("COMPLETAR")]
    if faltan:
        salir(f"Completá estos campos en {ruta}: {', '.join(faltan)}.")
    if caso.get("rubro") not in RUBROS:
        salir(f"Rubro desconocido: {caso.get('rubro')}. Opciones: {', '.join(RUBROS)}.")
    return caso


def estimar(motores: list[str], n_base: int, n_local: int, lee_con_claude: bool) -> tuple[list[tuple], float]:
    filas, total = [], 0.0
    for m in motores:
        costo = COSTO_POR_CONSULTA.get(m, 0.0) * (n_base + n_local)
        filas.append((M.NOMBRES.get(m, m), n_base + n_local, costo))
        total += costo
    if lee_con_claude and any(m in COSTO_POR_CONSULTA for m in motores):
        extra = COSTO_LECTURA * n_base * len(motores) + COSTO_DATOS
        filas.append(("Lectura de respuestas (Claude Haiku)", None, extra))
        total += extra
    return filas, total


def main() -> None:
    parser = argparse.ArgumentParser(description="Diagnóstico real con costo controlado")
    parser.add_argument("caso", help="archivo JSON del caso, por ejemplo casos/estudio-juridico.json")
    parser.add_argument("--completo", action="store_true", help="usar las 10 consultas del rubro")
    parser.add_argument("--si", action="store_true", help="no pedir confirmación")
    args = parser.parse_args()

    cfg = config()
    caso = cargar_caso(args.caso)
    motores = caso.get("motores") or M.por_defecto(cfg)
    disponibles = M.disponibles(cfg)
    sin_clave = [m for m in motores if not disponibles.get(m)]
    if sin_clave:
        claves = {"claude": "ANTHROPIC_API_KEY", "chatgpt": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
        salir("Falta la clave en api/.env para: " + ", ".join(f"{m} ({claves.get(m, '?')})" for m in sin_clave))

    max_base = None if args.completo else caso.get("max_base")
    consultas = consultas_para(caso["rubro"], caso["zona"], caso["local"])
    n_base = sum(1 for c in consultas if c["tipo"] == "base" and (max_base is None or c["numero"] <= max_base))
    n_local = sum(1 for c in consultas if c["tipo"] == "local")
    filas, total = estimar(motores, n_base, n_local, cfg.ia_disponible)

    print(f"\nDiagnóstico de {caso['local']} ({RUBROS[caso['rubro']]['nombre']} en {caso['zona']})")
    print(f"Consultas por motor: {n_base} sobre el rubro y {n_local} sobre el local.\n")
    print("Costo máximo estimado:")
    for nombre, cantidad, costo in filas:
        detalle = f"{cantidad} consultas" if cantidad else ""
        print(f"  {nombre:<38} {detalle:<13} hasta {plata(costo)}")
    print(f"  {'Total':<52} hasta {plata(total)}")
    print("El costo real suele ser menor. Lo ves en el panel de cada proveedor.\n")

    if total > 0 and not args.si:
        respuesta = input(f"¿Seguimos? Escribí SI para gastar hasta {plata(total)}: ").strip().lower()
        if respuesta not in ("si", "sí"):
            salir("Listo, no se hizo ninguna consulta.")

    db.iniciar()
    with sesion() as s:
        local = buscar_o_crear_local(s, caso["local"].strip(), caso["zona"].strip(), caso["rubro"],
                                     (caso.get("direccion") or "").strip() or None,
                                     (caso.get("horario") or "").strip() or None)
        d = Diagnostico(local_id=local.id, local=local.nombre, zona=local.zona, rubro=local.rubro,
                        direccion=local.direccion, horario=local.horario, motores=motores,
                        total=(n_base + n_local) * len(motores))
        s.add(d)
        s.commit()
        diag_id = d.id

    print("Preguntando a la IA. Puede tardar uno o dos minutos…")
    asyncio.run(ejecutar(diag_id, max_base=max_base))

    with sesion() as s:
        d = s.get(Diagnostico, diag_id)
        if d.estado != "listo":
            salir(f"El diagnóstico no terminó: {d.error}")
        r = d.resumen or {}
        print(f"\nPuntaje: {d.puntaje} de 100 ({d.nivel}). Aparece en {r.get('apariciones')} "
              f"de {r.get('respuestas')} respuestas.")
        for x in sorted(d.respuestas, key=lambda x: (x.numero, x.motor)):
            nombre = M.NOMBRES.get(x.motor, x.motor)
            if x.error:
                print(f"  [{nombre}] {x.consulta}\n      ERROR: {x.error}")
            elif x.tipo == "base":
                estado = f"aparece en el puesto {x.posicion}" if x.aparece and x.posicion else (
                    "aparece" if x.aparece else "no aparece")
                nombra = ", ".join(x.negocios[:5]) or "ningún negocio"
                print(f"  [{nombre}] {x.consulta}\n      {estado}. Nombra: {nombra}")
            else:
                print(f"  [{nombre}] {x.consulta}\n      {x.texto[:160].strip()}…")
        errores = sum(1 for x in d.respuestas if x.error)
        if errores:
            print(f"\nHubo {errores} respuestas con error. Revisá la clave y el nombre del modelo en api/.env.")
        web = os.getenv("WEB_URL", "http://localhost:3000").rstrip("/")
        print(f"\nInforme: {web}/informe/?id={diag_id}")
        print("Para verlo, dejá corriendo la API y la web (ver docs/prueba-real.md).\n")


if __name__ == "__main__":
    main()
