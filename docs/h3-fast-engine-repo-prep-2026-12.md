# 高速 H3 エンジン(新リポジトリ)の準備メモ(2026-12-08)

名前と置き場所が決まる前に集めた、判断に依らない材料。方針は `h3-techniques-portability-2026-12.md` §6・§8。

## 1. 依存ライブラリ(今の本番バックエンドの版、RTX PRO 6000 / CUDA 12.8 / sm_120)

```
torch==2.9.0+cu128      diffusers==0.40.0.dev0   transformers==5.14.1
comfy-kitchen==0.2.37   flash-attn-4==4.0.0b42   quack-kernels==0.6.5   nvidia-cutlass-dsl==4.9.0
sageattention==2.2.0    bitsandbytes==0.49.0     triton==3.5.0          accelerate==1.12.0
safetensors==0.8.0      av==16.0.1               huggingface-hub==1.26.0
fastapi==0.104.1        uvicorn==0.24.0          numpy==2.2.6           pillow==10.4.0
```

- diffusers は開発版(モジュラー H3 パイプライン)。版の固定が要る。
- Blackwell 専用: comfy-kitchen の NVFP4、flash-attn-4(Sol 高速エンジン)。非 Blackwell は W4A8 + Sol 参照エンジン。
- hqdn3d はシステムの ffmpeg(PyAV には無い)。

## 2. 必要な成果物(ディスク)

| 成果物 | 出どころ | 大きさ | 備考 |
|---|---|---|---|
| transformer_ref(pruned、NVFP4 キャッシュ) | multimodalart/MiniMax-H3-Pruned(bf16 38GB)から量子化 | 12GB | 非 Blackwell は ck-w4a8(Kijai 配布 11.8GB を直接) |
| transformer(base、ck-w4a8 キャッシュ) | 同上 / Kijai | 12GB | t2va / fl2va 用。NVFP4 化は bf16 base の取得が要る |
| TE(Qwen3-VL 32B、bnb-4bit、51 層) | MiniMaxAI/MiniMax-H3 text_encoder(bf16 41GB)から量子化 | 17GB 級 | 16GB 級は 4B + 投影(H3_TE_PROJ) |
| video VAE / audio VAE | MiniMaxAI/MiniMax-H3 | 9.8GB / 0.6GB | 参照・端点の符号化に使う(デコードは Sol) |
| Sol-H3-VAE | Efficient-Large-Model/Sol-H3-VAE | 6.1GB | コード同梱(Apache-2.0)。重みの条件は要確認 |
| turbo LoRA | lightx2v/Minimax-h3-Turbo | 6.5GB(全部)。使うのは ref2v 4step / fl2v 4step | t2v 用は無い |

量子化キャッシュを配らない前提なら、初回起動で bf16 を取得して量子化(38GB + 41GB のダウンロード)。
配れるなら 12 + 12 + 17GB で済む(配布可否はライセンス次第)。

## 3. 既存リポジトリの体裁(animede 配下)

- LICENSE: Apache-2.0。NOTICE: 「Copyright 2026 YUZUKI (animede)」+ 第三者ライブラリ・モデルは再ライセンスしない旨 + 商用利用の連絡のお願い(任意)。
- README は日英 2 本(README.md / README.en.md)。章立ては「概要 → ワンコマンド起動 → 動作サンプル → 構成 → 起動 → 環境変数 → 前提サービスとエコシステム → ライセンス」。
- 既存: Realtime_Narration_Video、Realtime_Conversation_Video、diffusers-movie-server、Minimax-H3-lipsync-mv、h3-creator-studio。

## 4. 決めてもらうこと

1. リポジトリ名(例: `h3-fast-engine`、`minimax-h3-realtime`)と GitHub の置き場所(animede 配下)。
2. 量子化キャッシュを配布するか、初回起動で作るか(ライセンス確認と導入時間のトレードオフ)。
3. 最初に対応する GPU 級: 32GB Blackwell のみで始めるか、24GB と非 Blackwell も最初から入れるか。
