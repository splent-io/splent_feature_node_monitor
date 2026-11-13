from flask import render_template
from splent_io.splent_feature_node_monitor import node_monitor_bp


@node_monitor_bp.route("/node_monitor", methods=["GET"])
def index():
    return render_template("node_monitor/index.html")
