#!/usr/bin/env python3
"""将 ComfyUI UI 格式（含 subgraph）的 workflow 转换为 API 格式（/prompt 可提交）。

用法: COMFY_BASE_URL=http://<comfy>:8188 python3 ui2api.py <input-ui.json> [output-api.json]
（需要 ComfyUI /object_info 拿到节点定义；本文件为参考实现，正式清单见 gen_s3_manifests.py）
"""
import json, os, sys, urllib.request

BASE = os.environ.get('COMFY_BASE_URL', 'http://127.0.0.1:8188').rstrip('/')

def fetch_object_info():
    with urllib.request.urlopen(BASE + '/object_info', timeout=60) as r:
        return json.load(r)

def widget_names(oi, class_type):
    """按前端 widget 顺序返回该类型节点的 widget 名字（非链接输入 + widgets）。"""
    info = oi.get(class_type)
    if not info:
        return None, None
    inp = info.get('input', {})
    required = inp.get('required', {}) or {}
    optional = inp.get('optional', {}) or {}
    order = info.get('input_order', {})
    req_order = order.get('required', list(required.keys()))
    opt_order = order.get('optional', list(optional.keys()))
    # widget 输入：类型为基本类型（COMBO/INT/FLOAT/STRING/BOOLEAN），且可能带 control_after_generate
    names = []
    for k in req_order + opt_order:
        spec = required.get(k) or optional.get(k)
        if not spec: continue
        t = spec[0]
        if isinstance(t, list) or t in ('INT','FLOAT','STRING','BOOLEAN','COMBO','COMFY_DYNAMICCOMBO_V3'):
            names.append(k)
    return names, info

def is_widget_special(class_type, name, info):
    return name in ('seed','noise_seed','control_after_generate')

