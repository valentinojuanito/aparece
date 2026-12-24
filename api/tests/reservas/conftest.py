"""Lo que comparten los tests del puente de reservas: una base vacía por test."""

import os

import pytest


@pytest.fixture()
def base(tmp_path, monkeypatch):
    """Base vacía y variables RESERVAS_*, MP_*, GOOGLE_* y ADMIN_CLAVE en sus valores por defecto (sin Mercado Pago, sin
    Google Calendar, y con RESERVAS_SOLO_DEMO cerrado, como sin la variable: «mp» y «resend» lo abren).

    Corre con SQLite en una carpeta temporal. Para correr los mismos tests contra Postgres (así es producción):
    RESERVAS_TESTS_DB=postgresql://…/algo_prueba pytest tests/reservas. Ojo: borra y vuelve a crear las tablas res_*.
    """
    url = os.environ.get("RESERVAS_TESTS_DB") or f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    for variable in [v for v in os.environ if v.startswith(("RESERVAS_", "MP_", "GOOGLE_")) and v != "RESERVAS_TESTS_DB"]:
        monkeypatch.delenv(variable)
    monkeypatch.delenv("ADMIN_CLAVE", raising=False)
    monkeypatch.delenv("RENDER", raising=False)  # fuera de Render: la IP de cada pedido es la de la conexión
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    from app import db
    from app.reservas import avisos, mail, modelos, pagos_mp  # noqa: F401  (modelos registra las tablas res_*)

    monkeypatch.setattr(pagos_mp, "_ultima_busqueda", None)  # la búsqueda de pagos de otro test no cuenta (/salud)

    # Los mails no salen solos en un hilo: cada test llama a avisos.despachar() cuando quiere, y nunca a Resend.
    # Si un test intenta mandar un mail sin el fixture «resend», el pedido queda anotado y el test falla al terminar
    # (avisos atrapa los errores del envío, así que una excepción sola pasaría desapercibida).
    import httpx

    llamadas_a_la_red = []
    monkeypatch.setattr(avisos, "EN_SEGUNDO_PLANO", False)
    monkeypatch.setattr(mail, "transporte", httpx.MockTransport(_sin_red_de_verdad(llamadas_a_la_red)))
    # Lo mismo con Google: sin el fixture «google», ningún test le habla (y nunca al de verdad).
    from app.reservas.agendas import google_api

    llamadas_a_google = []
    monkeypatch.setattr(google_api, "transporte", httpx.MockTransport(_sin_red_de_verdad(llamadas_a_google)))
    monkeypatch.setattr(google_api, "_dormir", lambda _segundos: None)
    google_api.olvidar()

    # Cada arranque de la app vuelve a llamar a db.iniciar(), que arma un motor nuevo: se anotan todos para cerrarlos.
    motores, iniciar = [], db.iniciar

    def iniciar_y_anotar(*args, **kwargs):
        iniciar(*args, **kwargs)
        motores.append(db._engine)

    monkeypatch.setattr(db, "iniciar", iniciar_y_anotar)
    event.listen(Engine, "connect", _validar_claves_foraneas)
    if not url.startswith("sqlite"):
        _vaciar_postgres_de_prueba(url)
    db.iniciar(url)
    yield llamadas_a_la_red
    for motor in motores:
        motor.dispose()
    event.remove(Engine, "connect", _validar_claves_foraneas)
    assert not llamadas_a_la_red, f"Un test intentó mandar un mail de verdad a {llamadas_a_la_red}: usá el fixture «resend»."
    assert not llamadas_a_google, f"Un test intentó hablar con Google de verdad ({llamadas_a_google}): usá el fixture «google»."


def _sin_red_de_verdad(anotadas: list):
    """Transporte de mail por defecto: anota a qué host se quiso llamar y no llama a nadie."""
    import httpx

    def atender(pedido: httpx.Request) -> httpx.Response:
        anotadas.append(pedido.url.host)
        raise httpx.ConnectError("Los tests no llaman de verdad a nadie: usá el fixture «resend» o «google».",
                                 request=pedido)

    return atender


def _validar_claves_foraneas(conexion, _registro) -> None:
    """SQLite no valida las claves foráneas si no se le pide; Postgres (producción) sí.

    Con esto, guardar un hijo antes que su padre (un pago antes que su reserva) falla en los tests igual que en producción.
    """
    if type(conexion).__module__.startswith("sqlite3"):
        conexion.execute("PRAGMA foreign_keys=ON")


def _vaciar_postgres_de_prueba(url: str) -> None:
    from sqlalchemy import create_engine

    from app import db

    if "prueba" not in url and "test" not in url:
        raise pytest.UsageError("RESERVAS_TESTS_DB tiene que ser una base de prueba (con «prueba» o «test» en el "
                                "nombre): se borran las tablas res_*.")
    motor = create_engine(db._url(url))
    tablas = [t for t in db.Base.metadata.sorted_tables if t.name.startswith("res_")]
    db.Base.metadata.drop_all(motor, tables=tablas)
    motor.dispose()


@pytest.fixture()
def cliente(base):
    """La API entera en memoria, con la base de prueba."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def mp(base, monkeypatch):
    """Mercado Pago simulado (httpx.MockTransport: nunca se llama al de verdad) y las variables de la aplicación de
    reservas cargadas con valores de prueba. Devuelve el MercadoPagoFalso para mirar qué se le pidió."""
    import httpx

    from app.reservas import mp_api

    from .mp_falso import CONFIG, MercadoPagoFalso

    for nombre, valor in CONFIG.items():
        monkeypatch.setenv(nombre, valor)
    # Abre RESERVAS_SOLO_DEMO a la vista: los tests que cobran con negocios que no son demo lo necesitan. Los que miran
    # el interruptor lo cambian (test_solo_demo.py).
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "0")
    falso = MercadoPagoFalso()
    monkeypatch.setattr(mp_api, "transporte", httpx.MockTransport(falso.atender))
    return falso


@pytest.fixture()
def google(base, monkeypatch):
    """Google simulado (httpx.MockTransport: nunca se llama al de verdad) y las variables de Google Calendar cargadas con
    valores de prueba. Devuelve el GoogleFalso para mirar qué se le pidió. No abre RESERVAS_SOLO_DEMO."""
    import httpx

    from app.reservas.agendas import google_api

    from .google_falso import CONFIG, GoogleFalso

    for nombre, valor in CONFIG.items():
        monkeypatch.setenv(nombre, valor)
    falso = GoogleFalso()
    monkeypatch.setattr(google_api, "transporte", httpx.MockTransport(falso.atender))
    return falso


@pytest.fixture()
def resend(base, monkeypatch):
    """Resend simulado (httpx.MockTransport) y las variables RESERVAS_MAIL_* cargadas. Devuelve el ResendFalso para
    mirar qué mails «salieron»."""
    import httpx

    from app.reservas import mail

    from .mail_falso import CONFIG, ResendFalso

    for nombre, valor in CONFIG.items():
        monkeypatch.setenv(nombre, valor)
    monkeypatch.setenv("RESERVAS_SOLO_DEMO", "0")  # abierto a la vista, como en «mp»: si no, solo el demo manda mails
    falso = ResendFalso()
    monkeypatch.setattr(mail, "transporte", httpx.MockTransport(falso.atender))
    return falso
