## 데이터셋

| 데이터셋 | 구분 | 곡 수 | 총 길이(s) | RTF | 입력 분류 | 기록된 오류 |
|---|---|---|---|---|---|---|
| 합성 팝 (FluidSynth) | 합성 | 8 | 779.900 | 0.530 | vocal_with_accomp:5, instrumental_with_accomp:2, small_ensemble:1 | 없음 |
| 합성 바흐 코랄 (FluidSynth) | 합성 | 4 | 159.200 | 1.374 | small_ensemble:4 | 없음 |
| MAESTRO v3 test (30s × 6) | 실제 | 6 | 180.000 | 0.686 | small_ensemble:6 | 없음 |
| TRIOS | 실제 | 4 | 147.600 | 0.903 | small_ensemble:2, vocal_with_accomp:2 | 없음 |
| GuitarSet comp (×6) | 실제 | 6 | 161.600 | 0.383 | small_ensemble:6 | 없음 |
| vocadito solo (×10) | 실제 | 10 | 203.100 | 0.717 | vocal_with_accomp:10 | 없음 |
| vocadito + 합성 반주 (×10) | 반합성 | 10 | 203.100 | 0.622 | vocal_with_accomp:10 | 없음 |

RTF = 파이프라인 처리시간 / 오디오 길이 (4 vCPU, CPU 전용, compare_models=True 포함).


## 음악 이해 (전역 분석)

| 데이터셋 | Tempo Acc1 | Tempo Acc2 | Beat F | Downbeat F | 박자표 | Key 정확 | Key 가중 | Chord root | Chord majmin | Chord 7th | Section 경계F@3s | Section pairwise F |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 합성 팝 (FluidSynth) | 1.000 | 1.000 | 0.980 | 0.969 | 1.000 | 1.000 | 1.000 | 0.981 | 0.981 | 0.908 | 0.479 | 0.683 |
| 합성 바흐 코랄 (FluidSynth) | 0.250 | 0.500 | 0.088 | 0.022 | 0.500 | 1.000 | 1.000 | – | – | – | – | – |
| MAESTRO v3 test (30s × 6) | – | – | – | – | – | – | – | – | – | – | – | – |
| TRIOS | – | – | – | – | – | – | – | – | – | – | – | – |
| GuitarSet comp (×6) | 0.333 | 0.500 | 0.418 | 0.257 | 0.667 | 0.833 | 0.883 | 0.539 | 0.528 | 0.372 | – | – |
| vocadito solo (×10) | – | – | – | – | – | – | – | – | – | – | – | – |
| vocadito + 합성 반주 (×10) | – | – | – | – | – | – | – | – | – | – | – | – |

'–' = 해당 데이터셋에 정답 주석이 없음.


## 음표 추출 — 전체 음표 (다성)

Note F1: onset ±50 ms & pitch ±50 cent, offset 무시 (mir_eval). Offset F1: offset 포함. Octave-folded: 옥타브 오류 허용. Pitch acc: onset이 맞은 음 중 음높이 정확 비율.


**합성 팝 (FluidSynth)**

| 모델 | P | R | Note F1 | Onset F1 | Pitch acc | Offset F1 | Oct-fold F1 | n |
|---|---|---|---|---|---|---|---|---|
| basic_pitch@mix | 0.516 | 0.781 | 0.620 | 0.718 | 0.862 | 0.348 | 0.671 | 8 |
| pipeline (IR, all parts) | 0.484 | 0.800 | 0.602 | 0.712 | 0.845 | 0.414 | 0.648 | 8 |
| basic_pitch@stems(union) | 0.381 | 0.829 | 0.519 | 0.594 | 0.875 | 0.356 | 0.553 | 8 |

**합성 바흐 코랄 (FluidSynth)**

| 모델 | P | R | Note F1 | Onset F1 | Pitch acc | Offset F1 | Oct-fold F1 | n |
|---|---|---|---|---|---|---|---|---|
| basic_pitch@mix | 0.338 | 0.637 | 0.440 | 0.469 | 0.938 | 0.172 | 0.446 | 4 |
| pipeline (IR, all parts) | 0.331 | 0.635 | 0.434 | 0.464 | 0.936 | 0.168 | 0.440 | 4 |
| piano_transcription@mix | 0.958 | 0.059 | 0.110 | 0.113 | 0.977 | 0.069 | 0.113 | 4 |

**MAESTRO v3 test (30s × 6)**

| 모델 | P | R | Note F1 | Onset F1 | Pitch acc | Offset F1 | Oct-fold F1 | n |
|---|---|---|---|---|---|---|---|---|
| piano_transcription@mix | 0.988 | 0.963 | 0.975 | 0.979 | 0.996 | 0.378 | 0.977 | 6 |
| basic_pitch@mix | 0.617 | 0.847 | 0.698 | 0.757 | 0.924 | 0.194 | 0.717 | 6 |
| pipeline (IR, all parts) | 0.604 | 0.840 | 0.687 | 0.752 | 0.915 | 0.199 | 0.706 | 6 |

