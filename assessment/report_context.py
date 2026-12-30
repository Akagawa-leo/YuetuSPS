"""Reference citations and optional review via a deployment API preset."""
from __future__ import annotations

import http.client
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from .contracts import ContractError, load_json_file, loads_strict
from .reference_kb import corpus_content_hash, load_reference_corpus, search_reference_corpus

_PRESET_PATH = Path(__file__).resolve().parent.parent / 'LocalData' / 'AssessmentModelPreset.json'
_QUERIES = {
    'crack': ('裂缝位移监测 复测', '公路隧道衬砌裂缝走向分类'),
    'water': ('渗漏湿润状态 现场观察', '盾构管片接缝渗漏影响因素'),
}


def reference_excerpts(facts):
    """Only the curated corpus is searched; sample notes and standards never enter."""
    groups = sorted({fact['category_group'] for fact in facts} & _QUERIES.keys())
    if not groups:
        return {'status': 'no_match', 'citations': []}
    try:
        corpus = load_reference_corpus()
        sources = {s['source_id']: s for s in corpus['source_attribution'] + corpus['research_references']}
        citations = []
        for group in groups:
            for query, origin in zip(_QUERIES[group], ('fmea_chain', 'research_reference')):
                found = search_reference_corpus(corpus, query)
                hit = next((h for h in found['hits'] if h['category'] == group
                            and h['origin'] == origin and h['topic'] != 'intervention'), None)
                if hit is None or any(c['id'] == hit['atom_id'] for c in citations):
                    continue
                source = sources[hit['source_ids'][0]]
                locator = hit['locator']
                url = source.get('url')
                if url is None:
                    url = '{}/blob/{}/{}'.format(source['upstream_repository'], source['upstream_commit'], source['upstream_path'])
                citations.append({'id': hit['atom_id'], 'title': hit['title'], 'context': hit['content'],
                                  'source_id': source['source_id'], 'url': url,
                                  'locator': locator.get('section') or f"{locator['chain_id']} / {locator['item_id']}",
                                  'reference_only': True})
    except ContractError:
        return {'status': 'unavailable', 'citations': []}
    return {'status': 'available' if citations else 'no_match', 'citations': citations,
            'corpus_version': corpus['corpus_version'], 'corpus_hash': corpus_content_hash(corpus)}


