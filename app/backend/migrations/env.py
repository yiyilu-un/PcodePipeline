"""Alembic env for Flask-Migrate. Version table: pcodeppl_alembic_version; only pcodeppl_* tables are compared."""
from __future__ import annotations

import logging
from logging.config import fileConfig

from alembic import context
from flask import current_app

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
logger = logging.getLogger("alembic.env")

db = current_app.extensions["migrate"].db
target_metadata = db.metadata
VERSION_TABLE = "pcodeppl_alembic_version"


def include_object(obj, name, type_, reflected, compare_to):
    if type_ == "table":
        return name.startswith("pcodeppl_") and name != VERSION_TABLE
    return True


def run_migrations_offline():
    context.configure(url=db.engine.url, target_metadata=target_metadata, literal_binds=True,
                      version_table=VERSION_TABLE, include_object=include_object)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    with db.engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, version_table=VERSION_TABLE,
                          include_object=include_object, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
