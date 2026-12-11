"""Pestaña Informe: comparables elegidos con sus datos editados y la valuación.

- `datos`: lo que va al cálculo y al PDF = lo publicado pisado por `overrides`.
  `publicado` conserva el original como referencia ("En la publicación: USD X").
- La valuación se guarda como versión nueva en `acm_valuations` en cada edición;
  el informe siempre muestra la última.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services import acm_ia_valuacion
from app.services.acm import haversine_km
from app.services.acm_calculo import PARAMETROS, calcular

# Campos de la ficha que se pueden editar, y su tipo.
_NUMEROS = {'precio', 'm2_cubiertos', 'm2_semicubiertos', 'm2_descubiertos', 'm2_terreno',
            'dormitorios', 'banos', 'cocheras', 'expensas', 'anio'}
_TEXTOS = {'titulo', 'barrio', 'ciudad', 'piso', 'tiempo_publicada', 'observaciones'}
_MONEDAS = {'moneda', 'expensas_moneda'}
_CAMPOS_CALCULO = ('m2_cubiertos', 'm2_semicubiertos', 'm2_descubiertos', 'm2_terreno',
                   'dormitorios', 'banos', 'cocheras', 'antiguedad')
MAX_FOTOS_FICHA = 6


def _num(v: Any) -> float | None:
    if v is None or v == '' or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _entre(campo: str, v: Any, lo: float, hi: float) -> float | None:
    if v is None or v == '':
        return None
    n = _num(v)
    if n is None or not lo <= n <= hi:
        raise ValueError(f'{campo}: entre {lo:g} y {hi:g}')
    return n


def limpiar_params(body: Any) -> dict[str, Any]:
    """Parámetros del cálculo validados. Vacío = sin ajuste (el cálculo usa 1 / el general)."""
    if not isinstance(body, dict):
        raise ValueError('params inválidos')
    out: dict[str, Any] = {
        'k_semi': _entre('k_semi', body.get('k_semi'), 0, 1) or 0,
        'k_desc': _entre('k_desc', body.get('k_desc'), 0, 1) or 0,
        'descuento_general': _entre('descuento_general', body.get('descuento_general'), 0, 0.9) or 0,
        'comparables': {},
    }
    comps = body.get('comparables') or {}
    if not isinstance(comps, dict):
        raise ValueError('comparables inválidos')
    for pid, c in comps.items():
        if not isinstance(c, dict):
            raise ValueError('comparable inválido')
        fila: dict[str, Any] = {}
        if 'incluido' in c:
            if not isinstance(c['incluido'], bool):
                raise ValueError('incluido: sí o no')
            fila['incluido'] = c['incluido']
        for k, lo, hi in (('descuento', 0, 0.9), ('c_sup', 0.5, 1.5), ('c_terreno', 0.5, 1.5),
                          ('c_dorm', 0.5, 1.5), ('c_antig', 0.5, 1.5), ('peso', 0, 10)):
            v = _entre(k, c.get(k), lo, hi)
            if v is not None:
                fila[k] = v
        out['comparables'][str(pid)] = fila
    return out


def limpiar_ficha(body: dict[str, Any], *, imagenes: list[str]) -> dict[str, Any]:
    """Body de PATCH ficha → columnas de acm_comparables (overrides, fotos_elegidas, notas)."""
    out: dict[str, Any] = {}
    if 'overrides' in body:
        ov = body['overrides']
        if not isinstance(ov, dict):
            raise ValueError('overrides inválidos')
        limpio: dict[str, Any] = {}
        for k, v in ov.items():
            if k in _NUMEROS:
                if v in (None, ''):
                    continue
                n = _num(v)
                if n is None or n < 0:
                    raise ValueError(f'{k}: tiene que ser un número')
                limpio[k] = n
            elif k in _TEXTOS:
                texto = str(v or '').strip()
                if texto:
                    limpio[k] = texto[:2000]
            elif k in _MONEDAS:
                if v in (None, ''):
                    continue
                if v not in ('USD', 'ARS'):
                    raise ValueError(f'{k}: USD o ARS')
                limpio[k] = v
            elif k == 'extras':
                if not isinstance(v, list) or len(v) > 12:
                    raise ValueError('extras: hasta 12 campos')
                extras = []
                for e in v:
                    if not isinstance(e, dict):
                        raise ValueError('extras inválidos')
                    clave, valor = str(e.get('clave') or '').strip(), str(e.get('valor') or '').strip()
                    if clave or valor:
                        extras.append({'clave': clave[:60], 'valor': valor[:200]})
                if extras:
                    limpio['extras'] = extras
        if 'expensas' in limpio:
            limpio.setdefault('expensas_moneda', 'ARS')
        out['overrides'] = limpio
    if 'fotos_elegidas' in body:
        fotos = body['fotos_elegidas']
        if not isinstance(fotos, list) or len(fotos) > MAX_FOTOS_FICHA:
            raise ValueError(f'Elegí hasta {MAX_FOTOS_FICHA} fotos.')
        if any(not isinstance(f, str) for f in fotos) or len(set(fotos)) != len(fotos):
            raise ValueError('fotos inválidas')
        if imagenes and any(f not in imagenes for f in fotos):
            raise ValueError('Esa foto no es del aviso.')
        out['fotos_elegidas'] = fotos
    if 'notas' in body:
        out['notas'] = (str(body['notas'] or '').strip() or None)
    return out


def datos(prop: dict[str, Any], fila: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """(datos para cálculo/PDF, lo publicado, sin_precio_usd)."""
    ov = fila.get('overrides') or {}
    publicado = {
        'precio': fila.get('precio_al_elegir') if fila.get('precio_al_elegir') is not None
        else prop.get('precio'),
        'moneda': fila.get('moneda_al_elegir') or prop.get('moneda'),
        **{k: prop.get(k) for k in _CAMPOS_CALCULO},
        'titulo': prop.get('titulo'), 'direccion': prop.get('direccion'),
        'expensas': prop.get('expensas'), 'piso': prop.get('piso'),
    }
    d = {**publicado, **ov}
    moneda = ov.get('moneda') or ('USD' if 'precio' in ov else publicado['moneda'])
    sin_usd = d.get('precio') is not None and moneda != 'USD'
    d['moneda'] = moneda
    if sin_usd:
        # Sin tipo de cambio no se puede homogeneizar: que el agente cargue el precio en USD.
        d['precio'] = None
    return d, publicado, sin_usd



def _distancia_m(acm: dict[str, Any], prop: dict[str, Any]) -> int | None:
    if None in (acm.get('lat'), acm.get('lng'), prop.get('lat'), prop.get('lng')):
        return None
    return round(haversine_km((acm['lat'], acm['lng']), (prop['lat'], prop['lng'])) * 1000)


async def parametros(sb: Any) -> dict[str, Any]:
    res = await sb.table('acm_report_settings').select('*').eq('id', 'default').limit(1).execute()
    guardados = (res.data[0].get('escenarios') if res.data else None) or {}
    return {**PARAMETROS, **guardados}


async def _elegidas(sb: Any, acm_id: str) -> list[dict[str, Any]]:
    res = await sb.table('acm_comparables').select('*').eq('acm_id', acm_id).eq(
        'elegida', True).execute()
    filas = sorted(res.data or [], key=lambda f: (f.get('posicion') or 0, f.get('elegida_at') or ''))
    return filas


def _sin_ia(params: dict[str, Any] | None) -> dict[str, Any]:
    return {k: v for k, v in (params or {}).items() if k != '_ia'}


def _version(v: dict[str, Any]) -> dict[str, Any]:
    params = v.get('params') or {}
    return {
        'version': v['version'], 'params': _sin_ia(params), 'en_pdf': bool(v.get('en_pdf')),
        'created_at': v.get('created_at'), 'confianza': v.get('confianza'),
        'resultado': v.get('resultado') or {}, 'ia': params.get('_ia'),
    }


async def _versiones(sb: Any, acm_id: str) -> list[dict[str, Any]]:
    res = await sb.table('acm_valuations').select('*').eq('acm_id', acm_id).order('version').execute()
    return list(res.data or [])


async def ultima_valuacion(sb: Any, acm_id: str) -> dict[str, Any]:
    res = await sb.table('acm_valuations').select('*').eq('acm_id', acm_id).order(
        'version', desc=True).limit(1).execute()
    if not res.data:
        return {'version': 0, 'params': {'k_semi': 0, 'k_desc': 0, 'descuento_general': 0,
                                         'comparables': {}},
                'en_pdf': False, 'created_at': None, 'confianza': None, 'resultado': {}, 'ia': None}
    return _version(res.data[0])


async def listar_valuaciones(sb: Any, acm_id: str) -> list[dict[str, Any]]:
    return [_version(v) for v in await _versiones(sb, acm_id)]


def entrada(acm: dict[str, Any], comps: list[dict[str, Any]], params: dict[str, Any],
            parametros_: dict[str, Any]) -> dict[str, Any]:
    """Lo que recibe `calcular` (la misma forma arma el front para recalcular en vivo)."""
    ajustes = params.get('comparables') or {}
    return {
        'propiedad': {k: acm.get(k) for k in ('m2_cubiertos', 'm2_semicubiertos', 'm2_descubiertos')},
        'k_semi': params.get('k_semi'), 'k_desc': params.get('k_desc'),
        'descuento_general': params.get('descuento_general'),
        'parametros': parametros_,
        'comparables': [
            {'id': c['property_id'],
             **{k: c['datos'].get(k) for k in ('precio', 'm2_cubiertos', 'm2_semicubiertos',
                                                'm2_descubiertos')},
             **(ajustes.get(c['property_id']) or {})}
            for c in comps
        ],
    }


async def cargar(sb: Any, acm: dict[str, Any]) -> dict[str, Any]:
    filas = await _elegidas(sb, acm['id'])
    props: dict[str, dict[str, Any]] = {}
    if filas:
        res = await sb.table('properties').select('*').in_(
            'id', [f['property_id'] for f in filas]).execute()
        props = {p['id']: p for p in res.data or []}
    comps = []
    for i, f in enumerate(filas, start=1):
        prop = props.get(f['property_id'])
        if prop is None:
            continue
        d, publicado, sin_usd = datos(prop, f)
        comps.append({
            'property_id': f['property_id'], 'numero': i,
            'overrides': f.get('overrides') or {}, 'fotos_elegidas': f.get('fotos_elegidas') or [],
            'notas': f.get('notas'), 'datos': d, 'publicado': publicado, 'sin_precio_usd': sin_usd,
            'aviso': {k: prop.get(k) for k in (
                'imagenes', 'url_origen', 'fuente', 'baja_at', 'publicado_at', 'created_at',
                'tipo_propiedad', 'ambientes', 'toilettes', 'descripcion')},
        })
        comps[-1]['aviso']['amenities'] = list(prop.get('amenities') or [])
        comps[-1]['aviso']['distancia_m'] = _distancia_m(acm, prop)
    valuacion = await ultima_valuacion(sb, acm['id'])
    params_ = await parametros(sb)
    return {
        'comparables': comps, 'valuacion': valuacion, 'parametros': params_,
        'resultado': calcular(entrada(acm, comps, valuacion['params'], params_)),
    }


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat()


async def guardar_valuacion(
    sb: Any, acm: dict[str, Any], params: dict[str, Any], *, en_pdf: bool,
) -> dict[str, Any]:
    """Edición manual. Si la última versión ya es manual se actualiza; si es de la IA
    (o no hay ninguna), nace una versión nueva: así "Versión N" no crece con cada tecla
    y la propuesta de la IA queda intacta en su versión.
    """
    informe = await cargar(sb, acm)
    resultado = calcular(entrada(acm, informe['comparables'], params, informe['parametros']))
    actual = informe['valuacion']
    fila = {'params': params, 'resultado': resultado, 'confianza': resultado['confianza'],
            'en_pdf': en_pdf}
    if actual['version'] and not actual['ia']:
        await sb.table('acm_valuations').update(fila).eq('acm_id', acm['id']).eq(
            'version', actual['version']).execute()
        return {**actual, **fila, 'params': params}
    version = actual['version'] + 1
    creado = _ahora()
    await sb.table('acm_valuations').insert(
        {'acm_id': acm['id'], 'version': version, 'created_at': creado, **fila}).execute()
    return {'version': version, 'created_at': creado, 'ia': None, **fila}


_CONFIANZA = ['baja', 'media', 'alta']


async def correr_ia(sb: Any, acm: dict[str, Any], pedido: str) -> dict[str, Any]:
    """Una corrida de "Calcular con IA" / "Pedir cambios" = una versión nueva."""
    informe = await cargar(sb, acm)
    actual = informe['valuacion']
    ajustes_previos = actual['params'].get('comparables') or {}
    incluidos = [c for c in informe['comparables']
                 if (ajustes_previos.get(c['property_id']) or {}).get('incluido') is not False]
    if not incluidos:
        raise ValueError('Elegí al menos un comparable para que la IA arme el ACM.')
    historia = [
        {'pedido': v['ia']['pedido'], 'respuesta': v['ia']['respuesta']}
        for v in await listar_valuaciones(sb, acm['id']) if v.get('ia')
    ]
    ajustes = await acm_ia_valuacion.pedir_ajustes(
        sb, acm, incluidos, historia=historia, pedido=pedido,
        params_actuales=actual['params'] if actual['version'] else None,
    )
    params = limpiar_params(acm_ia_valuacion.a_params(ajustes, actual['params']))
    resultado = calcular(entrada(acm, informe['comparables'], params, informe['parametros']))
    # La confianza que se muestra es la más prudente entre la de la IA y la de las fórmulas.
    formula = resultado['confianza']
    confianza = (min(formula, ajustes.confianza, key=_CONFIANZA.index) if formula
                 else ajustes.confianza)
    ia = {'pedido': pedido, 'metodo': ajustes.metodo, 'resumen': ajustes.resumen,
          'preguntas': ajustes.preguntas, 'sugerencias': ajustes.sugerencias,
          'confianza': confianza, 'respuesta': ajustes.model_dump()}
    version = actual['version'] + 1
    creado = _ahora()
    await sb.table('acm_valuations').insert({
        'acm_id': acm['id'], 'version': version, 'created_at': creado,
        'params': {**params, '_ia': ia}, 'resultado': resultado, 'confianza': confianza,
        'resumen': ajustes.resumen, 'en_pdf': actual['en_pdf'],
    }).execute()
    return {'version': version, 'created_at': creado, 'params': params, 'resultado': resultado,
            'confianza': confianza, 'en_pdf': actual['en_pdf'], 'ia': ia}


async def marcar_pdf(sb: Any, acm_id: str, version: int, en_pdf: bool) -> None:
    res = await sb.table('acm_valuations').select('id').eq('acm_id', acm_id).eq(
        'version', version).limit(1).execute()
    if not res.data:
        raise LookupError('No encontramos esa versión.')
    await sb.table('acm_valuations').update({'en_pdf': en_pdf}).eq('acm_id', acm_id).eq(
        'version', version).execute()


async def guardar_ficha(sb: Any, acm_id: str, property_id: str, body: dict[str, Any]) -> None:
    res = await sb.table('acm_comparables').select('*').eq('acm_id', acm_id).eq(
        'property_id', property_id).eq('elegida', True).limit(1).execute()
    if not res.data:
        raise LookupError('Ese aviso no está en el informe.')
    prop = await sb.table('properties').select('imagenes').eq('id', property_id).limit(1).execute()
    imagenes = (prop.data[0].get('imagenes') if prop.data else None) or []
    cambios = limpiar_ficha(body, imagenes=imagenes)
    if cambios:
        await sb.table('acm_comparables').update(cambios).eq('id', res.data[0]['id']).execute()
