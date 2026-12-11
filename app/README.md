# COD pipeline app

Web app for the pipeline runs. It shows each run, keeps every run's mapping result in SQL Server (so runs can be compared), and will hold the review workflow.

The pipeline (`scripts/run_pipeline.py`) does the computing and **writes each run straight into the database**. No CSV files are produced:
- While the run goes on, it keeps the run and its steps up to date in `pcodeppl_runs` / `pcodeppl_run_steps`.
- At the end, it writes all results in one transaction (step 8). If that fails, nothing is kept and the run shows status `failed`.
- The run folder `output/runs/<id>/` keeps only the downloads and caches the steps read from disk (`raw/`, `cod_change/`), plus `manifest.json`.

| Part | Stack |
|---|---|
| `backend/` | Flask, Flask-SQLAlchemy, Alembic (Flask-Migrate), SQL Server via pyodbc |
| `frontend/` | Vite, React 19, react-router 7, @tanstack/react-query 5 |

## Setup (PowerShell, from the project root)

```powershell
cd app\backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env       # then fill DB_PASS (or set DATABASE_URL)
```

Create the database once, for example in SSMS or with sqlcmd: `CREATE DATABASE cod_pipeline`. Then create or update the tables:

```powershell
.\.venv\Scripts\flask --app app db upgrade
```

The pipeline venv also needs the database packages, because it imports `app/backend/cod_app` and reads the same `.env`:

```powershell
.\scripts\.venv\Scripts\python -m pip install -r scripts\requirements.txt
```

## Running the pipeline

```powershell
.\scripts\.venv\Scripts\python scripts\run_pipeline.py --reuse-change-table     # -> database
.\scripts\.venv\Scripts\python scripts\run_pipeline.py --dry-run                # compute only, CSV files, no database
.\scripts\.venv\Scripts\python scripts\run_pipeline.py --write-csv              # database + CSV files to look at
```

The pipeline stops before downloading anything if the database cannot be reached or is not migrated.

## COD P-code master table

`pcodeppl_cod_pcode_master` holds every COD unit of every version: the latest from HDX (`cod-ab-<iso3>` XLSX, new P-codes such as `AFG.001.001`) and the older versions from source.coop (old P-codes such as `AF0101`).

```powershell
.\.venv\Scripts\flask --app app cod sync-pcode-master                  # every country
.\.venv\Scripts\flask --app app cod sync-pcode-master --iso3 AFG       # one country (repeatable)
.\.venv\Scripts\flask --app app cod sync-pcode-master --latest-only    # skip the history
```

- `pcode_format`: `ISO3` (new) or `LEGACY` (old). `is_latest_version = 1` marks the current version.
- In `ISO3` rows `srcid` holds the old P-code, so `WHERE iso3 = 'AFG' AND (pcode = 'AF0101' OR srcid = 'AF0101')` returns every version. This does not hold in every country: in 24 of the 114 with history (checked 2026-12-10), more than 5% of the old P-codes are not in `srcid`, among them PAK, EGY, KHM, VNM, POL and DZA. There `srcid` is empty, a local number or a differently padded code.
- `latitude` and `longitude` are not loaded yet.

## Old run folders (CSV)

Runs made before the pipeline wrote to the database are loaded from their CSV files:

```powershell
.\.venv\Scripts\flask --app app cod ingest-run 20261202_132520 [--replace]
.\.venv\Scripts\flask --app app cod ingest-all        # every old run folder not loaded yet
.\.venv\Scripts\flask --app app cod rebuild-diffs     # recompute previous run + stored diffs
.\.venv\Scripts\flask --app app cod rebuild-lines     # replay the SCD2 master tables from the run folders
.\.venv\Scripts\flask --app app cod reset-data --yes  # delete all loaded data (schema stays)
```

Some folders are skipped, with the reason printed: runs without `curated/onegms_distinct_locations.csv`, runs whose distinct table has no mapping columns, and runs whose status is not `ok`.

These commands are for the transition. `rebuild-lines` refuses to run once the database holds runs that exist only in the database, because their history cannot be replayed from files. `reset-data` deletes those runs for good.

## Run locally

```powershell
# API on :8200
cd app\backend; .\.venv\Scripts\flask --app app run -p 8200 --debug
# UI on :5273 (proxies /api to :8200)
cd app\frontend; npm install; npm run dev
```

After `npm run build`, Flask also serves the built UI at http://127.0.0.1:8200.

## API for other systems

`GET /api/hpc/v1/matches` returns HPC severity rows with the OneGMS locations they match: [HPC severity matches API](docs/hpc-matches-api.md). Set `HPC_API_KEY` in `.env` to require a key. The other `/api` endpoints have no authentication, so do not expose them along with this one.

## BDT2 severity page

