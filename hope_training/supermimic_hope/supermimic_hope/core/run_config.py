"""Restore training configuration before constructing any simulator or learner."""
from dataclasses import fields, is_dataclass
import copy
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import types
from typing import get_args, get_origin, get_type_hints, Union


def _coerce(value, hint, current, path):
    origin, args = get_origin(hint), get_args(hint)
    if origin in (Union, types.UnionType):
        for alternative in args:
            try:
                return _coerce(value, alternative, current, path)
            except (TypeError, ValueError):
                pass
        raise ValueError(f"{path}: value does not match {hint}")
    if is_dataclass(current):
        if not isinstance(value, dict):
            raise ValueError(f"{path}: expected an object")
        return merge_config(current, value, path)
    if origin is tuple or hint is tuple:
        if not isinstance(value, (tuple, list)):
            raise ValueError(f"{path}: expected an array")
        # The existing landing-aim field is annotated as a bare tuple.
        if not args:
            return tuple(_coerce(v, float, None, path) for v in value)
        if len(args) != 2 or args[1] is not Ellipsis:
            if len(value) != len(args):
                raise ValueError(f"{path}: incorrect tuple length")
            return tuple(_coerce(v, h, None, path) for v, h in zip(value, args))
        return tuple(_coerce(v, args[0], None, path) for v in value)
    if hint is type(None) and value is None:
        return None
    if hint is float and type(value) in (int, float) and math.isfinite(value):
        return float(value)
    if hint in (str, bool, int) and type(value) is hint:
        return value
    raise ValueError(f"{path}: expected {hint}, got {type(value).__name__}")


def merge_config(base, patch, prefix="config"):
    """Strict nested merge; old checkpoints inherit only genuinely new fields."""
    out = copy.deepcopy(base)
    schema = {f.name for f in fields(out)}
    unknown = set(patch) - schema
    if unknown:
        raise ValueError(f"{prefix}: unsupported fields {sorted(unknown)}")
    hints = get_type_hints(type(out))
    for key, value in patch.items():
        setattr(out, key, _coerce(value, hints[key], getattr(out, key), f"{prefix}.{key}"))
    return out


def apply_overrides(cfg, args):
    patch = {}
    for arg in args:
        key, separator, raw = arg.partition("=")
        if not separator or not key or any(not p for p in key.split(".")):
            raise ValueError(f"expected key=value, got {arg!r}")
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        node = patch
        for part in key.split(".")[:-1]:
            if part in node and not isinstance(node[part], dict):
                raise ValueError(f"conflicting override: {key}")
            node = node.setdefault(part, {})
        node[key.split(".")[-1]] = value
    return merge_config(cfg, patch)


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_launch(defaults, args, *, from_scratch=False):
    """Restore embedded checkpoint config -> explicit config -> preset -> CLI.

    This resumes model/optimizer state with fresh simulator/history/replay/RNG.
    It deliberately does not claim exact trajectory continuation.
    """
    import torch

    special, ordinary = {}, []
    for arg in args:
        key, sep, value = arg.partition("=")
        if sep and key in {"config", "preset", "additional_iterations", "resume"}:
            special[key] = value
        else:
            ordinary.append(arg)
    cfg, parent, checkpoint = defaults, None, None
    resume = special.get("resume")
    if from_scratch and resume and resume != "null":
        raise ValueError("--from-scratch cannot load resume=; start without a checkpoint")
    if resume and resume != "null":
        path = Path(resume).expanduser().resolve()
        checkpoint = torch.load(path, map_location="cpu", weights_only=True)
        if checkpoint.get("format") != "supermimic_hope_core_v1":
            raise ValueError("resume requires a supermimic_hope_core_v1 checkpoint")
        if not isinstance(checkpoint.get("config"), dict):
            raise ValueError("checkpoint has no saved configuration")
        cfg = merge_config(cfg, checkpoint["config"])
        parent = {"path": str(path), "sha256": file_sha256(path), "iteration": checkpoint["iteration"],
                  "env_steps": checkpoint.get("env_steps"), "actor_weights": "raw actor; averaged actor also retained"}
        cfg.resume = str(path)
    # Never reuse a parent's output directory or its previous resume path.
    cfg.out = None
    if not parent:
        cfg.resume = None
    for key in ("config", "preset"):
        if key in special:
            patch = json.loads(Path(special[key]).read_text())
            patch.pop("resume", None)
            if key == "config":
                patch.pop("out", None)
            cfg = merge_config(cfg, patch)
    cfg = apply_overrides(cfg, ordinary)
    if parent and cfg.resume != parent["path"]:
        raise ValueError("config/preset cannot change the explicit resume checkpoint")
    if "additional_iterations" in special:
        if any(arg.startswith("max_iterations=") for arg in ordinary):
            raise ValueError("use additional_iterations or max_iterations, not both")
        count = json.loads(special["additional_iterations"])
        if type(count) is not int or count <= 0:
            raise ValueError("additional_iterations must be a positive integer")
        cfg.max_iterations = (parent["iteration"] if parent else 0) + count
    if parent and cfg.max_iterations <= parent["iteration"]:
        raise ValueError("max_iterations would perform no updates; set additional_iterations")
    if cfg.num_envs <= 0 or cfg.frames <= 0 or cfg.max_iterations <= 0:
        raise ValueError("environment, history and iteration counts must be positive")
    cfg.task.target_updates.validate()
    if cfg.task.target_updates.enabled and (max(cfg.task.target_error) > 0 or max(cfg.task.target_refine_tts) > 0):
        raise ValueError("disable legacy target_error/target_refine_tts when using target_updates")
    if parent:
        # The current loader cannot migrate actor architectures or observation histories.
        for key in ("frames", "actor_hidden", "critic_hidden", "dynamics_hidden"):
            old = checkpoint["config"][key]
            new = getattr(cfg, key)
            mismatch = list(old) != list(new) if isinstance(old, (list, tuple)) else old != new
            if mismatch:
                raise ValueError(f"resume architecture mismatch: {key}")
    receipt = {"schema_version": 1, "parent_checkpoint": parent, "overrides": ordinary,
               "algorithm": "SuperMimic: learned dynamics and policy backpropagation through imagined rollouts",
               "initialization": "checkpoint model/optimizer continuation" if parent else "random actor, critic and world model; fresh optimizers",
               "from_scratch_requested": from_scratch,
               "configuration_files": {key: {"path": str(Path(special[key]).resolve()),
                                             "sha256": file_sha256(special[key])}
                                       for key in ("config", "preset") if key in special},
               "collection_resume": "fresh simulator, RNG, history and replay; model/optimizer continuation only" if parent else "new simulator, RNG, history and replay; no checkpoint loaded"}
    return cfg, receipt


