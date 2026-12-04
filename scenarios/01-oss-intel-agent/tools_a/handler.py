"""oss-intel-tools: one Lambda behind an AgentCore Gateway Lambda target.

Contract (SPEC.md section 4; Gateway format per
https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-add-target-lambda.html):
- `event` is the map of tool arguments (inputSchema properties) and nothing else.
- `context.client_context.custom["bedrockAgentCoreToolName"]` holds the tool
  name as `<target_name>___<tool_name>`; we strip the prefix.
- Identity: the Gateway does not pass the caller's identity to a Lambda target.
  The only documented channel is header propagation
  (`bedrockAgentCorePropagatedHeaders`, a dict with JSON_NESTED or a JSON
  string with JSON_STRING). We read USER_HEADER from there and fall back to the
  `user_id` tool argument (known weakness: the agent can forge it).

Secrets never reach logs: we log tool names, identity source and error
classes only.
"""
import json
import logging
import os
import re
import ssl
import uuid
from datetime import date, datetime, timedelta, timezone

log = logging.getLogger()
log.setLevel(logging.INFO)

# ---------------------------------------------------------------- constants
TOOL_DELIMITER = "___"
USER_HEADER = "x-oss-intel-user-id"
MAX_OUTPUT_BYTES = 8 * 1024

CATEGORIES = ("vector-db", "llm-inference", "agent-framework", "database",
              "data-engineering", "devtools")
EVENT_TYPES = ("WatchEvent", "ForkEvent", "PullRequestEvent", "IssuesEvent")
MEMORY_KINDS = ("preference", "note")
# Last day of the dataset is 2026-10-19 (SPEC section 2); windows end at the
# exclusive bound 2026-10-20 00:00 UTC and count `days` days back.
DATASET_END = datetime(2026, 10, 20)
DEMO_USERS = {
    "alice": "11111111-1111-4111-8111-111111111111",
    "bob": "22222222-2222-4222-8222-222222222222",
}
REPO_RE = re.compile(r"^[a-z0-9_.-]{1,100}/[a-z0-9_.-]{1,154}$")

EMBED_MODEL = "amazon.titan-embed-text-v2:0"
EMBED_DIM = 1024
SECRET_TIDB = "oss-intel/tidb-ro"
SECRET_SUPABASE = "oss-intel/supabase"
# Local override: env var name -> file path holding the same JSON keys as the
# secret (JSON object or key=value lines; keys are matched case-insensitively).
LOCAL_SECRET_ENV = {
    SECRET_TIDB: "OSS_INTEL_SECRET_FILE_TIDB_RO",
    SECRET_SUPABASE: "OSS_INTEL_SECRET_FILE_SUPABASE",
}


class ToolError(Exception):
    """Input or identity problem; message is safe to return to the agent."""


# ---------------------------------------------------------------- validation
def _check_keys(args, allowed):
    extra = sorted(set(args) - set(allowed))
    if extra:
        raise ToolError(f"unknown argument(s): {', '.join(extra)}")


def _int(args, name, lo, hi, default=None):
    v = args.get(name, default)
    if v is None:
        raise ToolError(f"{name} is required")
    if isinstance(v, bool):
        raise ToolError(f"{name} must be an integer")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if not isinstance(v, int):
        raise ToolError(f"{name} must be an integer")
    if not lo <= v <= hi:
        raise ToolError(f"{name} must be between {lo} and {hi}")
    return v


def _str(args, name, max_len, required=True):
    v = args.get(name)
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise ToolError(f"{name} is required")
        return None
    if not isinstance(v, str):
        raise ToolError(f"{name} must be a string")
    v = v.strip()
    if len(v) > max_len:
        raise ToolError(f"{name} must be at most {max_len} characters")
    return v


def _enum(args, name, allowed, required=True):
    v = _str(args, name, 64, required)
    if v is None:
        return None
    if v not in allowed:
        raise ToolError(f"{name} must be one of: {', '.join(allowed)}")
    return v


