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
