"""Test-first: la IA propone ajustes del ACM; el valor lo calculan las fórmulas."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from app.services import acm_ia_valuacion as ia

PROPIEDAD = {'titulo': 'Casa en City Bell', 'tipo_propiedad': 'casa', 'operacion': 'venta',
             'm2_cubiertos': 80, 'dormitorios': 2, 'banos': 1, 'antiguedad': 10,
             'descripcion': 'Casa luminosa con patio.'}
COMPS = [
    {'property_id': 'c1', 'numero': 1,
     'datos': {'precio': 185000, 'moneda': 'USD', 'm2_cubiertos': 100, 'dormitorios': 3},
     'aviso': {'publicado_at': '2025-06-01T00:00:00+00:00', 'baja_at': None, 'descripcion': 'Reciclada.'}},
    {'property_id': 'c2', 'numero': 2,
     'datos': {'precio': 155000, 'moneda': 'USD', 'm2_cubiertos': 130, 'dormitorios': 3},
     'aviso': {'publicado_at': '2026-11-01T00:00:00+00:00', 'baja_at': '2026-12-01T00:00:00+00:00',
               'descripcion': 'Para reciclar.'}},
]
RESPUESTA = {
    'metodo': 'Homogeneización por coeficientes',
    'comparables': [
        {'id': 'c1', 'descuento': 0.10, 'c_sup': 1.05, 'c_terreno': 1.02, 'c_dorm': 0.95,
         'c_antig': 1.10, 'peso': 0.5},
        {'id': 'c2', 'descuento': 0.05, 'c_sup': 1.10, 'c_terreno': 1.05, 'c_dorm': 0.95,
         'c_antig': 1.00, 'peso': 1},
    ],
    'k_semi': 0, 'k_desc': 0, 'confianza': 'baja',
    'resumen': 'Con dos comparables el valor es orientativo.',
    'preguntas': ['¿Cuántos m² tiene el terreno?'],
    'sugerencias': ['Sumalo al PDF', 'Agregá más comparables'],
}


def test_prompt_has_the_rules_the_data_and_never_asks_for_the_value() -> None:
    sistema, mensajes = ia.armar_prompt(PROPIEDAD, COMPS, historia=[], pedido='Haceme el ACM',
                                       params_actuales=None)
    texto = sistema + ''.join(m['content'] for m in mensajes)
    assert 'descuento de negociación' in sistema and 'más tiempo' in sistema
    assert 'menos peso' in sistema
    assert 'dada de baja' in sistema and 'no confirma' in sistema
    assert 'español' in sistema
    assert 'Casa luminosa con patio.' in texto and 'Reciclada.' in texto
    assert '"dias_publicado"' in texto and '"dada_de_baja": true' in texto
    assert 'valor' not in ia.ESQUEMA['properties']
    assert mensajes[-1] == {'role': 'user', 'content': mensajes[-1]['content']}
    assert 'Haceme el ACM' in mensajes[-1]['content']


def test_history_is_sent_so_the_user_can_ask_for_changes() -> None:
    historia = [{'pedido': 'Haceme el ACM', 'respuesta': RESPUESTA}]
    _, mensajes = ia.armar_prompt(PROPIEDAD, COMPS, historia=historia,
                                 pedido='Bajale el peso al 2', params_actuales={'k_semi': 0})
    assert [m['role'] for m in mensajes] == ['user', 'assistant', 'user']
    assert 'Bajale el peso al 2' in mensajes[-1]['content']
    assert '"k_semi": 0' in mensajes[-1]['content']


def test_valid_answer_is_parsed_and_out_of_range_numbers_are_clamped() -> None:
    raro = {**RESPUESTA, 'comparables': [{**RESPUESTA['comparables'][0], 'c_sup': 1.9, 'peso': -2}]}
    r = ia.validar(raro, ids_validos={'c1', 'c2'})
    assert r.comparables[0].c_sup == 1.3
    assert r.comparables[0].peso == 0
    assert r.confianza == 'baja'


def test_unknown_comparables_are_dropped() -> None:
    r = ia.validar({**RESPUESTA, 'comparables': [{'id': 'zzz', 'peso': 1}]}, ids_validos={'c1'})
    assert r.comparables == []


@pytest.mark.parametrize('malo', [
    {**RESPUESTA, 'confianza': 'altísima'},
    {**RESPUESTA, 'comparables': 'x'},
    {k: v for k, v in RESPUESTA.items() if k != 'resumen'},
])
def test_invalid_answer_raises(malo: dict[str, Any]) -> None:
    with pytest.raises(ia.RespuestaInvalida):
        ia.validar(malo, ids_validos={'c1', 'c2'})


def test_answer_to_params_keeps_previous_adjustments_for_comparables_not_mentioned() -> None:
    r = ia.validar({**RESPUESTA, 'comparables': [RESPUESTA['comparables'][0]]}, ids_validos={'c1', 'c2'})
    previos = {'k_semi': 0, 'k_desc': 0, 'descuento_general': 0.05,
               'comparables': {'c2': {'peso': 0.3}, 'c1': {'incluido': True}}}
    p = ia.a_params(r, previos)
    assert p['comparables']['c1']['c_sup'] == 1.05 and p['comparables']['c1']['incluido'] is True
    assert p['comparables']['c2'] == {'peso': 0.3}
    assert p['descuento_general'] == 0.05


class _FakeLLM:
    def __init__(self, texto: str) -> None:
        self.texto = texto
        self.kwargs: dict[str, Any] = {}

        async def create(**kw: Any) -> Any:
            self.kwargs = kw
            return SimpleNamespace(
                content=[SimpleNamespace(type='thinking', thinking='I should reason in English'),
                         SimpleNamespace(type='text', text=self.texto)],
                usage=None, stop_reason='end_turn')

        self.messages = SimpleNamespace(create=create)


async def test_llm_call_uses_structured_output_and_ignores_raw_reasoning() -> None:
    llm = _FakeLLM(json.dumps(RESPUESTA))
    r = await ia.pedir_ajustes(None, PROPIEDAD, COMPS, historia=[], pedido='Haceme el ACM',
                              params_actuales=None, llm=llm)
    assert r.resumen == RESPUESTA['resumen']
    assert llm.kwargs['output_config']['format']['type'] == 'json_schema'
    assert 'English' not in r.model_dump_json()


async def test_llm_garbage_raises_invalid_answer() -> None:
    with pytest.raises(ia.RespuestaInvalida):
        await ia.pedir_ajustes(None, PROPIEDAD, COMPS, historia=[], pedido='x',
                               params_actuales=None, llm=_FakeLLM('no es json'))
