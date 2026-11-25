"""The machines page, the live readings it and the header ask for, and the
endpoint the agents post to."""

import hmac
import json

from flask import current_app, jsonify, render_template, request
from flask_login import current_user, login_required
from splent_framework.managers.csrf_manager import exempt
from splent_framework.services.service_locator import service_proxy

from splent_io.splent_feature_node_monitor import node_monitor_bp
from splent_io.splent_feature_node_monitor.services import (
    MAX_BODY,
    clean,
    clean_specs,
    node_names,
)

monitor = service_proxy("NodeMonitorService")


def _is_admin() -> bool:
    from splent_io.splent_feature_reservations.services import is_admin

    return is_admin(current_user)


def _no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@node_monitor_bp.route("/machines", methods=["GET"])
@login_required
def index():
    return render_template(
        "node_monitor/index.html",
        nodes=monitor.live(admin=_is_admin(), history=True, specs=True),
        admin=_is_admin(),
    )


@node_monitor_bp.route("/machines/api/live", methods=["GET"])
@login_required
def live():
    history = request.args.get("history") == "1"
    return _no_store(jsonify(nodes=monitor.live(admin=_is_admin(), history=history)))


@node_monitor_bp.route("/machines/api/telemetry", methods=["POST"])
@exempt
def telemetry():
    """A reading from a machine's agent: JSON, with the shared token as a
    bearer. 204 when stored; 503 while no token is configured. A technical
    sheet that comes with it is kept if it holds anything sane; a bad one
    does not lose the reading."""
    token = current_app.config.get("NODE_MONITOR_TOKEN") or ""
    if not token:
        return jsonify(error="telemetry is off"), 503
    sent = request.headers.get("Authorization", "")
    scheme, _, value = sent.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        value.strip().encode(), token.encode()
    ):
        return jsonify(error="bad token"), 401
    if (request.content_length or 0) > MAX_BODY:
        return jsonify(error="too large"), 413
    raw = request.get_data(cache=False)
    if len(raw) > MAX_BODY:
        return jsonify(error="too large"), 413
    try:
        payload = json.loads(raw or b"null")
        fields = clean(payload, len(node_names()))
    except ValueError as e:
        return jsonify(error=f"bad field: {e}" if str(e) else "bad json"), 400
    monitor.record(fields)
    monitor.record_specs(fields["node"], clean_specs(payload.get("specs")))
    return "", 204
