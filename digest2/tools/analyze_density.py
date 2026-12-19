"""Reproduce descriptive retention counts from paired native scores and labels.

Input observations and identifiers are not distributed. This evaluates a fixed
sample; it does not select or validate a deployment threshold.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path


def read_rows(path):
    """Read unique tracklet IDs; reject silent overwrites during the join."""
    rows = {}
    with path.open(newline='') as stream:
        for row in csv.DictReader(stream):
            key = row['new_desig'].strip()
            if not key or key in rows:
                raise ValueError(f'Empty or duplicate ID in {path.name}')
            rows[key] = row
    return rows


def evaluate(baseline, density, cohort, target, retained_neos=None, split_date=None):
    """Fit cutoffs and count retained/rejected objects, grouping score ties."""
    valid = {k: v for k, v in baseline.items() if v['status'] == 'ok'}
    if set(valid) != set(density):
        raise ValueError('Scored baseline and native output must have identical IDs')
    seen = {v['catalog_id'] for v in valid.values()
            if split_date and v['first_received'] < split_date}
    candidates = [(k, v) for k, v in valid.items()
                  if cohort == 'all' or int(v['noid_neo']) > 65]
    fitting = [(k, v) for k, v in candidates
               if not split_date or v['first_received'] < split_date]
    testing = [(k, v) for k, v in candidates
               if not split_date or (v['first_received'] >= split_date
                                     and v['catalog_id'] not in seen)]
    methods = [('Original NoID rounded', None, 'noid_neo'),
               ('Original NoID native', 'legacy_noid', None),
               ('Original Raw native', 'legacy_raw', None),
               ('Density NoID', 'density_noid', 'noid_neo'),
               ('Density Raw', 'density_raw', 'raw_neo')]
    report = []
    for name, field, fallback in methods:
        def score(key, label):
            row = density[key]
            if field is None:
                return float(label[fallback])
            if field.startswith('density_') and row[field + '_status'] != 'ok':
                return float(label[fallback])
            value = float(row[field])
            if not math.isfinite(value) or not -1e-10 <= value <= 100 + 1e-10:
                raise ValueError('Invalid computed score; inspect native status')
            return value
        neo_scores = sorted((score(k, v) for k, v in fitting if v['is_neo'] == '1'),
                            reverse=True)
        required = retained_neos if retained_neos is not None else math.ceil(target * len(neo_scores) - 1e-10)
        if not 1 <= required <= len(neo_scores):
            raise ValueError('Invalid retained NEO count for the fitting cohort')
        cutoff = neo_scores[required - 1]
        counts = dict(neo_total=0, non_neo_total=0, neo_retained=0, non_neo_retained=0,
                      fallback_neos=0, fallback_non_neos=0)
        for key, label in testing:
            neo = label['is_neo'] == '1'
            kind = 'neo' if neo else 'non_neo'
            counts[kind + '_total'] += 1
            counts[kind + '_retained'] += score(key, label) >= cutoff
            if field and field.startswith('density_') and density[key][field + '_status'] != 'ok':
                counts['fallback_neos' if neo else 'fallback_non_neos'] += 1
        counts['neo_lost'] = counts['neo_total'] - counts['neo_retained']
        counts['non_neo_rejected'] = counts['non_neo_total'] - counts['non_neo_retained']
        report.append(dict(method=name, threshold=cutoff, **counts))
    return dict(cohort=cohort, fitted_before=split_date,
                fitting_tracklets=len(fitting), evaluated_tracklets=len(testing),
                missing_score_policy='own original rounded score; label-blind',
                threshold_is_retrospective=True,
                later_cohort_previously_inspected=True if split_date else None,
                results=report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path)
    parser.add_argument('--density', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--cohort', choices=['all', 'candidates'], default='candidates')
    parser.add_argument('--target', type=float, default=.999)
    parser.add_argument('--retained-neos', type=int)
    parser.add_argument('--split-date', help='Fit earlier; evaluate later unseen catalog IDs')
    args = parser.parse_args()
    if not 0 < args.target <= 1:
        parser.error('--target must lie in (0,1]')
    report = evaluate(read_rows(args.baseline), read_rows(args.density), args.cohort,
                      args.target, args.retained_neos, args.split_date)
    report['input_sha256'] = {name: hashlib.sha256(path.read_bytes()).hexdigest()
                              for name, path in [('baseline', args.baseline), ('density', args.density)]}
    with args.output.open('x') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')


if __name__ == '__main__':
    main()
