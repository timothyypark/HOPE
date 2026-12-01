"""Batched, causal delivery of synthetic racket-target revisions.

The seven command columns are position[3], velocity[3], absolute deadline[1].
Truth is never modified. A delivered deadline counts down during packet loss;
holding a packet never refreshes its source time. No simulator or assets needed.
"""
from dataclasses import dataclass
import math

import torch


@dataclass
class TargetStreamCfg:
    enabled: bool = False
    period_steps: int = 1
    delay_steps: int = 0
    jitter_steps: int = 0
    dropout_probability: float = 0.0
    max_source_age_s: float = 0.06
    freeze_before_s: float = 0.04
    position_std: tuple[float, ...] = (0.0, 0.02, 0.02)
    velocity_std: tuple[float, ...] = (0.0, 0.0, 0.0)
    time_std_s: float = 0.0
    correlation_s: float = 0.08
    white_fraction: float = 0.2
    velocity_position_correlation: float = 0.0
    noise_floor_fraction: float = 0.1
    convergence_horizon_s: float = 0.35
    convergence_cap_s: float = 0.45

    def validate(self):
        for key in ("period_steps", "delay_steps", "jitter_steps"):
            v = getattr(self, key)
            if type(v) is not int or v < (1 if key == "period_steps" else 0):
                raise ValueError(f"target_updates.{key}: invalid step count")
        for key in ("dropout_probability", "noise_floor_fraction"):
            v = getattr(self, key)
            if not math.isfinite(v) or not 0 <= v <= 1:
                raise ValueError(f"target_updates.{key}: expected [0,1]")
        for key in ("position_std", "velocity_std"):
            v = getattr(self, key)
            if len(v) != 3 or any(not math.isfinite(x) or x < 0 for x in v):
                raise ValueError(f"target_updates.{key}: expected three nonnegative finite values")
        for key in ("max_source_age_s", "convergence_horizon_s", "convergence_cap_s"):
            if not math.isfinite(getattr(self, key)) or getattr(self, key) <= 0:
                raise ValueError(f"target_updates.{key}: expected positive finite value")
        for key in ("freeze_before_s", "time_std_s", "correlation_s", "white_fraction"):
            if not math.isfinite(getattr(self, key)) or getattr(self, key) < 0:
                raise ValueError(f"target_updates.{key}: expected nonnegative finite value")
        if not math.isfinite(self.velocity_position_correlation) or abs(self.velocity_position_correlation) > 1:
            raise ValueError("target_updates.velocity_position_correlation: expected [-1,1]")


