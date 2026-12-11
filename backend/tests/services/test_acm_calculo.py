"""Test-first: cálculo de homogeneización del ACM.

Los casos viven en shared/acm_calculo_casos.json y se corren contra las DOS
implementaciones (Python y TypeScript): el front recalcula en vivo y el back
guarda; si alguna vez divergen, este test lo dice.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from app.services.acm_calculo import calcular, round_half_up

RAIZ = Path(__file__).resolve().parents[3]
CASOS = json.loads((RAIZ / 'shared' / 'acm_calculo_casos.json').read_text())['casos']
TS = RAIZ / 'frontend' / 'lib' / 'acmCalculo.ts'


def _resumen(r: dict[str, Any]) -> dict[str, Any]:
    """Lo que fija el fixture, redondeado como se muestra."""
    return {
        'usd_m2_hom': {c['id']: None if c['usd_m2_hom'] is None else round_half_up(c['usd_m2_hom'])
                       for c in r['comparables']},
        'usd_m2_final': None if r['usd_m2_final'] is None else round_half_up(r['usd_m2_final']),
        'valor': r['valor'], 'confianza': r['confianza'],
        'rango': None if r['rango'] is None else [r['rango']['min'], r['rango']['max']],
        'escenarios': None if r['escenarios'] is None else {
            e['clave']: e['valor'] for e in r['escenarios']},
    }


def test_mandatory_case_gives_exactly_116000() -> None:
    caso = CASOS[0]
    r = calcular(caso['entrada'])
    assert round_half_up(r['comparables'][0]['usd_m2_hom']) == 1863
    assert round_half_up(r['comparables'][1]['usd_m2_hom']) == 1243
    assert round_half_up(r['usd_m2_final']) == 1450
    assert r['valor'] == 116000


@pytest.mark.parametrize('caso', CASOS, ids=[c['nombre'] for c in CASOS])
def test_python_matches_the_shared_cases(caso: dict[str, Any]) -> None:
    assert _resumen(calcular(caso['entrada'])) == caso['esperado']


def test_market_scenario_is_highlighted_with_its_timeframes() -> None:
    esc = {e['clave']: e for e in calcular(CASOS[0]['entrada'])['escenarios']}
    assert esc['mercado']['destacado'] is True
    assert (esc['aspiracional']['plazo'], esc['mercado']['plazo'], esc['rapida']['plazo']) == (
        '4 a 6 meses', '2 a 4 meses', '1 a 2 meses')


def test_scenario_params_come_from_settings() -> None:
    entrada = {**CASOS[0]['entrada'],
               'parametros': {'aspiracional': 1.5, 'negociacion': 0.10, 'redondeo': 10000}}
    esc = {e['clave']: e['valor'] for e in calcular(entrada)['escenarios']}
    assert esc == {'aspiracional': 170000, 'mercado': 130000, 'rapida': 110000}


def test_half_up_rounding_not_bankers() -> None:
    assert round_half_up(116500, 1000) == 117000
    assert round_half_up(2.5) == 3


@pytest.mark.skipif(shutil.which('node') is None, reason='node no instalado')
def test_typescript_gives_exactly_the_same_results() -> None:
    script = (
        f"import {{ calcular }} from {json.dumps(str(TS))};"
        f"const casos = {json.dumps([c['entrada'] for c in CASOS])};"
        "process.stdout.write(JSON.stringify(casos.map((e) => calcular(e))));"
    )
    out = subprocess.run(
        ['node', '--experimental-strip-types', '--no-warnings', '--input-type=module', '-e', script],
        capture_output=True, text=True, timeout=30, check=True,
    ).stdout
    for caso, r_ts in zip(CASOS, json.loads(out), strict=True):
        r_py = calcular(caso['entrada'])
        # Mismo resultado completo, no sólo lo redondeado: mismas operaciones en el mismo orden.
        assert r_ts == json.loads(json.dumps(r_py)), caso['nombre']
