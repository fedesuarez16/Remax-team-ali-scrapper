"""Verificador de ALTERNATIVAS: ¿la propiedad de cada link sigue publicada?

Lo consume el CRM (solapa "Alternativas"). Sólo consulta: no borra ni escribe.

Mismo criterio ternario que `cleaner`: sólo una prueba explícita da una propiedad
por `caida`; un bloqueo o un error del portal es `sin_verificar`.

- RE/MAX: todos los links en UNA corrida del browser de Apify (el camino directo
  da 403 siempre). La página trae embebida la respuesta de su API: el aviso con
  `listingStatus`, o el mensaje "No se encuentra propiedad con...".
- Fichas de PropSearch (`/p/{id}`): la página responde 200 aunque no exista, así
  que se mira la base y además el aviso de origen.
- Otros portales: `cleaner.check_url`.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from app.services.apify import _remax_browser_jobs, _remax_via_apify
from app.services.cleaner import (
    MAX_LINKS,
    Checker,
    CheckResult,
    _verify_all,
    check_url,
)

logger = logging.getLogger(__name__)

Estado = Literal['publicada', 'caida', 'sin_verificar']

_ESTADO: dict[str, Estado] = {
    'alive': 'publicada', 'dead': 'caida', 'unknown': 'sin_verificar',
}
_FICHA_HOST = 'remax-team-ali-scrapper.vercel.app'
_FICHA_PATH_RE = re.compile(
    r'^/p/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/?$', re.I,
)
_REMAX_PATH_RE = re.compile(r'^/(?:\d+-\d+|listings/[^/]+)/?$')
_NO_EXISTE = 'no se encuentra'
_EXTRAS = ('Patio', 'Parque', 'Jardín', 'Pileta', 'Piscina', 'Balcón', 'Terraza')


@dataclass(frozen=True)
class _Veredicto:
    estado: Estado
    motivo: str
    datos: dict[str, Any] | None = None


def _remax_path(url: str) -> str | None:
    """Path del aviso si el link es de RE/MAX. Los subdominios de agente
    (aliandres.remax.com.ar) muestran los mismos avisos que www."""
    partes = urlsplit(url)
    host = (partes.hostname or '').lower()
    if host != 'remax.com.ar' and not host.endswith('.remax.com.ar'):
        return None
    return partes.path.rstrip('/') if _REMAX_PATH_RE.match(partes.path) else None


def _ficha_id(url: str) -> str | None:
    partes = urlsplit(url)
    if (partes.hostname or '').lower() != _FICHA_HOST:
        return None
    m = _FICHA_PATH_RE.match(partes.path)
    return m.group(1).lower() if m else None


def _valor(campo: Any) -> Any:
    return campo.get('value') if isinstance(campo, dict) else None


def _datos_remax(item: dict[str, Any]) -> dict[str, Any]:
    nombres = {str(_valor(f) or '') for f in item.get('features') or []}
    return {
        'direccion': item.get('displayAddress') or None,
        'tipo': _valor(item.get('type')),
        'dormitorios': item.get('bedrooms') or None,
        'm2_total': item.get('dimensionTotalBuilt') or None,
        'm2_cubiertos': item.get('dimensionCovered') or None,
        'm2_terreno': item.get('dimensionLand') or None,
        'cocheras': item.get('parkingSpaces') or None,
        'extras': [e for e in _EXTRAS if e in nombres],
        'precio': (item.get('price') or None) if item.get('priceExposure', True) else None,
        'moneda': _valor(item.get('currency')),
    }


def _datos_ficha(fila: dict[str, Any]) -> dict[str, Any]:
    campos = ('direccion', 'dormitorios', 'm2_total', 'm2_cubiertos', 'cocheras',
              'precio', 'moneda')
    return {
        **{c: fila.get(c) or None for c in campos},
        'tipo': fila.get('tipo_propiedad'),
        'm2_terreno': None,
        'extras': [],
    }


def _veredicto_remax(pagina: dict[str, Any] | None) -> _Veredicto:
    if not pagina:
        return _Veredicto('sin_verificar', 'RE/MAX no respondió')
    if pagina.get('status') != 200:
        return _Veredicto('sin_verificar', f'RE/MAX respondió HTTP {pagina.get("status")}')

    consultas = pagina.get('consultas') or []
    item = next((c['item'] for c in consultas if c.get('item')), None)
    if item:
        estado = _valor(item.get('listingStatus'))
        if estado == 'active':
            return _Veredicto('publicada', 'publicada en RE/MAX', _datos_remax(item))
        return _Veredicto(
            'sin_verificar', f'RE/MAX la muestra con estado "{estado}"', _datos_remax(item),
        )
    if any(_NO_EXISTE in str(c.get('mensaje') or '').lower() for c in consultas):
        return _Veredicto('caida', 'RE/MAX ya no la tiene publicada')
    return _Veredicto('sin_verificar', 'RE/MAX no devolvió los datos del aviso')


async def _consultar_remax(paths: list[str]) -> dict[str, _Veredicto]:
    if not paths:
        return {}
    if not _remax_via_apify():
        motivo = 'la consulta a RE/MAX está apagada'
        return {p: _Veredicto('sin_verificar', motivo) for p in paths}
    try:
        registros = await _remax_browser_jobs(
            'alternativas', [{'kind': 'page', 'path': p} for p in paths],
        )
    except Exception as exc:
        logger.warning('alternativas: falló la consulta a RE/MAX: %s', exc)
        return {p: _Veredicto('sin_verificar', 'no se pudo consultar RE/MAX') for p in paths}
    paginas = {r.get('path'): r for r in registros if r.get('kind') == 'page'}
    return {p: _veredicto_remax(paginas.get(p)) for p in paths}


async def _buscar_fichas(sb: Any, ids: list[str]) -> dict[str, dict[str, Any]] | None:
    """Filas por id, o None si no se pudo consultar (que no es "no existen")."""
    if not ids:
        return {}
    if sb is None:
        return None
    try:
        res = await sb.table('properties').select('*').in_('id', ids).execute()
    except Exception as exc:
        logger.warning('alternativas: no se pudieron leer las fichas: %s', exc)
        return None
    return {str(f['id']).lower(): f for f in res.data or []}


async def verificar_alternativas(
    sb: Any, urls: list[str], *, checker: Checker | None = None,
) -> list[dict[str, Any]]:
    """Un resultado por link, en el mismo orden: `url` (intacta), `estado`,
    `motivo` y `datos` de la propiedad cuando se conocen."""
    links = list(dict.fromkeys(u.strip() for u in urls if u and u.strip()))
    if not links:
        raise ValueError('Pegá al menos un link')
    if len(links) > MAX_LINKS:
        raise ValueError(f'Máximo {MAX_LINKS} links por vez')

    fichas = {u: i for u in links if (i := _ficha_id(u))}
    filas = await _buscar_fichas(sb, list(dict.fromkeys(fichas.values())))

    # Qué aviso hay que mirar para cada link: el propio, o el de origen de la ficha.
    veredictos: dict[str, _Veredicto] = {}
    a_mirar: dict[str, str] = {}
    for url in links:
        ficha = fichas.get(url)
        if ficha is None:
            a_mirar[url] = url
            continue
        if filas is None:
            veredictos[url] = _Veredicto('sin_verificar', 'no se pudo leer la ficha')
            continue
        fila = filas.get(ficha)
        if fila is None:
            veredictos[url] = _Veredicto('caida', 'la ficha ya no existe')
        elif fila.get('baja_at'):
            veredictos[url] = _Veredicto('caida', 'la ficha está dada de baja')
        elif not fila.get('url_origen'):
            veredictos[url] = _Veredicto(
                'sin_verificar', 'la ficha existe, pero no tiene aviso de origen',
                _datos_ficha(fila),
            )
        else:
            a_mirar[url] = str(fila['url_origen']).strip()

    paths = {u: p for u, destino in a_mirar.items() if (p := _remax_path(destino))}
    remax = await _consultar_remax(list(dict.fromkeys(paths.values())))
    directos = [destino for u, destino in a_mirar.items() if u not in paths]
    otros: dict[str, CheckResult] = (
        await _verify_all(directos, check=checker or check_url, concurrency=10)
        if directos else {}
    )

    for url, destino in a_mirar.items():
        if url in paths:
            v = remax[paths[url]]
        else:
            r = otros[destino]
            v = _Veredicto(_ESTADO[r.verdict], r.reason)
        if v.datos is None and v.estado != 'caida' and url in fichas and filas:
            v = _Veredicto(v.estado, v.motivo, _datos_ficha(filas[fichas[url]]))
        veredictos[url] = v

    return [
        {'url': u, 'estado': veredictos[u].estado, 'motivo': veredictos[u].motivo,
         'datos': veredictos[u].datos}
        for u in links
    ]
