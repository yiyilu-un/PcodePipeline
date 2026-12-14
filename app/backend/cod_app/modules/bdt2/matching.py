"""Match BDT2 beneficiary rows to HPC HNRP IC severity, by exact P-code only.

    1. (PFId, Pcode) -> OneGMS location(s) of the run (pooled fund, OneGMS P-code)
    2. their Final suggested P-code (COD), when the COD change is one of the chosen classes
    3. the current HPC row of that P-code with cluster HNRP whose plan year is an allocation year of the location's
       OneGMS lines (the newest such year) -> IC severity
A row without an IC severity says at which step it stopped and what HPC holds for the P-code.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict

from sqlalchemy import select

from ...extensions import db
from ...orm.scd2 import as_of
from ..hpc.matching import class_of
from ..hpc.models import HpcSeverity
from ..locations.models import LocationMaster, OnegmsLocation

CLUSTER = "HNRP"
# match_result code -> label
RESULTS = {
    "matched": "Matched",
    "no_country_data": "HPC has no HNRP data for this country",
    "different_codes": "HPC uses different area codes",
    "no_suggested": "No Final suggested P-code (COD)",
    "not_in_hpc": "P-code not in HPC",
    "year_mismatch": "HPC plan year is not an allocation year",
    "not_in_master": "P-code not in OneGMS location master",
}
# ISO3 -> HPC admin0 P-code where HPC does not use the ISO3 itself
HPC_ADMIN0 = {"AFG": "AF", "BFA": "BF", "BGD": "BD", "CMR": "CM", "CAF": "CF", "COL": "CO", "COD": "CD", "ETH": "ET",
              "GTM": "GT", "HND": "HN", "HTI": "HT", "KEN": "KE", "MLI": "ML", "MOZ": "MZ", "NGA": "NG", "SDN": "SD",
              "SLV": "SV", "SOM": "SO", "SSD": "SS", "SYR": "SY", "UGA": "UG", "UKR": "UA", "VEN": "VE", "YEM": "YE"}

ADDED_COLUMNS = {
    "suggested_pcode": "Final suggested P-code (COD)", "suggested_name": "Final suggested name (COD)",
    "ic_severity": "HPC HNRP IC severity", "hpc_location": "HPC location", "plan_year": "HPC plan year",
    "match_label": "Match result", "reason": "Reason", "name_check": "Name check",
}


def norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", "", unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore")
                  .decode().lower())


class Reference:
    """What the database holds for one run: OneGMS results by (fund, OneGMS P-code) and the current HPC rows."""

    def __init__(self, run_id: str, classes: list[str]):
        self.classes = set(classes)
        M, H = LocationMaster, HpcSeverity
        self.results = defaultdict(list)
        self.iso_of_fund: dict[str, str] = {}
        for r in db.session.execute(select(M.location_id, M.pooled_fund_id, M.iso3, M.onegms_pcode, M.onegms_normalized_pcode,
                                           M.cod_new_pcode, M.cod_new_location_name, M.relationship_class, M.review_text)
                                    .where(as_of(M, run_id))):
            self.results[(str(r.pooled_fund_id), r.onegms_pcode)].append(r)
            if r.iso3:
                self.iso_of_fund[str(r.pooled_fund_id)] = r.iso3
        O = OnegmsLocation
        self.years = defaultdict(set)     # location id -> allocation years of its lines as of the run
        for location_id, year in db.session.execute(select(O.location_id, O.allocation_year).distinct().where(
                O.location_id.is_not(None), O.allocation_year.is_not(None), as_of(O, run_id))):
            self.years[location_id].add(year)
        current = H.valid_to_run_id.is_(None)
        self.hnrp = {}          # pcode -> newest plan year's row
        self.hnrp_years = defaultdict(dict)   # pcode -> plan year -> row
        self.by_country = defaultdict(list)
        for h in db.session.execute(select(H.hpc_pcode, H.hpc_admin0_pcode, H.hpc_location_name, H.ic_severity,
                                           H.plan_year).where(current, H.cluster == CLUSTER).order_by(H.plan_year)):
            self.hnrp[h.hpc_pcode] = h
            self.hnrp_years[h.hpc_pcode][h.plan_year] = h
        for h in self.hnrp.values():
            self.by_country[h.hpc_admin0_pcode].append(h)
        self.clusters = defaultdict(set)
        for pcode, cluster in db.session.execute(select(H.hpc_pcode, H.cluster).where(current).distinct()):
            self.clusters[pcode].add(cluster)

    def hpc_says(self, code: str) -> str:
        """What HPC holds for exactly this P-code."""
        h = self.hnrp.get(code)
        if h:
            ic = h.ic_severity if h.ic_severity is not None else "empty"
            return f"HPC has {code} '{h.hpc_location_name}' (HNRP IC severity {ic})"
        if code in self.clusters:
            others = ", ".join(sorted(c for c in self.clusters[code] if c)[:4])
            return f"HPC has {code} only for clusters {others} (no HNRP row)"
        return f"HPC has no row with {code} in any cluster"

    def admin0(self, iso3: str) -> str | None:
        return next((a for a in (HPC_ADMIN0.get(iso3), iso3) if a in self.by_country), None)

    def match(self, fund_id: str, pcode: str, name: str, parent: str) -> dict:
        iso3 = self.iso_of_fund.get(fund_id, "")
        a0 = self.admin0(iso3)
        no_country = f"HPC has no HNRP data for {iso3 or 'this country'}"
        found = self.results.get((fund_id, pcode), [])
        good = [r for r in found if class_of(r.relationship_class) in self.classes and r.cod_new_pcode]
        codes = sorted({r.cod_new_pcode for r in good})
        names = sorted({r.cod_new_location_name for r in good if r.cod_new_location_name})
        rows = []
        for c in codes:   # per code, the newest HPC plan year that is an allocation year of one of its locations
            years = set().union(*(self.years[r.location_id] for r in good if r.cod_new_pcode == c))
            year = max((y for y in years if y in self.hnrp_years.get(c, {})), default=None)
            if year is not None:
                rows.append(self.hnrp_years[c][year])
        out = {"iso3": iso3, "suggested_pcode": "|".join(codes), "suggested_name": "|".join(names),
               "ic_severity": "|".join(str(h.ic_severity) for h in rows if h.ic_severity is not None),
               "hpc_location": "|".join(h.hpc_location_name or "" for h in rows),
               "plan_year": "|".join(sorted({str(h.plan_year) for h in rows})), "name_check": ""}

        def done(result: str, reason: str) -> dict:
            return {**out, "match_result": result, "match_label": RESULTS[result], "reason": reason}

        if out["ic_severity"]:
            return self._check_name(done("matched", f"Exact P-code match: {out['suggested_pcode']}"), name)
        if not found:
            return done("not_in_master", f"{self.hpc_says(pcode)}" if a0 else no_country)
        if not good:
            why = "; ".join(sorted({r.review_text for r in found if r.review_text}))[:300] or (
                "COD change not selected: " + ", ".join(sorted({class_of(r.relationship_class) or "none"
                                                               for r in found})))
            tried = [pcode] + sorted({r.onegms_normalized_pcode for r in found if r.onegms_normalized_pcode} - {pcode})
            hpc = "; ".join(self.hpc_says(c) for c in tried) if a0 else no_country
            return done("no_suggested", f"Pipeline: {why}. {hpc}")
        if not a0:
            return done("no_country_data", no_country)
        in_hpc = [c for c in codes if c in self.hnrp_years]
        if in_hpc:
            allocated = sorted(set().union(*(self.years[r.location_id] for r in good)))
            plan = sorted({y for c in in_hpc for y in self.hnrp_years[c]})
            return done("year_mismatch", f"HPC has {', '.join(in_hpc)} for plan year {', '.join(map(str, plan))}; "
                                         f"the OneGMS location has lines in allocation year "
                                         f"{', '.join(map(str, allocated)) or 'none'}")
        country = self.by_country[a0]
        said = "; ".join(self.hpc_says(c) for c in codes)
        if all("_" in (h.hpc_pcode or "") for h in country):
            sample = ", ".join(sorted(h.hpc_pcode for h in country)[:2])
            return done("different_codes", f"HPC {iso3} rows use their own area codes (e.g. {sample}), "
                                           f"not admin P-codes. {said}")
        areas = sorted({(h.hpc_location_name or "").split(">")[0] for h in country})
        if parent and norm(parent) not in {norm(a) for a in areas}:
            covers = f"HPC {iso3} HNRP covers {len(areas)} admin1 areas ({', '.join(areas[:8])}), not '{parent}'"
        else:
            covers = f"HPC {iso3} HNRP covers '{parent}' but not this unit"
        return done("not_in_hpc", f"{said}. {covers}")

    def _check_name(self, out: dict, name: str) -> dict:
        """A matched row whose name differs: say so, and name an HPC unit of that country that has exactly the BDT2
        name under another P-code (the BDT2 P-code is then probably wrong)."""
        if not out["suggested_name"] or norm(out["suggested_name"]) == norm(name):
            return out
        out["name_check"] = "Name differs"
        first = self.hnrp.get(out["suggested_pcode"].split("|")[0])
        for h in self.by_country.get(first.hpc_admin0_pcode if first else None, []):
            if h.hpc_pcode != first.hpc_pcode and norm((h.hpc_location_name or "").split(">")[-1]) == norm(name):
                out["name_check"] = "Check P-code"
                out["reason"] += (f". {first.hpc_pcode} is '{out['suggested_name']}', but BDT2 says '{name}', which HPC "
                                  f"has as {h.hpc_pcode} (HNRP IC severity {h.ic_severity})")
                break
        return out


def match_rows(rows: list[dict], run_id: str, classes: list[str]) -> list[dict]:
    """Each BDT2 row + the match columns (a repeated fund + P-code is matched once)."""
    ref = Reference(run_id, classes)
    cache: dict[tuple, dict] = {}
    out = []
    for row in rows:
        key = ((row.get("PFId") or "").strip(), (row.get("Pcode") or "").strip())
        if key not in cache:
            cache[key] = ref.match(*key, row.get("AdminName") or "", (row.get("LocPath") or "").split("||")[0])
        out.append({**row, **cache[key]})
    return out
