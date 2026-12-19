"""Lo que dicen los archivos para correr el puente en la compu (arreglos de la prueba en Windows, 18/12/2026).

No prueban código: controlan que los archivos de ejemplo y la doc no vuelvan a decir algo que no anda.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]


def _bloque_de(texto: str, variable: str) -> str:
    """Los comentarios pegados arriba de «VARIABLE=» en un .env.example, más esa línea."""
    lineas = texto.splitlines()
    fin = next(i for i, linea in enumerate(lineas) if linea.startswith(f"{variable}="))
    inicio = fin
    while inicio > 0 and lineas[inicio - 1].startswith("#"):
        inicio -= 1
    return "\n".join(lineas[inicio:fin + 1])


def test_env_example_pide_una_admin_clave_larga_y_dice_como_generarla():
    """Con ADMIN_CLAVE vacía o corta el panel de reservas responde 503 (decisiones.md, ronda 3 del día 5): el ejemplo
    no puede decir que se deja vacía. Dice el largo y cómo sacar una al azar en PowerShell y en bash."""
    bloque = _bloque_de((RAIZ / "api" / ".env.example").read_text(encoding="utf-8"), "ADMIN_CLAVE")
    assert "podés dejarla vacía" not in bloque
    # Vacía, el panel de Aparecé (/admin) queda abierto: requiere_clave en main.py solo mira la clave si hay una
    # (revisión del PR 7). El ejemplo lo dice y sigue diciendo que en producción es obligatoria.
    assert "en producción es obligatoria" in bloque.lower() and "/admin" in bloque and "abierto" in bloque
    assert "32 caracteres" in bloque
    assert "al azar" in bloque
    # PowerShell (Windows): sin instalar nada.
    assert "RandomNumberGenerator" in bloque
    # bash (Linux y Mac).
    assert "openssl rand" in bloque
    # Y lo que sale de esos comandos tiene 32 caracteres o más: 32 bytes en base64 son 44; en hexadecimal, 64.
    assert re.search(r"GetBytes\(\s*32\s*\)|Fill\(\s*\$\w+\s*\)|\[byte\[\]\]::new\(\s*32\s*\)", bloque)
    assert re.search(r"openssl rand -(base64|hex) 32", bloque)


def _bloques(texto: str, lenguaje: str) -> list[str]:
    return re.findall(rf"```{lenguaje}\n(.*?)```", texto, flags=re.DOTALL)


def test_el_readme_del_puente_tiene_los_comandos_de_powershell_al_lado_de_los_de_bash():
    """La prueba en Windows: «. .venv/bin/activate» y «VARIABLE=valor npm run dev» no andan en PowerShell."""
    readme = (RAIZ / "docs" / "reservas" / "README.md").read_text(encoding="utf-8")
    powershell = "\n".join(_bloques(readme, "powershell"))
    bash = "\n".join(_bloques(readme, "bash"))
    # Activar el entorno de Python.
    assert ". .venv/bin/activate" in bash
    assert r".venv\Scripts\Activate.ps1" in powershell
    assert "ExecutionPolicy" in readme
    # Variables de entorno: la de la web y la de los tests contra Postgres.
    assert "NEXT_PUBLIC_RESERVAS_API_URL=http://localhost:8000 npm run dev" in bash
    assert '$env:NEXT_PUBLIC_RESERVAS_API_URL = "http://localhost:8000"' in powershell
    assert "$env:RESERVAS_TESTS_DB = " in powershell
    assert "npm run dev" in powershell
    # PowerShell 5.1 (el que viene con Windows) no entiende «&&» ni «VARIABLE=valor comando».
    assert "&&" not in powershell
    assert not re.search(r"^[A-Z_]+=\S+ ", powershell, flags=re.MULTILINE)
    # La versión de Python para la compu: la de Render y la del CI.
    assert "Python 3.13" in readme and "py -3.13 -m venv" in powershell
    ci = (RAIZ / ".github" / "workflows" / "reservas-tests.yml").read_text(encoding="utf-8")
    assert 'python-version: "3.13"' in ci


def test_la_doc_recomienda_el_mcp_inspector_en_su_ultima_version():
    """La versión 1 del inspector queda sin soporte el 1/1/2027: la doc lo pide con @latest."""
    archivos = [RAIZ / "docs" / "reservas" / "README.md", RAIZ / "docs" / "reservas" / "contrato-mcp.md",
                RAIZ / "api" / "app" / "reservas" / "CLAUDE.md"]
    for archivo in archivos:
        texto = archivo.read_text(encoding="utf-8")
        menciones = re.findall(r"@modelcontextprotocol/inspector\S*", texto)
        assert menciones, archivo.name
        assert all(m.startswith("@modelcontextprotocol/inspector@latest") for m in menciones), (archivo.name, menciones)


def test_el_sdk_de_mcp_esta_fijo_en_la_version_probada():
    """mcp fijo en 2.4.0 (19/12/2026): una versión nueva cambió cómo se arman los errores de las tools, y Render instala
    requirements.txt en cada deploy. Para subirlo: cambiar el pin, correr pytest entero y anotarlo en decisiones.md."""
    lineas = (RAIZ / "api" / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert [l for l in lineas if l.split("==")[0].split(">")[0].split("<")[0].strip() == "mcp"] == ["mcp==2.4.0"]
    decisiones = (RAIZ / "docs" / "reservas" / "decisiones.md").read_text(encoding="utf-8")
    assert "mcp==2.4.0" in decisiones
