"""Exercise the native density-output option with an independently built model."""
import csv
from collections import Counter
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


def test_old_environment_variable_cannot_enable_output_or_break_runs(native_run):
    run, folder, env = native_run
    existing = folder / 'ignored.csv'
    existing.write_text('leave intact\n')
    env = dict(env, DIGEST2_ACCUMULATION_OUTPUT=str(existing))
    baseline = run()
    first = run(environment=env)
    second = run(environment=env)
    assert baseline.returncode == first.returncode == second.returncode == 0
    assert baseline.stdout == first.stdout == second.stdout
    assert existing.read_text() == 'leave intact\n'
    config = folder / 'normal-multiclass.config'
    config.write_text('repeatable\n')
    assert run(config_path=config, environment=env).returncode == 0
    explicit = folder / 'explicit.csv'
    assert run('--density-output', str(explicit), environment=env).returncode == 0
    assert explicit.exists()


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


def _write_no_support_observations(folder):
    """A moving tracklet with no accepted bound trial orbit."""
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
    return obs


def test_no_support_is_missing_not_a_computed_100(native_run):
    run, folder, _ = native_run
    obs = _write_no_support_observations(folder)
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


def test_simple_output_matches_full_scores_with_multiple_workers(native_run):
    """A compact output is the same score, not a separately computed estimate."""
    run, folder, _ = native_run
    source = (folder / 'sample.obs').read_text()
    batch = folder / 'batch.obs'
    names = ['D000001', 'D000002', 'D000003']
    batch.write_text(''.join(source.replace('K16S99K', name) for name in names))
    baseline = run('-u', '4', input_path=batch)
    simple = folder / 'simple.csv'
    full = folder / 'full.csv'
    result = run('-u', '4', '--density-output', str(full),
                 '--density-noid-output', str(simple), input_path=batch)
    assert result.returncode == baseline.returncode == 0, result.stderr
    assert Counter(result.stdout.splitlines()) == Counter(baseline.stdout.splitlines())
    with simple.open() as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == ['trksub', 'density_noid']
        rows = list(reader)
    full_rows = {r['new_desig'].strip(): r for r in csv.DictReader(full.open())}
    assert len(rows) == len(full_rows) == len(names)
    assert {r['trksub'] for r in rows} == set(names)
    for row in rows:
        other = full_rows[row['trksub']]
        assert other['density_noid_status'] == 'ok'
        assert row['density_noid'] == other['density_noid']
        assert 0 <= float(row['density_noid']) <= 100


def test_simple_only_output_preserves_original_stdout(native_run):
    run, folder, _ = native_run
    baseline = run()
    output = folder / 'simple-only.csv'
    result = run('--density-noid-output', str(output))
    assert result.returncode == baseline.returncode == 0, result.stderr
    assert result.stdout == baseline.stdout
    row, = csv.DictReader(output.open())
    assert row['trksub'] == 'K16S99K'
    assert row['density_noid'] != 'NA'


def test_simple_no_support_is_na(native_run):
    run, folder, _ = native_run
    obs = _write_no_support_observations(folder)
    output = folder / 'missing.csv'
    result = run('--density-noid-output', str(output), input_path=obs)
    assert result.returncode == 0, result.stderr
    row, = csv.DictReader(output.open())
    assert row == {'trksub': 'TEST001', 'density_noid': 'NA'}


def test_simple_unscored_tracklets_also_have_na_rows(native_run):
    run, folder, _ = native_run
    lines = (folder / 'sample.obs').read_text().splitlines()
    single = lines[0].replace('K16S99K', 'SINGLE1')
    still0 = lines[0].replace('K16S99K', 'STILL01')
    still1 = still0[:15] + lines[1][15:32] + still0[32:]
    backwards = [line.replace('K16S99K', 'BACK001') for line in [lines[2], lines[0]]]
    obs = folder / 'unscored.obs'
    obs.write_text('\n'.join([single, still0, still1, *backwards]) + '\n')
    baseline = run(input_path=obs)
    output = folder / 'unscored.csv'
    result = run('--density-noid-output', str(output), input_path=obs)
    assert result.returncode == baseline.returncode == 0, result.stderr
    assert result.stdout == baseline.stdout
    rows = list(csv.DictReader(output.open()))
    assert len(rows) == 3
    assert {r['trksub']: r['density_noid'] for r in rows} == {
        'SINGLE1': 'NA', 'STILL01': 'NA', 'BACK001': 'NA'}


def test_simple_zero_is_a_real_score_not_missing(native_run):
    """An entirely non-NEO synthetic population must produce numeric zero."""
    run, folder, env = native_run
    shape = (29, 8, 11, 18)
    all_ss = np.full(shape, 100.)
    all_ss[np.asarray(QPART) <= 1.3] = 0
    known = .3 * all_ss
    classes = np.zeros((15,) + shape)
    unk, unk_classes = _volume_scale(all_ss, known, classes, classes.copy())
    write_model_csv(str(folder / 'digest2.model.csv'), all_ss, unk, classes, unk_classes)
    binary = Path(__file__).resolve().parents[1] / 'digest2' / 'digest2'
    # The native converter intentionally does not replace an existing binary.
    (folder / 'model.bin').unlink()
    built = subprocess.run([str(binary), '-m', str(folder / 'model.bin')],
                           cwd=folder, env=env, capture_output=True, text=True, timeout=30)
    assert built.returncode == 0, built.stderr
    output = folder / 'zero.csv'
    result = run('--density-noid-output', str(output))
    assert result.returncode == 0, result.stderr
    row, = csv.DictReader(output.open())
    assert row['density_noid'] == '0'


