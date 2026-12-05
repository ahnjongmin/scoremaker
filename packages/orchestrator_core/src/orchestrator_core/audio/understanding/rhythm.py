"""Tempo, beat grid, downbeats/meter and rhythm descriptors.

Method (librosa-based, no learned beat model available offline — see report):
- Onset envelope from the drum+bass stems when present (cleaner pulse), else the mix.
- Tempo: tempogram autocorrelation peaks; octave ambiguity resolved with a log-Gaussian prior around 110 BPM.
- Beats: dynamic-programming beat tracker (Ellis 2007) at the chosen tempo.
- Meter (3 vs 4) and downbeat phase: beat-synchronous accent (low-frequency onset + harmonic change);
  the period/phase with the strongest periodic accent wins. 6/8, 5/4, 7/8 are not detected (reported as 4/4 or
  3/4 with low confidence).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np

HOP = 512


@dataclass
class RhythmResult:
    bpm: float
    bpm_confidence: float
    bpm_alternatives: list[tuple[float, float]]
    beats: list[float]
    beat_confidence: list[float]
    downbeats: list[float]
    beats_per_bar: int
    meter_confidence: float
    descriptors: dict[str, Any] = field(default_factory=dict)


def _onset_env(y: np.ndarray, sr: int) -> np.ndarray:
    import librosa

    return librosa.onset.onset_strength(y=y, sr=sr, hop_length=HOP, aggregate=__import__("numpy").median)


def estimate_tempo(env: np.ndarray, sr: int) -> tuple[float, float, list[tuple[float, float]]]:
    import librosa
    import numpy as np

    ac = librosa.autocorrelate(env, max_size=int(4.0 * sr / HOP))
    ac[: int(0.25 * sr / HOP)] = 0  # ignore > 240 BPM
    lags = np.arange(len(ac))
    with np.errstate(divide="ignore"):
        bpms = 60.0 * sr / (HOP * np.maximum(lags, 1))
    prior = np.exp(-0.5 * (np.log2(np.maximum(bpms, 1e-3) / 110.0) / 0.9) ** 2)
    score = np.maximum(ac, 0) * prior
    peaks = [i for i in range(2, len(score) - 1) if score[i] > score[i - 1] and score[i] >= score[i + 1]]
    if not peaks:
        return 120.0, 0.0, []
    peaks.sort(key=lambda i: score[i], reverse=True)
    top = peaks[:5]
    # parabolic refinement of the best lag
    i = top[0]
    a, b, c = score[i - 1], score[i], score[i + 1]
    denom = a - 2 * b + c
    shift = 0.5 * (a - c) / denom if denom else 0.0
    bpm = float(60.0 * sr / (HOP * (i + shift)))
    total = sum(score[j] for j in top) or 1e-9
    alts = [(round(float(bpms[j]), 1), round(float(score[j] / total), 3)) for j in top[1:4]]
    # confidence: dominance of the winning peak over the runner-up that is not a 2x/0.5x relative
    second = next((score[j] for j in top[1:] if not 0.45 < bpms[j] / bpms[i] < 0.55 and
                   not 1.9 < bpms[j] / bpms[i] < 2.1), 0.0)  # fmt: skip
    conf = float(np.clip((b - second) / (b + 1e-9), 0, 1))
    return bpm, round(conf, 3), alts


def analyse_rhythm(mix: np.ndarray, sr: int, drums: np.ndarray | None = None, bass: np.ndarray | None = None,
                   harmonic: np.ndarray | None = None) -> RhythmResult:  # fmt: skip
    import librosa
    import numpy as np

    pulse_src = mix
    if drums is not None and bass is not None:
        d_e, b_e = float(np.mean(drums**2)), float(np.mean(bass**2))
        if d_e + b_e > 0.05 * float(np.mean(mix**2)):
            pulse_src = drums + 0.5 * bass
    env = _onset_env(pulse_src, sr)
    bpm, bpm_conf, alts = estimate_tempo(env, sr)
    _, beat_frames = librosa.beat.beat_track(onset_envelope=env, sr=sr, hop_length=HOP, bpm=bpm, tightness=120,
                                             trim=True)  # fmt: skip
    beats = librosa.frames_to_time(beat_frames, sr=sr, hop_length=HOP)
    if len(beats) < 4:
        return RhythmResult(bpm, 0.0, alts, [float(t) for t in beats], [0.0] * len(beats), [], 4, 0.0)

    # per-beat confidence: normalised onset strength near the beat
    norm = env / (np.percentile(env, 95) + 1e-9)
    bconf = [float(np.clip(norm[max(0, f - 2) : f + 3].max(), 0, 1)) for f in beat_frames]
    # refine BPM from the tracked grid (median IBI)
    ibi = np.diff(beats)
    step = float(np.median(ibi))
    bpm_grid = float(60.0 / step)
    # Peak dominance alone is over-confident on short or beat-less audio (e.g. a slow chord-change rate read as a
    # tempo). Scale it by the evidence: number of tracked beats (full at >= 16) and pulse clarity at the beats.
    evidence = min(1.0, len(beats) / 16.0) * float(np.sqrt(np.clip(np.median(bconf), 0, 1)))
    bpm_conf = round(bpm_conf * evidence, 3)
    # The tracker drops weak edges (e.g. a drum-less intro). Extend the grid at the median period over the rest of
    # the audible content; extrapolated beats get a low confidence.
    dur = len(mix) / sr
    rms = librosa.feature.rms(y=mix, hop_length=HOP)[0]
    audible = np.where(20 * np.log10(np.maximum(rms, 1e-9) / (rms.max() + 1e-9)) > -40)[0]
    c_start = float(librosa.frames_to_time(audible[0], sr=sr, hop_length=HOP)) if len(audible) else 0.0
    c_end = float(librosa.frames_to_time(audible[-1], sr=sr, hop_length=HOP)) if len(audible) else dur
    pre = []
    t = beats[0] - step
    while t >= max(0.0, c_start - step * 0.25):
        pre.append(t)
        t -= step
    post = []
    t = beats[-1] + step
    while t <= min(dur, c_end + step * 0.25):
        post.append(t)
        t += step
    beats = np.r_[pre[::-1], beats, post]
    bconf = [0.3] * len(pre) + bconf + [0.3] * len(post)
    beat_frames = np.asarray(librosa.time_to_frames(beats, sr=sr, hop_length=HOP))

    # accent features per beat
    low = librosa.onset.onset_strength(y=bass if bass is not None else mix, sr=sr, hop_length=HOP,
                                       fmax=200)  # fmt: skip
    harm = harmonic if harmonic is not None else mix
    chroma = librosa.feature.chroma_cqt(y=harm, sr=sr, hop_length=HOP)
    # unpadded sync: column k = interval [beat k, beat k+1), so change[k] is the harmonic change *at* beat k
    csync = librosa.util.sync(chroma, beat_frames.tolist(), aggregate=np.median, pad=False)
    change = np.r_[0, np.linalg.norm(np.diff(csync, axis=1), axis=0)]
    change = np.r_[change, np.zeros(max(0, len(beat_frames) - len(change)))][: len(beat_frames)]
    lowb = np.array([low[max(0, f - 2) : f + 3].max() if f < len(low) else 0 for f in beat_frames])
    if harmonic is None and drums is not None:
        kick = librosa.onset.onset_strength(y=drums, sr=sr, hop_length=HOP, fmax=150)
        lowb = lowb + np.array([kick[max(0, f - 2) : f + 3].max() if f < len(kick) else 0 for f in beat_frames])
    accent = lowb / (lowb.max() + 1e-9) + 0.8 * change / (change.max() + 1e-9)

    best = (0.0, 4, 0)
    scores: dict[int, float] = {}
    for period in (3, 4):
        phase_scores = []
        for phase in range(period):
            on = accent[phase::period].mean()
            off = np.delete(accent, np.s_[phase::period]).mean()
            phase_scores.append(on - off)
        ph = int(np.argmax(phase_scores))
        scores[period] = float(phase_scores[ph])
        if phase_scores[ph] > best[0]:
            best = (float(phase_scores[ph]), period, ph)
    _, per, phase = best
    s3, s4 = max(scores[3], 1e-9), max(scores[4], 1e-9)
    meter_conf = float(np.clip(abs(s4 - s3) / max(s3, s4) + 0.2 * (best[0] > 0.15), 0, 1))
    downbeats = [float(t) for t in beats[phase::per]]

    # descriptors
    onsets = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=HOP, units="time")
    dur = len(mix) / sr
    desc: dict[str, Any] = {
        "onset_density_per_s": round(len(onsets) / max(dur, 1e-9), 3),
        "tempo_stability": round(float(1 - np.std(ibi) / (np.mean(ibi) + 1e-9)), 3),
        "pulse_source": "drums+bass" if pulse_src is not mix else "mix",
    }
    # swing: ratio of onsets on the off-8th between beats (long-short = > 0.55 of the beat)
    pos = []
    for t in onsets:
        k = np.searchsorted(beats, t) - 1
        if 0 <= k < len(beats) - 1:
            pos.append((t - beats[k]) / (beats[k + 1] - beats[k]))
    pos_arr = np.array(pos)
    offbeat = pos_arr[(pos_arr > 0.35) & (pos_arr < 0.8)]
    if len(offbeat) >= 8:
        desc["swing_ratio"] = round(float(np.median(offbeat) / (1 - np.median(offbeat))), 3)
        desc["subdivision_8th_share"] = round(len(offbeat) / max(len(pos_arr), 1), 3)
    if drums is not None and float(np.mean(drums**2)) > 1e-6:
        desc["drums"] = _drum_pattern(drums, sr, beats, per, phase)
    return RhythmResult(round(bpm_grid, 2), bpm_conf, alts, [round(float(t), 4) for t in beats],
                        [round(c, 3) for c in bconf], downbeats, per, round(meter_conf, 3), desc)  # fmt: skip


def _drum_pattern(drums: np.ndarray, sr: int, beats: np.ndarray, per: int, phase: int) -> dict[str, Any]:
    """Coarse kick/snare/hi-hat onset grids (16th-note bins over one bar, averaged over the song)."""
    import librosa
    import numpy as np

    bands = {"kick": (20, 150), "snare": (150, 2500), "hihat": (6000, 11000)}
    S = np.abs(librosa.stft(drums, n_fft=2048, hop_length=HOP))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    out: dict[str, Any] = {}
    bar_beats = beats[phase:]
    for name, (lo, hi) in bands.items():
        band = S[(freqs >= lo) & (freqs < hi)].sum(axis=0)
        env = np.maximum(0, np.diff(band, prepend=band[0]))
        on = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=HOP, units="time")
        grid = np.zeros(per * 4)
        for t in on:
            k = np.searchsorted(bar_beats, t) - 1
            if 0 <= k < len(bar_beats) - 1:
                frac = (t - bar_beats[k]) / (bar_beats[k + 1] - bar_beats[k])
                grid[(k % per) * 4 + min(3, int(round(frac * 4)) % 4)] += 1
        bars = max(1, (len(bar_beats) - 1) // per)
        out[name] = [round(float(v / bars), 2) for v in grid]
    return out