def _repo_name(args):
    v = _str(args, "repo_name", 255)
    v = v.lower()
    if not REPO_RE.match(v):
        raise ToolError("repo_name must look like owner/name")
    return v


def _uuid(value, what):
    if isinstance(value, str) and value.strip().lower() in DEMO_USERS:
        return DEMO_USERS[value.strip().lower()]
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ToolError(f"{what} must be a UUID") from None


def _window(days):
    return DATASET_END - timedelta(days=days), DATASET_END


# ---------------------------------------------------------------- gateway context
def _custom(context):
    cc = getattr(context, "client_context", None)
    custom = getattr(cc, "custom", None) if cc is not None else None
    return custom if isinstance(custom, dict) else {}


def tool_name_from_context(context):
    raw = _custom(context).get("bedrockAgentCoreToolName")
    if not raw:
        raise ToolError("missing tool name in context")
    return raw.split(TOOL_DELIMITER, 1)[1] if TOOL_DELIMITER in raw else raw


def propagated_headers(context):
    h = _custom(context).get("bedrockAgentCorePropagatedHeaders")
    if isinstance(h, str):  # propagatedHeadersEncoding = JSON_STRING
        try:
            h = json.loads(h)
        except ValueError:
            return {}
    if not isinstance(h, dict):
        return {}
    return {str(k).lower(): v for k, v in h.items()}


def resolve_user(args, context):
    """Return (user_uuid, source). Header wins; the tool argument is a fallback."""
    header = propagated_headers(context).get(USER_HEADER)
    if header:
        uid = _uuid(header, USER_HEADER)
        if args.get("user_id") not in (None, "") and _safe_uuid(args["user_id"]) != uid:
            log.warning("user_id argument ignored: differs from propagated header")
        return uid, "header"
    if args.get("user_id") in (None, ""):
        raise ToolError("no user identity: pass user_id")
    return _uuid(args["user_id"], "user_id"), "argument"


def _safe_uuid(v):
    try:
        return _uuid(v, "user_id")
    except ToolError:
        return None


# ---------------------------------------------------------------- secrets
_secret_cache = {}


def _parse_secret_text(text):
    text = text.strip()
    if text.startswith("{"):
        data = json.loads(text)
    else:
        data = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip().strip('"').strip("'")
    return {str(k).lower(): v for k, v in data.items()}


def get_secret(name):
    if name in _secret_cache:
        return _secret_cache[name]
    path = os.environ.get(LOCAL_SECRET_ENV[name])
    if path:
        with open(path, encoding="utf-8") as f:
            value = _parse_secret_text(f.read())
    else:
        import boto3
        sm = boto3.client("secretsmanager", region_name=_region())
        value = _parse_secret_text(sm.get_secret_value(SecretId=name)["SecretString"])
    _secret_cache[name] = value
    return value


def _region():
    return os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"


# ---------------------------------------------------------------- backends
_conns = {}


def tidb_conn():
    import pymysql
    c = _conns.get("tidb")
    if c is not None:
        try:
            c.ping(reconnect=False)
            return c
        except pymysql.MySQLError:
            _conns.pop("tidb", None)
    s = get_secret(SECRET_TIDB)
    c = pymysql.connect(
        host=s["host"], port=int(s.get("port", 4000)), user=s["user"],
        password=s["password"], database=s.get("database", "intel"),
        ssl=ssl.create_default_context(), connect_timeout=10, read_timeout=30,
        autocommit=True, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        init_command="SET SESSION max_execution_time = 20000",
    )
    _conns["tidb"] = c
    return c


