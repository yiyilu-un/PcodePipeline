"""map_distinct: a P-code not in the source COD version is found by the location name (python scripts/test_name_fallback.py)."""
import pandas as pd

import map_onegms_pcodes_to_latest as mp


def run(src_version: str, changes: pd.DataFrame, pcodes: pd.DataFrame, name="Adila", parent="SD05"):
    dist = pd.DataFrame([{"PooledFundId": "15", "PooledFundName": "Sudan", "ISO3": "SDN", "LocationMappedCode": "2025",
                          "LocationName": name, "LocationLongitude": "", "LocationLatitude": "",
                          "LocationPCode": "SU1701", "adminLevel": "2", "OneGMS_PCode_Upgraded": "SU1701",
                          "ParentPCode": "SU17", "ParentName": "East Darfur", "OneGMS_ParentPCode_Upgraded": parent}])
    vtab = pd.DataFrame([{"ISO3": "SDN", "Fund ID": "15", "LocationMappedCode": "2025", "final_cod_version": src_version}])
    versions = pd.DataFrame([{"iso3": "SDN", "version": "v03", "status": "LATEST"}])
    mp.load_changes = lambda iso3, change_master=None: changes
    mp.load_identical = lambda iso3, change_master=None: set()
    return mp.map_distinct(dist, vtab, versions, "SDN", pcodes=pcodes).iloc[0]


def main():
    pcodes = pd.DataFrame([
        {"iso3": "SDN", "version": v, "level": "2", "pcode": c, "names": n}
        for v in ("v02", "v03") for c, n in (("SD05139", "Adila"), ("SD05140", "Ed Daein"), ("SD02139", "Adila"))])
    changes = pd.DataFrame([{"adm_level": 2, "old_version": "v02", "old_code": "SD05139", "old_name": "Adila",
                             "new_code": "SD05139", "new_name": "Adila", "relationship_class": "unchanged",
                             "match_method": "spatial", "a_in_b": 1.0, "b_in_a": 1.0, "similarity": 1.0}])
    # source v02: SU1701 is not in v02 -> 'Adila' (two units; the one under SD05) -> change table -> SD05139
    r = run("v02", changes, pcodes)
    assert (r["COD_OldPCode"], r["new_code"], r["relationship_class"]) == ("SD05139", "SD05139", "unchanged"), r
    assert r["COD_ManualReview"].startswith("matched by name: SU1701 not in change table v02->latest admin2"), r
    # source = latest: the same, without the change table
    r = run("v03", changes, pcodes)
    assert (r["new_code"], r["relationship_class"]) == ("SD05139", "same_as_latest"), r
    # two units with the name and no parent to choose: not matched, review says why
    r = run("v02", changes, pcodes, parent="")
    assert r["new_code"] == "" and "is the name of several admin2 units in COD v02" in r["COD_ManualReview"], r
    # no unit with the name
    r = run("v02", changes, pcodes, name="Nowhere")
    assert r["new_code"] == "" and "no admin2 named 'Nowhere' in COD v02" in r["COD_ManualReview"], r
    print("ok")


if __name__ == "__main__":
    main()
