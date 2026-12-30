"""Loopback-only Qwen director: model selects beats; program owns factual speech."""
import http.client
import json

from .contracts import loads, require
from .planner import assemble_storyboard, claim_segment, plan

MODELS = ('qwen3.5:4b', 'qwen3.5:9b')
STYLES = {'wall_reveal': '从通道视角移向已观测墙位（示意）', 'wall_orbit': '沿墙面斜向移动展示已观测墙位（示意）'}


def _v2_direct(handoff: dict, baseline: dict, model: str, ask) -> tuple[dict | None, dict]:
    """Loopback LLM director: reorders beats/shots and rewrites narration only.

    The model never owns facts: claim bindings, labels and values stay as the
    deterministic template built them, and the verifier re-checks the result.
    """
    import copy
    from .verifier import verify_storyboard
    beats = [{"segment_id": s["segment_id"], "chapter": s["chapter"],
              "shots": [{"shot_id": sh["shot_id"], "sentences": [x["text"] for x in sh["narration_sentences"]]} for sh in s["shots"]]}
             for s in baseline["segments"]]
    payload = {"beats": beats, "rewritable_chapters": ["hook", "question", "first_inspection", "second_inspection", "incomparable", "judgment", "scenarios", "action"]}
    schema = {
        "type": "object", "additionalProperties": False, "required": ["order", "shot_order", "rewrites"],
        "properties": {
            "order": {"type": "array", "items": {"type": "string", "enum": [b["segment_id"] for b in beats]}, "minItems": len(beats), "maxItems": len(beats)},
            "shot_order": {"type": "object"},
            "rewrites": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                "required": ["shot_id", "sentence_index", "text"],
                "properties": {"shot_id": {"type": "string"}, "sentence_index": {"type": "integer"}, "text": {"type": "string"}}}},
        },
    }
    messages = [
        {"role": "system", "content": (
            "你是隧道巡检视频导演。你只能重组段落/镜头顺序，或把旁白句子改写得更像口语，绝不能编造事实、数字、单位、"
            "趋势判断或安全评级；不得删除不确定性措辞。order 必须是全部 segment_id 的排列，appendix 段落必须保持在最后；"
            "rewrites 里每句 text 必须中文、不超过 30 字、以句号结尾；没有把握就返回空 rewrites。只返回 JSON。")},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
    ]
    reply = ask(model, messages, schema)
    require(isinstance(reply, dict) and set(reply) == {"order", "shot_order", "rewrites"}, "invalid_qwen_shape")
    order = reply["order"]
    ids = [b["segment_id"] for b in beats]
    require(isinstance(order, list) and sorted(order) == sorted(ids), "invalid_qwen_order")
    appendix_ids = {s["segment_id"] for s in baseline["segments"] if s["chapter"] == "appendix"}
    if appendix_ids and len(ids) > len(appendix_ids):
        # The appendix stays the closing block; other chapters may be reordered.
        require(set(order[len(order) - len(appendix_ids):]) == appendix_ids, "invalid_qwen_order")
    by_id = {s["segment_id"]: s for s in baseline["segments"]}
    rewritable = set(payload["rewritable_chapters"])
    shots_by_id = {sh["shot_id"]: sh for s in baseline["segments"] for sh in s["shots"]}
    for row in reply["rewrites"]:
        require(isinstance(row, dict) and set(row) == {"shot_id", "sentence_index", "text"}, "invalid_qwen_shape")
        shot = shots_by_id.get(row["shot_id"])
        require(shot is not None, "unknown_shot_id")
        chapter = next(s["chapter"] for s in baseline["segments"] if shot in s["shots"])
        require(chapter in rewritable, "rewrite_not_allowed")
        idx = row["sentence_index"]
        require(isinstance(idx, int) and 0 <= idx < len(shot["narration_sentences"]), "invalid_sentence_index")
        text = row["text"].strip()
        require(1 <= len(text) <= 34 and text[-1] in "。！？", "invalid_rewrite", text)
    shot_order = reply["shot_order"]
    require(isinstance(shot_order, dict), "invalid_qwen_shape")
    doc = copy.deepcopy(baseline)
    for sid, wanted in shot_order.items():
        if sid not in by_id:
            continue
        segment = by_id[sid]
        have = [sh["shot_id"] for sh in segment["shots"]]
        require(isinstance(wanted, list) and sorted(wanted) == sorted(have), "invalid_shot_order", sid)
        lookup = {sh["shot_id"]: sh for sh in segment["shots"]}
        new_shots = [lookup[x] for x in wanted]
        segment_shots = new_shots
        doc["segments"][[s["segment_id"] for s in doc["segments"]].index(sid)]["shots"] = segment_shots
    for row in reply["rewrites"]:
        target = next(sh for seg in doc["segments"] for sh in seg["shots"] if sh["shot_id"] == row["shot_id"])
        sentence = target["narration_sentences"][row["sentence_index"]]
        subtitle = target.get("subtitle") or {}
        if subtitle.get("text") == sentence["text"]:
            subtitle["text"] = row["text"].strip()
        sentence["text"] = row["text"].strip()
    doc["segments"] = [doc["segments"][[s["segment_id"] for s in doc["segments"]].index(sid)] for sid in order]
    for i, segment in enumerate(doc["segments"], 1):
        segment["segment_id"] = f"S{i:03d}"
    for segment in doc["segments"]:
        segment["narration"] = "".join(x["text"] for sh in segment["shots"] for x in sh["narration_sentences"])
        segment["estimated_duration"] = round(sum(sh["duration_seconds"] for sh in segment["shots"]), 3)
    doc["planner"] = {**doc["planner"], "mode": "v2_director_llm", "llm_used": True, "model": model}
    report = verify_storyboard(doc, handoff)
    doc["planner"]["verifier"] = report
    return doc, {"status": "available", "model": model, "rewrites": len(reply["rewrites"]), "reordered": order != ids}