def pg_conn(role):
    """role is 'reader' (intel_reader) or 'memory' (intel_memory)."""
    import psycopg
    from psycopg.rows import dict_row
    key = "pg_" + role
    c = _conns.get(key)
    if c is not None and not c.closed and not c.broken:
        return c
    s = get_secret(SECRET_SUPABASE)
    c = psycopg.connect(
        host=s["host"], port=int(s.get("port", 5432)), dbname=s.get("dbname", "postgres"),
        user=s[f"{role}_user"], password=s[f"{role}_password"],
        sslmode="require", connect_timeout=10, autocommit=True,
        prepare_threshold=None, row_factory=dict_row,
        application_name="oss-intel-tools",
    )
    _conns[key] = c
    return c


def embed(text):
    import boto3
    br = _clients.get("bedrock")
    if br is None:
        br = _clients["bedrock"] = boto3.client("bedrock-runtime", region_name=_region())
    body = json.dumps({"inputText": text, "dimensions": EMBED_DIM, "normalize": True})
    resp = br.invoke_model(modelId=EMBED_MODEL, body=body,
                           contentType="application/json", accept="application/json")
    vec = json.loads(resp["body"].read())["embedding"]
    if len(vec) != EMBED_DIM:
        raise RuntimeError("unexpected embedding size")
    return vec


_clients = {}


def vector_literal(vec):
    """pgvector text input, passed as a bind parameter and cast with ::vector."""
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


# ---------------------------------------------------------------- SQL builders
# Each builder returns (sql, params) so unit tests can check text and params
# without a database. Only fixed SQL text; every value is a bind parameter.
SQL_LIST_CATEGORIES = (
    "SELECT category, COUNT(*) AS repo_count FROM intel.repo_catalog "
    "GROUP BY category ORDER BY category"
)


def sql_top_repos(event_type, category, days, limit):
    start, end = _window(days)
    if category:
        sql = ("SELECT e.repo_name, c.category, COUNT(*) AS cnt "
               "FROM intel.gh_events e JOIN intel.repo_catalog c ON c.repo_name = e.repo_name "
               "WHERE e.type = %s AND e.created_at >= %s AND e.created_at < %s AND c.category = %s "
               "GROUP BY e.repo_name, c.category ORDER BY cnt DESC, e.repo_name LIMIT %s")
        return sql, (event_type, start, end, category, limit)
    # No category: all repos in the dataset; category is null outside the catalog.
    sql = ("SELECT t.repo_name, c.category, t.cnt FROM ("
           "SELECT repo_name, COUNT(*) AS cnt FROM intel.gh_events "
           "WHERE type = %s AND created_at >= %s AND created_at < %s "
           "GROUP BY repo_name ORDER BY cnt DESC, repo_name LIMIT %s) t "
           "LEFT JOIN intel.repo_catalog c ON c.repo_name = t.repo_name "
           "ORDER BY t.cnt DESC, t.repo_name")
    return sql, (event_type, start, end, limit)


def sql_repo_activity(repo_name, days):
    start, end = _window(days)
    sql = ("SELECT DATE(created_at) AS day, "
           "SUM(type = 'WatchEvent') AS stars, "
           "SUM(type = 'ForkEvent') AS forks, "
           "SUM(type = 'PullRequestEvent' AND action = 'opened') AS prs_opened, "
           "SUM(type = 'IssuesEvent' AND action = 'opened') AS issues_opened "
           "FROM intel.gh_events WHERE repo_name = %s "
           "AND type IN ('WatchEvent', 'ForkEvent', 'PullRequestEvent', 'IssuesEvent') "
           "AND created_at >= %s AND created_at < %s "
           "GROUP BY DATE(created_at) ORDER BY day")
    return sql, (repo_name, start, end)


def sql_search_readmes(qvec, category, k):
    where = "WHERE category = %s " if category else ""
    sql = ("SELECT repo_name, chunk_no, left(content, 400) AS snippet, "
           "1 - (embedding <=> %s::vector) AS score FROM intel.readme_chunks "
           + where + "ORDER BY embedding <=> %s::vector LIMIT %s")
    params = (qvec,) + ((category,) if category else ()) + (qvec, k)
    return sql, params


