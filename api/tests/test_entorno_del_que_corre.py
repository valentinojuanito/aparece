"""Los tests dan lo mismo en la compu de cualquiera: no dependen del .env ni de la consola de Windows."""

import ast
import os
import subprocess
import sys
from pathlib import Path

API = Path(__file__).resolve().parents[1]
TESTS = API / "tests"


def test_la_admin_clave_del_env_del_que_corre_no_cambia_los_tests_de_la_api():
    """Con ADMIN_CLAVE en api/.env (load_dotenv la pasa al entorno) el panel pedía clave y fallaban 8 tests con 401.

    Se corre en un proceso aparte, con la variable puesta como la deja el .env, un test que usa el panel.
    """
    entorno = {**os.environ, "ADMIN_CLAVE": "x" * 40, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    hecho = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "tests/test_api.py::test_diagnostico_completo", "tests/test_api.py::test_rubro_invalido"],
        cwd=API, env=entorno, capture_output=True, text=True, encoding="utf-8", timeout=180)
    assert hecho.returncode == 0, hecho.stdout + hecho.stderr
    assert "2 passed" in hecho.stdout


def _llamadas_a_subprocess_run():
    for archivo in sorted(TESTS.rglob("test_*.py")):
        for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "run" \
                    and isinstance(nodo.func.value, ast.Name) and nodo.func.value.id == "subprocess":
                yield archivo, nodo


def test_los_tests_que_leen_la_salida_de_otro_proceso_la_leen_en_utf8():
    """Con text=True y sin encoding, en Windows se lee en cp1252 y los «…» y las tildes de la salida rompen el test."""
    llamadas = list(_llamadas_a_subprocess_run())
    assert len(llamadas) >= 3  # este archivo, test_prueba_reserva y la regla 6 del módulo
    for archivo, llamada in llamadas:
        argumentos = {k.arg: k.value for k in llamada.keywords}
        if "text" in argumentos or "capture_output" in argumentos:
            assert isinstance(argumentos.get("encoding"), ast.Constant) and argumentos["encoding"].value == "utf-8", \
                f"{archivo.name}:{llamada.lineno} lee la salida sin encoding='utf-8'"
