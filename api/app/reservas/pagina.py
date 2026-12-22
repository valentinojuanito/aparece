"""La página pública de un negocio (/reservar?n=…), para que le sirva de web: su ficha, el título y la descripción de la
página y sus datos estructurados (JSON-LD de schema.org).

- Los datos estructurados se arman acá, con la ficha pública y nada más: lo que no está cargado no se pone (ni dirección
  que no sea pública, ni precio que el negocio no publica, ni política que no cargó). Sin reseñas ni puntajes.
- Un negocio de demostración o de prueba no lleva datos estructurados y su página no se indexa: nada los presenta como
  negocios reales («lo simulado se dice»).
- Las preguntas frecuentes las escribió el negocio: acá van como texto de un FAQPage (la página las escapa al
  escribirlas). No pasan por ninguna tool de esta forma: hacia un agente van en ficha.texto_del_negocio.
- La dirección de la página la manda la web en «url» y acá solo se acepta si es exactamente la de la página de ese
  negocio: en la web que la API conoce (RESERVAS_WEB_URL) si está configurada; si no (la compu, una prueba), cualquiera
  con esa forma.
"""

import re
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import sesion
from . import ficha as fichas
from . import mensajes
from .disponibilidad import DatoInvalido
from .ficha import FichaPublica
from .modelos import Negocio

# Rubro guardado → tipo de schema.org y cómo se escribe. Lo que no está acá es un LocalBusiness con el rubro tal cual.
_RUBROS = {
    "odontologia": ("Dentist", "Odontología"),
    "estetica": ("BeautySalon", "Estética"),
    "peluqueria": ("HairSalon", "Peluquería"),
    "kinesiologia": ("Physiotherapy", "Kinesiología"),
    "gastronomia": ("Restaurant", "Gastronomía"),
}
_DIAS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_HOST = r"[a-z0-9]([a-z0-9.-]{0,98}[a-z0-9])?(:\d{1,5})?"
_URL = re.compile(rf"(https://{_HOST}|http://(localhost|127\.0\.0\.1)(:\d{{1,5}})?)(/[A-Za-z0-9_-]{{1,40}}){{0,3}}/reservar/\?n=")


class PaginaDelNegocio(BaseModel):
    ficha: FichaPublica
    titulo: str = Field(description="El título de la página: nombre, rubro y barrio.")
    descripcion: str = Field(description="La descripción de la página (meta description).")
    indexable: bool = Field(description="false en un negocio de demostración o de prueba: la página lleva noindex.")
    json_ld: dict | None = Field(description="Los datos estructurados de schema.org, listos para escribir en la "
                                             "página. null en un negocio de demostración o de prueba.")


def _lugar(f: FichaPublica) -> str:
    """«Tolosa, La Plata», la localidad sola o, si no cargó ninguna de las dos, la zona."""
    return ", ".join(parte for parte in (f.barrio, f.localidad) if parte) or f.negocio.zona


def _rubro(f: FichaPublica) -> str:
    rubro = f.negocio.rubro
    return _RUBROS[rubro][1] if rubro in _RUBROS else rubro[:1].upper() + rubro[1:]


def titulo(f: FichaPublica) -> str:
    if f.negocio.demo:
        return f"{f.negocio.nombre} (negocio de demostración) · Turnos online"
    rubro, lugar = _rubro(f), _lugar(f)
    del_medio = f"{rubro} en {lugar}" if rubro and lugar else rubro or lugar
    return " · ".join(parte for parte in (f.negocio.nombre, del_medio, "Turnos online") if parte)


def descripcion(f: FichaPublica) -> str:
    if f.negocio.demo:
        return ("Negocio de demostración de Aparecé: los datos y los horarios son inventados, para probar cómo se "
                "reserva un turno.")
    rubro, lugar = _rubro(f), _lugar(f)
    que = rubro[:1].lower() + rubro[1:]
    donde = f", {que} en {lugar}" if que and lugar else f", {que}" if que else f", en {lugar}" if lugar else ""
    return (f"Reservá tu turno en {f.negocio.nombre}{donde}. Horarios libres, precios y política de cancelación a la "
            "vista.")


