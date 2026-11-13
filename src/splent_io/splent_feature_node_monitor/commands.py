"""
CLI commands contributed by splent_feature_node_monitor.

These commands are auto-discovered by the framework and exposed in the
SPLENT CLI under the ``feature:node_monitor`` group.

Usage::

    splent feature:node_monitor hello
"""

import click


@click.command("hello")
def hello():
    """An example command. Replace it with your own."""
    click.echo("  Hello from splent_feature_node_monitor!")


cli_commands = [hello]
