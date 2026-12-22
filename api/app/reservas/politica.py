"""La política de cancelación de un negocio, en datos: cuántas horas de aviso hacen falta para que devuelva la seña, si la
seña se descuenta del precio y cuántos minutos de tolerancia hay por llegar tarde.

- No hay texto libre: el negocio carga tres datos y las frases las arma este código (regla 5). Lo que lee una persona o
  un agente nunca lo escribió el negocio.
- Cada cambio es una versión nueva, con su fecha (res_politicas). Las anteriores no se tocan ni se borran: la reserva
  guarda qué versión tuvo delante la persona y el texto exacto (reservas.retener), y eso no cambia más.
- Un negocio sin política cargada tiene la versión 0 y una frase fija que lo dice: tampoco se inventa una.
- Nada de esto devuelve plata: la devolución de una seña la hace el negocio desde su Mercado Pago (regla 1). La
  devolución automática va en otro cambio.
"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .modelos import ZONA_HORARIA, Politica

HORAS_MAXIMAS = 720  # 30 días
TOLERANCIA_MAXIMA = 180
SIN_POLITICA = ("El negocio todavía no cargó su política de cancelación: si cancelás, la devolución de la seña se "
                "arregla con el negocio.")
# Va siempre que la política prometa una devolución: hoy ninguna devolución sale sola.
LA_DEVUELVE_EL_NEGOCIO = "La devolución la hace el negocio, no es automática."


class DatosDePolitica(BaseModel):
    """Lo que carga el negocio. Los tres datos juntos: una política a medias no se publica."""
    model_config = ConfigDict(extra="forbid")

    horas_aviso: int = Field(ge=0, le=HORAS_MAXIMAS, strict=True,
                             description="Con cuántas horas de aviso (o más) devuelve la seña. 0: nunca la devuelve.")
    sena_descuenta: bool = Field(strict=True, description="true si la seña se descuenta del precio del servicio.")
    tolerancia_minutos: int | None = Field(None, ge=0, le=TOLERANCIA_MAXIMA, strict=True,
                                           description="Minutos de tolerancia por llegar tarde. null: no lo dice.")


class PoliticaPublica(BaseModel):
    version: int = Field(description="El número de esta versión de la política. 0 si el negocio no cargó ninguna.")
    cargada: bool = Field(description="false si el negocio todavía no cargó su política: no inventes una.")
    desde: date | None = Field(description="Desde qué día vale esta versión (Argentina). null si no hay.")
    horas_aviso: int | None = Field(description="Con cuántas horas de aviso (o más) el negocio devuelve la seña. 0: no "
                                                "la devuelve nunca. null si no cargó política.")
    sena_descuenta: bool | None = Field(description="true si la seña se descuenta del precio. null si no cargó política.")
    tolerancia_minutos: int | None = Field(description="Minutos de tolerancia por llegar tarde. null si no lo dice.")
    frases: list[str] = Field(description="La política en frases, armadas por el sistema con esos datos (no las "
                                          "escribió el negocio).")
    texto: str = Field(description="Las mismas frases, en un solo texto: es lo que se le muestra a la persona antes de "
                                   "reservar y de pagar, tal cual, y lo que queda guardado en su reserva.")


class PoliticaAceptada(BaseModel):
    version: int = Field(description="La versión de la política que la persona tuvo delante al reservar (0: el negocio "
                                     "no había cargado ninguna).")
    texto: str = Field(description="El texto exacto que se le mostró. No cambia aunque el negocio cambie su política.")


def frases(horas_aviso: int, sena_descuenta: bool, tolerancia_minutos: int | None) -> list[str]:
    """La política, en frases para una persona. Es el único lugar donde se escriben."""
    if horas_aviso == 0:
        salida = ["Si cancelás, la seña no se devuelve."]
    else:
        horas = "1 hora" if horas_aviso == 1 else f"{horas_aviso} horas"
        salida = [f"Si cancelás con {horas} o más de anticipación, te devuelven la seña; con menos, no."]
    salida.append("La seña se descuenta del precio del servicio." if sena_descuenta
                  else "La seña no se descuenta del precio del servicio: se paga aparte.")
    if tolerancia_minutos == 0:
        salida.append("No hay tolerancia por llegar tarde.")
    elif tolerancia_minutos is not None:
        minutos = "1 minuto" if tolerancia_minutos == 1 else f"{tolerancia_minutos} minutos"
        salida.append(f"Tolerancia por llegar tarde: {minutos}.")
    if horas_aviso > 0:
        salida.append(LA_DEVUELVE_EL_NEGOCIO)
    return salida


def de_los_datos(datos: DatosDePolitica) -> str:
    """El texto de una política con esos datos, como se le muestra a la persona."""
    return " ".join(frases(datos.horas_aviso, datos.sena_descuenta, datos.tolerancia_minutos))


def vigente(s, negocio_id: str) -> Politica | None:
    """La última versión cargada, o None si el negocio no cargó ninguna."""
    return s.scalars(select(Politica).where(Politica.negocio_id == negocio_id)
                     .order_by(Politica.version.desc()).limit(1)).first()


def publicar(fila: Politica | None) -> PoliticaPublica:
    if fila is None:
        return PoliticaPublica(version=0, cargada=False, desde=None, horas_aviso=None, sena_descuenta=None,
                               tolerancia_minutos=None, frases=[SIN_POLITICA], texto=SIN_POLITICA)
    lineas = frases(fila.horas_aviso, fila.sena_descuenta, fila.tolerancia_minutos)
    return PoliticaPublica(version=fila.version, cargada=True, desde=fila.creado.astimezone(ZONA_HORARIA).date(),
                           horas_aviso=fila.horas_aviso, sena_descuenta=fila.sena_descuenta,
                           tolerancia_minutos=fila.tolerancia_minutos, frases=lineas, texto=" ".join(lineas))


def de(s, negocio_id: str) -> PoliticaPublica:
    """La política de un negocio como se muestra hoy."""
    return publicar(vigente(s, negocio_id))


def guardar(s, negocio_id: str, datos: DatosDePolitica, momento: datetime) -> bool:
    """Deja la política como dicen los datos. Si cambia algo, es una versión nueva (la anterior queda); si no, nada.
    Devuelve si hubo versión nueva. Quien llama ya tiene tomada la fila del negocio: dos cambios a la vez van de a uno."""
    actual = vigente(s, negocio_id)
    nuevos = (datos.horas_aviso, datos.sena_descuenta, datos.tolerancia_minutos)
    if actual is not None and (actual.horas_aviso, actual.sena_descuenta, actual.tolerancia_minutos) == nuevos:
        return False
    s.add(Politica(negocio_id=negocio_id, version=(actual.version if actual else 0) + 1, creado=momento,
                   horas_aviso=datos.horas_aviso, sena_descuenta=datos.sena_descuenta,
                   tolerancia_minutos=datos.tolerancia_minutos))
    s.flush()
    return True
