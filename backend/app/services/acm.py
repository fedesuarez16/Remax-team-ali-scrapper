"""Análisis comparativo de mercado (ACM) a partir del link de una ficha.

Flujo:
1. La propiedad sujeto se trae con el mismo importador que Ficha Propio
   (`import_property_from_url`): cualquier portal, y si ya estaba en la base
   no se vuelve a extraer.
2. Se ubica en el mapa (coordenadas propias, las publicadas por el portal o
   Nominatim). Sin coordenadas, el ACM cae a "misma localidad" por texto.
3. Los comparables salen de `properties` (lo scrapeado): misma operación,
   tipo y moneda, tamaño parecido, dentro de un radio que se agranda
   (1 → 2 → 4 km) hasta juntar suficientes.
4. Valuación por precio por m²: mediana × m² del sujeto, con rango p25–p75,
   después de sacar outliers por IQR.

La parte de cálculo (`seleccionar_comparables`, `calcular_acm`) es pura y no
toca red ni base: es lo que se testea y lo que define el criterio.
"""
from __future__ import annotations

import logging
import math
import statistics
from typing import Any

import httpx

from app.services.esquinas import ubicar_esquina
from app.services.geocode import BA_VIEWBOX, LP_VIEWBOX, resolve_property_coordinates
from app.services.importer import import_property_from_url
from app.services.listing_location import valid_coordinates
from app.services.zona import address_fingerprint, normalize_address

logger = logging.getLogger(__name__)

# Radios que se prueban en orden; se queda con el primero que junta MIN_COMPARABLES.
RADIOS_KM: tuple[float, ...] = (1, 2, 4)
MIN_COMPARABLES = 5
MAX_COMPARABLES = 12
# Tamaño aceptado respecto del sujeto (m² del comparable / m² del sujeto).
RATIO_M2 = (0.6, 1.6)
# Tope de filas que se leen de la base por ACM.
_MAX_CANDIDATOS = 1000
_GRADOS_LAT_POR_KM = 1 / 111.0

# Localidades del Gran La Plata: ahí el geocoder necesita el viewbox de LP o
# confunde las calles numeradas con las de otros partidos.
_LOCALIDADES_LP = ('la plata', 'city bell', 'gonnet', 'villa elisa', 'hudson', 'tolosa',
                   'los hornos', 'ringuelet', 'san carlos', 'altos de san lorenzo',
                   'villa elvira', 'berisso', 'ensenada', 'melchor romero', 'abasto')


def m2_de(row: dict[str, Any]) -> float | None:
    """m² de referencia: total, y si no hay, cubiertos. El mismo criterio para
    sujeto y comparables, que es lo que importa para comparar."""
    for key in ('m2_total', 'm2_cubiertos'):
        v = row.get(key)
        if isinstance(v, (int, float)) and v > 0:
            return float(v)
    return None


def precio_m2(row: dict[str, Any]) -> float | None:
    precio = row.get('precio')
    m2 = m2_de(row)
    if not isinstance(precio, (int, float)) or precio <= 0 or m2 is None:
        return None
    return float(precio) / m2


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lng1 = map(math.radians, a)
    lat2, lng2 = map(math.radians, b)
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def _punto(row: dict[str, Any]) -> tuple[float, float] | None:
    return valid_coordinates(row.get('lat'), row.get('lng'))


def _clave_aviso(row: dict[str, Any]) -> tuple[Any, ...]:
    """Mismo aviso publicado en dos portales: misma dirección, m² y precio."""
    huella = address_fingerprint(str(row.get('direccion') or ''))
    if huella is None:
        return ('url', row.get('url_origen') or row.get('id'))
    m2 = m2_de(row)
    return ('dir', huella, round(m2) if m2 else None, row.get('precio'))


def _similitud(sujeto: dict[str, Any], comp: dict[str, Any], radio_km: float | None) -> float:
    """0–100: cuánto se parece el comparable al sujeto (más es mejor)."""
    score = 100.0
    m2_s, m2_c = m2_de(sujeto), m2_de(comp)
    if m2_s and m2_c:
        score -= min(40.0, abs(m2_c - m2_s) / m2_s * 80)
    dist = comp.get('distancia_km')
    if dist is not None and radio_km:
        score -= min(25.0, dist / radio_km * 25)
    for key, peso in (('ambientes', 8.0), ('banos', 5.0), ('cocheras', 3.0)):
        a, b = sujeto.get(key), comp.get(key)
        if isinstance(a, int) and isinstance(b, int):
            score -= min(peso * 2, abs(a - b) * peso)
    ant_s, ant_c = sujeto.get('antiguedad'), comp.get('antiguedad')
    if isinstance(ant_s, int) and isinstance(ant_c, int):
        score -= min(10.0, abs(ant_s - ant_c) / 5)
    return round(max(0.0, score), 1)


