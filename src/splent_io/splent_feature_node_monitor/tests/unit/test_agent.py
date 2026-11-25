"""The agent's parsing, from the text the machine's files and nvidia-smi
give. Nothing here needs a DGX Spark."""

from splent_io.splent_feature_node_monitor.agent import spark_agent as agent

STAT_1 = "cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 50 0 50 400 0 0 0 0 0 0\n"
STAT_2 = "cpu  150 0 150 900 0 0 0 0 0 0\n"

MEMINFO = """MemTotal:       124546584 kB
MemFree:         2000000 kB
MemAvailable:   62273292 kB
Buffers:          100000 kB
Cached:         50000000 kB
"""


def test_cpu_use_is_the_share_of_time_not_idle_between_two_readings():
    before = agent.cpu_times(STAT_1)
    after = agent.cpu_times(STAT_2)
    assert before == (800, 1000)
    assert agent.cpu_pct(before, after) == 50.0


def test_iowait_counts_as_idle():
    idle, total = agent.cpu_times("cpu  10 0 10 70 10 0 0 0\n")
    assert (idle, total) == (80, 100)


def test_cpu_use_with_no_time_passed_is_zero():
    t = agent.cpu_times(STAT_1)
    assert agent.cpu_pct(t, t) == 0.0


def test_memory_in_use_is_what_is_not_available():
    total, used = agent.meminfo(MEMINFO)
    assert total == 124546584 // 1024
    assert used == (124546584 - 62273292) // 1024


def test_without_memavailable_free_buffers_and_cache_count_as_available():
    total, used = agent.meminfo(
        "MemTotal: 1048576 kB\nMemFree: 262144 kB\nBuffers: 0 kB\nCached: 262144 kB\n"
    )
    assert (total, used) == (1024, 512)


def test_load_is_the_first_figure():
    assert agent.loadavg("1.52 0.80 0.40 2/900 1234\n") == 1.52


def test_the_gpu_figures_with_na_where_the_spark_has_none():
    assert agent.gpu_query("34, 51, 23.71\n") == {
        "gpu_util": 34.0,
        "gpu_temp": 51.0,
        "gpu_power_w": 23.71,
    }
    assert agent.gpu_query("[N/A], 40, [N/A]\n") == {
        "gpu_util": None,
        "gpu_temp": 40.0,
        "gpu_power_w": None,
    }


def test_no_nvidia_smi_means_no_gpu_figures():
    assert agent.gpu_query("") == {
        "gpu_util": None,
        "gpu_temp": None,
        "gpu_power_w": None,
    }


def test_the_processes_on_the_gpu():
    assert agent.gpu_pids("4242, [N/A]\n77\nNo running processes found\n") == {4242, 77}


def test_a_process_status():
    text = "Name:\tpython3\nState:\tS\nUid:\t1001\t1001\t1001\t1001\nVmRSS:\t  2048000 kB\n"
    assert agent.proc_status(text) == ("python3", 1001, 2048000)
    assert agent.proc_status("Name:\tkthreadd\nUid:\t0\t0\t0\t0\n") == (
        "kthreadd",
        0,
        0,
    )


def test_the_heaviest_processes_first_without_kernel_threads():
    entries = [
        (1, "init", 0, 10240),
        (2, "kthreadd", 0, 0),
        (3, "vllm", 1001, 20480000),
    ]
    out = agent.heaviest(
        entries, {3}, lambda uid: {0: "root", 1001: "ada"}[uid], size=5
    )
    assert out == [
        {"pid": 3, "user": "ada", "name": "vllm", "rss_mb": 20000, "gpu": True},
        {"pid": 1, "user": "root", "name": "init", "rss_mb": 10, "gpu": False},
    ]
    assert len(agent.heaviest(entries, set(), str, size=1)) == 1


def test_without_its_settings_the_agent_does_not_start(monkeypatch, capsys):
    for name in ("SPARK_AGENT_URL", "SPARK_AGENT_TOKEN", "SPARK_AGENT_NODE"):
        monkeypatch.delenv(name, raising=False)
    assert agent.main() == 2
    assert "SPARK_AGENT_URL" in capsys.readouterr().err


