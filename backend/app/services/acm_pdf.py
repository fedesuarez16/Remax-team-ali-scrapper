"""PDF del ACM: Chromium (Playwright) imprime la ruta /acm/[id]/print del front.

Esa ruta es la ÚNICA fuente del informe: la vista previa del front y este PDF
salen del mismo HTML, así que son idénticos.

Dónde corre: en el backend. La imagen Docker ya instala Chromium para el
scraping (`playwright install chromium --with-deps`); generar el PDF en el
front implicaría meter Chromium en una función serverless (límite de tamaño,
arranque en frío) para algo que acá ya está resuelto.

Auth: la ruta /print está detrás del candado de la app (cookie con la
contraseña). El backend no conoce esa contraseña, así que firma un token de
corta vida (HMAC, 5 minutos) atado al ACM; el middleware del front lo valida
contra `GET /acm/print-token` y deja pasar sólo esa ruta, sólo para ese ACM.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
import unicodedata
from typing import Any

from app.core.config import settings

TTL_S = 300
TIMEOUT_MS = 45_000

# Clave de firma: sale de un secreto que el backend ya tiene. Si no hay ninguno
# (tests, entorno sin configurar) se usa una al azar del proceso: el token sólo lo
# valida este mismo backend, así que alcanza.
_CLAVE_AZAR = secrets.token_bytes(32)


class PdfError(Exception):
    """No se pudo imprimir la ruta del informe."""


def _clave() -> bytes:
    base = settings.SUPABASE_SERVICE_ROLE_KEY or settings.SUPABASE_JWT_SECRET
    if not base:
        return _CLAVE_AZAR
    return hashlib.sha256(f'acm-print:{base}'.encode()).digest()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip('=')


def _desb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def _firma(cuerpo: str, exp: int) -> str:
    return _b64(hmac.new(_clave(), f'{cuerpo}.{exp}'.encode(), hashlib.sha256).digest())


def firmar(acm_id: str, *, ahora: float | None = None, ttl: int = TTL_S) -> str:
    """Token `acm.exp.firma` (base64url), válido `ttl` segundos y sólo para ese ACM."""
    exp = int((ahora if ahora is not None else time.time()) + ttl)
    cuerpo = _b64(acm_id.encode())
    return f'{cuerpo}.{exp}.{_firma(cuerpo, exp)}'


def verificar(token: str, *, ahora: float | None = None) -> str | None:
    """El acm_id del token, o None si es inválido o venció."""
    try:
        cuerpo, exp_s, firma = token.split('.')
        exp = int(exp_s)
        if not hmac.compare_digest(firma, _firma(cuerpo, exp)):
            return None
        if exp < (ahora if ahora is not None else time.time()):
            return None
        return _desb64(cuerpo).decode()
    except (ValueError, UnicodeDecodeError):
        return None


def url_impresion(acm_id: str, token: str) -> str:
    base = (settings.FRONTEND_URL or 'http://localhost:3000').rstrip('/')
    return f'{base}/acm/{acm_id}/print?t={token}'


def nombre_archivo(acm: dict[str, Any]) -> str:
    calle = str(acm.get('direccion') or '').split(',')[0]
    plano = unicodedata.normalize('NFKD', calle).encode('ascii', 'ignore').decode()
    plano = re.sub(r'[^A-Za-z0-9 .-]+', '', plano)
    plano = re.sub(r'\s+', ' ', plano).strip()
    return f'ACM - {plano}.pdf' if plano else 'ACM.pdf'


async def renderizar(url: str) -> bytes:
    """Abre la ruta de impresión en Chromium y la imprime en A4.

    La página marca `<body data-listo="1">` cuando terminó de cargar datos,
    fotos y QR; recién ahí se imprime.
    """
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import async_playwright

    try:
        async with async_playwright() as p:
            navegador = await p.chromium.launch()
            try:
                pagina = await navegador.new_page()
                await pagina.goto(url, wait_until='domcontentloaded', timeout=TIMEOUT_MS)
                await pagina.wait_for_selector('body[data-listo="1"]', timeout=TIMEOUT_MS)
                error = await pagina.get_attribute('body', 'data-error')
                if error:
                    raise PdfError(error)
                pdf: bytes = await pagina.pdf(
                    format='A4', print_background=True, prefer_css_page_size=True,
                    margin={'top': '0', 'right': '0', 'bottom': '0', 'left': '0'},
                )
                return pdf
            finally:
                await navegador.close()
    except PlaywrightError as exc:
        raise PdfError(str(exc)) from exc
