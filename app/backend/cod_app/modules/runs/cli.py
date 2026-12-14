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
    """Load an old run folder that has CSV files (path or run id; default: output/latest_run.txt)."""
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
    """Load every old run folder (with CSV files) not yet in the database, oldest first."""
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
                       f"{s['master_tables']}")
        except (ValueError, FileNotFoundError) as e:
            db.session.rollback()
            click.echo(f"{path.name}: skipped - {e}")
    if newest_before and loaded and min(loaded) < newest_before:
        click.echo("Older runs were loaded after newer ones: rebuilding the line history ...")
        for run_id, info in rebuild_lines():
            click.echo(f"  {run_id}: {info}")


@cod_cli.command("refresh-country-crosswalk")
def refresh_country_crosswalk_cmd():
    """Reload pcodeppl_country_crosswalk (OneGMS fund -> COD country) straight from HDX and OneGMS."""
    from ..cod.country_crosswalk import refresh_country_crosswalk
    _echo(refresh_country_crosswalk())


@cod_cli.command("sync-pcode-master")
@click.option("--iso3", multiple=True, help="country to load, repeatable (default: every COD country)")
@click.option("--latest-only", is_flag=True, help="only the current HDX version, never ask source.coop")
@click.option("--refresh-history", is_flag=True,
              help="load the source.coop history again (default: only for countries that have none yet)")
@click.option("--force", is_flag=True, help="download the HDX files even when they did not change")
def sync_pcode_master_cmd(iso3: tuple[str, ...], latest_only: bool, refresh_history: bool, force: bool):
    """Update pcodeppl_cod_pcode_master: latest P-codes from HDX (only files that changed), older versions from
    source.coop (only once per country). Only what differs is written (SCD2)."""
    from ..cod.pcode_master import sync_pcode_master
    result = sync_pcode_master(list(iso3) or None, history=not latest_only, progress=click.echo,
                               refresh_history=refresh_history, force=force)
    _echo({k: v for k, v in result.items() if k != "failed"})
    for country, error in result["failed"].items():
        click.echo(f"FAILED {country}: {error}")


@cod_cli.command("freeze-legacy-cod")
@click.argument("raw_folder", type=click.Path(exists=True, file_okay=False))
def freeze_legacy_cod_cmd(raw_folder: str):
    """Keep the legacy COD reference in the database, from a folder with the last old-format HDX files
    (global_pcodes.csv.gz, global_admin_boundaries_metadata_historic.csv; e.g. output/runs/20261208_195814/raw):
    the version table and the admin levels source.coop lacks. The pipeline reads these instead of HDX."""
    from ..cod.legacy_cod import freeze_legacy_cod
    with acting_as("cli:freeze-legacy-cod"):
        result = freeze_legacy_cod(Path(raw_folder))
        db.session.commit()
    gaps = result.pop("levels_not_on_sourcecoop")
    _echo(result)
    click.echo(f"{len(gaps)} admin levels not on source.coop, kept from HDX: {', '.join(gaps)}")


@cod_cli.command("import-change-table")
@click.argument("folder", type=click.Path(exists=True, file_okay=False))
def import_change_table_cmd(folder: str):
    """Store the version pairs of a change-table folder (output/cod_change_<ts>/) in pcodeppl_cod_change_pairs, so that
    pipeline runs reuse them instead of computing them. Pairs already stored are skipped."""
    from ..cod.change_pairs import import_folder
    with acting_as("cli:import-change-table"):
        result = import_folder(Path(folder))
        db.session.commit()
    _echo({k: (len(v) if k == "pair_ids" else v) for k, v in result.items()})


@cod_cli.command("rebuild-diffs")
def rebuild_diffs_cmd():
    """Recompute previous_run_id and the stored difference counts of every run."""
    from .diff import store_diff
    from .models import Run
    for run in db.session.execute(db.select(Run).order_by(Run.id)).scalars().all():
        from .diff import expected_previous
        run.previous_run_id = expected_previous(run)
        s = store_diff(run)
        click.echo(f"{run.id} vs {run.previous_run_id}: "
                   + (f"+{s['added']} -{s['removed']} ~{s['changed']}" if s else "-"))
    db.session.commit()


@cod_cli.command("refresh-hpc-match")
def refresh_hpc_match_cmd():
    """Refill the onegms_* columns of pcodeppl_hpc from the latest run (runs and HPC syncs do this themselves)."""
    from ..hpc.matching import refresh_hpc_match
    from .service import latest_run_id
    run_id = latest_run_id()
    if not run_id:
        raise click.ClickException("no successful run yet")
    _echo({"run_id": run_id, **refresh_hpc_match(run_id)})
    db.session.commit()


@cod_cli.command("rebuild-lines")
def rebuild_lines_cmd():
    """Clear the SCD2 master tables (locations, OneGMS lines, HPC) and replay every run in order from its folder."""
    try:
        for run_id, info in rebuild_lines():
            click.echo(f"{run_id}: {info}")
    except ValueError as e:
        raise click.ClickException(str(e))


@cod_cli.command("reset-data")
@click.option("--yes", is_flag=True, help="confirm")
def reset_data_cmd(yes: bool):
    """Delete every loaded row (runs, locations, master tables, COD versions). The schema stays;
    pcodeppl_cod_pcode_master, pcodeppl_country_crosswalk and the change-table pairs are kept: they are reference data
    that took long to load or compute.
    Only runs from old CSV run folders can be loaded again (`flask cod ingest-all`); runs the pipeline wrote
    directly to the database are gone for good."""
    if not yes:
        raise click.UsageError("this deletes all ingested data; pass --yes")
    from ..cod.models import CodChange, CodChangePair, CodVersion
    from ..hpc.models import HpcSeverity
    from ..locations.models import LocationMaster, OnegmsLocation
    from .models import Run, TemplateVersion
    for model in (LocationMaster, OnegmsLocation, TemplateVersion, Run, HpcSeverity, CodVersion):
        n = db.session.execute(db.delete(model)).rowcount
        click.echo(f"{model.__tablename__}: {n} deleted")
    db.session.commit()