**TRIOS**

| 모델 | P | R | Note F1 | Onset F1 | Pitch acc | Offset F1 | Oct-fold F1 | n |
|---|---|---|---|---|---|---|---|---|
| piano_transcription@mix | 0.791 | 0.781 | 0.783 | 0.844 | 0.927 | 0.426 | 0.805 | 4 |
| basic_pitch@mix | 0.597 | 0.685 | 0.634 | 0.736 | 0.862 | 0.227 | 0.671 | 4 |
| pipeline (IR, all parts) | 0.540 | 0.703 | 0.607 | 0.719 | 0.845 | 0.231 | 0.653 | 4 |

**GuitarSet comp (×6)**

| 모델 | P | R | Note F1 | Onset F1 | Pitch acc | Offset F1 | Oct-fold F1 | n |
|---|---|---|---|---|---|---|---|---|
| basic_pitch@mix | 0.687 | 0.870 | 0.765 | 0.810 | 0.944 | 0.485 | 0.775 | 6 |
| pipeline (IR, all parts) | 0.678 | 0.876 | 0.760 | 0.805 | 0.945 | 0.474 | 0.770 | 6 |
| piano_transcription@mix | 0.809 | 0.616 | 0.692 | 0.743 | 0.928 | 0.375 | 0.703 | 6 |

## 음표 추출 — 멜로디

Note F1: onset ±50 ms & pitch ±50 cent, offset 무시 (mir_eval). Offset F1: offset 포함. Octave-folded: 옥타브 오류 허용. Pitch acc: onset이 맞은 음 중 음높이 정확 비율.


**합성 팝 (FluidSynth)**

| 모델 | P | R | Note F1 | Onset F1 | Pitch acc | Offset F1 | Oct-fold F1 | n |
|---|---|---|---|---|---|---|---|---|
| basic_pitch@other (skyline) | 0.131 | 0.304 | 0.180 | 0.437 | 0.379 | 0.096 | 0.214 | 8 |
| pipeline (melody layer) | 0.131 | 0.211 | 0.150 | 0.249 | 0.633 | 0.075 | 0.168 | 8 |
| basic_pitch@vocals (skyline) | 0.075 | 0.188 | 0.106 | 0.179 | 0.615 | 0.013 | 0.133 | 8 |
| crepe@vocals | 0.059 | 0.051 | 0.052 | 0.094 | 0.611 | 0.004 | 0.063 | 8 |
| pyin@vocals | 0.065 | 0.028 | 0.038 | 0.055 | 0.585 | 0.002 | 0.040 | 8 |
| crepe@other | 0.026 | 0.040 | 0.031 | 0.299 | 0.123 | 0.009 | 0.113 | 8 |
| pyin@other | 0.011 | 0.008 | 0.009 | 0.043 | 0.135 | 0.001 | 0.031 | 8 |

**vocadito solo (×10)**

| 모델 | P | R | Note F1 | Onset F1 | Pitch acc | Offset F1 | Oct-fold F1 | n |
|---|---|---|---|---|---|---|---|---|
| crepe-full@vocals | 0.499 | 0.582 | 0.535 | 0.722 | 0.733 | 0.400 | 0.535 | 10 |
| crepe-full@mix | 0.494 | 0.577 | 0.530 | 0.731 | 0.720 | 0.391 | 0.530 | 10 |
| pipeline (melody layer) | 0.488 | 0.565 | 0.521 | 0.713 | 0.725 | 0.384 | 0.521 | 10 |
| crepe@vocals | 0.483 | 0.553 | 0.513 | 0.708 | 0.722 | 0.382 | 0.513 | 10 |
| crepe@mix | 0.479 | 0.559 | 0.513 | 0.706 | 0.723 | 0.375 | 0.513 | 10 |
| basic_pitch@mix (skyline) | 0.378 | 0.556 | 0.446 | 0.605 | 0.738 | 0.242 | 0.483 | 10 |
| basic_pitch@vocals (skyline) | 0.369 | 0.551 | 0.439 | 0.603 | 0.728 | 0.227 | 0.477 | 10 |
| pyin@vocals | 0.376 | 0.300 | 0.328 | 0.392 | 0.827 | 0.281 | 0.328 | 10 |
| pyin@mix | 0.377 | 0.297 | 0.326 | 0.390 | 0.830 | 0.277 | 0.326 | 10 |

**vocadito + 합성 반주 (×10)**

