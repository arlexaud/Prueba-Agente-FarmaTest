"""El motor de vigencia coincide con el oráculo independiente de evals/calculos.py en TODOS los días de 2026-2027."""
from datetime import date, timedelta

import calculos as C
from agente.conocimiento.vigencia import temas, vigentes


def test_mismos_temas_que_el_oraculo(corpus):
    assert set(temas(corpus.reglas)) == {t for t, *_ in C._REGLAS}


def test_motor_igual_al_oraculo_cada_dia(corpus):
    dias = [date(2026, 1, 1) + timedelta(days=i) for i in range(0, 760)]
    n = 0
    for tema in temas(corpus.reglas):
        for d in dias:
            esperado = C.circular_vigente(tema, d.isoformat())
            r = vigentes(corpus.reglas, tema, d)
            obtenido = r.circulares[0] if r.estado == "vigente" else "sin_circular_vigente"
            assert r.estado != "conflicto", (tema, d)
            assert obtenido == esperado, (tema, d.isoformat(), obtenido, esperado)
            n += 1
    assert n == len(temas(corpus.reglas)) * 760


def test_lo_reemplazado_no_revive(corpus):
    # CI-2024-015 canales reemplazada por CI-2025-003; tras vencer ésta (2027-08-04) no hay circular vigente
    r = vigentes(corpus.reglas, "canales_soporte", "2027-09-01")
    assert r.estado == "sin_vigente"
    motivos = {d.regla.circular: d.motivo for d in r.descartadas}
    assert motivos["CI-2024-015"].startswith("reemplazada por CI-2025-003")
    assert motivos["CI-2025-003"] == "venció el 2027-08-04"


def test_horario_cambia_el_7_de_diciembre(corpus):
    assert vigentes(corpus.reglas, "horario_mesa_ayuda", "2026-12-06").circulares == ["CI-2025-003"]
    assert vigentes(corpus.reglas, "horario_mesa_ayuda", "2026-12-07").circulares == ["CI-2025-012"]
