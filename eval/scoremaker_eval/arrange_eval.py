"""Phase 3 arrangement-engine evaluation.

    uv run python -m scoremaker_eval.arrange_eval [--runs var/eval-runs] [--data var/eval-data] \
        [--out var/eval-arrange] [--report docs/EVAL_REPORT_PHASE3.md]

Inputs
  oracle    synthetic ground truth (pop-1xx, Bach chorales) -> isolates the arrangement engine
  analysis  the Phase 2 analysis IR of the same audio (var/eval-runs/.../pipeline/analysis.ir.json) -> what users get;
            compared against the ground truth in audio time to separate transcription error from arrangement loss
  real      analysis IRs of real recordings without an aligned melody truth (engine/validation metrics only)

Everything here is symbolic: it measures preservation, constraint compliance, validation and export integrity.
It does NOT measure whether the arrangement sounds good; that needs listening tests (docs/TEST_PLAN.md).
"""

from __future__ import annotations

import argparse
import io
import json
import statistics as st
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import mido
from orchestrator_core.arrange import ArrangeSettings, arrange
from orchestrator_core.arrange.constraints import build_spec, registry
from orchestrator_core.arrange.quantize import from_analysis_ir, from_ground_truth
from orchestrator_core.arrange.score import SourceScore
from orchestrator_core.export.arranged import to_midi, to_musicxml
from orchestrator_core.instruments.models import MemberConfig, resolve_member
from orchestrator_core.ir.models import IRDocument

ENSEMBLES: dict[str, list[tuple[str, str | None]]] = {
    "string_quartet": [("violin", "melody"), ("violin", None), ("viola", None), ("cello", None)],
    "pop_band": [("voice_soprano", "melody"), ("acoustic_guitar", None), ("piano", None), ("electric_bass", None)],
    "beginner_duo": [("violin", None), ("piano", None)],
    "solo_piano": [("piano", None)],
    "wind_quartet": [("flute", None), ("clarinet_bb", None), ("alto_sax", None), ("trombone", None)],
    "satb_choir": [("voice_soprano", None), ("voice_alto", None), ("voice_tenor", None), ("voice_bass", None)],
}
MODES: dict[str, dict[str, Any]] = {
    "preservation": {"mode": "preservation"},
    "rearr_f70": {"mode": "rearrangement", "fidelity": 70},
    "rearr_f30": {"mode": "rearrangement", "fidelity": 30},
}
REAL_SETS = ("vocadito_mix", "guitarset", "maestro", "trios")
ONSET_TOL_S = 0.12


def specs_for(ens: str) -> list[Any]:
    diff = "beginner" if ens == "beginner_duo" else "intermediate"
    out = []
    for i, (iid, role) in enumerate(ENSEMBLES[ens]):
        rm = resolve_member(registry().get(iid), MemberConfig(instrument_id=iid, role=role, difficulty=diff))
        out.append(build_spec(i, rm, member_id=f"m{i}", role_explicit=role is not None))
    return out


def measures_ok(xml: str) -> bool:
    root = ET.fromstring(xml)  # noqa: S314 - our own generated XML
    div = int(root.findtext(".//divisions", "1"))
    beats, unit = int(root.findtext(".//time/beats", "4")), int(root.findtext(".//time/beat-type", "4"))
    mdur = div * beats * 4 // unit
    for part in root.findall("part"):
        for m in part.findall("measure"):
            per: Counter[str] = Counter()
            for n in m.findall("note"):
                if n.find("chord") is None:
                    per[n.findtext("voice", "1")] += int(n.findtext("duration", "0"))
            if any(v != mdur for v in per.values()):
                return False
    return True


def melody_match(
    notes_s: list[tuple[float, int]], truth_s: list[tuple[float, int]], tol: float = ONSET_TOL_S
) -> float | None:
    """Share of truth melody notes (onset s, midi) that have a note with the same pitch class within ``tol``."""
    if not truth_s:
        return None
    idx: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for t, p in notes_s:
        idx[int(t * 2)].append((t, p % 12))
    hit = 0
    for t, p in truth_s:
        cands = idx.get(int(t * 2), []) + idx.get(int(t * 2) - 1, []) + idx.get(int(t * 2) + 1, [])
        hit += any(abs(t - u) <= tol and q == p % 12 for u, q in cands)
    return round(hit / len(truth_s), 4)


