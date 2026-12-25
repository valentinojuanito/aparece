"""Ronda de romper y arreglar del 25/12/2026, lo que escribe o sube la gente: teléfonos, el CSV de turnos ya
dados y el horario que ya pasó, ya arreglado (docs/reservas/decisiones.md, «Ronda del 25/12»)."""

import json
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

from app.reservas.clientes import normalizar_telefono
from app.reservas.disponibilidad import DatoInvalido, armar_horario_id

from .ayudas import AHORA
from .test_reprogramar import n  # noqa: F401

WEB = Path(__file__).resolve().parents[3] / "web"


@pytest.mark.parametrize("escrito, queda", [
    ("+54 9 221 15 555-1234", "+5492215551234"),
    ("+549 0221 5551234", "+5492215551234"),
    ("+54 9 0221 15 555-1234", "+5492215551234"),
    ("549 221 15 5551234", "+5492215551234"),
    ("+54 9 11 15 5123-4567", "+5491151234567"),
    ("+54 9 011 5123-4567", "+5491151234567"),
    ("9 11 15 5123-4567", "+5491151234567"),
    ("+54 9 2254 15 41-2345", "+5492254412345"),
])
def test_un_celular_con_54_9_y_ademas_15_o_0_es_el_mismo_numero(escrito, queda):
    """Mucha gente suma el 15 o el 0 de siempre al +54 9 que le puso el teléfono. Sin el 9 ya se aceptaba."""
    assert normalizar_telefono(escrito) == queda


def test_un_numero_de_otro_pais_con_un_9_adelante_no_pasa_a_ser_argentino():
    """El 00 es la salida internacional: sacarle el 9 no puede convertir un número de afuera en uno de acá."""
    with pytest.raises(DatoInvalido):
        normalizar_telefono("+54 9 00 1 351 512 3456")


def _leer_csv(texto: str) -> dict:
    if not shutil.which("node"):
        pytest.skip("sin node")
    codigo = ('import { leerCsvDeTurnos } from "./app/reservar/_lib/csv-turnos.ts";'
              f'console.log(JSON.stringify(leerCsvDeTurnos({json.dumps(texto)}, [{{id: "paz", nombre: "Dra. Paz"}}])));')
    r = subprocess.run(["node", "--experimental-strip-types", "--input-type=module", "-e", codigo], cwd=WEB,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.parametrize("encabezado, fila", [
    ("Fecha y hora;Hora fin;Duración", "05/01/2027 09:30;10:00;30"),
    ("Fecha;Hora de fin;Hora de comienzo;Duración", "05/01/2027;10:00;09:30;30"),
])
def test_la_hora_de_fin_no_se_carga_como_la_hora_del_turno(encabezado, fila):
    leido = _leer_csv(f"{encabezado}\n{fila}\n")
    # O se lee bien (9:30), o se dice que falta la hora. Nunca a las 10:00: el horario de verdad quedaría libre.
    assert [t["hora"] for t in leido["turnos"]] in ([], ["09:30"]), leido


def test_la_fecha_de_nacimiento_no_se_toma_como_la_fecha_del_turno():
    leido = _leer_csv("Fecha de nacimiento;Fecha turno;Hora;Duración\n01/02/1980;05/01/2027;09:30;30\n")
    assert [t["dia"] for t in leido["turnos"]] in ([], ["2027-01-05"]), leido


@pytest.mark.parametrize("encabezado, fila", [
    ("Fecha de creación;Fecha turno;Hora;Duración", "20/12/2026;05/01/2027;09:30;30"),
    ("Fecha de registro;Fecha turno;Hora;Duración", "20/12/2026;05/01/2027;09:30;30"),
    ("Fecha de emisión;Fecha turno;Hora;Duración", "20/12/2026;05/01/2027;09:30;30"),
    ("Fecha nac.;Fecha turno;Hora;Duración", "20/12/1980;05/01/2027;09:30;30"),
    ("Fecha de alta del paciente;Día;Hora;Duración", "20/12/2020;05/01/2027;09:30;30"),
    ("Fecha;Hora de cierre;Hora turno;Duración", "05/01/2027;10:00;09:30;30"),
    ("Fecha;Hora de finalización;Hora turno;Duración", "05/01/2027;10:00;09:30;30"),
    ("Fecha;Hora de término;Hora turno;Duración", "05/01/2027;10:00;09:30;30"),
    ("Fecha;Hora de egreso;Hora turno;Duración", "05/01/2027;10:00;09:30;30"),
    ("Fecha;Hora de creación;Hora turno;Duración", "05/01/2027;18:00;09:30;30"),
    ("Fecha;Hora de aviso;Hora turno;Duración", "05/01/2027;18:00;09:30;30"),
    ("Fecha inicio;Hora inicio;Fecha fin;Hora fin;Duración", "05/01/2027;09:30;05/01/2027;10:00;30"),
    ("Fecha;Horario desde;Horario hasta;Duración", "05/01/2027;09:30;10:00;30"),
])
def test_otras_columnas_de_la_planilla_no_se_toman_como_el_dia_o_la_hora_del_turno(encabezado, fila):
    """Cuándo se creó, se registró o se avisó el turno, cuándo termina o cuándo nació la persona: nada de eso es el
    día ni la hora del turno. O se lee el turno de verdad, o no se carga nada."""
    leido = _leer_csv(f"{encabezado}\n{fila}\n")
    assert [(t["dia"], t["hora"]) for t in leido["turnos"]] in ([], [("2027-01-05", "09:30")]), leido
    assert "1980" not in json.dumps(leido) and "2020" not in json.dumps(leido)


@pytest.mark.parametrize("cuando, dice", [
    (AHORA - timedelta(days=2), "Ese horario ya pasó"),
    (AHORA + timedelta(minutes=30), "Ese horario ya quedó muy cerca"),
])
def test_reservar_un_horario_que_ya_paso_responde_409_como_uno_ocupado(n, cuando, dice):  # noqa: F811
    """Lo que escribió la persona está bien: lo que ya no sirve es el horario. Con 409 (y no 422) la página de reservar
    muestra «Elegir otro horario», igual que cuando otra persona lo tomó."""
    r = n["cliente"].post("/api/reservas/reservas", json={
        "horario_id": armar_horario_id(n["sin_sena"], n["uno"], cuando), "nombre": "Ana Pérez",
        "telefono": "221 555-1234"})
    assert r.json()["detail"].startswith(dice)
    assert r.status_code == 409
