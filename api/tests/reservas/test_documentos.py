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
    assert "32 caracteres" in bloque
    assert "al azar" in bloque
    # PowerShell (Windows): sin instalar nada.
    assert "RandomNumberGenerator" in bloque
    # bash (Linux y Mac).
    assert "openssl rand" in bloque
    # Y lo que sale de esos comandos tiene 32 caracteres o más: 32 bytes en base64 son 44; en hexadecimal, 64.
    assert re.search(r"GetBytes\(\s*32\s*\)|Fill\(\s*\$\w+\s*\)|\[byte\[\]\]::new\(\s*32\s*\)", bloque)
    assert re.search(r"openssl rand -(base64|hex) 32", bloque)