def preflight(cfg, package):
    """Report missing dependencies/data before allocating CUDA or loading assets."""
    import torch

    package = Path(package).resolve()
    assets = package.parent / "whole_body_tracking" / cfg.task.assets
    paths = [assets / n for n in ("manifest.json", "physical_tuple_bank.npz", "reference_adapter.npz",
                                  "stand_forehand.npz", "stand_backhand.npz", "step_forehand.npz", "step_backhand.npz")]
    paths.append(package.parents[1] / "a3_deploy/A3_MuJoCo_Sim/aimrt_mujoco_sim/src/models/bin/cfg/model/a3_pingpong/a3_pingpong.xml")
    if cfg.task.planner_bank:
        paths.append(Path(cfg.task.planner_bank))
    paths.extend(package / p for p in cfg.task.extra_bank.split(",") if p and cfg.task.extra_probability > 0)
    for name in ("window_adapter", "direct_window_adapter", "mesh_drift_calibration"):
        value = getattr(cfg.task, name)
        if value:
            paths.append(Path(value))
    if cfg.sim.actuator_fit:
        paths.append(Path(cfg.sim.actuator_fit))
    missing, pointers = [], []
    for path in paths:
        if not path.is_file():
            missing.append(str(path))
        else:
            with path.open("rb") as stream:
                if stream.read(100).startswith(b"version https://git-lfs.github.com/spec/v1"):
                    pointers.append(str(path))
    dependencies = {name: importlib.util.find_spec(name) is not None for name in ("mujoco", "mujoco_warp", "warp", "numpy")}
    try:
        device = torch.device(cfg.device)
        cuda = device.type == "cuda" and torch.cuda.is_available() and (
            device.index is None or device.index < torch.cuda.device_count())
    except (RuntimeError, ValueError):
        cuda = False
    metadata_bytes = cfg.buffer_steps * cfg.num_envs * (4 * 8 + 4 + 2) if cfg.task.target_updates.enabled else 0
    return {"ready": not missing and not pointers and all(dependencies.values()) and cuda,
            "cuda_available": cuda, "dependencies": dependencies, "missing_files": missing,
            "lfs_pointers_without_payloads": pointers, "required_files": [str(p) for p in paths],
            "target_metadata_bytes": metadata_bytes}
