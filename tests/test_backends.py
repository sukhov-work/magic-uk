"""Role settings, ./mb backends, and each API provider against a local HTTP stub that checks the request shape
taken from the vendor's documentation. No key and no network beyond 127.0.0.1."""
import base64, http.server, json, os, tempfile, threading
import pytest
import yaml
from conftest import mb

os.environ["MB_WORK"] = tempfile.mkdtemp(prefix="mb-test-")  # mbk.common reads the work at import; never works/
from mbk.backends import providers as P, resolve, ROLE  # noqa: E402

KEY = "sk-test-not-a-real-key-7f3a"
IMG = b"\xff\xd8\xff\xe0fake-jpeg-bytes"


class Stub:
    """Answers POSTs from a list of (status, body, headers); body may be a list of SSE events. Records requests."""

    def __init__(self, replies):
        self.replies, self.seen = list(replies), []
        stub = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("content-length") or 0)
                stub.seen.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                  "body": json.loads(self.rfile.read(n) or b"{}")})
                status, body, headers = stub.replies.pop(0) if len(stub.replies) > 1 else stub.replies[0]
                if isinstance(body, list):
                    data = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in body).encode()
                    ctype = "text/event-stream"
                else:
                    data, ctype = json.dumps(body).encode(), "application/json"
                self.send_response(status)
                self.send_header("content-type", ctype)
                self.send_header("content-length", str(len(data)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def stub():
    made = []

    def make(*replies):
        s = Stub(replies)
        made.append(s)
        return s
    yield make
    for s in made:
        s.close()


@pytest.fixture
def img(tmp_path):
    f = tmp_path / "page.jpg"
    f.write_bytes(IMG)
    return f


def call(provider, url, monkeypatch, img=None, env=None, **kw):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    for k, v in (env or {}).items():
        monkeypatch.setenv(k, v)
    outcomes = []
    settings = dict(provider=provider, base_url=url, retry_delay=0.01, retries=3,
                    on_call=lambda outcome, seconds, reply: outcomes.append(outcome))
    settings.update(kw.pop("settings", {}))
    r = P.complete(kw.pop("system", "SYSTEM TEXT"), [{"role": "user", "content": "USER TEXT"}],
                   [img] if img else [], kw.pop("model", "model-x"), kw.pop("effort", "xhigh"),
                   kw.pop("max_tokens", 1000), **settings)
    return r, outcomes


def sse(*texts, stop="end_turn"):
    ev = [{"type": "message_start", "message": {"usage": {"input_tokens": 11, "cache_read_input_tokens": 4}}},
          {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}]
    ev += [{"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": t}} for t in texts]
    ev += [{"type": "ping"}, {"type": "content_block_stop", "index": 0},
           {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 7}},
           {"type": "message_stop"}]
    return 200, ev, {}


# ---------- role settings ----------

def test_defaults_are_claude_code_with_anthropic_models():
    for role in ROLE.values():
        s = resolve(role, {})
        assert (s["backend"], s["provider"], s["effort"]) == ("claude-code", "anthropic", "xhigh")
    assert resolve("translator", {})["model"] == "claude-opus-5-5"
    assert resolve("reviewer", {})["model"] == "fable", "a claude-code role shows the alias its agent front matter uses"
    assert resolve("reviewer", {"backend": "api"})["model"] == "claude-fable-5-2"


def test_backends_and_the_agent_front_matter_name_the_same_model(workspace, tmp_path):
    inst = tmp_path / "agents-out"
    mb(workspace, "agents", env={"MB_AGENTS_DIR": str(inst)})
    lines = {l.split()[0]: l for l in mb(workspace, "backends").splitlines()}
    for role in ROLE.values():
        fm = yaml.safe_load((inst / f"{role}.md").read_text(encoding="utf-8").split("---\n")[1])
        assert f"backend=claude-code provider=anthropic model={fm['model']} effort={fm['effort']} " in lines[role]
    assert "model=fable effort=xhigh" in lines["reviewer"]


