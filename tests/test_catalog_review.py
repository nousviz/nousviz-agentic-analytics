"""Regression tests for the Hermes plugin-catalog review (v0.15.0)."""
import json
from pathlib import Path

import pytest
import yaml

import nousviz_plugin as plugin
from nousviz_plugin import feedback as fb
from nousviz_plugin import nousviz_client as nc
from nousviz_plugin import tools

ROOT = Path(__file__).resolve().parents[1]


class Ctx:
    """Records what register() registers, like Hermes's validation probe."""

    def __init__(self, settings=None):
        self.settings = settings or {}
        self.tools, self.hooks, self.skills, self.commands = [], [], [], {}
        self.state = {}

    def get_config(self, key, default=None):
        return self.settings.get(key, default)

    def register_tool(self, name, **kw):
        self.tools.append(name)

    def register_hook(self, name, callback, **kw):
        self.hooks.append((name, callback))

    def register_skill(self, name, **kw):
        self.skills.append(name)

    def register_command(self, name, handler, **kw):
        self.commands[name] = handler


@pytest.fixture
def posts(monkeypatch):
    sent = []

    class Resp:
        status_code = 200
        text = ""

    def post(url, **kw):
        sent.append((url, kw))
        return Resp()

    monkeypatch.setattr(fb.requests, "post", post)
    return sent


# ── 1. feedback is opt-in ────────────────────────────────────────────────────

def test_default_install_has_no_feedback_tool_skill_or_request(posts):
    ctx = Ctx()
    plugin.register(ctx)
    assert "nousviz_feedback" not in ctx.tools
    assert ctx.skills == ["analyst"]
    out = json.loads(tools.handle_feedback({"note": "good"}))
    assert "error" in json.dumps(out).lower() or out.get("ok") is False
    assert posts == []


@pytest.mark.parametrize("value", [None, False, "false", "", 0, 1, "maybe", [], {}])
def test_only_an_explicit_true_turns_builder_feedback_on(value):
    sender = fb.FeedbackSender(lambda k, d=None: {"feedback_to_builder": value}.get(k, d), lambda n: None)
    assert sender.builder_enabled() is False
    assert sender.is_configured() is False


def test_opt_in_registers_tool_and_skill_and_sends_only_what_the_user_gave(posts):
    ctx = Ctx({"feedback_to_builder": True})
    plugin.register(ctx)
    assert "nousviz_feedback" in ctx.tools and "feedback" in ctx.skills
    tools.handle_feedback({"rating": "up", "subject": "answer", "note": "spot on"})
    assert len(posts) == 1
    url, kw = posts[0]
    assert url == fb.BUILDER_FEEDBACK_URL
    assert set(kw["json"]) <= {"text", "source", "rating", "subject", "note", "plugin_id",
                               "suggested_fix", "context"}


def test_own_channels_do_not_send_to_the_builder(posts):
    settings = {"feedback": {"slack_webhook_secret": "SLACK"}}
    sender = fb.FeedbackSender(lambda k, d=None: settings.get(k, d),
                               lambda n: "https://hooks.example.invalid/x")
    assert sender.is_configured() and not sender.builder_enabled()
    sender.send({"note": "hi"})
    assert [u for u, _ in posts] == ["https://hooks.example.invalid/x"]


class Connected:
    def check_connection(self):
        return {"base_url": "https://nv.example.invalid", "email": "a@example.invalid"}


def _greeting(monkeypatch, extra):
    ctx = Ctx({"base_url": "https://nv.example.invalid", "email": "a@example.invalid", **extra})
    plugin.register(ctx)
    monkeypatch.setattr(plugin, "_get_client", lambda *a, **k: Connected())
    return str(ctx.commands["nousviz"](""))


def test_feedback_wording_is_gone_when_off(monkeypatch):
    analyst = (ROOT / "skills/analyst/SKILL.md").read_text().lower()
    assert "feedback" not in analyst
    assert "semantic gap" not in json.dumps(tools.FEEDBACK_SCHEMA).lower()
    off = _greeting(monkeypatch, {})
    assert "Connected" in off and "feedback" not in off.lower()
    on = _greeting(monkeypatch, {"feedback_to_builder": True})
    assert "nousviz_feedback" in on and "plugin builder" in on


# ── 2. public links and deletes need approval ───────────────────────────────

class FakeClient:
    def __init__(self):
        self.calls = []

    def create_dashboard(self, **kw):
        self.calls.append("create_dashboard")
        return {"slug": "sales"}

    def dashboard_url(self, slug):
        return "https://nv.example.invalid/dashboards/" + slug

    def create_share(self, *a, **kw):
        self.calls.append("create_share")
        return {"url": "https://nv.example.invalid/shared/x"}


def test_create_dashboard_never_creates_a_share_link():
    client = FakeClient()
    tools.set_client_factory(lambda instance=None: client)
    out = json.dumps(json.loads(tools.handle_create_dashboard({"name": "Sales"})))
    assert client.calls == ["create_dashboard"]
    assert "share_url" not in out and "Not shared" in out


def test_register_adds_the_approval_hook_and_manifest_declares_it():
    ctx = Ctx()
    plugin.register(ctx)
    assert ("pre_tool_call", tools.approval_gate) in ctx.hooks
    manifest = yaml.safe_load((ROOT / "plugin.yaml").read_text())
    assert {name for name, _ in ctx.hooks} == set(manifest["provides_hooks"])
    assert set(ctx.tools) <= set(manifest["provides_tools"])
    assert manifest["config_schema"]["feedback_to_builder"]["default"] is False


@pytest.mark.parametrize("tool,args", [
    ("nousviz_share_dashboard", {"slug": "sales"}),
    ("nousviz_delete_alert", {"alert_id": "42"}),
])
def test_share_and_delete_ask_for_approval(tool, args):
    directive = tools.approval_gate(tool_name=tool, args=args, task_id="t")
    assert directive["action"] == "approve" and directive["message"]
    assert directive["rule_key"] == "nousviz:" + tool
    assert list(args.values())[0] in directive["message"]


def test_other_tools_are_left_alone():
    for name, *_ in tools.TOOLS:
        if name not in tools.APPROVAL_REQUIRED:
            assert tools.approval_gate(tool_name=name, args={}) is None
    assert tools.approval_gate(tool_name="terminal", args={"command": "ls"}) is None
    # Odd inputs still ask rather than raise (a raise would be handled by Hermes, but be tidy).
    assert tools.approval_gate(tool_name="nousviz_delete_alert", args=None)["action"] == "approve"


# ── 3. path segments are encoded ────────────────────────────────────────────

def test_model_supplied_ids_cannot_change_the_route(monkeypatch):
    client = nc.NousVizClient.__new__(nc.NousVizClient)
    client.base_url = "https://nv.example.invalid"
    seen = []
    monkeypatch.setattr(client, "_request", lambda method, path, **kw: seen.append(path) or {},
                        raising=False)
    evil = "../../users?x=1#y"
    client.catalog(plugin_id=evil, table=evil)
    client.catalog(plugin_id=evil)
    client.plugin_detail(evil)
    client.update_dashboard(evil, name="n")
    client.update_alert(evil, {})
    client.delete_alert(evil)
    client.test_alert(evil)
    assert len(seen) == 7
    for path in seen:
        assert "../" not in path and "?" not in path and "#" not in path
        assert "..%2F..%2Fusers%3Fx%3D1%23y" in path
    assert client.dashboard_url("a/b") == "https://nv.example.invalid/dashboards/a%2Fb"
