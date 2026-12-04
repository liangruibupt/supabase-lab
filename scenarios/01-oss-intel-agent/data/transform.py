"""Pure (no network) transforms shared by the loaders and covered by tests/."""
from datetime import datetime, timedelta, timezone

CATEGORIES = ("vector-db", "llm-inference", "agent-framework", "database",
              "data-engineering", "devtools")  # SPEC §3.3
EVENT_TYPES = frozenset({"WatchEvent", "ForkEvent", "PullRequestEvent", "IssuesEvent"})
ACTION_TYPES = frozenset({"PullRequestEvent", "IssuesEvent"})  # SPEC §3.1: action is for PR/Issues

README_MAX_CHARS = 20_000  # SPEC §2
CHUNK_CHARS = 1_500        # SPEC §2 ("about 1,500 characters")


def normalize_event(ev: dict):
    """GH Archive event dict -> gh_events row tuple, or None if filtered out.

    Row: (id, type, action, created_at, repo_id, repo_name, actor_login)
    """
    t = ev.get("type")
    if t not in EVENT_TYPES:
        return None
    try:
        repo, actor = ev["repo"], ev["actor"]
        repo_name = repo["name"].strip().lower()
        login = actor["login"]
        eid, rid = int(ev["id"]), int(repo["id"])
        ts = datetime.strptime(ev["created_at"], "%Y-%m-%dT%H:%M:%SZ")
    except (KeyError, TypeError, ValueError):
        return None
    if not repo_name or "/" not in repo_name or not login or len(repo_name) > 255:
        return None
    action = None
    if t in ACTION_TYPES:
        a = (ev.get("payload") or {}).get("action")
        action = a[:32] if isinstance(a, str) else None
    return (eid, t, action, ts, rid, repo_name, login[:255])


def hour_files(start: datetime, end: datetime):
    """GH Archive hourly file names from start to end inclusive, e.g. 2026-11-20-0.json.gz."""
    start = start.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    end = end.replace(minute=0, second=0, microsecond=0, tzinfo=None)
    out, t = [], start
    while t <= end:
        out.append(f"{t:%Y-%m-%d}-{t.hour}.json.gz")
        t += timedelta(hours=1)
    return out


def chunk_text(text: str, size: int = CHUNK_CHARS, max_chars: int = README_MAX_CHARS):
    """Truncate to max_chars, then pack paragraphs into chunks of at most `size` chars.

    Paragraphs (split on blank lines) are kept whole when they fit; a paragraph
    longer than `size` is split at the last newline or space before the limit,
    else hard-cut. Returns a list of non-empty stripped chunks.
    """
    text = (text or "").replace("\r\n", "\n")[:max_chars]
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    pieces = []
    for p in paras:
        while len(p) > size:
            cut = max(p.rfind("\n", 0, size), p.rfind(" ", 0, size))
            if cut < size // 2:
                cut = size
            pieces.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            pieces.append(p)
    chunks, cur = [], ""
    for piece in pieces:
        if not cur:
            cur = piece
        elif len(cur) + 2 + len(piece) <= size:
            cur = f"{cur}\n\n{piece}"
        else:
            chunks.append(cur)
            cur = piece
    if cur:
        chunks.append(cur)
    return chunks


def utc_now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
