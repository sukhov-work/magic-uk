"""API providers behind one call: complete(system, messages, images, model, effort, max_tokens, **settings) -> Reply.
Plain HTTPS through requests, no vendor SDK. Keys come from the environment and are never printed.
messages: [{"role": "user"|"assistant", "content": text, "images": [paths]}]; `images` go with the last user message."""
import base64, email.utils, importlib.util, json, mimetypes, os, pathlib, random, re, threading, time
import requests

ANTHROPIC_VERSION = "2026-10-21"
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}
PERMANENT = ("insufficient_quota", "billing_hard_limit_reached", "enforced_spend_limit_reached")
GOOGLE_LEVEL = {"xhigh": "high", "max": "high"}
GOOGLE_STOPPED = {"SAFETY", "RECITATION", "LANGUAGE", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}
FAKE = None


class Reply(str):
    """The reply text, with tokens_in and tokens_out when the vendor reports them, truncated when the
    output limit cut it off, and served: the model the vendor says answered."""
    def __new__(cls, text, tokens_in=None, tokens_out=None, truncated=False, stop="", served=""):
        r = super().__new__(cls, text)
        r.tokens_in, r.tokens_out, r.truncated, r.stop, r.served = tokens_in, tokens_out, truncated, stop, served or ""
        return r


class Failed(Exception):
    """A request the provider rejected or cannot serve. Retrying does not help."""


class Retry(Exception):
    """A rate limit, an overload or a network error. wait: the seconds the provider asked for."""
    def __init__(self, msg, wait=None):
        super().__init__(msg)
        self.wait = wait


def complete(system, messages, images=(), model="", effort="", max_tokens=None, **settings):
    """settings: provider, base_url, api_key_env, timeout_minutes, retries, retry_delay, script, and
    on_call(outcome, seconds, reply) called once per attempt."""
    p = settings.get("provider") or "anthropic"
    drive = DRIVERS.get(p)
    if not drive:
        raise Failed(f"unknown provider '{p}' ({', '.join(DRIVERS)})")
    msgs = _attach(messages, images)
    tries, delay = int(settings.get("retries", 6)), float(settings.get("retry_delay", 2.0))
    hook = settings.get("on_call") or (lambda outcome, seconds, reply: None)
    for n in range(tries + 1):
        t0 = time.time()
        try:
            r = drive(system, msgs, model, effort, max_tokens, settings)
        except Retry as e:
            if n == tries:
                hook(f"error: gave up after {tries + 1} attempts: {e}", time.time() - t0, None)
                raise Failed(f"{p}: gave up after {tries + 1} attempts: {e}")
            hook(f"retry: {e}", time.time() - t0, None)
            time.sleep(_wait(e.wait, delay, n))
            continue
        except Failed as e:
            hook(f"error: {e}", time.time() - t0, None)
            raise
        hook("truncated" if r.truncated else "ok", time.time() - t0, r)
        return r


def _wait(asked, delay, n):
    if asked is not None:
        return min(max(asked, 0.0), 900.0)
    return min(60.0, delay * 2 ** n) * (0.5 + random.random() / 2)


def _attach(messages, images):
    msgs = [dict(m, images=list(m.get("images") or [])) for m in messages]
    if images:
        last = next(m for m in reversed(msgs) if m["role"] == "user")
        last["images"] += list(images)
    return msgs


def _image(path):
    mt = mimetypes.guess_type(str(path))[0] or "image/jpeg"
    return mt, base64.b64encode(pathlib.Path(path).read_bytes()).decode("ascii")


def _key(s, names):
    names = (s["api_key_env"],) if s.get("api_key_env") else names
    for k in names:
        if (os.environ.get(k) or "").strip():
            return os.environ[k].strip()
    raise Failed(f"{s.get('provider')}: no API key; set {' or '.join(names)} in the environment")


def _retry_after(r):
    v = (r.headers.get("retry-after") or "").strip()
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        try:
            return max(0.0, email.utils.parsedate_to_datetime(v).timestamp() - time.time())
        except (TypeError, ValueError):
            return None


