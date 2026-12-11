"""Test-first: Seguimiento de precios del ACM — lectura del aviso, detección y refresco."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import pytest

from app.services import acm_seguimiento as seg
from tests.api.test_acm_informes_api import _FakeSupabase

AHORA = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


# ── lectura de la página del aviso ───────────────────────────────────────────

def _ld(precio: Any, moneda: str = 'USD') -> str:
    data = {'@type': 'Product', 'offers': {'@type': 'Offer', 'price': precio, 'priceCurrency': moneda}}
    return f'<html><script type="application/ld+json">{json.dumps(data)}</script><body>Casa</body></html>'


def test_price_is_read_from_json_ld() -> None:
    assert seg.extraer_precio(_ld(150000)) == (150000.0, 'USD')
    assert seg.extraer_precio(_ld('98.500,00', 'ARS')) == (98500.0, 'ARS')


def test_price_falls_back_to_meta_and_visible_usd_text() -> None:
    meta = '<meta property="product:price:amount" content="120000"><meta property="product:price:currency" content="USD">'
    assert seg.extraer_precio(f'<html><head>{meta}</head></html>') == (120000.0, 'USD')
    assert seg.extraer_precio('<html><body><h2>U$S 135.000</h2> Expensas $ 40.000</body></html>') == (135000.0, 'USD')
    assert seg.extraer_precio('<html><body>Consultar precio</body></html>') is None


@pytest.mark.parametrize(('status', 'html', 'final', 'estado'), [
    (200, _ld(150000), 'https://p.test/aviso-1', 'vivo'),
    (404, '', 'https://p.test/aviso-1', 'baja'),
    (200, '<body>Este aviso ya no está publicado</body>', 'https://p.test/aviso-1', 'baja'),
    (200, '<body>home</body>', 'https://p.test/', 'baja'),
    (403, '', 'https://p.test/aviso-1', 'desconocido'),
    (500, '', 'https://p.test/aviso-1', 'desconocido'),
])
def test_page_is_interpreted_with_the_cleaner_rules(status: int, html: str, final: str, estado: str) -> None:
    r = seg.interpretar('https://p.test/aviso-1', status, html, final)
    assert r.estado == estado
    if estado == 'vivo':
        assert (r.precio, r.moneda) == (150000.0, 'USD')


# ── clasificación ────────────────────────────────────────────────────────────

def _comp(precio: float = 100000, moneda: str = 'USD') -> dict[str, Any]:
    return {'precio_al_elegir': precio, 'moneda_al_elegir': moneda}


def test_classification_detects_drop_rise_off_market_and_no_change() -> None:
    assert seg.clasificar(_comp(), {'precio': 90000, 'moneda': 'USD', 'baja_at': None}) == {'estado': 'bajo', 'pct': -10.0}
    assert seg.clasificar(_comp(), {'precio': 105000, 'moneda': 'USD', 'baja_at': None}) == {'estado': 'subio', 'pct': 5.0}
    assert seg.clasificar(_comp(), {'precio': 90000, 'moneda': 'USD', 'baja_at': '2026-12-01'})['estado'] == 'fuera'
    assert seg.clasificar(_comp(), {'precio': 100000, 'moneda': 'USD', 'baja_at': None}) == {'estado': 'sin_cambios', 'pct': 0.0}
    # Otra moneda: no se puede comparar, no se inventa un porcentaje.
    assert seg.clasificar(_comp(), {'precio': 90000000, 'moneda': 'ARS', 'baja_at': None}) == {'estado': 'sin_cambios', 'pct': None}


def test_since_published_summary() -> None:
    mismo = [{'precio': 100, 'moneda': 'USD', 'timestamp_scrapeo': '2026-02-05T00:00:00+00:00'},
             {'precio': 100, 'moneda': 'USD', 'timestamp_scrapeo': '2026-06-01T00:00:00+00:00'}]
    assert seg.desde_publicado(mismo) == {'desde': '2026-02-05T00:00:00+00:00', 'precio_inicial': 100,
                                          'moneda': 'USD', 'pct': 0.0, 'ultimo_cambio_at': None}
    bajo = [*mismo, {'precio': 90, 'moneda': 'USD', 'timestamp_scrapeo': '2026-11-01T00:00:00+00:00'}]
    r = seg.desde_publicado(bajo)
    assert r['pct'] == -10.0 and r['ultimo_cambio_at'] == '2026-11-01T00:00:00+00:00'


# ── refresco con el scraping mockeado ────────────────────────────────────────

URL = {k: f'https://p.test/{k}' for k in ('baja', 'sube', 'fuera', 'igual', 'bloqueado')}


def _prop(pid: str, url: str, precio: float, ts: str = '2026-10-01T00:00:00+00:00') -> dict[str, Any]:
    return {'id': pid, 'url_origen': url, 'tipo_operacion': 'venta', 'fuente': 'zonaprop',
            'precio': precio, 'moneda': 'USD', 'timestamp_scrapeo': ts, 'created_at': ts,
            'reemplazada_at': None, 'baja_at': None, 'direccion': f'Calle {pid}', 'titulo': f'Casa {pid}',
            'imagenes': [], 'ultima_verificacion': None}


def _sb() -> _FakeSupabase:
    sb = _FakeSupabase()
    sb.tables['acms'] = [{'id': 'A', 'titulo': 'Casa en City Bell'}]
    sb.tables['properties'] = [_prop(k, URL[k], 100000) for k in URL]
    sb.tables['acm_comparables'] = [
        {'id': f'c-{k}', 'acm_id': 'A', 'property_id': k, 'elegida': True, 'posicion': i,
         'elegida_at': '2026-11-01T00:00:00+00:00', 'precio_al_elegir': 100000, 'moneda_al_elegir': 'USD',
         'overrides': {'precio': 99000}, 'notas': 'confirmado'}
        for i, k in enumerate(URL)
    ]
    return sb


LECTURAS = {
    URL['baja']: seg.Lectura('vivo', 90000, 'USD', 'ok'),
    URL['sube']: seg.Lectura('vivo', 110000, 'USD', 'ok'),
    URL['fuera']: seg.Lectura('baja', None, None, 'HTTP 404'),
    URL['igual']: seg.Lectura('vivo', 100000, 'USD', 'ok'),
    URL['bloqueado']: seg.Lectura('desconocido', None, None, 'HTTP 403'),
}


async def _leer(url: str) -> seg.Lectura:
    return LECTURAS[url]


async def test_refresh_detects_each_case_and_writes_the_history() -> None:
    sb = _sb()
    r = await seg.refrescar_acm(sb, 'A', leer=_leer, ahora=AHORA)

    estados = {e['property_id']: e['estado'] for e in r['eventos']}
    assert estados == {'baja': 'bajo', 'sube': 'subio', 'fuera': 'fuera', 'igual': 'sin_cambios',
                       'bloqueado': 'sin_datos'}
    props = sb.tables['properties']
    # Un precio nuevo es una fila nueva del mismo aviso (como un re-scrapeo).
    nuevas = [p for p in props if p['id'] not in URL]
    assert sorted((p['url_origen'], p['precio']) for p in nuevas) == [(URL['baja'], 90000), (URL['sube'], 110000)]
    # Sólo columnas reales de `properties` (`precio_anterior` la calcula la RPC).
    assert all('precio_anterior' not in p for p in nuevas)
    assert all(p['timestamp_scrapeo'] == AHORA.isoformat() for p in nuevas)
    fuera = next(p for p in props if p['id'] == 'fuera')
    assert fuera['baja_at'] == AHORA.isoformat()
    igual = next(p for p in props if p['id'] == 'igual')
    assert igual['ultima_verificacion'] == AHORA.isoformat()
    bloqueado = next(p for p in props if p['id'] == 'bloqueado')
    assert bloqueado['ultima_verificacion'] is None and bloqueado['baja_at'] is None
    assert [b['property_id'] for b in r['bajaron']] == ['baja']


async def test_refresh_never_touches_what_the_agent_confirmed_in_the_report() -> None:
    sb = _sb()
    antes = [dict(c) for c in sb.tables['acm_comparables']]
    await seg.refrescar_acm(sb, 'A', leer=_leer, ahora=AHORA)
    assert sb.tables['acm_comparables'] == antes


async def test_tracking_view_reflects_the_refresh() -> None:
    sb = _sb()
    await seg.refrescar_acm(sb, 'A', leer=_leer, ahora=AHORA)
    s = await seg.seguimiento(sb, {'id': 'A'})
    assert s['kpis'] == {'bajaron': 1, 'subieron': 1, 'fuera': 1, 'sin_cambios': 2}
    fila = next(f for f in s['filas'] if f['property_id'] == 'baja')
    assert (fila['precio_al_elegir'], fila['precio_hoy'], fila['pct']) == (100000, 90000, -10.0)
    assert fila['elegida_at'] == '2026-11-01T00:00:00+00:00'
    assert s['consultado_at'] == AHORA.isoformat()


async def test_a_listing_seen_alive_again_is_back_on_the_market() -> None:
    sb = _sb()
    next(p for p in sb.tables['properties'] if p['id'] == 'igual')['baja_at'] = '2026-11-20T00:00:00+00:00'
    r = await seg.refrescar_acm(sb, 'A', leer=_leer, ahora=AHORA)
    assert next(e for e in r['eventos'] if e['property_id'] == 'igual')['estado'] == 'sin_cambios'
    assert next(p for p in sb.tables['properties'] if p['id'] == 'igual')['baja_at'] is None


async def test_alerts_list_the_comparables_that_dropped() -> None:
    sb = _sb()
    await seg.refrescar_acm(sb, 'A', leer=_leer, ahora=AHORA)
    alertas = await seg.alertas(sb)
    assert alertas == [{'acm_id': 'A', 'titulo': 'Casa en City Bell',
                        'bajaron': [{'property_id': 'baja', 'numero': 1, 'pct': -10.0,
                                     'precio_hoy': 90000, 'moneda': 'USD', 'cambio_at': AHORA.isoformat()}]}]


async def test_daily_job_refreshes_every_acm_once_a_day() -> None:
    sb = _sb()
    sb.tables['cleanup_schedule'] = []
    llamadas: list[str] = []

    async def leer(url: str) -> seg.Lectura:
        llamadas.append(url)
        return LECTURAS[url]

    r1 = await seg.scheduler_tick(sb, leer=leer, ahora=AHORA)
    r2 = await seg.scheduler_tick(sb, leer=leer, ahora=AHORA)
    assert r1['ran'] is True and r1['resumen']['acms'] == 1 and r1['resumen']['errores'] == 0
    assert r2['ran'] is False
    assert len(llamadas) == len(URL)


async def test_one_broken_listing_does_not_stop_the_job() -> None:
    sb = _sb()

    async def leer(url: str) -> seg.Lectura:
        if url == URL['sube']:
            raise RuntimeError('boom')
        return LECTURAS[url]

    r = await seg.refrescar_acm(sb, 'A', leer=leer, ahora=AHORA)
    assert next(e for e in r['eventos'] if e['property_id'] == 'sube')['estado'] == 'sin_datos'
    assert next(e for e in r['eventos'] if e['property_id'] == 'baja')['estado'] == 'bajo'


async def test_an_implausible_price_is_not_written_to_the_history() -> None:
    sb = _sb()

    async def leer(url: str) -> seg.Lectura:
        if url == URL['igual']:
            return seg.Lectura('vivo', 1200, 'USD', 'ok')   # p. ej. leyó el USD/m² y no el precio
        return LECTURAS[url]

    r = await seg.refrescar_acm(sb, 'A', leer=leer, ahora=AHORA)
    e = next(e for e in r['eventos'] if e['property_id'] == 'igual')
    assert e['estado'] == 'sin_datos' and 'dudoso' in e['motivo']
    assert not [p for p in sb.tables['properties'] if p['url_origen'] == URL['igual'] and p['id'] != 'igual']
