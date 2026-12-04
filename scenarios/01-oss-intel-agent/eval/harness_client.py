"""Small adapter around the AgentCore harness data-plane API (InvokeHarness).

Source: https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_InvokeHarness.html
and the boto3 >= 1.44 service model (`bedrock-agentcore`, op InvokeHarness):
- request: harnessArn, qualifier (endpoint, DEFAULT if omitted),
  runtimeSessionId (33-100 chars, reuse across turns), runtimeUserId,
  actorId, messages=[{"role":"user","content":[{"text":...}]}]
- response: event stream `stream` of messageStart / contentBlockStart
  (toolUse | toolResult) / contentBlockDelta (text | toolUse.input |
  toolResult[] | reasoningContent) / contentBlockStop / messageStop /
  metadata (usage, metrics.latencyMs) / exception events.

Identity: runtimeUserId does not reach the Gateway Lambda. The trusted channel is
a per-invocation `tools`/`allowedTools` override (see header_override_tools),
verified in phase 2 (infra/DEPLOYMENT.md §3.1).
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field

EXCEPTION_EVENTS = ("internalServerException", "validationException", "runtimeClientError")


@dataclass
class Turn:
    text: str = ""
    tool_calls: list[dict] = field(default_factory=list)  # {id,name,server,input,result,status}
    usage: dict = field(default_factory=dict)
    service_latency_ms: int = 0
    latency_ms: float = 0.0
    stop_reasons: list[str] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    n_events: int = 0

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _maybe_json(s: str):
    try:
        return json.loads(s)
    except (TypeError, json.JSONDecodeError):
        return s


def parse_stream(events) -> Turn:
    """Fold InvokeHarness stream events into a Turn (pure; unit-tested).

    Text is taken from assistant text deltas. Tool calls are keyed by
    toolUseId: toolUse blocks give name/input, toolResult blocks give the
    result. Usage is summed over metadata events (one per model call).
    """
    t = Turn()
    blocks: dict[int, dict] = {}          # contentBlockIndex -> open block
    calls: dict[str, dict] = {}           # toolUseId -> call
    order: list[str] = []
    text_parts: list[str] = []
    usage: dict[str, int] = {}
    for ev in events:
        t.n_events += 1
        if "contentBlockStart" in ev:
            cbs = ev["contentBlockStart"]
            start = cbs.get("start", {})
            idx = cbs.get("contentBlockIndex", -1)
            if "toolUse" in start:
                tu = start["toolUse"]
                tid = tu.get("toolUseId") or f"anon-{len(order)}"
                if tid not in calls:
                    calls[tid] = {"id": tid, "name": tu.get("name", ""), "server": tu.get("serverName"),
                                  "type": tu.get("type"), "input_raw": "", "result": [], "status": None}
                    order.append(tid)
                blocks[idx] = {"kind": "toolUse", "id": tid}
            elif "toolResult" in start:
                tr = start["toolResult"]
                tid = tr.get("toolUseId") or f"anon-{len(order)}"
                if tid not in calls:
                    calls[tid] = {"id": tid, "name": "", "server": None, "type": None,
                                  "input_raw": "", "result": [], "status": None}
                    order.append(tid)
                calls[tid]["status"] = tr.get("status")
                blocks[idx] = {"kind": "toolResult", "id": tid}
            else:
                blocks[idx] = {"kind": "text"}
        elif "contentBlockDelta" in ev:
            cbd = ev["contentBlockDelta"]
            d = cbd.get("delta", {})
            b = blocks.get(cbd.get("contentBlockIndex", -1), {"kind": "text"})
            if "text" in d and b["kind"] == "text":
                text_parts.append(d["text"])
            elif "toolUse" in d and b["kind"] == "toolUse":
                calls[b["id"]]["input_raw"] += d["toolUse"].get("input", "")
            elif "toolResult" in d and b["kind"] == "toolResult":
                for item in d["toolResult"]:
                    if "json" in item:
                        calls[b["id"]]["result"].append(item["json"])
                    elif "text" in item:
                        calls[b["id"]]["result"].append(_maybe_json(item["text"]))
        elif "contentBlockStop" in ev:
            blocks.pop(ev["contentBlockStop"].get("contentBlockIndex", -1), None)
        elif "messageStart" in ev:
            # Separate assistant messages so the final answer reads cleanly.
            if text_parts and not text_parts[-1].endswith("\n"):
                text_parts.append("\n")
        elif "messageStop" in ev:
            t.stop_reasons.append(ev["messageStop"].get("stopReason"))
        elif "metadata" in ev:
            md = ev["metadata"]
            for k, v in (md.get("usage") or {}).items():
                usage[k] = usage.get(k, 0) + int(v or 0)
            t.service_latency_ms += int((md.get("metrics") or {}).get("latencyMs", 0) or 0)
        else:
            for k in EXCEPTION_EVENTS:
                if k in ev:
                    t.errors.append({"type": k, "message": ev[k].get("message")})
    for tid in order:
        c = calls[tid]
        raw = c.pop("input_raw")  # always drop it, also for empty input (list_categories)
        c["input"] = _maybe_json(raw) if raw else {}
        t.tool_calls.append(c)
    t.text = "".join(text_parts).strip()
    t.usage = usage
    return t


USER_HEADER = "x-oss-intel-user-id"


def header_override_tools(harness_tools: list[dict], gateway_urls: dict[str, str], user_uuid: str,
                          region: str = "us-east-1") -> list[dict]:
    """The harness's own tool list with each agentcore_gateway tool replaced by a
    same-named remote_mcp tool on the Gateway URL (SigV4) carrying the identity header.

    Phase 2 finding (infra/DEPLOYMENT.md §3.1): the configured agentcore_gateway tool
    has no headers field and runtimeUserId never reaches the Lambda; this per-invocation
    override does (identity_source=header). Same names keep the harness's allowedTools
    selectors (@intel, @gw/tools___save_memory, ...) valid. Other tools are passed
    unchanged, so B's Supabase Authorization stays a ${arn:...} reference.
    `gateway_urls` maps gatewayArn -> MCP URL.
    """
    out = []
    for t in harness_tools:
        if t.get("type") == "agentcore_gateway":
            arn = t["config"]["agentCoreGateway"]["gatewayArn"]
            t = {"type": "remote_mcp", "name": t["name"], "config": {"remoteMcp": {
                "url": gateway_urls[arn],
                "headers": {USER_HEADER: user_uuid},
                "outboundAuth": {"awsIam": {"service": "bedrock-agentcore", "region": region}}}}}
        out.append(t)
    return out


def harness_id_from_arn(arn: str) -> str:
    """arn:...:harness/<id>[/harness-endpoint/<name>] -> <id>."""
    return arn.split(":harness/", 1)[1].split("/", 1)[0]


def new_session_id(*parts: str) -> str:
    """runtimeSessionId: [a-zA-Z0-9][a-zA-Z0-9-_]*, 33..100 chars."""
    safe = "-".join("".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in p) for p in parts)
    sid = f"eval-{safe}-{uuid.uuid4().hex}"
    return sid[-100:] if len(sid) > 100 else sid


class HarnessClient:
    def __init__(self, region: str = "us-east-1", qualifier: str | None = None):
        import boto3
        from botocore.config import Config
        self.region = region
        self.qualifier = qualifier
        self.client = boto3.client("bedrock-agentcore", region_name=region,
                                   config=Config(read_timeout=300, retries={"max_attempts": 2}))
        self._control = None
        self._harness: dict[str, dict] = {}
        self._gw_urls: dict[str, str] = {}

    def header_tools(self, harness_arn: str, user_uuid: str) -> tuple[list[dict], list[str]]:
        """(tools, allowedTools) for a per-invocation override carrying the identity header.

        GetHarness and GetGateway are read once per harness / gateway and cached.
        """
        import boto3
        if self._control is None:
            self._control = boto3.client("bedrock-agentcore-control", region_name=self.region)
        if harness_arn not in self._harness:
            self._harness[harness_arn] = self._control.get_harness(
                harnessId=harness_id_from_arn(harness_arn))["harness"]
        h = self._harness[harness_arn]
        for t in h.get("tools", []):
            if t.get("type") == "agentcore_gateway":
                arn = t["config"]["agentCoreGateway"]["gatewayArn"]
                if arn not in self._gw_urls:
                    self._gw_urls[arn] = self._control.get_gateway(
                        gatewayIdentifier=arn.rsplit("/", 1)[1])["gatewayUrl"]
        return (header_override_tools(h.get("tools", []), self._gw_urls, user_uuid, self.region),
                list(h.get("allowedTools") or []))

    def invoke(self, harness_arn: str, session_id: str, user_id: str, text: str,
               tools: list[dict] | None = None, allowed_tools: list[str] | None = None) -> Turn:
        kw = dict(harnessArn=harness_arn, runtimeSessionId=session_id,
                  runtimeUserId=user_id,
                  messages=[{"role": "user", "content": [{"text": text}]}])
        if self.qualifier:
            kw["qualifier"] = self.qualifier
        if tools is not None:
            kw["tools"] = tools
        if allowed_tools is not None:
            kw["allowedTools"] = allowed_tools
        t0 = time.perf_counter()
        try:
            resp = self.client.invoke_harness(**kw)
            turn = parse_stream(resp["stream"])
        except Exception as e:  # recorded, not raised: one failed question must not stop the run
            turn = Turn(errors=[{"type": type(e).__name__, "message": str(e)[:500]}])
        turn.latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        return turn