`/bdt2` fills HPC IC severity into the BDT2 beneficiary-by-location data. The CSV is downloaded from the public BDT2 API (`BDT2_BENEFICIARY_URL`, group `US_Tranche1_2026` by default), kept in memory for 10 minutes and matched on request; nothing is stored. Matching is by exact P-code: BDT2 fund + P-code → OneGMS location of the latest run → its Final suggested P-code (COD) → HPC row with cluster `HNRP` whose plan year is an allocation year of the location's OneGMS lines (the newest such year). The rules are in the project README, [P-code rules](../README.md#p-code-rules). Rows without a severity say why. "Download CSV" returns the BDT2 columns plus the match columns (`backend/cod_app/modules/bdt2/`).

## Tests

```powershell
cd app\backend; .\.venv\Scripts\python -m pytest -q
```

The tests run the migrations on a temporary SQLite database. They load small fake runs both ways: from CSV run folders, and straight from DataFrames as the pipeline does, including a failed write that must leave nothing behind.

## Data model

Every table name has the form `pcodeppl_<source>_<entity>`, grouped by where the data comes from:
- `pcodeppl_onegms_*`: master tables from OneGMS.
- `pcodeppl_cod_*`: master tables from HDX / COD.
- `pcodeppl_hpc_*`: master tables from HPC / JIAF.
- `pcodeppl_run_*`: what each pipeline run produced, and how runs compare.

A future master table goes into the group of its source. The Alembic version table is `pcodeppl_alembic_version`.

| Table | One row per |
|---|---|
| `pcodeppl_onegms_locations` | **Master.** OneGMS line (`LocationBeneficiaryId\|ClusterId`) with every column of the OneGMS extract plus `OneGMS_AdminLevel`, `_PCode`, `_PCode_Upgraded` and `_locationName`. Also holds `iso3` and the finest-level `location_id`. It is versioned over runs (SCD2): a new row is written only when the line changes (`valid_from_run_id` / `valid_to_run_id`). The column map is in `backend/cod_app/modules/locations/onegms_columns.py`. |
| `pcodeppl_onegms_locations_distinct` | distinct OneGMS location, identified by the hash of `extract_onegms_distinct_locations.KEY`. It is stable across runs. |
| `pcodeppl_cod_versions` | **Master.** COD version per country (HDX), with the run in which it was first seen and the run in which its status changed |
| `pcodeppl_cod_pcodes` | **Master.** P-code per country × version × level. Each version is loaded once; the parent P-code comes from HDX `global_pcodes`. |
| `pcodeppl_cod_change_builds`, `pcodeppl_cod_changes` | **Master.** change-table folder and its rows (old version → latest), each loaded once |
| `pcodeppl_hpc_severities` | **Master.** HPC / JIAF severity per plan year × P-code × cluster (`hpc.csv`), versioned over runs (SCD2). The match to OneGMS locations is not stored: it is a join at query time (HPC `Pcode` = the Final suggested P-code (COD) of a location in the run whose COD change is one of the chosen classes, default merge / modified / unchanged / same_as_latest, and the location has OneGMS lines whose allocation year = HPC `plan_year`, whatever the template; `backend/cod_app/modules/hpc/matching.py`) |
| `pcodeppl_runs` | run (`id` = run folder name), with the manifest, parameters, sources, status and counts |
| `pcodeppl_run_steps` | step in the manifest |
| `pcodeppl_run_template_versions` | template (fund × LocationMappedCode × allocation year) × run: the COD version the template was matched to (step 5) |
| `pcodeppl_run_location_results` | location × run: mapping, suggested latest P-code, review reason codes, lines and budget, `result_hash` |
| `pcodeppl_run_location_candidates` | candidate new P-code. These are the `\|`-joined `new_code` / `a_in_b` / … fields, split into rows. |
| `pcodeppl_run_diffs` | location that differs between a run and its previous full run. Holds `{field: [old, new]}`, grouped into mapping, review and usage. Unchanged locations are not stored. |

The SCD2 rules shared by the master tables are in `backend/cod_app/orm/scd2.py`.

**Location identity.** A location is identified by a hash of the `KEY` values. Decimal numbers are normalised before hashing, because run folders write coordinates both as `34.1531947` and as `34.1531947000`.

**Partial runs.** Runs with `--fund` or `--iso3` never become the "previous run" of another run. They are compared only on what they mapped: the funds present in both runs, limited to the `--iso3` countries. In the OneGMS master table, only a `--fund` run can close lines, and only lines of its own funds. A `--iso3` run still extracts every fund, so it updates the whole table.

Review reasons are parsed from the `COD_ManualReview` text into codes, for example `SPLIT_UNRESOLVED` or `LEVEL_MISSING` (see `REASONS` in `backend/cod_app/modules/runs/ingest.py`).

Pages: Runs, Run detail (changes since the previous run, COD updates), Locations (history and OneGMS lines per location), Templates (OneGMS template to COD-version decisions), HPC (current HPC/JIAF severity master data), and COD versions (versions, P-codes and change table per country).

Planned next phases: review queue and decisions (P3); notifications (in-app, Teams, email) and Entra login (P4).