def rls_statements(user_uuid):
    """SPEC 3.2: run inside the same transaction as the memory query."""
    claims = json.dumps({"sub": user_uuid, "role": "authenticated"})
    return [
        ("set local role authenticated", None),
        ("select set_config('request.jwt.claims', %s, true)", (claims,)),
    ]


# No user_id filter in the memory SQL on purpose: RLS (auth.uid()) isolates
# rows in the database, not application code (SPEC 3.2).
SQL_SAVE_MEMORY = ("insert into intel.memories (user_id, kind, content, embedding) "
                   "values (%s, %s, %s, %s::vector) returning id")
SQL_RECALL_RECENT = ("select id, kind, content, created_at from intel.memories "
                     "order by created_at desc limit %s")
SQL_RECALL_SIMILAR = ("select id, kind, content, created_at from intel.memories "
                      "order by embedding <=> %s::vector nulls last, created_at desc limit %s")


def _pg_tx(conn, statements, user_uuid=None, timeout="15s"):
    """Run statements in one transaction; RLS setup first when user_uuid is set."""
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute("select set_config('statement_timeout', %s, true)", (timeout,))
            if user_uuid is not None:
                for sql, params in rls_statements(user_uuid):
                    cur.execute(sql, params)
            rows = None
            for sql, params in statements:
                cur.execute(sql, params)
                rows = cur.fetchall() if cur.description else None
            return rows


# ---------------------------------------------------------------- tools
def t_list_categories(args, context):
    _check_keys(args, ())
    with tidb_conn().cursor() as cur:
        cur.execute(SQL_LIST_CATEGORIES)
        rows = cur.fetchall()
    return [{"category": r["category"], "repo_count": int(r["repo_count"])} for r in rows]


def t_top_repos_by_events(args, context):
    _check_keys(args, ("event_type", "category", "days", "limit"))
    event_type = _enum(args, "event_type", EVENT_TYPES)
    category = _enum(args, "category", CATEGORIES, required=False)
    days = _int(args, "days", 1, 7, default=7)
    limit = _int(args, "limit", 1, 20, default=10)
    sql, params = sql_top_repos(event_type, category, days, limit)
    with tidb_conn().cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    return [{"repo_name": r["repo_name"], "category": r["category"], "count": int(r["cnt"])}
            for r in rows]


def t_repo_activity(args, context):
    _check_keys(args, ("repo_name", "days"))
    repo = _repo_name(args)
    days = _int(args, "days", 1, 7, default=7)
    sql, params = sql_repo_activity(repo, days)
    with tidb_conn().cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()
    return {"repo_name": repo, "by_day": fill_days(rows, days)}


def fill_days(rows, days):
    """One entry per day in the window, zeros where the repo had no events."""
    got = {}
    for r in rows:
        d = r["day"]
        d = d.date() if isinstance(d, datetime) else d
        got[d.isoformat() if isinstance(d, date) else str(d)] = r
    start, _ = _window(days)
    out = []
    for i in range(days):
        day = (start + timedelta(days=i)).date().isoformat()
        r = got.get(day, {})
        out.append({"day": day,
                    "stars": int(r.get("stars") or 0),
                    "forks": int(r.get("forks") or 0),
                    "prs_opened": int(r.get("prs_opened") or 0),
                    "issues_opened": int(r.get("issues_opened") or 0)})
    return out


def t_search_readmes(args, context):
    _check_keys(args, ("query", "category", "k"))
    query = _str(args, "query", 500)
    category = _enum(args, "category", CATEGORIES, required=False)
    k = _int(args, "k", 1, 10, default=5)
    sql, params = sql_search_readmes(vector_literal(embed(query)), category, k)
    stmts = []
    if category:
        # HNSW filters after the index scan; widen the candidate list so a
        # category filter still returns k rows. shortcut: fixed ef_search,
        # switch to hnsw.iterative_scan if the table grows well beyond 10^5 rows.
        stmts.append(("select set_config('hnsw.ef_search', '200', true)", None))
    stmts.append((sql, params))
    rows = _pg_tx(pg_conn("reader"), stmts)
    return [{"repo_name": r["repo_name"], "chunk_no": int(r["chunk_no"]),
             "snippet": r["snippet"], "score": round(float(r["score"]), 4)} for r in rows]