def direct_v2(handoff, baseline, *, model=None, ask=None):
    """Try the loopback director; return (storyboard|None, log). Never raises on unavailability."""
    import os
    model = model or os.environ.get("YUETU_QWEN_MODEL") or MODELS[0]
    if model not in MODELS:
        return None, {"status": "fallback", "reason": "unsupported_qwen_model", "model": model}
    try:
        doc, log = _v2_direct(handoff, baseline, model, ask or _ask_structured)
        return doc, log
    except (ValueError, OSError, TypeError, KeyError, http.client.HTTPException) as exc:
        return None, {"status": "fallback", "reason": getattr(exc, "code", type(exc).__name__), "model": model, "detail": str(exc)[:200]}


def _ask_structured(model, messages, schema):
    """Loopback Ollama call with a strict JSON schema (no tools, offline)."""
    conn = http.client.HTTPConnection('127.0.0.1', 11434, timeout=240)
    try:
        body = dict(model=model, stream=False, think=False, format=schema, options={'temperature': 0, 'num_predict': 1024}, messages=messages)
        conn.request('POST', '/api/chat', json.dumps(body).encode(), {'Content-Type': 'application/json'})
        r = conn.getresponse()
        require(r.status == 200, 'ollama_http_error', str(r.status))
        raw = r.read(131073)
        require(len(raw) <= 131072, 'ollama_response_too_large')
        return loads(loads(raw.decode())['message']['content'])
    finally:
        conn.close()


def _ask(model, payload):
    conn = http.client.HTTPConnection('127.0.0.1', 11434, timeout=240)
    try:
        beats = [b['id'] for b in payload['beats']]
        eligible = payload['capture_eligible']
        schema = {'type':'object','additionalProperties':False,'required':['order','motion','style'], 'properties':{
            'order':{'type':'array','items':{'type':'string','enum':beats},'minItems':len(beats),'maxItems':len(beats),'uniqueItems':True},
            'motion':{'enum':eligible or [None]}, 'style':{'enum':list(STYLES)}}}
        body = dict(model=model, stream=False, think=False, format=schema, options={'temperature': 0, 'num_predict': 768}, messages=[
            {'role':'system','content':f'你是隧道巡检视频导演。order 必须包含全部 {len(beats)} 个段落（{", ".join(beats)}），每个恰好出现一次，允许调整顺序。motion 只从 capture_eligible 中选一个，空列表则为 null。style 用 wall_reveal 或 wall_orbit。只返回这三个 JSON 字段，不生成技术结论。'},
            {'role':'user','content':json.dumps(payload, ensure_ascii=False)}])
        conn.request('POST', '/api/chat', json.dumps(body).encode(), {'Content-Type':'application/json'})
        r = conn.getresponse()
        require(r.status == 200, 'ollama_http_error', str(r.status))
        raw = r.read(131073)
        require(len(raw) <= 131072, 'ollama_response_too_large')
        return loads(loads(raw.decode())['message']['content'])
    finally:
        conn.close()


def direct(handoff, duration=90, model=MODELS[0], ask=_ask):
    require(model in MODELS, 'unsupported_qwen_model')
    baseline = plan(handoff, target_duration_seconds=duration)
    claims = {c['claim_id']:c for c in handoff['claims']}
    lookup = {f'B{i}':s for i,s in enumerate(baseline['segments'][1:],1)}
    eligible = {k for k,s in lookup.items() if len(s['claim_ids']) == 1 and claims[s['claim_ids'][0]]['type']=='observation' and (s['shot_requests'][0].get('target') or {}).get('wall') in ('left','right')}
    payload = {'beats':[{'id':k,'type':claims[s['claim_ids'][0]]['type'],'text':s['narration']} for k,s in lookup.items()], 'capture_eligible': sorted(eligible)}
    try:
        reply = ask(model,payload)
        require(isinstance(reply,dict) and set(reply)=={'order','motion','style'},'invalid_qwen_shape')
        order = reply['order']
        require(isinstance(order,list) and all(isinstance(k,str) for k in order) and len(order)==len(lookup) and set(order)==set(lookup),'invalid_qwen_order')
        require((isinstance(reply['motion'],str) and reply['motion'] in eligible) if eligible else reply['motion'] is None,'invalid_qwen_motion')
        require(isinstance(reply['style'],str) and reply['style'] in STYLES,'invalid_qwen_style')
        segments = [baseline['segments'][0]]
        for k in order:
            original = lookup[k]
            motion = k == reply['motion']
            seg = claim_segment(handoff, f'S{len(segments)+1:03d}', [claims[c] for c in original['claim_ids']], original['narration'], STYLES[reply['style']] if motion else original['visual_goal'])
            if motion:
                seg['shot_requests'][0]['motion_style'] = reply['style']
            segments.append(seg)
        return assemble_storyboard(handoff,duration,segments, {'mode':'local_qwen_direction','llm_used':True,'model':model,'factual_narration':'frozen_claims'}), {'status':'available','model':model,'direction':reply}
    except (ValueError, OSError, TypeError, KeyError, http.client.HTTPException) as exc:
        baseline['planner']['fallback_reason'] = getattr(exc,'code', type(exc).__name__)
        return baseline, {'status':'fallback','model':model,'reason':baseline['planner']['fallback_reason']}