"""OneGMS pooled fund -> COD country (ISO2 / ISO3). Read straight from the two URLs into memory and written to
pcodeppl_country_crosswalk; every refresh replaces the table. Join key: OneGMS PFCountryCode = COD country_iso2."""
from __future__ import annotations

import io
import urllib.request

import pandas as pd

from ...extensions import db
from ...orm.audit import acting_as
from .models import CodVersion, CountryCrosswalk

COD_METADATA_URL = ("https://data.humdata.org/dataset/70f1cb54-a30c-43b2-a751-44e77d8f5ade/resource/"
                    "6f58b11a-89f3-4ebe-b352-5e08b728d34f/download/global_admin_boundaries_metadata_latest.csv")
ONEGMS_POOLFUNDS_URL = ("https://cbpfapi.unocha.org/vo3/odata/GlobalGenericDataExtract"
                        "?SPCode=ALL_POOLFUND&PoolfundCodeAbbrv=&ShowAllPooledFunds=&$format=csv")


def _read_csv(url: str) -> pd.DataFrame:
    req = urllib.request.Request(url, headers={"User-Agent": "cod-country-crosswalk"})
    with urllib.request.urlopen(req, timeout=300) as r:
        raw = r.read()
    # keep_default_na=False: the ISO2 of Namibia is 'NA', not a missing value
    return pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False, na_values=[""], encoding="utf-8-sig")


ONEGMS_COLUMNS = {  # source column -> table column (type)
    "PFId": ("onegms_pf_id", int), "PFName": ("onegms_pf_name", str), "AAgent": ("onegms_a_agent", str),
    "MAAgent": ("onegms_ma_agent", str), "PFAbbrv": ("onegms_pf_abbrv", str), "PFLat": ("onegms_pf_lat", float),
    "PFLong": ("onegms_pf_long", float), "PFCountryCode": ("onegms_pf_country_code", str),
    "IsPublic": ("onegms_is_public", bool), "FundStatus": ("onegms_fund_status", str),
    "PoolFundCodeAbbrv": ("onegms_pool_fund_code_abbrv", str), "ParentPFId": ("onegms_parent_pf_id", int)}
COD_COLUMNS = ["country_iso3", "country_name", "country_iso2"]


def _convert(v, kind):
    if pd.isna(v):
        return None
    return {int: lambda x: int(float(x)), float: float, bool: lambda x: str(x).strip().lower() in ("1", "true"),
            str: str}[kind](v)


def country_names() -> dict[str, str]:
    """iso3 -> COD country name, from pcodeppl_country_crosswalk (countries with a pooled fund)."""
    rows = db.session.execute(db.select(CountryCrosswalk.cod_country_iso3, CountryCrosswalk.cod_country_name)
                              .where(CountryCrosswalk.cod_country_iso3.is_not(None)).distinct()).all()
    return {iso3: name for iso3, name in rows if name}


def fill_version_country_names() -> int:
    """Fill empty pcodeppl_cod_versions.country_name from the crosswalk. Does not commit."""
    names = country_names()
    blank = db.session.execute(db.select(CodVersion).where(
        db.or_(CodVersion.country_name.is_(None), CodVersion.country_name == ""))).scalars().all()
    filled = 0
    for v in blank:
        if v.iso3 in names:
            v.country_name = names[v.iso3]
            filled += 1
    return filled


def refresh_country_crosswalk() -> dict:
    """Download both tables, replace pcodeppl_country_crosswalk in one transaction.
    Every OneGMS column is kept; COD adds cod_country_iso3 / cod_country_name / cod_country_iso2."""
    cod, gms = _read_csv(COD_METADATA_URL), _read_csv(ONEGMS_POOLFUNDS_URL)
    missing = [c for c in ONEGMS_COLUMNS if c not in gms.columns] + [c for c in COD_COLUMNS if c not in cod.columns]
    if missing:
        raise ValueError(f"source columns missing: {', '.join(missing)}")
    if gms.empty:
        raise ValueError("OneGMS returned no pooled funds")
    c = cod[COD_COLUMNS].drop_duplicates("country_iso2").rename(columns={k: f"cod_{k}" for k in COD_COLUMNS})
    m = gms.merge(c, left_on="PFCountryCode", right_on="cod_country_iso2", how="left")
    rows = [CountryCrosswalk(
        **{dst: _convert(r[src], kind) for src, (dst, kind) in ONEGMS_COLUMNS.items()},
        **{f"cod_{k}": _convert(r[f"cod_{k}"], str) for k in COD_COLUMNS})
        for _, r in m.iterrows()]
    try:
        with acting_as("sync:country-crosswalk"):
            db.session.execute(db.delete(CountryCrosswalk))
            db.session.add_all(rows)
            db.session.flush()
            filled = fill_version_country_names()
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    matched = int(m["cod_country_iso3"].notna().sum())
    return {"crosswalk_rows": len(rows), "crosswalk_matched": matched, "crosswalk_unmatched": len(rows) - matched,
            "version_names_filled": filled}