def t_save_memory(args, context):
    _check_keys(args, ("content", "kind", "user_id"))
    content = _str(args, "content", 2000)
    kind = _enum(args, "kind", MEMORY_KINDS)
    uid, source = resolve_user(args, context)
    log.info("save_memory identity_source=%s", source)
    vec = vector_literal(embed(content))
    rows = _pg_tx(pg_conn("memory"), [(SQL_SAVE_MEMORY, (uid, kind, content, vec))], user_uuid=uid)
    return {"id": str(rows[0]["id"])}


def t_recall_memories(args, context):
    _check_keys(args, ("query", "limit", "user_id"))
    query = _str(args, "query", 500, required=False)
    limit = _int(args, "limit", 1, 20, default=10)
    uid, source = resolve_user(args, context)
    log.info("recall_memories identity_source=%s", source)
    if query:
        stmt = (SQL_RECALL_SIMILAR, (vector_literal(embed(query)), limit))
    else:
        stmt = (SQL_RECALL_RECENT, (limit,))
    rows = _pg_tx(pg_conn("memory"), [stmt], user_uuid=uid)
    return [{"id": str(r["id"]), "kind": r["kind"], "content": r["content"],
             "created_at": _iso(r["created_at"])} for r in rows]


def _iso(v):
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=timezone.utc)
        return v.isoformat()
    return str(v)


TOOLS = {
    "list_categories": t_list_categories,
    "top_repos_by_events": t_top_repos_by_events,
    "repo_activity": t_repo_activity,
    "search_readmes": t_search_readmes,
    "save_memory": t_save_memory,
    "recall_memories": t_recall_memories,
}


# ---------------------------------------------------------------- output cap
def _size(obj):
    # ensure_ascii=True is the worst case (CJK becomes \uXXXX), so the cap holds
    # whatever encoding the Gateway uses downstream.
    return len(json.dumps(obj).encode("utf-8"))


def cap_output(result, limit=MAX_OUTPUT_BYTES):
    """Keep the response under `limit` bytes by dropping trailing list items,
    then shortening the last remaining text field."""
    if _size(result) <= limit:
        return result
    if isinstance(result, list):
        items = list(result)
        while len(items) > 1 and _size(items) > limit:
            items.pop()
        if items and _size(items) > limit:
            items[0] = _shrink_item(items[0], limit)
        return items
    if isinstance(result, dict) and isinstance(result.get("by_day"), list):
        r = dict(result)
        while len(r["by_day"]) > 1 and _size(r) > limit:
            r["by_day"] = r["by_day"][:-1]
        return r
    return {"error": "result too large"}


def _shrink_item(item, limit):
    item = dict(item)
    for key in ("content", "snippet"):
        if isinstance(item.get(key), str):
            while len(item[key]) > 0 and _size([item]) > limit:
                item[key] = item[key][: max(0, len(item[key]) - 200)]
    return item


# ---------------------------------------------------------------- entry point
def lambda_handler(event, context):
    try:
        name = tool_name_from_context(context)
        fn = TOOLS.get(name)
        if fn is None:
            return {"error": f"unknown tool: {name}"}
        if event is None:
            event = {}
        if not isinstance(event, dict):
            return {"error": "arguments must be an object"}
        return cap_output(fn(event, context))
    except ToolError as e:
        return {"error": str(e)}
    except Exception as e:  # never echo driver messages: they can carry DSNs
        log.error("tool failed: %s", type(e).__name__)
        return {"error": "internal error"}
