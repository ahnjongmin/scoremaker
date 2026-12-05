"""Musical section segmentation (McFee & Ellis 2014 Laplacian structural decomposition, beat-synchronous).

Boundaries are snapped to downbeats and sections shorter than two bars are merged. Labels (A, B, C …) are
repetition clusters. The pop function (intro/verse/chorus/…) is a heuristic guess with deliberately capped
confidence: it is not learned from data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np


@dataclass
class SectionSeg:
    start_s: float
    end_s: float
    label: str
    function: str
    confidence: float  # boundary strength (novelty) × label cohesion
    function_confidence: float


def _novelty(ssm: np.ndarray, k: int = 8) -> np.ndarray:
    import numpy as np

    n = len(ssm)
    g = np.outer(np.r_[-np.ones(k), np.ones(k)], np.r_[-np.ones(k), np.ones(k)])
    g = g * np.outer(np.hanning(2 * k), np.hanning(2 * k))
    pad = np.pad(ssm, k, mode="constant")
    nov = np.array([np.sum(pad[i : i + 2 * k, i : i + 2 * k] * -g) for i in range(n)])
    nov = np.maximum(nov, 0)
    return nov / (nov.max() + 1e-9)


def segment(y: np.ndarray, sr: int, beats: list[float], downbeats: list[float], max_sections: int = 8,
            seed: int = 0, min_bars: int = 4) -> list[SectionSeg]:  # fmt: skip
    import librosa
    import numpy as np
    import scipy.cluster.vq
    import scipy.ndimage

    dur = len(y) / sr
    if len(beats) < 16:
        return [SectionSeg(0.0, round(dur, 3), "A", "other", 0.2, 0.0)]
    hop = 512
    bf = librosa.time_to_frames(beats, sr=sr, hop_length=hop).tolist()
    C = librosa.amplitude_to_db(np.abs(librosa.cqt(y=y, sr=sr, hop_length=hop, bins_per_octave=36, n_bins=252)),
                                ref=np.max)  # fmt: skip
    Csync = librosa.util.sync(C, bf, aggregate=np.median)
    mfcc = librosa.feature.mfcc(y=y, sr=sr, hop_length=hop, n_mfcc=13)
    Msync = librosa.util.sync(mfcc, bf)
    rms = librosa.util.sync(librosa.feature.rms(y=y, hop_length=hop), bf)[0]
    bt = np.r_[0.0, np.asarray(beats), dur][: Csync.shape[1] + 1]

    R = librosa.segment.recurrence_matrix(Csync, width=3, mode="affinity", sym=True)
    Rf = librosa.segment.timelag_filter(scipy.ndimage.median_filter)(R, size=(1, 7))
    path_d = np.sum(np.diff(Msync, axis=1) ** 2, axis=0)
    sigma = np.median(path_d) + 1e-9
    path_sim = np.exp(-path_d / sigma)
    Rpath = np.diag(path_sim, k=1) + np.diag(path_sim, k=-1)
    deg_path = np.sum(Rpath, axis=1)
    deg_rec = np.sum(Rf, axis=1)
    mu = deg_path.dot(deg_path + deg_rec) / (np.sum((deg_path + deg_rec) ** 2) + 1e-9)
    A = mu * Rf + (1 - mu) * Rpath
    L = scipy.sparse.csgraph.laplacian(A, normed=True)
    evals, evecs = np.linalg.eigh(L)
    evecs = scipy.ndimage.median_filter(evecs, size=(9, 1))
    gaps = np.diff(evals[: max_sections + 1])
    k = int(np.clip(np.argmax(gaps[1:]) + 2, 2, max_sections))
    X = evecs[:, :k] / (np.linalg.norm(evecs[:, :k], axis=1, keepdims=True) + 1e-9)
    rng = np.random.default_rng(seed)
    _, seg_ids = scipy.cluster.vq.kmeans2(X, k, minit="++", seed=rng)

    # beat labels -> segments, snapped to downbeats, min 2 bars
    db = np.asarray(downbeats) if len(downbeats) else bt
    bar_len = float(np.median(np.diff(db))) if len(db) > 1 else 2.0
    bounds = [0] + [i for i in range(1, len(seg_ids)) if seg_ids[i] != seg_ids[i - 1]] + [len(seg_ids)]
    times = [float(bt[min(b, len(bt) - 1)]) for b in bounds]
    times[-1] = dur
    snapped = [0.0]
    for t in times[1:-1]:
        s = float(db[np.argmin(np.abs(db - t))])
        if s - snapped[-1] >= min_bars * bar_len - 1e-3:
            snapped.append(s)
    if dur - snapped[-1] < min_bars * bar_len and len(snapped) > 1:
        snapped.pop()
    snapped.append(dur)

    ssm = np.corrcoef(Csync.T)
    nov = _novelty(np.nan_to_num(ssm))
    # label each snapped segment with the majority beat cluster, then rename by first appearance
    seg_lbl, seg_conf, seg_energy = [], [], []
    for a, b in zip(snapped[:-1], snapped[1:], strict=False):
        idx = np.where((bt[:-1] >= a - 1e-3) & (bt[:-1] < b - 1e-3))[0]
        idx = idx[idx < len(seg_ids)]
        if len(idx) == 0:
            seg_lbl.append(-1)
            seg_conf.append(0.2)
            seg_energy.append(0.0)
            continue
        vals, cnt = np.unique(seg_ids[idx], return_counts=True)
        seg_lbl.append(int(vals[np.argmax(cnt)]))
        cohesion = float(cnt.max() / cnt.sum())
        bi = int(idx[0])
        strength = float(nov[max(0, bi - 2) : bi + 3].max()) if a > 0 else 1.0
        seg_conf.append(round(min(1.0, 0.5 * cohesion + 0.5 * strength), 3))
        seg_energy.append(float(np.mean(rms[idx])))
    # merge neighbours that fall in the same repetition cluster
    i = 1
    while i < len(seg_lbl):
        if seg_lbl[i] == seg_lbl[i - 1]:
            del snapped[i]
            seg_conf[i - 1] = round((seg_conf[i - 1] + seg_conf[i]) / 2, 3)
            seg_energy[i - 1] = (seg_energy[i - 1] + seg_energy[i]) / 2
            del seg_lbl[i], seg_conf[i], seg_energy[i]
        else:
            i += 1
    names: dict[int, str] = {}
    letters = "ABCDEFGHIJ"
    labels = []
    for c in seg_lbl:
        if c not in names:
            names[c] = letters[len(names) % len(letters)]
        labels.append(names[c])

    # heuristic pop functions
    funcs = ["other"] * len(labels)
    fconf = [0.2] * len(labels)
    counts = {lbl: labels.count(lbl) for lbl in set(labels)}
    repeated = [lbl for lbl, c in counts.items() if c >= 2]
    if repeated:
        energy_by = {
            lbl: np.mean([e for e, x in zip(seg_energy, labels, strict=False) if x == lbl]) for lbl in repeated
        }
        chorus = max(energy_by, key=lambda x: energy_by[x])
        verse = next((lbl for lbl in sorted(repeated, key=lambda x: labels.index(x)) if lbl != chorus), None)
        for i, lbl in enumerate(labels):
            if lbl == chorus:
                funcs[i], fconf[i] = "chorus", 0.45
            elif lbl == verse:
                funcs[i], fconf[i] = "verse", 0.4
    if len(labels) > 2 and counts[labels[0]] == 1 and snapped[1] - snapped[0] <= 8 * bar_len + 1e-3:
        funcs[0], fconf[0] = "intro", 0.5
    if len(labels) > 2 and counts[labels[-1]] == 1 and snapped[-1] - snapped[-2] <= 8 * bar_len + 1e-3:
        funcs[-1], fconf[-1] = "outro", 0.45
    return [
        SectionSeg(round(a, 3), round(b, 3), lbl, f, c, fc)
        for a, b, lbl, f, c, fc in zip(snapped[:-1], snapped[1:], labels, funcs, seg_conf, fconf, strict=False)
    ]
