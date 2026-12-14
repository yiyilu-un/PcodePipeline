"""The pipeline's connection to the database (used by scripts/run_pipeline.py).

    recorder = RunRecorder()                       # app + DB from app/backend/.env; fails early if unreachable
    recorder.save(manifest, run_dir)               # after every step: pcodeppl_runs
    recorder.publish(manifest, run_dir, frames)    # at the end: all results in ONE transaction, status ok
    recorder.cod_versions()                        # step 2: the legacy COD version table (pcodeppl_cod_versions)
    recorder.history_pcodes(iso3s)                 # step 4: the old COD versions kept in pcodeppl_cod_pcode_master
    recorder.load_pcode_history(iso3s)             # ... and loading them from source.coop for countries without
    recorder.change_pair_keys(...)                 # step 3c: the change-table pairs computed before
    recorder.store_change_folder(folder)           # ... storing the ones the builder computed now
    recorder.change_rows(pair_ids)                 # ... and the run's whole change table

A failed publish is rolled back completely, so the database never holds half a run; the run row then shows
status failed (the next save() writes the failed manifest).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect

from ...extensions import db
from ...orm.audit import acting_as
from .ingest import RunFrames, apply_manifest, load_results
from .models import Run

ACTOR = "pipeline"


class RunRecorder:
    def __init__(self, app=None):
        if app is None:
            from ... import create_app
            app = create_app()
        self.app = app
        with self.app.app_context():
            missing = {"pcodeppl_runs", "pcodeppl_onegms_location_master", "pcodeppl_hpc"} - set(
                inspect(db.engine).get_table_names())
            if missing:
                raise RuntimeError(f"the app database lacks {sorted(missing)}: "
                                   "run `flask --app app db upgrade` in app/backend")

    def save(self, manifest: dict, run_dir: Path | None) -> None:
        with self.app.app_context(), acting_as(ACTOR):
            run = db.session.get(Run, manifest["run_id"])
            if run is None:
                run = Run(id=manifest["run_id"], lines_loaded=False)
                db.session.add(run)
            if run.status == "ok" and manifest.get("status") == "running":
                return   # published already; a late step record must not reset the status
            apply_manifest(run, manifest, run_dir)
            db.session.commit()

    def cod_versions(self):
        """Step 2: the frozen legacy COD version table (legacy_cod.py)."""
        from ..cod.legacy_cod import version_table
        with self.app.app_context():
            return version_table()

    def history_pcodes(self, iso3s: list[str]):
        from ..cod.pcode_master import history_pcodes
        with self.app.app_context():
            return history_pcodes(iso3s)

    def load_pcode_history(self, iso3s: list[str], refresh: bool = False) -> dict:
        """Loads the countries' old versions into pcodeppl_cod_pcode_master (one commit per country, outside the run's
        transaction: it is reference data, valid whatever happens to the run)."""
        from ..cod.pcode_master import sync_pcode_master
        with self.app.app_context(), acting_as(ACTOR):
            result = sync_pcode_master(iso3s, refresh_history=refresh, progress=lambda m: print(f"    {m}"))
        return {k: result[k] for k in ("countries", "added", "changed", "removed", "failed")}

    def change_pair_keys(self, tau_match: float, tau_same: float, topo_tools_version: str,
                         iso3s: list[str] | None = None) -> list[list]:
        from ..cod.change_pairs import stored_pair_keys
        with self.app.app_context():
            return stored_pair_keys(tau_match, tau_same, topo_tools_version, iso3s)

    def store_change_folder(self, folder: Path) -> dict:
        """Stores the pairs a builder folder holds, committed at once (outside the run's transaction: a computed
        pair stays valid whatever happens to the run)."""
        from ..cod.change_pairs import import_folder
        with self.app.app_context(), acting_as(ACTOR):
            try:
                result = import_folder(folder)
                db.session.commit()
                return result
            except Exception:
                db.session.rollback()
                raise

    def change_rows(self, pair_ids: list[int]):
        from ..cod.change_pairs import change_rows
        with self.app.app_context():
            return change_rows(pair_ids)

    def publish(self, manifest: dict, run_dir: Path | None, frames: RunFrames) -> dict:
        with self.app.app_context(), acting_as(ACTOR):
            try:
                run = db.session.get(Run, manifest["run_id"])
                apply_manifest(run, manifest, run_dir)
                summary = load_results(run, frames)
                run.status = "ok"
                run.finished_at = datetime.now().replace(microsecond=0)
                db.session.commit()
                return summary
            except Exception:
                db.session.rollback()
                raise
