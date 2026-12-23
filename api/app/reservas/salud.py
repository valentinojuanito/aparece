"""GET /api/reservas/salud: cómo está el servicio, para mirarlo desde afuera sin la clave del panel.

Solo sí o no, el commit corto y cuántos minutos pasaron desde la última búsqueda de pagos: nunca un valor de una
variable, un email, un id de cuenta ni un dato de un negocio (es público). Lo usa scripts/chequeo_render.py.
"""

import os
import re
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import text

from ..db import sesion
from . import avisos, catalogo, mail, semilla
from .ajustes import ajustes_mp, faltan_para_cobrar, solo_demo
from .habilitacion import Punto, puntos
from .modelos import Negocio
from .pagos import flujo


class Salud(BaseModel):
    commit: str | None = Field(description="Los primeros 7 caracteres de RENDER_GIT_COMMIT (el commit publicado), o "
                                           "null fuera de Render.")
    base_responde: bool
    solo_demo: bool = Field(description="true si RESERVAS_SOLO_DEMO está cerrado: solo el demo cobra y manda mails.")
    mails_configurados: bool
    remitente_de_prueba: bool | None = Field(description="true con el remitente de prueba de Resend (@resend.dev), "
                                                         "false con uno de dominio propio, null sin mails.")
    mp_configurado: bool = Field(description="true si está todo lo que hace falta para tomar señas.")
    demo_cobra: bool
    demo_conectado: bool = Field(description="true si el negocio de demostración tiene su Mercado Pago conectado.")
    minutos_desde_la_ultima_busqueda_de_pagos: int | None = Field(
        description="Desde la última vuelta completa de la búsqueda de pagos de la tarea periódica, en este proceso. "
                    "null si todavía no corrió desde que arrancó (corre cada RESERVAS_MP_MINUTOS_TAREA).")
    habilitacion: list[Punto] = Field(
        description="Lo que tiene que estar antes de poner RESERVAS_SOLO_DEMO=0. Es una lista para mirar: no habilita nada.")


def _commit() -> str | None:
    valor = (os.getenv("RENDER_GIT_COMMIT") or "").strip().lower()
    return valor[:7] if re.fullmatch(r"[0-9a-f]{7,40}", valor) else None


def _base_y_demo() -> tuple[bool, bool]:
    try:
        with sesion() as s:
            s.execute(text("SELECT 1"))
            demo = s.get(Negocio, semilla.NEGOCIO_ID)
            return True, demo is not None and catalogo.mp_conectado(demo)
    except Exception:  # noqa: BLE001  lo que se quiere saber es justamente si anda
        return False, False


def salud(*, ahora: datetime | None = None) -> Salud:
    base_responde, demo_conectado = _base_y_demo()
    mails = mail.configurado()
    ultima = flujo.ultima_busqueda_de_pagos()
    minutos = None
    if ultima is not None:
        minutos = max(0, int(((ahora or flujo._ahora()) - ultima).total_seconds() // 60))
    return Salud(commit=_commit(), base_responde=base_responde, solo_demo=solo_demo(), mails_configurados=mails,
                 remitente_de_prueba=avisos.remitente_de_prueba() if mails else None,
                 mp_configurado=not faltan_para_cobrar(), demo_cobra=ajustes_mp().demo_cobra,
                 demo_conectado=demo_conectado, minutos_desde_la_ultima_busqueda_de_pagos=minutos,
                 habilitacion=puntos())
