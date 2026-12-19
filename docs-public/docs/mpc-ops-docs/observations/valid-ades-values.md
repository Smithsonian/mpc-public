# Valid ADES Field Values

The tables below list all values accepted by the MPC for key fields in ADES (Astrometric Data Exchange Standard) submissions. Use of an unlisted value in any of these fields will cause a batch to be rejected.

In the tables, deprecated values are formatted with *italics* or with an accompanying boolean column indicating deprecation status. These values are accepted for historical data but should not be used in new submissions unless specifically noted.


## mode (Instrumentation Type)

[//]: # (TODO: Is there a db table for this list? If so, produce this markdown and the JSON from that table.)

| mode | Description |
|------|-------------|
| CCD | Charge-Coupled Device |
| CMO | Complementary Metal Oxide Semiconductor (CMOS) |
| VID | Video frames |
| TDI | Time-delay Integration CCD |
| OCC | Occultation |
| *PHO* | *Photographic* |
| *ENC* | *Encoder* |
| *PMT* | *Photo-Multiplier Tube* |
| *MIC* | *Micrometer* |
| *MER* | *Meridian/Transit Circle* |
| *UNK* | *Unknown* |

A JSON representation of this table is available [here](static/mode-instrumentation-types.json).

## astCat / photCat (Star Catalogs)

--8<-- "docs/mpc-ops-docs/observations/static/catalog-codes.md"

To request the addition of a new catalog, submit a [Helpdesk ticket](https://mpc-service.atlassian.net/servicedesk/customer/portals).

## band (Photometric Passbands)

--8<-- "docs/mpc-ops-docs/observations/static/mag-band.md"

## notes (Observing Notes)

Up to six notes may be included on a single observation.

--8<-- "docs/mpc-ops-docs/observations/static/observation-notes.md"

## photMod (Photometric Model)

| photMod | Description |
|---------|-------------|
| HG | HG model |
| H | HG model, assumed G |
| HG1G2 | HG1G2 model |
| HG12 | HG1,2 model |
| NEATM | NEA Thermal Model |
| FRM | Fast Rotator Model |

A JSON representation of this table is available [here](./static/photometric-models.json).

## subFmt (Submission Format)

| subFmt | Description |
|--------|-------------|
| PRE | Pre-MPC |
| M47 | MPC1947 |
| M92 | MPC1992 |
| A17 | ADES version 2017 |
| A22 | ADES version 2022 |


## sys (Coordinate Frame)

| sys | Description |
|-----|-------------|
| WGS84 | Geodetic reference ellipsoid |
| ITRF | Cylindrical |
| IAU | IAU planetary cartographic model for bodies other than Earth |
| ICRF_AU | Cartesian (AU) |
| ICRF_KM | Cartesian (km) |
