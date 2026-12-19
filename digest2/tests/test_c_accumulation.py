"""Independent checks of the passive C observer and its endpoint measure."""
import csv
import ctypes
import numpy as np
import pytest
from digest2 import _extension as ext
from digest2.core import Digest2
from digest2.population import _volume_scale,write_model_csv,QPART,EPART,IPART,HPART

SHAPE=(29,8,11,18)
@pytest.fixture
def context(tmp_path):
    all_ss=np.full(SHAPE,100.);known=np.full(SHAPE,30.)
    classes=np.zeros((15,)+SHAPE);known_classes=classes.copy()
    classes[1,np.asarray(QPART)<=1.3]=all_ss[np.asarray(QPART)<=1.3]
    known_classes[1,np.asarray(QPART)<=1.3]=known[np.asarray(QPART)<=1.3]
    unk,unk_classes=_volume_scale(all_ss,known,classes,known_classes)
    model=tmp_path/'model.csv';write_model_csv(str(model),all_ss,unk,classes,unk_classes)
    sites=tmp_path/'sites';sites.write_text('Code  Long.   cos      sin\n500   0.0000 0.000000 0.000000 Geocenter\n')
    config=tmp_path/'config';config.write_text('repeatable\n')
    with Digest2(model_path=str(model),obscodes_path=str(sites),config_path=str(config)) as ctx:yield ctx


def observations():
    return [(60000+dt,np.radians(120-.2*dt),np.radians(10+.03*dt),20.,500,0.,0.) for dt in (0.,.01,.02)]


def test_observer_and_weights_leave_trials_and_legacy_scores_identical(context):
    obs=observations();base=ext.score(obs,[1]);passive=ext.score_accumulation(obs,0,0);active=ext.score_accumulation(obs,0,1)
    for key in ['raw_scores','noid_scores']:
        assert base[key]==passive[key]==active[key]
    for key in ['fingerprint','angle_nodes','accepted_nodes','angle_leaves','distance_nodes','distance_leaves']:
        assert passive[key]==active[key]
    assert passive['voronoi_evidence'] == [0.] * 4
    assert active['voronoi_distance_width'] == pytest.approx(99.95, abs=1e-10)
    assert active['voronoi_range_partition_error'] < 1e-12
    assert np.isfinite(active['voronoi_evidence']).all()
    assert sum(active['voronoi_evidence']) > 0
    np.testing.assert_allclose(active['voronoi_evidence'][2:4],
                               .7 * np.array(active['voronoi_evidence'][0:2]), rtol=2e-14)


def test_trace_reconstructs_weights_and_nested_partitions(context,tmp_path):
    path=tmp_path/'trace.csv';score=ext.score_accumulation(observations(),0,1,str(path))
    fields = ['density_all_neo', 'density_all_other', 'density_unk_neo', 'density_unk_other']
    sums = np.zeros(4)
    widths = 0.
    with path.open() as f:
        for row in csv.DictReader(f):
            width = float(row['rho_high']) - float(row['rho_low'])
            assert width >= 0
            if row['kind'] == 'rho0_segment':
                sums += np.array([float(row[k]) for k in fields])
                widths += width
    np.testing.assert_allclose(sums, score['voronoi_evidence'], rtol=2e-14)
    assert widths == pytest.approx(99.95, abs=1e-10)


def test_zero_error_stencil_is_one_unchanged_hypothesis(context):
    ext.configure(obserr=0.,site_errors={'500':0.})
    base=ext.score(observations(),[1]);active=ext.score_accumulation(observations())
    assert base['raw_scores']==active['raw_scores']
    assert active['voronoi_distance_width']==pytest.approx(99.95)


def test_scale_recovers_density_from_independent_cell_volume(context, tmp_path):
    lib=ctypes.CDLL(ext.__file__);f=lib.d2_density_scale;f.argtypes=[ctypes.c_int]*4;f.restype=ctypes.c_double
    from digest2.population import read_model_csv
    stored = read_model_csv(str(tmp_path / 'model.csv'))['all_ss']
    for iq,ie,ii,ih in [(0,0,0,0),(7,4,5,12),(28,7,10,17)]:
        q0=QPART[iq-1] if iq else 0;e0=EPART[ie-1] if ie else 0
        i0=IPART[ii-1] if ii else 0;h0=HPART[ih-1] if ih else 0
        dq=QPART[iq]-q0;de=EPART[ie]-e0;di=IPART[ii]-i0;dh=HPART[ih]-h0
        # Use the actual serialized Python model built from known input counts,
        # rather than duplicating the C pseudo-volume formula in this test.
        density = stored[iq,ie,ii,ih] * f(iq,ie,ii,ih)
        assert density == pytest.approx(100/(dq*de*np.radians(di)*dh), rel=1e-8)


