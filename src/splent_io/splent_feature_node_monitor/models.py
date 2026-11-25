"""One reading of one machine, as its agent sends it."""

import json

from splent_framework.db import db


class NodeSample(db.Model):
    __tablename__ = "node_sample"
    __table_args__ = (db.Index("ix_node_sample_node_at", "node", "at"),)

    id = db.Column(db.Integer, primary_key=True)
    #: The machine, counted from 1 in RESERVATIONS_NODES' order.
    node = db.Column(db.Integer, nullable=False)
    #: When the portal received it (UTC, naive): the machines' clocks are
    #: not trusted.
    at = db.Column(db.DateTime, nullable=False, index=True)
    cpu_pct = db.Column(db.Float, nullable=False, default=0)
    load1 = db.Column(db.Float, nullable=False, default=0)
    mem_total_mb = db.Column(db.Integer, nullable=False, default=0)
    mem_used_mb = db.Column(db.Integer, nullable=False, default=0)
    gpu_util = db.Column(db.Float, nullable=True)
    gpu_temp = db.Column(db.Float, nullable=True)
    gpu_power_w = db.Column(db.Float, nullable=True)
    disk_total_gb = db.Column(db.Integer, nullable=False, default=0)
    disk_used_gb = db.Column(db.Integer, nullable=False, default=0)
    #: The heaviest processes, JSON: [{"pid", "user", "name", "rss_mb", "gpu"}].
    procs = db.Column(db.Text, nullable=False, default="[]")
    agent = db.Column(db.String(20), nullable=False, default="")

    @property
    def proc_list(self) -> list[dict]:
        try:
            value = json.loads(self.procs or "[]")
        except ValueError:
            return []
        return value if isinstance(value, list) else []

    def __repr__(self):
        return f"NodeSample<{self.node} {self.at:%H:%M:%S}>"


class NodeSpec(db.Model):
    """What a machine is, as its agent last said: its technical sheet."""

    __tablename__ = "node_spec"

    node = db.Column(db.Integer, primary_key=True)
    #: JSON, as ``services.clean_specs`` leaves it.
    specs = db.Column(db.Text, nullable=False, default="{}")
    updated_at = db.Column(db.DateTime, nullable=False)

    @property
    def sheet(self) -> dict:
        try:
            value = json.loads(self.specs or "{}")
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def __repr__(self):
        return f"NodeSpec<{self.node}>"
