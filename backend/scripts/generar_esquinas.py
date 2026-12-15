"""Regenera app/data/esquinas_gran_la_plata.json.gz desde OpenStreetMap.

Un cruce es un nodo de OSM que comparten dos calles numeradas distintas ("Calle 5"
y "Calle 45"). La cuadrícula casi no cambia: se corre a mano cuando haga falta.

    cd backend && uv run python scripts/generar_esquinas.py

Usa Overpass público, que se cae seguido: reintenta rotando servidores.
"""
from __future__ import annotations

import gzip
import json
import sys
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

import httpx

SALIDA = Path(__file__).resolve().parents[1] / 'app' / 'data' / 'esquinas_gran_la_plata.json.gz'
SERVIDORES = (
    'https://overpass-api.de/api/interpreter',
    'https://maps.mail.ru/osm/tools/overpass/api/interpreter',
)
CONSULTA = (
    '[out:json][timeout:170];'
    'way["highway"]["name"~"^(Calle|Avenida|Diagonal|Boulevard) [0-9]{1,3}( bis)?$",i]'
    '(-35.15,-58.40,-34.70,-57.75);out body;>;out skel qt;'
)
USER_AGENT = 'multi-agent-realstate/0.1'


def _descargar() -> dict:
    for intento in range(4):
        for url in SERVIDORES:
            try:
                r = httpx.post(url, data={'data': CONSULTA}, timeout=190,
                               headers={'User-Agent': USER_AGENT})
                if r.status_code == 200 and r.text.lstrip().startswith('{'):
                    return r.json()
                print(f'{url}: HTTP {r.status_code}', file=sys.stderr)
            except httpx.HTTPError as exc:
                print(f'{url}: {exc!r}', file=sys.stderr)
        time.sleep(10 * (intento + 1))
    raise SystemExit('Overpass no respondió; probá más tarde.')


def _numero(nombre: str) -> str:
    return nombre.split(' ', 1)[1].lower()


def main() -> None:
    datos = _descargar()
    nodos = {e['id']: (e['lat'], e['lon']) for e in datos['elements'] if e['type'] == 'node'}
    nombres_por_nodo: dict[int, set[str]] = defaultdict(set)
    for via in (e for e in datos['elements'] if e['type'] == 'way'):
        for n in via['nodes']:
            nombres_por_nodo[n].add(via['tags']['name'])
    cruces = sorted(
        [round(nodos[n][0], 6), round(nodos[n][1], 6), '|'.join(sorted(nombres))]
        for n, nombres in nombres_por_nodo.items()
        if n in nodos and len({_numero(x) for x in nombres}) >= 2
    )
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    contenido = {
        'fuente': 'OpenStreetMap contributors (ODbL), vía Overpass',
        'generado': date.today().isoformat(),
        'cruces': cruces,
    }
    with gzip.open(SALIDA, 'wt', encoding='utf-8') as f:
        json.dump(contenido, f, ensure_ascii=False, separators=(',', ':'))
    print(f'{len(cruces)} cruces → {SALIDA} ({SALIDA.stat().st_size // 1024} KB)')


if __name__ == '__main__':
    main()
