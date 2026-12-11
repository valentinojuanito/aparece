"""Facturas de los cobros.

- Factura C (Argentina): automática al cobrar, por el web service de ARCA (wsfe) a través de Afip SDK
  (https://afipsdk.com/docs/web-services/catalogo/wsfe/). Sin AFIPSDK_ACCESS_TOKEN y AFIP_CUIT queda simulada,
  marcada como tal, y no vale como factura.
- Factura E (afuera): se arma un borrador con todos los datos y se emite en Comprobantes en línea de ARCA;
  después se marca como emitida en el panel. El paso automático por wsfex queda para cuando haya volumen.
"""

import base64
import json
import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func, select

from . import avisos, planes
from .ajustes import AjustesCobros
from .modelos import Cliente, Factura, Pago

log = logging.getLogger("aparece.cobros")

AFIPSDK = "https://app.afipsdk.com/api/v1/afip"
transporte: httpx.BaseTransport | None = None

FACTURA_C = 11
CONDICION_IVA = {"consumidor_final": 5, "responsable_inscripto": 1, "monotributo": 6, "exento": 4}
MONEDA_ARCA = {"ARS": "PES", "USD": "DOL", "EUR": "060"}


class ErrorFacturacion(Exception):
    pass


def hoy_ar() -> date:
    return datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()


def _aaaammdd(d: date) -> int:
    return int(d.strftime("%Y%m%d"))


def receptor(cliente: Cliente) -> dict:
    """Documento del receptor: CUIT (11 dígitos), DNI (7 u 8) o consumidor final sin documento."""
    doc = "".join(c for c in (cliente.documento or "") if c.isdigit())
    if len(doc) == 11:
        tipo, nro = 80, int(doc)
    elif len(doc) in (7, 8):
        tipo, nro = 96, int(doc)
    else:
        tipo, nro = 99, 0
    return {"doc_tipo": tipo, "doc_nro": nro, "condicion_iva": cliente.condicion_iva,
            "condicion_iva_id": CONDICION_IVA.get(cliente.condicion_iva, 5),
            "nombre": cliente.razon_social or cliente.nombre, "negocio": cliente.negocio, "email": cliente.email,
            "pais": cliente.pais, "domicilio": cliente.domicilio, "documento": cliente.documento}


def qr_arca(f: Factura, cuit: str) -> str:
    """Link del código QR que exige ARCA en cada comprobante (RG 4892)."""
    r = f.datos.get("receptor", {})
    datos = {"ver": 1, "fecha": f.fecha.isoformat(), "cuit": int(cuit or 0), "ptoVta": f.punto_venta,
             "tipoCmp": FACTURA_C, "nroCmp": f.numero or 0, "importe": round(f.monto, 2), "moneda": "PES", "ctz": 1,
             "tipoDocRec": r.get("doc_tipo", 99), "nroDocRec": r.get("doc_nro", 0), "tipoCodAut": "E",
             "codAut": int(f.cae) if (f.cae or "").isdigit() else 0}
    return "https://www.afip.gob.ar/fe/qr/?p=" + base64.b64encode(json.dumps(datos).encode()).decode()


# ---------- Afip SDK ----------

def _afipsdk(aj: AjustesCobros, ruta: str, cuerpo: dict) -> dict:
    with httpx.Client(timeout=40, transport=transporte) as c:
        r = c.post(f"{AFIPSDK}/{ruta}", json=cuerpo, headers={"Authorization": f"Bearer {aj.afipsdk_token}"})
    if r.status_code >= 400:
        raise ErrorFacturacion(f"Afip SDK respondió {r.status_code}: {r.text[:300]}")
    return r.json()


def _ticket(aj: AjustesCobros) -> dict:
    """Token y firma de ARCA para wsfe. Afip SDK los guarda y los renueva solo."""
    cuerpo = {"environment": aj.afip_entorno, "tax_id": aj.afip_cuit, "wsid": "wsfe"}
    if aj.afip_cert and aj.afip_key:
        cuerpo |= {"cert": aj.afip_cert, "key": aj.afip_key}
    t = _afipsdk(aj, "auth", cuerpo)
    return {"Token": t["token"], "Sign": t["sign"], "Cuit": aj.afip_cuit}


def _wsfe(aj: AjustesCobros, metodo: str, params: dict) -> dict:
    return _afipsdk(aj, "requests", {"environment": aj.afip_entorno, "method": metodo, "wsid": "wsfe",
                                     "params": params})


def _primero(x):
    return x[0] if isinstance(x, list) and x else x


def _lista(x) -> list:
    return x if isinstance(x, list) else ([x] if x else [])


def _errores(resultado: dict, detalle: dict | None = None) -> str:
    errores = _lista((resultado.get("Errors") or {}).get("Err"))
    errores += _lista(((detalle or {}).get("Observaciones") or {}).get("Obs"))
    textos = [f"{e.get('Code')}: {e.get('Msg')}" for e in errores if isinstance(e, dict)]
    return "; ".join(textos) or "ARCA rechazó el comprobante sin detalle."


