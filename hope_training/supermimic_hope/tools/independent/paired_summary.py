"""Compare outcomes within each matched 852-row run and check repeatability."""
import csv
from collections import defaultdict
import json
from pathlib import Path


def load(name):
    table = defaultdict(dict)
    with Path(name).open() as f:
        for r in csv.DictReader(f):
            rows = table[r["mode"]]
            assert r["row"] not in rows
            rows[r["row"]] = (int(r["mesh_contact"]), int(r["legal_return"]))
    assert all(len(v) == 852 for v in table.values())
    return table


def summarize(modes):
    base = modes["delayed"]
    summary = {}
    for name, test in modes.items():
        assert test.keys() == base.keys()
        summary[name] = dict(contacts=sum(x for x, y in test.values()),
                             legal=sum(y for x, y in test.values()),
                             gains_vs_40=sum(test[k][1] > v[1] for k, v in base.items()),
                             losses_vs_40=sum(test[k][1] < v[1] for k, v in base.items()))
    return summary


if __name__ == "__main__":
    runs = {name: load(name + ".csv") for name in ("seeded", "repeat", "paired", "cutoffs")}
    summary = {name: summarize(modes) for name, modes in runs.items()}
    modes = runs["seeded"]
    summary["seeded_repeat_changed_rows"] = {
        name: sum(x != runs["repeat"][name][i] for i, x in test.items())
        for name, test in modes.items()
    }
    with open("paired_by_serve.csv", "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["row"] + [name + "_" + key for name in modes for key in ("contact", "legal")])
        for key in sorted(modes["delayed"], key=int):
            out.writerow([key] + [n for test in modes.values() for n in test[key]])
    Path("paired_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(summary["seeded"], summary["seeded_repeat_changed_rows"])
