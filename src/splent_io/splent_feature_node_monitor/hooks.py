"""The header chip (``layout.navbar.items``) and the script that keeps it,
and every ``[data-node-live]``, fresh (``layout.scripts``). Both only for
signed-in people: the readings are not public."""

from flask import current_app, render_template, request
from flask_login import current_user


def _signed_in() -> bool:
    return bool(current_user and current_user.is_authenticated)


def navbar_chip():
    if not _signed_in():
        return ""
    from splent_io.splent_feature_node_monitor.services import node_names

    return render_template("node_monitor/_chip.html", names=node_names())


def live_script():
    if not _signed_in():
        return ""
    return render_template(
        "node_monitor/_live_script.html",
        poll=int(current_app.config.get("NODE_MONITOR_POLL_SECONDS", 5)),
        on_page=request.endpoint == "node_monitor.index",
    )
