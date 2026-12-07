"""The pipeline's connection to the database (used by scripts/run_pipeline.py).

    recorder = RunRecorder()                       # app + DB from app/backend/.env; fails early if unreachable
    recorder.save(manifest, run_dir)               # after every step: pcodeppl_runs + pcodeppl_run_steps
    recorder.publish(manifest, run_dir, frames)    # at the end: all results in ONE transaction, status ok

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
            missing = {"pcodeppl_runs", "pcodeppl_onegms_locations", "pcodeppl_hpc_severities"} - set(
                inspect(db.engine).get_table_names())
            if missing:
                raise RuntimeError(f"the app database lacks {sorted(missing)}: "
                                   "run `flask --app app db upgrade` in app/backend")

    def save(self, manifest: dict, run_dir: Path) -> None:
        with self.app.app_context(), acting_as(ACTOR):
            run = db.session.get(Run, manifest["run_id"])
            if run is None:
                run = Run(id=manifest["run_id"], lines_loaded=False)
                db.session.add(run)
            if run.status == "ok" and manifest.get("status") == "running":
                return   # published already; a late step record must not reset the status
            apply_manifest(run, manifest, run_dir)
            db.session.commit()

    def publish(self, manifest: dict, run_dir: Path, frames: RunFrames) -> dict:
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