def _error_text(r):
    try:
        e = r.json().get("error")
        if isinstance(e, dict):
            return str(e.get("message") or e.get("type") or e.get("status") or e)[:400]
        if e:
            return str(e)[:400]
    except ValueError:
        pass
    return r.text[:400].strip() or r.reason


def _post(url, headers, body, s, stream=False):
    timeout = float(s.get("timeout_minutes") or 30) * 60
    try:
        r = requests.post(url, headers=headers, json=body, timeout=(30, timeout), stream=stream)
    except (requests.ConnectionError, requests.Timeout) as e:
        raise Retry(f"network: {type(e).__name__}")
    except (requests.RequestException, ValueError) as e:
        raise Failed(f"request not sent: {type(e).__name__} (a malformed URL or key?)")
    if r.status_code < 400:
        return r
    msg = _error_text(r)
    permanent = any(c in r.text for c in PERMANENT) or r.headers.get("x-should-retry") == "false"
    if (r.status_code in RETRY_STATUS or r.status_code >= 500) and not permanent:
        raise Retry(f"HTTP {r.status_code}: {msg}", _retry_after(r))
    raise Failed(f"HTTP {r.status_code}: {msg}")


def _sse(r):
    data = []
    for raw in r.iter_lines():
        line = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        if not line:
            if data:
                yield json.loads("\n".join(data))
                data = []
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        yield json.loads("\n".join(data))


def anthropic(system, msgs, model, effort, max_tokens, s):
    """Messages API, streamed: long outputs at high effort outlast a plain request."""
    key = _key(s, ("ANTHROPIC_API_KEY",))
    url = (s.get("base_url") or "https://api.anthropic.com").rstrip("/") + "/v1/messages"
    out = []
    for m in msgs:
        c = [{"type": "image", "source": {"type": "base64", "media_type": mt, "data": b}}
             for mt, b in map(_image, m["images"])]
        out.append({"role": m["role"], "content": c + [{"type": "text", "text": m["content"]}]})
    body = {"model": model, "max_tokens": int(max_tokens or 64000), "stream": True, "messages": out}
    if system:
        body["system"] = system
    if effort:
        body["output_config"] = {"effort": effort}
    headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION, "content-type": "application/json"}
    r = _post(url, headers, body, s, stream=True)
    text, stop, tin, tout, served = [], "", None, None, ""
    try:
        for ev in _sse(r):
            t = ev.get("type")
            if t == "message_start":
                served = (ev.get("message") or {}).get("model") or ""
                u = (ev.get("message") or {}).get("usage") or {}
                tin = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            elif t == "content_block_delta" and (ev.get("delta") or {}).get("type") == "text_delta":
                text.append(ev["delta"].get("text", ""))
            elif t == "message_delta":
                stop = (ev.get("delta") or {}).get("stop_reason") or stop
                tout = (ev.get("usage") or {}).get("output_tokens", tout)
            elif t == "error":
                e = ev.get("error") or {}
                if e.get("type") in ("overloaded_error", "api_error", "rate_limit_error", "timeout_error"):
                    raise Retry(f"stream error: {e.get('type')}: {e.get('message', '')}")
                raise Failed(f"stream error: {e.get('type')}: {e.get('message', '')}")
    except (requests.RequestException, ValueError) as e:
        raise Retry(f"stream broken: {type(e).__name__}")
    if stop == "refusal":
        raise Failed("the model declined the request (stop_reason refusal)")
    if not stop:
        raise Retry("the stream ended without a stop reason")
    return Reply("".join(text), tin, tout, stop in ("max_tokens", "model_context_window_exceeded"), stop, served)


