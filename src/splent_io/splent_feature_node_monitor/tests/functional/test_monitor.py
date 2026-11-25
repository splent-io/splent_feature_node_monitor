"""The agents' endpoint, the live readings and the pages that show them."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from splent_framework.db import db
from splent_framework.helpers.test_helpers_auth import login
from splent_io.splent_feature_auth.models import User
from splent_io.splent_feature_node_monitor.models import NodeSample, NodeSpec
from splent_io.splent_feature_node_monitor.services import NodeMonitorService
from splent_io.splent_feature_reservations.models import CONFIRMED, Reservation

TOKEN = "t0ken-for-tests"


@pytest.fixture(autouse=True)
def setup(test_app, monkeypatch):
    for key, value in {
        "RESERVATIONS_NODES": "Spark 1,Spark 2",
        "RESERVATIONS_NODE_MEMORY_GB": 110,
        "RESERVATIONS_TIMEZONE": "Europe/Madrid",
        "NODE_MONITOR_TOKEN": TOKEN,
        "NODE_MONITOR_STALE_SECONDS": 30,
        "NODE_MONITOR_HISTORY_MINUTES": 60,
        "NODE_MONITOR_POLL_SECONDS": 5,
    }.items():
        monkeypatch.setitem(test_app.config, key, value)
    with test_app.app_context():
        db.session.query(NodeSample).delete()
        db.session.query(NodeSpec).delete()
        db.session.query(Reservation).delete()
        db.session.commit()


@pytest.fixture
def client(test_client):
    yield test_client
    test_client.get("/logout")


def _user(app, email, role="user"):
    with app.app_context():
        found = db.session.query(User).filter_by(email=email).first()
        if found:
            return found.id
        user = User(email=email, active=True, role=role)
        user.set_password("test1234")
        db.session.add(user)
        db.session.commit()
        return user.id


def _reading(node=1, **over):
    body = {
        "node": node,
        "cpu_pct": 25,
        "load1": 1.5,
        "mem_total_mb": 124000,
        "mem_used_mb": 51200,
        "gpu_util": 40,
        "gpu_temp": 55,
        "gpu_power_w": 30,
        "disk_total_gb": 3600,
        "disk_used_gb": 900,
        "agent": "1.0.0",
        "procs": [
            {"pid": 7, "user": "ada", "name": "vllm", "rss_mb": 40960, "gpu": True},
            {"pid": 8, "user": "root", "name": "dockerd", "rss_mb": 300, "gpu": False},
        ],
    }
    body.update(over)
    return body


def _post(client, body, token=TOKEN, **kw):
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    data = body if isinstance(body, (bytes, str)) else json.dumps(body)
    return client.post(
        "/machines/api/telemetry",
        data=data,
        headers=headers,
        content_type="application/json",
        **kw,
    )


def _utc(delta=timedelta()):
    return datetime.now(timezone.utc).replace(tzinfo=None) + delta


# -- the agents' endpoint ----------------------------------------------------


def test_a_reading_with_the_token_is_stored(test_app, client):
    assert _post(client, _reading()).status_code == 204
    with test_app.app_context():
        s = db.session.query(NodeSample).one()
        assert (s.node, s.cpu_pct, s.mem_used_mb, s.gpu_util) == (1, 25, 51200, 40)
        assert s.proc_list[0]["name"] == "vllm"


def test_without_a_token_configured_nothing_is_accepted(test_app, client, monkeypatch):
    monkeypatch.setitem(test_app.config, "NODE_MONITOR_TOKEN", "")
    assert _post(client, _reading()).status_code == 503
    assert _post(client, _reading(), token="").status_code == 503


@pytest.mark.parametrize("token", [None, "", "wrong", TOKEN + "x", TOKEN[:-1]])
def test_a_wrong_or_missing_token_is_refused(test_app, client, token):
    assert _post(client, _reading(), token=token).status_code == 401
    with test_app.app_context():
        assert db.session.query(NodeSample).count() == 0


def test_the_scheme_has_to_be_bearer(client):
    r = client.post(
        "/machines/api/telemetry",
        data=json.dumps(_reading()),
        headers={"Authorization": f"Basic {TOKEN}"},
        content_type="application/json",
    )
    assert r.status_code == 401


def test_the_endpoint_needs_no_csrf_token_and_no_session(client):
    # The CSRF guard is global; the agents have neither a session nor a form.
    assert _post(client, _reading(node=2)).status_code == 204


@pytest.mark.parametrize(
    "body",
    [b"not json", b"[1,2]", b"null", _reading(node=3), _reading(cpu_pct="lots")],
)
def test_a_bad_reading_is_refused(test_app, client, body):
    assert _post(client, body).status_code == 400
    with test_app.app_context():
        assert db.session.query(NodeSample).count() == 0


def test_a_huge_reading_is_refused(client):
    body = _reading(agent="x" * (70 * 1024))
    assert _post(client, body).status_code == 413


def test_only_post_is_allowed(client):
    assert client.get("/machines/api/telemetry").status_code == 405


def test_readings_older_than_the_history_are_forgotten(test_app):
    with test_app.app_context():
        service = NodeMonitorService()
        from splent_io.splent_feature_node_monitor.services import clean

        fields = clean(_reading(), 2)
        service.record(fields, at=_utc(-timedelta(minutes=90)))
        service.record(fields, at=_utc(-timedelta(minutes=30)))
        service.record(fields)
        assert db.session.query(NodeSample).count() == 2


# -- the live readings -------------------------------------------------------


def test_the_live_readings_need_an_account(client):
    r = client.get("/machines/api/live")
    assert r.status_code in (302, 401)


def test_a_machine_that_never_reported_has_no_data(test_app, client):
    _user(test_app, "ada@us.es")
    login(client, "ada@us.es", "test1234")
    nodes = client.get("/machines/api/live").get_json()["nodes"]
    assert [n["name"] for n in nodes] == ["Spark 1", "Spark 2"]
    assert all(not n["online"] and not n["seen"] for n in nodes)


def test_the_live_readings_say_what_each_machine_does(test_app, client):
    _user(test_app, "ada@us.es")
    _post(client, _reading(node=2, gpu_util=None))
    login(client, "ada@us.es", "test1234")
    r = client.get("/machines/api/live")
    assert r.headers["Cache-Control"] == "no-store"
    one, two = r.get_json()["nodes"]
    assert not one["online"]
    assert two["online"] and two["age"] <= 2
    assert two["cpu"] == 25 and two["gpu"] is None and two["mem_used_gb"] == 50.0
    assert two["mem_total_gb"] == 121.1 and two["mem_pct"] == 41.3
    assert two["gpu_procs"] == 1
    # Who runs what is for the administrators.
    assert "procs" not in two and "history" not in two


def test_a_machine_that_stopped_reporting_is_offline(test_app, client):
    _user(test_app, "ada@us.es")
    with test_app.app_context():
        from splent_io.splent_feature_node_monitor.services import clean

        NodeMonitorService().record(
            clean(_reading(), 2), at=_utc(-timedelta(seconds=45))
        )
    login(client, "ada@us.es", "test1234")
    one = client.get("/machines/api/live").get_json()["nodes"][0]
    assert one["seen"] and not one["online"] and one["age"] >= 45
    assert one["cpu"] == 25  # the last thing it said is still shown


def test_administrators_see_the_processes(test_app, client):
    _user(test_app, "boss@us.es", role="admin")
    _post(client, _reading())
    login(client, "boss@us.es", "test1234")
    one = client.get("/machines/api/live").get_json()["nodes"][0]
    assert [p["name"] for p in one["procs"]] == ["vllm", "dockerd"]


def test_the_history_comes_when_asked(test_app, client):
    _user(test_app, "ada@us.es")
    for cpu in (10, 20, 30):
        _post(client, _reading(cpu_pct=cpu))
    login(client, "ada@us.es", "test1234")
    one = client.get("/machines/api/live?history=1").get_json()["nodes"][0]
    assert one["history"]["cpu"] == [10, 20, 30]
    assert one["history"]["mem"] == [50.0, 50.0, 50.0]
    assert len(one["history"]["age"]) == 3


def test_the_memory_booked_now_is_next_to_the_real_use(test_app, client):
    uid = _user(test_app, "ada@us.es")
    with test_app.app_context():
        db.session.add(
            Reservation(
                user_id=uid,
                model="Qwen/Qwen2.5-32B-Instruct",
                memory_gb=40,
                mode="model",
                nodes="1",
                status=CONFIRMED,
                start=_utc(-timedelta(hours=1)).replace(microsecond=0),
                end=_utc(timedelta(hours=2)).replace(microsecond=0),
            )
        )
        db.session.commit()
    _post(client, _reading())
    login(client, "ada@us.es", "test1234")
    one, two = client.get("/machines/api/live").get_json()["nodes"]
    assert one["booked_gb"] == 40 and one["bookable_gb"] == 110
    assert one["bookings"][0]["model"] == "Qwen/Qwen2.5-32B-Instruct"
    assert one["bookings"][0]["gb"] == 40
    assert two["booked_gb"] == 0 and two["bookings"] == []


# -- the pages ---------------------------------------------------------------


def test_the_machines_page_needs_an_account(client):
    assert client.get("/machines").status_code == 302


def test_the_machines_page_shows_each_machine(test_app, client):
    _user(test_app, "ada@us.es")
    _post(client, _reading())
    login(client, "ada@us.es", "test1234")
    html = client.get("/machines").get_data(as_text=True)
    assert 'data-nm-card="1"' in html and 'data-nm-card="2"' in html
    assert "Spark 1" in html and "Spark 2" in html
    assert "En línea" in html and "Sin datos todavía" in html
    assert "50 GB" in html
    # Not an administrator: no processes.
    assert "vllm" not in html


def test_administrators_see_the_processes_on_the_page(test_app, client):
    _user(test_app, "boss@us.es", role="admin")
    _post(client, _reading())
    login(client, "boss@us.es", "test1234")
    html = client.get("/machines").get_data(as_text=True)
    assert "vllm" in html and "dockerd" in html


def test_every_page_has_the_chip_and_the_script_once_signed_in(test_app, client):
    _user(test_app, "ada@us.es")
    login(client, "ada@us.es", "test1234")
    html = client.get("/calendar").get_data(as_text=True)
    assert "data-nm-chip" in html
    assert 'data-nm-chip-node="2"' in html
    assert "/machines/api/live" in html
    # Every inline script and style carries the page's nonce.
    assert html.count('id="nm-words" nonce="') == 1


def test_the_live_script_asks_for_history_only_on_the_machines_page(test_app, client):
    _user(test_app, "ada@us.es")
    login(client, "ada@us.es", "test1234")
    calendar = client.get("/calendar").get_data(as_text=True)
    machines = client.get("/machines").get_data(as_text=True)
    assert '+ (false ? "?history=1"' in calendar
    assert '+ (true ? "?history=1"' in machines


def test_visitors_get_neither_chip_nor_script(client):
    html = client.get("/").get_data(as_text=True)
    assert "data-nm-chip" not in html and "/machines/api/live" not in html


def test_the_menu_has_the_machines_page(test_app, client):
    _user(test_app, "ada@us.es")
    login(client, "ada@us.es", "test1234")
    html = client.get("/calendar").get_data(as_text=True)
    assert 'href="/machines"' in html and "Equipos" in html


def test_the_page_reads_in_english(test_app, client, monkeypatch):
    supported = list(test_app.config.get("BABEL_SUPPORTED_LOCALES") or ["en"])
    if "en" not in supported:
        monkeypatch.setitem(
            test_app.config, "BABEL_SUPPORTED_LOCALES", [*supported, "en"]
        )
    _user(test_app, "ada@us.es")
    login(client, "ada@us.es", "test1234")
    with client.session_transaction() as session:
        session["locale"] = "en"
    html = client.get("/machines").get_data(as_text=True)
    assert "Machines" in html and "No data yet" in html


# -- the technical sheet ----------------------------------------------------

SPARK = {
    "product": "NVIDIA DGX Spark",
    "arch": "aarch64",
    "kernel": "6.11.0-1016-nvidia",
    "cores": 20,
    "os": "Ubuntu 24.04.3 LTS",
    "dgx_os": "7.2.3",
    "cpu": [
        {"model": "Cortex-X925", "cores": 10},
        {"model": "Cortex-A725", "cores": 10},
    ],
    "gpu": "NVIDIA GB10",
    "driver": "580.95.05",
    "compute_cap": "12.1",
    "cuda": "13.0",
}


def _sheet(app, node):
    with app.app_context():
        row = db.session.get(NodeSpec, node)
        return None if row is None else row.sheet


def test_a_reading_may_bring_the_technical_sheet(test_app, client):
    assert _post(client, _reading(specs=SPARK)).status_code == 204
    assert _sheet(test_app, 1) == SPARK
    # The readings in between do not carry it, and it stays.
    _post(client, _reading())
    assert _sheet(test_app, 1) == SPARK
    # A new one replaces it.
    _post(client, _reading(specs={"product": "NVIDIA DGX Spark", "cuda": "13.1"}))
    assert _sheet(test_app, 1) == {"product": "NVIDIA DGX Spark", "cuda": "13.1"}
    assert _sheet(test_app, 2) is None


@pytest.mark.parametrize("specs", ["DGX", ["a"], {"nonsense": 1}, {"cores": "many"}])
def test_a_bad_sheet_does_not_lose_the_reading(test_app, client, specs):
    assert _post(client, _reading(specs=specs)).status_code == 204
    with test_app.app_context():
        assert db.session.query(NodeSample).count() == 1
    assert _sheet(test_app, 1) is None


def test_the_live_readings_leave_the_sheet_out(test_app, client):
    _user(test_app, "ada@us.es")
    _post(client, _reading(specs=SPARK))
    login(client, "ada@us.es", "test1234")
    for node in client.get("/machines/api/live?history=1").get_json()["nodes"]:
        assert "specs" not in node


def test_the_machines_page_shows_the_technical_sheet(test_app, client):
    _user(test_app, "ada@us.es")
    _post(client, _reading(specs=SPARK))
    login(client, "ada@us.es", "test1234")
    html = client.get("/machines").get_data(as_text=True)
    assert html.count("Ficha técnica") == 2
    for shown in (
        "<dt>Modelo</dt><dd>NVIDIA DGX Spark</dd>",
        "<dd>Cortex-X925 · 10 núcleos</dd><dd>Cortex-A725 · 10 núcleos</dd>",
        "<dd>NVIDIA GB10 · capacidad de cómputo 12.1</dd>",
        "<dd>580.95.05</dd>",
        "<dt>CUDA</dt><dd>13.0</dd>",
        "<dd>Ubuntu 24.04.3 LTS</dd>",
        "<dt>DGX OS</dt><dd>7.2.3</dd>",
        "<dd>121 GB</dd>",
    ):
        assert shown in html, shown
    # Spark 2 has not sent its sheet.
    assert html.count("La máquina aún no la ha enviado.") == 1


def test_a_sheet_with_only_the_cores_says_them(test_app, client):
    _user(test_app, "ada@us.es")
    _post(client, _reading(specs={"cores": 8, "arch": "x86_64"}))
    login(client, "ada@us.es", "test1234")
    html = client.get("/machines").get_data(as_text=True)
    assert "<dt>CPU</dt><dd>8 núcleos</dd>" in html
    assert "<dd>x86_64</dd>" in html


def test_other_features_add_rows_to_the_sheet(test_app, client, monkeypatch):
    from markupsafe import Markup

    seen = []

    def rows(node):
        seen.append(node)
        return Markup(f"<dt>Rack</dt><dd>B{node}</dd>")

    real = test_app.jinja_env.globals["get_template_hooks"]

    def hooks(name, *args, **kwargs):
        found = list(real(name, *args, **kwargs))
        return found + [rows] if name == "node_monitor.machine.specs" else found

    monkeypatch.setitem(test_app.jinja_env.globals, "get_template_hooks", hooks)
    _user(test_app, "ada@us.es")
    login(client, "ada@us.es", "test1234")
    html = client.get("/machines").get_data(as_text=True)
    assert seen == [1, 2]
    # Even before the machines send their sheet.
    assert "<dt>Rack</dt><dd>B1</dd>" in html and "<dt>Rack</dt><dd>B2</dd>" in html
    assert "La máquina aún no la ha enviado." not in html
