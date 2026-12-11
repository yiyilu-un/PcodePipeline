# HPC severity matches API

Returns HPC / JIAF severity rows together with the OneGMS locations they match.

```
GET /api/hpc/v1/matches
```

## Authentication

If the server has an API key configured, send it in the `X-API-Key` header. A missing or wrong key returns `401`.

## Match rule

An HPC row matches a OneGMS location when, in the latest successful pipeline run:
- the HPC P-code equals the location's **Final suggested P-code (COD)**,
- the location has OneGMS lines whose **allocation year equals the HPC plan year**, and
- the location's **COD change** is one of the chosen classes.

One HPC row can match several locations, because a fund can use several OneGMS templates in one year. For example, Sudan used templates 2020 and 2026 in 2026: HPC `SD02120` (Um Baru) matches both OneGMS `SD02120097` (template 2020) and `SD02120` (template 2026). All of them are listed.

## Query parameters

All are optional.

| Parameter | Default | Meaning |
|---|---|---|
| `matched` | `1` | `1` matched rows only, `0` unmatched rows only, `all` both |
| `year` | all | HPC plan year, e.g. `2026` |
| `country` | all | Country name as in HPC; several separated by commas |
| `cluster` | all | Cluster, e.g. `HNRP` |
| `level` | all | Admin level, e.g. `1` |
| `pcode` | all | HPC P-code; several separated by commas |
| `classes` | `merge,modified,unchanged,same_as_latest` | COD change classes that count as a match |
| `$format` | `json` | `json` or `csv` |
| `page` | `1` | Page number (JSON only) |
| `page_size` | `100` | Rows per page, at most 500 (JSON only) |

## Example

```bash
curl -H "X-API-Key: <key>" "http://<host>:8200/api/hpc/v1/matches?year=2026&cluster=HNRP&page_size=500"
```

```json
{
  "run_id": "20261208_100000",
  "classes": ["merge", "modified", "unchanged", "same_as_latest"],
  "total": 1,
  "page": 1,
  "page_size": 500,
  "items": [
    {
      "plan_year": 2026,
      "plan_id": 1234,
      "country": "Afghanistan",
      "cluster": "HNRP",
      "global_cluster_id": null,
      "global_cluster_name": null,
      "pcode": "AF30",
      "disaggregation_location": "Hirat",
      "adm_level": 1,
      "admin0_pcode": "AF",
      "admin1_pcode": "AF30",
      "severity": 3,
      "ic_severity": 3,
      "people_in_need": 1045018.0,
      "people_targeted": null,
      "people_targeted_prioritized": null,
      "people_reached": null,
      "people_reached_prioritized": null,
      "matched": true,
      "matched_locations": [
        {
          "location_id": 17,
          "pooled_fund_id": 23,
          "pooled_fund_name": "Afghanistan",
          "iso3": "AFG",
          "template": "2024",
          "location_name": "Hirat",
          "onegms_pcode": "AF30",
          "admin_level": 1,
          "suggested_pcode": "AF30",
          "suggested_name": "Hirat",
          "cod_change": "unchanged",
          "needs_review": false,
          "allocation_years": [2026]
        }
      ]
    }
  ]
}
```

The values above are illustrative.

## CSV

`$format=csv` returns all rows that pass the filters in one file (UTF-8), without paging.

```bash
curl -H "X-API-Key: <key>" -o hpc_matches.csv 'http://<host>:8200/api/hpc/v1/matches?year=2026&$format=csv'
```

Keep the URL in single quotes, so the shell does not treat `$format` as a variable.

There is one line per HPC row, however many locations it matches. The columns are `run_id`, the HPC fields, `matched`, then:

| Column | Meaning |
|---|---|
| `onegms_template` | OneGMS template |
| `onegms_pcode` | Original P-code in OneGMS |
| `onegms_name` | Original location name in OneGMS |
| `onegms_suggested_pcode` | Final suggested P-code (COD) |
| `onegms_suggested_name` | Final suggested name (COD) |

All five are empty for an unmatched row. When several locations match, `onegms_template`, `onegms_pcode` and `onegms_name` list them separated by `#`, in the same order:

| `pcode` | `onegms_template` | `onegms_pcode` | `onegms_name` | `onegms_suggested_pcode` |
|---|---|---|---|---|
| `SD02120` | `2020#2026` | `SD02120097#SD02120` | `Um Baru#Um Baru` | `SD02120` |

For more detail on each location, use JSON.

## Reading all rows

Increase `page` until `page * page_size >= total`. `run_id` says which pipeline run the match was computed on; if it changes while you are paging, start again from page 1.

## Errors

Errors have the form `{"error": "message"}`.

| Status | When |
|---|---|
| `400` | A parameter has an invalid value |
| `401` | Missing or wrong API key |
| `503` | No successful pipeline run yet |
