#!/usr/bin/env python3
"""Sulphur3 UI 工作流（含 subgraph）→ dsh-short-video-studio 插件 manifest 生成器。

用法:
  COMFY_BASE_URL=http://<comfy>:8188 \
  S3_WORKFLOW_DIR=<含 Sulphur3融合模型-*.json 的目录> \
  python3 gen_s3_manifests.py [i2v t2v r2v flf2v avatar] [--out generated_manifests]

输入文件来自 ComfyUI 的 user/default/workflows（UI 格式，含 definitions.subgraphs）。
生成结果写入 --out 目录（缺省 ./generated_manifests），不会直接改 ~/.dsh。
"""
import json, copy, importlib.util, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('make_s3_manifest', os.path.join(HERE, 'make_s3_manifest.py'))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

SRC_DIR = os.environ.get('S3_WORKFLOW_DIR', os.getcwd())
OUTDIR = os.environ.get('S3_OUT_DIR', os.path.join(os.getcwd(), 'generated_manifests'))
ASSETS = {
    'unet': 'Minimax-H3-Sulphur3-10Erosmax-Merge_int8_convrot.safetensors',
    'lora_dmad': 'minimax_h3_DMAD_4step_full_lora_avg_rank_39_bf16.safetensors',
    'lora_m3': 'M3_Unlocked_V3.1_B.safetensors',
    'clip': 'qwen3vl-32B-MiniMax-H3-Q2_K.gguf',
    'vae': 'minimax_h3_lynnreal_light_vae_int8_convrot.safetensors',
    'audio_vae': 'minimax_h3_audio_vae_bf16.safetensors',
    'upscaler': 'minimax_h3_latent_upscaler_3d_bf16.safetensors',
    'tiny_vae': 'taeh3.safetensors',
}

def find_class(api, cls):
    return [k for k, v in api.items() if v['class_type'] == cls]

def _sub_assets(api):
    for k, v in api.items():
        ct = v['class_type']; inp = v['inputs']
        if ct == 'UNETLoader': inp['unet_name'] = '$assets.unet'
        elif ct == 'CLIPLoaderGGUF': inp['clip_name'] = '$assets.clip'
        elif ct == 'LoraLoaderModelOnly':
            nm = inp.get('lora_name', '')
            if 'DMAD' in nm: inp['lora_name'] = '$assets.lora_dmad'
            elif 'M3_Unlocked' in nm: inp['lora_name'] = '$assets.lora_m3'
        elif ct == 'VAELoader':
            nm = inp.get('vae_name', '')
            if 'audio' in nm: inp['vae_name'] = '$assets.audio_vae'
            elif 'lynnreal' in nm: inp['vae_name'] = '$assets.vae'
        elif ct == 'SelfLiftH3Sampler': inp['upscaler_model'] = '$assets.upscaler'
        elif ct == 'ModelPreviewOverrideKJ': inp['tiny_vae'] = '$assets.tiny_vae'

def gen_from_workflow(path, host_kind):
    """host_kind: 'i2v'|'t2v'|'r2v'"""
    wf = json.load(open(os.path.join(SRC_DIR, path)))
    api, host, sg, top = m.emit_graph(wf)
    prefix = str(host['id']) + '_'
    _sub_assets(api)

    # 找出主条件节点
    gen_classes = ('MiniMaxH3ImageToVideo', 'MiniMaxH3ReferenceToVideo')
    main = [k for k, v in api.items() if v['class_type'] in gen_classes]
    assert len(main) == 1, main
    main_id = main[0]
    main_ct = api[main_id]['class_type']

    # 去掉顶层 LoadImage / LoadAudio / LoadVideo（由 params 注入）
    for n in top:
        if n['type'] in ('LoadImage', 'LoadAudio', 'LoadVideo'):
            api.pop(str(n['id']), None)
    # 去掉引用这些顶层旧节点的 input 字段
    for k, v in api.items():
        for f, val in list(v['inputs'].items()):
            if isinstance(val, list) and isinstance(val[0], str) and not val[0] in api and not val[0].startswith('$'):
                del v['inputs'][f]
    # 同样清理指向已经不存在节点的字段（例如引用已删除的 ResolutionSelector 之类不会发生）
    savev = find_class(api, 'SaveVideo')[0]
    return wf, api, host, sg, top, prefix, main_id, main_ct, savev

