# TESS spacecraft position from JPL Horizons

`3176.txt` is a live response recorded on 2026-12-12 from
[JPL Horizons](https://ssd.jpl.nasa.gov/api/horizons.api?format=text&COMMAND=%27-95%27&CENTER=%27500%40399%27&MAKE_EPHEM=YES&EPHEM_TYPE=VECTORS&REF_PLANE=FRAME&OUT_UNITS=KM-S&REF_SYSTEM=ICRF&VEC_CORR=NONE&TIME_TYPE=UT&TLIST=%272458341.760210035%27&TLIST_TYPE=JD&OBJ_DATA=NO&CSV_FORMAT=YES&VEC_TABLE=1).
Only trailing whitespace was removed. The request asks for TESS relative to the
centre of Earth at a single UTC epoch. The coordinates are geometric ICRF
positions in kilometres.

The reported position in the test comes from the public
[MPC observations API](https://data.minorplanetcenter.net/api/get-obs).
Request `{"desigs":["3176"],"output_format":["ADES_DF"]}` by GET with a JSON body.
Select C57 observation `LWhAu54w0000EhPb0100001TX` of (3176) Paolicchi at
`2018-08-11T06:14:42.147Z`. The comparison uses this reported time.
It does not check the exposure time or the presence of the asteroid.

Tests change individual fields in memory to simulate malformed data, a
different epoch or frame, and a service outage. The stored response is real.
