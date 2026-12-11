"""Comparables de un ACM: búsqueda puntuada y la marca de elegido / descartado.

La búsqueda sale del `ListingsProvider` (radio de la propiedad a tasar); a cada
aviso se le suma el score de coincidencia y lo que el agente ya decidió sobre
él en `acm_comparables`. Un aviso elegido sigue apareciendo aunque el radio se
achique: el agente lo eligió, no lo puede perder por mover un slider.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

from app.services import acm_ia
from app.services.acm import haversine_km
from app.services.acm_filtros import Filtros, aplicar, ordenar
from app.services.acm_listings import BusquedaComparables, ListingsProvider
from app.services.acm_score import NOMBRES, PESOS, puntuar

LIMITE = 200
TOP_IA = 30


def _distancia_m(acm: dict[str, Any], prop: dict[str, Any]) -> float | None:
    if None in (acm.get('lat'), acm.get('lng'), prop.get('lat'), prop.get('lng')):
        return None
    km = haversine_km((acm['lat'], acm['lng']), (prop['lat'], prop['lng']))
    return round(km * 1000)


async def _decisiones(sb: Any, acm_id: str) -> dict[str, dict[str, Any]]:
    res = await sb.table('acm_comparables').select('*').eq('acm_id', acm_id).execute()
    return {r['property_id']: r for r in res.data or []}


def _puntuado(acm: dict[str, Any], aviso: dict[str, Any], radio: int) -> dict[str, Any]:
    p = puntuar(acm, aviso, radio_m=radio)
    return {
        **aviso,
        'score': p['score'], 'etiqueta': p['etiqueta'], 'motivo': p['motivo'],
        'factores': [
            {'clave': k, 'nombre': NOMBRES[k], 'peso': PESOS[k],
             'similitud': round(v['similitud'], 2), 'comp': v['comp'], 'sujeto': v['sujeto']}
            for k, v in p['factores'].items()
        ],
    }


async def buscar(
    sb: Any, provider: ListingsProvider, acm: dict[str, Any], *,
    filtros: Filtros | None = None, orden: str = 'coincidencia', ia: bool = False,
) -> dict[str, Any]:
    """Busca en el radio (o en la zona dibujada), puntúa, filtra y ordena.

    `acm['zona_poligono']` llega como vértices [lat, lng]: si hay zona, manda
    sobre el radio. `ia` reordena el top 30 con un LLM sólo en el orden por
    coincidencia; si el LLM falla, queda el orden por score.
    """
    if acm.get('lat') is None or acm.get('lng') is None:
        raise ValueError('Cargá la ubicación de la propiedad para buscar comparables.')
    radio = int(acm.get('radio_m') or 500)
    zona = acm.get('zona_poligono') or None
    resultado = await provider.buscar(BusquedaComparables(
        lat=acm['lat'], lng=acm['lng'], radio_m=radio,
        poligono=[(p[0], p[1]) for p in zona] if zona else None,
        tipo_operacion=acm.get('operacion') or 'venta', limite=LIMITE,
    ))
    decisiones = await _decisiones(sb, acm['id'])
    avisos = {r['id']: r for r in resultado.comparables}

    # Elegidas que la búsqueda ya no trae (radio más chico, aviso fuera de la zona).
    faltan = [pid for pid, d in decisiones.items() if d.get('elegida') and pid not in avisos]
    if faltan:
        res = await sb.table('properties').select('*').in_('id', faltan).execute()
        for prop in res.data or []:
            avisos[prop['id']] = {**prop, 'distancia_m': _distancia_m(acm, prop)}

    comparables = []
    for pid, aviso in avisos.items():
        d = decisiones.get(pid, {})
        if d.get('descartada') and not d.get('elegida'):
            continue
        comparables.append({**_puntuado(acm, aviso, radio), 'elegida': bool(d.get('elegida'))})

    comparables = ordenar(
        aplicar(comparables, acm, filtros or Filtros(), ahora=datetime.now(timezone.utc)), orden)
    ordenada_ia = False
    if ia and orden == 'coincidencia' and len(comparables) > 1:
        top = comparables[:TOP_IA]
        ids = await acm_ia.reordenar(sb, acm, top)
        if ids:
            por_id = {c['id']: c for c in top}
            nuevo = [por_id.pop(i) for i in ids if i in por_id]
            comparables = nuevo + list(por_id.values()) + comparables[TOP_IA:]
            ordenada_ia = True
    for i, c in enumerate(comparables, start=1):
        c['numero'] = i
    return {
        'comparables': comparables, 'total': len(comparables),
        'hay_mas': resultado.hay_mas, 'radio_m': radio, 'zona': bool(zona),
        'ordenada_ia': ordenada_ia,
    }


async def contar_elegidos(sb: Any, acm_id: str) -> int:
    res = await sb.table('acm_comparables').select('id').eq('acm_id', acm_id).eq(
        'elegida', True).execute()
    return len(res.data or [])


async def marcar(
    sb: Any, acm: dict[str, Any], property_id: str, *,
    elegida: bool | None = None, descartada: bool | None = None,
) -> int:
    """Elige / descarta un aviso. Al elegir guarda el precio de ese momento."""
    res = await sb.table('properties').select('*').eq('id', property_id).limit(1).execute()
    if not res.data:
        raise LookupError('No encontramos ese aviso.')
    prop = res.data[0]
    previa = (await _decisiones(sb, acm['id'])).get(property_id)

    cambios: dict[str, Any] = {}
    if elegida is not None:
        cambios['elegida'] = elegida
        if elegida:
            cambios['descartada'] = False
            p = puntuar(acm, {**prop, 'distancia_m': _distancia_m(acm, prop)},
                        radio_m=int(acm.get('radio_m') or 500))
            cambios.update({
                'precio_al_elegir': prop.get('precio'),
                'moneda_al_elegir': prop.get('moneda'),
                'elegida_at': datetime.now(timezone.utc).isoformat(),
                'match_score': p['score'], 'match_motivo': p['motivo'],
            })
    if descartada is not None:
        cambios['descartada'] = descartada
        if descartada:
            cambios['elegida'] = False

    if previa:
        await sb.table('acm_comparables').update(cambios).eq('id', previa['id']).execute()
    else:
        await sb.table('acm_comparables').insert(
            {'acm_id': acm['id'], 'property_id': property_id, **cambios},
        ).execute()
    return await contar_elegidos(sb, acm['id'])


_ORIENTACIONES = ('noreste', 'noroeste', 'sudeste', 'sudoeste', 'sureste', 'suroeste',
                  'norte', 'sur', 'este', 'oeste')


def _plano(texto: Any) -> str:
    s = unicodedata.normalize('NFKD', str(texto or ''))
    return ''.join(c for c in s if not unicodedata.combining(c)).lower()


def orientacion(prop: dict[str, Any]) -> str | None:
    """"Orientación norte" / "frente" / "contrafrente", leído del aviso."""
    texto = _plano(' '.join([str(prop.get('titulo') or ''), str(prop.get('descripcion') or ''),
                             *(str(a) for a in prop.get('amenities') or [])]))
    m = re.search(r'orientad[oa]\s+al?\s+(\w+)|orientacion:?\s+(\w+)', texto)
    if m:
        palabra = m.group(1) or m.group(2)
        if palabra in _ORIENTACIONES:
            return palabra.capitalize()
    for p in ('contrafrente', 'frente', 'interno'):
        if re.search(rf'\b{p}\b', texto):
            return p.capitalize()
    return None


def apto_credito(prop: dict[str, Any]) -> bool | None:
    texto = _plano(' '.join([str(prop.get('titulo') or ''), str(prop.get('descripcion') or ''),
                             *(str(a) for a in prop.get('amenities') or [])]))
    if re.search(r'no\s+(es\s+)?apto\s+(para\s+)?credito', texto):
        return False
    if re.search(r'apto\s+(para\s+)?credito|apta\s+(para\s+)?credito', texto):
        return True
    return None


async def detalle(sb: Any, acm: dict[str, Any], property_id: str) -> dict[str, Any]:
    """Ficha completa de un comparable para el overlay `?prop=`."""
    res = await sb.table('properties').select('*').eq('id', property_id).limit(1).execute()
    if not res.data:
        raise LookupError('No encontramos ese aviso.')
    prop = res.data[0]
    radio = int(acm.get('radio_m') or 500)
    d = (await _decisiones(sb, acm['id'])).get(property_id, {})

    hist = await sb.table('property_precio_historial').select('*').eq(
        'property_id', property_id).order('visto_at').execute()
    publicaciones = [prop]
    if prop.get('direccion_norm'):
        otras = await sb.table('properties').select('*').eq(
            'direccion_norm', prop['direccion_norm']).execute()
        publicaciones = [prop, *[o for o in otras.data or [] if o['id'] != prop['id']]]

    return {
        **_puntuado(acm, {**prop, 'distancia_m': _distancia_m(acm, prop)}, radio),
        'elegida': bool(d.get('elegida')), 'descartada': bool(d.get('descartada')),
        'orientacion': orientacion(prop), 'apto_credito': apto_credito(prop),
        'historial': [
            {'precio': h.get('precio'), 'moneda': h.get('moneda'), 'visto_at': h.get('visto_at'),
             'vigente': h.get('vigente')}
            for h in hist.data or []
        ],
        'publicaciones': [
            {'id': p['id'], 'fuente': p.get('fuente'), 'url_origen': p.get('url_origen'),
             'precio': p.get('precio'), 'moneda': p.get('moneda'), 'baja_at': p.get('baja_at')}
            for p in publicaciones
        ],
    }


async def marcar_no_disponible(sb: Any, property_id: str) -> str:
    """El agente sabe que ya no está a la venta: queda como dada de baja."""
    res = await sb.table('properties').select('id, baja_at').eq('id', property_id).limit(1).execute()
    if not res.data:
        raise LookupError('No encontramos ese aviso.')
    baja = res.data[0].get('baja_at')
    if baja:
        return str(baja)
    ahora = datetime.now(timezone.utc).isoformat()
    await sb.table('properties').update({'baja_at': ahora}).eq('id', property_id).execute()
    return ahora
