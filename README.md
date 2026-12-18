# dsh-sulphur3-workflows

DeepSeek Harness（DSH）插件：把 **Sulphur3 融合模型**的 15 个视频工作流装进 [`dsh-short-video-studio`](https://github.com/fengyungithub/dsh-short-video-studio)（短剧 / 动画画布工作室），并把它们设为视频能力的首选实现。

> 这是一个 **workflow pack（清单包）**：不改原插件任何文件，只往它的用户数据目录写入清单与配置偏好（幂等合并）。

## 它做什么

插件激活时：

1. 把包内 `workflows/` 下的 15 个清单写入 `~/.dsh/dsh-short-video-studio/workflows/`（解析 `DSH_SVS_USER_WORKFLOWS` 环境变量优先）。
   `dsh-short-video-studio` 按目录指纹热加载清单，无需重启。
2. 合并 `~/.dsh/dsh-short-video-studio.json`（解析 `DSH_SVS_CONFIG` 优先）的少量字段：
   - `preferred`：把 `sulphur3-*` 家族排到对应视频能力的首位（已有其它家族保留在后面）
   - 可选 `baseUrl`：仅在插件行 config 里填了非空值时写入（推荐直接在那边的设置页里配 ComfyUI 地址）
   - 可选 `assetOverrides`：按家族浅合并，用来给**内置** `minimax-h3-*` 家族指定本机 ComfyUI 上实际存在的权重文件名

幂等，可反复激活。**不会覆盖你改过的清单**（除非 `force: true`）。

## 15 个清单

| 家族（group） | capability | 说明 | 档位 |
|---|---|---|---|
| `sulphur3-i2v` | `video.image2video` | 图生视频（首帧，可选末帧） | fast / balanced / quality |
| `sulphur3-flf2v` | `video.image2video` | 首尾帧生视频 | fast / balanced / quality |
| `sulphur3-r2v` | `video.reference2video` | 多图多音频参考（最多 6 图 + 3 音频） | fast / balanced / quality |
| `sulphur3-avatar` | `video.reference2video` | 音频驱动数字人 | fast / balanced / quality |
| `sulphur3-t2v` | `video.text2video` | 文生视频（studio 原本没有的能力） | fast / balanced / quality |

三档差异：长边 `fast=832` / `balanced=1344` / `quality=1344`，底层图相同（DMAD 4 步蒸馏 LoRA + M3_Unlocked LoRA 0.4 + H3SigmaRefiner 额外 1 步 + SelfLift 3D latent 放大）。`lengthGrid = [17, 5]`、24 fps、带音轨。

## 前置条件

- DSH `^0.3.0-rc.4`（见 `engines.dsh`）
- `dsh-short-video-studio` **≥ 1.19.0** 已安装并可用
- 一台可达的 ComfyUI 服务器，装有下述模型与自定义节点（**权重不在本仓库内**）

### ComfyUI 侧依赖（在 Spark 的 ComfyUI 0.48.0 上实测可用）

需要较新的 ComfyUI 原生 H3 节点（`comfy_extras/nodes_minimax_h3.py`：`MiniMaxH3ImageToVideo`、`MiniMaxH3ReferenceToVideo` 等）。

第三方自定义节点包：

| 提供方（custom_nodes 目录名） | 提供的节点类 |
|---|---|
| `ComfyUI-YCNodes-MiniMax-H3` | `H3SigmaRefiner` |
| `comfyui-SelfLift` | `SelfLiftH3Sampler` |
| `comfyui-kjnodes` | `ModelPreviewOverrideKJ`、`MiniMaxChunkFeedForward`、`MiniMaxLowVRAMAttention` |
| `comfyui-gguf-reboot` | `CLIPLoaderGGUF` |

（`ComfyMathExpression`、`ResolutionSelector`、`ModelAttentionBackend` 等来自 ComfyUI 核心；清单里的 `requiresNodes` 列了全部 21 个节点类，缺哪个时 `comfy_list_workflows` 会直接标出。）

模型文件（与清单 `assets.default` 同名）：

| 用途 | 文件名 | ComfyUI 目录 |
|---|---|---|
| UNet | `Minimax-H3-Sulphur3-10Erosmax-Merge_int8_convrot.safetensors` | `models/diffusion_models/` |
| LoRA（4 步蒸馏） | `minimax_h3_DMAD_4step_full_lora_avg_rank_39_bf16.safetensors` | `models/loras/` |
| LoRA（M3 解锁） | `M3_Unlocked_V3.1_B.safetensors` | `models/loras/` |
| 文本编码器 | `qwen3vl-32B-MiniMax-H3-Q2_K.gguf` | `models/text_encoders/` |
| 视频 VAE | `minimax_h3_lynnreal_light_vae_int8_convrot.safetensors` | `models/vae/` |
| 音频 VAE | `minimax_h3_audio_vae_bf16.safetensors` | `models/vae/` |
| latent 放大器 | `minimax_h3_latent_upscaler_3d_bf16.safetensors` | `models/latent_upscale_models/` |
| 预览 tiny VAE | `taeh3.safetensors` | `models/vae_approx/` |

模型权重遵循各自许可（MiniMax H3 Community License 等），请自行从官方 / 模型作者处获取；本仓库不包含任何权重。

## 安装

### 方式 A：从 GitHub clone 后作为本地插件安装

```bash
git clone https://github.com/NeoRyang/dsh-sulphur3-workflows.git
```

- DSH 网页 GUI → **插件（Plugins）** → **添加插件** → 选择这个目录；或
- 在会话里让 Agent 调用 `plugin_manager`：`action: install_bundle`，`target: <该目录绝对路径>`（也可以先 `npm pack` 出 `.tgz` 再装）。
- 不需要构建、没有依赖、没有安装脚本。

### 方式 B：配置

插件行的 `config` 默认值在 `cordis.patch.yml`：

```yaml
- insert:
    - id: sulphur3-workflows
      name: 'dsh-sulphur3-workflows'
      config:
        install: true
        prefer: true
        force: false
        baseUrl: ''
        assetOverrides: {}
```

| 字段 | 默认 | 说明 |
|---|---|---|
| `install` | `true` | 是否把 `workflows/` 写入 studio 的用户工作流目录 |
| `prefer` | `true` | 是否把 `sulphur3-*` 排到 `preferred` 首位（其余已选家族保留在后） |
| `force` | `false` | `true` 时覆盖用户改过的同名清单；默认跳过 |
| `baseUrl` | `''` | 非空字符串时才写入 studio 的 `baseUrl` |
| `assetOverrides` | `{}` | 按家族浅合并进 studio 的 `assetOverrides`（只影响内置 `minimax-h3-*` 家族的权重名映射；Sulphur3 清单自带文件名） |

### 验证

- 调用 `comfy_list_workflows` → 应看到 `sulphur3-i2v` / `sulphur3-flf2v` / `sulphur3-r2v` / `sulphur3-avatar` / `sulphur3-t2v` 五族三档全部 ✓可用（缺权重或节点会标出）
- 调一次 `comfy_generate_video` → 返回里的 `实现` 字段应为 `sulphur3-*-<tier>`

### 卸载 / 关闭

- 关闭（`plugin_manager set_bundle enabled:false`）：只停止后续安装与合并；已写入的清单与配置**保留**
- 彻底清理：删除 `~/.dsh/dsh-short-video-studio/workflows/sulphur3-*.json`，并手工编辑 `~/.dsh/dsh-short-video-studio.json` 去掉 `preferred` 里的 `sulphur3-*` 家族

## 已知限制

- 仅适配 `dsh-short-video-studio` 1.19.x（依赖它的用户清单目录、配置格式与 manifest 契约）。
- 档位只差长边，底层 graph 相同。
- `sulphur3-*` 清单声明 `constraints.supportsSubtitles = false`：原工作流未验证原生字幕烧录。
- `r2v` 不传参考图时按纯文本生成（studio 会给出警告）。
- studio 的 H3 结构化 prompt 校验门按候选顺序判断（未必跟随 preferred），可能要求 `minimax-h3-*` 风格的 H3 结构化 prompt（Ref2VA 六段式 / I2VA·FL2VA 三段式 + 对齐指令）或首行 `[PROMPT_FALLBACK]`；照要求写即可，实测可通过。
- 未包含：高精度变体（S3-BF16 / 主模型保留 Singularity-INT8）与 LTX2 工作流。

## 开发 / 重新生成清单

`tools/` 是参考转换脚本（ComfyUI UI 格式含 subgraph → 插件 manifest）：

```bash
COMFY_BASE_URL=http://<comfy>:8188 \
S3_WORKFLOW_DIR=<含 Sulphur3融合模型-*.json 的 ComfyUI user/default/workflows 目录> \
python3 tools/gen_s3_manifests.py --out generated_manifests
```

- `tools/ui2api.py`：通用 UI→API 转换（读 `/object_info` 取节点定义，展开 subgraph、widget/control 占位、动态下拉）
- `tools/make_s3_manifest.py`：子图展开为 API 图
- `tools/gen_s3_manifests.py`：批量生成 15 个清单（`requiresNodes` 自动填）

测试：`node scripts/test.mjs`（隔离临时目录，覆盖安装、幂等、用户改动保护、升级、配置合并、`apply()` 入口）。

## 来源与致谢

- 工作流转换自 Sulphur3 融合模型的社区工作流（子图名标注「B站：肥猫AIGC」），本仓库仅做格式转换与封装。
- 依赖 [`dsh-short-video-studio`](https://github.com/fengyungithub/dsh-short-video-studio)（Apache-2.0）。
- Sulphur3 / MiniMax H3 相关模型与工作流遵循其各自许可。

## License

[MIT](LICENSE)（本插件代码与转换后的清单）。