def raw_melody(doc: IRDocument) -> list[tuple[float, int]]:
    ids = {i for layer in doc.layers if layer.kind == "melody" for i in layer.note_ids}
    return [(n.start_s, n.pitch.midi) for n in doc.all_notes() if n.id in ids]


def src_melody_s(src: SourceScore) -> list[tuple[float, int]]:
    return [(src.seconds_at(n.start), n.pitch) for n in src.melody]


def run_one(
    src: SourceScore,
    ens: str,
    mode: str,
    style: str,
    truth: list[tuple[float, int]] | None,
    raw: list[tuple[float, int]] | None = None,
) -> tuple[dict[str, Any], str]:
    sp = specs_for(ens)
    settings = ArrangeSettings.from_dict({**MODES[mode], "style": style, "difficulty": sp[0].difficulty})
    t0 = time.perf_counter()
    res = arrange(src, sp, settings)
    t_arr = time.perf_counter() - t0
    xml = to_musicxml(res.score, sp, res.plan, title=src.title)
    mid = to_midi(res.score, sp)
    t_all = time.perf_counter() - t0
    try:
        mido.MidiFile(file=io.BytesIO(mid))
        midi_ok = True
    except Exception:  # noqa: BLE001
        midi_ok = False
    b = res.best
    row: dict[str, Any] = {
        "ensemble": ens,
        "mode": mode,
        "style": style,
        "measures": src.n_measures,
        "notes": sum(len(p.notes) for p in res.score.parts),
        "time_arrange_s": round(t_arr, 3),
        "time_total_s": round(t_all, 3),
        "objective": b.objective,
        "terms": b.terms,
        "variant": b.plan.variant,
        "candidates": len(res.candidates),
        "musicxml_measures_ok": measures_ok(xml),
        "midi_ok": midi_ok,
        "unresolved_errors": b.compliance["unresolved_errors"],
        "range_absolute": b.compliance["range_absolute"],
        "range_comfortable": b.compliance["range_comfortable"],
        "min_note_value": b.compliance["min_note_value"],
        "warnings": b.report.counts().get("warning", 0),
        "auto_fixes": b.report.fixes,
        "generated_share": b.style["generated_share"],
        "plan_source": res.plan_source,
        **{k: v for k, v in b.fidelity.items() if not isinstance(v, dict)},
        "melody_actions": b.fidelity["note_actions_by_layer"]["melody"],
    }
    if truth is not None:
        tr = res.score.transpose
        arr_mel = [
            (src.seconds_at(n.start), n.pitch - tr) for p in res.score.parts for n in p.notes if n.layer == "melody"
        ]
        grid = 60.0 / src.bpm / 4 + 0.03  # one 16th note: the notation grid of the score
        row["input_melody_vs_truth"] = melody_match(src_melody_s(src), truth)
        row["arranged_melody_vs_truth"] = melody_match(arr_mel, truth)
        row["input_melody_vs_truth_grid"] = melody_match(src_melody_s(src), truth, grid)
        row["arranged_melody_vs_truth_grid"] = melody_match(arr_mel, truth, grid)
        if raw is not None:
            row["raw_analysis_melody_vs_truth"] = melody_match(raw, truth)
    return row, xml


Item = tuple[str, str, SourceScore, list[tuple[float, int]] | None, str, list[tuple[float, int]] | None]


