"""Alembic migration environment for splent_feature_node_monitor."""

from splent_io.splent_feature_node_monitor import models  # noqa
from splent_framework.migrations.feature_env import run_feature_migrations

FEATURE_NAME = "splent_feature_node_monitor"
FEATURE_TABLES = set()

run_feature_migrations(FEATURE_NAME, FEATURE_TABLES)
