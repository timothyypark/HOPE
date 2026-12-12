"""Replay accepted HOME commands aligned to the task's physical strike tick."""
import hashlib

import numpy as np
import torch


class PlannerStream:
    def __init__(self, cfg, assets, keep, family, n, device):
        with np.load(cfg.planner_bank) as data:
            if float(data["cutoff"]) != cfg.target_updates.freeze_before_s:
                raise ValueError("regenerate planner deliveries for the requested cutoff")
            if hashlib.sha256((assets / "physical_tuple_bank.npz").read_bytes()).hexdigest() != data["physical"]:
                raise ValueError("wrong physical tuple bank")
            ids, tables = data["rows"], data["tables"]
            if tables.shape != (len(ids), 61, 10) or not np.isfinite(tables).all():
                raise ValueError("invalid planner tables")
            rows, traces = np.intersect1d(keep, ids, return_indices=True)[1:]
            if not np.array_equal(family[rows], data["family"][traces]):
                raise ValueError("stroke family mismatch")
            valid = tables[traces, 0, 9] == 1
            rows, traces = rows[valid], traces[valid]
            def tensor(key):
                values = data[key][traces]
                if not np.isfinite(values).all():
                    raise ValueError(f"invalid planner truth {key}")
                return torch.as_tensor(values, device=device, dtype=torch.float32)

            self.intercept = tensor("intercept")
            self.incoming = tensor("incoming")
            contact = tensor("contact")
            self.start = (contact / .02).round().clamp_max(60) * .02
            self.offset = contact - (contact / .02).round() * .02
            self.tables = torch.as_tensor(tables[traces], device=device)
        self.rows = torch.as_tensor(rows, device=device)
        self.pools = [torch.as_tensor(np.flatnonzero(family[rows] == i), device=device) for i in range(4)]
        if not all(map(len, self.pools)):
            raise ValueError("empty planner family")
        print("planner rows per family", list(map(len, self.pools)), flush=True)
        self.trace = torch.zeros(n, device=device, dtype=torch.long)
        self.shot = torch.zeros_like(self.trace)
        self.revision = torch.zeros_like(self.trace)
        self.last = torch.zeros_like(self.tables[0, 0, :7]).repeat(n, 1)
        self.delivery = torch.full_like(self.trace, -1)
        self.changes = torch.zeros((), device=device)

    def draw(self, ids, family, u):
        trace = torch.zeros_like(family)
        for i, pool in enumerate(self.pools):
            trace = torch.where(family == i, pool[(u * len(pool)).long().clamp_max(len(pool)-1)], trace)
        self.trace[ids] = trace
        return self.rows[trace]

    def reset(self, ids):
        self.shot[ids] += 1
        self.revision[ids] = 0
        self.delivery[ids] = -1

    def observe(self, tick, pos, vel, tts, active):
        # Index zero is impact. Hold the last absolute deadline throughout recovery.
        packet = self.tables[self.trace, (tts / .02).round().long().clamp(0, 60)]
        visible = active & packet[:, 9].bool()
        changed = visible & ((self.delivery < 0) | (packet[:, :7] != self.last).any(-1))
        self.changes += (changed & (self.delivery >= 0)).sum()
        self.last = torch.where(changed[:, None], packet[:, :7], self.last)
        self.delivery = torch.where(changed, tick, self.delivery)
        self.revision += changed.long()
        # Accepted tables do not carry the original publisher sequence or timestamp.
        unknown = torch.full_like(self.delivery, -1)
        return dict(position=packet[:, :3], velocity=packet[:, 3:6], tts=tts + packet[:, 6],
                    available=visible, updated=changed, shot=self.shot.clone(), revision=self.revision.clone(),
                    delivery_tick=self.delivery, source_tick=unknown, source_age_s=unknown.float())

    def metrics(self):
        value = self.changes.item()
        self.changes.zero_()
        return {"planner/in_shot_changes": value}