def test_other_vendors_get_no_model_and_presets_imply_provider():
    cf = {"backend": "api", "roles": {"translator": {"provider": "openai"}, "editor": {"backend": "cli", "command": "codex"},
                                      "reviewer": {"backend": "cli"}, "transcriber": {"backend": "cli", "command": ["x", "{message}"]}}}
    t, e, r, x = (resolve(k, cf) for k in ("translator", "editor", "reviewer", "transcriber"))
    assert (t["backend"], t["provider"], t["model"], t["effort"]) == ("api", "openai", "", "")
    assert (e["provider"], e["model"]) == ("openai", "")
    assert (r["command"], r["provider"], r["model"]) == ("claude", "anthropic", "claude-fable-5-2")
    assert (x["provider"], x["model"], x["command"]) == ("", "", ["x", "{message}"])


def test_limits_come_from_the_role_then_the_profile():
    cf = {"max_tokens": 5000, "timeout_minutes": 7, "roles": {"editor": {"max_tokens": 900, "script": "s.json"}}}
    assert resolve("editor", cf)["max_tokens"] == 900 and resolve("editor", cf)["script"] == "s.json"
    assert resolve("translator", cf)["max_tokens"] == 5000 and resolve("translator", cf)["timeout_minutes"] == 7


def test_backends_command_reports_usability_and_never_prints_a_key(workspace):
    p = yaml.safe_load((workspace / "profile.yaml").read_text())
    p["roles"] = {"transcriber": {"backend": "api", "provider": "google", "model": "placeholder-g"},
                  "translator": {"backend": "api", "provider": "openai", "model": "placeholder-o"},
                  "editor": {"backend": "api", "provider": "anthropic"},
                  "reviewer": {"backend": "cli", "command": ["definitely-not-a-command-x9", "{message}"]}}
    (workspace / "profile.yaml").write_text(yaml.safe_dump(p))
    out = mb(workspace, "backends", env={"OPENAI_API_KEY": KEY, "ANTHROPIC_API_KEY": "", "GEMINI_API_KEY": "",
                                          "GOOGLE_API_KEY": ""})
    lines = {l.split()[0]: l for l in out.splitlines()}
    assert "usable=no (no key: set GEMINI_API_KEY or GOOGLE_API_KEY)" in lines["transcriber"]
    assert "provider=openai model=placeholder-o" in lines["translator"] and "usable=yes (OPENAI_API_KEY is set)" in lines["translator"]
    assert "model=claude-opus-5-5 effort=xhigh usable=no" in lines["editor"]
    assert "usable=no" in lines["reviewer"] and "not found on PATH" in lines["reviewer"]
    assert KEY not in out


def test_each_provider_reports_the_model_that_served(stub, monkeypatch):
    a, o, g, c = sse("x"), openai_reply("x"), gemini_reply("x"), chat_reply("x")
    a[1][0]["message"]["model"], o[1]["model"], g[1]["modelVersion"], c[1]["model"] = "sa", "so", "sg", "sc"
    for provider, reply, env, want in (("anthropic", a, {"ANTHROPIC_API_KEY": KEY}, "sa"),
                                       ("openai", o, {"OPENAI_API_KEY": KEY}, "so"),
                                       ("google", g, {"GEMINI_API_KEY": KEY}, "sg"), ("openai-compatible", c, {}, "sc")):
        assert call(provider, stub(reply).url, monkeypatch, env=env)[0].served == want, provider
    assert call("anthropic", stub(sse("y")).url, monkeypatch, env={"ANTHROPIC_API_KEY": KEY})[0].served == ""


# ---------- anthropic ----------

