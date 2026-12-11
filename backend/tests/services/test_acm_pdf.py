"""Test-first: token firmado de corta vida para la ruta de impresión del ACM."""
from __future__ import annotations

import pytest

from app.services import acm_pdf

ACM = '34d71df1-1ea2-4707-8b4c-762339d99c97'


def test_signed_token_round_trips_to_its_acm() -> None:
    t = acm_pdf.firmar(ACM, ahora=1000)
    assert acm_pdf.verificar(t, ahora=1001) == ACM


def test_token_expires_after_its_short_life() -> None:
    t = acm_pdf.firmar(ACM, ahora=1000, ttl=300)
    assert acm_pdf.verificar(t, ahora=1299) == ACM
    assert acm_pdf.verificar(t, ahora=1301) is None


@pytest.mark.parametrize('malo', ['', 'x', 'a.b.c', 'no-es-base64!.123.abc'])
def test_garbage_tokens_are_rejected(malo: str) -> None:
    assert acm_pdf.verificar(malo, ahora=1000) is None


def test_tampered_token_is_rejected() -> None:
    t = acm_pdf.firmar(ACM, ahora=1000)
    otro = acm_pdf.firmar('00000000-0000-0000-0000-000000000000', ahora=1000)
    # La firma de un ACM no sirve para otro.
    falso = otro.split('.')[0] + '.' + '.'.join(t.split('.')[1:])
    assert acm_pdf.verificar(falso, ahora=1001) is None
    # Ni estirar el vencimiento.
    cuerpo, _exp, firma = t.split('.')
    assert acm_pdf.verificar(f'{cuerpo}.999999999.{firma}', ahora=1001) is None


def test_print_url_points_to_the_frontend_route_with_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acm_pdf.settings, 'FRONTEND_URL', 'https://app.ejemplo.com/')
    url = acm_pdf.url_impresion(ACM, 'TOKEN')
    assert url == f'https://app.ejemplo.com/acm/{ACM}/print?t=TOKEN'


def test_print_url_defaults_to_local_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(acm_pdf.settings, 'FRONTEND_URL', '')
    assert acm_pdf.url_impresion(ACM, 'T').startswith('http://localhost:3000/acm/')


def test_pdf_filename_is_safe_and_readable() -> None:
    assert acm_pdf.nombre_archivo({'direccion': 'Calle 7 N° 1234, La Plata'}) == 'ACM - Calle 7 N 1234.pdf'
    assert acm_pdf.nombre_archivo({'direccion': None}) == 'ACM.pdf'
