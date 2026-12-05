"""Aggregate ``var/eval-runs/**/result.json`` into Markdown tables + a JSON summary.

python -m scoremaker_eval.report --runs ../var/eval-runs --out ../docs/eval
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

DATASET_INFO = {
    "synth_pop": ("합성 팝 (FluidSynth)", "합성", "보컬형 팝 반주; 정답 MIDI 정확. 실제 녹음보다 쉬운 상한선"),
    "synth_chorale": ("합성 바흐 코랄 (FluidSynth)", "합성", "4성부 앙상블; music21 코퍼스"),
    "maestro": ("MAESTRO v3 test (30s × 6)", "실제", "실연 피아노, Disklavier 정렬 MIDI"),
    "trios": ("TRIOS", "실제", "실연 실내악 트리오(멀티트랙 녹음) + 정렬 MIDI"),
    "guitarset": ("GuitarSet comp (×6)", "실제", "어쿠스틱 기타 반주 실연, 노트·코드 주석"),
    "vocadito_solo": ("vocadito solo (×10)", "실제", "실제 독창 보컬, 노트 주석"),
    "vocadito_mix": ("vocadito + 합성 반주 (×10)", "반합성", "실제 보컬 위에 합성 반주 -3 dB 믹스"),
}


def _mean(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(statistics.fmean(xs), 3) if xs else None


def _fmt(x: Any) -> str:
    if x is None:
        return "–"
    if isinstance(x, float):
        return f"{x:.3f}"
    return str(x)


def load(runs: Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text()) for p in sorted(runs.glob("*/*/result.json"))]


def aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
    by_ds: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        by_ds[r["dataset"]].append(r)
    out: dict[str, Any] = {"datasets": {}}
    for ds, items in by_ds.items():
        agg: dict[str, Any] = {"n": len(items), "real": items[0].get("real", False)}
        agg["duration_s_total"] = round(sum(i["duration_s"] for i in items), 1)
        agg["pipeline_runtime_s_total"] = round(sum(i["pipeline_runtime_s"] for i in items), 1)
        agg["rtf"] = round(agg["pipeline_runtime_s_total"] / max(agg["duration_s_total"], 1e-9), 3)
        agg["errors"] = sorted({e["code"] for i in items for e in i.get("errors", [])})
        agg["input_class"] = dict(
            sorted(
                (
                    (c, sum(1 for i in items if i.get("input_class") == c))
                    for c in {i.get("input_class") for i in items}
                ),
                key=lambda kv: -kv[1],
            )
        )
        m: dict[str, Any] = {}
        for group in ("chords", "key", "tempo", "beats", "meter", "sections"):
            vals: dict[str, list[float]] = defaultdict(list)
            for i in items:
                for k, v in (i["metrics"].get(group) or {}).items():
                    if isinstance(v, (int, float)) and k not in ("est", "ref", "est_sections", "ref_sections"):
                        vals[k].append(float(v))
            if vals:
                m[group] = {k: _mean(v) for k, v in vals.items()}
        tr: dict[str, Any] = {}
        for role in ("all_notes", "melody", "bass"):
            models: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
            for i in items:
                for model, met in (i["metrics"].get("transcription", {}).get(role) or {}).items():
                    if met.get("onset_recall"):  # recompute with the polyphony-safe definition (see compare.py)
                        met = {**met, "pitch_accuracy": min(1.0, met["recall"] / met["onset_recall"])}
                    for k in ("precision", "recall", "f1", "onset_f1", "pitch_accuracy", "f1_with_offset",
                              "f1_octave_folded"):  # fmt: skip
                        if met.get(k) is not None:
                            models[model][k].append(met[k])
                    models[model]["n"].append(1)
            if models:
                tr[role] = {
                    mdl: {k: (len(v) if k == "n" else _mean(v)) for k, v in kv.items()} for mdl, kv in models.items()
                }
        m["transcription"] = tr
        agg["metrics"] = m
        rt: dict[str, list[float]] = defaultdict(list)
        for i in items:
            for k, v in (i.get("model_runtime_s") or {}).items():
                name = k.split(":")[0] + ("-full" if "model=full" in k else "")
                rt[name].append(v / max(i["duration_s"], 1e-9))
            rt["separation"].append(i.get("separation_s", 0) / max(i["duration_s"], 1e-9))
        agg["model_rtf"] = {k: _mean(v) for k, v in rt.items()}
        out["datasets"][ds] = agg
    tot_audio = sum(r["duration_s"] for r in results)
    tot_pipe = sum(r["pipeline_runtime_s"] for r in results)
    out["overall"] = {
        "items": len(results),
        "audio_s": round(tot_audio, 1),
        "pipeline_runtime_s": round(tot_pipe, 1),
        "rtf": round(tot_pipe / max(tot_audio, 1e-9), 3),
    }
    return out


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(_fmt(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def markdown(agg: dict[str, Any]) -> str:
    ds = agg["datasets"]
    order = [d for d in DATASET_INFO if d in ds] + [d for d in ds if d not in DATASET_INFO]
    parts = ["## 데이터셋\n"]
    parts.append(_table(
        ["데이터셋", "구분", "곡 수", "총 길이(s)", "RTF", "입력 분류", "기록된 오류"],
        [[DATASET_INFO.get(d, (d,))[0], DATASET_INFO.get(d, (d, "?"))[1], ds[d]["n"], ds[d]["duration_s_total"],
          ds[d]["rtf"], ", ".join(f"{k}:{v}" for k, v in ds[d]["input_class"].items()),
          ", ".join(ds[d]["errors"]) or "없음"] for d in order],
    ))  # fmt: skip
    parts.append("\nRTF = 파이프라인 처리시간 / 오디오 길이 (4 vCPU, CPU 전용, compare_models=True 포함).\n")

    parts.append("\n## 음악 이해 (전역 분석)\n")
    rows = []
    for d in order:
        m = ds[d]["metrics"]
        rows.append([
            DATASET_INFO.get(d, (d,))[0],
            m.get("tempo", {}).get("acc1"), m.get("tempo", {}).get("acc2"),
            m.get("beats", {}).get("beat_f"), m.get("beats", {}).get("downbeat_f"),
            m.get("meter", {}).get("correct"),
            m.get("key", {}).get("exact"), m.get("key", {}).get("weighted"),
            m.get("chords", {}).get("root"), m.get("chords", {}).get("majmin"), m.get("chords", {}).get("sevenths"),
            m.get("sections", {}).get("boundary_f@3s"), m.get("sections", {}).get("pairwise_f"),
        ])  # fmt: skip
    parts.append(_table(
        ["데이터셋", "Tempo Acc1", "Tempo Acc2", "Beat F", "Downbeat F", "박자표", "Key 정확", "Key 가중",
         "Chord root", "Chord majmin", "Chord 7th", "Section 경계F@3s", "Section pairwise F"], rows))  # fmt: skip
    parts.append("\n'–' = 해당 데이터셋에 정답 주석이 없음.\n")

    for role, title in (("all_notes", "전체 음표 (다성)"), ("melody", "멜로디"), ("bass", "베이스")):
        parts.append(f"\n## 음표 추출 — {title}\n")
        parts.append(
            "Note F1: onset ±50 ms & pitch ±50 cent, offset 무시 (mir_eval). "
            "Offset F1: offset 포함. Octave-folded: 옥타브 오류 허용. Pitch acc: onset이 맞은 음 중 음높이 정확 비율.\n"
        )
        for d in order:
            t = ds[d]["metrics"]["transcription"].get(role)
            if not t:
                continue
            parts.append(f"\n**{DATASET_INFO.get(d, (d,))[0]}**\n")
            rows = sorted(
                ([mdl, v.get("precision"), v.get("recall"), v.get("f1"), v.get("onset_f1"), v.get("pitch_accuracy"),
                  v.get("f1_with_offset"), v.get("f1_octave_folded"), v.get("n")] for mdl, v in t.items()),
                key=lambda r: -(r[3] or 0),
            )  # fmt: skip
            parts.append(_table(["모델", "P", "R", "Note F1", "Onset F1", "Pitch acc", "Offset F1", "Oct-fold F1", "n"],
                                rows))  # fmt: skip
    parts.append("\n## 모델별 처리 속도 (RTF, 낮을수록 빠름)\n")
    keys = sorted({k for d in order for k in ds[d]["model_rtf"]})
    parts.append(_table(["모델"] + [DATASET_INFO.get(d, (d,))[0] for d in order],
                        [[k] + [ds[d]["model_rtf"].get(k) for d in order] for k in keys]))  # fmt: skip
    o = agg["overall"]
    parts.append(
        f"\n전체: {o['items']}곡, 오디오 {o['audio_s']} s, 파이프라인 {o['pipeline_runtime_s']} s, RTF {o['rtf']}.\n"
    )
    return "\n".join(parts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=Path, default=Path("../var/eval-runs"))
    ap.add_argument("--out", type=Path, default=Path("../docs/eval"))
    a = ap.parse_args()
    agg = aggregate(load(a.runs))
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "phase2-results.json").write_text(json.dumps(agg, indent=1, ensure_ascii=False))
    (a.out / "phase2-tables.md").write_text(markdown(agg))
    print(markdown(agg))


if __name__ == "__main__":
    main()