def test_anthropic_request_shape_and_stream(stub, img, monkeypatch):
    s = stub(sse("Hello ", "world"))
    r, outcomes = call("anthropic", s.url, monkeypatch, img, env={"ANTHROPIC_API_KEY": KEY}, model="claude-opus-5-5")
    q = s.seen[0]
    assert q["path"] == "/v1/messages"
    assert q["headers"]["x-api-key"] == KEY and q["headers"]["anthropic-version"] == "2026-10-21"
    b = q["body"]
    assert (b["model"], b["max_tokens"], b["stream"], b["system"]) == ("claude-opus-5-5", 1000, True, "SYSTEM TEXT")
    assert b["output_config"] == {"effort": "xhigh"} and "thinking" not in b and "temperature" not in b
    c = b["messages"][0]["content"]
    assert c[0] == {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                "data": base64.b64encode(IMG).decode()}}
    assert c[1] == {"type": "text", "text": "USER TEXT"}
    assert r == "Hello world" and (r.tokens_in, r.tokens_out, r.truncated) == (15, 7, False)
    assert outcomes == ["ok"]


def test_anthropic_max_tokens_stop_is_truncation(stub, monkeypatch):
    s = stub(sse("cut", stop="max_tokens"))
    r, outcomes = call("anthropic", s.url, monkeypatch, env={"ANTHROPIC_API_KEY": KEY})
    assert r.truncated and outcomes == ["truncated"]


def test_anthropic_retries_overload_rate_limit_and_stream_errors(stub, monkeypatch):
    err = [{"type": "message_start", "message": {"usage": {}}},
           {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}]
    s = stub((529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}, {}),
             (429, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow"}}, {"retry-after": "0"}),
             (200, err, {}), sse("fine"))
    r, outcomes = call("anthropic", s.url, monkeypatch, env={"ANTHROPIC_API_KEY": KEY})
    assert r == "fine" and len(s.seen) == 4
    assert [o.split(":")[0] for o in outcomes] == ["retry", "retry", "retry", "ok"]


def test_anthropic_rejects_fast_and_names_no_key(stub, monkeypatch):
    s = stub((400, {"type": "error", "error": {"type": "invalid_request_error", "message": "max_tokens: bad"}}, {}))
    with pytest.raises(P.Failed) as e:
        call("anthropic", s.url, monkeypatch, env={"ANTHROPIC_API_KEY": KEY})
    assert "HTTP 400" in str(e.value) and "max_tokens: bad" in str(e.value) and KEY not in str(e.value)
    assert len(s.seen) == 1


def test_anthropic_spend_cap_is_not_retried(stub, monkeypatch):
    s = stub((429, {"type": "error", "error": {"type": "rate_limit_error", "message": "cap",
                                               "details": {"error_code": "enforced_spend_limit_reached"}}}, {}))
    with pytest.raises(P.Failed):
        call("anthropic", s.url, monkeypatch, env={"ANTHROPIC_API_KEY": KEY})
    assert len(s.seen) == 1


def test_anthropic_refusal_fails(stub, monkeypatch):
    s = stub(sse("", stop="refusal"))
    with pytest.raises(P.Failed, match="declined"):
        call("anthropic", s.url, monkeypatch, env={"ANTHROPIC_API_KEY": KEY})


def test_missing_key_fails_before_any_request(stub, monkeypatch):
    s = stub(sse("x"))
    with pytest.raises(P.Failed, match="ANTHROPIC_API_KEY"):
        call("anthropic", s.url, monkeypatch)
    with pytest.raises(P.Failed, match="MY_KEY"):
        call("openai", s.url, monkeypatch, env={"OPENAI_API_KEY": KEY}, settings={"api_key_env": "MY_KEY"})
    assert s.seen == []


def test_a_malformed_key_is_trimmed_or_refused_without_showing_it(stub, monkeypatch):
    s = stub(sse("fine"))
    assert call("anthropic", s.url, monkeypatch, env={"ANTHROPIC_API_KEY": " " + KEY + "\n"})[0] == "fine"
    assert s.seen[0]["headers"]["x-api-key"] == KEY
    bad = "sk-first\nsk-SECRETPART-after-newline"
    with pytest.raises(P.Failed) as e:
        call("anthropic", s.url, monkeypatch, env={"ANTHROPIC_API_KEY": bad})
    assert "SECRETPART" not in str(e.value) and "sk-first" not in str(e.value)


