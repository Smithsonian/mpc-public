"""Match original discovery aliases to principal orbits using local MPC IDs.

mpc_ids.json maps a principal (number or provisional designation) to aliases.
Only original, eligible provisional discovery designations are labeling targets.
Principal numbers acquired after discovery are allowed as orbit lookup keys.
"""
import csv,hashlib,json,math,re
from collections import Counter,defaultdict
from pathlib import Path
import argparse
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--workdir',type=Path,required=True);p.add_argument('--identifications',type=Path,required=True);p.add_argument('--catalog',type=Path,required=True);args=p.parse_args()
root=args.workdir;ids_path=args.identifications;orb_path=args.catalog
with (root/'iau_designations.csv').open() as f:names=[r['iau_desig'] for r in csv.DictReader(f)]
def key(s):
 s=''.join(s.split()).upper()
 if re.fullmatch(r'\(\d+\)',s):s=s[1:-1]
 return str(int(s)) if s.isdigit() else s
wanted={key(n) for n in names}
raw_ids=ids_path.read_bytes();mapping=json.loads(raw_ids);ids_hash=hashlib.sha256(raw_ids).hexdigest();del raw_ids
canonical={};conflicts=set();groups={}
for principal,aliases in mapping.items():
 p=key(principal)
 hits=wanted.intersection(key(a) for a in [principal]+aliases)
 if not hits:continue
 groups[p]=[principal]+aliases
 for alias in hits:
  if alias in canonical and canonical[alias]!=p:conflicts.add(alias)
  canonical[alias]=p
for alias in wanted:
 canonical.setdefault(alias,alias)
lookup=defaultdict(set)
for principal,aliases in groups.items():
 for alias in aliases:lookup[key(alias)].add(principal)
for alias in wanted:lookup[alias].add(canonical[alias])
del mapping
orbits=defaultdict(dict);started=False;hash_orb=hashlib.sha256()
base62='0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
with orb_path.open('rb') as f:
 for raw in f:
  hash_orb.update(raw);line=raw.decode('ascii');s=line.strip()
  if not started:started=len(s)>=10 and set(s)=={'-'};continue
  if not s:continue
  identifier=line[:7].strip();readable=line[166:194].strip();aliases={readable}
  m=re.match(r'^\((\d+)\)\s*(.*)$',readable)
  if m:aliases.update(m.groups())
  if len(identifier)==5:
   try:
    if identifier[0]=='~':
     n=0
     for c in identifier[1:]:n=n*62+base62.index(c)
     n+=620000
    else:n=base62.index(identifier[0])*10000+int(identifier[1:])
    aliases.add(str(n))
   except ValueError:pass
  normalized={key(a) for a in aliases if a}
  hits=set().union(*(lookup.get(a,set()) for a in normalized))
  if not hits:continue
  try:
   e=float(line[70:79]);a=float(line[92:103]);q=a*(1-e)
   if not(math.isfinite(q) and a>0 and 0<=e<1 and q>0):continue
  except ValueError:continue
  for principal in hits:
   rank=0 if principal in normalized else 1
   orbits[principal][identifier]=(rank,q)
if not started:raise ValueError('Missing MPCORB header separator')
labels=[];audit=[]
for name in names:
 k=key(name);principal=canonical[k];record=dict(iau_desig=name,principal=principal,
     identification_matched=k in groups or principal in groups,status=None,catalog_id=None,q_au=None,is_neo=None)
 if k in conflicts:record['status']='ambiguous_identification'
 elif '/' in principal or re.fullmatch(r'\d+[PDIC]',principal):record['status']='excluded_non_asteroid'
 elif not orbits.get(principal):record['status']='principal_orbit_not_in_snapshot'
 else:
  candidates=orbits[principal];best=min(v[0] for v in candidates.values())
  candidates={ident:v for ident,v in candidates.items() if v[0]==best}
  if len(candidates)!=1:record['status']='multiple_snapshot_orbits_for_identity'
  else:
   identifier,(_,q)=next(iter(candidates.items()));label=int(q<1.3)
   record.update(status='resolved',catalog_id=identifier,q_au=q,is_neo=label)
   labels.append(dict(iau_desig=name,is_neo=label,q_au=repr(q),catalog_id=identifier))
 audit.append(record)
with (root/'orbit_labels.csv').open('w',newline='') as f:
 writer=csv.DictWriter(f,fieldnames=['iau_desig','is_neo','q_au','catalog_id']);writer.writeheader();writer.writerows(labels)
with (root/'unmatched_designations.csv').open('w',newline='') as f:
 writer=csv.writer(f);writer.writerow(['iau_desig','principal','reason'])
 for row in audit:
  if row['status']!='resolved':writer.writerow([row['iau_desig'],row['principal'],row['status']])
(root/'identification_audit_local.json').write_text(json.dumps(audit,indent=2))
meta=dict(identification_file=str(ids_path),identification_sha256=ids_hash,
 catalog=str(orb_path),catalog_sha256=hash_orb.hexdigest(),requested=len(names),
 label_counts=dict(Counter(r['is_neo'] for r in labels)),
 status_counts=dict(Counter(r['status'] for r in audit)),
 identified_aliases=sum(row['principal']!=key(row['iau_desig']) for row in audit if row['status']=='resolved'),
 definition='NEO iff q=a*(1-e)<1.3 AU; H not needed for truth labels')
(root/'label_metadata.json').write_text(json.dumps(meta,indent=2));print(json.dumps(meta,indent=2))
