"""Ajustes del puente de reservas, leídos del entorno en cada llamada."""

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

from . import direccion

load_dotenv()

# El servidor MCP solo atiende pedidos que llegan con uno de estos Host. «host:*» acepta cualquier puerto.
HOSTS_LOCALES = "localhost:*,127.0.0.1:*,[::1]:*"


MINIMO_RETENCION = 5


def _entero(nombre: str, defecto: int, minimo: int, maximo: int) -> int:
    try:
        valor = int(os.getenv(nombre, "") or defecto)
    except ValueError:
        return defecto
    return min(max(valor, minimo), maximo)


def _lista(valor: str) -> list[str]:
    return [v.strip() for v in valor.split(",") if v.strip()]


@dataclass(frozen=True)
class AjustesReservas:
    # Con cuántos minutos de anticipación, como mínimo, se puede reservar un turno.
    anticipacion_minutos: int
    # Hasta cuántos días hacia adelante se ofrecen turnos (el último día entra entero).
    dias_adelante: int
    # Hosts permitidos para el servidor MCP (protección contra DNS rebinding). En producción, el dominio de la API: el de
    # RESERVAS_MCP_HOSTS y, con un dominio propio, también el que sale de RESERVAS_WEB_URL (direccion.py).
    mcp_hosts: list[str]
    # Cuántos minutos se guarda el lugar de una reserva que espera el pago de la seña. Al menos 5: el link de pago deja
    # de cobrar 2 minutos antes, y con menos casi no queda tiempo para pagar.
    minutos_retencion: int
    # Cuántas llamadas por minuto a las tools que escriben (reservar, cancelar_reserva) acepta /mcp de una misma IP. Es
    # también el número de lo que escribe en /api/reservas (en su propio balde).
    mcp_llamadas_por_minuto: int
    # Lo mismo para las tools que solo leen (buscar_negocios, ver_servicios, ver_horarios, ver_reserva) y para lo que
    # solo lee en /api/reservas. Más alto: por una misma IP pueden llegar muchas personas (la nube de un proveedor de
    # agentes, el wifi de un negocio), cada reserva lleva varias lecturas y la página que espera un pago consulta seguido.
    mcp_lecturas_por_minuto: int
    # Cuántas reservas sin seña toma un negocio real por hora y por día, sumando la web y los agentes. Las reservas sin
    # seña quedan confirmadas al instante y el teléfono no se verifica: es el freno que cuida la agenda de cada negocio
    # (ver reservas._frenar_si_llueven). El demo no lo tiene.
    sin_sena_por_hora: int
    sin_sena_por_dia: int


def ajustes() -> AjustesReservas:
    return AjustesReservas(
        anticipacion_minutos=_entero("RESERVAS_ANTICIPACION_MINUTOS", 60, 0, 60 * 24 * 30),
        dias_adelante=_entero("RESERVAS_DIAS_ADELANTE", 30, 0, 365),
        mcp_hosts=_lista(os.getenv("RESERVAS_MCP_HOSTS", "") or HOSTS_LOCALES) + direccion.hosts_del_mcp(),
        minutos_retencion=_entero("RESERVAS_MINUTOS_RETENCION", 15, MINIMO_RETENCION, 24 * 60),
        mcp_llamadas_por_minuto=_entero("RESERVAS_MCP_LLAMADAS_POR_MINUTO", 30, 1, 100_000),
        mcp_lecturas_por_minuto=_entero("RESERVAS_MCP_LECTURAS_POR_MINUTO", 120, 1, 100_000),
        sin_sena_por_hora=_entero("RESERVAS_SIN_SENA_POR_HORA", 12, 1, 100_000),
        sin_sena_por_dia=_entero("RESERVAS_SIN_SENA_POR_DIA", 40, 1, 100_000),
    )


def _texto(nombre: str) -> str:
    return (os.getenv(nombre, "") or "").strip()


def _si(nombre: str) -> bool:
    return _texto(nombre).lower() in ("1", "si", "sí", "true")


