"""Reglas de los informes ACM: estado, autosave de la propiedad y listado.

Funciones puras (sin Supabase) para que el router sólo lea y escriba.
"""
from __future__ import annotations

import unicodedata
from typing import Any, Literal

from app.services.acm_listings import poligono_wkt

EstadoInforme = Literal['falta_propiedad', 'faltan_comparables', 'listo']
Orden = Literal['actualizado', 'comparables']

POR_PAGINA = 10

OPERACIONES = {'venta', 'alquiler'}
TIPOS = {'departamento', 'casa', 'ph', 'local', 'oficina', 'terreno', 'otro'}
CONSERVACION = {'sin_especificar', 'a_estrenar', 'excelente', 'muy_bueno', 'bueno', 'a_reciclar'}
MONEDAS = {'USD', 'ARS'}

_TEXTO = {'titulo', 'direccion', 'descripcion', 'url_origen', 'agente_email'}
_DECIMALES = {'m2_cubiertos', 'm2_semicubiertos', 'm2_descubiertos', 'm2_terreno'}
_ENTEROS = {'ambientes', 'dormitorios', 'banos', 'toilettes', 'cocheras', 'antiguedad'}
_BOOLEANOS = {'es_ph', 'jardin', 'piscina'}


def propiedad_completa(acm: dict[str, Any]) -> bool:
    """Lo mínimo para buscar comparables: ubicación, sup. cubierta y dormitorios."""
    return all(acm.get(k) not in (None, '') for k in ('direccion', 'lat', 'lng', 'm2_cubiertos',
                                                       'dormitorios'))


def estado_informe(acm: dict[str, Any], *, elegidos: int) -> EstadoInforme:
    if not propiedad_completa(acm):
        return 'falta_propiedad'
    return 'listo' if elegidos > 0 else 'faltan_comparables'


def _numero(campo: str, valor: Any, *, entero: bool) -> float | int | None:
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    if isinstance(valor, bool):
        raise ValueError(f'{campo}: tiene que ser un número')
    try:
        n = float(valor)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{campo}: tiene que ser un número') from exc
    if n < 0:
        raise ValueError(f'{campo}: no puede ser negativo')
    if entero:
        if n != int(n):
            raise ValueError(f'{campo}: tiene que ser un número entero')
        return int(n)
    return n


def limpiar_patch(body: dict[str, Any]) -> dict[str, Any]:
    """Campos editables del ACM, validados. Lo que no es editable se ignora.

    Vacío → NULL: el autosave manda lo que hay en el input, y un input borrado
    significa "sin dato", no cero.
    """
    patch: dict[str, Any] = {}
    for campo, valor in body.items():
        if campo in _TEXTO:
            patch[campo] = (str(valor).strip() or None) if valor is not None else None
        elif campo in _DECIMALES:
            patch[campo] = _numero(campo, valor, entero=False)
        elif campo in _ENTEROS:
            patch[campo] = _numero(campo, valor, entero=True)
        elif campo in _BOOLEANOS:
            if not isinstance(valor, bool):
                raise ValueError(f'{campo}: tiene que ser sí o no')
            patch[campo] = valor
        elif campo == 'operacion':
            if valor not in OPERACIONES:
                raise ValueError('operacion: venta o alquiler')
            patch[campo] = valor
        elif campo == 'tipo_propiedad':
            if valor not in TIPOS:
                raise ValueError('tipo_propiedad inválida')
            patch[campo] = valor
        elif campo == 'estado_conservacion':
            if valor not in CONSERVACION:
                raise ValueError('estado_conservacion inválido')
            patch[campo] = valor
        elif campo == 'moneda':
            if valor not in MONEDAS:
                raise ValueError('moneda: USD o ARS')
            patch[campo] = valor
        elif campo in ('lat', 'lng'):
            n = None if valor is None else float(valor)
            limite = 90 if campo == 'lat' else 180
            if n is not None and not -limite <= n <= limite:
                raise ValueError(f'{campo} fuera de rango')
            patch[campo] = n
        elif campo == 'radio_m':
            n = _numero(campo, valor, entero=True)
            if n is None or not 100 <= n <= 3000:
                raise ValueError('radio_m: entre 100 y 3000')
            patch[campo] = n
        elif campo == 'zona_poligono':
            if valor is None:
                patch[campo] = None
                continue
            try:
                puntos = [(float(p[0]), float(p[1])) for p in valor]
            except (TypeError, ValueError, IndexError, KeyError) as exc:
                raise ValueError('zona_poligono: lista de puntos [lat, lng]') from exc
            if not all(-90 <= la <= 90 and -180 <= ln <= 180 for la, ln in puntos):
                raise ValueError('zona_poligono: punto fuera de rango')
            patch[campo] = poligono_wkt(puntos)
        elif campo == 'vendedor':
            if valor is not None and not isinstance(valor, dict):
                raise ValueError('vendedor inválido')
            patch[campo] = valor
    return patch


def _plano(texto: Any) -> str:
    sin_tildes = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in sin_tildes if not unicodedata.combining(c)).lower()


def _coincide(acm: dict[str, Any], q: str) -> bool:
    vendedor = acm.get('vendedor') or {}
    campos = [acm.get('titulo'), acm.get('direccion'),
              vendedor.get('nombre') if isinstance(vendedor, dict) else None]
    return all(t in ' '.join(_plano(c) for c in campos) for t in _plano(q).split())


def listar(
    acms: list[dict[str, Any]],
    elegidos: dict[str, int],
    *,
    q: str = '',
    orden: Orden = 'actualizado',
    desc: bool = True,
    pagina: int = 1,
) -> dict[str, Any]:
    """Busca, ordena y pagina (10 por página). Cada item suma `elegidos` y su estado."""
    items = [
        {**a, 'elegidos': elegidos.get(a['id'], 0),
         'estado_informe': estado_informe(a, elegidos=elegidos.get(a['id'], 0))}
        for a in acms if not q.strip() or _coincide(a, q)
    ]
    if orden == 'comparables':
        items.sort(key=lambda a: (a['elegidos'], a.get('updated_at') or ''), reverse=desc)
    else:
        items.sort(key=lambda a: a.get('updated_at') or '', reverse=desc)
    pagina = max(1, pagina)
    inicio = (pagina - 1) * POR_PAGINA
    return {'items': items[inicio:inicio + POR_PAGINA], 'total': len(items),
            'pagina': pagina, 'por_pagina': POR_PAGINA}