def seleccionar_comparables(
    sujeto: dict[str, Any],
    candidatos: list[dict[str, Any]],
    *,
    origen: tuple[float, float] | None,
    max_n: int = MAX_COMPARABLES,
) -> dict[str, Any]:
    """Filtra y ordena los candidatos. Devuelve `{'comparables', 'radio_km'}`.

    `radio_km` es None cuando no hay `origen` (el sujeto no se pudo ubicar):
    entonces la cercanía la dio la consulta por localidad y acá no se filtra
    por distancia.
    """
    m2_s = m2_de(sujeto)
    vistos: set[tuple[Any, ...]] = set()
    validos: list[dict[str, Any]] = []
    for row in candidatos:
        if row.get('id') == sujeto.get('id') or (
            sujeto.get('url_origen') and row.get('url_origen') == sujeto.get('url_origen')
        ):
            continue
        if any(row.get(k) != sujeto.get(k) for k in ('tipo_operacion', 'tipo_propiedad', 'moneda')):
            continue
        pm2 = precio_m2(row)
        if pm2 is None:
            continue
        if m2_s:
            ratio = (m2_de(row) or 0) / m2_s
            if not RATIO_M2[0] <= ratio <= RATIO_M2[1]:
                continue
        clave = _clave_aviso(row)
        if clave in vistos:
            continue
        vistos.add(clave)
        punto = _punto(row)
        distancia = haversine_km(origen, punto) if origen and punto else None
        if origen and distancia is None:
            continue
        validos.append({**row, 'precio_m2': pm2, 'distancia_km': (
            round(distancia, 2) if distancia is not None else None
        )})

    radio: float | None = None
    elegidos = validos
    if origen:
        for radio in RADIOS_KM:
            elegidos = [c for c in validos if c['distancia_km'] <= radio]
            if len(elegidos) >= MIN_COMPARABLES:
                break

    for c in elegidos:
        c['similitud'] = _similitud(sujeto, c, radio)
    elegidos.sort(key=lambda c: (-c['similitud'], c['distancia_km'] or 0))
    return {'comparables': elegidos[:max_n], 'radio_km': radio}


def _q(valores: list[float]) -> tuple[float, float, float]:
    if len(valores) == 1:
        return valores[0], valores[0], valores[0]
    q1, q2, q3 = statistics.quantiles(valores, n=4, method='inclusive')
    return q1, q2, q3


def calcular_acm(sujeto: dict[str, Any], comparables: list[dict[str, Any]]) -> dict[str, Any]:
    """Estadísticas de precio/m², valuación del sujeto y diagnóstico de su precio."""
    advertencias: list[str] = []
    con_pm2 = [
        {**c, 'precio_m2': c.get('precio_m2') or precio_m2(c)}
        for c in comparables
    ]
    con_pm2 = [c for c in con_pm2 if c['precio_m2']]

    outliers: list[dict[str, Any]] = []
    if len(con_pm2) >= MIN_COMPARABLES:
        q1, _, q3 = _q([c['precio_m2'] for c in con_pm2])
        iqr = q3 - q1
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        outliers = [c for c in con_pm2 if not lo <= c['precio_m2'] <= hi]
        con_pm2 = [c for c in con_pm2 if lo <= c['precio_m2'] <= hi]

    base: dict[str, Any] = {
        'comparables': con_pm2, 'outliers': outliers,
        'estadisticas': None, 'valuacion': None, 'diagnostico': None,
        'advertencias': advertencias,
    }
    if not con_pm2:
        advertencias.append(
            'No se encontraron comparables en la base para esta propiedad. '
            'Hacé una búsqueda de la zona para sumar avisos y volvé a generar el ACM.'
        )
        return base
    if len(con_pm2) < MIN_COMPARABLES:
        advertencias.append(
            f'Pocos comparables ({len(con_pm2)}): tomá la valuación como orientativa.'
        )

    valores = sorted(c['precio_m2'] for c in con_pm2)
    p25, mediana, p75 = _q(valores)
    base['estadisticas'] = {
        'n': len(valores),
        'precio_m2_mediana': round(mediana, 2),
        'precio_m2_promedio': round(statistics.fmean(valores), 2),
        'precio_m2_p25': round(p25, 2),
        'precio_m2_p75': round(p75, 2),
        'precio_m2_min': round(valores[0], 2),
        'precio_m2_max': round(valores[-1], 2),
    }

    m2_s = m2_de(sujeto)
    if m2_s is None:
        advertencias.append(
            'La ficha no informa m²: no se puede valuar, sólo ver el precio/m² de la zona.'
        )
        return base

    est = base['estadisticas']
    sugerido = est['precio_m2_mediana'] * m2_s
    base['valuacion'] = {
        'm2_base': m2_s,
        'moneda': sujeto.get('moneda'),
        'valor_sugerido': round(sugerido),
        'rango_min': round(est['precio_m2_p25'] * m2_s),
        'rango_max': round(est['precio_m2_p75'] * m2_s),
    }

    precio = sujeto.get('precio')
    if isinstance(precio, (int, float)) and precio > 0:
        val = base['valuacion']
        posicion = 'en_mercado'
        if precio > val['rango_max']:
            posicion = 'sobre_mercado'
        elif precio < val['rango_min']:
            posicion = 'bajo_mercado'
        base['diagnostico'] = {
            'precio_publicado': precio,
            'diferencia_pct': round((precio / sugerido - 1) * 100, 1),
            'posicion': posicion,
        }
    else:
        advertencias.append('La ficha no publica precio: se muestra sólo el valor sugerido.')
    return base


