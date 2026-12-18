#!/usr/bin/env python3
"""把 Spark 上的 Sulphur3 UI 工作流（含 subgraph）转成插件 manifest（API 格式图 + params 注入声明）。"""
import json, os, sys, copy, urllib.request

BASE = os.environ.get('COMFY_BASE_URL', 'http://127.0.0.1:8188').rstrip('/')
_oi = None
def oi():
    global _oi
    if _oi is None:
        with urllib.request.urlopen(BASE + '/object_info', timeout=60) as r:
            _oi = json.load(r)
    return _oi

def widget_names(class_type):
    info = oi().get(class_type) or {}
    inp = info.get('input', {})
    required = inp.get('required', {}) or {}
    optional = inp.get('optional', {}) or {}
    order = info.get('input_order', {})
    req_order = order.get('required', list(required.keys()))
    opt_order = order.get('optional', list(optional.keys()))
    names = []
    for k in req_order + opt_order:
        spec = required.get(k) or optional.get(k)
        if not spec: continue
        t = spec[0]
        if isinstance(t, list) or t in ('INT','FLOAT','STRING','BOOLEAN','COMBO','COMFY_DYNAMICCOMBO_V3'):
            names.append(k)
    return names, info


def i_has_control(spec):
    """spec 是否声明 control_after_generate"""
    if not spec or len(spec) < 2: return False
    opts = spec[1] if isinstance(spec[1], dict) else {}
    return bool(opts.get('control_after_generate')) or bool(opts.get('control_after_generate', None))

def linkmap(links):
    out = {}
    for l in links:
        if isinstance(l, list):
            out[l[0]] = (l[0], l[1], l[2], l[3], l[4], l[5], '__raw__')
        else:
            out[l['id']] = (l['id'], l['origin_id'], l['origin_slot'], l['target_id'], l['target_slot'], l.get('type'), '__int__')
    return out

def emit_graph(wf):
    """展开 subgraph → {new_id: {class_type, inputs}}; 只保留 subgraph 内部 + 顶层非 subgraph 节点。
    返回 (api, host_node, sg, top_nodes)。"""
    defs = {sg['id']: sg for sg in (wf.get('definitions', {}) or {}).get('subgraphs', []) or []}
    top_nodes = wf.get('nodes', [])
    top_links = linkmap(wf.get('links', []))
    api = {}
    host_node = next((n for n in top_nodes if n['type'] in defs), None)
    sg = defs[host_node['type']]
    prefix = str(host_node['id']) + '_'
    sg_links = linkmap(sg.get('links', []))

    # 外部输入：host node 的 input slot → top link → origin
    host_input_links = []
    for inp in host_node.get('inputs', []) or []:
        lid = inp.get('link')
        host_input_links.append(top_links.get(lid))
    # 子图 input slot 名 → 外部 (origin_id, origin_slot) 或常量 None
    sg_inputs = sg.get('inputs', [])
    # merged: sg link id -> tuple(origin_id, origin_slot, tag)
    merged = {}
    for lid, e in sg_links.items():
        _, oid, oslot, tid, tslot, typ, tag = e
        if oid == -10:
            ext = host_input_links[oslot] if oslot < len(host_input_links) else None
            if ext is None: continue
            merged[lid] = (lid, ext[1], ext[2], tid, tslot, typ, '__ext__')
        else:
            merged[lid] = e

    def emit_node(node):
        ct = node['type']
        names, info = widget_names(ct)
        inputs = {}
        wv = node.get('widgets_values') or []
        wi = 0
        req = info.get('input', {}).get('required', {}) or {}
        opt = info.get('input', {}).get('optional', {}) or {}
        for nm in names:
            if wi < len(wv):
                if nm == 'image' and wv[wi] in ('image','upload') and wi < len(wv)-1:
                    wi += 1
                inputs[nm] = wv[wi]; wi += 1
                spec = req.get(nm) or opt.get(nm)
                # control_after_generate: seed 值后跟一个控制词（randomize/fixed/...）
                if nm in ('seed','noise_seed') and i_has_control(spec) and wi < len(wv) and wv[wi] in ('fixed','increment','decrement','randomize'):
                    wi += 1
        for inp in node.get('inputs', []) or []:
            lid = inp.get('link')
            if lid is None: continue
            e = merged.get(lid)
            if not e: continue
            _, oid, oslot, tid, tslot, typ, tag = e
            if tag == '__ext__':
                inputs[inp['name']] = [str(oid), oslot]   # 指向顶层外部节点（如 LoadImage / LoadAudio / host input）
            else:
                inputs[inp['name']] = [prefix + str(oid), oslot]
        return ct, inputs

    for n in sg.get('nodes', []):
        ct, inputs = emit_node(n)
        api[prefix + str(n['id'])] = {'class_type': ct, 'inputs': inputs}

    # 顶层非 subgraph 节点（LoadImage/LoadAudio/SaveVideo）
    for n in top_nodes:
        if n['type'] in defs: continue
        if n['type'] in ('Label (rgthree)','MarkdownNote','Note'): continue
        ct, inputs = emit_node_top(n, top_links)
        api[str(n['id'])] = {'class_type': ct, 'inputs': inputs}

    # 子图输出 → 外部：sg link target -20 → 顶层可达 target
    for e in sg_links.values():
        _, oid, oslot, tid, tslot, typ, tag = e
        if tid == -20:
            src = [prefix + str(oid), oslot]
            # host node output slot tslot → top link(s)
            for lk in top_links.values():
                _, loid, loslot, l_tid, ltslot, ltyp, ltag = lk
                if str(loid) == str(host_node['id']) and loslot == tslot:
                    tgt = api.get(str(l_tid))
                    if tgt:
                        tn = next(x for x in top_nodes if str(x['id']) == str(l_tid))
                        iname = tn['inputs'][ltslot]['name']
                        tgt['inputs'][iname] = src
    return api, host_node, sg, top_nodes

def emit_node_top(node, top_links):
    ct = node['type']
    names, info = widget_names(ct)
    inputs = {}
    wv = node.get('widgets_values') or []
    wi = 0
    for nm in names:
        if wi < len(wv):
            if nm == 'image' and wv[wi] in ('image','upload') and wi < len(wv)-1:
                wi += 1
            inputs[nm] = wv[wi]; wi += 1
    for inp in node.get('inputs', []) or []:
        lid = inp.get('link')
        if lid is None: continue
        e = top_links.get(lid)
        if not e: continue
        _, oid, oslot, tid, tslot, typ, tag = e
        inputs[inp['name']] = [str(oid), oslot]
    return ct, inputs

if __name__ == '__main__':
    f = sys.argv[1]
    wf = json.load(open(f))
    api, host, sg, top = emit_graph(wf)
    print(json.dumps(api, ensure_ascii=False, indent=0)[:400], '... nodes:', len(api))
