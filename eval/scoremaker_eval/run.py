"""Run the analysis pipeline + per-model transcription comparisons over the evaluation set.

    uv run python -m scoremaker_eval.run --data var/eval-data --out var/eval-runs [--only maestro,trios]

Each item: full pipeline (what users get) + every applicable transcriber on the relevant source
(model comparison). Results are cached per item in ``--out``; ``report.py`` aggregates them.
"""

from __future__ import annotations

import argparse
import json
import time
import traceback
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from orchestrator_core.audio.analyze import AnalysisOptions, analyze, monophonic_reduce
from orchestrator_core.audio.transcription.base import NoteEvent
from orchestrator_core.audio.transcription.registry import get_transcriber

from . import datasets as D
from . import metrics as M

POLY_SETS = {"maestro", "trios", "guitarset", "synth_chorale", "synth_pop"}


def _load(p: Path) -> tuple[np.ndarray, int]:
    y, sr = sf.read(str(p), dtype="float32", always_2d=True)
    return y.mean(axis=1), sr


def _ir_notes(ir: dict[str, Any], roles: set[str] | None = None) -> list[NoteEvent]:
    out = []
    for part in ir["parts"]:
        for v in part["voices"]:
            if roles and v["role"] not in roles:
                continue
            for n in v["events"]:
                out.append(NoteEvent(n["pitch"]["midi"], n["start_s"], n["start_s"] + n["duration_s"], n["velocity"],
                                     n["confidence"]))  # fmt: skip
    return sorted(out, key=lambda n: n.onset_s)


def _layer_notes(ir: dict[str, Any], kind: str) -> list[NoteEvent]:
    ids: set[str] = set()
    for lay in ir.get("layers", []):
        if lay["kind"] == kind:
            ids |= set(lay["note_ids"])
    out = []
    for part in ir["parts"]:
        for v in part["voices"]:
            for n in v["events"]:
                if n["id"] in ids:
                    out.append(NoteEvent(n["pitch"]["midi"], n["start_s"], n["start_s"] + n["duration_s"],
                                         n["velocity"], n["confidence"]))  # fmt: skip
    return sorted(out, key=lambda n: n.onset_s)