def solo_demo() -> bool:
    """¿Está todo cerrado menos el negocio de demostración (RESERVAS_SOLO_DEMO)? Sí, salvo con RESERVAS_SOLO_DEMO=0.

    Cerrado, un negocio que no es demo (real o de prueba) no cobra seña, no puede pedir el link para conectar Mercado
    Pago y no manda mails: es la decisión de Valentino hasta la prueba real en Render. Sin la variable, vacía o con
    cualquier otro valor está cerrado: un valor mal escrito no abre nada."""
    return _texto("RESERVAS_SOLO_DEMO") != "0"


def proveedor_de_pagos() -> str:
    """Con qué proveedor se cobran las señas nuevas (RESERVAS_PAGOS_PROVEEDOR). Vacío: el de siempre, Mercado Pago. Los
    nombres que valen están en pagos/proveedores.py; con otro, la app no arranca."""
    return _texto("RESERVAS_PAGOS_PROVEEDOR").lower()


@dataclass(frozen=True)
class AjustesMP:
    """Mercado Pago de los negocios (la seña). Los secretos no salen en el repr: así no terminan en un log."""
    # La aplicación de Aparecé en Mercado Pago Developers (modelo marketplace). Con ella cada negocio conecta SU cuenta.
    client_id: str
    client_secret: str = field(repr=False)
    # Adonde vuelve el dueño del negocio después de autorizar: https://<la API>/api/reservas/mp/oauth/vuelta. Con un dominio
    # propio sale de RESERVAS_WEB_URL (direccion.vuelta_de_mp).
    redirect_uri: str
    # La clave secreta de los avisos (Webhooks) de esa aplicación: valida la firma x-signature.
    webhook_secret: str = field(repr=False)
    # La clave anterior, solo mientras se cambia por una nueva («Restablecer» en Mercado Pago): los avisos firmados con
    # la vieja que todavía estén en camino también valen. Vacía el resto del tiempo.
    webhook_secret_anterior: str = field(repr=False)
    # Pide a Mercado Pago tokens de prueba al conectar (test_token): solo para probar con cuentas de prueba.
    tokens_de_prueba: bool
    # PKCE en la conexión (hay que activarlo también en la aplicación de Mercado Pago). Sí, salvo MP_RESERVAS_PKCE=0.
    pkce: bool
    # El demo cobra la seña de verdad solo si se pide (RESERVAS_DEMO_COBRA=1) y tiene Mercado Pago conectado: sirve
    # para probar el cobro de punta a punta. Si no, su seña es simulada, como el resto del demo.
    demo_cobra: bool
    # Adonde se manda al dueño a autorizar (ver mp_api.AUTORIZACION). Vacío: el de la doc de OAuth.
    autorizacion: str
    # Cuántos segundos de diferencia se aceptan entre el ts de la firma de un aviso y nuestro reloj.
    segundos_aviso: int
    # Cada cuántos minutos corre la tarea periódica (renovar tokens, reintentar avisos, buscar pagos sin aviso). Corto:
    # si un aviso no llega (o es un pago de prueba, que no avisa), el pago se encuentra igual antes de que venza la
    # retención de 15 minutos.
    minutos_tarea: int

    @property
    def avisos_url(self) -> str:
        """Adonde manda Mercado Pago los avisos de pago: la misma API que recibe la vuelta del OAuth."""
        if not self.redirect_uri.startswith("https://"):
            return ""
        origen = self.redirect_uri.split("/", 3)[:3]
        return "/".join(origen) + "/api/reservas/mp/avisos"


def ajustes_mp() -> AjustesMP:
    return AjustesMP(
        client_id=_texto("MP_RESERVAS_CLIENT_ID"),
        client_secret=_texto("MP_RESERVAS_CLIENT_SECRET"),
        redirect_uri=direccion.vuelta_de_mp(_texto("MP_RESERVAS_REDIRECT_URI")),
        webhook_secret=_texto("MP_RESERVAS_WEBHOOK_SECRET"),
        webhook_secret_anterior=_texto("MP_RESERVAS_WEBHOOK_SECRET_ANTERIOR"),
        tokens_de_prueba=_si("MP_RESERVAS_TOKENS_DE_PRUEBA"),
        pkce=_texto("MP_RESERVAS_PKCE").lower() not in ("0", "no", "false"),
        demo_cobra=_si("RESERVAS_DEMO_COBRA"),
        autorizacion=_texto("MP_RESERVAS_AUTORIZACION"),
        segundos_aviso=_entero("RESERVAS_MP_SEGUNDOS_AVISO", 300, 30, 24 * 3600),
        minutos_tarea=_entero("RESERVAS_MP_MINUTOS_TAREA", 2, 1, 24 * 60),
    )


