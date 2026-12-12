"""Causal, per-flight innovation weights for consecutive accepted public solves."""
import numpy as np


class Confidence:
    def __init__(self, shape, multiplier=2):
        self.multiplier = multiplier
        self.floor = np.array([.003, .010])
        self.scale = np.broadcast_to(self.floor, (*shape, 2)).copy()
        self.last = np.zeros((*shape, 2, 3))
        self.valid = np.zeros(shape, dtype=bool)

    def apply(self, old, dp, dv, update, lead):
        # Reset by constructing one instance per batch of independent flights.
        delta = np.stack([dp, dv], axis=-2)
        proposal = old[..., :6].reshape(delta.shape) + delta
        size = np.linalg.norm(delta, axis=-1)
        change = np.linalg.norm(proposal-self.last, axis=-1)
        threshold = self.multiplier*self.scale
        # Pass small changes through. Consecutive consistent solves confirm a real jump.
        confirmed = self.valid[..., None] & (change <= self.floor)
        weight = np.minimum(1., (threshold/np.maximum(size, 1e-10))**2)
        weight = np.where(confirmed | (lead[..., None] > 200), 1., weight)
        active = update & (lead > 0)
        self.scale = np.where(active[...,None], np.maximum(self.floor,
                              .8*self.scale+.2*np.minimum(size, threshold)), self.scale)
        self.last = np.where(active[...,None,None], proposal, self.last)
        self.valid = active
        return dp*weight[...,0:1], dv*weight[...,1:2]
