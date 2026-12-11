"""Score de coincidencia (0–100) entre la propiedad a tasar y un comparable.

Promedio ponderado de similitudes parciales en [0, 1]. Cuando falta un dato
en cualquiera de los dos lados, ese factor vale 0.5: ni premia ni castiga.
"""
from __future__ import annotations

from typing import Any

PESOS: dict[str, int] = {
    'superficie': 25, 'terreno': 15, 'ambientes': 15, 'antiguedad': 15,
    'estado': 10, 'distancia': 10, 'tipologia': 10,
}
NOMBRES = {
    'superficie': 'la superficie cubierta', 'terreno': 'el terreno',
    'ambientes': 'dormitorios y baños', 'antiguedad': 'la antigüedad',
    'estado': 'el estado', 'distancia': 'la distancia', 'tipologia': 'la tipología',
}
# Orden de mejor a peor; la similitud cae 1/4 por cada escalón de diferencia.
ESTADOS = ['a_estrenar', 'excelente', 'muy_bueno', 'bueno', 'a_reciclar']
# Tipologías que compiten entre sí aunque no sean la misma.
PARECIDAS = {frozenset({'casa', 'ph'}), frozenset({'departamento', 'ph'}),
             frozenset({'local', 'oficina'})}
SIN_DATO = 0.5


def etiqueta(score: int) -> str:
    if score >= 70:
        return 'Muy comparable'
    if score >= 50:
        return 'Usable con reservas'
    return 'Poco comparable'


def _num(v: Any) -> float | None:
    try:
        return None if v in (None, '') else float(v)
    except (TypeError, ValueError):
        return None


def _relativa(comp: float | None, suj: float | None) -> float:
    if comp is None or suj is None or suj <= 0:
        return SIN_DATO
    return 1 - min(1.0, abs(comp - suj) / suj / 0.5)


def _m2(v: float | None) -> str:
    return '—' if v is None else f'{v:,.0f} m²'.replace(',', '.')


def _dormitorios(p: dict[str, Any]) -> float | None:
    """Dormitorios; si no vienen, ambientes − 1 (la convención de los portales)."""
    dorm = _num(p.get('dormitorios'))
    if dorm is not None:
        return dorm
    amb = _num(p.get('ambientes'))
    return amb - 1 if amb is not None and amb >= 2 else None


def _dorm_banos(dorm: float | None, banos: float | None) -> str:
    if dorm is None:
        return '—'
    if banos is None:
        return f'{dorm:.0f} dorm.'
    return f'{dorm:.0f} dorm. y {banos:.0f} {"baño" if round(banos) == 1 else "baños"}'


def _total_sujeto(s: dict[str, Any]) -> float | None:
    if _num(s.get('m2_terreno')) is not None:
        return _num(s.get('m2_terreno'))
    cub = _num(s.get('m2_cubiertos'))
    if cub is None:
        return None
    return cub + (_num(s.get('m2_semicubiertos')) or 0) + (_num(s.get('m2_descubiertos')) or 0)


def _total_comp(c: dict[str, Any]) -> float | None:
    return _num(c.get('m2_terreno')) or _num(c.get('m2_total'))


def _comodidades_sujeto(s: dict[str, Any]) -> set[str]:
    out = {k for k in ('jardin', 'piscina') if s.get(k)}
    if (_num(s.get('cocheras')) or 0) > 0:
        out.add('cochera')
    return out


def _comodidades_comp(c: dict[str, Any]) -> set[str]:
    texto = ' '.join(str(a).lower() for a in c.get('amenities') or [])
    out = set()
    if 'jard' in texto:
        out.add('jardin')
    if 'pileta' in texto or 'piscina' in texto:
        out.add('piscina')
    if (_num(c.get('cocheras')) or 0) > 0 or 'cochera' in texto or 'garage' in texto:
        out.add('cochera')
    return out


