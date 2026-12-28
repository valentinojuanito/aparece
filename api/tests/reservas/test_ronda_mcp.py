"""Ronda de romper el conector MCP: lo que se arregló el 26/12/2026.

Un asistente que copia con un espacio de más no tiene que terminar diciéndole a la persona algo que no es cierto.
"""

import pytest

from .test_mcp_reservas import codigo_del_mail, demo, llamar, reservar  # noqa: F401 (demo es una fixture)
from .test_mcp_reservas import COD as COD_DEMO
from .test_mcp_reservas import TEL as TEL_DEMO
from .test_mcp_reservas import horario as horario_demo


def texto(resultado) -> str:
    return resultado.content[0].text


@pytest.mark.parametrize("cambiar", [lambda i: f" {i}", lambda i: f"{i}\n", str.upper], ids=["espacio", "salto", "mayusculas"])
@pytest.mark.parametrize("con", [{"codigo": COD_DEMO}, {"telefono": TEL_DEMO}], ids=["codigo", "telefono"])
def test_un_numero_de_reserva_con_un_espacio_o_en_mayusculas_no_es_una_reserva_que_no_existe(demo, cambiar, con):  # noqa: F811
    """Vale igual, o el error dice que el número está mal copiado (como ya hace el código): nunca «no encontramos»."""
    hecha = reservar(horario_id=horario_demo("demo-limpieza")).structured_content["reserva_id"]
    codigo_del_mail(hecha)
    vista = llamar("ver_reserva", {"reserva_id": cambiar(hecha), **con})
    assert "No encontramos una reserva" not in texto(vista)


def test_un_numero_con_otra_forma_no_se_toca(demo):  # noqa: F811
    assert "No encontramos una reserva" in texto(llamar("ver_reserva", {"reserva_id": "ABC-1", "telefono": TEL_DEMO}))
