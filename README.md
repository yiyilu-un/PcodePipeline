# COD pipeline

Scripts that (1) inspect historical COD-AB (Common Operational Datasets – Administrative Boundaries) versions, (2) build old-to-new P-code change tables between COD versions, and (3) map OneGMS location P-codes to the **latest** COD version.

> All results are **candidate** mappings from default thresholds. They are not validated by the COD team.

## Folder layout

| Path | Content |
|---|---|
| `scripts/` | Python scripts (`run_pipeline.py` is the entry point) and the virtual environment `scripts/.venv` |
| `scripts/legacy/` | Older and exploratory scripts, not part of the pipeline |
| `output/runs/<ts>/` | Run folders kept with `--keep-files`, `--write-csv` or `--dry-run` (raw, staged, curated, manifest). By default a run works in a temporary folder that is deleted at the end: the database is the only store. |
| `scripts/.env` | CBPF API credentials (keys `username`, `passward`). Not committed |
| `data/` | Cached HDX zips (`global_admin_boundaries_matched_historic/latest.gdb.zip`), downloaded by `reference.py` |
| `output/` | All generated files |
| `source/` | Local source files (e.g. AFG changelog/geojson) |
| `global_admin_boundaries_original_historic.gdb` | Local historic GDB used by `analyze_historical_cod.py` / `gpd.py` |

Large data files (`*.csv`, `*.zip`, `*.xlsx`, `*.gdb`, …) and `output/` are git-ignored.

## Setup

Run from the project root, in PowerShell:

```powershell
cd "C:\Users\LU04\OneDrive - United Nations\work\BDT2\COD pipeline"
.\scripts\.venv\Scripts\Activate.ps1
```

The venv already contains `pandas`, `geopandas`, `pyogrio`, `shapely`, `duckdb`, `openpyxl` and `topo-tools` (needed by the change-table builder). If the venv is missing:

```powershell
python -m venv scripts\.venv
.\scripts\.venv\Scripts\Activate.ps1
pip install pandas geopandas pyogrio shapely openpyxl duckdb topo-tools
```

For the OneGMS step, create `scripts/.env`:

```
username=<CBPF API user>
passward=<CBPF API password>
```

(or set `CBPF_USERNAME` / `CBPF_PASSWORD`). The plain `username` environment variable is not read, because it collides with the Windows `USERNAME`.

## Main workflow (OneGMS P-codes → latest COD)

One command runs everything after the change table (Step 1, updated separately):

```powershell
python scripts\run_pipeline.py                  # all funds, all countries
python scripts\run_pipeline.py --fund MLI86     # one fund
python scripts\run_pipeline.py --iso3 MLI BFA   # map only these countries in the last step (test)
python scripts\run_pipeline.py --refresh-pcodes # re-download COD P-codes from source.coop
python scripts\run_pipeline.py --no-download-pcodes  # never download P-codes from source.coop
python scripts\run_pipeline.py --only-compare-with-latest 0  # change table (step 3c): every older -> every newer version (default 1: every version -> latest)
python scripts\run_pipeline.py --reuse-change-table  # use the newest output/cod_change_<ts>/ instead of building; its pairs are stored in the database
python scripts\run_pipeline.py --reuse-change-table output\runs\<ts>\cod_change  # ... or this change table (folder, cod_change_master.csv or .parquet)
python scripts\run_pipeline.py --dry-run        # compute only: nothing written to the database; the tables below as CSV
python scripts\run_pipeline.py --write-csv      # database + the tables below as CSV, to look at them
```

**Results go straight into the app database** (`app/backend/.env`; see [app/README.md](app/README.md)). Run status and steps are written as the run goes on, and all results are written in one transaction at the end (step 8). The pipeline venv needs `pip install -r scripts\requirements.txt`.

Each run works in a folder that holds the downloads (`raw/`), the change table when step 3c builds one (`cod_change/`) and `manifest.json`. By default it is a **temporary folder, deleted at the end** (also when the run fails); with `--keep-files`, `--write-csv` or `--dry-run` it is `output/runs/<YYYYMMDD_HHMMSS>/` and stays. The `staged/` and `curated/` CSV files below are written **only with `--write-csv` or `--dry-run`**; the table each one ends up in is given in brackets.