def model_review(report, env=None):
    """Let an explicitly configured OpenAI-compatible model rank approved options.

    No free text is accepted back: measurements, causes and grading cannot be
    written by the model. Model failure does not change the rule report.
    """
    env = os.environ if env is None else env
    if not _PRESET_PATH.is_file():
        return {'status': 'disabled'}
    try:
        config = load_json_file(_PRESET_PATH)
        if (not isinstance(config, dict) or config.keys() != {'enabled', 'endpoint', 'model', 'api_key_env'}
                or type(config['enabled']) is not bool
                or not all(type(config[k]) is str for k in ('endpoint', 'model', 'api_key_env'))):
            raise ValueError('invalid API preset')
        if not config['enabled']:
            return {'status': 'disabled'}
        model = config['model'].strip()
        endpoint_text = config['endpoint'].strip()
        endpoint = urlsplit(endpoint_text)
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,99}', model)
                or len(endpoint_text) > 512 or any(ord(c) <= 32 or ord(c) >= 127 for c in endpoint_text)
                or '\\' in endpoint_text or endpoint.scheme != 'https' or not endpoint.hostname
                or endpoint.username is not None or endpoint.password is not None
                or endpoint.query or endpoint.fragment or not endpoint.path.endswith('/chat/completions')
                or not re.fullmatch(r'[A-Z_][A-Z0-9_]{0,99}', config['api_key_env'])):
            raise ValueError('invalid API preset')
        port = endpoint.port if endpoint.port is not None else 443
        if not 1 <= port <= 65535:
            raise ValueError('invalid port')
        key = env.get(config['api_key_env'], '').strip()
        if not key:
            return {'status': 'missing_key', 'model': model}
        if len(key) > 2048 or any(ord(c) <= 32 or ord(c) >= 127 for c in key):
            raise ValueError('invalid API key format')
    except (ContractError, OSError, ValueError):
        return {'status': 'invalid_config'}

    citations = {c['id']: c for c in report['knowledge_references']['citations']}
    actions = report['followup_actions']
    if not citations or not actions:
        return {'status': 'no_evidence', 'model': model}
    # Only structural flags and vetted options go to the configured endpoint, not files,
    # photos, positions, dates, observation ids, or the raw archive.
    evidence = {'rule_status': report['status'],
                'gaps': sorted({g['code'] for g in report['missing_evidence'] if g.get('blocking')}),
                'comparability': [{'metric': c['metric'], 'comparable': c['comparable']} for c in report['changes']],
                'references': [{'id': k, 'title': v['title'], 'context': v['context']} for k, v in citations.items()],
                'actions': [{'number': n, 'text': a} for n, a in enumerate(actions, 1)]}
    messages = [
        {'role': 'system', 'content': 'Arrange supporting reference directions and follow-up actions, do not diagnose. Return only a JSON object with two arrays: reference_ids (1–2 supplied IDs), action_numbers (1–3 supplied numbers), ordered by relevance. No other keys or text.'},
        {'role': 'user', 'content': json.dumps(evidence, ensure_ascii=False)},
    ]
    body = json.dumps({'model': model, 'messages': messages, 'stream': False, 'max_tokens': 256},
                      ensure_ascii=False).encode('utf-8')
    connection = http.client.HTTPSConnection(endpoint.hostname, port, timeout=25)
    try:
        connection.request('POST', endpoint.path, body=body,
                           headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
        response = connection.getresponse()
        if response.status != 200:
            return {'status': 'unavailable', 'model': model}
        raw = response.read(32769)
        if len(raw) > 32768:
            raise ValueError('oversized model response')
        envelope = loads_strict(raw.decode('utf-8'))
        message = envelope['choices'][0]['message']
        if not isinstance(message['content'], str):
            raise ValueError('invalid model message')
        selected = loads_strict(message['content'])
        if not isinstance(selected, dict) or selected.keys() != {'reference_ids', 'action_numbers'}:
            raise ValueError('unknown output keys')
        refs, numbers = selected['reference_ids'], selected['action_numbers']
        if not isinstance(refs, list) or not 1 <= len(refs) <= 2 or not all(type(x) is str and x in citations for x in refs):
            raise ValueError('unknown reference')
        if not isinstance(numbers, list) or not 1 <= len(numbers) <= 3 or not all(type(n) is int and 1 <= n <= len(actions) for n in numbers):
            raise ValueError('unknown action')
        return {'status': 'available', 'model': model, 'reference_ids': list(dict.fromkeys(refs)),
                'prioritized_actions': [actions[n - 1] for n in dict.fromkeys(numbers)]}
    except (OSError, http.client.HTTPException):
        return {'status': 'unavailable', 'model': model}
    except (ContractError, ValueError, KeyError, IndexError, TypeError):
        return {'status': 'invalid_response', 'model': model}
    finally:
        connection.close()


CANDIDATE_MODE = "candidate_explanations_v1"
CANDIDATE_KEYS = {
    "mechanism_id",
    "support_slots",
    "counter_slots",
    "limitation",
    "verification_id",
    "proposed_check",
}
MAX_CANDIDATES = 3
MAX_SLOTS = 3
MAX_PLAIN_TEXT = 160
_ASCII_FORBIDDEN = set('<>[]{}|\\`~^*_#/%@$+=&"\'\t\r\n')
_BANNED_TERMS = (
    "评级", "等级", "阈值", "评分", "安全", "风险等级", "诊断", "确诊", "证实",
    "确定为", "已确认", "确认是", "必须", "立即", "马上", "自动", "维修", "修复",
    "加固", "拆除", "更换", "处置", "概率", "百分比", "大于", "小于", "超过",
    "低于", "至少", "最高", "最低", "毫米", "厘米", "danger", "rating", "threshold",
    "diagnos", "confirmed", "must ", "immediately", "repair", "replace", "demolish",
    "auto", "probability", "percent", "http", "www.",
)


def _load_candidate_endpoint(env):
    """Validate the opt-in HTTPS preset; never writes to the preset file."""
    if not _PRESET_PATH.is_file():
        return {"status": "disabled"}
    try:
        config = load_json_file(_PRESET_PATH)
        if (not isinstance(config, dict) or config.keys() != {'enabled', 'endpoint', 'model', 'api_key_env'}
                or type(config['enabled']) is not bool
                or not all(type(config[k]) is str for k in ('endpoint', 'model', 'api_key_env'))):
            raise ValueError('invalid API preset')
        if not config['enabled']:
            return {'status': 'disabled'}
        model = config['model'].strip()
        endpoint_text = config['endpoint'].strip()
        endpoint = urlsplit(endpoint_text)
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,99}', model)
                or len(endpoint_text) > 512 or any(ord(c) <= 32 or ord(c) >= 127 for c in endpoint_text)
                or '\\' in endpoint_text or endpoint.scheme != 'https' or not endpoint.hostname
                or endpoint.username is not None or endpoint.password is not None
                or endpoint.query or endpoint.fragment or not endpoint.path.endswith('/chat/completions')
                or not re.fullmatch(r'[A-Z_][A-Z0-9_]{0,99}', config['api_key_env'])):
            raise ValueError('invalid API preset')
        port = endpoint.port if endpoint.port is not None else 443
        if not 1 <= port <= 65535:
            raise ValueError('invalid port')
        key = env.get(config['api_key_env'], '').strip()
        if not key:
            return {'status': 'missing_key', 'model': model}
        if len(key) > 2048 or any(ord(c) <= 32 or ord(c) >= 127 for c in key):
            raise ValueError('invalid API key format')
    except (ContractError, OSError, ValueError):
        return {'status': 'invalid_config'}
    return {'status': 'configured', 'model': model, 'endpoint': endpoint, 'port': port, 'key': key}


