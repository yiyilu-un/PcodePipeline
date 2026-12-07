# COD pipeline app

Web app for the pipeline runs. It shows each run, keeps every run's mapping result in SQL Server (so runs can be compared), and will hold the review workflow.

The pipeline (`scripts/run_pipeline.py`) still does the computing. The app only loads finished runs, using `flask cod ingest-run`.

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

Create the database once, for example in SSMS or with sqlcmd: `CREATE DATABASE cod_pipeline`. Then run:

```powershell
.\.venv\Scripts\flask --app app db upgrade            # create / update the cod_* tables
.\.venv\Scripts\flask --app app cod ingest-run        # load output/latest_run.txt
.\.venv\Scripts\flask --app app cod ingest-run 20261202_132520 --replace
.\.venv\Scripts\flask --app app cod ingest-all        # every run folder not loaded yet
.\.venv\Scripts\flask --app app cod rebuild-diffs     # recompute previous run + stored diffs
.\.venv\Scripts\flask --app app cod rebuild-lines     # replay the OneGMS line history in run order
.\.venv\Scripts\flask --app app cod reset-data --yes  # delete all ingested data (schema stays)
```

Runs older than the current pipeline format are skipped and the reason is printed. These are runs without `curated/onegms_distinct_locations.csv`, or whose distinct table has no mapping columns. Runs with status `running` are skipped too.

Use `scripts\run_pipeline.py --publish-db` to run the pipeline and load the run in one go.

## Run locally

```powershell
# API on :8200
cd app\backend; .\.venv\Scripts\flask --app app run -p 8200 --debug
# UI on :5273 (proxies /api to :8200)
cd app\frontend; npm install; npm run dev
```

After `npm run build`, Flask also serves the built UI at http://127.0.0.1:8200.

## Tests

```powershell
cd app\backend; .\.venv\Scripts\python -m pytest -q
```

The tests run the migrations on a temporary SQLite database and ingest two small fake runs.

## Data model

| Table | One row per |
|---|---|
| `cod_run` | ingested run (`id` = run folder name), with the manifest, parameters, sources and counts |
| `cod_run_step` | step in the manifest |
| `cod_location` | distinct OneGMS location, identified by the hash of `extract_onegms_distinct_locations.KEY`. It is stable across runs. |
| `cod_location_result` | location × run: mapping, suggested latest P-code, review reason codes, lines and budget, `result_hash` |
| `cod_location_candidate` | candidate new P-code. These are the `\|`-joined `new_code` / `a_in_b` / … fields, split into rows. |
| `cod_run_diff` | location that differs between a run and its previous full run. Holds `{field: [old, new]}`, grouped into mapping, review and usage. Unchanged locations are not stored. |
| `cod_line` | OneGMS line (`LocationBeneficiaryId\|ClusterId`) version, stored as SCD2. A new row is written only when the line changes (`valid_from_run_id` / `valid_to_run_id`). |
| `cod_version` | COD version per country (HDX), with the run in which it was first seen and the run in which its status changed |
| `cod_pcode` | P-code per country × version × level. Each version is loaded once; the parent P-code comes from HDX `global_pcodes`. |
| `cod_change_build`, `cod_change` | change-table folder and its rows (old version → latest), each loaded once |

**Location identity.** A location is identified by a hash of the `KEY` values. Decimal numbers are normalised before hashing, because run folders write coordinates both as `34.1531947` and as `34.1531947000`.

**Partial runs.** Runs with `--fund` or `--iso3` never become the "previous run" of another run. They are compared only on what they mapped: the funds present in both runs, limited to the `--iso3` countries.

Review reasons are parsed from the `COD_ManualReview` text into codes, for example `SPLIT_UNRESOLVED` or `LEVEL_MISSING` (see `REASONS` in `backend/cod_app/modules/runs/ingest.py`).

Pages: Runs, Run detail (changes since the previous run, COD updates), Compare (any two runs), Locations (history and OneGMS lines per location), and COD versions (versions, P-codes and change table per country).

Planned next phases: review queue and decisions (P3); notifications (in-app, Teams, email) and Entra login (P4).