def test_network_error_is_retried_then_fails(monkeypatch):
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    with pytest.raises(P.Failed, match="gave up after 2 attempts"):
        call("anthropic", f"http://127.0.0.1:{port}", monkeypatch, env={"ANTHROPIC_API_KEY": KEY}, settings={"retries": 1})


# ---------- openai ----------

def openai_reply(text, status="completed", reason=None):
    return 200, {"status": status, "incomplete_details": {"reason": reason} if reason else None,
                 "output": [{"type": "reasoning", "summary": []},
                            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text, "annotations": []}]}],
                 "usage": {"input_tokens": 20, "output_tokens": 30, "output_tokens_details": {"reasoning_tokens": 10}}}, {}


def test_openai_responses_request_shape(stub, img, monkeypatch):
    s = stub(openai_reply("Привіт"))
    r, _ = call("openai", s.url + "/v1", monkeypatch, img, env={"OPENAI_API_KEY": KEY}, model="placeholder-model", effort="high")
    q = s.seen[0]
    assert q["path"] == "/v1/responses" and q["headers"]["authorization"] == f"Bearer {KEY}"
    b = q["body"]
    assert (b["model"], b["instructions"], b["max_output_tokens"], b["reasoning"], b["store"]) == \
        ("placeholder-model", "SYSTEM TEXT", 1000, {"effort": "high"}, False)
    c = b["input"][0]
    assert c["role"] == "user" and c["content"][0] == {"type": "input_text", "text": "USER TEXT"}
    assert c["content"][1]["type"] == "input_image"
    assert c["content"][1]["image_url"] == "data:image/jpeg;base64," + base64.b64encode(IMG).decode()
    assert r == "Привіт" and (r.tokens_in, r.tokens_out, r.truncated) == (20, 30, False)


def test_openai_incomplete_is_truncation_and_quota_is_final(stub, monkeypatch):
    s = stub(openai_reply("half", "incomplete", "max_output_tokens"))
    r, _ = call("openai", s.url, monkeypatch, env={"OPENAI_API_KEY": KEY})
    assert r.truncated
    s2 = stub((429, {"error": {"message": "You exceeded your current quota", "code": "insufficient_quota"}}, {}))
    with pytest.raises(P.Failed, match="quota"):
        call("openai", s2.url, monkeypatch, env={"OPENAI_API_KEY": KEY})
    assert len(s2.seen) == 1
    s3 = stub((503, {"error": {"message": "overloaded", "code": "server_is_overloaded"}}, {"retry-after": "0"}),
              openai_reply("ok"))
    assert call("openai", s3.url, monkeypatch, env={"OPENAI_API_KEY": KEY})[0] == "ok" and len(s3.seen) == 2


# ---------- google ----------

def gemini_reply(text, finish="STOP"):
    return 200, {"candidates": [{"content": {"role": "model", "parts": [{"text": "thinking...", "thought": True},
                                                                        {"text": text}]},
                                 "finishReason": finish}],
                 "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 4, "thoughtsTokenCount": 3}}, {}


def test_google_generate_content_request_shape(stub, img, monkeypatch):
    s = stub(gemini_reply("Добре"))
    r, _ = call("google", s.url + "/v1beta", monkeypatch, img, env={"GOOGLE_API_KEY": KEY}, model="placeholder-gemini")
    q = s.seen[0]
    assert q["path"] == "/v1beta/models/placeholder-gemini:generateContent" and q["headers"]["x-goog-api-key"] == KEY
    b = q["body"]
    assert b["system_instruction"] == {"parts": [{"text": "SYSTEM TEXT"}]}
    assert b["contents"][0]["role"] == "user"
    assert b["contents"][0]["parts"] == [{"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(IMG).decode()}},
                                        {"text": "USER TEXT"}]
    assert b["generationConfig"] == {"maxOutputTokens": 1000, "thinkingConfig": {"thinkingLevel": "high"}}
    assert r == "Добре" and (r.tokens_in, r.tokens_out, r.truncated) == (9, 7, False)


def test_google_budget_truncation_and_blocks(stub, monkeypatch):
    s = stub(gemini_reply("cut", "MAX_TOKENS"))
    r, _ = call("google", s.url, monkeypatch, env={"GEMINI_API_KEY": KEY}, effort="2048")
    assert r.truncated and s.seen[0]["body"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 2048}
    s2 = stub((200, {"promptFeedback": {"blockReason": "SAFETY"}}, {}))
    with pytest.raises(P.Failed, match="blocked"):
        call("google", s2.url, monkeypatch, env={"GEMINI_API_KEY": KEY})
    s3 = stub((429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "rate"}}, {}), gemini_reply("ok"))
    assert call("google", s3.url, monkeypatch, env={"GEMINI_API_KEY": KEY})[0] == "ok"