def _num_text(value, unit):
    if value is None:
        return "未记录"
    if isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        if text in {"", "-0"}:
            text = "0"
    else:
        text = str(value)
    return f"{text} {unit}"


def _safe_plain_text(value, label):
    if not isinstance(value, str):
        raise ValueError(f"{label}: expected string")
    text = value.strip()
    if not text or len(text) > MAX_PLAIN_TEXT:
        raise ValueError(f"{label}: invalid length")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ValueError(f"{label}: control character")
    if re.search(r"[0-9０-９]", text):
        raise ValueError(f"{label}: digits/values are not allowed in model prose")
    for ch in text:
        if ch in _ASCII_FORBIDDEN:
            raise ValueError(f"{label}: markup/code character not allowed")
    lowered = text.lower()
    for term in _BANNED_TERMS:
        if term in lowered:
            raise ValueError(f"{label}: unsupported term {term!r}")
    return text


def _candidate_catalog(report):
    """Build deterministic, de-identified evidence slots and mechanism/check options."""
    from .references import CURATED_CHAINS

    baseline_day = report["baseline_day"]
    facts = report.get("observed_facts") or []
    rules = report.get("rule_results") or []
    gaps = report.get("missing_evidence") or []
    formal = report.get("formal_clause_context") or {}
    actions = report.get("followup_actions") or []

    slots = {}
    payload_slots = []
    counter = 0

    def add_slot(slot_id, kind, ref, text, payload, supportable):
        nonlocal counter
        counter += 1
        slots[slot_id] = {
            "slot": slot_id,
            "kind": kind,
            "ref": ref,
            "text": text,
            "supportable": supportable,
        }
        payload_slots.append(payload)

    obs_index = rule_index = gap_index = clause_index = 0
    for fact in facts:
        obs_index += 1
        slot_id = f"OBS-{obs_index}"
        day_role = "baseline" if fact.get("day") == baseline_day else "review"
        text = (
            f"{fact.get('day')} 观测 {fact.get('id')}（{fact.get('category')}）："
            f"长度 {_num_text(fact.get('lengthMm'), 'mm')}，"
            f"宽度 {_num_text(fact.get('widthMm'), 'mm')}，"
            f"面积 {_num_text(fact.get('areaCm2'), 'cm2')}；"
            f"覆盖状态 {fact.get('coverage_state')}；"
            f"标定 {fact.get('calibration_version') or '未记录'}；"
            f"镜头状态 {fact.get('camera_status') or '未记录'}。"
        )
        add_slot(
            slot_id, "observation", fact.get("id"), text,
            {
                "slot": slot_id,
                "kind": "observation",
                "group": fact.get("category_group"),
                "day_role": day_role,
                "length_recorded": fact.get("lengthMm") is not None,
                "width_recorded": fact.get("widthMm") is not None,
                "area_recorded": fact.get("areaCm2") is not None,
                "coverage_state": fact.get("coverage_state"),
                "calibration_recorded": bool(fact.get("calibration_version")),
                "camera_status_valid": fact.get("camera_status") in (None, "ok"),
            },
            True,
        )
    for rule in rules:
        rule_index += 1
        slot_id = f"RULE-{rule_index}"
        day = rule.get("day")
        day_role = "global" if not day else ("baseline" if day == baseline_day else "review")
        text = (
            f"规则 {rule.get('rule_id')}（{day or '全局'}）："
            f"{rule.get('state')} — {rule.get('message')}"
        )
        add_slot(
            slot_id, "rule", rule.get("rule_id"), text,
            {
                "slot": slot_id,
                "kind": "rule",
                "rule_id": rule.get("rule_id"),
                "state": rule.get("state"),
                "day_role": day_role,
            },
            True,
        )
    for gap in gaps:
        if gap.get("reference_only") is True or gap.get("source_type") in {"reference_seed", "reference_seed_unavailable"}:
            continue
        gap_index += 1
        slot_id = f"GAP-{gap_index}"
        day = gap.get("day")
        day_role = "global" if not day else ("baseline" if day == baseline_day else "review")
        text = f"证据缺口 {gap.get('code')}（{day or '全局'}）：{gap.get('message')}"
        add_slot(
            slot_id, "gap", gap.get("code"), text,
            {
                "slot": slot_id,
                "kind": "gap",
                "code": gap.get("code"),
                "blocking": bool(gap.get("blocking")),
                "day_role": day_role,
            },
            False,
        )
    if formal.get("status") == "available":
        for clause in formal.get("clauses") or []:
            clause_index += 1
            slot_id = f"CLAUSE-{clause_index}"
            body = clause.get("excerpt") if clause.get("content_mode") == "short_original_excerpt" else clause.get("reference_note")
            text = (
                f"正式条款 {clause.get('clause_id')}（{clause.get('source_id')} "
                f"{clause.get('source_version')}，{clause.get('locator')}）：{body}"
            )
            add_slot(
                slot_id, "formal_clause", clause.get("clause_id"), text,
                {
                    "slot": slot_id,
                    "kind": "formal_clause",
                    "clause_id": clause.get("clause_id"),
                    "source_id": clause.get("source_id"),
                    "locator": clause.get("locator"),
                    "language": clause.get("language"),
                    "content_mode": clause.get("content_mode"),
                    "text": body,
                },
                True,
            )

    groups = []
    for fact in facts:
        group = fact.get("category_group")
        if group in {"crack", "water"} and group not in groups:
            groups.append(group)
    groups.sort()
    if not groups:
        for group in (report.get("overall_analysis") or {}).get("defect_groups") or []:
            if group in {"crack", "water"} and group not in groups:
                groups.append(group)
        groups.sort()

    reference_by_chain = {
        entry.get("chain_id"): entry for entry in report.get("reference_context") or []
    }
    mechanisms = []
    for group in groups:
        chain_id = CURATED_CHAINS.get(group)
        entry = reference_by_chain.get(chain_id) if chain_id else None
        if not entry:
            continue
        mechanism = entry.get("mechanism") or {}
        component = entry.get("component") or {}
        mechanism_id = mechanism.get("mechanism_id")
        if not isinstance(mechanism_id, str) or not mechanism_id:
            continue
        label = f"{component.get('name_zh') or component.get('name') or chain_id}：" \
                f"{mechanism.get('summary_zh') or mechanism.get('category') or mechanism_id}"
        mechanisms.append(
            {
                "id": mechanism_id,
                "group": group,
                "label": label,
                "reference_only": True,
                "chain_id": chain_id,
                "source_ids": list(entry.get("source_ids") or []),
            }
        )
    mechanisms.append(
        {
            "id": "MECH-UNDETERMINED",
            "group": "any",
            "label": "机制未确定：现有证据不足以区分，需先补充验证（非诊断结论）",
            "reference_only": False,
            "chain_id": None,
            "source_ids": [],
        }
    )

    verification_options = []
    seen_actions = set()
    for action in actions:
        if not isinstance(action, str) or not action.strip() or action in seen_actions:
            continue
        seen_actions.add(action)
        verification_options.append({"id": f"V{len(verification_options) + 1}", "text": action})
        if len(verification_options) >= 6:
            break

    payload = {
        "defect_groups": groups,
        "rule_status": report.get("status"),
        "unresolved_conflict": _has_unresolved_conflict(report),
        "evidence_slots": payload_slots,
        "mechanisms": [
            {"id": item["id"], "group": item["group"], "label": item["label"]}
            for item in mechanisms
        ],
        "verification_options": verification_options,
    }
    return slots, mechanisms, verification_options, payload