def faltan_para_cobrar() -> list[str]:
    """Las variables que faltan para tomar señas (vacío = está todo). Solo los nombres, nunca los valores."""
    from .cifrado import hay_clave

    a = ajustes_mp()
    faltan = [nombre for nombre, valor in (("MP_RESERVAS_CLIENT_ID", a.client_id),
                                           ("MP_RESERVAS_CLIENT_SECRET", a.client_secret),
                                           ("MP_RESERVAS_REDIRECT_URI", a.avisos_url),
                                           ("MP_RESERVAS_WEBHOOK_SECRET", a.webhook_secret)) if not valor]
    return faltan + ([] if hay_clave() else ["RESERVAS_CLAVE_CIFRADO"])


@dataclass(frozen=True)
class AjustesGoogle:
    """El cliente OAuth de Aparecé en Google Cloud, para que cada negocio conecte SU Google Calendar (agendas/google.py).
    Sin estas variables Google Calendar no existe: ni el botón, ni las rutas, ni los avisos. El secreto no sale en el repr."""
    client_id: str
    client_secret: str = field(repr=False)
    # Adonde vuelve el dueño después de dar el permiso: https://<la API>/api/reservas/agendas/google/oauth/vuelta. Tiene
    # que estar cargada igual en el cliente OAuth de Google. Con un dominio propio sale de RESERVAS_WEB_URL.
    redirect_uri: str

    @property
    def avisos_url(self) -> str:
        """Adonde avisa Google cuando cambia un calendario. Vacío si la vuelta no es https de esa ruta."""
        return direccion.avisos_de_google(self.redirect_uri)


def ajustes_google() -> AjustesGoogle:
    return AjustesGoogle(client_id=_texto("GOOGLE_RESERVAS_CLIENT_ID"),
                         client_secret=_texto("GOOGLE_RESERVAS_CLIENT_SECRET"),
                         redirect_uri=direccion.vuelta_de_google(_texto("GOOGLE_RESERVAS_REDIRECT_URI")))


def faltan_para_google() -> list[str]:
    """Las variables que faltan para usar Google Calendar (vacío = está todo). Solo los nombres, nunca los valores. La
    dirección de vuelta cuenta como que falta si no es https o no termina en la ruta de la vuelta."""
    from .cifrado import hay_clave

    a = ajustes_google()
    # La dirección de vuelta tiene que estar cargada aunque después salga de RESERVAS_WEB_URL: sin las tres variables,
    # Google Calendar está apagado.
    vuelta = a.avisos_url if _texto("GOOGLE_RESERVAS_REDIRECT_URI") else ""
    faltan = [nombre for nombre, valor in (("GOOGLE_RESERVAS_CLIENT_ID", a.client_id),
                                           ("GOOGLE_RESERVAS_CLIENT_SECRET", a.client_secret),
                                           ("GOOGLE_RESERVAS_REDIRECT_URI", vuelta)) if not valor]
    return faltan + ([] if hay_clave() else ["RESERVAS_CLAVE_CIFRADO"])


def nombrar_faltantes(faltan: list[str]) -> str:
    """Las variables que faltan, para un texto. Si RESERVAS_CLAVE_CIFRADO está cargada pero es corta, lo dice (no
    falta: le faltan caracteres)."""
    from .cifrado import LARGO_MINIMO, VARIABLE

    return ", ".join(f"{nombre} (tiene que tener al menos {LARGO_MINIMO} caracteres)"
                     if nombre == VARIABLE and _texto(VARIABLE) else nombre for nombre in faltan)


# El panel de reservas abre solo con una ADMIN_CLAVE de al menos este largo (ver rutas._solo_admin).
LARGO_MINIMO_CLAVE_ADMIN = 32


def clave_admin() -> str:
    """La misma ADMIN_CLAVE del panel de Aparecé (el módulo no importa config: regla 6)."""
    return _texto("ADMIN_CLAVE")