def items(runs: Path, data: Path) -> list[Item]:
    out: list[Item] = []
    syn = sorted((data / "synthetic").glob("*.json"))
    for f in syn:
        gt = json.loads(f.read_text())
        oracle = from_ground_truth(gt)
        truth = src_melody_s(oracle)
        style = "pop_ballad" if f.stem.startswith("pop") else "classical_chamber"
        out.append((f.stem, "oracle", oracle, truth, style, None))
        ir_p = (
            runs / ("synth_pop" if f.stem.startswith("pop") else "synth_chorale") / f.stem / "pipeline/analysis.ir.json"
        )
        if ir_p.exists():
            doc = IRDocument.model_validate_json(ir_p.read_text())
            out.append((f.stem, "analysis", from_analysis_ir(doc, title=f.stem), truth, style, raw_melody(doc)))
    for ds in REAL_SETS:
        for d in sorted((runs / ds).glob("*/pipeline/analysis.ir.json"))[:3]:
            src = from_analysis_ir(IRDocument.model_validate_json(d.read_text()), title=d.parts[-3])
            out.append((f"{ds}/{d.parts[-3][:28]}", "real", src, None, "pop_ballad", None))
    return out


def mean(xs: list[Any]) -> float | None:
    v = [x for x in xs if isinstance(x, (int, float)) and not isinstance(x, bool)]
    return round(st.mean(v), 3) if v else None


