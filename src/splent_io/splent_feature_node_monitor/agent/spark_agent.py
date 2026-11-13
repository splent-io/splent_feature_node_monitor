#!/usr/bin/env python3
"""spark-agent: sends what this machine is doing to the portal.

Standard library only, so it is copied as it is to each machine. Every
SPARK_AGENT_INTERVAL seconds (default 5) it reads the CPU (/proc/stat), the
load, the memory (/proc/meminfo: on a DGX Spark the CPU and the GPU share
it, and nvidia-smi says [N/A] for it), the GPU (nvidia-smi), the root disk
and the heaviest processes, and posts them as JSON to SPARK_AGENT_URL with
SPARK_AGENT_TOKEN as a bearer. SPARK_AGENT_NODE is the machine's number in
the portal (1, 2...).

Configuration comes from the environment (systemd reads it from
/etc/spark-agent.env). The token is never written to the log.
"""

import json
import os
import pwd
import subprocess
import sys
import time
import urllib.error
import urllib.request

VERSION = "1.0.0"
MAX_PROCS = 20


# -- parsing (pure, tested) -------------------------------------------------


def cpu_times(stat_text):
    """(idle, total) jiffies from the first line of /proc/stat."""
    for line in stat_text.splitlines():
        if line.startswith("cpu "):
            values = [int(v) for v in line.split()[1:]]
            idle = values[3] + (values[4] if len(values) > 4 else 0)
            # guest and guest_nice are already counted in user and nice.
            total = sum(values[:8])
            return idle, total
    raise ValueError("no cpu line")


def cpu_pct(before, after):
    idle = after[0] - before[0]
    total = after[1] - before[1]
    if total <= 0:
        return 0.0
    return round(max(0.0, min(100.0, (1 - idle / total) * 100)), 1)


def meminfo(text):
    """(total_mb, used_mb): used is what is not available."""
    kb = {}
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts:
            try:
                kb[name.strip()] = int(parts[0])
            except ValueError:
                pass
    total = kb.get("MemTotal", 0)
    available = kb.get("MemAvailable")
    if available is None:
        available = kb.get("MemFree", 0) + kb.get("Buffers", 0) + kb.get("Cached", 0)
    used = max(total - available, 0)
    return total // 1024, used // 1024


def loadavg(text):
    return float(text.split()[0])


def _maybe(value):
    value = value.strip()
    if not value or value.startswith("[") or value.upper() in ("N/A", "NA"):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def gpu_query(csv_text):
    """{gpu_util, gpu_temp, gpu_power_w} from
    nvidia-smi --query-gpu=utilization.gpu,temperature.gpu,power.draw
    --format=csv,noheader,nounits; the first GPU, None where [N/A]."""
    for line in csv_text.splitlines():
        cells = [c for c in line.split(",")]
        if len(cells) >= 3:
            return {
                "gpu_util": _maybe(cells[0]),
                "gpu_temp": _maybe(cells[1]),
                "gpu_power_w": _maybe(cells[2]),
            }
    return {"gpu_util": None, "gpu_temp": None, "gpu_power_w": None}


def gpu_pids(csv_text):
    """The pids from nvidia-smi --query-compute-apps=pid --format=csv,noheader."""
    pids = set()
    for line in csv_text.splitlines():
        head = line.split(",")[0].strip()
        if head.isdigit():
            pids.add(int(head))
    return pids


def proc_status(text):
    """(name, uid, rss_kb) from /proc/<pid>/status; rss 0 for kernel threads."""
    name, uid, rss = "", -1, 0
    for line in text.splitlines():
        if line.startswith("Name:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("Uid:"):
            uid = int(line.split()[1])
        elif line.startswith("VmRSS:"):
            rss = int(line.split()[1])
    return name, uid, rss


def heaviest(entries, on_gpu, user_of, size=MAX_PROCS):
    """entries: [(pid, name, uid, rss_kb)] → the ``size`` largest by RSS,
    as the portal wants them."""
    picked = sorted((e for e in entries if e[3] > 0), key=lambda e: -e[3])[:size]
    return [
        {
            "pid": pid,
            "user": user_of(uid),
            "name": name,
            "rss_mb": rss // 1024,
            "gpu": pid in on_gpu,
        }
        for pid, name, uid, rss in picked
    ]


# -- reading the machine ----------------------------------------------------


def _read(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _run(*args):
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=4, check=False
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


_users = {}


def user_of(uid):
    if uid not in _users:
        try:
            _users[uid] = pwd.getpwuid(uid).pw_name
        except KeyError:
            _users[uid] = str(uid)
    return _users[uid]


def processes():
    out = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            name, uid, rss = proc_status(_read(f"/proc/{entry}/status"))
        except (OSError, ValueError, IndexError):
            continue
        out.append((int(entry), name, uid, rss))
    return out


def reading(node, before):
    """One reading, and the CPU counters to compare the next one with."""
    now = cpu_times(_read("/proc/stat"))
    total_mb, used_mb = meminfo(_read("/proc/meminfo"))
    disk = os.statvfs("/")
    disk_total = disk.f_blocks * disk.f_frsize
    disk_free = disk.f_bavail * disk.f_frsize
    payload = {
        "node": node,
        "agent": VERSION,
        "cpu_pct": cpu_pct(before, now) if before else 0.0,
        "load1": loadavg(_read("/proc/loadavg")),
        "mem_total_mb": total_mb,
        "mem_used_mb": used_mb,
        "disk_total_gb": disk_total // 2**30,
        "disk_used_gb": (disk_total - disk_free) // 2**30,
    }
    payload.update(
        gpu_query(
            _run(
                "nvidia-smi",
                "--query-gpu=utilization.gpu,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits",
            )
        )
    )
    on_gpu = gpu_pids(
        _run("nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader")
    )
    payload["procs"] = heaviest(processes(), on_gpu, user_of)
    return payload, now


def post(url, token, payload, timeout=4):
    body = json.dumps(payload, separators=(",", ":")).encode()
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": f"spark-agent/{VERSION}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.status


def log(message):
    print(message, file=sys.stderr, flush=True)


def main():
    url = os.environ.get("SPARK_AGENT_URL", "").strip()
    token = os.environ.get("SPARK_AGENT_TOKEN", "").strip()
    try:
        node = int(os.environ.get("SPARK_AGENT_NODE", "0"))
        interval = max(float(os.environ.get("SPARK_AGENT_INTERVAL", "5")), 1.0)
    except ValueError:
        node, interval = 0, 5.0
    if not url or not token or node < 1:
        log("spark-agent: set SPARK_AGENT_URL, SPARK_AGENT_TOKEN and SPARK_AGENT_NODE")
        return 2
    log(f"spark-agent {VERSION}: node {node} -> {url} every {interval:g}s")
    before = cpu_times(_read("/proc/stat"))
    time.sleep(1)
    failing = False
    while True:
        started = time.monotonic()
        try:
            payload, before = reading(node, before)
            post(url, token, payload)
            if failing:
                log("spark-agent: the portal answers again")
                failing = False
        except urllib.error.HTTPError as e:
            if not failing:
                log(f"spark-agent: the portal said {e.code}")
            failing = True
        except Exception as e:  # keep going whatever happens
            if not failing:
                log(f"spark-agent: {type(e).__name__}: {e}")
            failing = True
        time.sleep(max(interval - (time.monotonic() - started), 0.5))


if __name__ == "__main__":
    sys.exit(main())