| 모델 | P | R | Note F1 | Onset F1 | Pitch acc | Offset F1 | Oct-fold F1 | n |
|---|---|---|---|---|---|---|---|---|
| pipeline (melody layer) | 0.477 | 0.541 | 0.504 | 0.696 | 0.720 | 0.371 | 0.506 | 10 |
| crepe@vocals | 0.473 | 0.540 | 0.501 | 0.693 | 0.720 | 0.375 | 0.503 | 10 |
| crepe-full@vocals | 0.464 | 0.550 | 0.500 | 0.681 | 0.727 | 0.353 | 0.500 | 10 |
| basic_pitch@vocals (skyline) | 0.373 | 0.549 | 0.442 | 0.613 | 0.719 | 0.229 | 0.477 | 10 |
| pyin@vocals | 0.382 | 0.313 | 0.338 | 0.413 | 0.818 | 0.278 | 0.338 | 10 |
| crepe-full@mix | 0.220 | 0.239 | 0.225 | 0.389 | 0.571 | 0.122 | 0.234 | 10 |
| crepe@mix | 0.203 | 0.220 | 0.208 | 0.375 | 0.537 | 0.105 | 0.216 | 10 |
| basic_pitch@mix (skyline) | 0.129 | 0.243 | 0.166 | 0.442 | 0.369 | 0.062 | 0.204 | 10 |
| pyin@mix | 0.044 | 0.012 | 0.018 | 0.034 | 0.375 | 0.009 | 0.019 | 10 |

## 음표 추출 — 베이스

Note F1: onset ±50 ms & pitch ±50 cent, offset 무시 (mir_eval). Offset F1: offset 포함. Octave-folded: 옥타브 오류 허용. Pitch acc: onset이 맞은 음 중 음높이 정확 비율.


**합성 팝 (FluidSynth)**

| 모델 | P | R | Note F1 | Onset F1 | Pitch acc | Offset F1 | Oct-fold F1 | n |
|---|---|---|---|---|---|---|---|---|
| basic_pitch@mix (lowest) | 0.420 | 0.813 | 0.553 | 0.652 | 0.849 | 0.342 | 0.593 | 8 |
| pipeline (bass layer) | 0.419 | 0.812 | 0.552 | 0.652 | 0.847 | 0.340 | 0.592 | 8 |
| basic_pitch@bass (lowest) | 0.447 | 0.652 | 0.525 | 0.563 | 0.906 | 0.218 | 0.539 | 8 |
| crepe@bass | 0.450 | 0.240 | 0.270 | 0.283 | 0.912 | 0.150 | 0.271 | 8 |
| pyin@bass | 0.069 | 0.009 | 0.015 | 0.015 | 0.500 | 0.004 | 0.015 | 8 |

**합성 바흐 코랄 (FluidSynth)**

| 모델 | P | R | Note F1 | Onset F1 | Pitch acc | Offset F1 | Oct-fold F1 | n |
|---|---|---|---|---|---|---|---|---|
| pipeline (bass layer) | 0.348 | 0.380 | 0.363 | 0.398 | 0.906 | 0.121 | 0.363 | 4 |
| basic_pitch@mix (lowest) | 0.295 | 0.380 | 0.332 | 0.353 | 0.940 | 0.128 | 0.332 | 4 |
| basic_pitch@bass (lowest) | 0.024 | 0.065 | 0.035 | 0.144 | 0.223 | 0.004 | 0.040 | 4 |
| crepe@bass | 0.000 | 0.000 | 0.000 | 0.012 | 0.000 | 0.000 | 0.000 | 4 |
| pyin@bass | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | 4 |

## 모델별 처리 속도 (RTF, 낮을수록 빠름)

| 모델 | 합성 팝 (FluidSynth) | 합성 바흐 코랄 (FluidSynth) | MAESTRO v3 test (30s × 6) | TRIOS | GuitarSet comp (×6) | vocadito solo (×10) | vocadito + 합성 반주 (×10) |
|---|---|---|---|---|---|---|---|
| basic_pitch@bass | 0.011 | 0.011 | – | – | – | – | – |
| basic_pitch@mix | 0.012 | 0.010 | 0.009 | 0.013 | 0.012 | 0.009 | 0.011 |
| basic_pitch@other | 0.011 | – | – | – | – | – | – |
| basic_pitch@vocals | 0.011 | – | – | – | – | 0.009 | 0.011 |
| crepe@bass | 0.075 | 0.096 | – | – | – | – | – |
| crepe@mix | – | – | – | – | – | 0.072 | 0.073 |
| crepe@mix-full | – | – | – | – | – | 1.108 | 1.164 |
| crepe@other | 0.077 | – | – | – | – | – | – |
| crepe@vocals | 0.078 | – | – | – | – | 0.082 | 0.071 |
| crepe@vocals-full | – | – | – | – | – | 1.131 | 1.126 |
| piano_transcription@mix | – | 0.382 | 0.300 | 0.417 | 0.927 | – | – |
| pyin@bass | 0.042 | 0.044 | – | – | – | – | – |
| pyin@mix | – | – | – | – | – | 0.038 | 0.035 |
| pyin@other | 0.042 | – | – | – | – | – | – |
| pyin@vocals | 0.042 | – | – | – | – | 0.039 | 0.037 |
| separation | 0.340 | 0.575 | 0.346 | 0.511 | 0.337 | 0.590 | 0.368 |

전체: 48곡, 오디오 1834.4 s, 파이프라인 1222.8 s, RTF 0.667.
