"""Opt-in paired C accumulation experiment; the legacy adaptive trials are unchanged.

Each tracklet returns original NEO Raw/NoID and one all-probe element-density
integration on the same trials. The private binding shares score validation
with the native CLI. The native parser remains authoritative for benchmarks.
No thresholds are fitted and truth labels are joined only after scoring.
"""
from __future__ import annotations
import argparse
import atexit
from concurrent.futures import ProcessPoolExecutor
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import random
import tempfile
import time

_CONTEXT = None
_SNAPSHOT = None
_VERIFY = False
_TRACE = None


def initialize(model, obscodes, config, verify=False, trace=None):
    """Own one C context and a private model cache per worker process."""
    global _CONTEXT, _SNAPSHOT, _VERIFY, _TRACE
    from digest2.core import Digest2
    _SNAPSHOT = tempfile.TemporaryDirectory(prefix='digest2-c-accum-')
    path = Path(_SNAPSHOT.name)/'digest2.model.csv'
    path.write_bytes(Path(model).read_bytes())
    _CONTEXT = Digest2(model_path=str(path), obscodes_path=obscodes,
                       config_path=config, repeatable=True)
    from digest2 import _extension
    _extension.configure(repeatable=1)
    _VERIFY, _TRACE = verify, trace
    atexit.register(_SNAPSHOT.cleanup)
    atexit.register(_CONTEXT.close)


def score_job(job):
    """Score astrometry without accessing truth or the saved baseline."""
    from digest2 import _extension as ext
    identifier, observations = job
    started = time.perf_counter()
    row = dict(new_desig=identifier, accumulation_status='input_rejected', error='')
    try:
        obs = [o.to_tuple(ext.parse_obscode(o.obscode)) for o in observations]
        trace = str(Path(_TRACE)/(identifier+'.csv')) if _TRACE else None
        result = ext.score_accumulation(obs, 0, 1, trace)
        row.update(legacy_raw=result['raw_scores'][1], legacy_noid=result['noid_scores'][1])
        if _VERIFY:
            passive = ext.score_accumulation(obs, 0, 0)
            base = ext.score(obs, [1], 0)
            row['passive_identical'] = (passive['fingerprint']==result['fingerprint']
                and base['raw_scores']==passive['raw_scores']==result['raw_scores']
                and base['noid_scores']==passive['noid_scores']==result['noid_scores'])
            if not row['passive_identical']:
                raise RuntimeError('Instrumentation changed trial traversal or legacy score')
        weights = result.pop('voronoi_evidence')
        result.pop('raw_scores');result.pop('noid_scores');result.pop('rms')
        row.update(result)
        for k,name in enumerate(['density_raw','density_noid']):
            neo,other = weights[2*k:2*k+2]
            row[name+'_neo_weight']=neo
            row[name+'_other_weight']=other
        row['accumulation_status']='ok'
    except (ValueError,RuntimeError) as exc:
        row['error']=str(exc)
    row['elapsed_seconds']=time.perf_counter()-started
    return row


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['input','baseline','model','obscodes','config','output']:
        parser.add_argument('--'+name,required=True,type=Path)
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--limit',type=int)
    parser.add_argument('--seed',type=int,default=81527)
    parser.add_argument('--verify-passive',action='store_true')
    parser.add_argument('--trace-dir',type=Path,help='CSV for every selected tracklet; use only with a small pilot')
    args=parser.parse_args(argv)
    if args.workers<1:parser.error('workers must be positive')
    if args.output.exists() or args.output.with_suffix('.json').exists():parser.error('output exists')
    if args.trace_dir:
        if args.limit is None or args.limit>10:parser.error('tracing requires --limit <=10')
        args.trace_dir.mkdir(parents=True,exist_ok=False)
    for k in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS']:
        os.environ[k]='1'
    from digest2.observation import parse_mpc80_file
    grouped={k.strip():v for k,v in parse_mpc80_file(str(args.input)).items()}
    baseline={r['new_desig']:r for r in csv.DictReader(args.baseline.open())}
    if set(grouped)!=set(baseline):parser.error('baseline and observations have different tracklet IDs')
    for name,obs in grouped.items():
        if len(obs)!=int(baseline[name]['n_obs']):parser.error('observation count differs for '+name)
    names=list(grouped)
    if args.limit is not None:names=random.Random(args.seed).sample(names,min(args.limit,len(names)))
    extras=['accumulation_status','error','legacy_raw','legacy_noid','legacy_matches_saved',
            'passive_identical','fingerprint','angle_nodes','accepted_nodes','angle_leaves',
            'distance_nodes','distance_leaves','negative_second_ranges','singular_nodes',
            'numerical_failures','voronoi_distance_width','voronoi_range_partition_error','elapsed_seconds',
            'density_raw','density_raw_status','density_raw_neo_weight','density_raw_other_weight',
            'density_noid','density_noid_status','density_noid_neo_weight','density_noid_other_weight']
    summary={};mismatches=[];started=time.perf_counter()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',newline='') as stream, ProcessPoolExecutor(
        max_workers=args.workers,initializer=initialize,initargs=(str(args.model),str(args.obscodes),str(args.config),args.verify_passive,str(args.trace_dir) if args.trace_dir else None)) as pool:
        writer=csv.DictWriter(stream,fieldnames=list(next(iter(baseline.values())))+extras);writer.writeheader()
        for i,row in enumerate(pool.map(score_job,((name,grouped[name]) for name in names),chunksize=2),1):
            # Labels first reach the result here, after the C call has finished.
            saved=baseline[row['new_desig']]
            if saved['status']=='ok' and row['accumulation_status']=='ok':
                row['legacy_matches_saved']=(round(row['legacy_raw'])==int(saved['raw_neo']) and round(row['legacy_noid'])==int(saved['noid_neo']))
                if not row['legacy_matches_saved']:mismatches.append(row['new_desig'])
            joined=dict(saved);joined.update(row);writer.writerow(joined)
            status=row['accumulation_status'];summary[status]=summary.get(status,0)+1
            if i%500==0 or i==len(names):
                print(f'{i}/{len(names)}; {time.perf_counter()-started:.1f} s; {summary}; legacy mismatches={len(mismatches)}',flush=True);stream.flush()
    from digest2 import _extension
    
    metadata=dict(n=len(names),workers=args.workers,available_cpus=os.cpu_count(),elapsed_seconds=time.perf_counter()-started,
                  status=summary,legacy_mismatches=mismatches,verify_passive=args.verify_passive,
                  methods=['legacy bin union','all-probe element-density finite-endpoint integral'],
                  offset_policy='same original stencil, equal discrete weights; not Gaussian marginalization',
                  quadrature=['all-probe physical-range Voronoi/trapezoidal weights; no new trials'],
                  files={key:dict(path=str(getattr(args,key).resolve()),sha256=hashlib.sha256(getattr(args,key).read_bytes()).hexdigest()) for key in ['input','baseline','model','obscodes','config']},
                  runtime_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [Path(_extension.__file__),Path(__file__)]})
    args.output.with_suffix('.json').write_text(json.dumps(metadata,indent=2,allow_nan=False))
    return 0 if not mismatches else 1


if __name__=='__main__':
    raise SystemExit(main())
