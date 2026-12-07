from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    gateway_url: str = os.getenv("GATEWAY_URL", "http://localhost:8630").rstrip("/")
    gateway_preset: str = os.getenv("GATEWAY_PRESET", "nvfp4-fast")
    tts_url: str = os.getenv("TTS_URL", "http://localhost:10101").rstrip("/")
    tts_speaker_id: int = int(os.getenv("TTS_SPEAKER_ID", "888753760"))
    llm_url: str = os.getenv("LLM_URL", "http://localhost:8000/v1").rstrip("/")
    llm_model: str = os.getenv("LLM_MODEL", "").strip()
    llm_api_key: str = os.getenv("LLM_API_KEY", "").strip()
    data_dir: Path = Path(os.getenv("NARRATION_DATA", "./data")).resolve()
    target_chunk_seconds: float = float(os.getenv("TARGET_CHUNK_SECONDS", "5.0"))
    startup_buffer_chunks: int = int(os.getenv("STARTUP_BUFFER_CHUNKS", "1"))
    poll_interval: float = float(os.getenv("JOB_POLL_INTERVAL", "0.1"))
    cors_origins: str = os.getenv("CORS_ORIGINS", "*").strip()
    # --- 動画エンジン(docs/h3-engine-plan.md) -------------------------------
    # 既定 "ltx25" は従来挙動と完全に同一。"h3" を選ぶとセッション作成時の既定エンジンが
    # MiniMax-H3 ref2va になる(セッションごとに video_engine で上書き可能)。
    video_engine: str = os.getenv("VIDEO_ENGINE", "ltx25").strip().lower()
    h3_gateway_preset: str = os.getenv("H3_GATEWAY_PRESET", "dual-realtime-ref2va").strip()
    h3_gpus: str = os.getenv("H3_GPUS", "0,1").strip()
    # H3 の既定解像度プロファイル(app/gateway.py の H3_PROFILES のキー)。
    # 32GB級は縦352x608、96GB級は縦384x704 等を選ぶ(プラン §3b)。
    h3_profile: str = os.getenv("H3_PROFILE", "h3-portrait-352x640").strip()
    # H3 待機クリップの生成方式の既定("fl2va" / "silent_ref2va")。ref2va-only 系
    # プリセット(単騎 24/32GB)では silent_ref2va を注入する(launcher が設定)。
    # セッションごとに h3_idle_mode で上書き可能。
    h3_idle_mode: str = os.getenv("H3_IDLE_MODE", "fl2va").strip()
    # 先頭チャンク(3.04s=73f)と後続チャンク(5.875s=141f の格子に収まる 5.8s)の目標発話長。
    # 待機(FLF)の端点に「閉口アンカー(無音 ref2va の生成フレーム)」を使うか。
    # 既定 0 = 元画像の原寸切り出しを使う(ユーザー判定 2026-10-07: 生成フレームは
    # 画質がやや荒く、元から閉口のキャラでは利点がない)。唇が開いた画像のキャラで
    # 待機の口開きが目立つ場合のみ 1 にする(閉口アンカー自体は常に生成される —
    # ref2va プリワークを兼ねるため)。
    h3_closed_idle_anchor: bool = os.getenv("H3_CLOSED_IDLE_ANCHOR", "0").strip() == "1"
    # 2026-10-08: 3.0(73f)-> 2.33(56f、17n+5 グリッドの1段下)。初動 -0.7s 前後。
    # 2.34 以上にすると ceil が 57f -> 73f へ切り上がる点に注意(2.33 が 56f の上限)。
    h3_first_chunk_seconds: float = float(os.getenv("H3_FIRST_CHUNK_SECONDS", "2.33"))
    # 初回チャンクを1ランク下の解像度で生成(LTX の startup プロファイル相当)。
    h3_startup_lowres: bool = os.getenv("H3_STARTUP_LOWRES", "1") == "1"
    # 2026-12-06: ref2va プロンプト末尾の「She says: <d>発話テキスト</d>」を付けるか。口の動きは
    # vocal_lock の音声潜在から決まり、文の有無で変わらないことを同 seed A/B で確認済み
    # (development-notes 15.13)。0 にするとターン内でプロンプトが同一になり、backend 側の
    # prompt_embeds キャッシュ(H3_PROMPT_EMBEDS_CACHE)で 2 本目以降の TE 約 1 秒が消える。
    h3_prompt_spoken_text: bool = os.getenv("H3_PROMPT_SPOKEN_TEXT", "1") == "1"
    # 2026-12-06: ref2va 参照の人物をこの比率に縮めて周囲を余白で埋める(1.0 で無効)。4 step 用 turbo LoRA の
    # 顔へ寄る傾向を打ち消す(development-notes 15.20)。8 step 用 LoRA の運用では 1.0 のままでよい。
    h3_reference_margin: float = float(os.getenv("H3_REFERENCE_MARGIN", "1.0"))
    # 2026-12-07: ターン最初の発話チャンクの先頭コマを待機ループの端点画像に固定する(待機→発話の継ぎ目対策、
    # development-notes 15.28)。gateway / backend 側の first_frame 対応が要るので既定は OFF。
    h3_first_frame_pin: bool = os.getenv("H3_FIRST_FRAME_PIN", "0") == "1"
    # 同じくターン最後の発話チャンクの末尾コマを待機ループの端点画像に固定する(発話→待機の継ぎ目対策、
    # development-notes 15.30)。チャンクの turn_final は通常生成前に確定する(間に合わなければ固定なし)。
    h3_last_frame_pin: bool = os.getenv("H3_LAST_FRAME_PIN", "0") == "1"
    # 同じく無音 ref2va 待機(h3_idle_mode=silent_ref2va)を先頭・末尾固定でループ化する(15.31)。待機と発話の質感を揃え、
    # base transformer を不要にする。ターンの先頭・末尾固定もこの待機の端点画像に合わせる。
    h3_idle_pin: bool = os.getenv("H3_IDLE_PIN", "0") == "1"
    # 全発話チャンクの先頭・末尾を待機の端点画像に固定し、チャンク間の表情・姿勢の飛びを消す(15.35)。文ごとに中立へ戻る。
    h3_pin_all_chunks: bool = os.getenv("H3_PIN_ALL_CHUNKS", "0") == "1"
    # 発話クリップの最大長(秒)。32GB 機では Sol の固定長(52 潜在 = 7.29s)を超えると fp32 本体を一時的に GPU へ戻す
    # 経路(+6.5GB)に入り OOM になりうるので 7.29 に抑える(15.38)。超えた分の音声は従来の needs_mux 経路で載せる。
    h3_max_clip_seconds: float = float(os.getenv("H3_MAX_CLIP_SECONDS", "15.0"))
    # backend へ渡す追加の環境変数("K=V,K=V"。例 "H3_VRAM_LIMIT_GB=30" で 5090 相当の上限を模擬、15.38)。
    h3_backend_overrides: str = os.getenv("H3_BACKEND_OVERRIDES", "").strip()
    # 固定付き ref2va 待機に掛ける時間方向のノイズ除去(ffmpeg の -vf。例 "hqdn3d=0:0:8:8"、空で無効)。15.32。
    h3_idle_denoise: str = os.getenv("H3_IDLE_DENOISE", "").strip()
    # 発話チャンクに掛ける弱い時間方向のノイズ除去(例 "hqdn3d=0:0:4:4"、空で無効)。待機の NR との質感差を詰める。15.33。
    h3_speech_denoise: str = os.getenv("H3_SPEECH_DENOISE", "").strip()
    h3_target_chunk_seconds: float = float(os.getenv("H3_TARGET_CHUNK_SECONDS", "5.8"))


settings = Settings()
