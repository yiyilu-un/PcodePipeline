"""flask cod ... commands."""
from __future__ import annotations

from pathlib import Path

import click
from flask import current_app
from flask.cli import AppGroup

from ...extensions import db
from ...orm.audit import acting_as
from .ingest import ingest_run, rebuild_lines

cod_cli = AppGroup("cod", help="COD pipeline commands")


def _echo(summary: dict) -> None:
    for k, v in summary.items():
        click.echo(f"{k:>20}: {v}")


@cod_cli.command("ingest-run")
@click.argument("run", required=False)
@click.option("--replace", is_flag=True, help="load again if the run is already ingested")
def ingest_run_cmd(run: str | None, replace: bool):
    """Load a run folder (path or run id; default: output/latest_run.txt) into the database."""
    runs_dir = Path(current_app.config["RUNS_DIR"])
    if not run:
        latest = runs_dir.parent / "latest_run.txt"
        run = latest.read_text(encoding="utf-8").strip()
    path = Path(run)
    if not path.is_dir():
        path = runs_dir / run
    with acting_as("cli:ingest"):
        _echo(ingest_run(path, replace=replace))


@cod_cli.command("ingest-all")
def ingest_all_cmd():
    """Ingest every finished run folder not yet in the database, oldest first."""
    from .ingest_lines import newest_loaded
    from .models import Run
    runs_dir = Path(current_app.config["RUNS_DIR"])
    have = set(db.session.execute(db.select(Run.id)).scalars())
    newest_before = newest_loaded()
    loaded = []
    for path in sorted(p for p in runs_dir.iterdir() if p.is_dir() and p.name not in have):
        try:
            with acting_as("cli:ingest"):
                s = ingest_run(path)
            loaded.append(path.name)
            click.echo(f"{path.name}: {s['locations']} locations ({s['new_locations']} new), diff {s['diff']}, "
                       f"lines {s['line_history']}")
        except (ValueError, FileNotFoundError) as e:
            db.session.rollback()
            click.echo(f"{path.name}: skipped - {e}")
    if newest_before and loaded and min(loaded) < newest_before:
        click.echo("Older runs were loaded after newer ones: rebuilding the line history ...")
        for run_id, info in rebuild_lines():
            click.echo(f"  {run_id}: {info}")


@cod_cli.command("rebuild-diffs")
def rebuild_diffs_cmd():
    """Recompute previous_run_id and the stored diff of every run."""
    from .diff import store_diff
    from .models import Run
    for run in db.session.execute(db.select(Run).order_by(Run.id)).scalars().all():
        from .diff import expected_previous
        run.previous_run_id = expected_previous(run)
        s = store_diff(run)
        click.echo(f"{run.id} vs {run.previous_run_id}: "
                   + (f"+{s['added']} -{s['removed']} ~{s['changed']}" if s else "-"))
    db.session.commit()


@cod_cli.command("rebuild-lines")
def rebuild_lines_cmd():
    """Clear the OneGMS line history and replay every ingested run in order."""
    for run_id, info in rebuild_lines():
        click.echo(f"{run_id}: {info}")


@cod_cli.command("reset-data")
@click.option("--yes", is_flag=True, help="confirm")
def reset_data_cmd(yes: bool):
    """Delete every ingested row (runs, locations, lines, COD reference). The schema stays.
    Everything can be loaded again from output/runs with `flask cod ingest-all`."""
    if not yes:
        raise click.UsageError("this deletes all ingested data; pass --yes")
    from ..cod.models import CodChange, CodChangeBuild, CodPcode, CodVersion
    from ..locations.models import Location, LocationCandidate, LocationResult, OnegmsLocation
    from .models import Run, RunDiff, RunStep
    for model in (LocationCandidate, RunDiff, LocationResult, OnegmsLocation, RunStep, Run, Location, CodChange,
                  CodChangeBuild, CodPcode, CodVersion):
        n = db.session.execute(db.delete(model)).rowcount
        click.echo(f"{model.__tablename__}: {n} deleted")
    db.session.commit()
