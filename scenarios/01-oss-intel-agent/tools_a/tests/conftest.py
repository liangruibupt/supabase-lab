import contextlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import handler  # noqa: E402


def make_context(tool, headers=None, encoding="nested", target="oss-intel-tools"):
    """Shape of the Lambda context the Gateway sends (client_context.custom)."""
    custom = {
        "bedrockAgentCoreMessageVersion": "1.0",
        "bedrockAgentCoreAwsRequestId": "req-1",
        "bedrockAgentCoreMcpMessageId": "msg-1",
        "bedrockAgentCoreGatewayId": "gw-1",
        "bedrockAgentCoreTargetId": "tg-1",
        "bedrockAgentCoreToolName": f"{target}___{tool}" if target else tool,
    }
    if headers is not None:
        custom["bedrockAgentCorePropagatedHeaders"] = (
            json.dumps(headers) if encoding == "string" else headers)
    return SimpleNamespace(client_context=SimpleNamespace(custom=custom))


class FakeCursor:
    def __init__(self, log, results):
        self.log, self.results, self.description = log, results, None
        self._rows = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.log.append((sql, params))
        rows = self.results(sql, params)
        self.description = None if rows is None else [("c",)]
        self._rows = rows

    def fetchall(self):
        return self._rows or []


class FakeConn:
    """Records (sql, params) and tracks whether statements ran in a transaction."""

    def __init__(self, results=lambda sql, params: []):
        self.log, self.results, self.in_tx, self.tx_log = [], results, False, []

    @contextlib.contextmanager
    def transaction(self):
        self.in_tx = True
        start = len(self.log)
        yield
        self.tx_log.append(self.log[start:])
        self.in_tx = False

    def cursor(self):
        return FakeCursor(self.log, self.results)


@pytest.fixture
def fakes(monkeypatch):
    ns = SimpleNamespace(tidb=FakeConn(), pg={}, embeds=[])

    def pg_conn(role):
        return ns.pg.setdefault(role, FakeConn(ns.pg_results))

    ns.pg_results = lambda sql, params: []

    def embed(text):
        ns.embeds.append(text)
        return [0.0] * 1023 + [1.0]

    monkeypatch.setattr(handler, "tidb_conn", lambda: ns.tidb)
    monkeypatch.setattr(handler, "pg_conn", pg_conn)
    monkeypatch.setattr(handler, "embed", embed)
    return ns


def call(tool, args=None, **ctx):
    return handler.lambda_handler(args if args is not None else {}, make_context(tool, **ctx))
