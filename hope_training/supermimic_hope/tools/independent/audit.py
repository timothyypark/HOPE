"""Validate provenance, all 1,200 denominators, and first-shot repeatability."""
import csv
from collections import Counter
import hashlib
import json
from pathlib import Path

root = Path("../benchmark")
evidence = root / "docs/worklog/evidence/ft48-angle-action-s17/scoring-receipts.json"
receipt = json.loads(evidence.read_text())["action"]["stream"]
files = json.loads(Path("continuous/run.json").read_text())["sha256"]
expected = receipt["config_sha256"] | {"a3_pingpong.xml": receipt["model_xml_sha256"],
                                        "ready401.npz": receipt["ready_state_sha256"]}
matches = {}
for name, digest in expected.items():
    path = next(Path(p) for p in files if Path(p).name == name)
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == files[str(path)]
    crlf = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    matches[name] = ("exact" if files[str(path)] == digest else
                     "CRLF" if hashlib.sha256(crlf).hexdigest() == digest else "different")


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


rows = read(Path("continuous/serves.csv"))
assert len(rows) == len({(x["shard"], x["serve"]) for x in rows}) == 1200
assert all(r["complete"] == "1" for r in rows)
out = []
for shard in range(6):
    name = f"env-{shard}-results.csv"
    raw = read(Path("continuous") / name)
    assert raw[:2] == read(Path("pilot") / name) == read(Path("verification") / name)
    for i, shot in enumerate(raw):
        r = rows[200*shard+i].copy()
        assert (int(r["shard"]),int(r["serve"])) == (shard,i+1)
        assert r["legal"] == shot["legal"]
        r["landing_x"] = shot["landing_x"]
        r["landing_y"] = shot["landing_y"]
        r["net_contacts"] = shot["nets"]
        if r["valid_incoming"] == "0":
            r["detail"] = "incoming_review"
        elif r["outcome"] == "unresolved" and float(shot["landing_x"]) <= 1.37:
            r["detail"] = "short"
        else:
            r["detail"] = r["outcome"]
        out.append(r)
with Path("continuous/review.csv").open("w",newline="") as f:
    w = csv.DictWriter(f,fieldnames=out[0])
    w.writeheader()
    w.writerows(out)
result = dict(reference=matches, first_two_each_shard_identical=True,
              details=Counter(x["detail"] for x in out),
              unclamped_torque_above_limit=sum(float(x["peak_torque_ratio"])>1 for x in out),
              qualified_contacts=sum(int(x["contact"]) for x in out if x["valid_incoming"]=="1"))
Path("audit.json").write_text(json.dumps(result,indent=2)+"\n")
print(result)
