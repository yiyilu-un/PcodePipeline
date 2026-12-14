"""Columns of staged/onegms_locations_levels.csv (the OneGMS CBPF extract + the 4 OneGMS_* columns the pipeline adds
in build_onegms_cod_candidate_mapping.add_level_columns) -> pcodeppl_onegms_locations column, and its kind.

kind: int | money (Numeric 18,2) | float | str<N> (Unicode(N)). Coordinates stay text, as written by OneGMS.
"""
from __future__ import annotations

ONEGMS_COLUMNS: list[tuple[str, str, str]] = [
    ("OneGMS_AdminLevel", "onegms_admin_level", "int"),
    ("OneGMS_PCode", "onegms_pcode", "str100"),
    ("OneGMS_PCode_Upgraded", "onegms_normalized_pcode", "str100"),
    ("OneGMS_locationName", "onegms_location_name", "str400"),
    ("PooledFundId", "pooled_fund_id", "int"),
    ("PooledFundName", "pooled_fund_name", "str200"),
    ("CHFId", "chf_id", "int"),
    ("CHFProjectCode", "chf_project_code", "str100"),
    ("OrganizationName", "organization_name", "str400"),
    ("OrganizationAcronym", "organization_acronym", "str100"),
    ("OrganizationType", "organization_type", "str100"),
    ("AllocationTypeName", "allocation_type_name", "str400"),
    ("AllocationYear", "allocation_year", "int"),
    ("ProjectStatus", "project_status", "str100"),
    ("ProjectBudget", "project_budget", "money"),
    ("ClusterId", "cluster_id", "int"),
    ("ClusterName", "cluster_name", "str200"),
    ("LocationBeneficiaryId", "location_beneficiary_id", "int"),
    ("LocationPath", "location_path", "str1000"),
    ("LocationMappedCode", "location_mapped_code", "str50"),
    *[(f"Location{i}{f}", f"location{i}_{f.lower()}", "str400" if f == "Name" else "str40")
      for i in range(1, 7) for f in ("Name", "Longitude", "Latitude")],
    ("BudgetPercent", "budget_percent", "float"),
    ("BudgetAmount", "budget_amount", "money"),
    *[(f"Location{i}PCode", f"location{i}_pcode", "str100") for i in range(1, 7)],
]