def _viewbox_para(direccion: str) -> str:
    norm = normalize_address(direccion)
    return LP_VIEWBOX if any(loc in norm for loc in _LOCALIDADES_LP) else BA_VIEWBOX


async def _ubicar_sujeto(sujeto: dict[str, Any]) -> tuple[float, float] | None:
    punto = _punto(sujeto)
    if punto:
        return punto
    direccion = str(sujeto.get('direccion') or '').strip()
    try:
        async with httpx.AsyncClient() as client:
            punto = await resolve_property_coordinates(
                sujeto, address=direccion or None, client=client,
                viewbox=_viewbox_para(direccion),
            )
    except Exception as exc:  # geocoder caído o con rate limit: se sigue sin mapa
        logger.warning('acm: no se pudo ubicar %s: %s', sujeto.get('url_origen'), exc)
        punto = None
    # En La Plata una dirección suele ser un cruce ("5 e/ 45 y 46"), que el
    # geocoder rechaza: sale de la tabla local de esquinas.
    return punto or ubicar_esquina(direccion)


def _localidad(direccion: str) -> str | None:
    """"Calle 7 1234, City Bell, La Plata" → "City Bell"."""
    partes = [p.strip() for p in direccion.split(',') if p.strip()]
    return partes[1] if len(partes) >= 2 else None


async def _buscar_candidatos(
    sb: Any, sujeto: dict[str, Any], origen: tuple[float, float] | None,
    radio_km: float | None = None,
) -> list[dict[str, Any]]:
    """Filas de la base cerca del sujeto: bbox de `radio_km` o, sin origen, su localidad."""
    q = (
        sb.table('properties')
        .select('*')
        .eq('tipo_operacion', sujeto.get('tipo_operacion'))
        .eq('tipo_propiedad', sujeto.get('tipo_propiedad'))
        .eq('moneda', sujeto.get('moneda'))
        .is_('reemplazada_at', 'null')
        .gt('precio', 0)
    )
    if origen:
        dlat = (radio_km or max(RADIOS_KM)) * _GRADOS_LAT_POR_KM
        dlng = dlat / max(0.1, math.cos(math.radians(origen[0])))
        q = (q.gte('lat', origen[0] - dlat).lte('lat', origen[0] + dlat)
             .gte('lng', origen[1] - dlng).lte('lng', origen[1] + dlng))
    else:
        localidad = _localidad(str(sujeto.get('direccion') or ''))
        if not localidad:
            return []
        q = q.ilike('direccion', f'%{localidad}%')
    res = await q.limit(_MAX_CANDIDATOS).execute()
    return list(res.data or [])


async def generar_acm(sb: Any, url: str) -> dict[str, Any]:
    """ACM completo para el link de una ficha. Lanza si el link no se puede importar."""
    sujeto = (await import_property_from_url(sb, url))['property']
    origen = await _ubicar_sujeto(sujeto)
    # Radio a radio y no un solo bbox grande: en el casco de La Plata 4 km ya
    # superan el tope de filas, y el corte arbitrario perdería los más cercanos.
    radios: tuple[float | None, ...] = RADIOS_KM if origen else (None,)
    for radio in radios:
        candidatos = await _buscar_candidatos(sb, sujeto, origen, radio)
        seleccion = seleccionar_comparables(sujeto, candidatos, origen=origen)
        if len(seleccion['comparables']) >= MIN_COMPARABLES:
            break
    reporte = calcular_acm(sujeto, seleccion['comparables'])
    if origen is None:
        reporte['advertencias'].insert(0, (
            'No se pudo ubicar la propiedad en el mapa: los comparables son de la '
            'misma localidad, sin filtrar por distancia.'
        ))
    return {
        'sujeto': {
            **sujeto,
            'precio_m2': precio_m2(sujeto),
            'lat': origen[0] if origen else sujeto.get('lat'),
            'lng': origen[1] if origen else sujeto.get('lng'),
        },
        'radio_km': seleccion['radio_km'],
        'criterio_ubicacion': 'radio' if origen else 'localidad',
        'candidatos_revisados': len(candidatos),
        **reporte,
    }