def puntuar(sujeto: dict[str, Any], comp: dict[str, Any], *, radio_m: float) -> dict[str, Any]:
    """Score, etiqueta, factores (similitud + valores) y el motivo para la tarjeta."""
    f: dict[str, dict[str, Any]] = {}

    s_cub, c_cub = _num(sujeto.get('m2_cubiertos')), _num(comp.get('m2_cubiertos'))
    f['superficie'] = {'similitud': _relativa(c_cub, s_cub), 'comp': _m2(c_cub), 'sujeto': _m2(s_cub)}

    s_tot, c_tot = _total_sujeto(sujeto), _total_comp(comp)
    f['terreno'] = {'similitud': _relativa(c_tot, s_tot), 'comp': _m2(c_tot), 'sujeto': _m2(s_tot)}

    s_dorm, s_ban = _dormitorios(sujeto), _num(sujeto.get('banos'))
    c_dorm, c_ban = _dormitorios(comp), _num(comp.get('banos'))
    if s_dorm is None or c_dorm is None:
        amb = SIN_DATO
    else:
        delta = abs(c_dorm - s_dorm) + (
            abs(c_ban - s_ban) if s_ban is not None and c_ban is not None else 0)
        amb = 1 - min(1.0, delta / 3)
    f['ambientes'] = {
        'similitud': amb, 'comp': _dorm_banos(c_dorm, c_ban), 'sujeto': _dorm_banos(s_dorm, s_ban),
    }

    s_ant, c_ant = _num(sujeto.get('antiguedad')), _num(comp.get('antiguedad'))
    f['antiguedad'] = {
        'similitud': SIN_DATO if None in (s_ant, c_ant) else 1 - min(1.0, abs(c_ant - s_ant) / 30),  # type: ignore[operator]
        'comp': '—' if c_ant is None else f'{c_ant:.0f} años',
        'sujeto': '—' if s_ant is None else f'{s_ant:.0f} años',
    }

    s_est, c_est = sujeto.get('estado_conservacion'), comp.get('estado_conservacion')
    if s_est in ESTADOS and c_est in ESTADOS:
        est = 1 - abs(ESTADOS.index(s_est) - ESTADOS.index(c_est)) / (len(ESTADOS) - 1)
    else:
        est = SIN_DATO
    f['estado'] = {'similitud': est, 'comp': str(c_est or '—'), 'sujeto': str(s_est or '—')}

    dist = _num(comp.get('distancia_m'))
    f['distancia'] = {
        'similitud': SIN_DATO if dist is None or radio_m <= 0 else max(0.0, 1 - dist / radio_m),
        'comp': '—' if dist is None else f'{dist:.0f} m', 'sujeto': f'{radio_m:.0f} m de radio',
    }

    s_tipo, c_tipo = sujeto.get('tipo_propiedad'), comp.get('tipo_propiedad')
    tipo = 1.0 if s_tipo == c_tipo else 0.5 if frozenset({s_tipo, c_tipo}) in PARECIDAS else 0.0
    s_com, c_com = _comodidades_sujeto(sujeto), _comodidades_comp(comp)
    union = s_com | c_com
    com = 1.0 if not union else len(s_com & c_com) / len(union)
    f['tipologia'] = {
        'similitud': 0.6 * tipo + 0.4 * com,
        'comp': str(c_tipo or '—'), 'sujeto': str(s_tipo or '—'),
    }

    total = sum(PESOS.values())
    score = round(100 * sum(PESOS[k] * v['similitud'] for k, v in f.items()) / total)
    perdidas = {k: PESOS[k] * (1 - v['similitud']) for k, v in f.items()}
    # Un factor sin dato (0.5 en los dos lados) no es "lo que más pesa": no dice nada.
    con_dato = {k: p for k, p in perdidas.items()
                if not (f[k]['similitud'] == SIN_DATO and '—' in (f[k]['comp'], f[k]['sujeto']))}
    candidatos = con_dato or perdidas
    peor = max(candidatos, key=lambda k: candidatos[k])
    et = etiqueta(score)
    if candidatos[peor] < 1:
        motivo = f'{et}. Muy parecida en todo.'
    else:
        motivo = (f"{et}. Lo que más pesa: {NOMBRES[peor]} "
                  f"({f[peor]['comp']} contra {f[peor]['sujeto']}).")
    return {'score': score, 'etiqueta': et, 'factores': f, 'peor': peor, 'motivo': motivo}
