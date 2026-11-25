"""What a reading may say: anything out of range is clamped, anything that
is not a number is refused, the machine has to exist."""

import math

import pytest

from splent_io.splent_feature_node_monitor.services import (
    MAX_CPU_KINDS,
    MAX_PROCS,
    _thin,
    clean,
    clean_specs,
)


def good(**over):
    body = {
        "node": 1,
        "cpu_pct": 12.34,
        "load1": 0.5,
        "mem_total_mb": 121000,
        "mem_used_mb": 40000,
        "gpu_util": 30,
        "gpu_temp": 50,
        "gpu_power_w": 20.5,
        "disk_total_gb": 3600,
        "disk_used_gb": 400,
        "agent": "1.0.0",
        "procs": [
            {"pid": 10, "user": "ada", "name": "vllm", "rss_mb": 30000, "gpu": True}
        ],
    }
    body.update(over)
    return body


def test_a_good_reading_keeps_its_figures():
    f = clean(good(), 2)
    assert f["node"] == 1 and f["cpu_pct"] == 12.3 and f["mem_used_mb"] == 40000
    assert f["procs"][0] == {
        "pid": 10,
        "user": "ada",
        "name": "vllm",
        "rss_mb": 30000,
        "gpu": True,
    }


@pytest.mark.parametrize("node", [0, 3, -1, "x", None, True, 1.5e9])
def test_the_machine_has_to_exist(node):
    with pytest.raises(ValueError):
        clean(good(node=node), 2)


@pytest.mark.parametrize("field", ["cpu_pct", "load1", "mem_total_mb", "mem_used_mb"])
def test_the_core_figures_are_required(field):
    body = good()
    del body[field]
    with pytest.raises(ValueError, match=field):
        clean(body, 2)


@pytest.mark.parametrize("bad", ["abc", [], {}, True])
def test_a_figure_that_is_not_a_number_is_refused(bad):
    with pytest.raises(ValueError, match="cpu_pct"):
        clean(good(cpu_pct=bad), 2)


def test_figures_out_of_range_are_clamped():
    f = clean(good(cpu_pct=250, mem_used_mb=999999, gpu_util=-4, disk_used_gb=10**6), 2)
    assert f["cpu_pct"] == 100
    assert f["mem_used_mb"] == 121000  # never more than the total
    assert f["gpu_util"] == 0
    assert f["disk_used_gb"] == 3600


def test_the_gpu_figures_may_be_missing():
    f = clean(good(gpu_util=None, gpu_temp="", gpu_power_w=float("nan")), 2)
    assert f["gpu_util"] is None and f["gpu_temp"] is None and f["gpu_power_w"] is None


def test_infinity_is_refused_where_a_figure_is_required():
    with pytest.raises(ValueError):
        clean(good(load1=math.inf), 2)


def test_only_the_heaviest_processes_are_kept_and_bad_ones_dropped():
    procs = [{"pid": i, "user": "u", "name": "p", "rss_mb": i} for i in range(50)]
    procs += [
        "junk",
        {"pid": "nope"},
        {"pid": 1, "user": "x" * 100, "name": "a\x00b\nc"},
    ]
    f = clean(good(procs=procs), 2)
    assert len(f["procs"]) == MAX_PROCS
    assert f["procs"][0]["rss_mb"] == 49
    assert all(len(p["user"]) <= 32 for p in f["procs"])


def test_names_lose_control_characters():
    f = clean(
        good(procs=[{"pid": 1, "user": "ada", "name": "a\x00b\nc", "rss_mb": 5}]), 2
    )
    assert f["procs"][0]["name"] == "abc"


@pytest.mark.parametrize("bad", [None, [], "text", 3])
def test_a_body_that_is_not_an_object_is_refused(bad):
    with pytest.raises(ValueError):
        clean(bad, 2)


def test_procs_has_to_be_a_list():
    with pytest.raises(ValueError, match="procs"):
        clean(good(procs={"a": 1}), 2)


def test_long_histories_are_thinned_but_keep_the_last_point():
    points = list(range(1000))
    thin = _thin(points, 120)
    assert len(thin) == 120 and thin[0] == 0 and thin[-1] == 999
    assert _thin([1, 2, 3], 120) == [1, 2, 3]


# -- the technical sheet ----------------------------------------------------


@pytest.mark.parametrize("value", [None, "DGX", 3, ["a"], {}])
def test_what_is_not_a_sheet_is_an_empty_one(value):
    assert clean_specs(value) == {}


def test_a_sheet_keeps_only_what_it_knows():
    sheet = clean_specs(
        {
            "product": "NVIDIA DGX Spark\x00\n",
            "gpu": "x" * 500,
            "cuda": "  ",
            "cores": 20.4,
            "cpu": [{"model": "Cortex-X925", "cores": "10"}, "junk", {"model": ""}],
            "secret": "kept nowhere",
        }
    )
    assert sheet == {
        "product": "NVIDIA DGX Spark",
        "gpu": "x" * 100,
        "cores": 20,
        "cpu": [{"model": "Cortex-X925", "cores": 10}],
    }


@pytest.mark.parametrize("cores", ["many", True, -3, float("nan"), None])
def test_a_sheet_without_sane_cores_leaves_them_out(cores):
    assert "cores" not in clean_specs({"cores": cores, "arch": "aarch64"})


def test_a_sheet_keeps_a_few_kinds_of_cpu():
    sheet = clean_specs({"cpu": [{"model": f"core {i}"} for i in range(50)]})
    assert len(sheet["cpu"]) == MAX_CPU_KINDS
    assert sheet["cpu"][0] == {"model": "core 0", "cores": None}
    assert clean_specs({"cpu": "Cortex"}) == {}
