# Development History and Measurement Record

English | [日本語](development-notes.md)

Last updated: September 28, 2026

This document records the experiments and decisions made while improving response latency, continuous playback, and mouth motion for photorealistic characters. Measurements through section 11 describe the September 4, 2026 state; sections 10 and 14 reflect the current specification. All numbers are observations from the development environment and vary with GPU load, backend state, input image, utterance, and TTS load.

## 1. Pipeline under test

1. Receive a streaming response from an OpenAI-compatible LLM.
2. Finalize clauses during reception and run TTS tasks concurrently.
3. Send completed WAV files to LTX-2.5 Audio-to-Video.
4. Continue synthesizing later clauses while video generation runs.
5. Replace LTX-generated audio with the original TTS audio.
6. Preload completed videos in the browser and play them in order.

The LLM and TTS are fast enough that LTX video generation is the main wait. Video jobs are effectively serial on one GPU.

## 2. Initial timeline

The initial representative run used input “Good morning,” produced two chunks, and used 384×512, 16 fps, 81 frames, and the equivalent of eight steps.

| Elapsed | Event |
|---:|---|
| 0.000 s | LLM started |
| 0.291 s | First LLM text received |
| 0.319 s | First TTS started |
| 0.426 s | Second TTS started |
| 0.442 s | LLM response completed |
| 1.282 s | First audio completed |
| 1.283 s | First video generation started |
| 2.758 s | Second audio completed |
| 5.239 s | First video completed |
| 9.248 s | Second video completed |

The second video completed approximately 0.99 seconds before first-video playback would end. LLM reception and TTS were already concurrent; video generation was the bottleneck.

## 3. Latency improvements

### 3.1 Streaming segmentation

The first implementation waited for a Japanese full stop, delaying TTS for long responses. The stream chunker was changed to finalize clauses from punctuation and character count while the response is arriving.

Naive character-count splitting created several problems:

- isolating a short question ending, equivalent to “can｜you?”
- splitting Japanese verb inflections
- breaking semantic units such as “try checking｜the forecast”
- inserting the silent remainder of a five-second clip before the continuation

The current chunker favors punctuation, waits until roughly 22–26 Japanese characters where appropriate, and protects common inflectional endings such as forms corresponding to “is doing,” “will do,” “is done,” and “can you.”

Immediately emitting an introductory comma clause improves first response but can leave a long pause before its semantic continuation. Waiting improves rhythm but delays first speech. This remains an explicit latency/naturalness tradeoff.

### 3.2 Concurrent TTS

TTS starts for every finalized unit without waiting for the complete LLM response. Multiple TTS tasks run concurrently and prepare subsequent audio during video generation.

Passing a short WAV directly to LTX caused audio-range errors. Only the LTX conditioning copy is padded with silence beyond video duration; the final MP4 receives the original TTS waveform.

### 3.3 Job polling

Gateway polling was reduced from 0.5 seconds to 0.1 seconds.

- Theoretical mean detection improvement: approximately 0.20 s
- Theoretical maximum detection improvement: approximately 0.40 s

Runtime variation in generation was too large to isolate this change clearly. Push completion was considered but not adopted because its expected average gain over 0.1-second polling was only about 0.05 seconds.

## 4. Resolution comparison

The first clip of a turn was reduced to 288×384 and compared with 384×512 at four steps. Early application measurements were uncontrolled across time of day, GPU load, cache/allocator state, and LLM-generated prompts.

### 4.1 Initial application observation (reference only)

| Metric | 384×512, 4-step mean | 288×384, 4-step mean | Difference |
|---|---:|---:|---:|
| Audio ready | 1.066 s | 0.972 s | -0.094 s |
| Total video processing | 3.613 s | 3.677 s | +0.064 s |
| Server generation | 3.299 s | 3.358 s | +0.059 s |
| Submission to video completion | 4.679 s | 4.650 s | -0.029 s |

This suggested no resolution benefit, but the same configuration varied from 2.4 to 4.5 seconds. The observed difference was well inside that noise, so this table was not used to decide performance.

### 4.2 Controlled server measurement

The server alternated five runs at each resolution in two sets, holding seed, audio, four steps, and 81 frames constant.

| Stage | 384×512 | 288×384 | Difference |
|---|---:|---:|---:|
| Total | 3.457 s | 3.108 s | -0.349 s |
| Pipeline, including denoise | 2.622 s | 2.270 s | -0.352 s |
| Text encode | 0.134 s | 0.134 s | ±0 s |
| MP4 encode | 0.400 s | 0.400 s | ±0 s |
| A2V preprocessing | 0.100 s | 0.104 s | +0.004 s |

Under control, 288×384 was approximately 0.35 seconds or 10% faster. Nearly all savings came from the pipeline/denoise stage through fewer spatial tokens.

The apparent reversal in the app came primarily from comparing averages across different GPU and cache states. Prompt-length changes added tens of milliseconds. A roughly 44% pixel reduction did have an effect; the early test could not separate a sub-0.11-second observation from larger runtime variance. After visual review, the app temporarily returned to 384×512, then reinstated 288×384 for only the first clip after controlled and in-app A/B measurements.

### 4.3 In-application A/B measurement

This test reused the same recent character and conditioning audio through the same Gateway client as the app. LLM and TTS were excluded. Seed 1004, four steps, 81 frames, and no modality scale were fixed. Five A and five B runs were interleaved, reversing start order.

| Metric | A: 384×512 | B: 288×384 | B difference |
|---|---:|---:|---:|
| Request to detected completion, mean | 3.466 s | 3.175 s | -0.291 s |
| Request to detected completion, median | 3.457 s | 3.167 s | -0.290 s |
| Server generation, mean | 3.357 s | 3.069 s | -0.288 s |
| Server generation, median | 3.356 s | 3.062 s | -0.294 s |

The app measurement reproduced an approximately 0.29-second or 8% advantage for 288×384.

In a preliminary set, only the first 384×512 run took 17.317 seconds; later runs were around three seconds. This was backend cold start, not an A/B effect. The accepted table uses the next set after both resolutions were prepared. Startup latency must be measured separately from warm latency.

`scripts/benchmark_resolution.py` reproduces the test and saves individual values, means, and medians under `data/benchmarks`. Requests are serial to avoid queue wait and HTTP 409 conflicts.

## 5. Step reduction

Only the first clip was reduced from eight to six and then four steps. Follow-up clips remain at eight.

### 5.1 Representative six-step result

| Metric | Value |
|---|---:|
| LLM first text | 0.141 s |
| Audio completed | 1.018 s |
| Server generation | 3.520 s |
| Total video processing | 3.917 s |
| Submission to completion | 4.935 s |

### 5.2 Four-step result

At 384×512 and four steps, first completion was 4.842 and 4.516 seconds, averaging 4.679 seconds. Video processing improved approximately 0.3–0.6 seconds against the representative six-step run. Visual inspection found no objectionable loss, so four steps was adopted for the first clip. Eight-step follow-ups still had approximately 1.2–1.7 seconds of headroom before first-clip playback ended in those tests.

## 6. Video-server improvements

The server received preprocessing, encoding, and queue improvements. Denoising occupied approximately two seconds, and eight steps were close to kernel-launch limited.

CUDA Graphs and `torch.compile` remain promising but were deferred because they require graph management per resolution/frame count, can worsen cold start through compilation, may retrace or fail, consume additional VRAM, and exceeded the low-risk scope of this iteration.

### 6.1 Results after the steps parameter became effective

Until the morning of September 4, 2026, the server ignored client `steps` on a fixed distilled eight-step path. Earlier apparent four-step improvements mixed changes to the LLM, TTS, server, and runtime conditions. The corrected server subsamples the distilled sigma sequence; `distilled sigma subsample: 4/8 steps` confirms activation.

Server measurements at 288×384 and 81 frames:

| Steps | Server generation | Versus 8 steps |
|---:|---:|---:|
| 8 | 3.20 s | Baseline |
| 6 | 2.68 s | -16% |
| 4 | 2.19 s | -31% |
| 4 + `modality_scale=1.3` | Approximately 2.9 s | Strong-mouth mode |

Four-step first clips became the largest first-response improvement. Follow-ups retain eight steps for temporal quality.

## 7. Photorealistic articulation experiments

### 7.1 3D versus photorealistic inputs

All chunks moved their mouths with a 3D character. With photorealistic images, the same A2V path sometimes changed expression and blinking while keeping the mouth closed. This suggested that upload, TTS, A2V mode, and audio replacement were intact, while image-identity conditioning overpowered audio conditioning for realistic faces.

### 7.2 Speech prompt

The exact utterance was moved to the beginning of the prompt as quoted dialogue, followed by explicit instructions for visible lips, teeth, and jaw movement for every syllable. This helped but did not guarantee photorealistic articulation.

### 7.3 Seed experiments

Seeds including 1001 and 1004 were compared. Seed 1004 produced clear articulation repeatedly, but also failed in a later run, proving that seed alone cannot guarantee success. Photorealistic modes default to the most reliable observed seed, 1004, and apply the UI-selected seed to every chunk; Standard varies each chunk from the selected base seed.

### 7.4 Final-frame chaining

Initially, each clip began from the previous clip's final frame within a turn. In photorealistic output, a closed mouth from the padded silent tail was inherited strongly and later chunks failed more often.

Removing chaining and generating every chunk from one reference improved later articulation, while transitions within a turn were not objectionable. Photorealistic modes now reuse the registration-time speaking anchor. Standard mode retains chaining for 3D/illustrated visual continuity.

### 7.5 Audio-conditioning strength

| Setting | Generation | Assessment |
|---|---:|---|
| Default 1.0 | 3.16 s | Adequate headroom |
| `audio_modality_scale=1.3` | 4.84 s | Initially mistaken as effective; no-op in A2V |
| `audio_guidance_scale=1.3` | 5.16 s | Suspected ineffective for A2V; rejected |
| Both at 1.5 | 6.78 s | Extra cost only; rejected |

Later server tests showed bit-identical output because A2V freezes audio and `audio_modality_scale` only affects audio prediction. Video-side `modality_scale` is the parameter that actually affects the mouth region. The app no longer sends ineffective audio scales.

| Mode | Scale | Seed | Reference | Purpose |
|---|---:|---:|---|---|
| Standard (illustration/3D) | None | Variable | Chained final frame | Speed and continuity |
| Photorealistic/Fast | `modality_scale=1.3` during preparation only | UI-selected (default 1004) | Speaking anchor every time | Initial speed and continuity |
| Photorealistic/Strong Lip Motion | 1.3 during conversation too | UI-selected (default 1004) | Speaking anchor every time | Higher articulation reliability |

### 7.6 Registration-time speaking anchor

Photorealistic reference mouth shape strongly constrains output. Registration therefore preloads LTX with `nvfp4-fast`, generates a preparation video from the uploaded image and a fixed sustained-vowel recording at the selected native resolution and eight steps, and extracts the stable open-mouth frame at 0.75 seconds as `character-speaking.png`. The preparation generation also warms model loading and inference paths.

The early reduced-resolution four-step version took 19.9 seconds after backend restart, including 17.0 seconds for generation, and approximately 3.2–3.6 seconds while warm. It was replaced with selected-resolution eight-step generation to protect the anchor reused by every later clip. At 384×512, generation measured 4.94 seconds. Four steps failed to open the mouth in one trial; eight steps produced a clear open mouth. Accurate FFmpeg seeking places `-ss` after the input to avoid returning to the first keyframe.

In practical 384×512 testing, the full-resolution anchor improved facial, mouth, and hair detail and maintained articulation. First completion after conversation start was 2.618 seconds and follow-up headroom was 1.496 seconds, with no conversational latency penalty from higher-quality offline preparation. Selected-resolution, eight-step anchors were consequently adopted for all 11 profiles available at the time; the same policy now covers 24 profiles.

One post-preparation E2E test using 288×384, four steps, and `modality_scale=1.3` reported 2.805-second server generation, substantially faster than approximately 4.2–4.8 seconds with the former ineffective audio scale.

Fast became the default to test whether the anchor alone sustains speech. Preparation still uses `modality_scale=1.3`, while conversation omits it. Strong Lip Motion is available for comparison.

In a Fast-mode E2E test, first-clip server generation was 2.174 seconds and app processing 2.469 seconds at 288×384/four steps. The 384×512/eight-step follow-up measured 3.427 and 3.640 seconds respectively. Frame inspection confirmed clear mouth opening and closing in both clips, with approximately 1.36 seconds of five-second playback headroom.

## 8. UI and playback improvements

### Dynamic removal of fixed-duration silence

Because LTX clips are approximately five seconds, a 1.45-second utterance originally left roughly 3.5 seconds of silence. That was useful generation headroom, but waiting for the end even after the next clip completed made conversation unnatural.

Playback now skips the remainder once `speech_duration` has elapsed and the following chunk is `playable`. If it is pending, the current clip remains visible and switches immediately on its completion notification. This applies at every boundary, enabling continuous third and later utterances when ready.

Other UI changes:

- Drag-and-drop character images and TXT files
- Chat input below the video; Enter submits and Shift+Enter inserts a newline
- Two alternating video elements preload the next clip
- The original image is shown while initial generation runs and fades when playback starts
- The original image also covers residue from the prior turn
- The waiting image uses the same centered crop as the video frame
- Editing settings re-enables the Update Settings button
- Photorealistic workarounds are user-selectable and do not add unnecessary 3D latency
- Japanese/English UI selection is persisted in the browser
- Conversation language is independent of UI language; Auto/Japanese/English select the LLM prompt and segmentation rules

## 9. Major defects encountered

### HTTP 409

Unmanaged backend processes and conflicting generation requests caused HTTP 409. Backend ownership was unified under the Gateway.

### Short-audio range error

Resolved by padding only the conditioning WAV to the duration required by LTX.

### Frame extraction failure

`ffmpeg -sseof -0.08` sometimes produced no frame for short video. The extraction point and output-existence checks were corrected.

### HTTP 422 from 101 frames at 20 fps

A removed three-/five-second comparison calculated `seconds × fps + 1`, producing 101 frames for 20 fps and violating LTX's `8n+1` constraint. Profiles now use the defined 97 frames.

## 10. Adopted configuration

- Start TTS while the LLM response is streaming
- Run TTS tasks concurrently and pipeline later TTS with video generation
- Generate approximately five-second clips
- UI-selected video steps (1–12, default 4); `min(4, steps)` for the first clip and the selected value thereafter
- Reduced first-clip resolution for every profile; selected resolution thereafter
- 100 ms Gateway polling
- User-selected character policy
- Photorealistic/Fast default: startup profile first, selected profile thereafter, UI-selected seed (default 1004), no conversation scale, and a speaking anchor every time
- Photorealistic/Mouth emphasis: same plus conversation `modality_scale=1.3`
- Standard: selected base seed plus chunk index, no modality scale, and final-frame chaining within a turn
- Replace generated audio with original TTS audio
- Grow the idle pool from three initial clips to the configured 3–7 (default 5); randomize playback at six or more
- Independently toggle the captured start frame and FLF-anchored return pose
- Hold a realtime-priority lease during turns to exclude long jobs from other backends
- Instantly restore settings, idle clips, and speaking anchors from character presets

### 10.1 Startup resolutions for all profiles

Anchors use each selected profile's native resolution and eight steps because they are reused. Across all 24 public profiles, only the first clip uses the nearest lower resolution divisible by 32 and `min(4, video_steps)`; fps and frame count remain unchanged. See the [technical guide](technical-guide.en.md#7-steps-and-resolution) for the current 24-profile mapping.

Aspect ratios that cannot be scaled exactly in multiples of 32 use the nearest ratio that limits the visible transition. Appearance and speed still require practical validation per profile.

## 11. Final latency summary

The September 4, 2026 configuration combined:

1. AivisSpeech on GPU 1 with post-startup warmup.
2. LTX loading and warmup during character registration.
3. A generated open-mouth speaking anchor for photorealistic images.
4. Removal of ineffective A2V audio scales.
5. `modality_scale=1.3` only for anchor preparation in Fast mode.
6. Effective four-step inference for the first clip.
7. Lower first-clip resolution across profiles.
8. Ahead-of-time follow-up TTS and video generation during playback.

