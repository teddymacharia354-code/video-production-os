"""Bounded read-only vidIQ research over MCP Streamable HTTP."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import math
from threading import Lock
from time import monotonic

import httpx
from pydantic import BaseModel, Field, field_validator

from video_os.core.research import ResearchError

ENDPOINT = "https://mcp.vidiq.com/mcp"
MAX_RESPONSE = 650_000

# Match the schema and purpose advertised at discovery time. Never dispatch arbitrary MCP names.
OPERATIONS = {
    "keywords": ({"keyword", "includeRelated", "mode", "limit"}, ("keyword", "research")),
    "competitors": ({"query", "subscriberCountMin", "breakoutChannel", "limit"}, ("channel", "search")),
    "outliers": ({"keyword", "minOutlierScore", "limit"}, ("outlier",)),
    "trends": ({"titleQuery", "videoFormat", "vphMin", "limit"}, ("trend",)),
    "channel": ({"channelId", "from", "to"}, ("channel", "stats")),
    "balance": (set(), ("balance",)),
}


class VidIQRequest(BaseModel):
    operation: str = Field(min_length=1, max_length=25)
    topic: str = Field(default="", max_length=150)
    channel_id: str | None = Field(default=None, pattern=r"^UC[A-Za-z0-9_-]{22}$")
    region: str = Field(default="US", pattern=r"^[A-Z]{2}$")
    language: str = Field(default="en", pattern=r"^[a-z]{2,3}$")
    duration: str = Field(default="any", pattern=r"^(any|short|long)$")
    days: int = Field(default=30, ge=7, le=180)
    limit: int = Field(default=8, ge=1, le=20)

    @field_validator("operation")
    @classmethod
    def known_operation(cls, value):
        if value not in OPERATIONS:
            raise ValueError("Unknown vidIQ research operation")
        return value


class VidIQError(ResearchError):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


class VidIQResearch:
    def __init__(self, api_key, transport=None):
        self.api_key = api_key
        self.transport = transport
        self.next_probe = 0.0
        self.last_status = {"configured": True, "connected": False, "operations": []}
        self.call_lock = Lock()

    def _post(self, client, method, params=None, notification=False):
        outgoing = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            outgoing["params"] = params
        if not notification:
            outgoing["id"] = 1
        try:
            with client.stream("POST", ENDPOINT, json=outgoing) as response:
                if response.status_code in {401, 403}:
                    raise VidIQError("vidIQ rejected the configured API key or tool access.", 403)
                if response.status_code == 429:
                    raise VidIQError("vidIQ rate-limited this action. Wait before trying again.", 429)
                if response.status_code == 402:
                    raise VidIQError("vidIQ reported an insufficient credit balance.", 402)
                if response.status_code == 404:
                    raise VidIQError("The vidIQ session expired. Start a new research request.", 503)
                response.raise_for_status()
                if session_id := response.headers.get("Mcp-Session-Id"):
                    client.headers["Mcp-Session-Id"] = session_id
                if notification:
                    return {}
                if "text/event-stream" in response.headers.get("content-type", ""):
                    size = 0
                    data = []
                    for line in response.iter_lines():
                        size += len(line)
                        if size > MAX_RESPONSE:
                            break
                        if line.startswith("data:"):
                            data.append(line[5:].lstrip())
                        elif not line and data:
                            event = json.loads("\n".join(data))
                            data.clear()
                            if event.get("id") == outgoing["id"]:
                                return self._rpc_result(event)
                else:
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_RESPONSE:
                            break
                    if len(body) <= MAX_RESPONSE:
                        return self._rpc_result(json.loads(body))
        except httpx.TimeoutException:
            raise VidIQError("vidIQ timed out. The provider may already have processed this request.", 504) from None
        except (httpx.HTTPError, ValueError, AttributeError, TypeError):
            raise VidIQError("vidIQ did not return a usable MCP response.") from None
        raise VidIQError("vidIQ did not return an MCP result within the response limit.")

    @staticmethod
    def _rpc_result(envelope):
        if "result" in envelope and isinstance(envelope["result"], dict):
            return envelope["result"]
        if envelope.get("error", {}).get("code") == -32601:
            raise VidIQError("The requested vidIQ capability is unavailable.", 503)
        raise VidIQError("vidIQ rejected the MCP request.")

    @contextmanager
    def _session(self):
        with httpx.Client(
            transport=self.transport, trust_env=False, follow_redirects=False, timeout=httpx.Timeout(15, connect=4),
            headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json, text/event-stream"},
        ) as client:
            result = self._post(client, "initialize", {
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "Video Production OS", "version": "1"},
            })
            version = result.get("protocolVersion")
            if not isinstance(version, str) or not version:
                raise VidIQError("vidIQ did not negotiate an MCP protocol version.")
            client.headers["MCP-Protocol-Version"] = version
            try:
                self._post(client, "notifications/initialized", notification=True)
                yield client
            finally:
                if "Mcp-Session-Id" in client.headers:
                    try:
                        client.delete(ENDPOINT, timeout=3)
                    except httpx.HTTPError:
                        pass

    def _discover(self, client):
        candidates = []
        cursor = None
        for _ in range(5):
            page = self._post(client, "tools/list", {"cursor": cursor} if cursor else {})
            for tool in page.get("tools", []):
                if tool.get("annotations", {}).get("readOnlyHint") is True:
                    candidates.append(tool)
            cursor = page.get("nextCursor")
            if not cursor:
                break
        mapped = {}
        for operation, (signature, terms) in OPERATIONS.items():
            matches = []
            for tool in candidates:
                schema = tool.get("inputSchema", {})
                title = tool.get("name", "")
                description = tool.get("description", "").casefold()
                name = title.replace("_", " ").replace("-", " ").casefold()
                fields = set(schema.get("properties", {}))
                if not title or not signature <= fields or not all(term in f"{name} {description[:220]}" for term in terms):
                    continue
                if operation == "balance" and fields:
                    continue
                matches.append((sum(term in name for term in terms), title, tool))
            if matches:
                matches.sort(key=lambda item: (-item[0], item[1]))
                mapped[operation] = matches[0][2]
        return mapped

    def status(self, refresh=False):
        if (refresh or monotonic() >= self.next_probe) and self.call_lock.acquire(blocking=False):
            try:
                with self._session() as client:
                    mapped = self._discover(client)
                self._status(mapped)
            except VidIQError as exc:
                self._status({}, exc)
            finally:
                self.call_lock.release()
        return self.last_status

    def _status(self, mapped, error=None):
        self.next_probe = monotonic() + (30 if error else 180)
        self.last_status = {
            "configured": True, "connected": error is None, "operations": sorted(mapped),
            "last_checked_at": datetime.now(timezone.utc).isoformat(),
            "detail": str(error) if error else None,
        }

    @staticmethod
    def _arguments(request, tool):
        topic = request.topic.strip()
        if request.operation not in {"balance", "channel"} and len(topic) < 2:
            raise VidIQError("Enter a research topic with at least two characters.", 422)
        if request.operation == "channel" and not request.channel_id:
            raise VidIQError("Enter a valid YouTube channel ID.", 422)
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=request.days)
        date_start = start.date().isoformat()
        base = {"limit": request.limit}
        options = {
            "keywords": {**base, "keyword": topic, "mode": "research", "country": request.region,
                         "language": request.language, "includeRelated": True},
            "competitors": {**base, "query": topic, "country": [request.region], "languages": [request.language]},
            "outliers": {**base, "keyword": topic, "channelCountry": request.region, "language": request.language},
            "trends": {**base, "titleQuery": topic, "channelCountry": request.region,
                       "videoTitleLanguage": request.language, "videoFormat": request.duration,
                       "videoPublishedAfter": date_start, "sortBy": "recentVph"},
            "channel": {"channelId": request.channel_id, "from": date_start, "to": end.date().isoformat()},
            "balance": {},
        }
        schema = tool["inputSchema"]
        props = schema.get("properties", {})
        values = options[request.operation]
        out = {}
        for key, value in values.items():
            if key not in props:
                continue
            if props[key].get("format") == "date-time" and key == "videoPublishedAfter":
                value = start.isoformat(timespec="seconds")
            choices = props[key].get("enum")
            if choices and value not in choices:
                if key == "videoFormat":
                    alternatives = {"any": ("all", "both", "any", "long"), "short": ("shorts", "short"),
                                    "long": ("long-form", "long", "longform")}
                    value = next((x for x in alternatives[request.duration] if x in choices), None)
                if value not in choices:
                    continue
            out[key] = value
        if set(schema.get("required", [])) - out.keys():
            raise VidIQError("vidIQ advertised a tool schema this workspace cannot safely fill.", 503)
        return out

    def _clean(self, data, depth=0):
        if depth > 13:
            return None
        if isinstance(data, str):
            return data.replace(self.api_key, "[redacted]")[:22_000]
        if isinstance(data, dict):
            return {str(key)[:150]: self._clean(value, depth + 1) for key, value in list(data.items())[:150]
                    if not any(word in str(key).casefold() for word in (
                        "password", "authorization", "apikey", "api_key", "accesstoken", "access_token", "secret",
                    ))}
        if isinstance(data, list):
            return [self._clean(value, depth + 1) for value in data[:75]]
        if isinstance(data, float) and not math.isfinite(data):
            return None
        return data if isinstance(data, (int, float, bool)) else None

    def query(self, request):
        if not self.call_lock.acquire(blocking=False):
            raise VidIQError("Another vidIQ request is in progress. Try again shortly.", 429)
        try:
            with self._session() as client:
                mapped = self._discover(client)
                self._status(mapped)
                tool = mapped.get(request.operation)
                if not tool:
                    raise VidIQError("vidIQ does not currently advertise this read-only capability.", 503)
                args = self._arguments(request, tool)
                response = self._post(client, "tools/call", {"name": tool["name"], "arguments": args})
            if response.get("isError"):
                detail = " ".join(str(item.get("text", "")) for item in response.get("content", [])
                                  if isinstance(item, dict)).casefold()
                if "credit" in detail and any(word in detail for word in ("insufficient", "not enough", "exhausted")):
                    raise VidIQError("vidIQ reported insufficient research credits.", 402)
                if "rate limit" in detail or "too many requests" in detail:
                    raise VidIQError("vidIQ rate-limited this action. Wait before trying again.", 429)
                if "validation" in detail or "invalid" in detail:
                    raise VidIQError("vidIQ rejected one of the requested research filters.", 422)
                raise VidIQError("vidIQ could not complete this research request.", 502)
            data = response.get("structuredContent")
            if data is None:
                text = "\n".join(c.get("text", "") for c in response.get("content", []) if c.get("type") == "text")
                try:
                    data = json.loads(text)
                except ValueError:
                    data = {"text": text}
            observed = datetime.now(timezone.utc)
            credit_keys = {"creditsused", "creditsconsumed", "creditscharged", "creditsspent", "creditcost"}
            exposed = None
            for target in (data, response.get("_meta"), data.get("meta") if isinstance(data, dict) else None):
                if isinstance(target, dict):
                    exposed = next((v for k, v in target.items() if k.replace("_", "").casefold() in credit_keys
                                    and type(v) is int and v >= 0), exposed)
                    billed = target.get("_credits")
                    if request.operation != "balance" and isinstance(billed, dict):
                        exposed = next((v for k, v in billed.items()
                                        if k.replace("_", "").casefold() in credit_keys | {"charged", "consumed", "used"}
                                        and type(v) is int and v >= 0), exposed)
            return {"provider": "vidIQ", "basis": "provider_reported", "observed_at": observed.isoformat(),
                    "operation": request.operation, "tool": tool["name"], "parameters": args,
                    "credits_used": exposed, "result": self._clean(data)}
        except VidIQError as exc:
            if exc.status in {403, 504}:
                self._status({}, exc)
            raise
        finally:
            self.call_lock.release()