def openai(system, msgs, model, effort, max_tokens, s):
    """Responses API."""
    key = _key(s, ("OPENAI_API_KEY",))
    url = (s.get("base_url") or "https://api.openai.com/v1").rstrip("/") + "/responses"
    inp = []
    for m in msgs:
        if m["role"] == "user":
            c = [{"type": "input_text", "text": m["content"]}]
            c += [{"type": "input_image", "image_url": f"data:{mt};base64,{b}", "detail": "high"}
                  for mt, b in map(_image, m["images"])]
        else:
            c = m["content"]
        inp.append({"role": m["role"], "content": c})
    body = {"model": model, "input": inp, "store": False}
    if system:
        body["instructions"] = system
    if max_tokens:
        body["max_output_tokens"] = int(max_tokens)
    if effort:
        body["reasoning"] = {"effort": effort}
    r = _post(url, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, body, s)
    d = r.json()
    parts = [c for it in d.get("output") or [] if it.get("type") == "message" for c in it.get("content") or []]
    text = "".join(c.get("text", "") for c in parts if c.get("type") == "output_text")
    status, why = d.get("status"), (d.get("incomplete_details") or {}).get("reason")
    if why == "content_filter" or (not text and any(c.get("type") == "refusal" for c in parts)):
        raise Failed("the model declined the request")
    if status not in ("completed", "incomplete"):
        raise Failed(f"response status {status}: {(d.get('error') or {}).get('message', '')}")
    u = d.get("usage") or {}
    return Reply(text, u.get("input_tokens"), u.get("output_tokens"), status == "incomplete" and why == "max_output_tokens",
                 why or status, d.get("model"))