def report(rows: list[dict[str, Any]], path: Path) -> None:
    def table(group_key: str, sel: list[dict[str, Any]], cols: list[tuple[str, str]]) -> list[str]:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in sel:
            groups[r[group_key]].append(r)
        lines = [
            "| " + group_key + " | n | " + " | ".join(c for c, _ in cols) + " |",
            "|---|---:|" + "---:|" * len(cols),
        ]
        for g, rs in groups.items():
            lines.append(
                f"| {g} | {len(rs)} | " + " | ".join(str(mean([r.get(k) for r in rs])) for _, k in cols) + " |"
            )
        return lines

    core = [
        ("멜로디 음 보존", "melody_pitch_preservation"),
        ("멜로디 윤곽", "melody_contour_similarity"),
        ("화성 보존", "harmony_preservation"),
        ("리듬 유사도", "rhythm_similarity"),
        ("원음 유지율", "note_retention"),
        ("편한 음역", "range_comfortable"),
        ("최소 음가", "min_note_value"),
        ("미해결 오류", "unresolved_errors"),
        ("경고", "warnings"),
        ("생성음 비율", "generated_share"),
        ("목적함수", "objective"),
    ]
    total = len(rows)
    xml_ok = sum(r["musicxml_measures_ok"] for r in rows)
    midi_ok = sum(r["midi_ok"] for r in rows)
    unresolved = sum(1 for r in rows if r["unresolved_errors"])
    abs_viol = sum(1 for r in rows if (r["range_absolute"] or 1) < 1)
    times = sorted(r["time_total_s"] for r in rows)
    L = [
        "# Phase 3 편곡 엔진 평가 보고서 (자동 생성)",
        "",
        "`uv run python -m scoremaker_eval.arrange_eval` 로 생성.",
        "모든 수치는 **기호(악보) 수준** 지표입니다 — 원곡 대비 보존율,",
        "사용자 조건 준수, 검증, 내보내기 무결성. **편곡이 듣기 좋은지는 측정하지 않습니다** (청취 평가 미실시).",
        "편곡 계획은 규칙 기반 전략(`plan_source=rules`, D-006: LLM 미사용)입니다.",
        "",
        "## 요약",
        "",
        f"- 실행 {total}건 (곡 × 입력 × 편성 {len(ENSEMBLES)}종 × 모드 {len(MODES)}종)",
        f"- MusicXML 마디 길이 무결성 {xml_ok}/{total}, MIDI 파싱 {midi_ok}/{total}",
        f"- 미해결 오류(음역 밖·동시음 초과 등)가 남은 실행 {unresolved}/{total}, "
        f"절대 음역 위반이 있는 실행 {abs_viol}/{total}",
        f"- 처리 시간(편곡+내보내기) 중앙값 {times[len(times) // 2]:.2f}s, "
        f"최대 {times[-1]:.2f}s (CPU 1코어, 순수 Python)",
        "",
        "## 1. 입력별 (오라클 = 정답 악보 입력, 분석 = Phase 2 분석 IR 입력, 실제 = 정답 없는 실제 녹음)",
        "",
    ]
    L += table("input", rows, core)
    L += ["", "## 2. 모드별 (오라클 입력)", ""]
    L += table("mode", [r for r in rows if r["input"] == "oracle"], core)
    L += ["", "## 3. 편성별 (오라클 입력)", ""]
    L += table("ensemble", [r for r in rows if r["input"] == "oracle"], core)
    gt = [r for r in rows if r.get("input_melody_vs_truth") is not None]
    L += [
        "",
        "## 4. 정답 대비 멜로디 (오디오 시간, ±0.12s · 음이름 일치)",
        "",
        "‘입력’은 Phase 2 분석 결과 자체의 멜로디 정확도, ‘편곡’은 최종 편곡에서 멜로디 레이어의 정확도입니다.",
        "둘의 차이가 편곡 엔진에서 생긴 손실이고, 오라클 입력의 값은 엔진 단독 상한입니다.",
        "",
    ]
    L += table(
        "input",
        gt,
        [
            ("분석 원본(양자화 전)", "raw_analysis_melody_vs_truth"),
            ("입력(양자화 후)", "input_melody_vs_truth"),
            ("편곡", "arranged_melody_vs_truth"),
            ("입력 ±16분", "input_melody_vs_truth_grid"),
            ("편곡 ±16분", "arranged_melody_vs_truth_grid"),
        ],
    )
    L += [
        "",
        "곡별 (분석 입력, preservation · string_quartet):",
        "",
        "| 곡 | 분석 원본 ±0.12s | 양자화 후 ±0.12s | 편곡 ±0.12s | 양자화 후 ±16분 | 편곡 ±16분 | 마디 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in gt:
        if r["input"] == "analysis" and r["mode"] == "preservation" and r["ensemble"] == "string_quartet":
            L.append(
                f"| {r['song']} | {r.get('raw_analysis_melody_vs_truth')} | {r['input_melody_vs_truth']} | "
                f"{r['arranged_melody_vs_truth']} | {r['input_melody_vs_truth_grid']} | "
                f"{r['arranged_melody_vs_truth_grid']} | {r['measures']} |"
            )
    L += ["", "## 5. 실행별 원자료", "", "`var/eval-arrange/results.json` (저장소에 포함하지 않음)", ""]
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=Path, default=Path("var/eval-runs"))
    ap.add_argument("--data", type=Path, default=Path("var/eval-data"))
    ap.add_argument("--out", type=Path, default=Path("var/eval-arrange"))
    ap.add_argument("--report", type=Path, default=Path("docs/EVAL_REPORT_PHASE3_DATA.md"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for song, kind, src, truth, style, raw in items(a.runs, a.data):
        for ens in ENSEMBLES:
            for mode in MODES:
                try:
                    row, xml = run_one(src, ens, mode, style, truth, raw)
                except Exception as e:  # noqa: BLE001 - recorded, never hidden
                    row, xml = (
                        {
                            "ensemble": ens,
                            "mode": mode,
                            "error": repr(e),
                            "musicxml_measures_ok": False,
                            "midi_ok": False,
                            "unresolved_errors": -1,
                            "range_absolute": None,
                            "time_total_s": 0.0,
                        },
                        "",
                    )
                row.update(song=song, input=kind)
                rows.append(row)
                if mode == "preservation" and ens in ("string_quartet", "pop_band") and xml:
                    (a.out / f"{song.replace('/', '_')}-{kind}-{ens}-{mode}.musicxml").write_text(xml, encoding="utf-8")
        print(f"{song:40s} {kind:8s} done", flush=True)
    (a.out / "results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    errs = [r for r in rows if "error" in r]
    print(f"{len(rows)} runs, {len(errs)} exceptions")
    for r in errs[:10]:
        print("  ", r["song"], r["input"], r["ensemble"], r["mode"], r["error"])
    report(rows, a.report)


if __name__ == "__main__":
    main()
