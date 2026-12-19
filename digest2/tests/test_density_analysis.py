"""Selection/fallback invariants of the descriptive evaluation utility."""
import importlib.util
from pathlib import Path
import pytest

spec = importlib.util.spec_from_file_location('density_analysis_tool',
    Path(__file__).resolve().parents[1] / 'tools' / 'analyze_density.py')
analysis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analysis)


def test_temporal_analysis_groups_aliases_and_keeps_missing_scores_explicit():
    baseline, density = {}, {}
    def add(key, neo, original, new, date, catalog):
        baseline[key] = dict(new_desig=key, status='ok', is_neo=str(neo),
                             noid_neo=str(original), raw_neo=str(original),
                             first_received=date, catalog_id=catalog)
        status = 'no_support' if new is None else 'ok'
        density[key] = dict(legacy_noid=str(original), legacy_raw=str(original),
                            density_noid=new, density_raw=new,
                            density_noid_status=status, density_raw_status=status)
    add('a', 1, 80, None, '2023-01-01', 'a')
    add('b', 1, 99, 10, '2023-01-01', 'b')
    add('c', 0, 90, 1, '2023-01-01', 'c')
    add('d', 1, 90, 5, '2025-01-01', 'new-neo')
    add('e', 0, 90, .5, '2025-01-01', 'new-other')
    add('f', 1, 90, 100, '2025-01-01', 'b')
    add('g', 1, 65, 100, '2023-01-01', 'below-gate')
    add('h', 1, 90, 100, '2025-01-01', 'below-gate')
    result = analysis.evaluate(baseline, density, 'candidates', 1., split_date='2024-01-01')
    assert result['fitting_tracklets'] == 3
    assert result['evaluated_tracklets'] == 2
    new = next(r for r in result['results'] if r['method'] == 'Density NoID')
    assert new['threshold'] == 10
    assert new['neo_lost'] == 1
    assert new['non_neo_rejected'] == 1
    full = analysis.evaluate(baseline, density, 'candidates', 1.)
    new = next(r for r in full['results'] if r['method'] == 'Density NoID')
    assert new['fallback_neos'] == 1
    assert new['neo_total'] == 5


def test_analysis_rejects_mismatched_scored_ids():
    baseline = {'a': dict(status='ok')}
    with pytest.raises(ValueError, match='identical IDs'):
        analysis.evaluate(baseline, {}, 'all', .999)