| Folder | File | Content |
|---|---|---|
| `raw/` | `onegms_locations.csv` | CBPF API extract, unchanged |
| `raw/` | `global_pcodes.csv.gz`, `global_admin_boundaries_metadata_historic.csv`, `hpc.csv` | HDX and HPC downloads, unchanged (HPC → `pcodeppl_hpc`) |
| `staged/` | `cod_versions.csv` | COD versions: valid_on, valid_to (empty valid_to = next version's valid_on), admin levels (→ `pcodeppl_cod_versions`) |
| `staged/` | `onegms_locations_levels.csv` | (→ `pcodeppl_onegms_locations`) OneGMS + `OneGMS_AdminLevel`, `OneGMS_PCode` (finest level with a P-code), `OneGMS_PCode_Upgraded`, `OneGMS_locationName` (`Location<level>Name` of that same level) in front. Upgraded: see [P-code rules](#p-code-rules) |
| `staged/` | `cod_pcodes.csv` | P-codes + names per country, version and admin level (used to compare candidate versions and to map to the latest COD; not stored: the database keeps them in `pcodeppl_cod_pcode_master`) |
| `curated/` | `onegms_distinct_locations.csv` | baseline OneGMS P-codes: one row per distinct PooledFundId × LocationMappedCode × admin level × location (every filled level of a row) (`ISO3`, `LocationName`, `LocationLongitude`, `LocationLatitude`, `LocationPCode`, `adminLevel` = `OneGMS_AdminLevel`, `OneGMS_PCode_Upgraded`, `ParentPCode`, `ParentName`, `OneGMS_ParentPCode_Upgraded`). Step 6 maps THIS table to the latest COD: `COD_SourceVersion` = the template's `final_cod_version`; the change table (`old_version` = `COD_SourceVersion` → latest, same admin level) is searched for `old_code` = `OneGMS_PCode_Upgraded`, then `old_code` = `LocationPCode`; the code found is `COD_OldPCode` and `old_name`, `new_code`, `new_name`, `relationship_class`, `match_method`, `a_in_b`, `b_in_a`, `similarity` are copied from the change table (`|`-joined for several rows, largest `a_in_b` first). Neither code found → the location name is looked up instead ([P-code rules](#p-code-rules), 3). Not found → empty. Source version = latest → identity (`same_as_latest`). Also runnable alone (without COD_*): `python scripts\extract_onegms_distinct_locations.py` |
| `curated/` | `location_master_year_cod_versions.csv` | per fund × AllocationYear × LocationMappedCode: candidate versions by date, `final_cod_version` (P-codes decide when there are several), `pcode_rows`, `note` |
| `curated/` | `onegms_cod_mapped.csv` | every OneGMS row with the `COD_*` columns, looked up in `onegms_distinct_locations.csv` on PooledFundId, LocationMappedCode, `OneGMS_AdminLevel`, `OneGMS_PCode`, `OneGMS_locationName` and the finest level's coordinates |
| `curated/` | `onegms_cod_mapped_JIAF.csv` | the same + `Pcode_JIAF`, `IC_Severity_JIAF`, `Disaggregation_location_JIAF`, `AdmLevel_JIAF` from the HPC file (`raw/hpc.csv`, downloaded each run). Filled when `new_code` is not empty, `relationship_class` is same_as_latest/unchanged/merge/modified, `similarity` is above 0.8 (same_as_latest = 1) and P-code + admin level equal the HPC Pcode + AdmLevel. Also runnable alone: `python scripts\add_jiaf_severity.py` |
| | `manifest.json` | parameters, sources, git commit, rows and time per step, status (`ok` / `failed`) |

In the database: P-codes of every version → `pcodeppl_cod_pcode_master`; distinct locations and their mapping → `pcodeppl_onegms_location_master`; template versions → `pcodeppl_run_template_versions`. Per-row mapping (`onegms_cod_mapped*.csv`) is not stored separately: it is a line joined to its location's result.

`output/latest_run.txt` points to the last successful run that wrote CSV files (`--write-csv` / `--dry-run`); `run_pipeline_chained.py` reads that run's files. A failed run shows status `failed` in the database and in `manifest.json`, with the failed step and the error.

**Legacy COD (step 2).** In December 2026 HDX switched to new P-codes (`AFG.001.001`, version `1`); the old format (`AF0101`, `v01`, `v02`, …) is no longer updated. The pipeline maps OneGMS to the **newest old-format version** of each country and does not download HDX: the old-format version table and the admin levels source.coop lacks were kept in the database once, from the last old-format HDX files (`flask --app app cod freeze-legacy-cod output\runs\20261208_195814\raw` in `app/backend`). source.coop still holds only the old format, its `latest` folder being the newest old version, so the change table compares with it. `--cod-from-run <run_id>` reads the HDX files of an earlier run instead (needed with `--dry-run`).

**Change table (step 3c).** A version pair (country, admin level, two COD versions) is compared by topo-tools once and kept in the database (`pcodeppl_cod_change_pairs` + `pcodeppl_cod_changes`), with the sha256 of the two source.coop files, the thresholds and the topo-tools version. Each run gives the builder the pairs already stored (`--known-pairs`): it computes only pairs with a file it has not seen, e.g. after a new COD version or a republished file, stores them at once (also when the run later fails) and reads its whole change table from the database. Fill the database once from an earlier build with `flask --app app cod import-change-table output\cod_change_<ts>` (in `app/backend`), or run the pipeline once with `--reuse-change-table`.

P-codes per version (step 4) come from the database: the old versions in `pcodeppl_cod_pcode_master` (source.coop), with any version/admin level they lack (source.coop does not have every level HDX `global_pcodes.csv` has, e.g. MMR admin4-5) taken from the change table and `global_pcodes.csv`. A country with no old versions in the database uses the change table and `global_pcodes.csv`; where those lack a version/admin level that the HDX version table lists, the country's old versions are first loaded from source.coop into `pcodeppl_cod_pcode_master`. Nothing is cached on disk. `--refresh-pcodes` loads every country again, `--no-download-pcodes` never downloads.

### Chained mapping (separate script)

`run_pipeline_chained.py` reads a finished run (default: `output/latest_run.txt`) and maps the OneGMS rows to the latest COD **hop by hop** (v01 → v02 → v03 → … → latest), following the change table's `adjacent` comparisons. `COD_AreaShare` is the share of the last hop only. It changes no existing file and writes `<run>/curated_chained/onegms_cod_mapped_chained.csv` (same columns as `onegms_cod_mapped.csv`) and `manifest.json`. It does not compare with the direct mapping.

```powershell
python scripts\run_pipeline_chained.py
python scripts\run_pipeline_chained.py --run output\runs\20261124_101511 --iso3 MLI AFG
python scripts\compare_mapping_methods.py     # optional: chained vs direct (same run, same countries)
```

The step scripts below can still be run on their own; they write to `output/` directly. Run them in this order.

### Step 1 – Build the old-to-new change table

`build_cod_change_master_v2.py` runs `topo-tools change` for every country and admin level, on the version pairs chosen by `--only-compare-with-latest`: `1` (default, fastest) = every version → latest only (`comparison_type` `to_latest`); `0` = every older version → every newer version (v01→v02, v01→v03, …, v01→latest, v02→v03, …; `adjacent` / `non_adjacent` / `to_latest`). The direct mapping needs only `to_latest`; `run_pipeline_chained.py` needs `adjacent`, so build with `0` for it. The setting is stored in `run_info.json`. Data comes from the source.coop mirror of COD-AB.

```powershell
python scripts\build_cod_change_master_v2.py --countries afg      # one country (test)
python scripts\build_cod_change_master_v2.py --workers 6          # all countries
python scripts\build_cod_change_master_v2.py --out-dir output\cod_change_20261113_134500   # resume an interrupted run
python scripts\build_cod_change_master_v2.py --tau-match 0.6      # other thresholds (new folder)
python scripts\build_cod_change_master_v2.py --countries afg --only-compare-with-latest 0   # all version pairs
```

Options: `--countries`, `--tau-match` (default 0.8), `--tau-same` (default 0.98), `--threads`, `--rerun`, `--workers` (default 4), `--out-dir`.

Output: a new folder `output/cod_change_<YYYYMMDD_HHMMSS>/` with `cod_change_master.csv/.parquet`, `cod_change_runlog.csv`, `parts/`, `run_info.json`.

> Steps 3 and the gap report read `output/cod_change/cod_change_master.parquet` (and `cod_change_runlog.csv`). After a v2 run, copy or rename the finished timestamped folder to `output/cod_change/`. (`build_cod_change_master.py` is the older v1 version and writes directly to `output/cod_change/`.)

### Step 2 – Find which COD version each OneGMS row used

`build_onegms_cod_candidate_mapping.py` downloads the OneGMS location extract from the CBPF API on every run and picks the COD version for each fund × AllocationYear × LocationMappedCode, based on version validity dates.

```powershell
python scripts\build_onegms_cod_candidate_mapping.py                      # all funds
python scripts\build_onegms_cod_candidate_mapping.py --fund MLI86         # one fund
python scripts\build_onegms_cod_candidate_mapping.py --use-cache          # skip HDX, reuse the newest output/cod_versions_hdx_<ts>.csv (default: new file every run)
```

Output (in `output/`): `onegms_locations_<fund>_<ts>.csv`, `cod_versions_hdx_<ts>.csv`, `onegms_location_master_year_cod_versions_<fund>_<ts>.csv`.

### Step 3 – Map OneGMS P-codes to the latest COD

`map_onegms_pcodes_to_latest.py` first maps the distinct locations (`map_distinct`, source version = `final_cod_version`, strict), then gives every OneGMS row the result of its distinct location (`lookup_to_rows`). It keeps the original OneGMS columns and appends `COD_SourceVersion`, `COD_LatestVersion`, `COD_OldPCode`, `old_name`, `new_code`, `new_name`, `relationship_class`, `match_method`, `a_in_b`, `b_in_a`, `similarity`, `COD_SplitPCode`, `COD_SplitName`, `COD_SplitMethod`, `COD_ManualReview` (the change table (`old_version` = `COD_SourceVersion` → latest, same admin level) is searched for `old_code` = `OneGMS_PCode_Upgraded`, then `old_code` = `LocationPCode`; the code found is `COD_OldPCode` and `old_name`, `new_code`, `new_name`, `relationship_class`, `match_method`, `a_in_b`, `b_in_a`, `similarity` are copied from the change table (`|`-joined for several rows, largest `a_in_b` first). Neither code found → the location name is looked up instead ([P-code rules](#p-code-rules), 3). Not found → empty. Source version = latest → identity (`same_as_latest`)). `map_country` / `run_pipeline_chained.py` still write the older `COD_NewPCode`, `COD_NewName`, `COD_Relationship`, `COD_AreaShare`. Rows with an empty `COD_ManualReview` are clean; otherwise a person must check them.

```powershell
python scripts\map_onegms_pcodes_to_latest.py --iso3 MLI
python scripts\map_onegms_pcodes_to_latest.py --iso3 AFG --refresh-cod
python scripts\map_onegms_pcodes_to_latest.py --iso3 MLI --onegms-csv output\onegms_locations_ALL_20261113_150536.csv --version-table output\onegms_location_master_year_cod_versions_ALL_20261113_150536.csv
```

By default it uses the newest `output/onegms_locations_*.csv` and `output/onegms_location_master_year_cod_versions_ALL_*.csv`. Output: `output/onegms_distinct_locations_mapped_<ISO3>_<ts>.csv` and `output/onegms_cod_mapped_<ISO3>_<ts>.csv`. The older row-by-row `map_country` (tries the other date-candidate versions too) is kept for `run_pipeline_chained.py` / `compare_mapping_methods.py`.

**Splits are placed by map point** (`resolve_splits.py`, called by `run_pipeline.py` step 6 and by this script). For a distinct location whose `relationship_class` contains `split`, its point (`LocationLongitude`, `LocationLatitude`) is tested against the COD boundaries from source.coop: the old unit (`COD_SourceVersion`, `COD_OldPCode`) and the candidate new units (`new_code`, latest). `COD_SplitPCode` / `COD_SplitName` = the new unit the point falls in; `COD_SplitMethod` says how:

| `COD_SplitMethod` | Meaning |
|---|---|
| `point_in_new_unit` | placed; `split: check` is removed from `COD_ManualReview` |
| `point_at_old_centroid` | the point is within 1 km of the old unit's centre (many OneGMS points are exactly the admin centroid): it cannot tell the new units apart |
| `point_outside_old_unit` | the point is not in the old unit. Often the point and the name agree on another old unit, i.e. the stored code is wrong; the review text names that unit |
| `point_outside_candidates` | in the old unit, but in none (or on the border) of the new units |
| `no_coordinates` / `boundary_missing` | no usable point / boundary file or P-code not on source.coop |

Not placed → `COD_ManualReview` starts with `split: <method> (<where the point falls>); largest area share: <code> (<share>)`. The change-table columns are not changed, and budgets are never divided by area. Boundaries: vNN files are cached in `output/cod_boundaries_sourcecoop/<iso3>/`; `latest` is downloaded on each run into `<run>/raw/cod_boundaries/` (the manifest records the files and the version behind `latest`, step 6 `splits_by_point`).

### P-code rules

How a OneGMS location gets its P-code in the latest COD. Everything that is not a clean match is written to `COD_ManualReview` (the review reason in the app).

**1. OneGMS normalized P-code** (`OneGMS_PCode_Upgraded`, `build_onegms_cod_candidate_mapping.upgrade_pcodes`). OneGMS P-codes that are only digits (or digits-digits, Haiti `731-09`) are rebuilt the way COD builds them: a child code is its parent's code plus its own digits.

| Level | Rule | Examples |
|---|---|---|
| admin1 | country prefix + the digits padded to 2 | Haiti `9` → `HT09`, `10` → `HT10`; Afghanistan `1` → `AF01` |
| admin2 and below | the raw code starts with its parent's raw code (`Location<level-1>PCode` of the same OneGMS row): upgraded parent + the remaining digits. The parent is upgraded the same way from its own parents | Haiti `111` under `1` → `HT01` + `11` = `HT0111`; Colombia `5031` under `5` → `CO05` + `031` = `CO05031`; Haiti `731-09` under `731` → `HT0731-09`; Yemen `1505210011` under `YE1505` → `YE1505210011` |
| admin2 and below, not numbered under the parent | left unchanged: the numbering is a different one, and a prefix would point to a wrong unit | CAR Bossangoa `173` under Ouham `32` (COD `CF321`); Alindao `121` under `61` (`CF121` is M'Baïki) |
| no parent known | prefix + code | |

- Country prefix: `FIXED_PREFIX` for funds whose P-codes never carry one (Colombia `CO`, Haiti `HT`), else the one prefix the fund's prefixed codes use at that level (else in the whole fund). None or several (Somalia admin3 `NA`/`NB`/`NC`/`SA`) → unchanged.
- Markers COD does not have are removed (`DROP_MARKER`): DRC health zones `CD5409ZS01` → `CD540901`.
- Codes with letters are copied unchanged (after the marker rule).
- A code that gets different results from different parents gets its most frequent one.

**2. OneGMS parent** (`ParentPCode`, `ParentName`, `OneGMS_ParentPCode_Upgraded`; app: `onegms_parent_pcode`, `onegms_parent_location_name` and `onegms_normalized_parent_pcode` of `pcodeppl_onegms_location_master`). The parent is `Location<level-1>PCode` / `Name` of the location's OneGMS rows; when rows disagree, the parent most rows give. The upgraded parent is the upgraded P-code of the parent location itself. Admin1 has no parent.

**3. Source version → latest** (`map_onegms_pcodes_to_latest.map_distinct`). The source version is the template's `final_cod_version`.

1. Look `OneGMS_PCode_Upgraded`, then `LocationPCode`, up in the change table (source version → latest, same admin level). Source version = latest: look them up in the latest COD instead (identity, `same_as_latest`).
2. **Neither found: look the location name up** in the source version's COD P-codes at the same level. Names are compared with case, accents and punctuation ignored, nothing else (no fuzzy matching). If several units have that name, the one under the OneGMS parent is taken (its code starts with `OneGMS_ParentPCode_Upgraded`).
3. The one P-code found that way is looked up in the change table as in 1 and mapped to latest the same way.
4. The review says so, e.g. `matched by name: SU1701 not in change table v02->latest admin2, 'Adila' is SD05139 in COD v02` (app reason **Matched by name**). The location is a review case even when the mapping is clean, because its OneGMS P-code was not the one used.
5. Nothing found by name either (no unit with the name, or several and the parent cannot choose): no mapping; the review says which.

Example: Sudan admin2 `SU1701` Adila, source v02. `SU1701` is not in COD v02; Adila is `SD05139` in v02; `SD05139` → latest `SD05139` Adila.

**4. Final suggested P-code (COD)** (`cod_new_pcode`). The new P-code when there is exactly one candidate, or the split placed by the map point (Step 3 above); otherwise empty.

**5. HPC match** (app HPC, Locations and BDT2 pages). An HPC row is matched when its `Pcode` equals the Final suggested P-code (COD) and the location's COD change is one of merge, modified, unchanged, same_as_latest (selectable on the HPC and BDT2 pages). Exact P-code only. The BDT2 page adds a step before it: BDT2 fund + P-code → OneGMS location (pooled fund, OneGMS P-code); the IC severity comes from the HPC row of cluster `HNRP`.

## Supporting scripts

| Script | Purpose | Command |
|---|---|---|
| `reference.py` | Builds the COD-AB reference table from the HDX historic + latest GDBs (downloads once into `data/`). Outputs `output/reference_table.gpkg` and `.csv`. | `python scripts\reference.py` |
| `build_cod_versions_hdx.py` | Builds the COD version table (valid_on, valid_to, admin levels) from the HDX `global_pcodes.csv` (latest) and `global_admin_boundaries_metadata_historic.csv` (historic). An empty valid_to is set to the next version's valid_on. Outputs `output/cod_versions_hdx_<ts>.csv` (one new file per run). Needs internet access. | `python scripts\build_cod_versions_hdx.py` |
| `report_level_gaps.py` | Lists country/admin levels missing in some or all COD versions. Outputs `output/cod_level_gaps.xlsx` and `.csv`. Needs `output/cod_change/cod_change_runlog.csv` and internet access. | `python scripts\report_level_gaps.py` |
### Legacy scripts (`scripts/legacy/`, not part of the pipeline)

| Script | Purpose | Command |
|---|---|---|
| `analyze_historical_cod.py` | Summarises versions and P-codes in the local historic GDB. Outputs `historical_cod_versions.csv`, `historical_pcodes.csv`, `historical_cod_country_summary.csv`, `focus_countries_*.csv`. Edit `BASE_DIR` and `FOCUS_COUNTRIES` at the top. | `python scripts\legacy\analyze_historical_cod.py` |
| `gpd.py` | Quick check: lists layers and fields of the local historic GDB. Edit the path at the top. | `python scripts\legacy\gpd.py` |
| `split_merge_steps_new.py` | Single-country, single-level split/merge/rename detection by area overlap (reads HDX zips remotely). Writes `old_to_new_<ISO3>_adm<level>_new.csv` in the current folder. | `python scripts\legacy\split_merge_steps_new.py ETH 1` <br> `python scripts\legacy\split_merge_steps_new.py AFG 2 --official afg_old_to_new.csv` |
| `split_merge_steps_Kenny.py` | Earlier variant of the above (same usage). | `python scripts\legacy\split_merge_steps_Kenny.py ETH 1` |
| `build_cod_change_master.py` | Older (v1) change-table builder, superseded by v2. Writes to `output/cod_change/`. | `python scripts\legacy\build_cod_change_master.py --countries afg` |

`split_merge_steps_Kenny_copy.py` and `split_merge_steps_new - Copy.txt` are backup copies and not meant to be run.

## Notes

- `legacy/analyze_historical_cod.py` and `legacy/gpd.py` have the project path hard-coded (`BASE_DIR`). Update it if the folder moves.
- `topo-tools` must be on the active venv (`build_cod_change_master*.py` stop with "topo-tools not found" otherwise).
- Step 1 for all countries is long-running; the v2 script appends results after every finished pair, so you can use partial output and resume with `--out-dir`.