def run_item(item: D.Item, out_root: Path, force: bool = False) -> dict[str, Any]:
    od = out_root / item.dataset / item.gt.name
    res_path = od / "result.json"
    if res_path.exists() and not force:
        return json.loads(res_path.read_text())
    od.mkdir(parents=True, exist_ok=True)
    gt = item.gt
    res: dict[str, Any] = {"dataset": item.dataset, "name": gt.name, "real": item.real, "duration_s": gt.duration_s}
    t0 = time.monotonic()
    piano = item.dataset in ("maestro", "trios", "synth_chorale")
    out = analyze(item.audio, od / "pipeline", options=AnalysisOptions(compare_models=True, piano_model=piano))
    res["pipeline_runtime_s"] = round(time.monotonic() - t0, 2)
    s = out.summary
    ir = json.loads(out.ir.model_dump_json(by_alias=True))
    res["input_class"] = s["input_class"]
    res["errors"] = s["errors"]
    res["separation_s"] = s["separation"].get("runtime_s")
    res["separation_quality"] = s["separation"].get("quality")
    a = s["analysis"]
    res["estimates"] = {k: a[k] for k in ("bpm", "bpm_confidence", "key", "key_confidence", "time_signature",
                                          "meter_confidence")}  # fmt: skip
    g = ir["global"]
    est_chords = [(c["time_s"], c["end_s"], c["label"]) for c in g["chords"]]
    est_beats = [b["time_s"] for b in g["beat_grid"]]
    est_down = [b["time_s"] for b in g["beat_grid"] if b["is_downbeat"]]

    m: dict[str, Any] = {}
    if gt.chords:
        m["chords"] = M.chords([tuple(c) for c in gt.chords], est_chords, gt.duration_s)
        m["chords"]["confidence_mean"] = round(float(np.mean([c["confidence"] for c in g["chords"]])), 3)
    if gt.key:
        m["key"] = M.key(gt.key, a["key"]) | {"confidence": a["key_confidence"]}
    if gt.tempo_bpm:
        m["tempo"] = M.tempo(gt.tempo_bpm, a["bpm"]) | {"confidence": a["bpm_confidence"]}
    if gt.beats:
        m["beats"] = M.beats(gt.beats, est_beats, gt.downbeats, est_down)
        m["meter"] = {"correct": float(int(a["time_signature"].split("/")[0]) == gt.beats_per_bar),
                      "confidence": a["meter_confidence"]}  # fmt: skip
    if gt.sections:
        m["sections"] = M.sections([tuple(x) for x in gt.sections], a["sections"])

    # ---- transcription comparisons -------------------------------------------------------------------------
    stems_dir = od / "pipeline"
    mix, sr = _load(item.audio)
    stems = {p.stem.replace("stem-", ""): _load(p) for p in stems_dir.glob("stem-*.flac")}
    tr_cache: dict[str, list[NoteEvent]] = {}

    def run(transcriber: str, src: str, **kw: Any) -> list[NoteEvent] | None:
        key = f"{transcriber}@{src}" + ("" if not kw else ":" + ",".join(f"{k}={v}" for k, v in sorted(kw.items())))
        if key in tr_cache:
            return tr_cache[key]
        audio, a_sr = (mix, sr) if src == "mix" else stems.get(src, (None, None))
        if audio is None:
            return None
        try:
            t1 = time.monotonic()
            tr = get_transcriber(transcriber, **kw).transcribe(audio, a_sr, stem=src)
            res.setdefault("model_runtime_s", {})[key] = round(time.monotonic() - t1, 2)
            tr_cache[key] = tr.notes
        except Exception as e:  # noqa: BLE001
            res.setdefault("model_errors", {})[key] = f"{type(e).__name__}: {e}"
            tr_cache[key] = None  # type: ignore[assignment]
        return tr_cache[key]

    tm: dict[str, dict[str, Any]] = {}
    pitched_roles = [r for r in gt.tracks if r != "drums"]
    if item.dataset in POLY_SETS:
        ref = M.gt_notes(gt.tracks, pitched_roles)
        cands = {"pipeline (IR, all parts)": _ir_notes(ir), "basic_pitch@mix": run("basic_pitch", "mix")}
        if piano or item.dataset == "guitarset":
            cands["piano_transcription@mix"] = run("piano_transcription", "mix")
        if stems and item.dataset == "synth_pop":
            union = []
            for stem in ("vocals", "bass", "other"):
                union += run("basic_pitch", stem) or []
            cands["basic_pitch@stems(union)"] = union
        tm["all_notes"] = {k: M.notes(ref, v) for k, v in cands.items() if v is not None}
    if "melody" in gt.tracks:
        ref = M.gt_notes(gt.tracks, ["melody"])
        cands = {"pipeline (melody layer)": _layer_notes(ir, "melody")}
        srcs = ["vocals", "other"] if item.dataset == "synth_pop" else ["vocals", "mix"]
        for src in srcs:
            for model, kw in (("crepe", {"fmin": 65.0, "fmax": 1400.0}), ("pyin", {"fmin": 65.0, "fmax": 1400.0})):
                cands[f"{model}@{src}"] = run(model, src, **kw)
            if item.dataset.startswith("vocadito"):  # short clips: also the large CREPE model
                cands[f"crepe-full@{src}"] = run("crepe", src, fmin=65.0, fmax=1400.0, model="full")
            bp = run("basic_pitch", src)
            cands[f"basic_pitch@{src} (skyline)"] = monophonic_reduce(bp, "highest") if bp else None
        tm["melody"] = {k: M.notes(ref, v) for k, v in cands.items() if v is not None}
    if "bass" in gt.tracks:
        ref = M.gt_notes(gt.tracks, ["bass"])
        bp = run("basic_pitch", "bass", fmax=500.0)
        bpm_ = run("basic_pitch", "mix")
        cands = {
            "pipeline (bass layer)": _layer_notes(ir, "bass"),
            "basic_pitch@bass (lowest)": monophonic_reduce(bp, "lowest") if bp else None,
            "crepe@bass": run("crepe", "bass", fmin=33.0, fmax=500.0),
            "pyin@bass": run("pyin", "bass", fmin=33.0, fmax=500.0),
            "basic_pitch@mix (lowest)": monophonic_reduce([n for n in bpm_ or [] if n.pitch < 60], "lowest"),
        }
        tm["bass"] = {k: M.notes(ref, v) for k, v in cands.items() if v is not None}
    m["transcription"] = tm
    res["metrics"] = m
    res["total_runtime_s"] = round(time.monotonic() - t0, 2)
    res_path.write_text(json.dumps(res, indent=1, ensure_ascii=False))
    (od / "summary.json").write_text(json.dumps(s, ensure_ascii=False, default=str))
    return res


def collect(data: Path, only: set[str] | None) -> list[D.Item]:
    items: list[D.Item] = []
    loaders = {"synthetic": D.synthetic, "maestro": D.maestro, "trios": D.trios, "guitarset": D.guitarset,
               "vocadito": D.vocadito}  # fmt: skip
    for name, fn in loaders.items():
        if only and name not in only:
            continue
        items += fn(data)
    return items


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=Path("var/eval-data"))
    ap.add_argument("--out", type=Path, default=Path("var/eval-runs"))
    ap.add_argument("--only", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    only = {x for x in args.only.split(",") if x} or None
    items = collect(args.data, only)
    if args.limit:
        items = items[: args.limit]
    for i, it in enumerate(items):
        t = time.monotonic()
        try:
            r = run_item(it, args.out, force=args.force)
            tm = r["metrics"].get("transcription", {})
            brief = {k: {kk: vv["f1"] for kk, vv in v.items()} for k, v in tm.items()}
            print(f"[{i + 1}/{len(items)}] {it.dataset}/{it.gt.name} {time.monotonic() - t:.0f}s {json.dumps(brief)}",
                  flush=True)  # fmt: skip
        except Exception:  # noqa: BLE001
            print(f"[{i + 1}/{len(items)}] {it.dataset}/{it.gt.name} FAILED\n{traceback.format_exc()}", flush=True)


if __name__ == "__main__":
    main()

_ = asdict
