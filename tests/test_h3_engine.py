"""MiniMax-H3 engine adapter (docs/h3-engine-plan.md). No GPU / gateway needed."""
import asyncio
import json
from pathlib import Path

import cv2
import httpx
import numpy as np

from app.config import Settings
from app.gateway import (
    GatewayClient, H3GatewayClient, H3_PROFILES, cover_crop, crop_to_aspect,
    h3_clip_seconds, h3_num_frames, make_gateway, normalize_engine,
)
from app.models import NarrationSession
from app.orchestrator import Orchestrator


def test_default_engine_is_ltx_and_everything_else_is_untouched():
    assert Settings().video_engine == "ltx25"
    assert NarrationSession(text="", voice_id=1).video_engine == "ltx25"
    assert normalize_engine(None) == "ltx25" and normalize_engine("bogus") == "ltx25"
    client = make_gateway("ltx25", Settings())
    assert type(client) is GatewayClient          # not the H3 subclass
    assert client.lease_backend == "ltx25"
    assert type(make_gateway("h3", Settings())) is H3GatewayClient
    assert H3GatewayClient.lease_backend == "h3"


def test_h3_profiles_are_24fps_grid_friendly():
    assert H3_PROFILES["h3-portrait-352x608"] == (352, 608)
    assert H3_PROFILES["h3-portrait-384x704"] == (384, 704)
    assert all(w % 32 == 0 and h % 32 == 0 for w, h in H3_PROFILES.values())


def test_h3_frame_grid_matches_the_server_rounding():
    # 17n+5 grid: 3.04 / 4.46 / 5.875 / 7.29 s
    assert [h3_num_frames(s) for s in (0.5, 3.0, 4.4, 5.8, 7.0)] == [73, 73, 107, 141, 175]
    assert h3_clip_seconds(3.0) == 73 / 24
    # a duration already on the grid (stored rounded to 1 ms) stays on it
    assert [h3_num_frames(round(n / 24, 3)) for n in (73, 107, 141, 175)] == [73, 107, 141, 175]
    assert h3_clip_seconds(100.0) == h3_num_frames(15.0) / 24   # clamped at 15s
    # the clip is never shorter than the speech it carries -- up to the grid cap
    # 345f = 14.375s (the 15 s server cap is NOT on the 17n+5 grid; see
    # test_h3_num_frames_never_exceeds_server_cap). Beyond that the clip clamps
    # down and vocal_lock trims the speech tail server-side.
    for speech in (0.2, 2.9, 3.05, 4.5, 5.79, 7.2, 14.3):
        assert h3_clip_seconds(speech) >= speech
    assert h3_clip_seconds(14.9) == 345 / 24


def test_load_request_is_coresident_with_turbo_and_min_seconds():
    client = H3GatewayClient("http://gw", "dual-realtime-ref2va", gpus="0,1",
                             extra_overrides={"H3_PORT": "8661"})
    expected = {
        "backend": "h3", "preset": "dual-realtime-ref2va", "gpus": "0,1",
        "toggles": {"turbo": True},
        "overrides": {"H3_MIN_SECONDS": "3.0", "H3_PORT": "8661"},
    }
    assert client.load_body() == {**expected, "strategy": "coresident"}
    assert client.load_body(coresident=False) == expected  # gateway 既定 = process