Representative E2E results for Photorealistic/Fast with 384×512 selected (288×384/four-step first clip, 384×512/eight-step follow-up):

| Metric | Mid-optimization | Final run 1 | Final run 2 |
|---|---:|---:|---:|
| LLM first text | 0.160 s | 0.115 s | 0.139 s |
| First TTS | 0.703 s | 0.231 s | 0.224 s |
| First server generation | 4.451 s | 2.170 s | 2.057 s |
| Submission to first completion | 5.657 s | 2.734 s | 2.657 s |
| Follow-up server generation | 5.009 s | 3.359 s | 3.292 s |
| Follow-up headroom at first end | -0.206 s | 1.436 s | 1.507 s |

The final first video completed in approximately 2.7 seconds, and follow-ups completed about 1.4–1.5 seconds before nominal first-clip end. Mouth motion was visually confirmed in both runs. A slightly open mouth during silence was accepted as less harmful than closed-mouth speech.

In a fixed-input test outside the app, a no-conversation-scale first clip reported 2.174-second server generation and 2.469-second app processing. The approximately 0.19–0.30 seconds outside server generation comprises conditioning-audio upload, HTTP round trips, 100 ms polling, MP4 download, and audio-replacement muxing.

Preparation was verified for 16 fps landscape, 20 fps landscape, 24 fps landscape, and 24 fps portrait profiles. Warm registration took approximately 3.2–3.5 seconds.

## 12. Remaining work

- LTX alone cannot guarantee exact lip sync for photorealistic input.
- `modality_scale=1.3` costs approximately 0.7 seconds at four steps in exchange for stronger mouth motion.
- GPU queue variance can still exhaust the buffer in long conversations.
- Heuristic Japanese punctuation/hiragana clause segmentation is less robust than morphological analysis.
- Guaranteed photorealistic lip sync requires a dedicated post-generation lip-sync stage.
- CUDA Graphs remain a candidate for 48 GB-class configurations but are disabled in the 32 GB profile because per-shape captures accumulate memory; `torch.compile` remains a candidate.
- Semantic emotion, expression, and gesture generation from LLM text is future work.

## 13. Interpreting measurements

`session.json` records LLM start/first text/completion, TTS start/audio completion, video start/completion, server generation time, profile, steps, seed, frames, and scales.

Evaluate separately:

- time to first LLM text
- TTS duration
- audio-ready to video-ready duration
- server-reported generation
- download and mux postprocessing
- interval between first and later video completion
- buffered headroom at the end of the first clip

Do not directly compare values that mix server revisions, steps, resolutions, or scales. Repeat tests under identical conditions. When an effect is smaller than runtime variance, fix the input and alternate variants; averages from different time periods are useful only as directional observations.

## 14. September 14–28 addendum

After the September 4 latency work, development shifted toward long-running use and integration with external GUIs:

- Expanded the public video set to 24 landscape and portrait profiles across 16/20/24 fps, each with a reduced startup profile.
- Made generation steps configurable from 1 to 12 and standardized the first clip on `min(4, steps)`.
- Changed idle playback to progressive growth from three initial clips to a maximum of seven (default five), randomized pools of six or seven, and paused replenishment while hidden or inactive.
- Added a captured idle-frame start anchor and an FLF return-to-idle end anchor.
- Added character presets, session restoration, per-chunk downloads, and CORS for external GUIs.
- Added `strategy=coresident` backend loading and a realtime-priority lease that excludes long H3 jobs during a conversation turn.
- Added automatic cancellation of abandoned turns five seconds after the last SSE viewer disconnects.

For 32 GB-class GPUs, the `nvfp4-32gb` preset omits unused upsamplers and moves part of the Text Encoder to CPU, reducing measured resident use to approximately 28.8 GB. With free VRAM capped at 31 GB, a 512×384, 20 fps, 97-frame, four-step chunk took 3.5–4 seconds in steady state (3.8 seconds measured). The video engine must have the GPU to itself because headroom is only about 2 GB; run TTS and the LLM on CPU or another host. CUDA Graph is disabled in this profile to avoid per-shape memory accumulation.

## 15. December 2026 addendum: H3 speed-up candidates (VAE side)

Between 2026-12-01 and 12-03 we surveyed upstream (HF, diffusers, the ComfyUI ecosystem) for items that could help
the H3 path in r-n-v, and measured the most promising one. Scripts, logs and material live on the diffusers-server
side (`dev_notes/lightvae-probe-20261203/`, `dev_notes/turbo-fusion-ab-20261201/`).

### 15.1 Where the bottleneck is (two-GPU configuration)

`dual-realtime-ref2va` runs denoise on GPU0 and decode on GPU1, overlapping decode with the next clip's denoise.
For a 352×640, 7.29 s clip the record shows **GPU1 decode 4.0 s against denoise 4.2 s**: decode is already at the
edge of hiding behind denoise. Raising the frame size overflows decode first, so the headroom for a larger frame in
this configuration is decided by how much decode can shrink (after that, denoise is the limit).

### 15.2 Candidate A: LightVAE Lite decoder (36 → 12 layers) — measured, adoption pending

- Source: ModelTC/LightVAE (lightx2v, arXiv:2610.14726). The H3 ViT decoder is block-pruned; the latent interface
  is identical to the official VAE and the audio VAE is untouched. Diffusers-format weights:
  `diffusers-modular/MiniMax-H3-LightVAE`.
- Same latent (1024×768, 192 frames), fp16 decode, RTX PRO 6000:

  | Decoder | Layers | Decoder weights (fp16) | Decode | PSNR vs source | Laplacian variance (source 37.5) |
  |---|---|---|---|---|---|
  | Official | 36 | 4.85 GB | 12.3 s | 39.86 dB | 37.1 |
  | Current light (LynnReal, `H3_DECODE_VAE=light`) | 26 | 3.50 GB | 9.0 s | 39.97 dB | 34.9 |
  | LightVAE Lite | 12 | 1.62 GB | **4.1 s** | 39.34 dB | **21.7** |

- 3× faster than the official decoder and 2.2× faster than the current light decoder; the small weights also fit an
  8 GB-class GPU1 more easily.
- Quality: hair strands, eyelashes and skin texture are visibly softer (identical in fp32, so it is inherent to the
  decoder, not precision). PSNR is almost unchanged, so numbers alone miss it. Not suitable for final renders; how
  noticeable it is on 352×640 speech chunks is untested.
- Estimate: the current 4.0 s GPU1 decode would drop to about 1.8 s, so by pixel count decode should stay hidden
  behind denoise up to roughly **448×800** (beyond that denoise is the limit: 5.3 s at 384×704).
- How to load: point the backend's `H3_DECODE_VAE` at a stock-format local directory (official config with
  `decoder_num_layers=12`, official encoder + Lite decoder). No code change; the directory
  `backends/minimax-h3/models/vae_lightvae_lite12` (3.7 GB) is built and verified to load. Loading the
  `diffusers-modular` repo directly with `from_pretrained` fails with a meta-tensor error, hence the conversion.
- **Not done yet**: the two-GPU cadence measurement (`scripts/ref2va_cadence_probe.py` at 352×640 / 384×704 /
  448×800, light vs LightVAE). The main machine had an A4000 16 GB as GPU1 at the time, so this waits for the
  5000 + 4000 machine.
- Measurement pitfall: `from_pretrained(torch_dtype=fp16)` leaves the VAE in fp32 because of
  `_keep_in_fp32_modules`, making decode 4× slower. The backend already handles this with its fp16 cache; probes
  must cast to true fp16.

#### 15.2.1 Measured on a single GPU0 (2026-12-05, RTX PRO 5000 48 GB) — **not adoptable at 352×640**

Took the `dual-realtime-ref2va-32gb` env, dropped `H3_DECODE_DEVICE` (denoise and decode both on GPU0,
`H3_DECODE_STREAM=1`), and compared light (26 layers) against LightVAE Lite (12 layers) with three serial clips
each at 352×640, 7.29 s (175 f), turbo 4 steps, short edge 768, identical seeds. Materials and JSON are in
diffusers-server `dev_notes/lightvae-probe-20261203/gpu0-single-20261205/`.

| Decode VAE | Denoise | Decode | Total per clip | GPU0 peak | PSNR vs light (same seed) | Laplacian variance |
|---|---|---|---|---|---|---|
| light, 26 layers | 10.9 s | 4.5 s | 18.3 s | 23.8 GB | — | 166 |
| LightVAE Lite, 12 layers | 10.7 s | **2.3 s** | 15.9 s | 21.4 GB | 32.0 dB | **89** |

- Speed: decode halves (−2.2 s), total per clip −13%, VRAM −2.4 GB. But on a single GPU0 denoise alone is about
  11 s for a 7.29 s clip, so a shorter decode cannot reach real time (overlapped cadence was also 10–13 s and
  denoise-bound; on one GPU decode and the next denoise contend and the interval swings widely).
- Quality: **the degradation is plainly visible on 352×640 speech chunks**. Eye outlines smear, the mouth and teeth
  break into blocks, and skin goes flat (`gpu0_cmp_face.png` / `gpu0_cmp_full.png`). Laplacian variance drops
  166→89. Since the mouth is what matters most for conversation, Lite is rejected for this resolution band.
- Isolation (same-day follow-up): to separate "interaction with the turbo 4-step latent" from "inherent to the
  decoder", the light output mp4 above was re-encoded with the official encoder and the **same latent** decoded by
  the 36/26/12-layer decoders (same probe.py as 12/03, 352×640, 175 f). Decode 5.5 / 4.0 / 1.8 s, PSNR vs source
  36.4 / 36.6 / 33.3 dB, Laplacian variance 148 / 140 / **76** (source 166). The smeared eye outlines reproduce on
  the identical latent, so this is **inherent to the decoder**, not turbo or the generation path. It went unnoticed
  on 12/03 because at 1024×768 the face is large enough that the loss shows only as softer hair and lashes; at
  352×640 the face is about 100 px wide and the same loss lands on the eyes and mouth themselves
  (`samelatent/cmp_face3.png`).
- Conclusion: LightVAE Lite only helps the decode-bound two-GPU layout when pushing the frame size, and even there
  the quality cost is large. The real bottleneck for r-n-v is **denoise (11 s per 7.3 s on the RTX PRO 5000)**, so
  the next candidates are the few-step LoRAs of candidate D, the 2-NFE family, or trimming frame size/count.

### 15.3 Candidate B: Sol-H3-VAE (NVIDIA, 24 layers, non-causal)

Standalone package of the fast decoder we tested on 10/30 inside Open-H3-Regenerate-2K
(`Efficient-Large-Model/Sol-H3-VAE`, Apache-2.0 code bundled, `engine="ref"` runs without FlashAttention-4).
An 8 s scene decodes in 4 s instead of 19 s at official quality, but it decodes the whole clip at once (about
24 GiB at 720p) and fails on 3 latent blocks or fewer. It cannot serve r-n-v's 56-frame first chunk, and in the
two-GPU configuration decode is hidden anyway, so it only helps single-GPU setups and the first chunk. With
LightVAE at the same speed and far smaller memory, its priority for r-n-v dropped.

### 15.4 Candidate C: X2 Detail VAE and "audio first" (ComfyUI-side know-how)

- `speach1sdef178/MiniMax-H3-X2-Detail-VAE`: a VAE that decodes latents directly at **2× resolution**
  (12-channel packed output + PixelShuffle, INT8 variant available). Low-resolution denoise, high-resolution output,
  with no latent upsampler or re-denoise. This matches r-n-v's "generate small, display large" need. Loading it in
  diffusers has not been investigated.
- Kamimoto's (sepiablue-ai) ComfyUI nodes build on it: X2-Stream (INT8 X2 VAE + asynchronous NVENC saving),
  LBH (3 of 4 steps at low resolution, only the last at high resolution), and **AudioFirst (generate the audio
  first and lock it, reducing the metallic voice typical of few-step sampling)**. The AudioFirst idea is directly
  relevant to r-n-v speech quality (a similar direction to vocal_lock).

### 15.5 Candidate D: new few-step LoRAs — rejected for V3, untested in r-n-v

lightx2v Turbo-Fusion (ref2v 4/8-step, lightx2v×1.0 + Pika Flex×0.4 + Larry×0.4) and the Pika Flex Turbo LoRA
(single 2/4/8-step LoRA) were compared against the current tiers (lightx2v 4-step / Pika Flex 6 evaluations) on
two singing scenes × two seeds. Speed matches lightx2v 4-step (denoise 30–35 s at 1024×768, 8 s), but so does the
"zoom into the face" framing drift; neither reaches Pika Flex's stable framing. Short, small-frame speech chunks in
r-n-v may be affected differently; untested. Loading notes: both have alpha = rank, so `H3_TURBO_LORA_SCALE=1.0`
must be set explicitly; the Pika Flex Turbo file is in ComfyUI fused-QKV layout and needs conversion to the
diffusers layout (split the B matrix into q/k/v).

#### 15.5.1 Measured on a single GPU0 (2026-12-06, RTX PRO 5000, 352×640, 7.29 s, three identical seeds)

Same env as 15.2.1 (light VAE, decode on GPU0), swapping only the LoRA. Materials, JSON and frame sheets are in
diffusers-server `dev_notes/fewstep-lora-gpu0-20261206/`; converted LoRAs in `backends/minimax-h3/models/loras/`.
Pika Flex Turbo ships in comfy fused-QKV form, so it was split to diffusers form with the 12/01 convert.py (the
2-step draft likewise).

| Config | Steps | Denoise | Total per clip | Laplacian var. | Mouth motion (mean adjacent-frame diff) | Verdict |
|---|---|---|---|---|---|---|
| Current lightx2v ref2v 8step v1.0 | 4 | 10.7 s | 18.1 s | 166 | 4.1 | Baseline; framing follows the reference |
| Same LoRA | 2 | 3.7 s | 10.5 s | 107 | 2.3 | **Broken** (face melts, almost static) |
| Turbo-Fusion 4step (AdaLN dropped, scale 1.0) | 4 | 11.2 s | 18.6 s | 127 | 4.7 | Same speed; zooms toward the face, smoother skin |
| Pika Flex Turbo 4step (scale 1.0) | 4 | 11.5 s | 19.0 s | 91 | 6.0 | Same speed; zoomed framing, soft Pika look |
| Pika Flex Turbo 2step draft (pDMD 2-NFE fusion) | 2 | 3.9 s | 10.8 s | 163 | 2.9 | **Broken** (eyes/nose smear, mouth collapses), even at the recommended shift 12 |
| Same 2step draft LoRA at 3 steps | **3** | **7.2 s** | **14.6 s** | 116 | 6.1 | Face holds, mouth moves well; zoomed framing, slightly soft |

- The three 4-step LoRAs run at the same speed, so they are not a speedup for r-n-v (same conclusion as 12/01).
- Two steps break regardless of LoRA; the pDMD-based draft's own card calls it draft-only with audio worst at 2 steps.
- **The one real find is the 2-step draft LoRA run at 3 steps**: denoise −33%. On a single GPU0 the 14.6 s total is
  still 2× real time, but in the two-GPU layout (decode hidden on GPU1) cadence ≈ denoise 7.2–7.5 s, which puts a
  7.29 s clip **almost at real time on the RTX PRO 5000** for the first time at 352×640. The cost is the Pika-family
  zoom-toward-the-face framing and softer look; compatibility with r-n-v's tail-frame chaining and speech anchors is
  unverified. Next: measure cadence in the two-GPU layout and eyeball mouth/framing drift in a real conversation.

### 15.6 Other

- `javawock7618/ComfyUI-H3-Context-Chain`: chains context windows sequentially instead of averaging, avoiding
  ghosting on long clips. Same concern as our last-frame concatenation (7.4).
