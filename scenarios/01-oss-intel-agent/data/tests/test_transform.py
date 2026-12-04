"""No-network tests for event filtering/normalisation and README chunking."""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from transform import chunk_text, hour_files, normalize_event  # noqa: E402
from load_gharchive import END, ROW_CAP, START, pick_sample  # noqa: E402


def ev(**kw):
    base = {"id": "123", "type": "WatchEvent", "created_at": "2026-10-13T01:02:03Z",
            "actor": {"login": "Octo"}, "repo": {"id": 9, "name": "PGVector/PGVector"},
            "payload": {"action": "started"}}
    base.update(kw)
    return base


def test_keeps_four_types_and_lowercases_repo():
    row = normalize_event(ev())
    assert row == (123, "WatchEvent", None, datetime(2026, 10, 13, 1, 2, 3), 9,
                   "pgvector/pgvector", "Octo")


def test_drops_other_types():
    for t in ("PushEvent", "IssueCommentEvent", "CreateEvent", None):
        assert normalize_event(ev(type=t)) is None


def test_action_only_for_pr_and_issues():
    assert normalize_event(ev(type="PullRequestEvent", payload={"action": "opened"}))[2] == "opened"
    assert normalize_event(ev(type="IssuesEvent", payload={"action": "closed"}))[2] == "closed"
    assert normalize_event(ev(type="ForkEvent", payload={"action": "x"}))[2] is None
    assert normalize_event(ev(type="IssuesEvent", payload=None))[2] is None
    assert len(normalize_event(ev(type="IssuesEvent", payload={"action": "a" * 50}))[2]) == 32


def test_malformed_events_dropped():
    assert normalize_event(ev(id="abc")) is None
    assert normalize_event(ev(created_at="2026-10-13 01:02:03")) is None
    assert normalize_event(ev(repo={"id": 1, "name": "noslash"})) is None
    assert normalize_event(ev(actor={})) is None
    assert normalize_event({"type": "WatchEvent"}) is None


def test_hour_files_spec_range():
    files = hour_files(START, END)
    assert len(files) == 168
    assert files[0] == "2026-10-13-0.json.gz" and files[-1] == "2026-10-19-23.json.gz"


def test_loader_defaults_match_spec():
    assert (START, END) == (datetime(2026, 10, 13, 0), datetime(2026, 10, 19, 23))
    assert ROW_CAP == 30_000_000


def test_pick_sample_spreads_and_keeps_last():
    files = hour_files(START, END)
    s = pick_sample(files, 6)
    assert len(s) == 6 and s[0] == files[0] and s[-1] == files[-1]
    assert len({f[:10] for f in s}) >= 5


def test_chunk_sizes_and_truncation():
    text = "\n\n".join(f"para {i} " + "word " * 60 for i in range(200))
    chunks = chunk_text(text)
    assert all(0 < len(c) <= 1500 for c in chunks)
    assert sum(len(c) for c in chunks) <= 20_000
    assert chunks[0].startswith("para 0")


def test_chunk_packs_small_paragraphs_and_splits_long():
    assert chunk_text("a\n\nb\n\nc") == ["a\n\nb\n\nc"]
    long = "x" * 4000
    assert [len(c) for c in chunk_text(long)] == [1500, 1500, 1000]
    words = ("abc " * 1000).strip()
    assert all(len(c) <= 1500 and not c.endswith(" ") for c in chunk_text(words))


def test_chunk_empty_and_crlf():
    assert chunk_text("") == [] and chunk_text(None) == []
    assert chunk_text("a\r\n\r\nb") == ["a\n\nb"]


def test_prefilter_matches_only_wanted_types():
    from transform import maybe_wanted
    for t in ("WatchEvent", "ForkEvent", "PullRequestEvent", "IssuesEvent"):
        assert maybe_wanted(b'{"id":"1","type":"%s","actor":{}}\n' % t.encode())
    for t in ("PushEvent", "IssueCommentEvent", "PullRequestReviewEvent", "CreateEvent"):
        assert not maybe_wanted(b'{"id":"1","type":"%s","actor":{}}\n' % t.encode())
    # A wanted type mentioned only deep in a payload is not matched.
    assert not maybe_wanted(b'{"id":"1","type":"PushEvent","x":"' + b"a" * 300
                            + b'","type":"WatchEvent"}')


def _manifest(lines_by_seg):
    import hashlib
    segs = [{"segment_key": f"s{i}", "size": sum(map(len, ls)),
             "sha256": hashlib.sha256(b"".join(ls)).hexdigest(), "count": len(ls)}
            for i, ls in enumerate(lines_by_seg)]
    return {"event_count": sum(len(ls) for ls in lines_by_seg), "compressed_bytes": 10,
            "segments": segs}


def test_manifest_check_ok_and_mismatches():
    from transform import ManifestCheck
    segs = [[b'{"a":1}\n', b'{"b":2}\n'], [b'{"c":3}\n']]
    m = _manifest(segs)
    c = ManifestCheck(m)
    for ls in segs:
        for line in ls:
            c.feed(line)
    r = c.result(10)
    assert r["ok"] and r["segments_sha_ok"] == 2 and r["event_count_seen"] == 3

    c = ManifestCheck(m)  # corrupted second segment, one line short overall
    for line in [b'{"a":1}\n', b'{"b":2}\n', b'{"X":3}\n']:
        c.feed(line)
    r = c.result(11)
    assert not r["ok"] and r["segments_sha_bad"] == 1 and r["compressed_bytes_ok"] is False

    c = ManifestCheck(m)  # truncated stream
    c.feed(b'{"a":1}\n')
    r = c.result()
    assert not r["ok"] and not r["event_count_ok"] and r["segments_sha_bad"] == 2