def _has_unresolved_conflict(report) -> bool:
    if report.get("status") == "needs_review" or report.get("pending_review"):
        return True
    for gap in report.get("missing_evidence") or []:
        if gap.get("code") in {"archive_association_paused", "pending_review"}:
            return True
    return False


def _parse_candidate_output(selected, slots, mechanisms, verification_options, conflict):
    if not isinstance(selected, dict) or set(selected) != {"candidates"}:
        raise ValueError("unknown output keys")
    raw = selected["candidates"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_CANDIDATES:
        raise ValueError("invalid candidate count")
    mechanism_by_id = {item["id"]: item for item in mechanisms}
    option_by_id = {item["id"]: item for item in verification_options}
    supportable = {slot_id for slot_id, entry in slots.items() if entry["supportable"]}
    seen_mechs = set()
    candidates = []
    proposed_checks = []
    for index, item in enumerate(raw, 1):
        if not isinstance(item, dict) or set(item) != CANDIDATE_KEYS:
            raise ValueError("candidate keys invalid")
        mechanism_id = item["mechanism_id"]
        if type(mechanism_id) is not str or mechanism_id not in mechanism_by_id:
            raise ValueError("unknown mechanism")
        if mechanism_id in seen_mechs:
            raise ValueError("duplicate mechanism")
        seen_mechs.add(mechanism_id)
        support_slots = item["support_slots"]
        if (not isinstance(support_slots, list) or not 1 <= len(support_slots) <= MAX_SLOTS
                or len(set(support_slots)) != len(support_slots)
                or not all(type(x) is str and x in supportable for x in support_slots)):
            raise ValueError("invalid support slots")
        counter_slots = item["counter_slots"]
        if (not isinstance(counter_slots, list) or len(counter_slots) > MAX_SLOTS
                or len(set(counter_slots)) != len(counter_slots)
                or not all(type(x) is str and x in slots for x in counter_slots)):
            raise ValueError("invalid counter slots")
        if set(support_slots) & set(counter_slots):
            raise ValueError("contradictory support/counter slots")
        limitation = _safe_plain_text(item["limitation"], "limitation")
        verification_id = item["verification_id"]
        proposed_check = item["proposed_check"]
        if (verification_id is None) == (proposed_check is None):
            raise ValueError("verification must be exactly one of id or proposed check")
        if verification_id is not None:
            if type(verification_id) is not str or verification_id not in option_by_id:
                raise ValueError("unknown verification option")
            verification = {
                "kind": "existing_option",
                "id": verification_id,
                "text": option_by_id[verification_id]["text"],
            }
        else:
            text = _safe_plain_text(proposed_check, "proposed_check")
            verification = {"kind": "proposed_check", "id": None, "text": text}
            if text not in proposed_checks:
                proposed_checks.append(text)
        mechanism = mechanism_by_id[mechanism_id]
        candidates.append(
            {
                "candidate_id": f"CAND-{index}",
                "mechanism_id": mechanism_id,
                "mechanism_label": mechanism["label"],
                "mechanism_reference_only": bool(mechanism["reference_only"]),
                "mechanism_group": mechanism["group"],
                "support": [
                    {key: slots[s][key] for key in ("slot", "kind", "ref", "text")}
                    for s in support_slots
                ],
                "counter_evidence": [
                    {key: slots[s][key] for key in ("slot", "kind", "ref", "text")}
                    for s in counter_slots
                ],
                "limitation": limitation,
                "verification": verification,
                "definitive": False,
                "conflict_not_definitive": conflict,
            }
        )
    return candidates, proposed_checks


def model_candidate_review(report, env=None):
    """Ask one explicitly configured HTTPS model for evidence-bound candidate explanations.

    The model only selects trusted evidence slots, known mechanism vocabulary and
    either a known verification option or bounded new check text.  The program
    renders all evidence text from the canonical report; model prose may not
    contain digits, markup, ratings, thresholds, diagnoses or automatic actions.
    Model failure never changes the canonical rule report.
    """
    env = os.environ if env is None else env
    preset = _load_candidate_endpoint(env)
    if preset["status"] != "configured":
        return preset
    model = preset["model"]
    slots, mechanisms, verification_options, payload = _candidate_catalog(report)
    if not any(entry["supportable"] for entry in slots.values()):
        return {"status": "no_evidence", "mode": CANDIDATE_MODE, "model": model}
    conflict = _has_unresolved_conflict(report)
    messages = [
        {
            "role": "system",
            "content": (
                "You produce evidence-bound candidate explanations, not diagnoses. "
                "Return only one JSON object {\"candidates\":[...]} with 1-3 items. "
                "Each item has exactly: mechanism_id (from supplied mechanisms), "
                "support_slots (1-3 supplied observation/rule/formal_clause slots), "
                "counter_slots (0-3 supplied slots, disjoint from support), "
                "limitation (short plain-language limitation), verification_id "
                "(from supplied verification_options) or proposed_check (new short "
                "plain-language check), exactly one of the two non-null. "
                "Never include numbers, units, markup, ratings, severity levels, "
                "thresholds, confirmed causes, safety conclusions or automatic actions. "
                "If unresolved_conflict is true, present every candidate as provisional."
            ),
        },
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    body = json.dumps(
        {"model": model, "messages": messages, "stream": False, "max_tokens": 640},
        ensure_ascii=False,
    ).encode("utf-8")
    connection = http.client.HTTPSConnection(preset["endpoint"].hostname, preset["port"], timeout=25)
    try:
        connection.request(
            "POST",
            preset["endpoint"].path,
            body=body,
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + preset["key"]},
        )
        response = connection.getresponse()
        if response.status != 200:
            return {"status": "unavailable", "mode": CANDIDATE_MODE, "model": model}
        raw = response.read(32769)
        if len(raw) > 32768:
            raise ValueError("oversized model response")
        envelope = loads_strict(raw.decode("utf-8"))
        message = envelope["choices"][0]["message"]
        if not isinstance(message["content"], str):
            raise ValueError("invalid model message")
        selected = loads_strict(message["content"])
        candidates, proposed_checks = _parse_candidate_output(
            selected, slots, mechanisms, verification_options, conflict
        )
        return {
            "status": "available",
            "mode": CANDIDATE_MODE,
            "model": model,
            "canonical_report_affected": False,
            "candidate_status": "unconfirmed_candidate_explanation",
            "definitive": False,
            "unresolved_conflict": conflict,
            "conflict_not_definitive": conflict,
            "formal_clause_status": (report.get("formal_clause_context") or {}).get("status"),
            "candidates": candidates,
            "proposed_checks": proposed_checks,
            "notes": [
                "模型候选解释与规则报告分离保存，不覆盖规则研判、事实、变化趋势、总体分析或未来风险。",
                "候选解释未经证实，不是诊断、病因确认、安全评级、阈值或自动处置指令；证据文本由程序按可信槽位渲染。",
            ],
        }
    except (OSError, http.client.HTTPException):
        return {"status": "unavailable", "mode": CANDIDATE_MODE, "model": model}
    except (ContractError, ValueError, KeyError, IndexError, TypeError):
        return {"status": "invalid_response", "mode": CANDIDATE_MODE, "model": model}
    finally:
        connection.close()
