-- Run in ONE psql session. Permanent tables are read only.
\set ON_ERROR_STOP on
BEGIN;
CREATE TEMP TABLE orbit_labels (
    iau_desig text PRIMARY KEY,
    is_neo integer NOT NULL CHECK (is_neo IN (0,1)),
    q_au double precision NOT NULL,
    catalog_id text NOT NULL
) ON COMMIT DROP;
\copy orbit_labels FROM './orbit_labels.csv' WITH (FORMAT csv, HEADER true)
ANALYZE orbit_labels;

-- Keep every observation from an eligible discovery-marked tracklet, not just
-- the observation carrying '*'. Arrival time uses ALL rows of that tracklet.
CREATE TEMP TABLE selected_discovery ON COMMIT DROP AS
WITH marked AS (
    SELECT DISTINCT desig, trkid
    FROM neocp_obs_archive
    WHERE substring(obs80 FROM 13 FOR 1) = '*'
), received AS (
    SELECT m.desig, m.trkid,
           min(a.created_at) AS first_received,
           min(a.id) AS first_id
    FROM marked m
    JOIN neocp_obs_archive a
      ON a.desig = m.desig AND a.trkid = m.trkid
    GROUP BY m.desig, m.trkid
)
SELECT DISTINCT ON (desig)
       desig, trkid, first_received, first_id
FROM received
ORDER BY desig, first_received NULLS LAST, first_id, trkid;

CREATE INDEX ON selected_discovery (desig);
ANALYZE selected_discovery;

CREATE TEMP TABLE eligible_identities ON COMMIT DROP AS
    SELECT desig, min(btrim(iau_desig)) AS iau_desig
    FROM neocp_prev_des
    WHERE nullif(btrim(iau_desig), '') IS NOT NULL
    GROUP BY desig
    -- Some historical trkSubs were reused for different objects. Do not guess.
    HAVING count(DISTINCT btrim(iau_desig)) = 1
       -- Only unambiguous asteroidal provisional designations qualify.
       AND min(btrim(iau_desig)) ~ '^[0-9]{4}[[:space:]]+[A-Z]{2}[0-9]*$'
;
CREATE UNIQUE INDEX ON eligible_identities (desig);
ANALYZE eligible_identities;

CREATE TEMP TABLE labeled_discovery ON COMMIT DROP AS
WITH classified AS (
    SELECT d.*, m.iau_desig, l.is_neo, l.q_au, l.catalog_id,
           l.is_neo::text || right(d.trkid, 6) AS new_desig
    FROM selected_discovery d
    JOIN eligible_identities m ON m.desig = d.desig
    JOIN orbit_labels l ON l.iau_desig = m.iau_desig
    WHERE length(d.trkid) >= 6
      AND right(d.trkid, 6) ~ '^[A-Za-z0-9]{6}$'
)
SELECT c.*, count(*) OVER (PARTITION BY new_desig) AS new_desig_count
FROM classified c;
CREATE INDEX ON labeled_discovery (desig,trkid);
ANALYZE labeled_discovery;

\copy (SELECT DISTINCT m.iau_desig FROM selected_discovery d JOIN eligible_identities m ON m.desig=d.desig LEFT JOIN orbit_labels l ON l.iau_desig=m.iau_desig WHERE l.iau_desig IS NULL ORDER BY 1) TO './discovery_unmatched_designations.csv' WITH (FORMAT csv, HEADER true)

-- Exclude a whole tracklet if ANY row would not remain a valid 80-column line.
-- Collisions from truncation are also excluded as complete tracklets.
CREATE TEMP VIEW export_discovery_rows AS
SELECT d.desig AS original_desig, d.trkid, d.iau_desig,
       d.is_neo, d.q_au, d.catalog_id, d.new_desig, d.first_received,
       a.id AS observation_id, a.created_at AS observation_received,
       a.obs80 AS original_obs80,
       repeat(' ',5) || d.new_desig || substring(a.obs80 FROM 13) AS labeled_obs80
FROM labeled_discovery d
JOIN neocp_obs_archive a ON a.desig = d.desig AND a.trkid = d.trkid
WHERE d.new_desig_count = 1
  AND NOT EXISTS (
      SELECT 1 FROM neocp_obs_archive bad
      WHERE bad.desig=d.desig AND bad.trkid=d.trkid
        AND (length(bad.obs80) <> 80 OR bad.obs80 ~ E'[\r\n\t]')
  );

-- Retain all classifiable archive records, including paired S/s satellite
-- records, in a separate CSV. The ground-based .obs export below is restricted
-- to exact 80-column records because the experimental scorer cannot handle
-- satellites yet. These exclusions are recorded, not silently discarded.
\copy (SELECT d.*,a.id AS observation_id,a.obs80 AS original_obs80,a.created_at AS observation_received FROM labeled_discovery d JOIN neocp_obs_archive a ON a.desig=d.desig AND a.trkid=d.trkid WHERE d.new_desig_count=1 ORDER BY d.first_received,d.desig,a.id) TO './discovery_archive_all.csv' WITH (FORMAT csv, HEADER true)

-- Raw, unaligned SELECT preserves spaces and literal MPC80 characters.
-- Do not export the .obs as ordinary CSV, which may quote/escape records.
\pset format unaligned
\pset tuples_only on
\o ./discovery_labeled.obs
SELECT labeled_obs80
FROM export_discovery_rows
ORDER BY first_received NULLS LAST, original_desig, trkid,
         substring(original_obs80 FROM 16 FOR 17), observation_id;
\o
\pset tuples_only off
\pset format aligned

\copy (SELECT * FROM export_discovery_rows ORDER BY first_received NULLS LAST, original_desig, trkid, substring(original_obs80 FROM 16 FOR 17), observation_id) TO './discovery_audit.csv' WITH (FORMAT csv, HEADER true)
\copy (SELECT * FROM labeled_discovery WHERE new_desig_count > 1 ORDER BY new_desig) TO './designation_collisions.csv' WITH (FORMAT csv, HEADER true)
\copy (SELECT d.* FROM selected_discovery d WHERE NOT EXISTS (SELECT 1 FROM labeled_discovery l WHERE l.desig=d.desig)) TO './unlabeled_discovery.csv' WITH (FORMAT csv, HEADER true)
\copy (SELECT d.desig,d.trkid,d.iau_desig,min(length(a.obs80)) AS min_length,max(length(a.obs80)) AS max_length FROM labeled_discovery d JOIN neocp_obs_archive a ON a.desig=d.desig AND a.trkid=d.trkid GROUP BY d.desig,d.trkid,d.iau_desig HAVING bool_or(length(a.obs80) <> 80 OR a.obs80 ~ E'[\r\n\t]')) TO './invalid_format_tracklets.csv' WITH (FORMAT csv, HEADER true)
SELECT (SELECT count(*) FROM selected_discovery) AS discovery_tracklets,
       (SELECT count(*) FROM labeled_discovery) AS classifiable_tracklets,
       count(DISTINCT (original_desig,trkid)) AS exported_tracklets,
       count(DISTINCT (original_desig,trkid)) FILTER (WHERE is_neo=1) AS neo_tracklets,
       count(DISTINCT (original_desig,trkid)) FILTER (WHERE is_neo=0) AS non_neo_tracklets,
       count(*) AS observations
FROM export_discovery_rows;
SELECT count(*) AS tracklets_with_colliding_names
FROM labeled_discovery WHERE new_desig_count > 1;
ROLLBACK; -- Discard all temporary tables; permanent tables were never changed.
