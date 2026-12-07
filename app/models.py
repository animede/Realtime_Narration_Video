from __future__ import annotations

from enum import StrEnum
from time import time
from uuid import uuid4

from pydantic import BaseModel, Field


class SessionStatus(StrEnum):
    QUEUED = "queued"
    PREPARING = "preparing"
    CHATTING = "chatting"
    SYNTHESIZING = "synthesizing"
    GENERATING = "generating"
    PLAYABLE = "playable"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Chunk(BaseModel):
    index: int
    text: str
    turn_final: bool = False
    # 末尾コマを待機の端点画像に固定したチャンク(H3_LAST_FRAME_PIN / H3_PIN_ALL_CHUNKS)。画面側は発話の切れ目で
    # 止めずに動画の最後(固定した端点のコマ)まで流す(2026-12-07)。
    pinned_end: bool = False
    status: str = "queued"
    duration: float | None = None
    speech_duration: float | None = None
    timeline_start: float | None = None
    audio_url: str | None = None
    video_url: str | None = None
    generation_seconds: float | None = None
    generated_profile: str | None = None
    generated_steps: int | None = None
    generated_seed: int | None = None
    generated_frames: int | None = None
    audio_modality_scale: float | None = None
    modality_scale: float | None = None
    tts_started_at: float | None = None
    audio_ready_at: float | None = None
    video_started_at: float | None = None
    video_ready_at: float | None = None
    error: str | None = None


class ChatMessage(BaseModel):
    role: str
    content: str


class NarrationSession(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    status: SessionStatus = SessionStatus.QUEUED
    text: str
    concept: str = ""
    video_instruction: str = ""
    action_level: str = "low"
    voice_id: int
    video_profile: str = "20fps-4x3-balanced"
    # 動画エンジン("ltx25" 既定 / "h3")。既存セッション・プリセットのJSONには
    # 無いので、読み込み時は従来どおり ltx25 になる。
    video_engine: str = "ltx25"
    character_mode: str = "standard"
    lip_sync_mode: str = "natural"
    idle_motion_profile: str = "wide"
    idle_liveliness: str = "lively"
    # H3 発話参照のソフト化(none/weak/medium)。ref2va は参照写真の質感(肌の光沢・
    # 照明)を忠実に再現するため、テカリは参照側のエッジ保存ソフト化で抑える
    # (2026-10-08 A/B: lapvar 91 -> 78(weak)-> 61(medium)。プロンプトでは動かない)。
    h3_anchor_soften: str = "none"
    # 2026-12-06: ref2va 参照の構図補正(キャラクターごとに保存)。zoom > 1 で参照を顔寄りに切り出し、
    # < 1 で余白を足す(1.0 = 補正なし)。zoom_y は切り出し窓の上下位置(0 = 上端、1 = 下端)。
    # 待機(ループ合成)は登録画像の構図そのもの、発話は H3 が構図を作り直すので、ずれる分をここで寄せる。
    # 「H3ゆずき」の実測: 補正なしで発話の顔の高さ比 0.34(待機 0.43)→ zoom 1.3 / zoom_y 0.45 で 0.43、
    # 顔の上下位置も待機と一致(development-notes 15.21)。
    h3_reference_zoom: float = 1.0
    h3_reference_zoom_y: float = 0.45
    # H3 待機クリップの生成方式。"fl2va"(既定、first=last アンカーの完全ループ)/
    # "silent_ref2va"(無音 ref2va。base transformer 不要 = ref2va-only プリセット
    # (24GB 単騎等)向け。完全ループしないのでプール切替はハードカット)。
    h3_idle_mode: str = "fl2va"
    idle_pool_size: int = 5
    turn_anchor_mode: str = "speaking"
    turn_end_mode: str = "free"
    camera_lock_enabled: bool = False
    video_seed: int = 1004
    video_steps: int = 4
    modality_scale_enabled: bool = False
    ui_language: str = "ja"
    conversation_language: str = "auto"
    target_chunk_seconds: float = 5.0
    startup_buffer_chunks: int = 1
    chunks: list[Chunk] = Field(default_factory=list)
    messages: list[ChatMessage] = Field(default_factory=list)
    assistant_text: str = ""
    character_prepared: bool = False
    idle_video_url: str | None = None
    idle_video_ready_at: float | None = None
    idle_videos: list[str] = Field(default_factory=list)
    idle_pool_next: int = 0
    character_preparation_seconds: float | None = None
    # H3 のみ: 連続チャンク完了間隔の実測(秒、EMA)とプリワーム所要時間。
    engine_cadence_seconds: float | None = None
    engine_prewarm_seconds: float | None = None
    llm_started_at: float | None = None
    llm_first_delta_at: float | None = None
    llm_completed_at: float | None = None
    updated_at: float = Field(default_factory=time)
    created_at: float = Field(default_factory=time)
    error: str | None = None
    cancelled: bool = False