class TargetStream:
    """One stream per environment, stepped once per policy tick.

    Source TTL qualifies pending revisions. Once applied, a command is retained
    through the committed swing/follow-through, matching the existing runner;
    its original source age remains visible. This is not an active-swing abort.
    """
    schema_version = 1

    def __init__(self, num_envs, device, dt, cfg, seed=0):
        cfg.validate()
        if not math.isfinite(dt) or dt <= 0 or num_envs <= 0:
            raise ValueError("invalid stream size or timestep")
        self.cfg, self.N, self.dt = cfg, num_envs, dt
        self.device = torch.device(device)
        self.gen = torch.Generator(device=self.device).manual_seed(seed)
        self.scale = torch.tensor((*cfg.position_std, *cfg.velocity_std, cfg.time_std_s), device=device)
        self.z = torch.zeros(num_envs, 7, device=device)
        self.shot = torch.zeros(num_envs, dtype=torch.long, device=device)
        self.revision = torch.zeros_like(self.shot)
        self.applied_revision = torch.zeros_like(self.shot)
        self.source_tick = torch.full_like(self.shot, -1)
        self.delivery_tick = torch.full_like(self.shot, -1)
        self.last_tick = torch.full_like(self.shot, -1)
        self.has_value = torch.zeros(num_envs, dtype=torch.bool, device=device)
        self.applied = torch.zeros(num_envs, 7, device=device)
        self.depth = cfg.delay_steps + cfg.jitter_steps + 1
        self.queue = torch.zeros(self.depth, num_envs, 7, device=device)
        self.q_source = torch.zeros(self.depth, num_envs, dtype=torch.long, device=device)
        self.q_due = torch.zeros_like(self.q_source)
        self.q_revision = torch.zeros_like(self.q_source)
        self.q_shot = torch.zeros_like(self.q_source)
        self.pending = torch.zeros(self.depth, num_envs, dtype=torch.bool, device=device)
        self.counters = {k: torch.zeros(num_envs, device=device) for k in
                         ("generated", "dropped", "applied", "expired", "superseded", "rejected")}
        self._cached_tick, self._cached = -1, None
        self.reset(torch.arange(num_envs, device=device))

    def reset(self, ids):
        """Start a new shot without touching robot state or actor history."""
        self.shot[ids] += 1
        self.revision[ids] = self.applied_revision[ids] = 0
        self.source_tick[ids] = self.delivery_tick[ids] = self.last_tick[ids] = -1
        self.has_value[ids] = False
        self.pending[:, ids] = False
        self.z[ids] = torch.randn(len(ids), 7, generator=self.gen, device=self.device)
        self._cached = None

    @torch.no_grad()
    def observe(self, tick, position, velocity, tts, active):
        """Return a cached delivered goal and immutable metadata for this tick."""
        if type(tick) is not int or tick < 0:
            raise ValueError("tick must be a nonnegative integer")
        if self._cached is not None and self._cached_tick == tick:
            return {k: v.clone() for k, v in self._cached.items()}
        if (self.last_tick > tick).any():
            raise ValueError("stream clock moved backwards")
        for v, shape in ((position, (self.N, 3)), (velocity, (self.N, 3)),
                         (tts, (self.N,)), (active, (self.N,))):
            if tuple(v.shape) != shape:
                raise ValueError(f"target input shape must be {shape}")
        fresh = self.last_tick != tick
        now = tick * self.dt
        # An accepted command's own clock decides the final commitment window.
        open_window = ~self.has_value | (self.applied[:, 6] - now > self.cfg.freeze_before_s + 1e-7)
        finite = torch.isfinite(position).all(-1) & torch.isfinite(velocity).all(-1) & torch.isfinite(tts)
        eligible = active.bool() & open_window
        self.counters["rejected"] += (fresh & active.bool() & ~finite).float()
        keep = math.exp(-self.dt / self.cfg.correlation_s) if self.cfg.correlation_s else 0.0
        innovation = torch.randn(self.N, 7, generator=self.gen, device=self.device)
        self.z = torch.where(fresh[:, None], keep * self.z + math.sqrt(1 - keep * keep) * innovation, self.z)
        generate = fresh & eligible & finite & ((tick % self.cfg.period_steps == 0) | ~self.has_value)
        self.revision += generate.long()
        self.counters["generated"] += generate.float()
        noise = self.z.clone()
        if self.cfg.white_fraction:
            noise += self.cfg.white_fraction * torch.randn(self.N, 7, generator=self.gen, device=self.device)
        rho = self.cfg.velocity_position_correlation
        noise[:, 3:6] = rho * noise[:, :3] + math.sqrt(1 - rho * rho) * noise[:, 3:6]
        size = self.cfg.noise_floor_fraction + (1 - self.cfg.noise_floor_fraction) * (
            tts.clamp(0, self.cfg.convergence_cap_s) / self.cfg.convergence_horizon_s)
        truth = torch.cat((position, velocity, (tts + now)[:, None]), -1)
        proposal = truth + noise * self.scale * size[:, None]
        dropped = generate & (torch.rand(self.N, generator=self.gen, device=self.device) < self.cfg.dropout_probability)
        self.counters["dropped"] += dropped.float()
        slot = tick % self.depth
        # Existing entries in this slot have reached their latest possible due tick.
        self.queue[slot] = torch.where((generate & ~dropped)[:, None], proposal, self.queue[slot])
        self.q_source[slot] = torch.where(generate & ~dropped, tick, self.q_source[slot])
        jitter = torch.randint(self.cfg.jitter_steps + 1, (self.N,), generator=self.gen, device=self.device)
        self.q_due[slot] = torch.where(generate & ~dropped, tick + self.cfg.delay_steps + jitter, self.q_due[slot])
        self.q_revision[slot] = torch.where(generate & ~dropped, self.revision, self.q_revision[slot])
        self.q_shot[slot] = torch.where(generate & ~dropped, self.shot, self.q_shot[slot])
        self.pending[slot] |= generate & ~dropped
        expired = self.pending & ((tick - self.q_source) * self.dt > self.cfg.max_source_age_s + 1e-7)
        self.counters["expired"] += expired.sum(0)
        due = self.pending & (self.q_due <= tick) & fresh[None]
        valid = due & ~expired & (self.q_shot == self.shot[None]) & (self.q_revision > self.applied_revision[None])
        valid &= (self.queue[:, :, 6] > now) & eligible[None] & torch.isfinite(self.queue).all(-1)
        ranks = torch.where(valid, self.q_revision, 0)
        revision, selected = ranks.max(0)
        applied = revision > 0
        env = torch.arange(self.N, device=self.device)
        self.applied = torch.where(applied[:, None], self.queue[selected, env], self.applied)
        self.applied_revision = torch.where(applied, revision, self.applied_revision)
        self.source_tick = torch.where(applied, self.q_source[selected, env], self.source_tick)
        self.delivery_tick = torch.where(applied, tick, self.delivery_tick)
        self.has_value |= applied
        self.counters["applied"] += applied.float()
        self.counters["superseded"] += (valid.sum(0) - applied.long()).clamp_min(0)
        self.pending &= ~(due | expired | ~active.bool()[None])
        self.last_tick.copy_(torch.where(fresh, tick, self.last_tick))
        # Before the first delivery return a neutral goal; the task supplies its
        # established idle tuple. Never reveal the delayed target as a fallback.
        self._cached = {"position": self.applied[:, :3].clone(), "velocity": self.applied[:, 3:6].clone(),
                "tts": (self.applied[:, 6] - now).clone(), "available": self.has_value.clone(),
                "shot": self.shot.clone(), "revision": self.applied_revision.clone(),
                "source_tick": self.source_tick.clone(), "delivery_tick": self.delivery_tick.clone(),
                "source_age_s": torch.where(self.has_value, (tick - self.source_tick) * self.dt, -1.0),
                "updated": applied}
        self._cached_tick = tick
        return {k: v.clone() for k, v in self._cached.items()}

    def metrics(self):
        out = {"target_stream/" + k: float(v.sum()) for k, v in self.counters.items()}
        for v in self.counters.values():
            v.zero_()
        return out
