import json
import tempfile
import unittest
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from assessment.contracts import ContractError
from assessment.lightrag_reference import PACKAGE_VERSION, build_index, query_index

try:
    HAS_LIGHTRAG = version('lightrag-hku') == PACKAGE_VERSION
except PackageNotFoundError:
    HAS_LIGHTRAG = False


class ReferenceIndexContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_index_does_not_silently_fall_back(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(ContractError, 'Build the index'):
                await query_index('裂缝位移', root=root)

    async def test_invalid_query_never_needs_an_index(self):
        for query, limit in [('', 3), ('!?', 3), ('裂缝', 0), ('渗漏', True)]:
            with self.subTest(query=query, limit=limit):
                with self.assertRaisesRegex(ContractError, 'Use a searchable query'):
                    await query_index(query, limit=limit)


@unittest.skipUnless(HAS_LIGHTRAG, 'Requires optional lightrag-hku==1.5.7')
class InstalledLightRagTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_index_round_trip_and_reference_boundary(self):
        with tempfile.TemporaryDirectory() as root:
            built = await build_index(root=root)
            self.assertFalse(built['reused'])
            self.assertFalse(built['formal_clauses'])
            self.assertEqual(built['atom_count'], 24)
            self.assertTrue((await build_index(root=root))['reused'])

            for query, expected in (
                ('裂缝位移怎么测量', 'KB-CRACK-IND-CRACK-MOVEMENT-01'),
                ('怎么核实裂缝是否还在张开', 'KB-CRACK-IND-CRACK-MOVEMENT-01'),
                ('侧墙潮湿，未见明显滴水，如何记录', 'KB-LEAK-IND-LEAK-MOIST-STATE-01'),
                ('墙面潮湿且流水，渗漏流量怎么测', 'KB-LEAK-IND-LEAK-FLOW-RATE-01'),
                ('渗漏湿润状态及流量', 'KB-LEAK-IND-LEAK-MOIST-STATE-01'),
                ('盾构管片接缝渗漏为什么发生', 'KB-RES-WANG-2020-JOINT-LEAKAGE-LOCATION'),
            ):
                with self.subTest(query=query):
                    report = await query_index(query, root=root)
                    self.assertEqual(report['status'], 'ok')
                    self.assertEqual(report['query'], query)
                    self.assertIn(expected, [hit['atom_id'] for hit in report['hits']])
                    for hit in report['hits']:
                        self.assertTrue(hit['source_ids'] and hit['locator'])
                        self.assertTrue(hit['reference_only'])
                        self.assertFalse(hit['formal_clause'])

            for query in ('今天天气怎么样', '地铁票价', 'CJJ/T 289-2018'):
                with self.subTest(query=query):
                    report = await query_index(query, root=root)
                    self.assertEqual(report['status'], 'no_match')
                    self.assertEqual(report['hits'], [])

            manifest = Path(built['index']) / 'manifest.json'
            manifest.write_text(json.dumps({'corpus_hash': 'stale'}), encoding='utf-8')
            with self.assertRaisesRegex(ContractError, 'Index incomplete or incompatible'):
                await query_index('裂缝位移', root=root)