- diffusers: reference-audio resampling without torchaudio (#15199) and the text-encoder offload hook fix (#15395)
  were merged 12/01–03; the comfy-kitchen INT8 attention backend (#15448, +8–15%) is still open.
- lightx2v fl2v 8-step v1.2 (11/12): a candidate for the idle (fl2va) side. Its shift is 12/3; the backend's
  `_768p` filename rule would auto-select shift 6, so `H3_TURBO_VIDEO_SHIFT=12` must be set explicitly.

### 15.7 Candidate E: pi-H3 (pi-Flow v2 2/4-step distillation + DWD, no VAE decoder) — surveyed 2026-12-06

Prompted by an X post (Sangurasu, 12/05): "Qwen4-35B-A3B writes the script, two characters talk forever; generation
time about 0.8× playback; GPU holds only MiniMax H3 (pi-H3), about 29 GB (21 GB body + 2 GB 2-step adapter + VAE)".
Anime style, landscape, two characters; resolution and GPU unstated (29 GB used, so presumably a 32 GB-class card).

- What it is: pi-H3 from Stanford/Luma (Lakonik/pi-H3; 1.0 in November, 1.5 on 12/02). (1) pi-Flow v2 distillation
  to 2/4 steps; (2) DWD (Decoding Without a Decoder): the denoiser itself predicts pixels at the last step, so the
  **video VAE decode disappears entirely**. The adapter is LoRA + a windowed-attention pixel refiner (8 blocks),
  about 2.2 GB (int8 convrot). B200: 768p 5 s in 3.8 s. RTX 4070 12 GB: 768×1344 5 s I2VA in 59 s (2-step) /
  107 s (4-step) vs 264 s for turbo LoRA 4-step; VAE decode 19.7 s → 0.2 s.
- **Why it does not drop into r-n-v: no ref2va and no audio conditioning.** It supports text / first frame / last
  frame only (the fl2va trunk), and H3 generates the speech itself from script lines (`<d>[Japanese] …</d>`). The
  post's "keeps talking" is H3's own voice; r-n-v's speech chunks (ref2va + vocal_lock, lip-synced to AivisSpeech
  audio) cannot be driven by it.
- Why 2 steps hold up here: this is a dedicated distillation trained together with DWD, not the pDMD 2-NFE LoRA
  fusion "draft" that broke in 15.5.1. The first-frame anchor of fl2va and the lower texture demands of anime help.
- **Where it can help r-n-v (in order)**:
  1. **Idle (fl2va) clips**: currently 13.8 s per clip on GPU0 (320×448). 2-step + DWD should take a few seconds
     with zero decode, greatly reducing GPU contention during conversation. Compatibility with the closed-mouth
     anchor and FLF anchoring needs checking.
  2. A different mode, "H3 voices the LLM reply itself": drop TTS, text → audio + perfectly synced mouth. The 0.8×
     real-time claim is this mode. Voice identity across chunks, Japanese quality and the startup latency that
     streaming TTS currently hides are unknown, and it is a different design from r-n-v's.
- How to load: an official diffusers path exists (LakonLab v0.3, `MiniMaxH3DWDBlocks` pipeline, base
  `multimodalart/MiniMax-H3-Pruned`, the same pruned base the backend already uses for ck-w4a8). torch 2.9+ matches
  the venv. Sol sparse attention is optional.
- Next: a single-shot probe on GPU0, fl2va 352×640, 7.29 s, 2-step DWD, measuring time, VRAM and photoreal vs anime
  quality (to decide on idle use). Speech chunks wait for an upstream ref2va variant.

### 15.8 Reference: Yuichi Suzuki's single RTX 5090 real-time run (own Rust+CUDA engine + pi-H3 1.5) — surveyed 2026-12-06

X post (12/04) plus detail thread. **H3 and Gemma 4 12B coexist on one RTX 5090 32 GB**; 123.8 s of two-character
banter generated in 110.5 s including script generation (0.89×). Anime bust shots. The timings come from "generate
everything, then concatenate", not from following live conversation input (lines are generated in 30 s batches of
5–6 exchanges as JSON).

- Conditions: pi-H3 v1.5 **4-step DWD**, fl2va with the same single image as first and last frame (hands fixed
  off-screen), 768×448, 90 f, **16 fps** (5.63 s per clip), H3 4.0–4.4 s per clip (0.71–0.78×). Voice is H3's own
  (Gemma emits lines plus one of 8 expression tags).
- What the engine actually does (these four matter more than Rust itself):
  1. **Blackwell-native NVFP4 (cuBLASLt) mixed with INT8** (late blocks 30–39 stay INT8; pure NVFP4 jitters).
     H3 resident 15.5 GB (OS 2.9 / Gemma 7.5 / free 6.1).
  2. **138 LoRAs pre-merged** (zero extra LoRA GEMMs at inference).
  3. **DiT→DWD zero-copy on GPU** (decode gone), cuBLASLt plan cache, async ffmpeg.
  4. **TE (Qwen3-VL, 50 layers, 22.7 GB) prefetched behind the previous clip, transfers coalesced 900→50 slab
     DMAs** (zero text wait from the second clip on).
  5. llama-server and H3 take turns on Windows WDDM (running both at once stalls 12–20 s).
- Reading the gap to r-n-v's H3 path: pixel×frame counts are similar (768×448×90 ≈ 31 M vs 352×640×175 ≈ 39 M),
  yet 4-step denoise is 4.2 s vs 10.7 s (RTX PRO 5000, ck-w4a8). The gap is (a) raw GPU (the 5090 has ~1.5× the SMs
  of the PRO 5000), (b) NVFP4 GEMM vs W4A8, (c) pre-merged LoRA vs runtime `_TurboLoRALinear` (312 layers × 2
  GEMMs/step), (d) decode 4.5 s → 0. Rust removed ComfyUI's residency and overhead; (b)–(d) are reproducible in
  diffusers.
- Unchanged constraint: fl2va with H3's own voice, **no ref2va / lip-sync to external TTS audio** (same as 15.7).
- Take-aways for r-n-v, in estimated order of payoff:
  1. NVFP4 for the H3 transformer (port the LTX `nvfp4-fast` `torch._scaled_mm` recipe to H3, INT8 for late blocks).
  2. Merge the turbo LoRA into the weights **before** ck-w4a8 quantization (kills runtime LoRA GEMMs; insert the
     merge at the entry of `convert_kijai_w4a8.py`).
  3. Idle fl2va on pi-H3 DWD (15.7).
  4. Encode the next chunk's text behind the current chunk's denoise (TE_STREAM only windows the transfer; prefetch
     is not implemented).

### 15.9 LoRA pre-merge (take-away 2 of 15.8) — measured on GPU0, **rejected** (2026-12-06)

Folded the turbo LoRA (lightx2v ref2v 8step v1.0 768p, alpha 8 / rank 128 → scale 0.0625) into the bf16 pruned
transformer_ref in fp32, re-quantized with the same comfy-kitchen W4A8 (300 layers, 10 s), and compared without the
runtime LoRA (turbo=false, 4 steps, cache=none). Materials in diffusers-server
`dev_notes/fewstep-lora-gpu0-20261206/lora-merge/`.

| Config | Denoise | Total per clip | Laplacian var. | PSNR vs current, same seed |
|---|---|---|---|---|
| Current (runtime LoRA, 312 layers × 2 GEMMs) | 10.7 s | 18.1 s | 166 | — |
| `H3_LORA_FUSE=2` (existing, addmm fusion) | 10.3 s | 18.0 s | 166 | 23–28 dB (4-step jitter level, same quality) |
| Pre-merged + W4A8 re-quantized | **9.2 s** | 16.9 s | **93** | 11–15 dB (different and softer) |

- Speed −14% (= the true cost of the runtime LoRA). But the output, while the face holds, is clearly softer and
  follows a completely different trajectory from the same seed.
- The cause is quantified: the delta is |Δ|/|W| = 0.01–0.15%, smaller than bf16's step (~0.4%), so **folding into
  bf16 alone keeps only 3–30% of the delta in most layers** (60–86% only in the last block 49). The W4 (group 16) grid
  is coarser still: after projecting the quantization difference onto the delta direction, the residual noise is
  14–55× |Δ|. What runs under W4A8 is "base + a weak turbo component + noise", which merely happens not to break at
  4 steps. This is exactly the LoRA author's warning about rounding the update away in bf16.
- Conclusion: **pre-merging does not work for this small-scale LoRA on 4-bit weights.** It works in Suzuki's setup
  because the pi-H3 adapters are scale-1 with large deltas, so it is a matter of magnitude, not method. INT8 rows
  would still have |Δ| below one ulp. Keep the runtime LoRA; `H3_LORA_FUSE=2` is a free −4% with unchanged quality.
- If runtime-LoRA GEMMs are to be cut, the route is to fold only into weights of 8 bits or more (the INT8 side of an
  NVFP4+INT8 mix), to be considered together with the NVFP4 work in 15.8.

### 15.10 Review (2026-12-06): filling the gap since the August–September completion — measured candidate list

r-n-v has not had a major improvement since real time was reached in late August / early September, while upstream
moved (pi-H3 / DWD, native NVFP4, sparse attention, 2-step distillation). Their approach lacks ref2va (lip-sync to
external TTS audio), so r-n-v keeps its edge on voice. Starting from the 18.1 s per clip on "GPU0 = RTX PRO 5000
alone, 352×640, 7.29 s, 4 steps" (TE 1.0 / denoise 10.7 / decode 4.5 / other ~1.9), the remaining levers ranked by
estimated payoff:

#### Found today, adoptable now
| Lever | Measured | Quality | Notes |
|---|---|---|---|
| `H3_BLOCK_COMPILE=1` + `H3_LORA_FUSE=2` (on ck-w4a8) | denoise 10.7 → **9.4 s (−12%)**, per clip 18.1 → 16.7 s | sharpness 166→170, same-seed PSNR 25–27 dB (4-step jitter level, visually identical) | ck-w4a8 needs `torch._dynamo.disable` on `CKW4A8Linear.forward` (Dynamo could not trace dlpack, so the backend failed to start). One line applied to core/pruned.py (uncommitted). First compile costs ~10 s |

