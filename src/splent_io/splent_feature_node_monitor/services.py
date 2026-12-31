"""The readings the machines' agents send, and what the pages show of them.

The agent posts a reading every few seconds; ``clean`` checks it and keeps
only what is sane, ``record`` stores it and forgets what is older than the
history window, and ``live`` answers the pages: per machine, whether it is
reporting, how busy its CPU, memory and GPU are, and how much of its memory
is booked right now, so the real use can be read against the bookings.
Now and then a reading also carries ``specs``, what the machine is:
``clean_specs`` checks it and ``record_specs`` keeps the last one, for the
machine's technical sheet.
"""

import json
import math
from datetime import timedelta

from flask import current_app
from splent_framework.dates import utcnow
from splent_framework.db import db
from splent_framework.services.BaseService import BaseService

from splent_io.splent_feature_node_monitor.models import NodeSample, NodeSpec
from splent_io.splent_feature_node_monitor.repositories import (
    NodeSampleRepository,
    NodeSpecRepository,
)

#: The most processes kept from one reading.
MAX_PROCS = 20
#: The most points of history sent per machine.
MAX_POINTS = 120
#: The largest reading accepted, in bytes.
MAX_BODY = 64 * 1024


def node_names() -> list[str]:
    from splent_io.splent_feature_reservations.services import node_names as names

    return names()


def _cfg(name, default):
    return int(current_app.config.get(name, default))


def _number(value, lo, hi, *, optional=False, whole=False):
    """``value`` as a number within [lo, hi], or None if ``optional`` and
    missing. Raises ValueError for anything else."""
    if value is None or value == "":
        if optional:
            return None
        raise ValueError
    if isinstance(value, bool):
        raise ValueError
    number = float(value)
    if not math.isfinite(number):
        if optional:
            return None
        raise ValueError
    number = min(max(number, lo), hi)
    return int(round(number)) if whole else round(number, 1)


def _text(value, size) -> str:
    text = "" if value is None else str(value)
    return "".join(ch for ch in text if ch.isprintable())[:size]


def clean(payload, node_count) -> dict:
    """The fields of a reading, checked and clamped. Raises ValueError with
    the field that is wrong."""
    if not isinstance(payload, dict):
        raise ValueError("body")
    fields = {}

    def take(name, fn):
        try:
            fields[name] = fn(payload.get(name))
        except (TypeError, ValueError):
            raise ValueError(name) from None

    take("node", lambda v: _number(v, -1, 10**6, whole=True))
    if not 1 <= fields["node"] <= node_count:
        raise ValueError("node")
    take("cpu_pct", lambda v: _number(v, 0, 100))
    take("load1", lambda v: _number(v, 0, 10000))
    take("mem_total_mb", lambda v: _number(v, 0, 10**8, whole=True))
    take("mem_used_mb", lambda v: _number(v, 0, fields["mem_total_mb"], whole=True))
    take("gpu_util", lambda v: _number(v, 0, 100, optional=True))
    take("gpu_temp", lambda v: _number(v, -50, 200, optional=True))
    take("gpu_power_w", lambda v: _number(v, 0, 5000, optional=True))
    take("disk_total_gb", lambda v: _number(v or 0, 0, 10**7, whole=True))
    take(
        "disk_used_gb",
        lambda v: _number(v or 0, 0, fields["disk_total_gb"], whole=True),
    )
    fields["agent"] = _text(payload.get("agent"), 20)

    procs = payload.get("procs") or []
    if not isinstance(procs, list):
        raise ValueError("procs")
    kept = []
    for p in procs:
        if not isinstance(p, dict):
            continue
        try:
            kept.append(
                {
                    "pid": _number(p.get("pid"), 0, 2**31, whole=True),
                    "user": _text(p.get("user"), 32),
                    "name": _text(p.get("name"), 64),
                    "rss_mb": _number(p.get("rss_mb") or 0, 0, 10**8, whole=True),
                    "gpu": bool(p.get("gpu")),
                }
            )
        except (TypeError, ValueError):
            continue
    kept.sort(key=lambda p: -p["rss_mb"])
    fields["procs"] = kept[:MAX_PROCS]
    return fields


#: The texts of a technical sheet, with the most characters kept of each.
SPEC_TEXTS = {
    "product": 100,
    "arch": 20,
    "kernel": 100,
    "os": 100,
    "dgx_os": 40,
    "gpu": 100,
    "driver": 40,
    "compute_cap": 10,
    "cuda": 20,
}
#: The most kinds of CPU kept (a DGX Spark has two).
MAX_CPU_KINDS = 8


