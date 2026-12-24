"""The difference of forced fluxes in two images of one TESS CCD."""

from types import SimpleNamespace

import pytest
from test_tess_measurement import DEC, NAME, RA, replay

from archcheck.adapters.mast_tess import MastTessAdapter
from archcheck.imaging import difference_ffi, find_reference, measure_ffi, tess


@pytest.fixture(scope="module")
def metis():
    return measure_ffi(NAME, RA, DEC, http=replay())


def fake(m, exposure_id, mid_utc, forced, error):
    fit = m.fit.model_copy(update={"forced_flux": forced, "forced_flux_error": error})
    return m.model_copy(
        update={"exposure_id": exposure_id, "mid_utc": mid_utc, "fit": fit}
    )


def patch(monkeypatch, results):
    calls = iter(results)
    monkeypatch.setattr(tess, "measure_ffi", lambda *a, **k: next(calls))


def test_difference_of_forced_fluxes(monkeypatch, metis):
    a = fake(metis, "s0071/2023/297/3-4/a.fits", "2023-10-24T12:00:00", 30.0, 3.0)
    b = fake(metis, "s0071/2023/298/3-4/b.fits", "2023-10-25T12:00:00", 10.0, 4.0)
    patch(monkeypatch, [a, b])
    d = difference_ffi("a", "b", RA, DEC)
    assert d.flux == pytest.approx(20.0)
    assert d.flux_error == pytest.approx(5.0)
    assert d.snr == pytest.approx(4.0)
    assert d.days == pytest.approx(1.0)
    assert (d.target, d.reference) == (a, b)


@pytest.mark.parametrize(
    "other,match",
    [
        ("s0071/2023/297/3-4/a.fits", "another image"),
        ("s0072/2023/320/3-4/b.fits", "same sector"),
        ("s0071/2023/298/3-3/b.fits", "same sector"),
    ],
)
def test_reference_must_match_the_detector(monkeypatch, metis, other, match):
    a = fake(metis, "s0071/2023/297/3-4/a.fits", "2023-10-24T12:00:00", 1.0, 1.0)
    b = fake(metis, other, "2023-10-25T12:00:00", 1.0, 1.0)
    patch(monkeypatch, [a, b])
    with pytest.raises(ValueError, match=match):
        difference_ffi("a", "b", RA, DEC)


def test_find_reference_prefers_later_then_earlier(monkeypatch):
    exp = SimpleNamespace(exposure_id="x/3-4/a", ccd="3-4")
    windows = []

    def find(self, obscode, window, region):
        windows.append((window.start_mjd, window.end_mjd))
        if len(windows) == 1:
            return []
        return [
            SimpleNamespace(exposure_id="x/3-3/c", ccd="3-3", mid=60239.0),
            SimpleNamespace(exposure_id="x/3-4/d", ccd="3-4", mid=60238.99),
            SimpleNamespace(exposure_id="x/3-4/e", ccd="3-4", mid=60238.98),
        ]

    monkeypatch.setattr(MastTessAdapter, "find_exposures", find)
    monkeypatch.setattr(
        tess,
        "exposure_times_many",
        lambda es: [
            SimpleNamespace(mid_utc=tess.Time(e.mid, format="mjd").isot) for e in es
        ],
    )
    ref = find_reference(exp, RA, DEC, mid_mjd=60240.0, days=1.0)
    assert ref.exposure_id == "x/3-4/d"
    assert windows[0] == pytest.approx((60241.0, 60241.0 + 1 / 24))
    assert windows[1] == pytest.approx((60239.0 - 1 / 24, 60239.0))


def test_find_reference_none_and_bad_days(monkeypatch):
    exp = SimpleNamespace(exposure_id="x/3-4/a", ccd="3-4")
    monkeypatch.setattr(MastTessAdapter, "find_exposures", lambda *a: [])
    assert find_reference(exp, RA, DEC, mid_mjd=60240.0) is None
    with pytest.raises(ValueError, match="positive"):
        find_reference(exp, RA, DEC, mid_mjd=60240.0, days=0)
