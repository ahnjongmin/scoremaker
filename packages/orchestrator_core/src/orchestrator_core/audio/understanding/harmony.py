"""Key and chord estimation.

Chords: beat-synchronous CQT chroma of the harmonic stems (bass + other [+ piano/guitar]; vocals and drums
excluded) matched against 6 qualities (maj, min, 7, maj7, min7, dim) × 12 roots + N.C. Bass-stem chroma adds
root evidence and slash basses.
An HMM (Viterbi decoding, forward–backward posteriors) smooths the sequence; a chord's confidence is its mean
posterior. This is a classical template method — expect ~60–75% major/minor accuracy on clean pop and much
less on dense or jazz harmony (see evaluation report).

Key: Krumhansl–Kessler profile correlation on duration-weighted chroma, plus a tonic-chord bonus from the chord
sequence. One global key; modulations are not tracked yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np

PC_SHARP = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
QUALITIES: dict[str, list[int]] = {
    "maj": [0, 4, 7],
    "min": [0, 3, 7],
    "7": [0, 4, 7, 10],
    "maj7": [0, 4, 7, 11],
    "min7": [0, 3, 7, 10],
    "dim": [0, 3, 6],
}
# "sus4" was removed after the Phase 2 evaluation: it mostly absorbed power chords / open voicings (C5 -> F:sus4 or
# G:sus4), costing ~10 points of root accuracy on GuitarSet and ~8 on the synthetic pop set.
# prior penalty per quality (template score units): richer / rarer chords must explain the chroma clearly better
QUALITY_PENALTY: dict[str, float] = {"7": 0.04, "maj7": 0.04, "min7": 0.04, "dim": 0.02}
KK_MAJOR = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
KK_MINOR = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
# preferred spelling of tonics (fewest accidentals)
MAJOR_NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
MINOR_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B"]
FIFTHS_MAJOR = [0, -5, 2, -3, 4, -1, 6, 1, -4, 3, -2, 5]


@dataclass
class ChordSeg:
    start_s: float
    end_s: float
    root: int | None  # pitch class, None = N.C.
    quality: str  # "maj" | ... | "N"
    bass: int | None
    confidence: float
    alternatives: list[tuple[str, float]] = field(default_factory=list)

    @property
    def label(self) -> str:
        return chord_label(self.root, self.quality, self.bass)


@dataclass
class KeyResult:
    tonic: int
    mode: str  # "major" | "minor"
    confidence: float
    alternatives: list[tuple[str, float]]

    @property
    def name(self) -> str:
        return key_name(self.tonic, self.mode)

    @property
    def fifths(self) -> int:
        return FIFTHS_MAJOR[self.tonic if self.mode == "major" else (self.tonic + 3) % 12]


def key_name(tonic: int, mode: str) -> str:
    return f"{(MAJOR_NAMES if mode == 'major' else MINOR_NAMES)[tonic]} {mode}"


def chord_label(root: int | None, quality: str, bass: int | None = None) -> str:
    """mir_eval / Harte-style label, e.g. ``G:7``, ``C:maj/3`` is written as ``C:maj/E`` for display only."""
    if root is None or quality == "N":
        return "N"
    s = f"{PC_SHARP[root]}:{quality}"
    if bass is not None and bass != root:
        s += f"/{PC_SHARP[bass]}"
    return s


def harte_label(seg: ChordSeg) -> str:
    """Strict Harte syntax for mir_eval (slash bass as interval degree)."""
    if seg.root is None:
        return "N"
    base = f"{PC_SHARP[seg.root]}:{seg.quality}"
    if seg.bass is not None and seg.bass != seg.root:
        iv = (seg.bass - seg.root) % 12
        deg = {3: "b3", 4: "3", 7: "5", 10: "b7", 11: "7", 6: "b5", 5: "4", 2: "2", 9: "6"}.get(iv)
        if deg:
            base += f"/{deg}"
    return base


def _templates() -> tuple[np.ndarray, list[tuple[int | None, str]]]:
    import numpy as np

    rows: list[np.ndarray] = []
    labels: list[tuple[int | None, str]] = []
    for q, ivs in QUALITIES.items():
        for r in range(12):
            v = np.zeros(12)
            for k, iv in enumerate(ivs):
                v[(r + iv) % 12] = 1.0 if k < 3 else 0.7
            v[r] += 0.2
            rows.append(v / np.linalg.norm(v))
            labels.append((r, q))
    return np.array(rows), labels


def _chroma(y: np.ndarray, sr: int, hop: int, bass: bool = False) -> np.ndarray:
    import librosa
    import numpy as np

    if bass:
        C = np.abs(librosa.cqt(y, sr=sr, hop_length=hop, fmin=librosa.note_to_hz("C1"), n_bins=36,
                               bins_per_octave=12))  # fmt: skip
        C = np.log1p(100 * C)
        return librosa.feature.chroma_cqt(C=C, sr=sr, hop_length=hop, n_octaves=3)
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop, fmin=librosa.note_to_hz("C2"), n_octaves=6,
                                        bins_per_octave=36)  # fmt: skip
    return chroma


def estimate_chords(harmonic: np.ndarray, sr: int, beats: list[float], bass: np.ndarray | None = None,
                    duration_s: float | None = None) -> list[ChordSeg]:  # fmt: skip
    import librosa
    import numpy as np

    hop = 512
    dur = duration_s or len(harmonic) / sr
    ch = _chroma(harmonic, sr, hop)
    energy = librosa.feature.rms(y=harmonic, frame_length=2048, hop_length=hop)[0]
    bch = _chroma(bass, sr, hop, bass=True) if bass is not None else None

    # beat-synchronous frames (add 0 and end so the whole song is covered)
    bt = [0.0] + [b for b in beats if 0.05 < b < dur - 0.05] + [dur]
    frames = librosa.time_to_frames(bt, sr=sr, hop_length=hop)
    frames = np.clip(frames, 0, ch.shape[1])
    seg_chroma, seg_bass, seg_energy = [], [], []
    for a, b in zip(frames[:-1], frames[1:], strict=False):
        b = max(b, a + 1)
        seg_chroma.append(np.median(ch[:, a:b], axis=1))
        seg_bass.append(np.mean(bch[:, a:b], axis=1) if bch is not None else np.zeros(12))
        seg_energy.append(float(np.mean(energy[a:b])) if a < len(energy) else 0.0)
    X = np.array(seg_chroma)
    B = np.array(seg_bass)
    E = np.array(seg_energy)
    Xn = X / (np.linalg.norm(X, axis=1, keepdims=True) + 1e-9)
    Bn = B / (B.max(axis=1, keepdims=True) + 1e-9)

    T, labels = _templates()
    score = Xn @ T.T  # (n, 84)
    roots = np.array([r for r, _ in labels])
    score += 0.15 * Bn[:, roots] if bch is not None else 0
    score -= np.array([QUALITY_PENALTY.get(q, 0.0) for _, q in labels])
    # no-chord state: favoured when the harmonic stems are near-silent
    quiet = E < 0.05 * (np.percentile(E, 90) + 1e-9)
    n_score = np.where(quiet, 1.2, 0.45)
    S = np.column_stack([score, n_score])
    labels_all: list[tuple[int | None, str]] = [*labels, (None, "N")]

    beta = 25.0
    logp = beta * S
    logp -= logp.max(axis=1, keepdims=True)
    emis = np.exp(logp)
    emis /= emis.sum(axis=1, keepdims=True)

    k = S.shape[1]
    p_stay = 0.85
    trans = np.full((k, k), (1 - p_stay) / (k - 1))
    np.fill_diagonal(trans, p_stay)
    # forward-backward
    n = len(emis)
    alpha = np.zeros((n, k))
    beta_m = np.zeros((n, k))
    alpha[0] = emis[0] / k
    alpha[0] /= alpha[0].sum()
    for t in range(1, n):
        alpha[t] = emis[t] * (alpha[t - 1] @ trans)
        alpha[t] /= alpha[t].sum() + 1e-300
    beta_m[-1] = 1.0
    for t in range(n - 2, -1, -1):
        beta_m[t] = trans @ (emis[t + 1] * beta_m[t + 1])
        beta_m[t] /= beta_m[t].sum() + 1e-300
    post = alpha * beta_m
    post /= post.sum(axis=1, keepdims=True)
    # Viterbi
    logt = np.log(trans)
    loge = np.log(emis + 1e-300)
    delta = loge[0].copy()
    psi = np.zeros((n, k), dtype=int)
    for t in range(1, n):
        cand = delta[:, None] + logt
        psi[t] = cand.argmax(axis=0)
        delta = cand.max(axis=0) + loge[t]
    path = np.zeros(n, dtype=int)
    path[-1] = int(delta.argmax())
    for t in range(n - 2, -1, -1):
        path[t] = psi[t + 1, path[t + 1]]

    segs: list[ChordSeg] = []
    i = 0
    while i < n:
        j = i
        while j + 1 < n and path[j + 1] == path[i]:
            j += 1
        st = path[i]
        root, q = labels_all[st]
        conf = float(post[i : j + 1, st].mean())
        mean_post = post[i : j + 1].mean(axis=0)
        top = np.argsort(mean_post)[::-1][:4]
        alts = [(chord_label(*labels_all[a]), round(float(mean_post[a]), 3)) for a in top if a != st][:3]
        bass_pc = None
        if root is not None and bch is not None:
            bvec = B[i : j + 1].mean(axis=0)
            cand = int(np.argmax(bvec))
            tones = {(root + iv) % 12 for iv in QUALITIES[q]}
            if cand != root and cand in tones and bvec[cand] > 1.3 * bvec[root]:
                bass_pc = cand
        segs.append(ChordSeg(round(bt[i], 4), round(bt[j + 1], 4), root, q, bass_pc, round(conf, 3), alts))
        i = j + 1
    return segs


def estimate_key(harmonic: np.ndarray, sr: int, chords: list[ChordSeg] | None = None) -> KeyResult:
    import numpy as np

    ch = _chroma(harmonic, sr, 2048)
    prof = ch.sum(axis=1)
    prof = prof / (prof.sum() + 1e-9)
    scores = []
    for mode, ref in (("major", KK_MAJOR), ("minor", KK_MINOR)):
        for t in range(12):
            r = float(np.corrcoef(prof, np.roll(ref, t))[0, 1])
            scores.append((r, t, mode))
    if chords:
        # tonic-chord bonus: share of time spent on the candidate's tonic triad, plus first/last chord
        total = sum(c.end_s - c.start_s for c in chords if c.root is not None) or 1.0
        voiced = [c for c in chords if c.root is not None]
        adj = []
        for r, t, mode in scores:
            want = "min" if mode == "minor" else "maj"
            share = sum(c.end_s - c.start_s for c in voiced if c.root == t and c.quality.startswith(want[:3])) / total
            ends = sum(1 for c in (voiced[:1] + voiced[-1:]) if c.root == t and c.quality.startswith(want[:3]))
            adj.append((r + 0.35 * share + 0.05 * ends, t, mode))
        scores = adj
    scores.sort(reverse=True)
    best, second = scores[0], scores[1]
    soft = np.exp(12 * np.array([s for s, _, _ in scores[:6]]))
    soft /= soft.sum()
    conf = float(np.clip((best[0] - second[0]) / 0.12, 0, 1) * np.clip(best[0] / 0.75, 0, 1))
    alts = [(key_name(t, m), round(float(p), 3)) for (_, t, m), p in zip(scores[1:4], soft[1:4], strict=False)]
    return KeyResult(best[1], best[2], round(conf, 3), alts)


ROMAN_MAJOR = {0: "I", 2: "ii", 4: "iii", 5: "IV", 7: "V", 9: "vi", 11: "vii°"}
ROMAN_MINOR = {0: "i", 2: "ii°", 3: "III", 5: "iv", 7: "V", 8: "VI", 10: "VII"}


def roman(seg: ChordSeg, key: KeyResult) -> tuple[str | None, str | None]:
    """Roman numeral and T/S/D function for diatonic chords (None for non-diatonic/N.C.)."""
    if seg.root is None:
        return None, None
    deg = (seg.root - key.tonic) % 12
    table = ROMAN_MAJOR if key.mode == "major" else ROMAN_MINOR
    r = table.get(deg)
    if r is None:
        return None, "other"
    minorish = seg.quality in ("min", "min7")
    if r.isupper() == minorish and "°" not in r and not (key.mode == "minor" and deg == 7):
        return None, "other"
    if seg.quality in ("7", "maj7", "min7"):
        r += "7"
    func = {0: "T", 9: "T", 4: "T", 3: "T", 8: "T", 5: "S", 2: "S", 7: "D", 11: "D", 10: "D"}.get(deg, "other")
    return r, func


def summarize_chords(segs: list[ChordSeg]) -> dict[str, Any]:
    voiced = [s for s in segs if s.root is not None]
    return {
        "count": len(voiced),
        "unique": sorted({s.label for s in voiced}),
        "confidence_mean": round(sum(s.confidence for s in voiced) / len(voiced), 3) if voiced else None,
    }
