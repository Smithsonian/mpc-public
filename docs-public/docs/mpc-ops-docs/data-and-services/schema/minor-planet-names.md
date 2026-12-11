# Schema: minor_planet_names

The minor planet names table contains the names, unpacked permanent designations (numbers), publication references, discoverer lists in JSON format, and citations, when available, for named minor planets. The table is kept up to date with bulletins issued by the [Small Body Nomenclature Working Group (WGSBN)](https://www.wgsbn-iau.org/).

| Column | Data type | Description | Nullable |
|--------|-----------|-------------|----------|
| id | integer | PostgreSQL automatically generated identifier for row of data | Not Null |
| created_at | timestamp(6) without time zone | Date and time of initial row insert | |
| updated_at | timestamp(6) without time zone | Date and time of latest row update | |
| mp_number | text | Unpacked permanent designation (e.g. 101955) | Not Null |
| name | text | Minor planet name (UTF-8) | Not Null |
| reference | text | Publication references to WGSBN or MPC | Not Null |
| citation | text | Citation associated with the name | |
| discoverers | json | List of discoverers in JSON format | |
---

[Back to schema overview](../replicated-tables-schema.md)