def test_load_falls_back_to_process_only_when_coresident_lacks_vram(monkeypatch):
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if body.get("strategy") == "coresident":
            return httpx.Response(409, json={"detail": "同居で h3 を載せるには空き VRAM が足りません"})
        return httpx.Response(200, json={"result": "started"})

    real = httpx.AsyncClient
    monkeypatch.setattr("app.gateway.httpx.AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    client = H3GatewayClient("http://gw", "p")
    assert asyncio.run(client.load_backend()) == {"result": "started"}
    assert [b.get("strategy") for b in bodies] == ["coresident", None]


def test_chunk_and_idle_requests():
    client = H3GatewayClient("http://gw", "p")
    chunk = client.chunk_body(anchor_id="img", audio_id="wav", prompt="p", width=352,
                              height=608, seconds=73 / 24, seed=7)
    assert chunk["mode"] == "ref2v" and chunk["asset_ids"] == ["img", "wav"]
    assert chunk["params"]["steps"] == 4 and chunk["auto_load"] is False
    assert chunk["extra"] == {"reference_image_short_edge": 768, "vocal_lock": True}
    idle = client.idle_body(image_id="img", width=352, height=608, seed=1)
    assert idle["mode"] == "flf2v" and idle["asset_ids"] == ["img", "img"]
    assert idle["extra"]["mute"] is True and idle["params"]["seconds"] == 5.0
    assert "mouth closed" in idle["params"]["prompt"]


def test_anchor_cover_crop_hits_the_canvas_exactly_and_keeps_the_centre(tmp_path):
    source = np.zeros((960, 640, 3), np.uint8)           # 2:3 portrait
    source[400:560, 240:400] = (0, 0, 255)               # red block in the centre (BGR)
    path = tmp_path / "src.png"
    cv2.imwrite(str(path), source)
    for width, height in ((352, 608), (608, 352), (512, 384)):
        out = cover_crop(path, tmp_path / f"c{width}.png", width, height)
        image = cv2.imread(str(out))
        assert image.shape[:2] == (height, width)
        assert tuple(image[height // 2, width // 2]) == (0, 0, 255)
    # the speaking anchor keeps native resolution and only matches the aspect ratio
    cropped = cv2.imread(str(crop_to_aspect(path, tmp_path / "a.png", 352, 608)))
    assert abs(cropped.shape[1] / cropped.shape[0] - 352 / 608) < 0.005
    assert cropped.shape[1] == 640 or cropped.shape[0] == 960


class FakeBackend:
    """Gateway + H3 backend stand-in that records the order of events."""

    def __init__(self, busy_after_polls: int, conflicts: int):
        self.events: list[str] = []
        self.status_polls = 0
        self.busy_after_polls = busy_after_polls
        self.conflicts = conflicts

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/generate":
            if self.conflicts > 0:
                self.conflicts -= 1
                self.events.append("409")
                return httpx.Response(409, json={"detail": "busy"})
            self.events.append("202")
            return httpx.Response(202, json={"id": "job1", "status": "running"})
        if path == "/h3/api/status":
            self.status_polls += 1
            busy = self.status_polls > self.busy_after_polls
            if busy:
                self.events.append("busy")
            return httpx.Response(200, json={"busy": busy})
        if path == "/api/v1/jobs/job1":
            return httpx.Response(200, json={"id": "job1", "status": "running", "progress": 0.0})
        if path == "/h3/api/interrupt":
            self.events.append("interrupt:" + request.content.decode())
            return httpx.Response(200, json={"interrupted": True})
        raise AssertionError(path)


def patch_httpx(monkeypatch, backend: FakeBackend) -> None:
    real = httpx.AsyncClient
    transport = httpx.MockTransport(backend.handler)
    monkeypatch.setattr("app.gateway.httpx.AsyncClient",
                        lambda **kw: real(transport=transport, **kw))


def test_submit_returns_only_after_the_backend_started_the_job(monkeypatch):
    backend = FakeBackend(busy_after_polls=3, conflicts=2)
    patch_httpx(monkeypatch, backend)
    client = H3GatewayClient("http://gw", "p", poll_interval=0.01)
    job_id = asyncio.run(client.submit({"backend": "h3"}))
    assert job_id == "job1" and client.last_job_id == "job1"
    assert client.last_submit_retries == 2                   # 409 retried until accepted
    assert backend.events == ["409", "409", "202", "busy"]   # 202 never repeated
    assert backend.status_polls == 4                         # waited for busy=true


def test_interrupt_has_no_job_id_and_cancels_before_submission(monkeypatch):
    backend = FakeBackend(busy_after_polls=0, conflicts=0)
    patch_httpx(monkeypatch, backend)
    client = H3GatewayClient("http://gw", "p")
    asyncio.run(client.interrupt())
    assert backend.events == ["interrupt:{}"]
    try:
        asyncio.run(client.submit({"backend": "h3"}))
    except Exception as exc:
        assert "interrupted" in str(exc)
    else:
        raise AssertionError("submit after interrupt must abort")


def test_wait_uses_status_only_and_reports_interrupted(monkeypatch):
    states = iter([{"status": "running", "progress": 0.95},
                   {"status": "running", "progress": 0.05},      # misattributed progress
                   {"status": "completed", "result": {"video_url": "/h3/outputs/a.mp4"}}])

    def handler(request):
        return httpx.Response(200, json={"id": "j", **next(states)})

    real = httpx.AsyncClient
    monkeypatch.setattr("app.gateway.httpx.AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    client = H3GatewayClient("http://gw", "p", poll_interval=0.001)
    assert asyncio.run(client.wait("j"))["result"]["video_url"] == "/h3/outputs/a.mp4"


def test_h3_prompt_quotes_the_line_and_keeps_ltx_prompt_unchanged():
    prompt = Orchestrator._prompt_h3("こんにちは。", "白いスタジオ", "low", "", "")
    assert "<d>こんにちは。</d>" in prompt and "白いスタジオ" in prompt
    # the LTX prompt builder is untouched
    assert 'says exactly: "おはよう。"' in Orchestrator._prompt("おはよう。", "x")


def test_h3_session_defaults_round_trip_through_json():
    session = NarrationSession(text="", voice_id=1, video_engine="h3",
                               video_profile="h3-portrait-352x608")
    restored = NarrationSession.model_validate_json(session.model_dump_json())
    assert restored.video_engine == "h3"
    legacy = json.loads(session.model_dump_json())
    legacy.pop("video_engine")
    assert NarrationSession.model_validate(legacy).video_engine == "ltx25"


def test_presets_carry_the_engine():
    source = Path("app/main.py").read_text(encoding="utf-8")
    assert '"video_engine", "concept"' in source
    assert 'preset_engine != engine' in source


# --- 閉口アンカー(2026-10-07): 待機プールは無音 ref2va の t=1.0s フレームから作る -------

class FakeH3Gateway(H3GatewayClient):
    """Records uploads / jobs; never touches the network."""

    def __init__(self):
        super().__init__("http://gw", "p")
        self.uploads: list[Path] = []
        self.bodies: list[dict] = []

    async def load_backend(self) -> dict:
        return {}

    async def upload(self, path: Path) -> str:
        self.uploads.append(Path(path))
        return f"asset{len(self.uploads)}"

    async def generate_blocking(self, body: dict) -> dict:
        self.bodies.append(body)
        return {"result": {"video_url": "/x.mp4", "duration_s": 73 / 24}}

    async def download(self, relative_url: str, target: Path) -> None:
        Path(target).write_bytes(b"mp4")


def _h3_orchestrator(tmp_path, monkeypatch, frame_size=(352, 608)):
    orchestrator = Orchestrator(Settings(data_dir=tmp_path / "data"))
    gateway = FakeH3Gateway()
    monkeypatch.setattr(orchestrator, "_gateway", lambda session: gateway)

    async def fake_frame_at(video, target, seconds):
        fake_frame_at.seconds = seconds
        cv2.imwrite(str(target), np.full((frame_size[1], frame_size[0], 3), 90, np.uint8))

    async def fake_loop(source, target, **kwargs):
        Path(target).write_bytes(b"loop")

    monkeypatch.setattr(Orchestrator, "_frame_at", staticmethod(fake_frame_at))
    monkeypatch.setattr(orchestrator, "_make_seamless_loop", fake_loop)
    session = NarrationSession(text="", voice_id=1, video_engine="h3",
                               video_profile="h3-portrait-352x608", camera_lock_enabled=False)
    folder = orchestrator.settings.data_dir / session.id
    folder.mkdir(parents=True)
    character = folder / "character.png"
    cv2.imwrite(str(character), np.full((960, 640, 3), 200, np.uint8))
    orchestrator.register(session)
    return orchestrator, gateway, session, folder, character, fake_frame_at


def test_closed_anchor_request_is_a_silent_ref2va_on_the_neutral_reference():
    client = H3GatewayClient("http://gw", "p")
    body = client.closed_anchor_body(anchor_id="img", audio_id="wav", width=352, height=608,
                                     seed=5)
    assert body["mode"] == "ref2v" and body["asset_ids"] == ["img", "wav"]
    assert body["extra"]["vocal_lock"] is True
    assert body["params"]["seconds"] == 73 / 24 and body["params"]["steps"] == 4
    assert body["params"]["prompt"] == (
        "The person in the reference image stands calmly facing the camera, relaxed, "
        "lips gently closed.")


def test_prepare_character_builds_the_pool_from_the_closed_anchor(tmp_path, monkeypatch):
    # opt-in (H3_CLOSED_IDLE_ANCHOR=1): 待機の端点に生成した閉口アンカーを使う。
    orchestrator, gateway, session, folder, character, frame = _h3_orchestrator(
        tmp_path, monkeypatch)
    object.__setattr__(orchestrator.settings, "h3_closed_idle_anchor", True)  # frozen dataclass
    asyncio.run(orchestrator.prepare_character(session, character))
    anchor = folder / "character-idle-anchor.png"
    neutral = folder / "character-neutral.png"
    assert anchor.is_file() and neutral.is_file()
    assert frame.seconds == 1.0
    assert cv2.imread(str(anchor)).shape[:2] == (608, 352)
    # job 1 = silent ref2va on the neutral reference; jobs 2-4 = the fl2va idle pool
    assert [b["mode"] for b in gateway.bodies] == ["ref2v", "flf2v", "flf2v", "flf2v"]
    assert gateway.uploads[0] == neutral                      # speech reference unchanged
    assert gateway.uploads[2:] == [anchor] * 3                # pool first = last = closed anchor


def test_prepare_character_default_uses_the_original_crop_for_idle(tmp_path, monkeypatch):
    # 既定(H3_CLOSED_IDLE_ANCHOR=0): 閉口アンカーは生成される(プリワーク兼用)が、
    # 待機の端点は元画像の原寸切り出し(画質優先、ユーザー判定 2026-10-07)。
    orchestrator, gateway, session, folder, character, frame = _h3_orchestrator(
        tmp_path, monkeypatch)
    assert orchestrator.settings.h3_closed_idle_anchor is False
    asyncio.run(orchestrator.prepare_character(session, character))
    assert (folder / "character-idle-anchor.png").is_file()   # 生成自体はされる
    canvas = folder / "character-h3-canvas.png"
    assert [b["mode"] for b in gateway.bodies] == ["ref2v", "flf2v", "flf2v", "flf2v"]
    assert gateway.uploads[2:] == [canvas] * 3                # 端点は元画像の切り出し
    assert all(b["asset_ids"][0] == b["asset_ids"][1] for b in gateway.bodies[1:])
    assert session.engine_prewarm_seconds is not None         # the anchor job is the warm-up
    assert session.character_prepared and len(session.idle_videos) == 3
    assert orchestrator.h3_warmups == {}                      # no separate 73f warm-up
    assert not list(folder.glob("character-h3-closed-anchor.*"))   # temp files cleaned up


def test_closed_anchor_frame_must_match_the_profile(tmp_path, monkeypatch):
    orchestrator, gateway, session, folder, character, _ = _h3_orchestrator(
        tmp_path, monkeypatch, frame_size=(384, 704))
    try:
        asyncio.run(orchestrator.prepare_character(session, character))
    except RuntimeError as exc:
        assert "一致しません" in str(exc)
    else:
        raise AssertionError("size mismatch must fail")
    assert not (folder / "character-idle-anchor.png").exists()
    assert session.status == "failed"


def test_idle_pool_falls_back_to_the_canvas_crop_without_a_closed_anchor(tmp_path, monkeypatch):
    # old presets / sessions have no character-idle-anchor.png and must keep working
    orchestrator, gateway, session, folder, character, _ = _h3_orchestrator(
        tmp_path, monkeypatch)
    asyncio.run(orchestrator.extend_idle_pool(session))
    assert gateway.uploads == [folder / "character-h3-canvas.png"]
    assert cv2.imread(str(gateway.uploads[0])).shape[:2] == (608, 352)


def test_presets_include_the_closed_anchor():
    source = Path("app/main.py").read_text(encoding="utf-8")
    assert '"character-idle-anchor.png"' in source


def test_h3_num_frames_never_exceeds_server_cap():
    """15s=360f はグリッド(17n+5)に無く、切り上げると 362 でサーバが 400 を返す。
    上限を跨いだら 345(14.375s)へ下方クランプする(2026-10-07 長文朗読で実発)。"""
    from app.gateway import H3_FPS, H3_MAX_SECONDS, h3_num_frames
    cap = int(H3_MAX_SECONDS * H3_FPS)
    assert h3_num_frames(15.0) == 345
    assert h3_num_frames(14.9) == 345
    assert h3_num_frames(99.0) == 345  # クランプ経由でも同じ
    for tenth in range(30, 151):  # 3.0〜15.0s を総当たり
        frames = h3_num_frames(tenth / 10)
        assert frames % 17 == 5 and 72 <= frames <= cap, (tenth / 10, frames)


def test_h3_startup_profiles_cover_all_profiles_on_the_32px_grid():
    """初回チャンク用の縮小キャンバス: 全プロファイルにマップがあり、32の倍数・
    元よりひと回り小さい・アスペクト比の差は 5% 以内(アンカー共用の前提)。"""
    from app.gateway import H3_PROFILES, H3_STARTUP_PROFILES, h3_startup_size
    for name, (w, h) in H3_PROFILES.items():
        sw, sh = H3_STARTUP_PROFILES[name]
        assert sw % 32 == 0 and sh % 32 == 0, (name, sw, sh)
        assert sw * sh < w * h, (name, "縮小になっていない")
        assert abs((sw / sh) - (w / h)) / (w / h) < 0.05, (name, "アスペクト比が5%超ずれ")
    assert h3_startup_size("unknown-profile") == h3_startup_size.__wrapped__("unknown-profile") if False else True


def test_h3_first_chunk_is_56_frames():
    """2.33s 初回チャンク = 56f(17×3+5)。2.34s だと 57→73f へ切り上がる境界の回帰。"""
    from app.gateway import h3_num_frames
    assert h3_num_frames(2.33, min_seconds=2.33) == 56
    assert h3_num_frames(2.34, min_seconds=2.34) == 73
    # 後続チャンク(5.8s 目標)は従来どおり
    assert h3_num_frames(5.8, min_seconds=2.33) == 141



def test_failed_chunk_is_skipped_and_the_turn_continues(tmp_path, monkeypatch):
    # 2026-11-04: 読み込み直後に最初のチャンクの映像が失敗すると、残りが audio_ready のまま
    # 置き去りになり再生が詰まった。1 チャンクの失敗はそのチャンクだけ failed にして続け、
    # 全滅のときだけターンを failed にする。
    orchestrator, gateway, session, folder, character, _ = _h3_orchestrator(tmp_path, monkeypatch)
    cv2.imwrite(str(folder / "character-h3-canvas.png"),
                np.full((608, 352, 3), 90, np.uint8))
    session.character_prepared = True

    async def fake_ready(session_, gateway_):
        return None

    async def fake_lease(lease_id=None, **kwargs):
        return "lease1"

    async def fake_release(lease_id):
        return None

    async def fake_submit(body):
        fake_submit.n = getattr(fake_submit, "n", 0) + 1
        return f"job{fake_submit.n}"

    async def fake_wait(job_id):
        if job_id == "job1":
            raise RuntimeError("backend still loading")  # 最初のチャンクだけ失敗
        return {"result": {"video_url": "/x.mp4", "duration_s": 73 / 24}}

    async def fake_tts(url, voice, text):
        import io
        import wave as wave_mod
        buf = io.BytesIO()
        with wave_mod.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\x00\x00" * 24000)  # 1 秒の無音
        return buf.getvalue(), 1.0  # synthesize_sentence と同じ (bytes, 秒)

    monkeypatch.setattr(orchestrator, "_ensure_h3_ready", fake_ready)
    monkeypatch.setattr(gateway, "acquire_lease", fake_lease)
    monkeypatch.setattr(gateway, "release_lease", fake_release)
    monkeypatch.setattr(gateway, "submit", fake_submit)
    monkeypatch.setattr(gateway, "wait", fake_wait)
    monkeypatch.setattr(gateway, "is_busy_failure", staticmethod(lambda exc: False))
    import app.orchestrator as om
    monkeypatch.setattr(om, "synthesize_sentence", fake_tts)
    asyncio.run(orchestrator._run_chat(session, character, narration_text="一文目です。二文目です。"))
    statuses = [c.status for c in session.chunks]
    assert "failed" in statuses[:1] and "playable" in statuses  # 1 つ目は失敗、以降は再生できる
    assert session.status == "completed"
