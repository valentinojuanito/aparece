"""Lo que comparten los tests del puente de reservas: una base vacía por test."""

import os

import pytest


@pytest.fixture()
def base(tmp_path, monkeypatch):
    """Base vacía y variables RESERVAS_*, MP_* y ADMIN_CLAVE en sus valores por defecto (sin Mercado Pago).

    Corre con SQLite en una carpeta temporal. Para correr los mismos tests contra Postgres (así es producción):
    RESERVAS_TESTS_DB=postgresql://…/algo_prueba pytest tests/reservas. Ojo: borra y vuelve a crear las tablas res_*.
    """
    url = os.environ.get("RESERVAS_TESTS_DB") or f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    for variable in [v for v in os.environ if v.startswith(("RESERVAS_", "MP_")) and v != "RESERVAS_TESTS_DB"]:
        monkeypatch.delenv(variable)
    monkeypatch.delenv("ADMIN_CLAVE", raising=False)
    monkeypatch.delenv("RENDER", raising=False)  # fuera de Render: la IP de cada pedido es la de la conexión
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    from app import db
    from app.reservas import avisos, mail, modelos  # noqa: F401  (modelos registra las tablas res_*)

    # Los mails no salen solos en un hilo: cada test llama a avisos.despachar() cuando quiere, y nunca a Resend.
    monkeypatch.setattr(avisos, "EN_SEGUNDO_PLANO", False)
    monkeypatch.setattr(mail, "transporte", _sin_red_de_verdad)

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
    yield
    for motor in motores:
        motor.dispose()
    event.remove(Engine, "connect", _validar_claves_foraneas)


def _sin_red_de_verdad(pedido):
    raise AssertionError(f"Un test intentó llamar de verdad a {pedido.url.host}: usá el fixture «resend».")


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
    falso = MercadoPagoFalso()
    monkeypatch.setattr(mp_api, "transporte", httpx.MockTransport(falso.atender))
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
    falso = ResendFalso()
    monkeypatch.setattr(mail, "transporte", httpx.MockTransport(falso.atender))
    return falso