#### Next, requiring implementation (by payoff)
1. **NVFP4 for the H3 transformer (comfy-kitchen's bundled `scaled_mm_nvfp4` / `quantize_nvfp4`, cuBLASLt sm_120).**
   Microbench at H3's real shape (M=13801, GPU0, including activation quantization): fc1 11.2→6.5 ms, fc2 6.7→3.7 ms,
   qkv 6.5→3.7 ms, to_q 2.4→1.4 ms = **1.7–1.9× over W4A8**. Linear layers are about half a step, so denoise −20–25%
   (10.7 → ~8.2 s, ~7.3 s with compile). Error on random weights is 0.134 (W4A8 0.074), consistent with Suzuki's "pure
   NVFP4 jitters", so a mix keeping late blocks on W4A8 is assumed. A `CKNVFP4Linear` shaped like `CKW4A8Linear` plus a
   new quant spec suffices; no Rust. M must be padded to a multiple of 16 (`pad_16x=True`).
2. **Drop the spoken line from the prompt so TE runs once per turn.** r-n-v's ref2va prompt includes
   `She says: <d>…</d>` per chunk, costing TE 0.9–1.0 s every clip. With vocal_lock the audio is fixed, so without the
   line the embedding is identical within a turn = cacheable (add a prompt-embedding cache in the backend). −1.0 s per
   clip (−6% single GPU, about −8% of cadence in the two-GPU layout). Needs an A/B that mouth motion does not depend
   on the text hint.
3. **Pika 2-step draft LoRA at 3 steps (15.5.1).** Denoise −33%, at the cost of zoomed framing and softness; whether to
   stack it on 1 and 2 is a visual judgement.
4. **Move idle generation to GPU1 (RTX 4000 SFF 20 GB).** Today GPU0 is contended between idle (fl2va, 13.8 s per
   clip) and conversation. ck base 12.5 GB + light VAE should fit in 20 GB, and the idle prompt is fixed so no TE is
   needed there (embed once on GPU0 and hand it over). GPU1 at a third of the speed is plenty for pool refills.
   Implementation: a second fl2va-only backend on another port plus routing in r-n-v. Structurally removes contention.
5. **Prefetch TE for the next chunk behind the current denoise.** Alternative if 2 is not taken (Suzuki's approach);
   TE_STREAM only windows the transfer.

#### Tried and rejected / parked (with reasons)
- LightVAE Lite (15.2.1): eyes/mouth break at 352×640; decode is hidden in the two-GPU layout anyway.
- 2 steps with any LoRA (15.5.1): broken. pi-H3's 2 steps work because of dedicated distillation + DWD.
- LoRA pre-merge (15.9): the update vanishes for a small-scale LoRA on 4-bit weights.
- Sparse attention (SpargeAttn, measured 11/04 on story-studio): no speedup at settings that keep the picture. Spark-Attn
  needs dense warm-up steps, a poor fit for 4-step distillation; ck's bundled `sol_attn` likewise helps little on r-n-v's
  short clips (352×640×175 f is ~10k tokens, so attention is a small share; it pays off at story-studio's 1024×768).
- CUDA Graph (October): GPU-bound, no gain. SageAttention3 (11/04): 4–5% faster, large quality loss.
- pi-H3 / DWD (15.7): unusable for speech chunks until a ref2va variant appears. Untested for idle (fl2va); combined
  with 4 it would make GPU1's idle generation even lighter.

#### Upstream watch (re-evaluate first when they land)
- pi-H3 ref2va support (2 steps + no decode = roughly 4× on speech chunks).
- New ref2v distills from lightx2v / Pika (a stable 3-step).
- comfy-kitchen INT8 attention in diffusers proper (#15448, +8–15%).

### 15.11 NVFP4 for the H3 transformer (take-away 1 of 15.8) — measured on GPU0, **adoption candidate with QKV kept in W4A8** (2026-12-06)

Using comfy-kitchen 0.2.37's bundled `quantize_nvfp4` / `scaled_mm_nvfp4` (cuBLASLt, sm_120), the 300 linears
(50 blocks × 6) of the pruned transformer_ref were moved to NVFP4. Implementation in diffusers-movie-server
`backends/minimax-h3/core/pruned.py` (uncommitted): `CKNVFP4Linear` shaped like `CKW4A8Linear` (weights `wq` uint8
[N,K/2] + `wbs` e4m3 [N,K/16] + `ws` fp32; activations quantized per forward with a per-tensor amax, rows padded to a
multiple of 16), quant spec `H3_PRUNED_QUANT=ck-nvfp4`, mix controls `H3_NVFP4_KEEP_W4A8_BLOCKS` ("30-49") and
`H3_NVFP4_KEEP_W4A8_LAYERS` ("attn.to_q,attn.to_k,attn.to_v"); the `H3_REF_PINNED` gate now also accepts ck-nvfp4.
The prequant cache (`transformer_ref_pruned_ck_nvfp4`, 12.5 GB, save 8.5 s / reload 6.2 s) round-trips with
bit-identical output. No Rust needed.

Same conditions as 15.5.1 (GPU0 = RTX PRO 5000 alone, 352×640, 7.29 s, 4 steps, three identical seeds). Baseline is
15.10's `H3_BLOCK_COMPILE=1 + H3_LORA_FUSE=2` (W4A8). Quality metrics are 3-seed means; "stalls" = frames whose
adjacent-frame difference is below 0.5× the 5-frame local median (same metric as 11/04).

| Config | Denoise | Per clip | Sharpness | Mouth motion | Stalls | Same-seed PSNR vs baseline | Verdict |
|---|---|---|---|---|---|---|---|
| W4A8 + compile (baseline) | 9.4 s | 16.7 s | 168 | 4.6 | 0.7 | — | |
| NVFP4 all layers | **7.85 s (−17%)** | 15.1 s | 155 | 3.9 | 4.0 | 15 dB | Framing pulls back, softer, less motion (matches Suzuki's "pure NVFP4 jitters") |
| NVFP4, blocks 40–49 in W4A8 | 8.1 s (−14%) | 15.5 s | 178 | 3.7 | 4.7 | 15 dB | Sharp but less motion, more stalls |
| NVFP4, blocks 30–49 in W4A8 | 8.4 s (−11%) | 15.7 s | 175 | 4.4 | 2.7 | 20 dB | Close to baseline |
| **NVFP4, only attn.to_q/k/v in W4A8 (all blocks)** | **8.3 s (−12%)** | 15.6 s | 164 | 4.3 | 1.3 | 17 dB | **Sharpness, motion and stalls on par with baseline. Adoption candidate** |

- Reading: the precision-sensitive part is the **attention Q/K/V projections**, not the late blocks. The FFN (fc1/fc2,
  about 60% of linear time) tolerates NVFP4. The QKV-kept mix has 150 NVFP4 / 150 W4A8 layers and keeps 80% of the
  all-NVFP4 speedup.
- Cumulative: current (10.7 s) → compile+FUSE (9.4 s) → NVFP4 with QKV kept (8.3 s) = **denoise −22%, per clip
  18.1 → 15.6 s**. Still short of the 7.29 s clip on a single GPU0, but two-GPU cadence goes from 10.7+α to 8.3+α.
- Microbench (M=13801, incl. activation quantization): fc1 11.2→6.5 ms, fc2 6.7→3.7 ms, qkv 6.5→3.7 ms, to_q
  2.4→1.4 ms (1.7–1.9× over W4A8). The generation gain stops at −17% because linears are about half a step; the rest
  is attention (sage) and elementwise work.
- Unverified: lip-sync by eye (mouth shapes on the 3-seed frame sheets match the baseline), long-run stability in a
  real conversation, and the idle side (fl2va = base transformer) is not covered (the base is Kijai's W4A8 conversion;
  NVFP4 there needs the ~40 GB bf16 base again).
- How to adopt: the gateway passes every `H3_`-prefixed override, so r-n-v can send `H3_PRUNED_QUANT=ck-nvfp4`,
  `H3_NVFP4_KEEP_W4A8_LAYERS=attn.to_q,attn.to_k,attn.to_v`, `H3_BLOCK_COMPILE=1`, `H3_LORA_FUSE=2`, or bake them into
  a `dual-realtime-ref2va-32gb` derivative preset. First start quantizes from bf16 (22 s) and saves the cache; 6 s after.
  VRAM peak 22.5 GB, same as W4A8.

### 15.12 Stacking measurements (2026-12-06): few-step, lower resolution and light decode on the NVFP4 base

Base = 15.11's NVFP4 (QKV kept in W4A8) + `H3_BLOCK_COMPILE=1` + `H3_LORA_FUSE=2`. GPU0 alone, 7.29 s clips, three
identical seeds; quality columns are 3-seed means. Rows at a different resolution cannot be compared by PSNR, and
sharpness depends on resolution (reference only). Materials in diffusers-server
`dev_notes/fewstep-lora-gpu0-20261206/combos/`.

| Config | Res. | Steps | Denoise | Decode | Per clip | Sharpness | Mouth motion | Stalls | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| W4A8 + compile (baseline) | 352×640 | 4 | 9.4 s | 4.5 s | 16.7 s | 168 | 4.6 | 0.7 | |
| Base (NVFP4, QKV kept) | 352×640 | 4 | 8.3 s | 4.4 s | 15.6 s | 164 | 4.3 | 1.3 | Same quality |
| **C2: base + current lightx2v LoRA at 3 steps** | 352×640 | 3 | **5.3 s** | 4.4 s | **12.6 s** | 160 | 4.2 | 3.3 | Framing and sharpness as baseline; mouth opens a little less, slightly more stalls |
| C1: base + Pika 2-step LoRA at 3 steps | 352×640 | 3 | 5.7 s | 4.4 s | 13.0 s | 124 | 5.6 | 2.3 | Zoomed, soft, large mouth motion |
| C3: pure NVFP4 + Pika 3 steps | 352×640 | 3 | 5.4 s | 4.4 s | 12.7 s | 121 | 4.7 | 0.7 | Same; even the fastest side does not beat C2 |
| C8: C2 + LightVAE Lite decode | 352×640 | 3 | 5.3 s | **2.3 s** | 10.5 s | 82 | 4.1 | 0.3 | Eye/mouth outlines soft (as in 15.2.1) |
| **C7: C2 + 320×576** | 320×576 | 3 | **4.3 s** | 4.3 s | 11.3 s | 181* | 4.7 | 4.0 | Face holds, mouth moves; needs display upscaling |
| C9: C7 + Lite decode | 320×576 | 3 | 4.3 s | 2.2 s | **9.2 s** | 87* | 4.5 | 0.7 | Fastest usable single-GPU point, but soft |
| C4: C1 + Lite | 352×640 | 3 | 5.6 s | 2.3 s | 10.8 s | 62 | 5.8 | 1.0 | Very soft |
| C5: C1 + 320×576 | 320×576 | 3 | 4.6 s | 4.3 s | 11.7 s | 125* | 5.3 | 1.0 | Zoomed |
| C6: C1 + 320×448 | 320×448 | 3 | 3.7 s | 2.9 s | 8.9 s | 147* | 4.8 | 1.7 | **Mouth breaks at 5.0 s** (danger zone) |

(*) Different resolution, not directly comparable with the baseline.

- Reading: "3 steps" works with the current lightx2v 8-step LoRA too (2 steps breaks) and keeps framing more stable
  than the Pika family. The −36% from fewer steps exceeds NVFP4's −12%, and the two stack independently
  (base 8.3 → C2 5.3 s).
- Quality cost order: 3 steps (mouth opens a little less, slightly more stalls) < 320×576 (display upscaling) <
  Lite decode (soft outlines) < Pika family (framing changes). 320×448 broke with Pika, so avoid it with few steps.
- Real-time outlook (7.29 s clips): a single GPU0 does not get there even at C9 (9.2 s, 1.26×). In the **two-GPU
  layout** (decode on GPU1) cadence ≈ denoise + ~2.9 s (TE 1.0 + audio encode, mux, etc.): C2 ≈ 8.2 s, C7 ≈ 7.2 s =
  **real time at 320×576**. Adding the prompt-embedding cache of 15.10-2 (−1.0 s) brings **C2 at 352×640 to about
  7.2 s** as well.
- Recommended tiers: quality first = base (15.11); speed first = C2 (3 steps); for a single GPU, trade quality in the
  order C7 → C9. Mouth motion by eye in real conversation and long-run stability remain unverified for all.

### 15.13 A/B on the spoken line in the prompt (2026-12-06) — dropping it does not change mouth motion

Premise check: the driving audio is encoded by the audio VAE and injected as condition rows via vocal_lock; **the TE
(Qwen3-VL) never sees audio**. Its input is the reference image (already prefix-cached) plus the prompt text. The
0.9–1.0 s TE per clip is paid because the trailing `She says: <d>spoken text</d>` changes per chunk. Without the
line the prompt is identical within a turn, so the embedding can be cached regardless of the audio.

Using r-n-v's real prompt (`_prompt_h3`, action=low, scene "a calm, clean studio background"), with the probe
audio's transcript (faster-whisper: "こんにちは！音声合成の世界へようこそ！" ×2.1) inside `<d>…</d>` versus no line,
three identical seeds, GPU0 alone, 352×640, 7.29 s. Materials in `dev_notes/fewstep-lora-gpu0-20261206/prompt-text-ab/`.

| Config | Steps | Denoise | PSNR with/without | Sharpness (with → without) | Mouth-region motion | Mouth-opening series correlation |
|---|---|---|---|---|---|---|
| W4A8 + compile | 4 | 9.6 s | 22.0 dB | 215 → 208 | 7.37 → 7.23 | 0.79 / 0.94 / 0.38 |
| NVFP4 + 3 steps | 3 | 5.4 s | 23.0 dB | 209 → 199 | 7.73 → 7.42 | 0.81 / 0.82 / 0.74 |

- Same-seed PSNR of 22–23 dB is a much closer trajectory than quantization or step changes (14–17 dB). Sharpness
  and mouth motion differ by 2–4%, within seed jitter. Mouth-opening time series correlate ≥0.74 in 5 of 6 clips.
  The frame sheets show no visible difference.
- Conclusion: **the line contributes almost nothing to lip-sync** (the mouth follows the audio latents). Dropping it
  and encoding the prompt once per turn is viable. The stall count moved 3.3 → 7.3 at 4 steps but 8.0 → 8.3 at
  3 steps, inconclusive with three seeds (watch in real conversation).
- Next: cache prompt_embeds in the backend keyed by reference key + prompt string, and drop the `spoken_text` line
  in r-n-v's `_prompt_h3`. Gain −1.0 s per clip (two-GPU cadence for C2: 8.2 → 7.2 s).

### 15.14 Prompt-embedding cache implemented and measured (2026-12-06) — −1.0 s per clip, bit-identical output

- Backend (diffusers-movie-server `core/runner.py`, uncommitted): `H3_PROMPT_EMBEDS_CACHE` (default 1). For ref2va,
  prompt_embeds / text_token_tags are kept in an LRU of 4 (~42 MB each, on the compute GPU) keyed by reference-image
  pixels + reference kinds/order + prompt string + device/dtype + TE object id. On a hit the TE is not run at all (the
  `_te_attached` window is skipped). Audio is not part of the key (it never reaches the TE). Not used with video
  references; cleared on `unload_all`; a TE reload invalidates via the id.
- r-n-v (`app/config.py` / `app/orchestrator.py`): `H3_PROMPT_SPOKEN_TEXT` (default 1 = keep the line as before).
  With 0 the `She says: <d>…</d>` line is dropped, so the prompt is identical within a turn and the cache hits
  (15.13 showed no change in mouth motion). 80 tests pass.
- Measured (GPU0 alone, 352×640, 7.29 s, same prompt, three identical seeds):

  | Config | text_encode | Per clip | Output |
  |---|---|---|---|
  | W4A8 + compile, cache OFF | 1.00 s | 16.7 s | baseline |
  | same, cache ON (hit) | **0.00 s** | **15.7 s** | **bit-identical on all 3 seeds** |
  | NVFP4 (QKV kept) + 3 steps + cache ON | 0.00 s | **11.6 s** | |

- Cumulative (GPU0 alone, 352×640): current 18.1 s → compile+FUSE 16.7 → NVFP4 15.6 → 3 steps 12.6 → cache 11.6 s
  (**−36%**). Two-GPU cadence estimate "denoise 5.3 + ~1.9 s remainder (audio encode, mux, etc.)" ≈ 7.2 s, i.e.
  **a 352×640, 7.29 s clip within real time on the RTX PRO 5000**. Next: measure the two-GPU layout and eyeball a
  real conversation.
- Operational note: the first chunk (low-res, 56 f) hits from the second clip on if its prompt is the same; a change
  of `turn_video_instruction` between turns costs one miss (1.0 s).

### 15.15 Two-GPU cadence measured (2026-12-06) — GPU1 (RTX 4000 SFF) is decode-bound; single-GPU overlap is 9–11 s/clip

Config: NVFP4 (QKV kept) + compile + FUSE + **3 steps** + embedding cache + r-n-v's real prompt (no spoken line),
352×640, 7.29 s, overlapped-submission probe (`dev_notes/fewstep-lora-gpu0-20261206/dual-cadence/cadence.py`).
Denoise is 5.3–5.4 s in every layout (6.2–6.5 s when GPU0 is shared with decode).

| Layout | Decode on | Decode VAE | Decode/clip | Cadence (late mean) | 10-clip throughput | Verdict |
|---|---|---|---|---|---|---|
| Two GPUs (GPU0 denoise / GPU1 decode) | RTX 4000 SFF | light, 26 layers | **14.5–15.4 s** | 15.2 s | — | Fully decode-bound |
| Two GPUs | RTX 4000 SFF | LightVAE Lite, 12 layers | 7.1–7.9 s | **7.77 s (1.07×)** | 69.7 s / 8 clips | Best available, but Lite quality (15.2.1) |
| Single GPU0, overlapped | GPU0 | light | 4.5 s (alone) – 22 s (queued) | — | **10.9 s/clip** | Denoise stretches to 6.2–6.5 s |
| Single GPU0, overlapped | GPU0 | Lite | 2.4 s (alone) | — | **9.0 s/clip** | Same |

- Reading: the RTX 4000 SFF (70 W, 6144 cores) is about 1/3.4 the speed of the RTX PRO 5000 and takes 15 s for a
  352×640 light decode. October's "an 8 GB-class GPU1 is enough" assumed a fast GPU1 (the PRO 5000 was GPU1 then).
  On this machine the two-GPU layout only protects GPU0's denoise from decode; cadence is set by GPU1's decode speed.
- Single-GPU overlap makes decode and denoise contend, stretching denoise by 20%: effectively 9–11 s/clip (1.2–1.5×).
- Two routes to real time (7.29 s): (a) put a **decoder with official-level quality and ~3× light's speed** on GPU1 —
  Sol-H3-VAE (NVIDIA, 15.3; `engine="ref"` needs no extra deps; VRAM should fit 20 GB at 352×640). With GPU1 decode
  ~5 s, cadence ≈ denoise 5.3 + 1.9 ≈ 7.2 s. **Not measured in this session: fetching the 6.5 GB weights plus bundled
  code and running it was stopped by auto-mode's safety check** (if the user fetches it, the same probe applies).
  (b) 320×576 + Lite on GPU1 for cadence ≈ 6.5 s, accepting Lite quality.
- Idle (fl2va) generation is not included; running idle on GPU0 during conversation needs extra headroom.

### 15.16 Two-GPU layout with Sol-H3-VAE on GPU1 (2026-12-06) — cadence 7.41 s (1.02×) at 320×576, light-level quality

- Fetch and standalone bench (GPU1 = RTX 4000 SFF, `engine="ref"` = no extra deps, internal autocast bf16, resident
  6.47 GB): 352×640, 175 f 7.31 s (peak 15.3 GB) / 320×576, 175 f 6.34 s (14.1 GB) / 320×576, 56 f (first chunk)
  2.08 s (9.1 GB). The fast engine (Triton + FlashAttention-4) is unavailable because GPU1 is Ada (sm_89). Casting the
  weights to bf16 breaks fp32-only layers (and gains nothing: compute is already bf16).
- Integration (diffusers-movie-server `core/runner.py`, uncommitted): `H3_DECODE_VAE=sol`. A `_SolDecodeVAE` adapter
  mimics the standard VAE's `.config` / `.decode(x, return_dict=False)` so the deferred decode path is untouched
  (re-normalizes the de-normalized input latent to (1,T,24,H,W) and returns Sol's ImageNet-normalized (1,3,F,H,W)
  as fp16).
- Two-GPU cadence (NVFP4 QKV-kept + compile + FUSE + 3 steps + embedding cache + no spoken line, 8 overlapped clips):

  | Res. | GPU1 decode VAE | Decode/clip (excl. lock wait) | Cadence | × real time | Same-latent quality vs light |
  |---|---|---|---|---|---|
  | 352×640 | light, 26 layers | 14.5–15.4 s | 15.2 s | 2.09 | baseline (sharpness 200) |
  | 352×640 | LightVAE Lite | 7.1–7.9 s | 7.77 s | 1.07 | PSNR 32 dB, sharpness **83** (halved) |
  | 352×640 | **Sol-H3-VAE** | 8.0–8.7 s | 8.57 s | 1.18 | PSNR 34 dB, sharpness **182–193** (−5–9%) |
  | **320×576** | **Sol-H3-VAE** | 7.0–7.5 s | **7.41 s** | **1.02** | (same trend) |

- Reading: Sol matches Lite's speed with nearly light-level quality (same latent: PSNR 34 dB, sharpness −5–9%).
  GPU1's 8.6 s cycle = Sol itself ~7.3 s + host-staged latent transfer 0.59 s + uint8 conversion 0.36 s + audio VAE
  decode on GPU1. GPU0's denoise (5.3–5.4 s; 4.4 s at 320×576) has slack = **entirely GPU1-bound**.
- Remaining cuts on GPU1 (all small to implement): (1) run the audio VAE decode on GPU0, (2) pin the latent transfer,
  (3) use Sol's `decode_rgb_uint8` to produce uint8 on the GPU and skip fp16→CPU→float→postprocess. Expected −0.8 to
  −1.2 s per clip: cadence ~7.5 s at 352×640 and ~6.4 s at 320×576 (real time with margin).
- Recommended two-GPU setup on this machine (RTX PRO 5000 + RTX 4000 SFF): `H3_DECODE_VAE=sol` plus the GPU0 config
  above, at 320×576 (real time) or 352×640 (1.18×, quality first).

### 15.17 Single-GPU0 overlap with Sol, and one more step down in frame size (2026-12-06) — **real time at 320×576 on one GPU**

Same GPU0 config as 15.16 (NVFP4 QKV-kept + compile + FUSE + 3 steps + embedding cache + no spoken line). Single-GPU
keeps decode on GPU0 with `H3_DECODE_STREAM=1`, overlapped with denoise (10 overlapped clips).

| Layout | Res. | Denoise | Decode (Sol) | 10-clip throughput | Cadence (late mean) | × real time |
|---|---|---|---|---|---|---|
| **GPU0 alone + Sol** | 352×640 | 5.4–5.6 s | 2.5–3.7 s | 8.6 s/clip | 8.32 s | 1.14 |
| **GPU0 alone + Sol** | **320×576** | 4.5 s | 2.3 s | **7.2 s/clip** | **7.01 s** | **0.96** |
| **GPU0 alone + Sol** | 320×448 | 3.5 s | 1.9 s | 5.7 s/clip | 5.52 s | 0.76 |
| Two GPUs (Sol on GPU1) | 320×448 | 3.4 s | 5.6–6.0 s | 6.6 s/clip | 5.95 s | 0.82 |
| (ref. 15.16) Two GPUs (Sol on GPU1) | 320×576 | 4.4 s | 7.0–7.5 s | — | 7.41 s | 1.02 |

- Reading: Sol on the RTX PRO 5000 decodes 352×640 in 2.5 s (light 4.4 s; Sol on GPU1 7.3 s), and sharing the GPU
  stretches denoise only 5.3 → 5.5 s. **On this machine a single GPU0 beats offloading decode to GPU1** (GPU1 is
  1/3.4 the speed); the two-GPU layout wins only at 320×448, and barely.
- Quality (3-seed mean, Sol decode): sharpness 186 / 204 / 194 at 352×640 / 320×576 / 320×448 (resolution-dependent,
  reference only), motion 3.3 across the board, stalls 6–9 (same level as 15.13's no-line prompt). Face and mouth hold
  at 320×448 on the frame sheet (15.12's C6 broke because of the Pika LoRA).
- Conclusion: **a 320×576, 7.29 s clip runs in real time (0.96×) on the RTX PRO 5000 alone**. 352×640 is 1.14×; since
  decode is already 2.5 s, getting it to real time needs the denoise side (5.5 → ≤4.8 s). 320×448 at 0.76× leaves
  headroom for idle generation alongside.
- Recommendation (this machine): `H3_DECODE_VAE=sol` + `H3_DECODE_STREAM=1` (no `H3_DECODE_DEVICE`), 320×576. Use
  GPU1 for the TE or idle generation instead (15.10-4).

### 15.18 Shaving the last second on GPU0 alone (2026-12-06) — uint8 on the GPU, Sol fast engine 2.6× faster

GPU1 unused. Relative to 15.17's single-GPU 320×576 (cadence 7.01 s).

- **Serial timeline (320×576, from the second clip)**: entry 0.18 s / denoise 4.33 s / post-denoise sync 0.46 s /
  decode (Sol ref) 2.08 s / post-processing (uint8 0.18, mux, write) 1.09 s = 8.14 s. Overlapped cadence 7.0 s ≈
  denoise + decode + sync = **GPU0 occupancy**, so that is what to cut (CPU post-processing is already hidden).
- **uint8 on the GPU (`H3_SOL_UINT8=1`, implemented, uncommitted)**: uses Sol's `decode_rgb_uint8`, skipping the fp16
  cast, the 236 MB transfer and the CPU de-normalize/clamp/round. Decode 2.3 → 2.0 s, uint8 0.3 → 0 s. Cadence
  352×640 8.32 → 8.15 s, **320×576 7.01 → 6.94 s (0.95×)**. Only rounding differs (PSNR 38 dB vs the fp16 path).
- **Sol fast engine (FlashAttention-4 CuTe + QuACK + cutlass-dsl)**: verified on GPU0 (sm_120) in a separate venv
  (`diffusers-movie-server/scratchpad/venv-solfast`: torch 2.9.0+cu128, `flash-attn-4` 4.0.0b42 (--pre),
  `quack-kernels` 0.6.5, `nvidia-cutlass-dsl` 4.9.0; diffusers resolved by appending the production venv's
  site-packages to sys.path).

  | Shape | ref | **fast** | Engine resident | Build (first / later) |
  |---|---|---|---|---|
  | 352×640, 175 f | 2.5 s | **0.96 s** | +7.9 GB | — |
  | 320×576, 175 f | 2.3 s | **0.76 s** | +7.0 GB | 2.5 s / 0.8 s |
  | 320×576, 124 f | — | 0.53 s | +5.9 GB | 0.5 s |
  | 320×576, 56 f (first chunk) | — | 0.23 s | +4.4 GB | 0.2 s |

  Speed is the same with or without CUDA graphs (cuda_graph=False is fine). Each (T,H,W) engine keeps 4–8 GB
  resident, so `max_engines=1` (rebuild on shape change, 0.2–0.8 s) or 2 (first chunk + steady) is realistic. r-n-v
  chunk lengths vary (T on the 17n+5 grid), so a 0.5–0.8 s rebuild lands on every shape switch; avoid by pre-warming
  at startup or by padding latents to a fixed length with edge replication (untested).
- Estimate: decode 2.0 → 0.8 s gives **cadence ≈ 5.8 s (0.80×) at 320×576 and ≈ 7.0 s (0.96× = real time) at
  352×640**.
- **Unfinished**: installing the three packages into the production venv (dry-run: additions only, no upgrades or
  removals) was stopped by auto-mode's safety check. Options: (a) install into the production venv and add
  `H3_SOL_ENGINE=fast` to `_SolDecodeVAE` (minimal), or (b) a separate-venv decode service as in October's
  fastvae_service (process isolation, 4.5 MB latents round-trip).

### 15.19 Sol fast engine integrated into the production backend (2026-12-06) — **352×640 in real time (0.99×) on GPU0 alone, 320×576 at 0.80×**

- Setup: added `nvidia-cutlass-dsl` 4.9.0 / `quack-kernels` 0.6.5 / `flash-attn-4` 4.0.0b42 (--pre) to the production
  venv (no upgrades or removals of existing packages; imports verified). `_SolDecodeVAE` gained `H3_SOL_ENGINE=fast`,
  `H3_SOL_MAX_ENGINES` (default 2), `H3_SOL_CUDA_GRAPH` (default 0), `H3_SOL_PAD_T` (fixed-length padding) and
  `H3_SOL_PREWARM` (build at startup) (uncommitted).
- Single-GPU cadence (10 overlapped clips, NVFP4 QKV-kept + compile + FUSE + 3 steps + embedding cache + no spoken
  line + uint8 on GPU):

  | Res. | Denoise | Decode (fast) | Cadence | × real time | vs 15.17 (ref) |
  |---|---|---|---|---|---|
  | **352×640** | 5.5 s | 1.1–1.3 s | **7.20 s** | **0.99** | 8.32 → 7.20 |
  | **320×576** | 4.4 s | 1.0 s | **5.85 s** | **0.80** | 7.01 → 5.85 |

- Shape-switch problem: without padding, the first build of an unseen shape (T=37, 124 f) took **33.7 s** (JIT).
  With `H3_SOL_PAD_T=52` the decode input is padded to 52 latents by replicating the last block, and every chunk
  decodes in 0.88–0.90 s (short chunks go 0.64 → 0.9 s, but zero rebuilds). Quality vs unpadded: PSNR 37.5 dB
  (last 16 frames 36.1 dB), rounding-level. Denoise and vocal_lock are untouched (decode input only).
- Startup prewarm `H3_SOL_PREWARM=52x36x20,52x32x18` (latent dims of steady 320×576 and first-chunk 288×512) gives zero
  builds during conversation (first 56 f chunk 0.69 s, 4.46 s / 7.29 s chunks 0.88–0.90 s). Note: the startup preload
  runs under inference_mode, so the prewarm must switch back with `inference_mode(False)` (otherwise later decodes
  fail on in-place updates). Two engines add ~11 GB resident (GPU0 peak ~31 GB → ~42 GB total, within 48 GB).
- Recommended env on this machine (passed as gateway H3 overrides):
  `H3_PRUNED_QUANT=ck-nvfp4 H3_NVFP4_KEEP_W4A8_LAYERS=attn.to_q,attn.to_k,attn.to_v H3_BLOCK_COMPILE=1 H3_LORA_FUSE=2`
  `H3_PROMPT_EMBEDS_CACHE=1 H3_DECODE_STREAM=1 H3_DECODE_VAE=sol H3_SOL_ENGINE=fast H3_SOL_UINT8=1 H3_SOL_PAD_T=52`
  `H3_SOL_PREWARM=<steady and first-chunk latent dims>`, r-n-v `H3_PROMPT_SPOKEN_TEXT=0`, 3 steps, no `H3_DECODE_DEVICE`.
- What the "0.46 s sync after denoise" is (follow-up 2026-12-06, sync marks added only under `H3_TIMELINE=1`):
  `denoise_end(cpu)` → `denoise_end(gpu)` is 0.46 s (320×576) / 0.58 s (352×640), and `after_denoise_step` takes
  0.000 s on the GPU. It is **the GPU still finishing the last denoise step after the CPU has finished enqueueing**,
  not unpatchify or any extra work. The reported `denoise_time_s` undercounts real GPU time by about 10% (real denoise
  4.8 s at 320×576, 5.9 s at 352×640). It is part of denoise, not a separate cut; the only way down is a faster
  denoise. One small remaining gain: let the next request's CPU-side entry (reference normalize, key hashing, 0.18 s)
  run during this lag (today it waits because the lock is released only after the GPU sync).
- Cumulative (352×640, GPU0 alone): 18.1 s per clip serial today → cadence 7.20 s. Real time on a single RTX PRO 5000
  with H3 (ref2va + TTS lip-sync), matching August's LTX result. Remaining: eyeballing a real conversation, coexisting
  idle (fl2va) generation, and tying prewarm dims to r-n-v's profiles.

### 15.20 Step-count semantics, and the 4-step LoRA as a candidate (2026-12-06)

- **In diffusers' H3, `num_inference_steps=N` means N-1 model evaluations** (grid linspace(1,0,N) mapped by the shift;
  the terminal 0 is not evaluated, as the scheduler docstring states). One evaluation at 352×640 with NVFP4 is 3.05 s
  (PRO 5000, power-capped at 300 W, constant across steps). Our "3 steps" were 2 evaluations, "4" were 3, "8" were 7;
  the 8-step LoRA was never run at its trained 8 evaluations (needs N=9). 15.5.1's "2 steps break" was 1 evaluation.
- Added `sigma_grid` to the backend (a ref2va form field: descending pre-shift noise levels) to set the grid directly
  (`set_request_sigma_grid`, a thread-local override of the scheduler's `set_timesteps`; uncommitted).
- 352×640, same seed (face flicker = temporal change of high-frequency detail in the face, lower is calmer): 8-step LoRA
  at 8 evals 17.2 / 8-step at 3 evals (even) 19.9 / 2 evals (current) 19.9 / 8-step at 2 evals with grid (1, .125) 17.6 /
  Pika 2-eval LoRA 15.5 / **4-step LoRA (lightx2v ref2v 4step v1.0 768p): 4 evals 12.2, 3 evals 12.7, 2 evals 14.1–14.6**.
  **Using a LoRA distilled for the evaluation count matters more than re-picking the grid.**
- Caveat: the 4-step LoRA follows the prompt strongly. r-n-v's default "Scene direction: a calm, clean studio background"
  turned the background plain and even removed the cardigan on one seed. "Keep the exact background, lighting and
  clothing of the reference image." plus a shot-size phrase keeps background and clothing, but on 2 of 3 seeds the face
  still zooms in (face-height ratio 0.39–0.41 vs 0.28–0.33 for the 8-step LoRA). Mouth/audio correlation 0.29–0.34
  (8-step 0.36–0.39) and slightly smaller peak opening.
- Follow-up (margin and strength, 2 evals, 352×640, 3 seeds, keep-background-and-clothing + shot prompt): face-height
  ratio (seeds 9600/9601/9602), then 3-seed means of face flicker, stalls, mouth/audio correlation.
  8-step (current) 0.32/0.33/0.28, 16.1, 5.0, 0.37 / 4-step strength 1.0 0.34/0.41/0.39, 14.2, 3.3, 0.33 /
  1.0 + margin (subject 85%) 0.31/0.39/0.37, 13.9, 1.7, 0.34 / 1.0 + margin 75% 0.31/0.38/0.36, 13.5, 3.0, 0.34 /
  strength 0.8 (scale 0.0625×0.8 = 0.05) 0.33/0.40/0.28, 13.6, 3.7, 0.34 / **0.8 + margin 85% 0.30/0.39/0.28, 13.1, 2.7, 0.36**.
  The margin replicates and blurs the reference's edge pixels outward with a feathered seam (reusing an enlarged
  background leaves a ghost head at the top). 0.8 + margin 85% is closest to the 8-step LoRA in framing and mouth
  motion with the least roughness; only seed 9601 zooms in under every setting (0.38–0.41).
- Position: for PRO 5000 real time (2 evals) the 4-step LoRA at 2 evals; for PRO 6000, 3 evals. Open: taming the zoom
  (reference margin, LoRA strength, prompt) and checking mouth opening. r-n-v must change its default Scene direction
  to "keep the reference background and clothing".
- Addendum (2026-12-09): re-evaluated the effect of the step-count semantics on other presets (96gb-int8 / 32GB tier / h3-fast-server) by sweeping the step count. Time is proportional to the evaluation count; the image differs in crispness and amount of motion but not in composition, and the LoRA choice matters more (4-step v1.0 invents background outside the reference on 16:9). The backend response now carries `num_evals`; the rationale is consolidated in diffusers-movie-server `docs/h3-preset-guide-20261209.md` §5.

### 15.21 Matching idle and speech framing (2026-12-06)

- Idle (loop fl2va) uses the registered image cover-cropped to the canvas as its endpoints, so its framing is the image
  itself. Speech (ref2va) re-frames, and for "H3ゆずき" the face comes out smaller (face-height ratio: idle 0.427 / speech
  0.32–0.36, 6-seed mean 0.339).
- Fix: crop the speech reference toward the face (r-n-v session settings `h3_reference_zoom` / `h3_reference_zoom_y`,
  saved in the character preset; >1 crops, <1 adds margin, 1.0 off). 6-seed measurements (mean face-height ratio, mean
  center y; target 0.427, 0.425): 1.0 0.339, 0.442 / 1.08 low 0.390, 0.421 / 1.2 low (y 0.75) 0.410, 0.401 / 1.3 low
  0.438, 0.385 / 1.25 center (0.5) 0.422, 0.428 / **1.3 at 0.45: 0.433, 0.432**.
- Pitfall: cropping off the bottom of the reference changes the clothing. "H3ゆずき" shows the blouse bow only at the
  very bottom edge, and at 1.3/0.45 the speech neckline became a crew neck. A lower window (0.75) keeps the V-neck. As a
  compromise of framing and clothing, **1.2 / 0.75** was adopted (real turn: face-height 0.36–0.39, center y 0.39–0.40,
  up from 0.29–0.36 before, V-neck kept).
- The right values depend on the registered image's framing, so measure per character (compare idle vs speech face size
  and position with insightface).

### 15.22 32GB target (1): moving the Sol fp32 model off the GPU (2026-12-06)

- Current breakdown (352x640, `realtime-ref2va-lx4-48gb`): Sol fp32 model 6.5GB, two Sol fast engines 11.4GB, TE residue etc. ~6GB,
  transformer 14GB (ref NVFP4 <-> base W4A8 swap), VAE encode and activations +3-6GB. Peak 40.4GB. An RTX 5090 (32GB, ~30GB usable)
  needs 10GB+ less. Planned order: Sol (offload the model -> share weights between engines -> a single shape) -> measure allocator
  holes -> VAE encode window -> TE residue.
- The fast engine copies its weights to bf16 at build time and never reads the model weights during inference, so after prewarm the
  model is moved to CPU (`H3_SOL_REF_OFFLOAD=1`). It is moved back to the GPU only for the ref-engine path (T > PAD_T, unbuilt shapes).
- Measured (10 s clip, 243 frames, 352x640, 3 steps, one Sol engine, alternating A/B, 4 clips each): peak 35.64 -> **29.17GB (-6.47GB)**,
  denoise 7.95-8.15s -> 8.01-8.17s, decode 1.50-1.55s -> 1.51-1.55s (no change). Output frames are bit-identical. The ref-engine path
  (11.5 s, T=82 > PAD_T 72) takes 6.3s including the transfer. Adopted in preset `realtime-ref2va-lx4-48gb`.
- Reference: a 10 s clip (10.125s) takes 12.4s on the PRO 5000 (denoise 8.0, decode 1.5, mp4 encode 1.8).

### 15.23 10 s sample on the RTX PRO 6000 (2026-12-07)

- The dev machine is now an RTX PRO 6000 Blackwell (96GB, 600W) + RTX PRO 4000 Blackwell (24GB, unused for now). Same setup as 15.22
  (`realtime-ref2va-lx4-48gb`, 352x640, 3 steps, one Sol engine 72x40x22, `H3_SOL_REF_OFFLOAD=1`), four 10 s clips (243 frames).
- Result: total **6.89-6.99s (0.69x real time)**, denoise 4.36-4.42s (evaluations 2.40 + 1.96s), Sol decode 0.81-0.83s,
  mp4 encode 1.14-1.17s, peak 29.17GB. The GPU part is 1.83x the PRO 5000 (12.3-12.6s). Under load: 2.50GHz, 598W (at the 600W cap), 65C.
- Faster than the earlier estimate (1.5-1.7x, 8.3-9.0s): the PRO 5000 dropped to 2.13GHz at its 300W cap, while the PRO 6000 runs
  188 SMs at 2.5GHz (close to the 2.0x SM x clock ratio).
- Headroom: 3 evaluations (4 steps) should take about 9.4s for a 10 s clip, still within real time.

### 15.24 Does quantization change the speech framing? (2026-12-07, RTX PRO 6000)

- Hypothesis: the speech (ref2va) face is smaller than idle because of NVFP4 (in 15.11 all-layer NVFP4 pulled the framing back).
- Setup: H3ゆずき `character-neutral.png` (no crop), the r-n-v keep-reference prompt (no spoken line), 352x640, 3 steps,
  4-step LoRA at 0.8, same 6.0s audio. Only the quantization changes, 4 seeds. Metric: insightface face-height ratio (idle 0.43).
- Result (face-height ratio for seeds 1004 / 9600 / 9601 / 9602, mean, denoise):
  W4A8 0.331 / 0.362 / 0.423 / 0.355, 0.368, 3.05s / NVFP4 + blocks 30-49 W4A8 0.331 / 0.362 / 0.424 / 0.351, 0.367, 2.91s /
  NVFP4 (QKV only W4A8, production) 0.327 / 0.353 / 0.419 / 0.346, 0.361, 2.80s. Same-seed W4A8 vs NVFP4: PSNR 26dB, same framing and pose.
- Reading: **the seed decides the framing, not the quantization** (differences < 0.01; production NVFP4 pulls back very slightly).
  The 15.11 pull-back was the rejected all-layer NVFP4. The idle/speech gap cannot be closed by changing the quantization.
- Lead: photoreal mode uses one seed for every chunk (the preset's video_seed = 1004), which happens to be the most pulled-back seed
  (0.33). Seed 9601 gives 0.42, about the idle value. Picking an idle-matching seed per character may align them without cropping
  (not yet checked whether a seed keeps its framing across other lines and lengths).
- Material: diffusers-server `dev_notes/framing-quant-20261207/`.

### 15.25 Does a seed keep its framing across lines and lengths? (2026-12-07, RTX PRO 6000)

- Same setup as 15.24 (production NVFP4, H3ゆずき, no crop), 5 lines x 4 seeds. Face-height ratio (idle 0.43):

| seed | L1 1.7s (2.3s clip) | L5 2.5s | L2 5.1s | L3 6.0s | L4 7.0s | range |
|---|---|---|---|---|---|---|
| 1004 (preset) | 0.304 | 0.335 | 0.321 | 0.327 | 0.310 | 0.30-0.34 (stable, pulled back) |
| 9600 | 0.339 | 0.367 | 0.357 | 0.353 | 0.371 | 0.34-0.37 (stable) |
| 9601 | 0.413 | 0.381 | 0.309 | 0.419 | 0.316 | 0.31-0.42 (unstable) |
| 9602 | 0.426 | 0.329 | 0.317 | 0.346 | 0.328 | 0.32-0.43 (unstable) |

- Reading: **picking an idle-matching seed does not work**. Close-ups do not repeat when the line or length changes (9601 / 9602).
  The stable seeds are all pulled back (0.30-0.37); ref2va settles on a wider framing than the reference (mean of 20 clips 0.35).
  A different length also changes the latent T, so the same seed yields different initial noise.
- Cropping the reference (15.21, 1.2 / 0.75 gives 0.36-0.39 in real turns) remains the correction for the systematic pull-back.
- Material: diffusers-server `dev_notes/framing-quant-20261207/` (seed_L*.mp4, framing_seeds.txt).

### 15.26 The pull-back comes from a reference/canvas aspect mismatch (2026-12-07, RTX PRO 6000)

- Question: earlier r-n-v (H3) never showed a noticeable pull-back. The original preset "H3ゆすき" used profile `h3-3x4-512x672`
  (aspect 0.762), the same as the speech reference `character-neutral.png` (780x1024 = 0.762). This week the profile became 352x640 (0.55).
- Measured (production NVFP4, 2 lines x 4 seeds, face-height ratio; the reference itself is 0.425, idle 0.43):
  - 352x640 + reference as is (current, 15.25): 0.30-0.42, mean 0.35 (varies by seed and line)
  - **512x672 + reference as is (the earlier setup)**: 0.426-0.437 (all 8)
  - **352x640 + reference trimmed horizontally to 352:640 (same cut as the idle anchor)**: 0.427-0.436 (all 8), center y 0.43-0.44
- Reading: ref2va reproduces the framing at the reference's aspect; when the canvas is taller it adds space above and below and the
  face shrinks. With matching aspects the framing follows the reference regardless of seed and line. The 15.21 zoom crop (1.2 / 0.75)
  approximated this by also cutting top and bottom, which lost clothing; a horizontal-only trim keeps the clothing as in idle (checked by eye).
- Fix: give the speech reference the same `crop_to_aspect` (cover crop to the canvas aspect) as the idle anchor; `h3_reference_zoom` can go back to 1.0.
- Material: diffusers-server `dev_notes/framing-quant-20261207/` (asp512_*.mp4, cover_*.mp4, framing_aspect.txt, aspect_cmp.png).

### 15.27 Why idle (fl2va) looks cleaner than speech (ref2va) (2026-12-07, RTX PRO 6000)

- Setup: H3ゆずき (reference trimmed to the canvas aspect, 15.26), 352x640, 6.0s, seeds 1004 / 9600 / 9601. Metrics: frame-to-frame
  change of high frequencies in the upper face (eyes/forehead, shimmer_eyes), the same in the top background strip (shimmer_bg), and
  the Laplacian variance of the upper face (detail). Range over 3 seeds:

| setup | shimmer_eyes | shimmer_bg | detail | denoise |
|---|---|---|---|---|
| A speech 3 steps (production) | 2.50-2.54 | 0.32-0.36 | 109-129 | 3.1s |
| B speech 4 steps | 2.38-2.50 | 0.28-0.31 | 101-127 | 4.8s |
| C speech 3 steps + standard VAE | 2.34-2.39 | 0.32-0.38 | 86-104 | 3.0s (decode 3.4s) |
| D silent ref2va 3 steps (mouth still) | 1.89-2.29 | 0.33-0.34 | 156-169 | 3.0s |
| E fl2va 3 steps | 0.52-0.60 | 0.15-0.16 | 78-82 | 3.0s |
| F fl2va 4 steps (production idle) | 0.56-0.64 | 0.13-0.15 | 78-80 | 4.6s |

  Quantization (15.24 material, reference not yet trimmed): W4A8 shimmer_eyes 2.07-2.47, shimmer_bg 0.19-0.20; production NVFP4 2.17-2.48, 0.31-0.33.
- Reading: **most of the gap is the mode (ref2va vs fl2va)**. Eye shimmer in ref2va is about 4x fl2va; steps (-4%), the standard VAE (-6%)
  and mouth motion (silent: -15-25%) do not come close. fl2va carries the endpoint image so details stay stable over time; ref2va redraws
  every frame from the reference, so details shimmer. Secondary: NVFP4 has about 60% more background shimmer than W4A8. fl2va at 3 or 4
  steps is the same (3 steps are enough for idle).
- Next candidates: back to W4A8 for speech (less background shimmer, +0.25s denoise on the PRO 6000), a light temporal denoise on the
  output, pinning the first frame in ref2va (outside training, untested).
- Material: diffusers-server `dev_notes/quality-split-20261207/` (side_by_side_A_D_F.mp4, quality.txt, quality.py).

### 15.28 Three remedies for speech roughness, measured (2026-12-07, RTX PRO 6000)

- Same setup as 15.27 A (production, seeds 1004 / 9600 / 9601). Mouth metrics: mean frame-to-frame change of the mouth area (lower 35% of
  the face box, sigma-2 blur; mouth_motion) and its correlation with the audio RMS (corr).

| remedy | shimmer_eyes | shimmer_bg | mouth_motion | corr | denoise |
|---|---|---|---|---|---|
| A production (NVFP4) | 2.50-2.54 | 0.32-0.36 | 4.18-4.45 | 0.38-0.43 | 3.05s |
| 1 W4A8 | 2.43-2.45 | 0.22-0.23 | 3.81-4.18 | 0.35-0.38 | 3.35s |
| 2 temporal denoise hqdn3d 0:0:4:4 | 2.29-2.31 | 0.22-0.24 | 3.99-4.21 | 0.37-0.42 | post |
| 2 same, hqdn3d 0:0:8:8 | 2.19-2.21 | 0.18-0.20 | 3.83-4.06 | 0.37-0.42 | post |
| 2 same, atadenoise | 2.40-2.44 | 0.28-0.30 | 4.00-4.27 | 0.37-0.42 | post |
| 3 first-frame pin (first_frame = idle anchor) | 2.51-2.59 | 0.33-0.35 | 4.21-4.31 | 0.39-0.41 | 3.03s |
| 1 + 3 | 2.36-2.45 | 0.23-0.24 | 4.00-4.25 | 0.35-0.39 | 3.40s |
| reference: fl2va idle | 0.52-0.64 | 0.13-0.16 | - | - | - |

- Reading: none comes near fl2va (eyes 0.6). Strongest on the eyes is strong hqdn3d (-12%, lip sync kept, motion -9%). Background:
  strong hqdn3d (-44%) and W4A8 (-33%). The first-frame pin does not change shimmer.
- Side effect of the pin: frame 0 matches the idle anchor (PSNR 37.5dB vs 25.5dB unpinned) and the start is smooth (frame 0->1 32dB), so it
  **removes the seam at the idle->speech switch**. Seed 1004 showed an eye-closing motion at frames 2-3. Framing unchanged (0.43).
- Implementation (experimental, uncommitted in diffusers-movie-server): `first_frame` (image) on `/api/ref2va`; runner
  `set_request_first_frame` / `_build_frame0_pin_latents` / `_apply_frame0_pin` / `_restore_frame0_pin` (same row freezing as vocal_lock).
- Quantization policy (2026-12-07, user decision): Blackwell (RTX PRO 6000 / 5090 etc.) stays on NVFP4 (QKV only W4A8). Switch to W4A8
  only when the GPU is not Blackwell (NVFP4 is Blackwell-only). W4A8 has 30% less background shimmer at +10% denoise.
- Material: diffusers-server `dev_notes/quality-split-20261207/` (side_by_side_1to3.mp4, mouth.py).

### 15.29 First-frame pin wired into r-n-v (2026-12-07)

- r-n-v: `H3_FIRST_FRAME_PIN=1` (default 0) pins the first frame of a turn's first speech chunk to the idle-loop (fl2va) endpoint image,
  the same `_h3_idle_endpoint` the idle loop uses (canvas crop of the registered image by default, the closed-mouth anchor with
  `H3_CLOSED_IDLE_ANCHOR`). `chunk_body(first_frame_id=...)` appends the asset third and sets `extra.first_frame_index = 2`. Not used when
  idle is silent_ref2va.
- gateway: `extra.first_frame_index` (ref2v only) sends that image asset to the backend as `first_frame` instead of a reference.
- Path check: one clip through r-n-v's client -> gateway -> backend; first frame vs endpoint image PSNR 37.6dB.
- Limits: idle->speech switches mid idle loop, so the breathing/blink-level difference from the endpoint remains. speech->idle (idle
  restarts at the endpoint) is not handled; pinning the last speech frame too might remove that seam.

### 15.30 Pinning the last frames (2026-12-07, RTX PRO 6000)

- Goal: end a turn's last speech chunk on the idle-loop endpoint image, removing the speech->idle seam (idle restarts at the endpoint).
- Implementation: `last_frame` on `/api/ref2va`, `extra.last_frame_index` in the gateway, `H3_LAST_FRAME_PIN=1` in r-n-v (the chunk with
  chunk.turn_final). The tail rows sit at the end of the generated rows and cannot become condition rows (those must lead), so the
  per-row timestep plan sets them to the condition level max(t, 0.999) and their values are written back after every scheduler step (hook on
  MiniMaxH3LoopSchedulerStep). The last latent compresses 4 frames in time, so it comes from encoding a static 22-frame clip of the endpoint.
- Pinning only the last latent: the last 2 frames reach 27-29dB vs the endpoint, but frames -3..-5 change abruptly (neighbors 15-20dB) with a
  grid artifact (the generated part meets the pin mid VAE block).
- **Pinning the whole last block (2 latents = 5 frames, `H3_LAST_PIN_LATENTS=2`, default)**: the last 5 frames are 34dB to the endpoint and
  the lead-in is clean (neighbors 33-43dB). Shimmer (eyes 2.39-2.47) and lip sync (0.37-0.39) match the unpinned clip.
- Encodings are cached per endpoint image (the static 22-frame encode takes ~1.6s, then 0). First+last pin: 4.8s per clip (unpinned 5.0s).

### 15.31 Idle made with ref2va too (looped by first/last pins, 2026-12-07)

- Motivation: even without seams, the texture switch between idle (fl2va) and speech (ref2va) stands out (user, by eye). Make idle ref2va too.
- Implementation: with r-n-v `H3_IDLE_PIN=1`, the silent ref2va idle (h3_idle_mode=silent_ref2va) gets a silent wav (vocal_lock keeps the
  lips closed) and first/last pins (endpoint = `_h3_idle_endpoint`). The last 5 frames are the static endpoint, so 4 are trimmed, keeping one
  static frame for the loop (trimming all 5 leaves an in-between frame last; seam 20-27dB). Turn first/last pins also work with this idle.
- Bug and fix: a mis-indented cache trim disabled the last pin (backend started 15:05-15:14; the conversation check in that window had only
  the first pin). Fixed and verified.
- Measured (PRO 6000, 352x640, 5.2s, 4 steps, 3 seeds): loop seam 35dB (fl2va 38.8dB), smallest neighbor step 33-35dB, eye shimmer 0.92-1.09
  (fl2va 0.6, speech 2.5), background 0.24-0.28, framing as registered. About 5.5s per clip (fl2va 13s with the transformer swap). No base
  transformer is used.
- Preset "H3ゆずき 実時間(ref2va待機・固定)" (id aff0e8b3...) created through the API with 3 idle clips.

### 15.32 Shimmer in the ref2va idle: steps and temporal denoise (2026-12-07, RTX PRO 6000)

- The pinned ref2va idle of 15.31 (352x640, 5.2s), 3 seeds. hqdn3d is a post-process on the idle clip. Metrics as in 15.27 (ranges).

| setup | eye shimmer | background | loop seam | per clip |
|---|---|---|---|---|
| 4 steps (now) | 0.73-1.01 | 0.26-0.28 | 35.4-35.7dB | 5.4-8.9s |
| 8 steps | 0.69-1.04 | 0.22-0.26 | 35.7-36.0dB | 10.7-14.8s |
| 4 steps + hqdn3d 0:0:8:8 | 0.59-0.79 | 0.16-0.19 | 34.1-34.5dB | <0.1s extra |
| 8 steps + hqdn3d 0:0:8:8 | 0.59-0.87 | 0.14-0.17 | 34.2-34.5dB | |
| 4 steps + hqdn3d 0:0:14:14 | 0.54-0.72 | 0.13-0.16 | 33.5-34.0dB | |
| **4 steps + hqdn3d 0:0:8:8 (filtered over two joined loops, second loop kept)** | **0.59-0.79** | **0.15-0.18** | **36.8-37.3dB** | |
| reference: fl2va idle | 0.52-0.64 | 0.13-0.16 | 38.8dB | 13s |

- Reading: 8 steps barely help (eyes -2%). hqdn3d gives eyes -21% and background -37%, close to fl2va. Applied directly, the loop start has no
  filter history and the seam drops 1dB; filtering two joined loops and keeping the second one makes the seam better (37dB).
- Candidate: keep idle at 4 steps and apply hqdn3d 0:0:8:8 (two-loop join) on export. The gap to speech widens slightly; whether speech gets
  a light hqdn3d is a call by eye.
- Adopted in r-n-v: `H3_IDLE_DENOISE=hqdn3d=0:0:8:8` (`_denoise_loop` applies it over two joined loops after the pinned ref2va idle is
  exported). Preset "H3ゆずき 実時間(ref2va待機・固定・NR)" (id e7d83c1d...).
- Material: diffusers-server `dev_notes/idle-quality-20261207/` (idle_compare_raw_dn8_fl2va.mp4).

### 15.33 A light temporal denoise on speech too (2026-12-07)

- With the idle cleaned by NR (15.32) the texture gap to speech widens, so speech chunks get a light hqdn3d as well.
- r-n-v `H3_SPEECH_DENOISE=hqdn3d=0:0:4:4`: the received chunk is re-encoded with ffmpeg (veryfast, crf 16, audio copied). The backend's
  PyAV lacks hqdn3d (a GPL filter; atadenoise exists), so r-n-v does it. 0.17s per clip (CPU).
- From 15.28 (speech, 0:0:4:4): eyes -9%, background -30%, mouth motion -5%, lip/audio correlation unchanged.

### 15.34 One-frame glitch when switching between speech chunks (2026-12-07)

- Symptom: occasionally one disturbed frame at a join between speech chunks (earlier treated as a mismatch between 24fps playback and switching).
- Reading: the switch made the old player transparent and the new one opaque, then called play(), all in one task. If the new player's first
  frame has not reached the compositor yet, that one screen refresh shows the backdrop (black) or a stale frame. A 24fps frame (41.7ms) spans
  2-3 refreshes at 60Hz, so even one late refresh is visible.
- Fix (app.js v57): start the new player underneath the old one and remove the old player on `requestVideoFrameCallback` (first frame handed
  to the compositor); fall back to the old switch after 250ms. The delay is logged to the console as `[chunk switch]`.

### 15.35 Expression jumps between speech chunks (2026-12-07)

- After 15.34 a momentary disturbance still appears at chunk joins (not only at turn starts; e.g. after 「井上様、展示会、お疲れ様でした。」).
  The log shows the next chunk was on time (no wait); the cause is content: the frame where the previous chunk is cut (smiling, lips slightly
  open) and the next chunk's first frame (pursed lips, eyes closing) differ at PSNR 23dB. Chunks after the first are made independently, so
  any join can jump.
- Oversight: pinning the turn's last chunk end did not show, because the page stopped playback at the speech boundary before the pinned frames.
- Fix (trial): r-n-v `H3_PIN_ALL_CHUNKS=1` pins first and last frames of every chunk to the idle endpoint image. Chunks carry `pinned_end`, and
  the page (app.js v58) plays such chunks to the end instead of stopping at the speech boundary. Each sentence gets a 0.3-0.5s silent pause
  and returns to a neutral face. Whether that looks right every time is a call by eye (chaining = pinning the next chunk's start to the previous
  chunk's last frame is on hold: waiting for the decode costs about 1s per chunk).

### 15.36 The momentary flash was the play triangle (2026-12-07)

- User's observation: the flash at joins may be the browser's play icon (triangle), and it does not appear at a fixed place.
- Cause: of the two speech players only player-a had `controls` (since the first release). When a player paused at the speech boundary is
  visible during a switch, the browser shows a centered play triangle. Chunks alternate a/b, so it appears only on switches involving a.
  15.34 (v57) kept the old player on top until the new first frame, which likely made it more frequent.
- Fix (app.js v59): no `controls` normally; add them only when autoplay is refused and remove them once playback starts.

### 15.37 Current setup and open items (as of 2026-12-07)

- Result (user, by eye): the play triangle no longer appears; the join disturbance is gone.
- r-n-v launch settings (PRO 6000, GPU0 only): `H3_GATEWAY_PRESET=realtime-ref2va-lx4-48gb H3_GPUS=0 H3_PROFILE=h3-portrait-352x640
  H3_PROMPT_SPOKEN_TEXT=0 H3_FIRST_FRAME_PIN=1 H3_LAST_FRAME_PIN=1 H3_IDLE_PIN=1 H3_PIN_ALL_CHUNKS=1
  H3_IDLE_DENOISE=hqdn3d=0:0:8:8 H3_SPEECH_DENOISE=hqdn3d=0:0:4:4`, preset "H3ゆずき 実時間(ref2va待機・固定・NR)" (ref2va idle).
- **Open item (keep as is for now)**: pinning every chunk to the endpoint image returns the face to neutral each sentence. Fine for a face
  close-up; decide whether it looks monotonous after seeing what motion (gestures) the voice drives when hands and body are in frame.
  Alternatives: chaining (pin the next chunk's start to the previous chunk's last frame, about 1s slower per chunk), or a mix that pins only
  turn starts/ends and long pauses.

### 15.38 32GB target (2): one Sol engine (A3), conversation under a 30GB cap (2026-12-07, RTX PRO 6000)

- Setup: gateway preset `realtime-ref2va-lx4-32gb` (lx4-48gb + `H3_SOL_MAX_ENGINES=1`, `H3_SOL_PREWARM=52x40x22`). r-n-v: `H3_STARTUP_LOWRES=0`
  (first chunk also 352x640), `H3_MAX_CLIP_SECONDS=7.29` (avoids the +6.5GB ref path beyond fixed length 52), `H3_IDLE_MODE=silent_ref2va`
  with pins (no base transformer), `H3_BACKEND_OVERRIDES=H3_VRAM_LIMIT_GB=30` (emulates the 5090 cap; new r-n-v -> backend env passthrough).
  GPU0 is H3 only (llama-server and AivisSpeech on GPU1, r-n-v with CUDA_VISIBLE_DEVICES=).
- Result (narration, 7 chunks x 2): no OOM. Peak (torch) 25.3-26.5GB (33.0-33.7GB before A3 in the same conversation setup). Max total GPU0
  usage 28.9GB (including the CUDA context, allocator reserve and 0.3GB of display). 3.0-5.2s per clip (56-141 frames), no waits after chunk 1.
- First response (user, by eye): about 5 s.
- 409 fix (r-n-v): a chunk that fails with 409 after being accepted is resubmitted every 0.3s until a 20s deadline instead of once
  (`H3_BUSY_RETRY_SECONDS`). Idle generation is interrupted when a conversation starts, but in decode/export it takes seconds to stop.
  Three reproductions (narration started 0-5s into an idle generation): no failed chunks (pre-acceptance 409s are absorbed by submit's retry).
- Side finding: starting a conversation while another tab's session is generating idle clips makes chunks fail with 409 (another generation
  in progress) and they are skipped (r-n-v does not retry 409).

### 15.39 Real-time measurement of the 32GB setup (2026-12-07, RTX PRO 6000, 30GB cap, browser stopped)

- Narration (11 chunks, 47.7s of playback): no waits, no failures. First chunk ready in 6.2s (TTS included); generation runs at 0.65x of
  playback time. Max total GPU0 usage 29.5GB (0.3GB of display included).
- Back-to-back 7.29s clips (175 frames, first/last pins, vocal_lock), two in flight: **cadence 4.39s (0.60x real time)**, denoise 3.3s and
  decode 0.65s per clip, peak (torch) 26.75GB, steady max total GPU0 29.8GiB.
- OOM found and fixed: the static 22-frame encode for the last pin needs a transient 7-9.5GiB in the VAE's temporal path (fewer frames do not
  help; smaller tiles change the latents by 26-49%). Encoding a new endpoint image with transformer_ref resident OOMs at the 30GB cap.
  -> only when that encode is not cached, park transformer_ref to pinned memory, encode, and restore (`_build_pins_with_room`). Once per
  endpoint image; the first turn is about 12s late and total GPU0 briefly reaches 31.5GiB (now returning the encode workspace before the
  restore; not yet measured).
- Remaining: encoding the endpoint image when the character is loaded would take the first-turn delay and the transient peak out of conversations.

### 15.40 Encoding the endpoint image at character load (2026-12-07)

- r-n-v: the warm-up generated at preset restore (`_warm_h3`, 73 silent frames) now carries the same first/last pins as conversations (shared
  `_h3_pin_ids`). The backend caches the encode per endpoint image, so the first conversational turn no longer pays the encode (about 12s with
  the transformer park on a 32GB card). Output is unchanged (same image, canvas and seed give the same latents). New characters get the same
  through the pinned idle generation.
- Check (30GB cap): the load-time warm-up (49s including the cold compile) did the encode -> the next narration's first chunk took 3.8s, no park.
  Using a different endpoint for the first time with the transformer resident (park path) takes 11.3s and briefly peaks at 31.2GiB total GPU0
  (slightly down from 31.5 by releasing the workspace).

### 15.41 Narration timing breakdown (2026-12-07, PRO 6000, 32GB setup, 30GB cap)

- 0s = TTS start of the first chunk (right after submission). Two narrations of 6 chunks / 20.2s of speech (nearly identical).
  Material: `dev_notes/vram32-20261207/timeline_out.txt`.
- TTS (AivisSpeech, GPU1): 0.15-0.35s per sentence; all 6 sentences are ready by 1.0s.
- First chunk (3.4s sentence, 90 frames): TTS 0.19 -> submit 0.20 -> backend start 0.29 -> done 3.35 (prep 0.27, denoise 1.75, decode 0.57,
  mp4 write 0.47) -> received by r-n-v 3.51 (fetch + speech hqdn3d 0.16) -> **playback starts at 3.5s**.
- Later chunks: each starts when the previous denoise ends (overlapping decode/write). 2.9-4.6s per clip in the backend (3-5s clips).
  Generation outpaces playback; the last chunk is ready 6.6s before it plays. No waits.
- Playback end 26.0s - speech 20.2s = 5.8s: the initial 3.5s plus the silent tails from playing pinned chunks to the end (2.3s total).
- Room on first response: a faster x264 preset for the mp4 write (medium, crf 16, 0.47s) and folding the speech hqdn3d into that write
  (saves the 0.16s re-encode). About 0.4-0.5s together.

### 15.42 Faster mp4 write and speech hqdn3d folded into it (2026-12-07)

- Backend: `video_vf` on `/api/ref2va` (hqdn3d / atadenoise only). When given, raw frames go to the system ffmpeg instead of PyAV, and the filter
  and x264 run in one encode (`_mux_mp4_ffmpeg`). `video_vf` added to the gateway extras. `H3_VIDEO_X264_PRESET=veryfast` in the lx4 preset
  (inherited by the 32GB one).
- r-n-v: `H3_SPEECH_DENOISE` is sent as `chunk_body(video_vf=...)` instead of re-encoding after download.
- Result (6-chunk narration, 30GB cap): mp4 write 0.47 -> 0.25-0.37s (hqdn3d included), post-download processing 0.16 -> 0.02-0.09s,
  **first playback 3.51 -> 3.36s**. Smaller than the estimate (-0.4-0.5s) because piping raw frames into ffmpeg and the hqdn3d itself now sit in
  the write. Shimmer (eyes 1.7-2.1, background 0.23-0.27) matches the post-download filter; audio is present.

### 15.43 All-layer NVFP4 re-evaluated (2026-12-07, RTX PRO 6000, 32GB setup)

- User's point: 15.11 rejected all-layer NVFP4 for "pulled-back framing, less motion", measured when the reference and canvas aspects did not
  match (before 15.26). Re-measured with matching aspect and first/last pins.
- Setup: production (QKV W4A8) vs all-layer NVFP4, same trimmed reference, 6.0s audio, 3 seeds, 352x640, 3 steps, pins, vocal_lock, hqdn3d 4.

| | face height | eye shimmer | bg | mouth motion | lip/audio corr | motion | stalls | denoise |
|---|---|---|---|---|---|---|---|---|
| production (QKV W4A8) | 0.432 | 2.22-2.30 | 0.22-0.23 | 3.81-3.94 | 0.37-0.39 | 1.75-1.81 | 10-15 | 2.98s |
| all-layer NVFP4 | 0.430-0.431 | 2.09-2.29 | 0.24-0.25 | 3.59-3.70 | 0.39-0.41 | 1.70-1.79 | 11-14 | 2.85s (-4%) |

- Reading: framing is identical (the aspect was the cause). Motion, stalls and lip sync match too; the "less motion" of 15.11 does not
  reproduce. Mouth motion is 5% smaller with equal correlation. Same-seed PSNR 31-32dB (not visible). Speed -4% (-0.13s on 6s).
- Position: all-layer NVFP4 is usable, but the gain is small and the picture difference within noise, so production keeps QKV in W4A8.
  Kept as an option for extra headroom on a 5090 (switch: empty `H3_NVFP4_KEEP_W4A8_LAYERS=`; the cache rebuilds per config, ~20s).
- Material: diffusers-server `dev_notes/nvfp4-all-20261207/` (side_A_vs_B_1004.mp4).

### 15.44 Per-kernel time with nsys (2026-12-07, RTX PRO 6000, 32GB setup)

- Method: `H3_NSYS_CAPTURE_NTH=N` in the backend (wraps the Nth ref2va in cudaProfilerStart/Stop), launched under
  `nsys profile -c cudaProfilerApi` with the production environment. One clip recorded after 3 warm-ups (352x640, 6.0s, 3 steps = 2 evals,
  first/last pins, vocal_lock, video_vf). Total 4.53s (denoise 3.01, decode 0.61, write 0.47); GPU kernels busy 3.71s over a 4.03s span.
- Breakdown (share of 3.71s kernel time):
  - attention (SageAttention INT8 QK / FP8 SV) 21.1% + preprocessing 2.5%
  - NVFP4 GEMM 15.1%, W4A8 INT8 GEMM (Q/K/V) 10.7%
  - **bf16 GEMM 17.2% (0.64s)**: mostly the runtime turbo LoRA (312 layers x 2 evals x two GEMMs x@A and @B, about 1,250 calls).
  - **torch.compile copies (triton_poi_fused_copy__view / clone) 6.3% (0.23s)**: once per quantized layer per eval (600). Likely the input
    being materialized before the dynamo-excluded CK linear.
  - **abs + amax for the NVFP4 activation scale 4.2% (0.15s)**, activation quantization (nvfp4 / int8 convrot) 3.3%.
  - Sol decoder 8.7%, other fused Triton (norms, SwiGLU, ...) 8.2%, other 2.9%.
  - Idle GPU: 0.27s of the 3.43s denoise span (the first eval is 0.34s longer than the second).
- Reading: the real work (attention and base linears) is about half. Removable: LoRA (17%), copies (6%), amax (4%).
  - LoRA: pre-merging is out (15.9). Instead, append the LoRA A rows under the base NVFP4 weight so the base GEMM also yields x@A (reusing
    the quantized x), removing the GEMM that re-reads x. Estimate -0.2-0.3s per 6s clip.
  - Copies: -0.2s if their source can be removed. amax: fuse into the quantize kernel for about -0.1s.
- Material: diffusers-server `dev_notes/nsys-20261207/` (ref2va_352x640_6s.nsys-rep, kern_cuda_gpu_kern_sum.csv).

### 15.45 Appending LoRA A to the NVFP4 base weight — rejected (2026-12-07)

- Idea: append the LoRA A rows under the base NVFP4 weight so one GEMM yields y and x@A. Scales are swizzled, so the base is dequantized,
  concatenated with A and requantized with the same per-tensor scale (the base part requantizes bit-identically).
- Accuracy: base output bit-identical; x@A has 13% relative error in FP4, but the LoRA delta is 0.2% of the output, so 0.08% overall.
- Speed (GPU0, 13,800 tokens, rank 64, per layer): to_out 0.93 -> 1.00ms (+8%), fc1 (5376->28672) 4.63 -> 5.65ms (+22%), fc2 2.07 -> 2.08ms.
  Only the A side (0.11-0.27ms) disappears; the odd output width slows the base GEMM and the B-side add is no longer in place.
- Finding: LoRA cost is the B side (adding t@B^T into the output), above all fc1 at 1.21ms (26% of an fc1 layer, memory-bound on the
  28,672-column read/write). Remaining option: fuse the fc1 B side with SwiGLU in one kernel (custom Triton GEMM, about -0.1s per clip).

### 15.46 Removing the torch.compile copies (2026-12-07, RTX PRO 6000, 32GB setup)

- Cause: nsys's `triton_poi_fused_copy__view` (600 calls = 300 quantized layers x 2 evals, 6.3%) followed the LoRA B-side `addmm_`.
  H3_LORA_FUSE=2 adds the B-side result into the base output y in place, but y is the output of the dynamo-excluded CK linear (an input to
  the compiled graph), so the compiler turned the in-place add into "compute elsewhere, then copy back into y", a full-output copy.
- Fix: while compiling (`torch.compiler.is_compiling()`), write to a new tensor with `torch.addmm` (`H3_LORA_COMPILE_OOP=1`, default; 0 = old).
- Result (alternating, 6.0s, 3 steps, 3 seeds + 1 repeat): denoise 2.97-3.03 -> **2.83-2.85s (-0.17s, -5.6%)**, per clip 4.49-4.53 -> 4.33-4.40s.
  **Output is bit-identical** (PSNR inf for all 3 seeds).

### 15.47 Long edge 768, W4A8 timings, and room for a 24GB class (2026-12-07, RTX PRO 6000)

- Setup: 32GB setup (`realtime-ref2va-lx4-32gb`, 30GB cap, C uncapped), first/last pins, NR, 3 steps; three 6s clips and back-to-back 7.29s
  clips (two in flight, 8 clips). Material `dev_notes/bench-768-w4a8-20261207/`.

| setup | one 6s clip (denoise / decode) | back-to-back 7.29s | peak |
|---|---|---|---|
| 352x640 NVFP4 (production, as of 15.46) | 4.3-4.4s (2.84 / 0.6) | about 4.2s (0.58x) | 26.5GB |
| A 416x768 NVFP4 | 6.1-6.4s (4.05-4.39 / 0.89) | 6.68s (**0.92x**) | 29.5GB |
| B 352x640 W4A8 | 4.8s (3.19-3.26 / 0.63) | 4.67s (0.64x) | 26.9GB |
| C 352x640 W4A8 + Sol ref engine (non-Blackwell-like) | 5.4s (3.2 / 1.25) | 5.27s (0.72x) | 31.9GB (OOM at the 30GB cap) |
| D 416x768 W4A8 | 6.6-6.8s (4.44-4.68 / 0.89) | 6.81s (0.93x) | 29.5GB |

- Reading: long edge 768 is real time on the PRO 6000 with only 8% headroom (tight on a 5090). W4A8 is +13% denoise vs NVFP4 at 352x640 and
  within 2% at 416x768. The non-Blackwell-like setup (W4A8 + Sol ref engine) gives 0.72x at 352x640 but the resident fp32 Sol model does not fit 32GB.
- 24GB breakdown (352x640, from the 32GB startup log): Sol engine 7.8GB (fixed length 52) / TE residue 0.9GB / reference cache + VAE encoder 0.8GB /
  transformer (NVFP4) 12.8GB / activations etc. +3.7-4.1GB -> peak 26.1-26.5GB; total GPU usage is another +3.3GB (CUDA context, reserve, display).
  A 24GB class needs a torch peak of about 20-20.5GB (5.5-6GB less).
- Individual effects (5s clips, uncapped): Sol fixed length 52 -> 37 (clips up to 5.2s) **-1.3GB**, decode 0.6 -> 0.44s. H3_LEAN_BLOCK=4096 had
  no effect (on the prequantized-cache load path the enable code is never reached; still untested).
- Candidates (estimates): Sol ref engine with the model moved to the GPU only for decode (resident -6.5-7.8GB, decode +0.6-0.8s) / streaming part of
  the transformer blocks from the host (-several GB, PCIe transfer) / chunked activations (enable LEAN_BLOCK on the prequantized path, -1-2GB) /
  TE off the GPU (-0.9GB) / 320x576 (about -1.5GB). The Sol ref engine with per-decode transfer alone should land near a 19-20GB peak.

### 15.48 24GB class: Sol ref engine + on-demand transfer + transformer park during decode (2026-12-07, 22GB cap)

- Implementation (diffusers-movie-server, uncommitted): with `H3_SOL_ENGINE=ref` + `H3_SOL_REF_OFFLOAD=1` the Sol model sits in pinned host memory
  and is transferred asynchronously only for decode (restored by swapping references back). `H3_SOL_REF_BF16=1` keeps attention / FF weights in
  bf16 (6.47 -> 3.25GB; input embedding, output projection and norms run in fp32 with autocast off, so they stay fp32). `H3_SOL_DECODE_PARK=1`
  parks transformer_ref to pinned memory during decode (no decode/denoise overlap). Gateway preset `realtime-ref2va-lx4-24gb`.
- Path: ref engine + fp32 on-demand transfer hit the cap (20.49GiB) mid-transfer; bf16 got the transfer through but OOMed on decode
  workspace (no room with the transformer resident); parking the transformer during decode passed.
- Result (352x640, NVFP4, 22GB cap): **peak 18.66-18.9GB, max total GPU 22.3GiB** (0.3GiB display included), no OOM. One 6s clip 5.57s
  (denoise 2.81-2.84, decode 1.61-1.66, write 0.45); back-to-back 7.29s clips 6.18s (**0.85x**). Decode 1.66s = park 0.06 / transfer 0.08 /
  decode 1.17-1.21 / restore 0.35s.
- Picture: same seed vs production (fast engine) PSNR 45.2dB, same shimmer (eyes 2.24 vs 2.23).
- Position: fits a 24GiB card with about 1.7GiB to spare. Speeds are PRO 6000 figures; 24GB-class GPUs (4090 / PRO 4000, ...) have less than
  half the compute, so real time is unlikely there.

### 15.49 One step down to 320x576 on the 24GB-class setup (2026-12-07, 22GB cap)

- Same setup as 15.48 (Sol ref engine + bf16 model on-demand transfer + transformer park during decode, NVFP4) at 320x576.

| resolution | one 6s clip (denoise / decode) | back-to-back 7.29s | peak (torch) | max total GPU |
|---|---|---|---|---|
| 352x640 | 5.57s (2.81-2.84 / 1.61-1.66) | 6.18s (0.85x) | 18.66-18.9GB | 22.3GiB |
| 320x576 | 4.77-4.82s (2.29-2.31 / 1.46-1.53) | 5.34s (**0.73x**) | 18.31-18.51GB | 21.9GiB |

- Reading: -14% time (denoise -19%; the Sol ref decode itself 1.17 -> 1.00s). The torch peak only drops 0.4GB (mostly the resolution-independent
  12.8GB transformer and residents). Max total GPU is also about the same (22.3 -> 21.9GiB).
- Correction (checked on the timeline): the max total GPU usage occurs during generation (21.2-22.4GiB), not at the startup TE load
  (19.0-20.4GiB). On top of 17.2GiB allocated by torch sit the PyTorch reserve (the 22GB cap = 20.49GiB limits the reserve; parking and
  restoring the transformer during decode leaves reserved-but-free space) and non-PyTorch memory (CUDA context, cuBLAS workspace, kernels,
  display; about 1.9GiB). Lowering the TE load peak would not change the max; headroom comes from a lower cap and empty_cache after park/restore.
- Note: the first samples of the GPU trace held the previous production backend (29.8GiB) and were excluded.

### 15.50 The 24GB-class setup at a 20GB cap (2026-12-07)

- 15.48 setup with the cap lowered 22 -> 20GB. 352x640: one 6s clip 5.52-5.62s, back-to-back 7.29s 6.18s (0.85x), peak 18.66-18.9GB.
  320x576: 4.87-4.9s, 5.38s (0.74x), 18.31-18.51GB. **No OOM, same speed as at 22GB.**
- Max total GPU usage stays 22.3 / 22.0GiB. Sampling the PyTorch reserve and nvidia-smi together during generation: reserve peaks at 19.52GB
  (18.2GiB, inside the 18.63GiB cap) while **about 3.2GiB stays outside PyTorch** (0.3GiB display included). Right after startup only 0.6GiB
  (CUDA context) is outside, so roughly 2.4GiB belongs to libraries used during generation (cuBLAS / cuDNN workspaces, torch.compile / Triton,
  CUTLASS, SageAttention kernels). CUDA lazy module loading is already the default.
- Position: on a 24GiB card without a display, about 21.5GiB max leaves about 2.5GiB. Going further needs a breakdown of that ~2.4GiB outside PyTorch.

### 15.51 What the ~2.4GiB outside PyTorch really is (2026-12-07)

- Added `H3_MEM_PROBE=1` to the backend (adds "device used - PyTorch reserve" to gpu_mem_gb and the [TL] marks). About 2.9GiB was already
  there right after startup; generation added only about 0.3GiB.
- Initializing libraries one by one in a separate process: CUDA context 0.64GiB, cuBLAS +0.03, comfy-kitchen +0.03, an extra CUDA stream +0.07,
  cuDNN / SDPA / sageattention / bitsandbytes / torch.compile about 0 -> 0.72GiB total. Walking the backend's own startup (VAE and TE load) gives 0.71GiB.
- The backend alone during generation (per-process nvidia-smi): process 19,376MiB vs PyTorch reserve 18,597MiB -> **0.78GiB outside PyTorch**.
- The rest is on GPU0 itself: of 11,113MiB used, about **2,057MiB belongs to no process (backend 8,722 + Claude app 186 + Chrome 148 aside) =
  the display (desktop compositing / framebuffers; GPU0 drives the display)**, plus 674MiB driver reserve.
- Correction: the "22.3GiB max total GPU" in 15.48-15.50 includes about 2.4GiB of display. The 24GB-class backend alone peaks at about 19GiB
  (18.2GiB reserve + 0.78GiB), leaving about 4.5GiB on a display-less 24GB card (24,467MiB total, 482MiB reserved).

### 15.52 The 24GB-class setup on a real RTX PRO 4000 Blackwell (GPU1, 24GB) (2026-12-07)

- GPU1: RTX PRO 4000 Blackwell 24GB (24,467MiB total, 482MiB reserved), 145W, PCIe Gen4 x4, no display. llama-server and AivisSpeech stopped for the run.
- The startup VRAM guard (H3_KEEP_REF2VA) used stale sizes (TE 17.5 + pruned bf16 21.6 + activations 6.4 = 45.5GB) and stopped the backend
  on 24GB. Now it uses TE ~1GB under TE_STREAM and ~13GB for a ck-quantized transformer_ref (1 + 13 + 6.4 = 20.4GB).
- Result (15.48 setup, no cap):

| resolution | one 6s clip (denoise / decode) | back-to-back 7.29s | peak (torch) | max GPU1 used |
|---|---|---|---|---|
| 352x640 | 17.1s (9.1 / 6.0) | 19.07s (**2.62x**) | 18.66-18.9GB | 23,397MiB |
| 320x576 | 14.9-15.0s (7.6 / 5.6) | 16.40s (**2.25x**) | 18.31-18.51GB | 23,981MiB |

- Decode 6.0s (352x640): park 0.06 / Sol model transfer 0.18 / decode 4.0 / **transformer restore 2.0s** (12.8GB over x4). 1.8GHz, 131W under load.
  Denoise is 3.2x the PRO 6000.
- Reading: it fits 24GB with no OOM (without a cap PyTorch holds reserve and reaches 23.4-24.0GiB, so use a 20-21GB cap in practice). Speed is
  2.25-2.6x real time; real-time conversation is out of reach at this class (145W). Real time on 24GB would need 4090-class compute (W4A8, no NVFP4).

### 15.53 Probe: carrying the speed-ups to fl2va / t2va (2026-12-08, RTX PRO 6000, 352x640, 5.0s = 124 frames, 3 seeds)

- Added (diffusers-movie-server, uncommitted): `H3_SOL_BASE_DECODE=1` (Sol-H3-VAE decode for t2va / fl2va), `H3_BLOCK_COMPILE_BASE=1`
  (block compile for base; **did not take effect** here: the base LoRA is applied in `_ensure_transformer`, while the compile call sits only
  on the lazy-apply path; to fix). `H3_KEEP_TRANSFORMER` needs TE_DEVICE / TE_PROJ, so `H3_BASE_PINNED=1` (pinned restore) stood in.
- Material `dev_notes/base-fast-20261208/`.

| setup | denoise | decode | per clip | picture |
|---|---|---|---|---|
| F0 fl2va now (W4A8, 4 steps, standard VAE, base reload) | 3.4s | 2.4s | 12.9s | - |
| F1 fl2va fast (Sol, 3 steps, pinned restore) | 2.25s | 0.58s | **8.9s** | same as F0 (PSNR 38.7dB, eye shimmer 0.31-0.44 vs 0.36-0.44) |
| T0 t2va now (4 steps, standard VAE) | 3.1s | 2.4s | 10.3s | dark but intact |
| T1 t2va 3 steps + Sol | 2.0s | 0.58s | 6.2s | **broken** (dark, grid artifacts, less motion, stalls 4 -> 14). No t2va LoRA (fl2v one reused) and 3 steps |
| T2 t2va 4 steps + Sol | 3.05s | 0.6s | **7.6s** | same as T0 (PSNR 36.6dB, motion and stalls alike) |

- The rest of a clip (F1 8.9s - denoise 2.25 - decode 0.58 = 6.1s) is residency choreography: base pinned restore 0.38 + park 0.24, VAE
  moves 2.0s x 2 (fl2va has one more for the keyframe encode), TE 0.4, write 0.4 -- the same things ref2va removed with KEEP_REF2VA_VAE /
  REF_PINNED. A base-dedicated residency (transformer and VAE left in place) should give **about 4s per 5s clip for fl2va and t2va (4 steps)**.
- Reading: fl2va takes 3 steps + Sol as is (idle 13s -> 8.9s, ~4s with residency). t2va cannot take 3 steps (no dedicated 4-step LoRA);
  use 4 steps + Sol. Remaining for generalization: make base compile take effect, base-mode residency (relax KEEP_TRANSFORMER's
  prerequisites), and whether a t2va LoRA exists.

Credits: LightVAE (ModelTC / lightx2v), Sol-H3-VAE (NVIDIA), X2 Detail VAE (speach1sdef178),
X2-Stream / LBH / AudioFirst (Kamimoto, sepiablue-ai), Context-Chain (javawock7618), Turbo-Fusion (lightx2v),
Pika H3 Flex / Flex Turbo LoRA (Pika Labs; the Turbo LoRA fusion by akhaliq).