def elements(r,v):
    """Independent classical-elements map, away from circular/planar singularities."""
    mu=.01720209895**2;rr=np.linalg.norm(r);h=np.cross(r,v);hn=np.linalg.norm(h);node=np.cross([0,0,1],h);nn=np.linalg.norm(node)
    ev=np.cross(v,h)/mu-r/rr;e=np.linalg.norm(ev);a=1/(2/rr-np.dot(v,v)/mu);inc=np.arccos(h[2]/hn)
    longitude=np.arctan2(node[1],node[0]);peri=np.arctan2(np.dot(np.cross(node,ev),h)/(nn*e*hn),np.dot(node,ev)/(nn*e))
    E=np.arctan2(np.dot(r,v)/np.sqrt(mu*a),1-rr/a);M=E-e*np.sin(E)
    return np.array([a*(1-e),e,inc,longitude,peri,M])


def test_endpoint_measure_against_independent_full_six_dimensional_determinant():
    lib=ctypes.CDLL(ext.__file__);f=lib.d2_endpoint_measure;f.argtypes=[ctypes.c_double]*8;f.restype=ctypes.c_double
    R0=np.array([1.,0.,0.]);R1=np.array([np.cos(.017),np.sin(.017),0.]);dt=1.
    r=np.array([1.5,1.,.2]);v=np.array([-.010,.012,.002]);w0=r-R0;w1=r+dt*v-R1
    rho0=np.linalg.norm(w0);rho1=np.linalg.norm(w1);u0=w0/rho0;u1=w1/rho1;bvec=r-R1;b=np.linalg.norm(bvec);tz=np.arccos(np.dot(bvec,u1)/b)
    angle=np.arctan2(rho1*np.sin(tz),b-rho1*np.cos(tz))
    x=np.array([np.arctan2(u0[1],u0[0]),np.arcsin(u0[2]),np.arctan2(u1[1],u1[0]),np.arcsin(u1[2]),rho0,angle])
    def evaluate(z):
        a0,d0,a1,d1,rho,an=z
        u=np.array([np.cos(a0)*np.cos(d0),np.sin(a0)*np.cos(d0),np.sin(d0)])
        u2=np.array([np.cos(a1)*np.cos(d1),np.sin(a1)*np.cos(d1),np.sin(d1)])
        p=R0+rho*u;bv=p-R1;bn=np.linalg.norm(bv);zz=np.arccos(np.clip(np.dot(bv,u2)/bn,-1,1));rho2=bn*np.sin(an)/np.sin(an+zz)
        return elements(p,(R1+rho2*u2-p)/dt)
    derivatives=[]
    for j in range(6):
        step=1e-6 if j<4 else 1e-5;delta=np.zeros(6);delta[j]=step
        d=evaluate(x+delta)-evaluate(x-delta);d[3:]=(d[3:]+np.pi)%(2*np.pi)-np.pi;derivatives.append(d/(2*step))
    determinant=abs(np.linalg.det(np.array(derivatives).T));q,e,inc,*_=elements(r,v);a=q/(1-e)
    want=determinant*.01720209895**3*dt**3/(2*np.cos(x[1])*np.cos(x[3]))
    got=f(rho0,rho1,b,tz,angle,a,e,inc)
    assert got==pytest.approx(want,rel=3e-4)
    # The second-range derivative is checked separately, without an orbit map.
    h=1e-6;numeric=b*(np.sin(angle+h)/np.sin(angle+h+tz)-np.sin(angle-h)/np.sin(angle-h+tz))/(2*h)
    analytic=b*np.sin(tz)/np.sin(angle+tz)**2
    assert analytic==pytest.approx(numeric,rel=1e-6)


def test_bad_input_and_trace_path(context,tmp_path):
    with pytest.raises(ValueError):ext.score_accumulation([])
    with pytest.raises(OSError):ext.score_accumulation(observations(),0,1,str(tmp_path/'absent'/'trace.csv'))
    assert ext.score(observations(),[1])['raw_scores'][1]>=0


def test_empty_domain_keeps_zero_evidence_separate_from_legacy_fallback(context):
    obs=[(60000.,0.,.1,20.,500,0.,0.),(60000.00001,.1,.1,20.,500,0.,0.)]
    result=ext.score_accumulation(obs)
    assert result['voronoi_evidence']==[0.]*4
    assert result['raw_scores'][1]==100.
    assert result['noid_scores'][1]==100.
    assert result['voronoi_distance_width']==pytest.approx(99.95)


def test_accumulation_headers_are_c99_in_both_include_orders(tmp_path):
    import shutil
    import subprocess
    from pathlib import Path
    compiler = shutil.which('cc')
    if compiler is None:
        pytest.skip('C compiler unavailable')
    include = Path(__file__).resolve().parents[1] / 'digest2'
    for order in [('digest2.h', 'd2accum.h'), ('d2accum.h', 'digest2.h')]:
        source = tmp_path / 'headers.c'
        # Production translation units include stdio before these internal headers.
        source.write_text('#include <stdio.h>\n' +
                          ''.join(f'#include "{name}"\n' for name in order))
        # Match the extension build: header-order checks do not need libxml2 or regex.
        # Existing f() declarations are legal C99; this checks the new typedefs.
        result = subprocess.run([compiler, '-std=c99', '-pedantic-errors', '-Wno-strict-prototypes',
                                 '-DD2_NO_LIBXML', '-DD2_NO_REGEX',
                                 '-fsyntax-only', '-I', str(include), str(source)],
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
