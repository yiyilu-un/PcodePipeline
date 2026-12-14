"""Master table: HPC / JIAF severity per plan year x P-code x cluster (the HPC hpc.csv), versioned over runs (SCD2)."""
from __future__ import annotations

from sqlalchemy import Column, Float, Index, Integer, Unicode

from ...orm.base import db

# hpc.csv column -> attribute, kind (int | float | str<N>)
HPC_COLUMNS: list[tuple[str, str, str]] = [
    ("plan_year", "plan_year", "int"),
    ("plan_Id", "plan_id", "int"),
    ("country", "country", "str100"),
    ("CustomRef", "custom_ref", "str50"),
    ("Cluster", "cluster", "str100"),
    ("Disaggregation_location", "hpc_location_name", "str400"),
    ("Pcode", "hpc_pcode", "str100"),
    ("Admin0_Pcode", "hpc_admin0_pcode", "str20"),
    ("Admin1_Pcode", "hpc_admin1_pcode", "str100"),
    ("People_in_need", "people_in_need", "float"),
    ("People_targeted", "people_targeted", "float"),
    ("PeopleTargeted_prioritized", "people_targeted_prioritized", "float"),
    ("PeopleReached", "people_reached", "float"),
    ("PeopleReached_prioritized", "people_reached_prioritized", "float"),
    ("AdmLevel", "adm_level", "int"),
    ("Severity", "severity", "int"),
    ("IC_Severity", "ic_severity", "int"),
    ("GlobalClusterId", "global_cluster_id", "int"),
    ("GlobalClusterName", "global_cluster_name", "str200"),
    ("PFId", "pf_id", "int"),
]


class HpcSeverity(db.Model):
    """Key: plan_year|Pcode|Cluster (unique in hpc.csv). Other systems read this table directly."""
    __tablename__ = "pcodeppl_hpc"
    __table_args__ = (
        Index("IX_pcodeppl_hpc_key", "row_key", "valid_to_run_id"),
        Index("IX_pcodeppl_hpc_pcode", "hpc_pcode", "adm_level", "valid_to_run_id"),
        Index("IX_pcodeppl_hpc_from", "valid_from_run_id"),
        Index("IX_pcodeppl_hpc_to", "valid_to_run_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    row_key = Column(Unicode(200), nullable=False)
    plan_year = Column(Integer)
    plan_id = Column(Integer)
    country = Column(Unicode(100))
    custom_ref = Column(Unicode(50))
    cluster = Column(Unicode(100))
    hpc_location_name = Column(Unicode(400))
    hpc_pcode = Column(Unicode(100))
    hpc_admin0_pcode = Column(Unicode(20))
    hpc_admin1_pcode = Column(Unicode(100))
    people_in_need = Column(Float)
    people_targeted = Column(Float)
    people_targeted_prioritized = Column(Float)
    people_reached = Column(Float)
    people_reached_prioritized = Column(Float)
    adm_level = Column(Integer)
    severity = Column(Integer)
    ic_severity = Column(Integer)
    global_cluster_id = Column(Integer)
    global_cluster_name = Column(Unicode(200))
    pf_id = Column(Integer)
    # The OneGMS locations the row matches (matching.refresh_hpc_match), empty when none. Not from hpc.csv, so not part
    # of row_hash: refreshed in place on the current rows after every run and HPC sync. Several locations are #-joined,
    # in the same order in both columns.
    onegms_normalized_pcode = Column(Unicode(400))
    onegms_location_name = Column(Unicode(1000))
    onegms_allocation_year = Column(Integer)        # = plan_year when matched
    # versioning
    row_hash = Column(Unicode(64), nullable=False)
    change_type = Column(Unicode(10), nullable=False)
    valid_from_run_id = Column(Unicode(32), nullable=False)
    valid_to_run_id = Column(Unicode(32))
