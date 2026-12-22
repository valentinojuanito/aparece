"""Día 8, punto E: scripts/respaldo.py. Solo lee la base y nunca muestra la cadena de conexión."""

import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from app.db import sesion

from . import ayudas as A
from .ayudas import LUNES, bsas
from .test_chequeo_render import chequeo

respaldo = chequeo.respaldo
URL = "postgresql://duenio:cl%40ve-secreta@ep-algo-123-pooler.sa-east-1.aws.neon.tech/aparece?sslmode=require"
PRIVADO = ("duenio", "cl@ve-secreta", "cl%40ve-secreta", "ep-algo-123", "neon.tech")


@pytest.fixture()
def programas(monkeypatch, tmp_path):
    """pg_dump y pg_restore de mentira. Anota cómo se los llamó."""
    llamadas = []
    estado = {"codigo": 0, "stderr": "", "indice": "1; 0 1 TABLE DATA public res_reservas x"}

    def correr(comando, *, env, **_opciones):
        llamadas.append((comando, env))
        if comando[0].endswith("pg_dump"):
            archivo = comando[comando.index("--file") + 1]
            open(archivo, "wb").write(b"copia")
            return subprocess.CompletedProcess(comando, estado["codigo"], "", estado["stderr"])
        return subprocess.CompletedProcess(comando, 0, estado["indice"], "")

    monkeypatch.setattr(respaldo.shutil, "which", lambda nombre, path=None: f"/bin/{nombre}")
    monkeypatch.setattr(respaldo.subprocess, "run", correr)
    monkeypatch.setattr(respaldo, "CARPETA", tmp_path / "respaldos")
    return llamadas, estado


def test_la_conexion_va_en_el_entorno_y_nunca_en_el_comando(programas, tmp_path, monkeypatch):
    monkeypatch.setenv("RESERVAS_RESPALDO_URL", URL)
    monkeypatch.setenv("PGHOST", "otra-base")
    llamadas, _ = programas
    archivo = respaldo.respaldar(URL, tmp_path / "r", ahora=datetime(2027, 1, 12, 15, 4, tzinfo=UTC))
    assert archivo.name == "reservas-2027-01-12-1504.dump" and archivo.read_bytes() == b"copia"
    (comando, entorno), (_, del_indice) = llamadas
    assert not [dato for dato in PRIVADO if dato in " ".join(comando)]
    # La conexión directa de Neon (sin «-pooler»), con la clave ya decodificada y sin poder escribir.
    assert entorno["PGHOST"] == "ep-algo-123.sa-east-1.aws.neon.tech"
    assert (entorno["PGUSER"], entorno["PGPASSWORD"], entorno["PGDATABASE"]) == ("duenio", "cl@ve-secreta", "aparece")
    assert entorno["PGSSLMODE"] == "require" and "read_only=on" in entorno["PGOPTIONS"]
    assert "RESERVAS_RESPALDO_URL" not in entorno and "PGHOST" not in del_indice
    assert respaldo.ultimo_respaldo(tmp_path / "r") == datetime(2027, 1, 12, 15, 4, tzinfo=UTC)


def test_si_falla_no_deja_nada_a_medias_ni_muestra_la_conexion(programas, monkeypatch, capsys):
    llamadas, estado = programas
    estado.update(codigo=1, stderr='connection to server at "ep-algo-123.sa-east-1.aws.neon.tech" failed: password '
                                   'authentication failed for user "duenio" (cl@ve-secreta)')
    monkeypatch.setenv("RESERVAS_RESPALDO_URL", URL)
    monkeypatch.setattr(respaldo, "respaldar", lambda url, _f=respaldo.respaldar: _f(url, respaldo.CARPETA))
    assert respaldo.main() == 1
    salida = capsys.readouterr()
    assert "pg_dump falló" in salida.out and "password authentication failed" in salida.out
    assert not [dato for dato in PRIVADO if dato in salida.out + salida.err]
    assert list(respaldo.CARPETA.iterdir()) == []


def test_una_copia_sin_las_reservas_no_sirve(programas, tmp_path):
    programas[1]["indice"] = "nada"
    with pytest.raises(respaldo.NoSePudo, match="no tiene la tabla de reservas"):
        respaldo.respaldar(URL, tmp_path / "r")
    assert list((tmp_path / "r").iterdir()) == []


@pytest.mark.parametrize("url", ["", "hola", "https://a:clave-x@b/c", "postgresql://solo-servidor/base",
                                 "postgresql://a:clave-x@b", "postgresql://a:clave-x@b:puerto/c"])
def test_una_cadena_mala_se_explica_sin_repetirla(url, monkeypatch, capsys):
    monkeypatch.setenv("RESERVAS_RESPALDO_URL", url)
    assert respaldo.main() == 1
    salida = capsys.readouterr().out
    assert "RESERVAS_RESPALDO_URL" in salida and "clave-x" not in salida and "solo-servidor" not in salida


def test_sin_pg_dump_dice_como_seguir(monkeypatch):
    monkeypatch.setattr(respaldo.shutil, "which", lambda *_a, **_k: None)
    with pytest.raises(respaldo.NoSePudo, match="RESERVAS_PG_BIN"):
        respaldo.respaldar(URL)


def test_que_es_reciente():
    ahora = datetime(2027, 1, 14, tzinfo=UTC)
    assert respaldo.es_reciente(ahora - timedelta(days=6, hours=23), ahora=ahora)
    assert not respaldo.es_reciente(ahora - timedelta(days=7), ahora=ahora) and not respaldo.es_reciente(None)


def test_los_respaldos_no_van_a_git():
    from pathlib import Path

    ignorados = (Path(respaldo.__file__).resolve().parents[2] / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "api/respaldos/" in ignorados and "*.dump" in ignorados


@pytest.mark.skipif(not os.environ.get("RESERVAS_TESTS_DB", "").startswith("postgres") or not shutil.which("pg_dump"),
                    reason="necesita Postgres y pg_dump")
def test_de_verdad_baja_una_copia_con_las_reservas(base, tmp_path):
    with sesion() as s:
        neg = A.negocio(s)
        A.reservar(s, A.servicio(s, neg), A.recurso(s, neg), bsas(LUNES, "9:00"))
    archivo = respaldo.respaldar(os.environ["RESERVAS_TESTS_DB"], tmp_path / "r")
    datos = subprocess.run(["pg_restore", "--data-only", "--table=res_reservas", "--file=-", str(archivo)],
                           capture_output=True, text=True, encoding="utf-8", check=True).stdout
    assert "Cliente de prueba" in datos
