"""Seguimiento de precios de los comparables elegidos en un ACM.

## Historial: el mismo modelo que ya usa el repo

Cada scrapeo de un aviso es una fila de `properties`; las filas con la misma
`url_origen` + operación son el historial de ESE aviso (vista
`property_precio_historial`, trigger `properties_marcar_reemplazadas`). El
refresco escribe ahí: si el precio cambió, inserta una fila nueva del aviso
con el precio nuevo (como haría un re-scrapeo); si no, sella
`ultima_verificacion`; si el aviso murió, marca `baja_at` (como el limpiador
con las propiedades que usa un ACM). Nada nuevo en el esquema.

La fila que eligió el agente (`acm_comparables.property_id`) queda fija, con
su `precio_al_elegir` y sus overrides: el refresco NUNCA toca `acm_comparables`.
"Precio hoy" es la fila más nueva del grupo.

## Programación: la del limpiador, no otra

El único job programado que corre de verdad en este repo es el loop en
proceso del limpiador (arranca con la app, la cadencia vive en
`cleanup_schedule` y sobrevive a reinicios). El worker ARQ existe pero no
tiene ninguna función ni cron registrados: usarlo exigiría montar Redis y un
cron nuevos para un job diario chico. Este módulo usa la misma tabla (fila
`acm_seguimiento`, cada 1 día) y el mismo patrón de loop.

## Lectura del aviso

Las reglas de "el aviso murió" son las del limpiador (404/410, marcadores de
aviso finalizado, rebote a la home). El veredicto es ternario: un 403 o un
timeout es `desconocido` y no cambia nada.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Literal

import httpx

from app.services.cleaner import (
    _DEAD_STATUS,
    _match_dead_marker,
    _redirected_away,
    _visible_text,
    is_due,
)
from app.services.indicadores import URL_NO_IDENTIFICA, misma_publicacion

logger = logging.getLogger(__name__)

SCHEDULE_ID = 'acm_seguimiento'
INTERVALO_DIAS = 1
POLL_S = 1800
CONCURRENCIA = 4
_TIMEOUT = 20
_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/120 Safari/537.36'
    ),
    'Accept-Language': 'es-AR,es;q=0.9',
}

EstadoAviso = Literal['vivo', 'baja', 'desconocido']


@dataclass(frozen=True)
class Lectura:
    estado: EstadoAviso
    precio: float | None
    moneda: str | None
    motivo: str


Leer = Callable[[str], Awaitable[Lectura]]

# Un precio nuevo fuera de [0,5×; 2×] del anterior no se cree.
MIN_RATIO, MAX_RATIO = 0.5, 2.0


class PrecioDudoso(Exception):
    """La lectura dio un precio inverosímil: no se escribe."""


# ── precio en la página ──────────────────────────────────────────────────────

def _numero(v: Any) -> float | None:
    if isinstance(v, (int, float)):
        return float(v) if v > 0 else None
    s = str(v or '').strip()
    if not s:
        return None
    # "98.500,00" / "98,500.00" / "150000"
    if re.search(r'\d[.,]\d{1,2}$', s) and ('.' in s and ',' in s):
        s = s[:-3]
    s = re.sub(r'[^\d]', '', s)
    return float(s) if s and float(s) > 0 else None


def _moneda(v: Any) -> str | None:
    s = str(v or '').upper().replace(' ', '')
    if s in ('USD', 'U$S', 'US$', 'U$D', 'DOLARES'):
        return 'USD'
    if s in ('ARS', '$', 'PESOS'):
        return 'ARS'
    return None


def _ofertas(nodo: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if isinstance(nodo, list):
        for x in nodo:
            out.extend(_ofertas(x))
    elif isinstance(nodo, dict):
        if 'price' in nodo and 'priceCurrency' in nodo:
            out.append(nodo)
        for v in nodo.values():
            if isinstance(v, (dict, list)):
                out.extend(_ofertas(v))
    return out


_LD = re.compile(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', re.S | re.I)
_META = re.compile(r'<meta[^>]+(?:property|itemprop|name)="([^"]+)"[^>]+content="([^"]*)"', re.I)
_USD_TEXTO = re.compile(r'(?:U\$S|US\$|USD|U\$D)\s*([\d][\d.,]*)', re.I)


def extraer_precio(html: str) -> tuple[float, str] | None:
    """Precio publicado: JSON-LD, después meta tags, después "USD 123.000" visible.

    En el texto sólo se acepta USD: un "$ 40.000" suelto suele ser expensas.
    """
    for bloque in _LD.findall(html or ''):
        try:
            data = json.loads(bloque.strip())
        except ValueError:
            continue
        for o in _ofertas(data):
            precio, moneda = _numero(o.get('price')), _moneda(o.get('priceCurrency'))
            if precio and moneda:
                return precio, moneda
    metas = {k.lower(): v for k, v in _META.findall(html or '')}
    for clave in ('product:price:amount', 'og:price:amount', 'price'):
        precio = _numero(metas.get(clave))
        moneda = _moneda(metas.get(clave.replace('amount', 'currency')) or metas.get('pricecurrency'))
        if precio and moneda:
            return precio, moneda
    m = _USD_TEXTO.search(_visible_text(html) if html else '')
    if m and (precio := _numero(m.group(1))):
        return precio, 'USD'
    return None


def interpretar(url: str, status: int, html: str, url_final: str) -> Lectura:
    """Veredicto sobre una respuesta ya bajada. Puro."""
    if status in _DEAD_STATUS:
        return Lectura('baja', None, None, f'HTTP {status}')
    if status < 200 or status >= 400:
        return Lectura('desconocido', None, None, f'HTTP {status}')
    if _redirected_away(url, url_final):
        return Lectura('baja', None, None, 'el portal redirigió a la home')
    if marcador := _match_dead_marker(html):
        return Lectura('baja', None, None, f'la página dice "{marcador}"')
    precio = extraer_precio(html)
    if precio is None:
        return Lectura('vivo', None, None, 'publicado, sin precio legible')
    return Lectura('vivo', precio[0], precio[1], 'publicado')


async def leer_aviso(url: str, *, client: Any) -> Lectura:
    if not (url or '').startswith(('http://', 'https://')):
        return Lectura('desconocido', None, None, 'sin URL')
    try:
        resp = await client.get(url)
    except Exception as exc:
        return Lectura('desconocido', None, None, f'sin respuesta ({type(exc).__name__})')
    return interpretar(url, int(resp.status_code or 0), resp.text or '', str(resp.url or ''))


# ── lógica pura ──────────────────────────────────────────────────────────────

def _pct(hoy: float, antes: float) -> float:
    return round((hoy - antes) / antes * 100, 1)


def clasificar(comp: dict[str, Any], actual: dict[str, Any]) -> dict[str, Any]:
    """bajo / subio / fuera / sin_cambios contra el precio al elegirla."""
    if actual.get('baja_at'):
        return {'estado': 'fuera', 'pct': None}
    antes, hoy = comp.get('precio_al_elegir'), actual.get('precio')
    if antes is None or not float(antes) or hoy is None:
        return {'estado': 'sin_cambios', 'pct': None}
    if (comp.get('moneda_al_elegir') or actual.get('moneda')) != actual.get('moneda'):
        return {'estado': 'sin_cambios', 'pct': None}
    pct = _pct(float(hoy), float(antes))
    estado = 'bajo' if pct < 0 else 'subio' if pct > 0 else 'sin_cambios'
    return {'estado': estado, 'pct': pct}


def desde_publicado(historial: list[dict[str, Any]]) -> dict[str, Any]:
    """Historial (viejo → nuevo) de UN aviso: precio inicial, cambio y desde cuándo."""
    con_precio = [h for h in historial if h.get('precio') is not None]
    if not con_precio:
        return {'desde': None, 'precio_inicial': None, 'moneda': None, 'pct': None, 'ultimo_cambio_at': None}
    primero, ultimo = con_precio[0], con_precio[-1]
    ultimo_cambio = None
    for anterior, fila in zip(con_precio, con_precio[1:]):
        if (fila['precio'], fila.get('moneda')) != (anterior['precio'], anterior.get('moneda')):
            ultimo_cambio = fila.get('timestamp_scrapeo')
    misma = primero.get('moneda') == ultimo.get('moneda') and primero['precio']
    return {
        'desde': primero.get('timestamp_scrapeo'),
        'precio_inicial': primero['precio'],
        'moneda': primero.get('moneda'),
        'pct': _pct(float(ultimo['precio']), float(primero['precio'])) if misma else None,
        'ultimo_cambio_at': ultimo_cambio,
    }


# ── base ─────────────────────────────────────────────────────────────────────

async def _elegidas(sb: Any, acm_id: str) -> list[dict[str, Any]]:
    res = await sb.table('acm_comparables').select('*').eq('acm_id', acm_id).eq('elegida', True).execute()
    return sorted(res.data or [], key=lambda f: (f.get('posicion') or 0, f.get('elegida_at') or ''))


async def _propiedades(sb: Any, ids: list[str]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    res = await sb.table('properties').select('*').in_('id', ids).execute()
    return {p['id']: p for p in res.data or []}


async def _grupo(sb: Any, base: dict[str, Any]) -> list[dict[str, Any]]:
    """Todas las filas del mismo aviso, de la más vieja a la más nueva."""
    if not base.get('url_origen') or base.get('fuente') in URL_NO_IDENTIFICA:
        return [base]
    res = await sb.table('properties').select('*').eq('url_origen', base['url_origen']).eq(
        'tipo_operacion', base.get('tipo_operacion')).order('timestamp_scrapeo').execute()
    # `misma_publicacion` y no sólo la URL: RE/MAX reutiliza URLs entre avisos.
    filas = [p for p in res.data or [] if p['id'] == base.get('id') or misma_publicacion(base, p)]
    filas.sort(key=lambda p: (p.get('timestamp_scrapeo') or '', p.get('created_at') or ''))
    return filas or [base]


# `precio_anterior` no es columna de `properties` (lo calcula la RPC de comparables
# a partir del historial): copiarlo rompe el insert en la base real.
_NO_COPIAR = {'id', 'created_at', 'updated_at', 'reemplazada_at', 'precio_anterior'}


async def _registrar(sb: Any, grupo: list[dict[str, Any]], lect: Lectura, ahora: str) -> str:
    """Escribe lo que se vio en el historial del aviso. Devuelve el estado."""
    actual = grupo[-1]
    if lect.estado == 'desconocido':
        return 'sin_datos'
    if lect.estado == 'baja':
        await sb.table('properties').update(
            {'baja_at': actual.get('baja_at') or ahora, 'ultima_verificacion': ahora},
        ).eq('id', actual['id']).execute()
        return 'fuera'

    mismo = lect.precio is None or (
        actual.get('precio') is not None and float(actual['precio']) == lect.precio
        and (lect.moneda or actual.get('moneda')) == actual.get('moneda')
    )
    if mismo:
        await sb.table('properties').update(
            {'ultima_verificacion': ahora, 'baja_at': None},
        ).eq('id', actual['id']).execute()
        return 'sin_cambios'

    anterior_v = float(actual['precio']) if actual.get('precio') is not None else None
    misma_moneda = (lect.moneda or actual.get('moneda')) == actual.get('moneda')
    if anterior_v and misma_moneda and lect.precio and not (
            anterior_v * MIN_RATIO <= lect.precio <= anterior_v * MAX_RATIO):
        # Un cambio así casi siempre es una mala lectura (el USD/m², otro aviso de
        # la página): no se escribe un historial falso.
        raise PrecioDudoso(f'precio dudoso: {lect.precio:,.0f} contra {anterior_v:,.0f}')

    nuevo = {
        'precio': lect.precio, 'moneda': lect.moneda or actual.get('moneda'),
        'timestamp_scrapeo': ahora,
        'ultima_verificacion': ahora, 'baja_at': None,
    }
    # Si vuelve a un precio que ya tuvo, la fila existe (índice de dedup por
    # dirección + precio + operación + url): se reaviva esa en vez de duplicarla.
    previa = next((p for p in grupo[:-1] if p.get('precio') is not None
                   and float(p['precio']) == lect.precio and p.get('moneda') == nuevo['moneda']
                   and p.get('direccion') == actual.get('direccion')), None)
    if previa:
        await sb.table('properties').update({**nuevo, 'reemplazada_at': None}).eq('id', previa['id']).execute()
        for p in grupo:
            if p['id'] != previa['id'] and not p.get('reemplazada_at'):
                await sb.table('properties').update({'reemplazada_at': ahora}).eq('id', p['id']).execute()
    else:
        # El trigger `properties_marcar_reemplazadas` reemplaza la fila anterior.
        await sb.table('properties').insert(
            {**{k: v for k, v in actual.items() if k not in _NO_COPIAR}, **nuevo},
        ).execute()
    anterior = float(actual['precio']) if actual.get('precio') is not None else None
    if anterior is None or nuevo['moneda'] != actual.get('moneda'):
        return 'sin_cambios'
    return 'bajo' if lect.precio < anterior else 'subio'  # type: ignore[operator]


def _ahora(ahora: datetime | None) -> str:
    return (ahora or datetime.now(timezone.utc)).isoformat()


def _cliente() -> httpx.AsyncClient:
    return httpx.AsyncClient(headers=_HEADERS, timeout=_TIMEOUT, follow_redirects=True)


# ── refresco ─────────────────────────────────────────────────────────────────

async def refrescar_acm(
    sb: Any, acm_id: str, *, leer: Leer | None = None, ahora: datetime | None = None,
) -> dict[str, Any]:
    """Consulta cada comparable elegido y escribe el historial. Nunca levanta
    por un aviso: el que falla queda `sin_datos` y sigue con el resto."""
    if leer is None:
        async with _cliente() as client:
            return await refrescar_acm(sb, acm_id, leer=lambda u: leer_aviso(u, client=client), ahora=ahora)

    momento = _ahora(ahora)
    comps = await _elegidas(sb, acm_id)
    props = await _propiedades(sb, [c['property_id'] for c in comps])
    sem = asyncio.Semaphore(CONCURRENCIA)

    async def uno(numero: int, c: dict[str, Any]) -> dict[str, Any]:
        base = props.get(c['property_id'])
        if base is None:
            return {'property_id': c['property_id'], 'numero': numero, 'estado': 'sin_datos'}
        async with sem:
            try:
                grupo = await _grupo(sb, base)
                lect = await leer(grupo[-1].get('url_origen') or '')
                estado = await _registrar(sb, grupo, lect, momento)
                motivo = lect.motivo
            except PrecioDudoso as exc:
                logger.warning('ACM %s: %s (%s)', acm_id, exc, c['property_id'])
                estado, motivo = 'sin_datos', str(exc)
            except Exception as exc:
                logger.warning('ACM %s: no se pudo actualizar %s: %s', acm_id, c['property_id'], exc)
                estado, motivo = 'sin_datos', type(exc).__name__
        return {'property_id': c['property_id'], 'numero': numero, 'estado': estado, 'motivo': motivo}

    eventos = await asyncio.gather(*(uno(i, c) for i, c in enumerate(comps, start=1)))
    return {
        'acm_id': acm_id, 'consultado_at': momento, 'eventos': list(eventos),
        'bajaron': [e for e in eventos if e['estado'] == 'bajo'],
    }


async def refrescar_todos(sb: Any, *, leer: Leer | None = None, ahora: datetime | None = None) -> dict[str, Any]:
    """Todos los ACM con comparables elegidos. Un aviso elegido en varios ACM se
    consulta una sola vez por corrida."""
    if leer is None:
        async with _cliente() as client:
            return await refrescar_todos(sb, leer=lambda u: leer_aviso(u, client=client), ahora=ahora)

    cache: dict[str, Lectura] = {}

    async def leer_una_vez(url: str) -> Lectura:
        if url not in cache:
            cache[url] = await leer(url)
        return cache[url]

    res = await sb.table('acm_comparables').select('acm_id').eq('elegida', True).execute()
    acm_ids = sorted({r['acm_id'] for r in res.data or []})
    resumen = {'acms': 0, 'avisos': 0, 'bajaron': 0, 'subieron': 0, 'fuera': 0, 'errores': 0}
    for acm_id in acm_ids:
        try:
            r = await refrescar_acm(sb, acm_id, leer=leer_una_vez, ahora=ahora)
        except Exception as exc:
            logger.warning('ACM %s: falló el seguimiento: %s', acm_id, exc)
            resumen['errores'] += 1
            continue
        resumen['acms'] += 1
        resumen['avisos'] += len(r['eventos'])
        for e in r['eventos']:
            clave = {'bajo': 'bajaron', 'subio': 'subieron', 'fuera': 'fuera'}.get(e['estado'])
            if clave:
                resumen[clave] += 1
    logger.info('ACM seguimiento: %s', resumen)
    return resumen


# ── lectura para la pestaña ──────────────────────────────────────────────────

async def _filas(sb: Any, acm_id: str) -> list[dict[str, Any]]:
    comps = await _elegidas(sb, acm_id)
    props = await _propiedades(sb, [c['property_id'] for c in comps])
    filas = []
    for numero, c in enumerate(comps, start=1):
        base = props.get(c['property_id'])
        if base is None:
            continue
        grupo = await _grupo(sb, base)
        actual = grupo[-1]
        clas = clasificar({'precio_al_elegir': c.get('precio_al_elegir') if c.get('precio_al_elegir') is not None
                           else base.get('precio'),
                           'moneda_al_elegir': c.get('moneda_al_elegir') or base.get('moneda')}, actual)
        filas.append({
            'property_id': c['property_id'], 'numero': numero,
            'titulo': base.get('titulo'), 'direccion': base.get('direccion'),
            'imagen': (actual.get('imagenes') or base.get('imagenes') or [None])[0],
            'url_origen': actual.get('url_origen'), 'fuente': actual.get('fuente'),
            'elegida_at': c.get('elegida_at'),
            'precio_al_elegir': c.get('precio_al_elegir') if c.get('precio_al_elegir') is not None else base.get('precio'),
            'moneda_al_elegir': c.get('moneda_al_elegir') or base.get('moneda'),
            'precio_hoy': actual.get('precio'), 'moneda_hoy': actual.get('moneda'),
            'baja_at': actual.get('baja_at'),
            **clas,
            'desde': desde_publicado(grupo),
            'consultado_at': actual.get('ultima_verificacion'),
        })
    return filas


async def seguimiento(sb: Any, acm: dict[str, Any]) -> dict[str, Any]:
    filas = await _filas(sb, acm['id'])
    kpis = {'bajaron': 0, 'subieron': 0, 'fuera': 0, 'sin_cambios': 0}
    for f in filas:
        kpis[{'bajo': 'bajaron', 'subio': 'subieron', 'fuera': 'fuera'}.get(f['estado'], 'sin_cambios')] += 1
    consultas = [f['consultado_at'] for f in filas if f['consultado_at']]
    return {'consultado_at': max(consultas) if consultas else None, 'kpis': kpis, 'filas': filas}


async def alertas(sb: Any) -> list[dict[str, Any]]:
    """Comparables que bajaron de precio DESPUÉS de elegirlos, agrupados por ACM.
    Es la notificación en la app (no hay canal de email en el repo)."""
    res = await sb.table('acm_comparables').select('acm_id').eq('elegida', True).execute()
    acm_ids = sorted({r['acm_id'] for r in res.data or []})
    if not acm_ids:
        return []
    titulos = {a['id']: a.get('titulo') for a in
               (await sb.table('acms').select('id,titulo').in_('id', acm_ids).execute()).data or []}
    out = []
    for acm_id in acm_ids:
        comps = {c['property_id']: c for c in await _elegidas(sb, acm_id)}
        bajaron = []
        for f in await _filas(sb, acm_id):
            cambio = f['desde']['ultimo_cambio_at']
            elegida = comps[f['property_id']].get('elegida_at') or ''
            if f['estado'] == 'bajo' and cambio and cambio > elegida:
                bajaron.append({'property_id': f['property_id'], 'numero': f['numero'], 'pct': f['pct'],
                                'precio_hoy': f['precio_hoy'], 'moneda': f['moneda_hoy'], 'cambio_at': cambio})
        if bajaron:
            out.append({'acm_id': acm_id, 'titulo': titulos.get(acm_id), 'bajaron': bajaron})
    return out


# ── job diario ───────────────────────────────────────────────────────────────

async def _programacion(sb: Any) -> dict[str, Any]:
    res = await sb.table('cleanup_schedule').select('*').eq('id', SCHEDULE_ID).limit(1).execute()
    if res.data:
        return dict(res.data[0])
    fila = {'id': SCHEDULE_ID, 'enabled': True, 'interval_days': INTERVALO_DIAS, 'last_run_at': None}
    await sb.table('cleanup_schedule').insert(fila).execute()
    return fila


async def scheduler_tick(sb: Any, *, leer: Leer | None = None, ahora: datetime | None = None) -> dict[str, Any]:
    if sb is None:
        return {'ran': False}
    prog = await _programacion(sb)
    if not is_due(prog, now=ahora):
        return {'ran': False}
    # Se sella ANTES de correr (como el limpiador): si se cae a la mitad, no
    # reintenta en loop cada media hora.
    await sb.table('cleanup_schedule').update({'last_run_at': _ahora(ahora)}).eq('id', SCHEDULE_ID).execute()
    return {'ran': True, 'resumen': await refrescar_todos(sb, leer=leer, ahora=ahora)}


async def scheduler_loop(get_sb: Callable[[], Any], *, poll_seconds: int = POLL_S) -> None:
    while True:
        try:
            await scheduler_tick(get_sb())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning('ACM seguimiento: tick falló: %s', exc)
        await asyncio.sleep(poll_seconds)
