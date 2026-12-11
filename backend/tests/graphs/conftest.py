import pytest


@pytest.fixture(autouse=True)
def _no_background_geocoding(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_link_job_properties` fires a job-scoped geocoding drain in the
    background; against graph fakes it must never reach Nominatim."""
    async def _noop(*_a: object, **_kw: object) -> None:
        return None
    monkeypatch.setattr('app.services.geocode.geocode_job', _noop)