def google(system, msgs, model, effort, max_tokens, s):
    """Gemini generateContent."""
    key = _key(s, ("GEMINI_API_KEY", "GOOGLE_API_KEY"))
    base = (s.get("base_url") or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
    contents = []
    for m in msgs:
        parts = [{"inline_data": {"mime_type": mt, "data": b}} for mt, b in map(_image, m["images"])]
        contents.append({"role": "model" if m["role"] == "assistant" else "user", "parts": parts + [{"text": m["content"]}]})
    body = {"contents": contents}
    if system:
        body["system_instruction"] = {"parts": [{"text": system}]}
    gen = {}
    if max_tokens:
        gen["maxOutputTokens"] = int(max_tokens)
    if effort:
        e = str(effort)
        gen["thinkingConfig"] = {"thinkingBudget": int(e)} if re.fullmatch(r"-?\d+", e) else {"thinkingLevel": GOOGLE_LEVEL.get(e, e)}
    if gen:
        body["generationConfig"] = gen
    r = _post(f"{base}/models/{model}:generateContent", {"x-goog-api-key": key, "Content-Type": "application/json"}, body, s)
    d = r.json()
    block = (d.get("promptFeedback") or {}).get("blockReason")
    if block:
        raise Failed(f"the prompt was blocked ({block})")
    cands = d.get("candidates") or []
    if not cands:
        raise Retry("no candidates in the reply")
    c, why = cands[0], cands[0].get("finishReason") or ""
    if why in GOOGLE_STOPPED:
        raise Failed(f"generation stopped ({why})")
    text = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts") or [] if not p.get("thought"))
    u = d.get("usageMetadata") or {}
    tout = (u.get("candidatesTokenCount") or 0) + (u.get("thoughtsTokenCount") or 0) if u else None
    return Reply(text, u.get("promptTokenCount"), tout, why in ("MAX_TOKENS", "CONTINUATION"), why, d.get("modelVersion"))


def compat(system, msgs, model, effort, max_tokens, s):
    """Chat Completions at any base URL: local servers and gateways."""
    base = (s.get("base_url") or "").rstrip("/")
    if not base:
        raise Failed("openai-compatible needs base_url in the role settings")
    headers = {"Content-Type": "application/json"}
    if s.get("api_key_env"):
        headers["Authorization"] = f"Bearer {_key(s, ())}"
    out = [{"role": "system", "content": system}] if system else []
    for m in msgs:
        c = m["content"]
        if m["images"]:
            c = [{"type": "text", "text": c}] + [{"type": "image_url", "image_url": {"url": f"data:{mt};base64,{b}"}}
                                                 for mt, b in map(_image, m["images"])]
        out.append({"role": m["role"], "content": c})
    body = {"model": model, "messages": out}
    if max_tokens:
        body["max_tokens"] = int(max_tokens)
    if effort:
        body["reasoning_effort"] = effort
    d = _post(base + "/chat/completions", headers, body, s).json()
    ch = (d.get("choices") or [{}])[0]
    msg, why = ch.get("message") or {}, ch.get("finish_reason") or ""
    if why == "content_filter" or (msg.get("refusal") and not msg.get("content")):
        raise Failed("the model declined the request")
    u = d.get("usage") or {}
    return Reply(msg.get("content") or "", u.get("prompt_tokens"), u.get("completion_tokens"), why == "length", why,
                 d.get("model"))


def fake(system, msgs, model, effort, max_tokens, s):
    """Offline provider. FAKE (a callable) or settings['script']: a .json file of replies keyed by an id found in
    the request, a .py file with reply(system, messages, **kw), or 'echo'. A reply is text or a dict:
    {"text": ..., "truncated": true}, {"error": "rate_limit"|"overloaded"|"network"} (retried) or {"error": "rejected"}."""
    fn = FAKE or _script(str(s.get("script") or os.environ.get("MB_FAKE_SCRIPT") or "echo"))
    out = fn(system, msgs, model=model, effort=effort, max_tokens=max_tokens)
    if isinstance(out, str):
        return Reply(out)
    if out.get("error") in ("rate_limit", "overloaded", "network"):
        raise Retry(f"fake {out['error']}", out.get("wait", 0))
    if out.get("error"):
        raise Failed(f"fake {out['error']}")
    t = out.get("text", "")
    return Reply(t, out.get("tokens_in"), out.get("tokens_out"), bool(out.get("truncated")), out.get("stop", ""),
                 out.get("model"))


_scripts, _script_lock = {}, threading.Lock()


def _script(src):
    with _script_lock:
        if src not in _scripts:
            _scripts[src] = _load(src)
        return _scripts[src]


def _load(src):
    if src == "echo":
        return _echo
    path = pathlib.Path(src)
    if path.suffix == ".py":
        spec = importlib.util.spec_from_file_location("mb_fake_script", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.reply
    table = {k: list(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
    lock = threading.Lock()

    def reply(system, msgs, **kw):
        text = next(m for m in reversed(msgs) if m["role"] == "user")["content"]
        with lock:
            k = next((k for k in table if k != "*" and k in text), "*")
            q = table.get(k)
            if not q:
                return {"error": "the script has no reply for this request"}
            return q.pop(0) if len(q) > 1 else q[0]
    return reply


def _echo(system, msgs, **kw):
    """Sends each requested file back unchanged: a dry run of the machinery, no model."""
    text = next(m for m in reversed(msgs) if m["role"] == "user")["content"]
    head = re.search(r"^(?:Units|Pages): (.+)$", text, re.M)
    ids = head.group(1).split() if head else []
    blocks = {}
    for kind, i, body in re.findall(r"<<<(TARGET|CURRENT|SOURCE|WITNESS) (\S+)>>>\n(.*?)\n?<<<END>>>", text, re.S):
        blocks.setdefault(i, {})[kind] = body
    out = []
    for i in ids:
        b = blocks.get(i, {})
        body = b.get("TARGET") or b.get("CURRENT") or b.get("SOURCE")
        if body is None:
            lines = [re.sub(r"^y\d+ x\d+ \| ", "", x) for x in b.get("WITNESS", "").splitlines()]
            body = f"<!-- page {i} | printed - | starts_mid no | ends_mid no -->\n\n" + "\n\n".join(x for x in lines if x.strip())
        out.append(f"<<<FILE {i}>>>\n{body.strip()}\n<<<END>>>\n<<<NOTES {i}>>>\n<<<END>>>")
    return "\n".join(out)


DRIVERS = {"anthropic": anthropic, "openai": openai, "google": google, "openai-compatible": compat, "fake": fake}
