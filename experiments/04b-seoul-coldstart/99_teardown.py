"""Teardown: delete the exp4b-* Edge Functions and the EXP4B_PROBE_TOKEN secret,
then verify none remain. Touches nothing else. Scripts and results stay.
"""
from lib import ENV_FILE, FUNCS, SECRET, mgmt, redact

for name in FUNCS:
    r = mgmt("DELETE", f"/functions/{name}")
    print(f"delete function {name}: HTTP {r.status_code} {redact(r.text[:150])}")

r = mgmt("DELETE", "/secrets", json=[SECRET])
print(f"delete secret {SECRET}: HTTP {r.status_code} {redact(r.text[:150])}")

left_f = [f["slug"] for f in mgmt("GET", "/functions").json() if f["slug"].startswith("exp4b-")]
left_s = [s["name"] for s in mgmt("GET", "/secrets").json() if s["name"].startswith("EXP4B_")]
print("exp4b-* functions left:", left_f)
print("EXP4B_* secrets left:", left_s)

if ENV_FILE.exists():
    ENV_FILE.unlink()
    print("removed local .env (probe token)")
