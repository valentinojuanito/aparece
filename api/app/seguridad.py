"""Clave del panel. Vive aparte para que la usen también los módulos de cobros."""

import hmac

from fastapi import Header, HTTPException

from .config import config


def requiere_clave(x_clave: str | None = Header(default=None)) -> None:
    """En producción, el panel pide ADMIN_CLAVE. Los informes quedan públicos por su link."""
    clave = config().admin_clave
    if clave and not hmac.compare_digest(x_clave or "", clave):
        raise HTTPException(401, "Clave incorrecta")