# ---------- openai-compatible ----------

def chat_reply(text, finish="stop"):
    return 200, {"choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": finish}],
                 "usage": {"prompt_tokens": 5, "completion_tokens": 6}}, {}


def test_openai_compatible_request_shape(stub, img, monkeypatch):
    s = stub(chat_reply("ok"), chat_reply("cut", "length"))
    r, _ = call("openai-compatible", s.url + "/v1", monkeypatch, img, model="local-model", effort="")
    q = s.seen[0]
    assert q["path"] == "/v1/chat/completions" and "authorization" not in q["headers"]
    b = q["body"]
    assert b["messages"][0] == {"role": "system", "content": "SYSTEM TEXT"}
    assert b["messages"][1]["content"][0] == {"type": "text", "text": "USER TEXT"}
    assert b["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert b["max_tokens"] == 1000 and "reasoning_effort" not in b
    assert r == "ok" and (r.tokens_in, r.tokens_out) == (5, 6)
    r2, _ = call("openai-compatible", s.url + "/v1", monkeypatch, env={"GW_KEY": KEY}, effort="low",
                 settings={"api_key_env": "GW_KEY"})
    assert r2.truncated and s.seen[1]["headers"]["authorization"] == f"Bearer {KEY}"
    assert s.seen[1]["body"]["reasoning_effort"] == "low"


# ---------- fake ----------

def test_fake_json_script_queues_by_id_and_retries(tmp_path, monkeypatch):
    f = tmp_path / "script.json"
    f.write_text(json.dumps({"u002": [{"error": "rate_limit"}, "second u002"], "u001": ["only u001"],
                             "*": [{"text": "cut", "truncated": True}]}))
    run = lambda text: P.complete("S", [{"role": "user", "content": text}], [], "m", "", None, provider="fake",
                                  script=str(f), retry_delay=0.01)
    assert run("Units: u002") == "second u002"
    assert run("Units: u001") == run("again u001") == "only u001"
    assert run("Units: u009").truncated


def test_fake_callable_python_script_and_echo(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "FAKE", lambda system, msgs, **kw: {"error": "rejected"})
    with pytest.raises(P.Failed):
        P.complete("S", [{"role": "user", "content": "x"}], [], "m", "", None, provider="fake")
    monkeypatch.setattr(P, "FAKE", None)
    py = tmp_path / "s.py"
    py.write_text("def reply(system, msgs, **kw):\n    return system + '|' + str(len(msgs[-1]['images']))\n")
    assert P.complete("S", [{"role": "user", "content": "x"}], ["a.jpg"], "m", "", None, provider="fake", script=str(py)) == "S|1"
    msg = "Units: u001\n<<<SOURCE u001>>>\nsrc text\n<<<END>>>\n<<<TARGET u001>>>\ntarget text\n<<<END>>>"
    echo = P.complete("S", [{"role": "user", "content": msg}], [], "m", "", None, provider="fake", script="echo")
    assert "<<<FILE u001>>>\ntarget text\n<<<END>>>" in echo