def base_manifest(wf, api, host, sg, top, prefix, main_id, main_ct, savev, kind, tier, long_side, steps=4):
    if kind in ('i2v', 'flf2v'):
        cap = 'video.image2video'
    elif kind == 't2v':
        cap = 'video.text2video'
    elif kind == 'r2v':
        cap = 'video.reference2video'
    elif kind == 'avatar':
        cap = 'video.reference2video'
    else: raise ValueError(kind)

    params = {
        'prompt': {'inject': 'scalar', 'to': {'node': main_id, 'field': 'prompt'}},
        'width': {'inject': 'scalar', 'to': {'node': main_id, 'field': 'width'}},
        'height': {'inject': 'scalar', 'to': {'node': main_id, 'field': 'height'}},
        'length': {'inject': 'scalar', 'to': {'node': main_id, 'field': 'length'}},
        'seed': {'inject': 'scalar', 'to': {'node': find_class(api, 'SelfLiftH3Sampler')[0], 'field': 'seed'}},
        'prefix': {'inject': 'scalar', 'to': {'node': savev, 'field': 'filename_prefix'}},
    }
    if kind in ('i2v', 'flf2v'):
        params['first_frame'] = {'inject': 'image', 'via': 'node', 'node': 'LoadImage', 'to': {'node': main_id, 'field': 'first_frame'}}
        params['last_frame'] = {'inject': 'image', 'via': 'node', 'node': 'LoadImage', 'to': {'node': main_id, 'field': 'last_frame'}}
    elif kind == 'r2v':
        params['refs'] = {'inject': 'image', 'via': 'node', 'node': 'LoadImage',
                          'to': {'node': main_id, 'field': 'ref_images.ref_image_${i}'}, 'max': 6}
        params['ref_audios'] = {'inject': 'audio', 'via': 'node', 'node': 'LoadAudio', 'input': 'audio',
                                'to': {'node': main_id, 'field': 'ref_audios.ref_audio_${i}'}, 'max': 3}
    elif kind == 'avatar':
        params['refs'] = {'inject': 'image', 'via': 'node', 'node': 'LoadImage',
                          'to': {'node': main_id, 'field': 'ref_images.ref_image_${i}'}, 'max': 4}
        params['ref_audios'] = {'inject': 'audio', 'via': 'node', 'node': 'LoadAudio', 'input': 'audio',
                                'to': {'node': main_id, 'field': 'ref_audios.ref_audio_${i}'}, 'max': 3}

    assets = {k: {'kind': ('checkpoint' if k == 'unet' else ('lora' if k.startswith('lora') else ('clip' if k == 'clip' else ('vae' if 'vae' in k else 'other')))), 'default': v}
              for k, v in ASSETS.items()}

    mf = {
        'id': f'sulphur3-{kind}-{tier}',
        'version': 1,
        'capability': cap,
        'tier': tier,
        'group': f'sulphur3-{kind}',
        'runner': 'comfyui',
        'displayName': f'Sulphur3 融合模型 · {kind}（{tier}）',
        'description': f'来自 Spark 用户工作流 Sulphur3 系列（DMAD 4step + M3 LoRA 0.4 + SelfLift 3D latent 放大）；{tier} 档 · {long_side}px 长边',
        'output': {'mediaType': 'video', 'hasAudio': True},
        'assets': assets,
        'graph': api,
        'params': params,
        'modes': {tier: {'steps': steps, 'longSide': long_side}},
        'resolution': {'policy': 'aspect-ratio', 'snap': 32, 'longSide': long_side,
                       'default': {'fast': [832, 480], 'balanced': [1344, 768], 'quality': [1344, 768]}},
        'lengthGrid': [17, 5],
        'requiresNodes': sorted({v['class_type'] for v in api.values()}),
        'constraints': {'aspectRatios': ['16:9', '9:16', '1:1'], 'maxDurationFrames': 310, 'supportsSubtitles': False},
        'note': 'Spark 用户工作流转换；4 步蒸馏 + SelfLift 3D 潜空间放大。',
    }
    return mf

WF_FILES = {
    'i2v': ('Sulphur3融合模型-图生视频.json', 'i2v'),
    't2v': ('Sulphur3融合模型-文生视频.json', 't2v'),
    'r2v': ('Sulphur3融合模型-多图多音频.json', 'r2v'),
    'flf2v': ('Sulphur3融合模型-首尾帧生视频.json', 'flf2v'),
    'avatar': ('Sulphur3融合模型-音频驱动数字人.json', 'avatar'),
}

def generate(which=None, tiers=('fast', 'balanced', 'quality')):
    os.makedirs(OUTDIR, exist_ok=True)
    for kind, (fname, k) in WF_FILES.items():
        if which and kind not in which: continue
        wf, api, host, sg, top, prefix, main_id, main_ct, savev = gen_from_workflow(fname, k)
        longs = {'fast': 832, 'balanced': 1344, 'quality': 1344}
        for tier in tiers:
            mf = base_manifest(wf, api, host, sg, top, prefix, main_id, main_ct, savev, k, tier, longs[tier])
            p = os.path.join(OUTDIR, mf['id'] + '.json')
            json.dump(mf, open(p, 'w'), ensure_ascii=False, indent=1)
            print('wrote', p, 'nodes', len(mf['graph']))

if __name__ == '__main__':
    args = [a for a in sys.argv[1:]]
    if '--out' in args:
        i = args.index('--out')
        OUTDIR = args[i + 1]
        del args[i:i + 2]
    generate(which=args or None)