def test_simple_output_does_not_overwrite_or_share_full_filename(native_run):
    run, folder, _ = native_run
    existing = folder / 'keep-simple.csv'
    existing.write_text('keep this\n')
    assert run('--density-noid-output', str(existing)).returncode != 0
    assert existing.read_text() == 'keep this\n'
    same = folder / 'same.csv'
    result = run('--density-output', str(same), '--density-noid-output', str(same))
    assert result.returncode != 0
    assert 'different filenames' in result.stderr
    assert not same.exists()


def test_simple_output_arguments_and_class_restriction(native_run):
    run, folder, _ = native_run
    assert run('--density-noid-output', '').returncode != 0
    assert run('--density-noid-output').returncode != 0
    config = folder / 'multiclass-simple.config'
    config.write_text('repeatable\n')
    output = folder / 'multi-simple.csv'
    result = run('--density-noid-output', str(output), config_path=config)
    assert result.returncode != 0
    assert 'NEO-only' in result.stderr
    assert not output.exists()
    help_result = run('--help')
    assert '--density-noid-output' in help_result.stdout
    assert 'unavailable scores are NA' in help_result.stdout


def test_numbered_designations_are_not_repeated_in_either_csv(native_run):
    run, folder, _ = native_run
    source = (folder / 'sample.obs').read_text().splitlines()
    obs = folder / 'numbered.obs'
    obs.write_text(''.join('23662' + ' ' * 7 + line[12:] + '\n' for line in source))
    full, simple = folder / 'numbered-full.csv', folder / 'numbered-simple.csv'
    baseline = run(input_path=obs)
    result = run('--density-output', str(full), '--density-noid-output', str(simple), input_path=obs)
    assert result.returncode == baseline.returncode == 0, result.stderr
    assert result.stdout == baseline.stdout
    assert next(csv.DictReader(simple.open()))['trksub'] == '23662'
    assert next(csv.DictReader(full.open()))['new_desig'] == '23662'


def test_unidentified_invalid_lines_do_not_produce_empty_csv_keys(native_run):
    run, folder, _ = native_run
    obs = folder / 'invalid.obs'
    obs.write_text('not an observation\n')
    output = folder / 'invalid.csv'
    result = run('--density-noid-output', str(output), input_path=obs)
    assert result.returncode == 0, result.stderr
    assert list(csv.DictReader(output.open())) == []


def test_density_score_matches_pre_cleanup_reference(native_run):
    run, folder, _ = native_run
    output = folder / 'pinned.csv'
    result = run('--density-output', str(output))
    assert result.returncode == 0, result.stderr
    row = next(csv.DictReader(output.open()))
    # Recorded with the previous implementation, using this public synthetic
    # model, sample.obs, geocentric sites and repeatable NEO-only configuration.
    # Linux/GCC and macOS/Clang differ by about 1e-7 score units on this fixture.
    # Use an absolute tolerance on the 0--100 scale, with no relative allowance.
    assert float(row['density_raw']) == pytest.approx(57.206159362913056, rel=0, abs=1e-6)
    assert float(row['density_noid']) == pytest.approx(57.206159362913077, rel=0, abs=1e-6)


def test_private_python_diagnostic_and_native_csv_agree(native_run):
    from digest2.core import Digest2
    from digest2 import _extension as ext
    from digest2.observation import parse_mpc80_file
    run, folder, _ = native_run
    output = folder / 'parity.csv'
    result = run('--density-output', str(output))
    assert result.returncode == 0, result.stderr
    row = next(csv.DictReader(output.open()))
    observations = next(iter(parse_mpc80_file(str(folder / 'sample.obs')).values()))
    with Digest2(model_path=str(folder / 'digest2.model.csv'),
                 obscodes_path=str(folder / 'sites'), config_path=str(folder / 'config')):
        values = ext.score_accumulation([o.to_tuple(ext.parse_obscode(o.obscode)) for o in observations])
    for key in ['density_raw', 'density_noid']:
        assert values[key + '_status'] == row[key + '_status']
        # The Python and native MPC80 date parsers differ at floating-point
        # precision; this checks the same scoring rule within that parser error.
        assert values[key] == pytest.approx(float(row[key]), abs=1e-6)


def test_neo_only_error_ends_with_newline(native_run):
    run, folder, _ = native_run
    config = folder / 'wrong.config'
    config.write_text('repeatable\n')
    result = run('--density-output', str(folder / 'no.csv'), config_path=config)
    assert result.returncode != 0
    assert result.stderr.endswith('NEO-only configuration.\n')
