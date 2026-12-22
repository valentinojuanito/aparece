"""Respaldo de la base de reservas: baja una copia entera a un archivo de esta computadora. Solo lee la base.

Uso, desde la carpeta api/ (cómo cargar la variable en Windows y cómo restaurarlo: docs/reservas/deploy.md):

    python scripts/respaldo.py

La cadena de conexión va en RESERVAS_RESPALDO_URL, solo en esa ventana: nunca en el comando ni en un archivo. No se
muestra nunca. Hace falta pg_dump de la misma versión que la base o más nueva; si no está en el PATH, RESERVAS_PG_BIN
es la carpeta donde está (por ejemplo C:\\Program Files\\PostgreSQL\\16\\bin).

Guarda respaldos/reservas-AAAA-MM-DD-HHMM.dump y lo anota en respaldos/registro.json, que lee chequeo_render.py. La
carpeta no va a git: la copia tiene nombres, teléfonos y mails de personas. Borrá las viejas y no la compartas.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

CARPETA = Path(__file__).resolve().parents[1] / "respaldos"
REGISTRO = "registro.json"
MINUTOS_MAXIMO = 20


class NoSePudo(Exception):
    """Con un texto que se puede mostrar: nunca lleva la cadena de conexión."""


def conexion(url: str) -> dict[str, str]:
    """Las variables PG* para pg_dump. Van en el entorno y no en el comando, que se ve en la lista de procesos."""
    try:
        partes = urlsplit(url.strip())
        puerto = partes.port
    except ValueError:
        raise NoSePudo("RESERVAS_RESPALDO_URL no tiene la forma postgresql://usuario:clave@servidor/base.") from None
    base = partes.path.lstrip("/")
    if partes.scheme.split("+")[0] not in ("postgres", "postgresql") or not (partes.hostname and partes.username and base):
        raise NoSePudo("RESERVAS_RESPALDO_URL no tiene la forma postgresql://usuario:clave@servidor/base.")
    servidor = partes.hostname
    if servidor.endswith(".neon.tech"):  # pg_dump necesita la conexión directa de Neon, no la del «pooler»
        primero, punto, resto = servidor.partition(".")
        servidor = primero.removesuffix("-pooler") + punto + resto
    opciones = parse_qs(partes.query)
    local = servidor in ("localhost", "127.0.0.1")
    return {"PGHOST": servidor, "PGPORT": str(puerto or 5432), "PGUSER": unquote(partes.username),
            "PGPASSWORD": unquote(partes.password or ""), "PGDATABASE": unquote(base),
            "PGSSLMODE": opciones.get("sslmode", ["prefer" if local else "require"])[0],
            # La base no deja escribir en esta conexión, pase lo que pase.
            "PGOPTIONS": "-c default_transaction_read_only=on"}


def programa(nombre: str) -> str:
    carpeta = os.environ.get("RESERVAS_PG_BIN", "").strip().strip('"')
    encontrado = shutil.which(nombre, path=carpeta or None)
    if not encontrado:
        raise NoSePudo(f"No encuentro {nombre}: instalá las herramientas de PostgreSQL y, si hace falta, poné en "
                       "RESERVAS_PG_BIN la carpeta donde están (ver deploy.md).")
    return encontrado


def _limpio(texto: str, variables: dict[str, str]) -> str:
    """Lo que dijo pg_dump, sin ningún dato de la conexión."""
    for dato in sorted((v for c, v in variables.items() if c not in ("PGPORT", "PGSSLMODE", "PGOPTIONS") and v),
                       key=len, reverse=True):
        texto = texto.replace(dato, "…")
    return " ".join(texto.split())[:400]


def _correr(comando: list[str], variables: dict[str, str]) -> str:
    entorno = {c: v for c, v in os.environ.items() if not c.startswith("PG") and c != "RESERVAS_RESPALDO_URL"}
    try:
        hecho = subprocess.run(comando, env=entorno | variables, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=MINUTOS_MAXIMO * 60)
    except subprocess.TimeoutExpired:
        raise NoSePudo(f"Tardó más de {MINUTOS_MAXIMO} minutos y se cortó.") from None
    except OSError as error:
        raise NoSePudo(f"No se pudo abrir {Path(comando[0]).name} ({type(error).__name__}).") from None
    if hecho.returncode:
        raise NoSePudo(f"{Path(comando[0]).stem} falló: {_limpio(hecho.stderr, variables) or 'sin detalle'}")
    return hecho.stdout


def respaldar(url: str, carpeta: Path = CARPETA, *, ahora: datetime | None = None) -> Path:
    """Baja la copia, comprueba que se puede leer y la anota. Si algo falla, no queda ningún archivo a medias."""
    variables = conexion(url)
    pg_dump, pg_restore = programa("pg_dump"), programa("pg_restore")
    momento = (ahora or datetime.now(UTC)).astimezone(UTC)
    carpeta.mkdir(parents=True, exist_ok=True)
    archivo = carpeta / f"reservas-{momento:%Y-%m-%d-%H%M}.dump"
    parcial = archivo.with_suffix(".parcial")
    try:
        _correr([pg_dump, "--format=custom", "--no-owner", "--no-privileges", "--file", str(parcial)], variables)
        indice = _correr([pg_restore, "--list", str(parcial)], {})
        if "TABLE DATA public res_reservas" not in indice:
            raise NoSePudo("La copia no tiene la tabla de reservas: ¿la cadena es la de la base de Aparecé?")
        parcial.replace(archivo)
    finally:
        parcial.unlink(missing_ok=True)
    anotados = leer_registro(carpeta) + [{"archivo": archivo.name, "fecha": momento.isoformat(timespec="seconds")}]
    (carpeta / REGISTRO).write_text(json.dumps(anotados, indent=2), encoding="utf-8")
    return archivo


def leer_registro(carpeta: Path = CARPETA) -> list[dict]:
    try:
        datos = json.loads((carpeta / REGISTRO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [d for d in datos if isinstance(d, dict)] if isinstance(datos, list) else []


def ultimo_respaldo(carpeta: Path = CARPETA) -> datetime | None:
    """Cuándo se hizo el último que sigue estando en la carpeta."""
    fechas = []
    for anotado in leer_registro(carpeta):
        try:
            fecha = datetime.fromisoformat(anotado["fecha"])
            if fecha.tzinfo and (carpeta / Path(anotado["archivo"]).name).is_file():
                fechas.append(fecha)
        except (KeyError, TypeError, ValueError):
            continue
    return max(fechas, default=None)


def es_reciente(fecha: datetime | None, *, dias: int = 7, ahora: datetime | None = None) -> bool:
    return fecha is not None and (ahora or datetime.now(UTC)) - fecha < timedelta(days=dias)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # la consola de Windows
    url = os.environ.get("RESERVAS_RESPALDO_URL", "")
    if not url.strip():
        print("✘ Falta RESERVAS_RESPALDO_URL con la cadena de conexión de la base (ver deploy.md).")
        return 1
    try:
        archivo = respaldar(url)
    except NoSePudo as error:
        print(f"✘ {error}")
        return 1
    print(f"✔ Respaldo listo: {archivo} ({archivo.stat().st_size / 1024:.0f} KB)")
    print("  Tiene datos de personas: no lo compartas ni lo subas a ningún lado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
