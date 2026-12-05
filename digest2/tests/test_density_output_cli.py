"""Exercise the native density-output option with an independently built model."""
import csv
import os
from pathlib import Path
import subprocess
import numpy as np
import pytest
from digest2.population import _volume_scale, write_model_csv, QPART


@pytest.fixture
def native_run(tmp_path):
    """Use isolated synthetic model/sites so no private catalog is required."""
    project = Path(__file__).resolve().parents[1]
    binary = project / 'digest2' / 'digest2'
    if not binary.exists():
        pytest.skip('Build native CLI first: make -C digest2')
    shape = (29, 8, 11, 18)
    all_ss = np.full(shape, 100.)
    known = np.full(shape, 30.)
    classes = np.zeros((15,) + shape)
    known_classes = classes.copy()
    classes[1, np.asarray(QPART) <= 1.3] = all_ss[np.asarray(QPART) <= 1.3]
    known_classes[1, np.asarray(QPART) <= 1.3] = known[np.asarray(QPART) <= 1.3]
    unk, unk_classes = _volume_scale(all_ss, known, classes, known_classes)
    write_model_csv(str(tmp_path / 'digest2.model.csv'), all_ss, unk, classes, unk_classes)
    sites = tmp_path / 'sites'
    sites.write_text('Code  Long.   cos      sin\n500   0.0000 0.000000 0.000000 Geocenter\n')
    config = tmp_path / 'config'
    config.write_text('repeatable\nraw\nnoid\nNEO\n')
    obs = tmp_path / 'sample.obs'
    lines = (project / 'digest2' / 'sample.obs').read_text().splitlines()
    obs.write_text(''.join(line[:77].ljust(77) + '500\n' for line in lines))
    env = os.environ.copy()
    env.pop('DIGEST2_ACCUMULATION_OUTPUT', None)
    model = tmp_path / 'model.bin'
    r = subprocess.run([str(binary), '-m', str(model)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    def run(*extra, input_path=obs, environment=None, config_path=config):
        return subprocess.run([str(binary), '-c', str(config_path), '-m', str(model), '-o', str(sites), '-u', '1', *extra, str(input_path)], cwd=tmp_path, env=env if environment is None else environment, capture_output=True, text=True, timeout=30)
    return run, tmp_path, env


def test_optional_output_preserves_stdout_and_exposes_computed_scores(native_run):
    run, folder, _ = native_run
    baseline = run()
    assert baseline.returncode == 0, baseline.stderr
    output = folder / 'density.csv'
    enabled = run('--density-output', str(output))
    assert enabled.returncode == 0, enabled.stderr
    assert enabled.stdout == baseline.stdout
    rows = list(csv.DictReader(output.open()))
    assert len(rows) == 1
    for name, variant in [('raw', 'all'), ('noid', 'unk')]:
        row = rows[0]
        assert row['density_' + name + '_status'] == 'ok'
        a = float(row['voronoi_density_' + variant + '_neo'])
        b = float(row['voronoi_density_' + variant + '_other'])
        score = float(row['density_' + name])
        assert score == pytest.approx(100 * (a / (a + b)), rel=1e-14)
        assert 0 <= score <= 100


def test_existing_file_is_not_overwritten(native_run):
    run, folder, _ = native_run
    output = folder / 'keep.csv'
    output.write_text('keep this\n')
    result = run('--density-output', str(output))
    assert result.returncode != 0
    assert output.read_text() == 'keep this\n'


def test_cli_filename_overrides_environment_and_environment_still_works(native_run):
    run, folder, env = native_run
    env = dict(env, DIGEST2_ACCUMULATION_OUTPUT=str(folder / 'environment.csv'))
    result = run('--density-output', str(folder / 'explicit.csv'), environment=env)
    assert result.returncode == 0, result.stderr
    assert (folder / 'explicit.csv').exists()
    assert not (folder / 'environment.csv').exists()
    result = run(environment=env)
    assert result.returncode == 0, result.stderr
    assert (folder / 'environment.csv').exists()


def test_missing_or_empty_filename_and_unknown_option_fail(native_run):
    run, _, _ = native_run
    assert run('--density-output', '').returncode != 0
    assert run('--density-output').returncode != 0
    assert run('--density-output-typo', 'file.csv').returncode != 0


def test_density_requires_neo_only_but_normal_multiclass_still_runs(native_run):
    run, folder, _ = native_run
    config = folder / 'multiclass.config'
    config.write_text('repeatable\n')
    assert run(config_path=config).returncode == 0
    output = folder / 'multiclass.csv'
    result = run('--density-output', str(output), config_path=config)
    assert result.returncode != 0
    assert 'NEO-only' in result.stderr
    assert not output.exists()


def test_no_support_is_missing_not_a_computed_100(native_run):
    run, folder, _ = native_run
    def line(day, ra):
        chars = list(' ' * 80)
        chars[5:12] = 'TEST001'
        chars[14] = 'C'
        chars[15:32] = day
        chars[32:44] = ra
        chars[44:56] = '+05 43 46.48'
        chars[65:70] = '20.00'
        chars[70] = 'V'
        chars[77:80] = '500'
        assert len(chars) == 80
        return ''.join(chars) + '\n'
    obs = folder / 'empty.obs'
    obs.write_text(line('2023 02 25.000000', '00 00 00.000') + line('2023 02 25.000010', '00 22 55.099'))
    output = folder / 'empty.csv'
    result = run('--density-output', str(output), input_path=obs)
    assert result.returncode == 0, result.stderr
    row, = csv.DictReader(output.open())
    for name in ['raw', 'noid']:
        assert float(row['legacy_' + name]) == 100
        assert row['density_' + name] == ''
        assert row['density_' + name + '_status'] == 'no_support'


def test_help_explains_optional_output(native_run):
    run, _, _ = native_run
    result = run('--help')
    assert result.returncode == 0
    assert '--density-output' in result.stdout
    assert 'original digest2 scores' in result.stdout
