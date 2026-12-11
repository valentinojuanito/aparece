"""Mails de aviso con Resend (https://resend.com). Sin RESEND_API_KEY no se manda nada: todo queda en el panel."""

import logging

import httpx

from .ajustes import AjustesCobros

log = logging.getLogger("aparece.cobros")

transporte: httpx.BaseTransport | None = None
enviados: list[dict] = []  # los tests miran acá; en producción solo crece hasta reiniciar


def enviar(aj: AjustesCobros, para: str, asunto: str, texto: str) -> bool:
    if not para:
        return False
    mail = {"from": aj.avisos_desde, "to": [para], "subject": asunto, "text": texto}
    if not aj.resend_api_key:
        log.info("Aviso sin mandar (falta RESEND_API_KEY): %s", asunto)
        return False
    try:
        with httpx.Client(timeout=15, transport=transporte) as c:
            r = c.post("https://api.resend.com/emails", json=mail,
                       headers={"Authorization": f"Bearer {aj.resend_api_key}"})
        r.raise_for_status()
        enviados.append(mail)
        return True
    except Exception as e:  # un aviso que falla no frena un cobro
        log.warning("No se pudo mandar el aviso «%s»: %s", asunto, e)
        return False


def al_admin(aj: AjustesCobros, asunto: str, texto: str) -> bool:
    return enviar(aj, aj.avisos_admin, f"[Aparecé] {asunto}", texto)
