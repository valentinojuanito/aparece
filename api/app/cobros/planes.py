"""Precios de los planes para cobrar. Es la grilla del 11/12/2026: todo mes a mes, sin mínimo.

- Anual: 12 meses por el precio de 10, en un pago y con el precio fijo todo el año.
- Primeros clientes (PROMO_CUPOS, 10): 50% del primer mes, solo en el plan mensual.
- En pesos, el mensual se ajusta por inflación cada 3 meses (COBRO_MEDICION_ARS y COBRO_GESTION_ARS).
- Afuera, dólares o euros con precio fijo.
Si cambian, cambian juntos acá, en web/lib/cobros.ts, en web/lib/portada.ts y en el kit.
"""

from typing import Literal

from .ajustes import AjustesCobros

Plan = Literal["medicion", "gestion"]
Periodo = Literal["mensual", "anual"]
Moneda = Literal["ARS", "USD", "EUR"]

NOMBRES = {"medicion": "Medición", "gestion": "Gestión"}
AFUERA = {
    ("medicion", "USD"): 29, ("medicion", "EUR"): 27,
    ("gestion", "USD"): 99, ("gestion", "EUR"): 92,
}
MESES = {"mensual": 1, "anual": 12}


def mensual(plan: Plan, moneda: Moneda, aj: AjustesCobros) -> float:
    if moneda == "ARS":
        return float(aj.medicion_ars if plan == "medicion" else aj.gestion_ars)
    return float(AFUERA[(plan, moneda)])


def precio(plan: Plan, periodo: Periodo, moneda: Moneda, aj: AjustesCobros) -> float:
    """Precio de lista de un período: el mes, o el año a precio de 10 meses."""
    base = mensual(plan, moneda, aj)
    return base * 10 if periodo == "anual" else base


def primer_cobro(plan: Plan, periodo: Periodo, moneda: Moneda, aj: AjustesCobros, con_promo: bool) -> float:
    """Lo que se cobra la primera vez: con la promo de los primeros clientes, la mitad del primer mes."""
    lista = precio(plan, periodo, moneda, aj)
    return round(lista / 2, 2) if con_promo and periodo == "mensual" else lista


def detalle(plan: Plan, periodo: Periodo) -> str:
    """Texto del concepto en la factura y en el checkout de Mercado Pago."""
    if periodo == "anual":
        return f"Aparecé, plan {NOMBRES[plan]} anual (12 meses)"
    return f"Aparecé, plan {NOMBRES[plan]} mensual"


def formato(monto: float, moneda: Moneda) -> str:
    """45000 -> «$45.000»; 14.5 USD -> «US$14,50»."""
    entero = float(monto).is_integer()
    texto = f"{monto:,.0f}" if entero else f"{monto:,.2f}"
    texto = texto.replace(",", "X").replace(".", ",").replace("X", ".")
    return {"ARS": "$", "USD": "US$", "EUR": "€"}[moneda] + texto