def solicitar_cae(aj: AjustesCobros, f: Factura) -> tuple[int, str, date]:
    """Pide el próximo número y el CAE de una Factura C. Devuelve número, CAE y vencimiento del CAE."""
    auth = _ticket(aj)
    ultimo = _wsfe(aj, "FECompUltimoAutorizado", {"Auth": auth, "PtoVta": f.punto_venta, "CbteTipo": FACTURA_C})
    numero = int(ultimo.get("FECompUltimoAutorizadoResult", ultimo).get("CbteNro", 0)) + 1
    r = f.datos["receptor"]
    desde, hasta = date.fromisoformat(f.datos["desde"]), date.fromisoformat(f.datos["hasta"])
    detalle = {
        "Concepto": 2,  # servicios
        "DocTipo": r["doc_tipo"], "DocNro": r["doc_nro"],
        "CbteDesde": numero, "CbteHasta": numero, "CbteFch": _aaaammdd(f.fecha),
        "ImpTotal": round(f.monto, 2), "ImpTotConc": 0, "ImpNeto": round(f.monto, 2), "ImpOpEx": 0,
        "ImpIVA": 0, "ImpTrib": 0,  # la Factura C no discrimina IVA
        "FchServDesde": _aaaammdd(desde), "FchServHasta": _aaaammdd(hasta), "FchVtoPago": _aaaammdd(f.fecha),
        "MonId": "PES", "MonCotiz": 1,
        "CondicionIVAReceptorId": r["condicion_iva_id"],
    }
    resp = _wsfe(aj, "FECAESolicitar", {"Auth": auth, "FeCAEReq": {
        "FeCabReq": {"CantReg": 1, "PtoVta": f.punto_venta, "CbteTipo": FACTURA_C},
        "FeDetReq": {"FECAEDetRequest": detalle}}})
    resultado = resp.get("FECAESolicitarResult", resp)
    det = _primero((resultado.get("FeDetResp") or {}).get("FECAEDetResponse")) or {}
    if det.get("Resultado") != "A" or not det.get("CAE"):
        raise ErrorFacturacion(_errores(resultado, det))
    vto = str(det.get("CAEFchVto"))
    return numero, str(det["CAE"]), date(int(vto[:4]), int(vto[4:6]), int(vto[6:8]))


# ---------- Emisión ----------

def facturar(s, pago: Pago, aj: AjustesCobros) -> Factura:
    """Factura un pago aprobado. Es idempotente: un pago tiene una sola factura."""
    f = pago.factura
    if f is None:
        susc, cliente = pago.suscripcion, pago.suscripcion.cliente
        tipo = "C" if pago.moneda == "ARS" else "E"
        f = Factura(pago_id=pago.id, tipo=tipo, estado="pendiente", origen="manual" if tipo == "E" else aj.facturacion,
                    punto_venta=aj.afip_punto_venta_c if tipo == "C" else aj.afip_punto_venta_e,
                    fecha=hoy_ar(), monto=pago.monto, moneda=pago.moneda,
                    datos={"receptor": receptor(cliente), "concepto": planes.detalle(susc.plan, susc.periodo),
                           "desde": pago.desde.isoformat(), "hasta": pago.hasta.isoformat(),
                           "forma_pago": pago.origen})
        if tipo == "E":
            f.datos = {**f.datos, "moneda_arca": MONEDA_ARCA[pago.moneda], "tipo_exportacion": "2 - Servicios",
                       "idioma": "Español"}
        s.add(f)
        s.flush()
        pago.factura = f
    if f.tipo == "E" or f.estado in ("emitida", "simulada"):
        if f.tipo == "E" and f.estado == "pendiente" and f.intentos == 0:
            f.intentos = 1
            avisos.al_admin(aj, "Factura E para hacer",
                            f"Cobro de {planes.formato(f.monto, f.moneda)} de {f.datos['receptor']['nombre']} "
                            f"({f.datos['receptor']['pais']}). Los datos están en el panel, en Cobros.")
        return f
    f.intentos += 1
    if f.origen == "demo" or aj.facturacion == "demo":
        f.origen, f.estado = "demo", "simulada"
        f.numero = (s.scalar(select(func.max(Factura.numero)).where(Factura.origen == "demo")) or 0) + 1
        f.cae, f.cae_vto, f.error = "00000000000000", f.fecha, None
        return f
    try:
        f.numero, f.cae, f.cae_vto = solicitar_cae(aj, f)
        f.estado, f.error, f.origen = "emitida", None, "afipsdk"
        f.datos = {**f.datos, "qr": qr_arca(f, aj.afip_cuit)}
    except Exception as e:  # se reintenta en las tareas diarias
        f.estado, f.error = "error", str(e)[:500]
        log.warning("No se pudo emitir la factura %s: %s", f.id, e)
        if f.intentos in (1, 3):
            avisos.al_admin(aj, "Una factura no salió", f"Pago {pago.id}: {f.error}")
    return f


def marcar_emitida(f: Factura, numero: int, cae: str | None) -> Factura:
    """Para la Factura E hecha a mano en Comprobantes en línea."""
    f.numero, f.cae, f.estado, f.error = numero, cae or None, "emitida", None
    return f
