"""Configuración de cobros, leída del entorno. Sin claves, todo corre en modo demo o queda apagado."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _si(nombre: str, defecto: str = "0") -> bool:
    return os.getenv(nombre, defecto).strip().lower() in ("1", "si", "sí", "true", "yes")


def _entero(nombre: str, defecto: int) -> int:
    try:
        return int(os.getenv(nombre, "") or defecto)
    except ValueError:
        return defecto


def _link(valor: str) -> str:
    """Solo links https: un valor mal cargado no tiene que terminar como botón en la página de pago."""
    v = valor.strip()
    return v if v.startswith("https://") else ""


@dataclass(frozen=True)
class AjustesCobros:
    web_url: str
    # Mercado Pago (Argentina)
    mp_access_token: str
    mp_webhook_secreto: str
    # Sin token de Mercado Pago y con COBROS_DEMO=1, el pago se simula entero (para probar el recorrido).
    demo: bool
    # Precios mensuales en pesos: se cambian con COBRO_MEDICION_ARS y COBRO_GESTION_ARS. El anual es 10 veces el mensual.
    medicion_ars: int
    gestion_ars: int
    promo_cupos: int
    # Facturación con Afip SDK (https://afipsdk.com)
    afipsdk_token: str
    afip_cuit: str
    afip_entorno: str  # dev | prod
    afip_punto_venta_c: int
    afip_punto_venta_e: int
    afip_cert: str
    afip_key: str
    # Afuera (dólares o euros)
    datos_transferencia_usd: str
    datos_transferencia_eur: str
    payoneer_link: str
    # Link de cobro con tarjeta para clientes de afuera (el de Takenos, Payoneer u otro), uno por moneda.
    # Con link, el cliente paga en el momento sin esperar el pedido por mail. Vacío = esa opción no aparece.
    link_tarjeta_usd: str
    link_tarjeta_eur: str
    # Avisos por mail con Resend (https://resend.com). Sin clave, los avisos quedan solo en el panel.
    resend_api_key: str
    avisos_desde: str
    avisos_admin: str
    whatsapp: str
    alta_diagnostico: bool
    # Datos del emisor que van en la factura
    emisor_nombre: str = ""
    emisor_domicilio: str = ""
    emisor_inicio: str = ""

    @property
    def mercadopago_listo(self) -> bool:
        return bool(self.mp_access_token)

    @property
    def facturacion(self) -> str:
        """afipsdk si hay token y CUIT; si no, demo (comprobantes simulados, marcados como tales)."""
        return "afipsdk" if self.afipsdk_token and self.afip_cuit else "demo"

    def link_tarjeta(self, moneda: str) -> str:
        return {"USD": self.link_tarjeta_usd, "EUR": self.link_tarjeta_eur}.get(moneda, "")

    def datos_transferencia(self, moneda: str) -> str:
        return {"USD": self.datos_transferencia_usd, "EUR": self.datos_transferencia_eur}.get(moneda, "")


def ajustes() -> AjustesCobros:
    return AjustesCobros(
        web_url=os.getenv("WEB_URL", "http://localhost:3000").rstrip("/"),
        mp_access_token=os.getenv("MP_ACCESS_TOKEN", "").strip(),
        mp_webhook_secreto=os.getenv("MP_WEBHOOK_SECRETO", "").strip(),
        demo=_si("COBROS_DEMO"),
        medicion_ars=_entero("COBRO_MEDICION_ARS", 45000),
        gestion_ars=_entero("COBRO_GESTION_ARS", 150000),
        promo_cupos=_entero("PROMO_CUPOS", 10),
        afipsdk_token=os.getenv("AFIPSDK_ACCESS_TOKEN", "").strip(),
        afip_cuit=os.getenv("AFIP_CUIT", "").replace("-", "").strip(),
        afip_entorno=os.getenv("AFIP_ENTORNO", "dev").strip() or "dev",
        afip_punto_venta_c=_entero("AFIP_PUNTO_VENTA_C", 1),
        afip_punto_venta_e=_entero("AFIP_PUNTO_VENTA_E", 2),
        afip_cert=os.getenv("AFIP_CERT", "").replace("\\n", "\n"),
        afip_key=os.getenv("AFIP_KEY", "").replace("\\n", "\n"),
        datos_transferencia_usd=os.getenv("DATOS_TRANSFERENCIA_USD", "").replace("\\n", "\n"),
        datos_transferencia_eur=os.getenv("DATOS_TRANSFERENCIA_EUR", "").replace("\\n", "\n"),
        payoneer_link=os.getenv("PAYONEER_LINK", "").strip(),
        link_tarjeta_usd=_link(os.getenv("LINK_TARJETA_USD", "")),
        link_tarjeta_eur=_link(os.getenv("LINK_TARJETA_EUR", "")),
        resend_api_key=os.getenv("RESEND_API_KEY", "").strip(),
        avisos_desde=os.getenv("AVISOS_DESDE", "Aparecé <hola@aparece.com.ar>"),
        avisos_admin=os.getenv("AVISOS_ADMIN", "").strip(),
        whatsapp=os.getenv("NEXT_PUBLIC_WHATSAPP_NUMERO", os.getenv("CONTACTO_WHATSAPP", "5492216065005")),
        alta_diagnostico=_si("ALTA_DIAGNOSTICO_AUTOMATICO", "1"),
        emisor_nombre=os.getenv("EMISOR_NOMBRE", "").strip(),
        emisor_domicilio=os.getenv("EMISOR_DOMICILIO", "").strip(),
        emisor_inicio=os.getenv("EMISOR_INICIO_ACTIVIDADES", "").strip(),
    )
