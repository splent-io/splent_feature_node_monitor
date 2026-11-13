"""node_monitor: what each machine is doing, live.

An agent on each machine (``agent/spark_agent.py``, standard library only)
posts a reading every few seconds to ``/machines/api/telemetry`` with a
shared token. Signed-in people see it on ``/machines``, as a chip in the
header on every page, and on any element ``data-node-live="N"`` other
features draw (the calendar does, per machine), next to how much of each
machine is booked right now.
"""

from flask_babel import lazy_gettext as _l
from splent_framework.blueprints.base_blueprint import create_blueprint
from splent_framework.hooks.template_hooks import register_template_hook
from splent_framework.nav.menu_registry import register_menu_item
from splent_framework.services.service_locator import register_service

from splent_io.splent_feature_node_monitor.services import NodeMonitorService

node_monitor_bp = create_blueprint(__name__)


def init_feature(app):
    register_service(app, "NodeMonitorService", NodeMonitorService)
    register_menu_item(
        "node_monitor",
        _l("Machines"),
        endpoint="node_monitor.index",
        icon="activity",
        section="main",
        order=15,
        match="node_monitor.",
    )
    from splent_io.splent_feature_node_monitor.hooks import live_script, navbar_chip

    register_template_hook("layout.navbar.items", navbar_chip, order=100)
    register_template_hook("layout.scripts", live_script, order=400)


def inject_context_vars(app):
    return {}
