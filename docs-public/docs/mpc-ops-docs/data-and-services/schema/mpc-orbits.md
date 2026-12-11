# Schema: mpc_orbits

The MPC orbits table contains orbits and orbital related information of minor planets, comets and natural satellites. The table is continuously updated.

!!! warning
    This table should be considered a work in progress.

## Useful information

- The table contains orbits for minor planets, comets and natural satellites. 
- The table is complete for minor planets.
- The table contains comet orbits propagated at the standard epoch. The MPC will provide comet orbits at different epochs in a different table.
- The table doesn't contain the orbit of comet fragments at the moment, but we are in the process of adding them. 
- The table contains some orbits of natural satellites (heliocentric at the moment), but we are working on adding them. 
- Some fields are not fully populated and some fields might not be consistenly populated. We are in the process of fixing these issues. 
- Both packed and unpacked forms are included for primary provisional designations.


| Column | Data type | Description | Nullable |
|--------|-----------|-------------|----------|
| id | integer | PostgreSQL automatically generated identifier for row of data | Not Null |
| created_at | timestamp(6) without time zone | Date and time of initial row insert | |
| updated_at | timestamp(6) without time zone | Date and time of latest row update | |
| packed_primary_provisional_designation | text | Packed primary provisional designation | Not Null |
| unpacked_primary_provisional_designation | text | Unpacked primary provisional designation | Not Null | 
| mpc_orb_jsonb | jsonb | MPC JSON orbit format | Not Null |
| epoch_mjd | double precision | Orbit epoch [TT, MJD] | |
| q | double precision | Perihelion distance [au] | |
| e | double precision | Eccentricity | |
| i | double precision | Inclination [degrees] | |
| argperi | double precision | Argument of pericenter [degrees] | |
| node | double precision | Longitude of ascending node [degrees] | |
| peri_time | double precision | Time of pericenter passage [days] | |
| a | double precision | Semi-major axis [au] | |
| mean_anomaly | double precision | Mean anomaly [degrees] | |
| mean_motion | double precision | Orbital mean motion [degrees/day] | |
| period | double precision | Orbital period [days] | |
| q_unc | double precision | 1-sigma uncertainty in perihelion distance | |
| e_unc | double precision | 1-sigma uncertainty in eccentricity | |
| i_unc | double precision | 1-sigma uncertainty in inclination | |
| argperi_unc | double precision | 1-sigma uncertainty in argument of pericenter | |
| node_unc | double precision | 1-sigma uncertainty in longitude of ascending node | |
| peri_time_unc | double precision | 1-sigma uncertainty in pericenter passage time | |
| a_unc | double precision | 1-sigma uncertainty in semi-major axis | |
| mean_anomaly_unc | double precision | 1-sigma uncertainty in mean anomaly | |
| mean_motion_unc | double precision | 1-sigma uncertainty in mean motion | |
| period_unc | double precision | 1-sigma uncertainty in period | |
| h | double precision | Absolute magnitude | |
| g | double precision | Slope parameter | |
| a1 | double precision | A1 non-gravitational acceleration for comets [10^(-10) au/d^2] | |
| srp | double precision | Solar radiation pressure [m^2/ton] | |
| a2 | double precision | A2 non-gravitational acceleration for comets [10^(-10) au/d^2] | |
| yarkovsky | double precision | A2 Yarkovsky acceleration [10^(-10) au/d^2] | |
| a3 | double precision | A3 non-gravitational acceleration for comets [10^(-10) au/d^2] | |
| dt | double precision | DeltaT non-gravitational acceleration [days] | |
| a1_unc | double precision | 1-sigma uncertainty in A1 | |
| srp_unc | double precision | 1-sigma uncertainty in solar radiation pressure |
| a2_unc | double precision | 1-sigma uncertainty in A2 | |
| yarkovsky_unc | double precision | 1-sigma uncertainty in Yarkovsky | |
| a3_unc | double precision | 1-sigma uncertainty in A3 | |
| dt_unc | double precision | 1-sigma uncertainty in DeltaT | |
| earth_moid | double precision | MOID with Earth [au] | |
| arc_length_total | double precision | Arc length of all observations | |
| arc_length_sel | double precision | Arc length of selected observations | |
| nobs_total | integer | Total number of observations | |
| nobs_total_sel | integer | Total number of observations used by fit | |
| nopp | integer | Number of oppositions | |
| u_param | integer | U parameter | |
| normalized_rms | double precision | Normalized post-fit RMS | |
| not_normalized_rms | double precision | Not normalized post-fit RMS [arcseconds] | |
| fitting_datetime | timestamp(6) without time zone | Date and time when orbital fit was performed | |
| orbit_type_int | integer | Orbit classification | |
---


[Back to schema overview](../replicated-tables-schema.md)
