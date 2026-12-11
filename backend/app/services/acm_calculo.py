"""Cálculo de homogeneización del ACM (función pura).

    m2_pond(x)     = cub + semi·k_semi + desc·k_desc
    precio_neto_i  = precio_i · (1 − descuento_i)        # el propio o el general
    usd_m2_i       = precio_neto_i / m2_pond(comp_i)
    usd_m2_hom_i   = usd_m2_i · c_sup_i · c_terreno_i · c_dorm_i · c_antig_i   # vacío = 1
    usd_m2_final   = Σ(usd_m2_hom_i · peso_i) / Σ peso_i   # sólo los incluidos
    valor          = redondeo a miles de usd_m2_final · m2_pond(propiedad)

HAY UNA COPIA EXACTA EN frontend/lib/acmCalculo.ts (el front recalcula en vivo).
Las dos hacen las mismas operaciones en el mismo orden y tests/services/
test_acm_calculo.py las compara contra shared/acm_calculo_casos.json. Si tocás
una, tocá la otra. Por eso acá no se usa `sum()`: desde Python 3.12 suma floats
con compensación y JavaScript no, y el resultado dejaría de ser idéntico.
"""
from __future__ import annotations

import math
from typing import Any

PARAMETROS: dict[str, Any] = {
    'aspiracional': 1.25,      # valor × 1,25
    'negociacion': 0.07,       # mercado = valor / (1 − 0,07)
    'redondeo': 5000,          # escenarios a múltiplos de USD 5.000
    # Rango alrededor del valor: más ancho cuanto menor la confianza.
    'rangos': {'baja': [-0.14, 0.20], 'media': [-0.10, 0.12], 'alta': [-0.06, 0.08]},
}
COEFICIENTES = ('c_sup', 'c_terreno', 'c_dorm', 'c_antig')


def round_half_up(x: float, paso: int = 1) -> int:
    """Redondeo "de escuela" (0,5 sube), igual que Math.round en JS. `round()` es bancario."""
    return int(math.floor(x / paso + 0.5)) * paso


def _num(v: Any) -> float | None:
    if v is None or v == '' or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def m2_pond(x: dict[str, Any], k_semi: float, k_desc: float) -> float | None:
    cub = _num(x.get('m2_cubiertos'))
    if cub is None:
        return None
    return cub + (_num(x.get('m2_semicubiertos')) or 0) * k_semi \
        + (_num(x.get('m2_descubiertos')) or 0) * k_desc


def _confianza(n: int, dispersion: float) -> str:
    if n < 3 or dispersion > 0.25:
        return 'baja'
    if n >= 5 and dispersion < 0.15:
        return 'alta'
    return 'media'


def calcular(entrada: dict[str, Any]) -> dict[str, Any]:
    k_semi = _num(entrada.get('k_semi')) or 0
    k_desc = _num(entrada.get('k_desc')) or 0
    general = _num(entrada.get('descuento_general')) or 0
    params = {**PARAMETROS, **(entrada.get('parametros') or {})}

    filas = []
    suma = 0.0
    pesos = 0.0
    incluidos: list[float] = []
    for c in entrada.get('comparables') or []:
        precio = _num(c.get('precio'))
        desc_propio = _num(c.get('descuento'))
        descuento = desc_propio if desc_propio is not None else general
        pond = m2_pond(c, k_semi, k_desc)
        neto = None if precio is None else precio * (1 - descuento)
        usd_m2 = None if neto is None or not pond else neto / pond
        hom = usd_m2
        if hom is not None:
            for k in COEFICIENTES:
                coef = _num(c.get(k))
                hom = hom * (1 if coef is None else coef)
        peso_c = _num(c.get('peso'))
        peso = 1.0 if peso_c is None else peso_c
        entra = c.get('incluido', True) is not False and hom is not None and peso > 0
        if entra and hom is not None:
            suma = suma + hom * peso
            pesos = pesos + peso
            incluidos.append(hom)
        filas.append({
            'id': c.get('id'), 'm2_pond': pond, 'descuento': descuento, 'precio_neto': neto,
            'usd_m2': usd_m2, 'usd_m2_hom': hom, 'peso': peso, 'incluido': entra,
        })

    pond_prop = m2_pond(entrada.get('propiedad') or {}, k_semi, k_desc)
    if not incluidos or pesos <= 0 or not pond_prop:
        return {'comparables': filas, 'incluidos': len(incluidos), 'usd_m2_final': None,
                'valor': None, 'dispersion': None, 'confianza': None, 'rango': None,
                'escenarios': None}

    final = suma / pesos
    valor = round_half_up(final * pond_prop, 1000)

    n = len(incluidos)
    total = 0.0
    for x in incluidos:
        total = total + x
    media = total / n
    var = 0.0
    for x in incluidos:
        var = var + (x - media) * (x - media)
    dispersion = math.sqrt(var / n) / media if media else 0.0
    confianza = _confianza(n, dispersion)

    lo, hi = params['rangos'][confianza]
    redondeo = int(params['redondeo'])
    escenarios = [
        {'clave': 'aspiracional', 'nombre': 'Aspiracional', 'plazo': '4 a 6 meses',
         'destacado': False,
         'valor': round_half_up(valor * params['aspiracional'], redondeo)},
        {'clave': 'mercado', 'nombre': 'Mercado', 'plazo': '2 a 4 meses', 'destacado': True,
         'valor': round_half_up(valor / (1 - params['negociacion']), redondeo)},
        {'clave': 'rapida', 'nombre': 'Venta rápida', 'plazo': '1 a 2 meses', 'destacado': False,
         'valor': int(math.floor(valor / redondeo)) * redondeo},
    ]
    return {
        'comparables': filas, 'incluidos': n, 'usd_m2_final': final, 'valor': valor,
        'dispersion': dispersion, 'confianza': confianza,
        'rango': {'min': round_half_up(valor * (1 + lo), 1000),
                  'max': round_half_up(valor * (1 + hi), 1000)},
        'escenarios': escenarios,
    }
