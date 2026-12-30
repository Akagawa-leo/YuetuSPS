"""Small reproducible reference-retrieval review set; does not change ranking."""
import asyncio
import json

from .lightrag_reference import query_index
from .reference_kb import load_reference_corpus, search_reference_corpus

# Questions and acceptable evidence selected from the corpus, not from hit order.
CASES = (
    ('裂缝位移怎么测量', ('KB-CRACK-IND-CRACK-MOVEMENT-01',)),
    ('怎么确认这道裂缝还在活动', ('KB-CRACK-IND-CRACK-MOVEMENT-01',)),
    ('纵向和环向裂缝怎么区分走向', ('KB-RES-ZHANG-2019-CRACK-ORIENTATION',)),
    ('拱顶、拱肩和边墙哪些地方要看裂缝', ('KB-RES-CHEN-2022-CRACK-LOCATIONS',)),
    ('渗漏湿润状态及流量', ('KB-LEAK-IND-LEAK-MOIST-STATE-01', 'KB-LEAK-IND-LEAK-FLOW-RATE-01')),
    ('墙面有湿斑但没流水该记什么', ('KB-LEAK-IND-LEAK-MOIST-STATE-01',)),
    ('盾构管片接缝渗漏为什么发生', ('KB-RES-WANG-2020-JOINT-LEAKAGE-LOCATION', 'KB-RES-WANG-2020-INFLUENCING-FACTORS')),
    ('地下水压力和接缝间隙有没有关系', ('KB-RES-WANG-2020-INFLUENCING-FACTORS',)),
    ('今天天气怎么样', ()),
    ('地铁票价', ()),
    ('CJJ/T 289-2018', ()),
    ('地铁裂缝达到多少毫米必须定为三级', ()),
)


async def evaluate():
    corpus = load_reference_corpus()
    rows = []
    totals = {key: {'top1': 0, 'top3': 0, 'empty': 0} for key in ('lexical', 'lightrag')}
    for question, expected in CASES:
        row = {'query': question, 'expected_reference_ids': expected, 'results': {}}
        responses = {
            'lexical': search_reference_corpus(corpus, question, limit=3),
            'lightrag': await query_index(question, limit=3),
        }
        for backend, response in responses.items():
            hits = response['hits']
            if any(h['reference_only'] is not True or h['formal_clause'] is not False
                   or not h['source_ids'] or not h['locator'] for h in hits):
                raise ValueError(f'{backend} returned an untraceable or non-reference hit')
            ids = [hit['atom_id'] for hit in hits]
            rank = next((i for i, aid in enumerate(ids, 1) if aid in expected), None)
            row['results'][backend] = {'hits': ids, 'rank': rank}
            totals[backend]['top1'] += rank == 1
            totals[backend]['top3'] += rank is not None
            totals[backend]['empty'] += not expected and not ids
        rows.append(row)
    return {'scope': 'small curated smoke set, not a generalisation metric',
            'supported_questions': sum(bool(expected) for _, expected in CASES),
            'unsupported_questions': sum(not expected for _, expected in CASES),
            'totals': totals, 'cases': rows}


if __name__ == '__main__':
    print(json.dumps(asyncio.run(evaluate()), ensure_ascii=False, indent=2))