def convert(workflow, oi):
    """返回 API prompt 字典。"""
    api = {}
    defs = {sg['id']: sg for sg in (workflow.get('definitions', {}) or {}).get('subgraphs', []) or []}
    top_nodes = workflow.get('nodes', [])
    top_links = {}
    for l in workflow.get('links', []):
        if isinstance(l, list):
            top_links[l[0]] = l  # [link_id, origin_id, origin_slot, target_id, target_slot, type]
        else:
            top_links[l['id']] = (l['id'], l['origin_id'], l['origin_slot'], l['target_id'], l['target_slot'], l.get('type'))
    def expand_links(links):
        out = {}
        for l in links:
            if isinstance(l, list):
                out[l[0]] = l
            else:
                out[l['id']] = (l['id'], l['origin_id'], l['origin_slot'], l['target_id'], l['target_slot'], l.get('type'))
        return out

    # ---- top level: for each node, if type in defs → recursively expand with id prefix ----
    # link map for top: link_id -> (origin_id, origin_slot)
    top_link_map = expand_links(workflow.get('links', []))
    # subgraph instance external wiring: node id → {input_link_id: ..., output link ids}
    def emit_node(node, prefix, sg=None, host_map=None):
        """把单个 UI 节点转为 API 节点。sg=所在的 subgraph 定义（用于解析内部链接）。
        host_map: 子图内部 link_id → 外部解析函数结果 (origin_id, origin_slot) 或 常量。"""
        ct = node['type']
        nid = prefix + str(node['id'])
        info = oi.get(ct)
        if not info:
            raise RuntimeError(f'未知节点类型 {ct}')
        names, _ = widget_names(oi, ct)
        inputs = {}
        wv = node.get('widgets_values') or []
        # widgets_values 与 widget 顺序对应；跳过 control_after_generate 的位置？
        # 前端 behavior: widgets_values 数组顺序对应 widget 顺序（含特殊 control widget 值如 "randomize"）
        wi = 0
        for nm in names:
            if wi < len(wv):
                # 跳过 upload 按钮占位（如 LoadImage 的 widgets_values=[file,'image']）
                if nm == 'image' and wv[wi] in ('image','upload') and wi < len(wv)-1:
                    wi += 1
                inputs[nm] = wv[wi]
                wi += 1
            # if there is control_after_generate next... in wv it appears after seed value
            # 前端把 control_after_generate 的值存在 widgets_values 里（seed 后一个）
            spec = (info.get('input', {}).get('required', {}).get(nm) or info.get('input', {}).get('optional', {}).get(nm))
            if nm in ('seed','noise_seed') and wi < len(wv) and isinstance(wv[wi], str) and wv[wi] in ('fixed','increment','decrement','randomize'):
                wi += 1
        # links into this node (from node['inputs'] link ids)
        for slot, inp in enumerate(node.get('inputs', []) or []):
            lid = inp.get('link')
            if lid is None: continue
            src = resolve_link(lid, host_map or top_link_map)
            if src is not None:
                if isinstance(src, list) and len(src) > 2:
                    if src[2] == '__needprefix__' and prefix:
                        inputs[inp['name']] = [prefix + str(src[0]), src[1]]
                    else:
                        inputs[inp['name']] = [src[0], src[1]]
                else:
                    inputs[inp['name']] = src
        return ct, inputs

    def resolve_link(lid, link_map):
        if lid not in link_map: return None
        e = link_map[lid]
        _, oid, oslot, tid, tslot, typ = e[:6]
        tag = e[6] if len(e) > 6 else '__raw__'
        if oid == -10:
            return ('__sginput__', oslot)
        if oid == -1:
            return None
        if tag in ('__ext__', '__raw__'):
            return [str(oid), oslot, '__already__']
        return [str(oid), oslot, '__needprefix__']

    # full expansion: we'll do a recursive walk producing api nodes with prefixed ids
    # Build all subgraph nodes into flat dict: prefix = f'{hostnodeid}_'
    def expand_instance(host_node, prefix):
        sg = defs[host_node['type']]
        sg_link_map = expand_links(sg.get('links', []))
        # map internal node id→new id
        # rewire: for links whose origin is -10 → external origin (host node's input links on top level)
        # first construct a merged link map for the subgraph with host input links replaced.
        host_inputs = host_node.get('inputs', []) or []
        # which host input slot corresponds to which external link:
        ext_for_slot = {}
        for slot, inp in enumerate(host_inputs):
            ext_for_slot[slot] = inp.get('link')  # top-level link id
        merged = {}
        for lid, l in sg_link_map.items():
            _, oid, oslot, tid, tslot, typ = l
            if oid == -10:
                # origin from external host input slot oslot
                extl = ext_for_slot.get(oslot)
                if extl is None: continue
                src = resolve_link(extl, top_link_map)
                if src and src[0] == '__sginput__': continue
                merged[lid] = (lid, src[0], src[1], tid, tslot, typ, '__ext__')
            else:
                merged[lid] = tuple(l) + ('__int__',)
        # also links that target host outputs (-20) are just termination; handle SaveVideo separately
        for n in sg.get('nodes', []):
            ct, inputs = emit_node(n, prefix, sg, merged)
            api[prefix + str(n['id'])] = {'class_type': ct, 'inputs': inputs}
        return sg, merged

    # iterate top-level nodes
    for node in top_nodes:
        ct = node['type']
        if ct in defs:
            expand_instance(node, str(node['id']) + '_')
        elif ct in ('Label (rgthree)', 'MarkdownNote', 'Note'):
            continue
        else:
            # non-subgraph top node (LoadImage, SaveVideo ...)
            ct2, inputs = emit_node(node, '', None, top_link_map)
            api[str(node['id'])] = {'class_type': ct2, 'inputs': inputs}

    # fix subgraph output→external: SaveVideo's video input links to subgraph host node outputs
    # top link map has link 1002: origin=1000 output slot 0 → SaveVideo. We need map subgraph output slot 0 → internal node output.
    for node in top_nodes:
        ct = node['type']
        if ct in defs:
            sg = defs[ct]
            # output slot 0 → internal node from sg links target_id -20
            for l in sg.get('links', []):
                if isinstance(l, dict) and l.get('target_id') == -20:
                    oslot = l.get('target_slot', 0)
                    internal_src = [str(node['id']) + '_' + str(l['origin_id']), l['origin_slot']]
                    # find top-level targets of host output slot oslot
                    for lid, lk in top_link_map.items():
                        _, oid, os_ , tid, tslot, typ = lk
                        if str(oid) == str(node['id']) and os_ == oslot:
                            tgt = api.get(str(tid))
                            if tgt:
                                # find input name by slot (top node input slot index)
                                tnode = next((x for x in top_nodes if str(x['id']) == str(tid)), None)
                                if tnode:
                                    inp = tnode['inputs'][tslot]
                                    tgt['inputs'][inp['name']] = internal_src
    return api

if __name__ == '__main__':
    wf = json.load(open(sys.argv[1]))
    oi = fetch_object_info()
    api = convert(wf, oi)
    out = sys.argv[2] if len(sys.argv) > 2 else None
    if out:
        json.dump(api, open(out, 'w'), ensure_ascii=False, indent=1)
        print('wrote', out, 'nodes:', len(api))
    else:
        print(json.dumps(api, ensure_ascii=False)[:1500])