def datos_estructurados(f: FichaPublica, url: str | None = None) -> dict | None:
    """El JSON-LD de la página de un negocio real, solo con lo que cargó. None para un negocio de demostración."""
    if f.negocio.demo:
        return None
    negocio: dict = {"@type": _RUBROS.get(f.negocio.rubro, ("LocalBusiness",))[0], "name": f.negocio.nombre}
    if url:
        negocio["@id"] = negocio["url"] = url
    if f.negocio.telefono:
        negocio["telephone"] = f.negocio.telefono
    lugar = _lugar(f)
    if f.negocio.direccion or lugar:
        negocio["address"] = {"@type": "PostalAddress",
                              **({"streetAddress": f.negocio.direccion} if f.negocio.direccion else {}),
                              **({"addressLocality": lugar} if lugar else {}), "addressCountry": "AR"}
    if f.horario_de_atencion:
        negocio["openingHoursSpecification"] = [
            {"@type": "OpeningHoursSpecification", "dayOfWeek": f"https://schema.org/{_DIAS[tramo.dia]}",
             "opens": tramo.desde, "closes": "23:59" if tramo.hasta == "24:00" else tramo.hasta}
            for tramo in f.horario_de_atencion]
    if f.servicios:
        # La política va en cada servicio (termsOfService es de Service), y solo si el negocio la cargó.
        terminos = {"termsOfService": f.politica.texto} if f.politica.cargada else {}
        negocio["makesOffer"] = [
            {"@type": "Offer", "itemOffered": {"@type": "Service", "name": sv.nombre, **terminos},
             **({"price": sv.precio, "priceCurrency": "ARS"} if sv.precio is not None else {})}
            for sv in f.servicios]
    if url and any(sv.se_puede_reservar for sv in f.servicios):
        negocio["potentialAction"] = {"@type": "ReserveAction", "target": {
            "@type": "EntryPoint", "urlTemplate": url,
            "actionPlatform": ["https://schema.org/DesktopWebPlatform", "https://schema.org/MobileWebPlatform"]}}
    grafo = [negocio]
    preguntas = f.texto_del_negocio.preguntas_frecuentes
    if preguntas:
        grafo.append({"@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": p.pregunta, "acceptedAnswer": {"@type": "Answer", "text": p.respuesta}}
            for p in preguntas]})
    return {"@context": "https://schema.org", "@graph": grafo}


_URL_AJENA = "«url» tiene que ser la dirección pública de la página de reservas de ese negocio."


def validar_url(url: object, negocio_id: str) -> str | None:
    """La dirección pública de la página de ese negocio, como la arma la web. Cualquier otra cosa, DatoInvalido."""
    if url is None:
        return None
    coincide = _URL.match(url) if isinstance(url, str) and len(url) <= 300 else None
    if coincide is None or url[coincide.end():] != negocio_id:
        raise DatoInvalido(_URL_AJENA)
    # Si la API sabe cuál es la web, la página es la de esa web y ninguna otra: los datos estructurados no apuntan a
    # un sitio ajeno aunque alguien lo pida.
    web = mensajes.web_url()
    if web and url != f"{web}/reservar/?n={negocio_id}":
        raise DatoInvalido(_URL_AJENA)
    return url


def de(negocio_id: object, url: object = None, *, ahora: datetime | None = None) -> PaginaDelNegocio:
    """Lo que necesita /reservar para presentar al negocio. NoExiste si no existe o está inactivo."""
    f = fichas.ver_negocio(negocio_id, ahora=ahora)
    url = validar_url(url, f.negocio.id)
    with sesion() as s:
        de_prueba = bool(s.scalar(select(Negocio.prueba).where(Negocio.id == f.negocio.id)))
    real = not f.negocio.demo and not de_prueba
    return PaginaDelNegocio(ficha=f, titulo=titulo(f), descripcion=descripcion(f), indexable=real,
                            json_ld=datos_estructurados(f, url) if real else None)