def test_a_post_carries_the_token_as_a_bearer(monkeypatch):
    seen = {}

    class Answer:
        status = 204

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        seen["auth"] = req.get_header("Authorization")
        seen["type"] = req.get_header("Content-type")
        seen["body"] = req.data
        return Answer()

    monkeypatch.setattr(agent.urllib.request, "urlopen", fake_urlopen)
    assert (
        agent.post("http://portal/machines/api/telemetry", "s3cret", {"node": 1}) == 204
    )
    assert seen["auth"] == "Bearer s3cret"
    assert seen["type"] == "application/json"
    assert seen["body"] == b'{"node":1}'


LSCPU_SPARK = """Architecture:             aarch64
  CPU op-mode(s):         64-bit
CPU(s):                   20
Vendor ID:                ARM
  Model name:             Cortex-X925
    Model:                1
    Thread(s) per core:   1
    Core(s) per socket:   10
    Socket(s):            1
  Model name:             Cortex-A725
    Model:                1
    Thread(s) per core:   1
    Core(s) per socket:   10
    Socket(s):            1
"""

LSCPU_PC = """Architecture:            x86_64
  Model name:            AMD EPYC 7543 32-Core Processor
    BIOS Model name:     AMD EPYC 7543 32-Core Processor
    Thread(s) per core:  2
    Core(s) per socket:  32
    Socket(s):           2
"""


def test_the_cpu_is_told_by_model_and_cores():
    assert agent.cpu_models(LSCPU_SPARK) == [("Cortex-X925", 10), ("Cortex-A725", 10)]
    assert agent.cpu_models(LSCPU_PC) == [("AMD EPYC 7543 32-Core Processor", 64)]
    assert agent.cpu_models("") == []


def test_os_release_values_come_unquoted():
    text = "PRETTY_NAME=\"Ubuntu 24.04.3 LTS\"\n# comment\nID=ubuntu\nNAME='x'\n"
    assert agent.key_values(text) == {
        "PRETTY_NAME": "Ubuntu 24.04.3 LTS",
        "ID": "ubuntu",
        "NAME": "x",
    }


def test_gpu_specs_from_nvidia_smi():
    assert agent.gpu_specs("NVIDIA GB10, 580.95.05, 12.1\n") == {
        "gpu": "NVIDIA GB10",
        "driver": "580.95.05",
        "compute_cap": "12.1",
    }
    assert agent.gpu_specs("NVIDIA GB10, 580.95.05\n") == {
        "gpu": "NVIDIA GB10",
        "driver": "580.95.05",
    }
    # An older driver that does not know a field says so instead.
    assert agent.gpu_specs('Field "compute_cap" is not a valid field to query.\n') == {}


def test_cuda_version_from_the_header():
    header = (
        "| NVIDIA-SMI 580.95.05   Driver Version: 580.95.05   CUDA Version: 13.0     |"
    )
    assert agent.cuda_version(header) == "13.0"
    assert agent.cuda_version("") == ""


def test_the_sheet_says_only_what_answers(monkeypatch):
    files = {"/etc/os-release": 'PRETTY_NAME="Ubuntu 24.04.3 LTS"\n'}

    def read(path):
        if path not in files:
            raise OSError(path)
        return files[path]

    def run(*args):
        if args[0] == "lscpu":
            return LSCPU_SPARK
        if args == ("nvidia-smi",):
            return "CUDA Version: 13.0"
        if "compute_cap" in args[1]:
            return 'Field "compute_cap" is not a valid field to query.\n'
        return "NVIDIA GB10, 580.95.05\n"

    monkeypatch.setattr(agent, "_read", read)
    monkeypatch.setattr(agent, "_run", run)
    sheet = agent.specs()
    assert sheet["os"] == "Ubuntu 24.04.3 LTS"
    assert sheet["gpu"] == "NVIDIA GB10" and sheet["driver"] == "580.95.05"
    assert sheet["cuda"] == "13.0" and "compute_cap" not in sheet
    assert sheet["cpu"] == [
        {"model": "Cortex-X925", "cores": 10},
        {"model": "Cortex-A725", "cores": 10},
    ]
    assert "product" not in sheet and "dgx_os" not in sheet
    assert sheet["arch"] and sheet["kernel"]