def clean_specs(value) -> dict:
    """A technical sheet, with only what is known and sane: {} for
    anything that is not one."""
    if not isinstance(value, dict):
        return {}
    out = {}
    for name, size in SPEC_TEXTS.items():
        text = _text(value.get(name), size).strip()
        if text:
            out[name] = text
    try:
        cores = _number(value.get("cores"), 0, 10**5, optional=True, whole=True)
    except (TypeError, ValueError):
        cores = None
    if cores:
        out["cores"] = cores
    cpus = []
    listed = value.get("cpu")
    for cpu in listed if isinstance(listed, list) else []:
        if not isinstance(cpu, dict):
            continue
        model = _text(cpu.get("model"), 100).strip()
        try:
            count = _number(cpu.get("cores"), 0, 10**5, optional=True, whole=True)
        except (TypeError, ValueError):
            count = None
        if model:
            cpus.append({"model": model, "cores": count or None})
    if cpus:
        out["cpu"] = cpus[:MAX_CPU_KINDS]
    return out


def _gb(mb) -> float:
    return round((mb or 0) / 1024, 1)


def _thin(samples, size=MAX_POINTS):
    if len(samples) <= size:
        return samples
    step = len(samples) / size
    picked = [samples[int(i * step)] for i in range(size - 1)]
    return picked + [samples[-1]]


class NodeMonitorService(BaseService):
    def __init__(self):
        super().__init__(NodeSampleRepository())
        self.specs = NodeSpecRepository()

    def record(self, fields, at=None) -> NodeSample:
        at = at or utcnow()
        data = dict(fields)
        data["procs"] = json.dumps(data.get("procs") or [], separators=(",", ":"))
        sample = NodeSample(at=at, **data)
        db.session.add(sample)
        self.repository.prune(
            at - timedelta(minutes=_cfg("NODE_MONITOR_HISTORY_MINUTES", 60))
        )
        db.session.commit()
        return sample

    def record_specs(self, node, specs, at=None) -> None:
        """Keep ``specs`` (as ``clean_specs`` leaves it) as the technical
        sheet of ``node``; an empty one changes nothing."""
        if not specs:
            return
        row = self.specs.get_by_id(node) or NodeSpec(node=node)
        row.specs = json.dumps(specs, separators=(",", ":"), sort_keys=True)
        row.updated_at = at or utcnow()
        db.session.add(row)
        db.session.commit()

    def live(self, *, admin=False, history=False, specs=False, now=None) -> list[dict]:
        """What each machine is doing, for the pages: one dict per machine.
        With ``specs``, also its technical sheet ({} until it sends one)."""
        from splent_io.splent_feature_reservations import timeutil
        from splent_io.splent_feature_reservations.services import ReservationService

        now = now or utcnow()
        stale = _cfg("NODE_MONITOR_STALE_SECONDS", 30)
        window = timedelta(minutes=_cfg("NODE_MONITOR_HISTORY_MINUTES", 60))
        booked = ReservationService().now_by_node()
        sheets = {row.node: row.sheet for row in self.specs.all()} if specs else {}
        out = []
        for n, name in enumerate(node_names(), start=1):
            s = self.repository.latest(n)
            b = booked.get(n) or {"bookings": [], "used": 0, "total": 0}
            age = None if s is None else max(int((now - s.at).total_seconds()), 0)
            node = {
                "n": n,
                "name": name,
                "online": s is not None and age <= stale,
                "seen": age is not None,
                "age": age,
                "booked_gb": b["used"],
                "bookable_gb": b["total"],
                "bookings": [
                    {
                        "who": r.owner_name,
                        "model": r.model,
                        "gb": r.gb_per_node,
                        "until": timeutil.pretty(r.end, False),
                    }
                    for r in b["bookings"]
                ],
            }
            if s is not None:
                node.update(
                    {
                        "cpu": s.cpu_pct,
                        "load": s.load1,
                        "mem_used_gb": _gb(s.mem_used_mb),
                        "mem_total_gb": _gb(s.mem_total_mb),
                        "mem_pct": round(s.mem_used_mb / s.mem_total_mb * 100, 1)
                        if s.mem_total_mb
                        else 0,
                        "gpu": s.gpu_util,
                        "temp": s.gpu_temp,
                        "power": s.gpu_power_w,
                        "disk_used_gb": s.disk_used_gb,
                        "disk_total_gb": s.disk_total_gb,
                        "gpu_procs": sum(1 for p in s.proc_list if p.get("gpu")),
                    }
                )
                if admin:
                    node["procs"] = s.proc_list
            if specs:
                node["specs"] = sheets.get(n) or {}
            if history:
                points = _thin(self.repository.since(n, now - window))
                node["history"] = {
                    "age": [int((now - p.at).total_seconds()) for p in points],
                    "cpu": [p.cpu_pct for p in points],
                    "mem": [_gb(p.mem_used_mb) for p in points],
                    "gpu": [p.gpu_util for p in points],
                }
            out.append(node)
        return out
