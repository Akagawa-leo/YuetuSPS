import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assessment.contracts import validate_request
from assessment.report import build_report
from assessment.report_context import model_review


class ReportContextTests(unittest.TestCase):
    def setUp(self):
        fixture = Path(__file__).resolve().parents[1] / 'examples' / 'snapshot_crack_gap.json'
        self.report, _ = build_report(validate_request(json.loads(fixture.read_text(encoding='utf-8'))))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.preset = Path(temp.name) / 'preset.json'
        override = patch('assessment.report_context._PRESET_PATH', self.preset)
        override.start()
        self.addCleanup(override.stop)
        self.env = {'ASSESSMENT_TEST_KEY': 'not-a-real-key'}

    def write_preset(self, **overrides):
        config = {'enabled': True, 'endpoint': 'https://model.example.test/v1/chat/completions',
                  'model': 'test', 'api_key_env': 'ASSESSMENT_TEST_KEY', **overrides}
        self.preset.write_text(json.dumps(config), encoding='utf-8')

    def test_report_links_traceable_reference_only_material(self):
        knowledge = self.report['knowledge_references']
        self.assertEqual(knowledge['status'], 'available')
        self.assertEqual(len(knowledge['corpus_hash']), 64)
        self.assertIn('KB-CRACK-IND-CRACK-MOVEMENT-01', [c['id'] for c in knowledge['citations']])
        self.assertTrue(all(c['url'].startswith('https://') and c['locator'] and c['reference_only']
                            for c in knowledge['citations']))
        self.assertTrue(all(change['trend'] is None for change in self.report['changes']))

    def test_disabled_missing_key_and_cleartext_refuse_to_connect(self):
        with patch('assessment.report_context.http.client.HTTPSConnection') as connection:
            self.assertEqual(model_review(self.report, {'YUETU_ASSESSMENT_MODEL': 'legacy'}), {'status': 'disabled'})
            self.write_preset(enabled=False)
            self.assertEqual(model_review(self.report, {}), {'status': 'disabled'})
            self.write_preset()
            self.assertEqual(model_review(self.report, {})['status'], 'missing_key')
            self.write_preset(endpoint='http://127.0.0.1:11434/v1/chat/completions')
            self.assertEqual(model_review(self.report, self.env)['status'], 'invalid_config')
            connection.assert_not_called()

    def test_model_can_only_select_known_refs_and_actions(self):
        citation = self.report['knowledge_references']['citations'][0]['id']
        before = json.dumps(self.report, sort_keys=True)
        self.write_preset()
        with patch('assessment.report_context.http.client.HTTPSConnection') as connection:
            peer = connection.return_value
            response = peer.getresponse.return_value
            response.status = 200

            def set_answer(value):
                response.read.return_value = json.dumps({'choices': [{'message': {'content': json.dumps(value)}}]}).encode()

            set_answer({'reference_ids': [citation], 'action_numbers': [2]})
            result = model_review(self.report, self.env)
            self.assertEqual(result['reference_ids'], [citation])
            self.assertEqual(result['prioritized_actions'], [self.report['followup_actions'][1]])
            connection.assert_called_once_with('model.example.test', 443, timeout=25)
            self.assertEqual(peer.request.call_args.args, ('POST', '/v1/chat/completions'))
            self.assertEqual(peer.request.call_args.kwargs['headers']['Authorization'], 'Bearer not-a-real-key')
            supplied = json.loads(peer.request.call_args.kwargs['body'])
            evidence = json.loads(supplied['messages'][1]['content'])
            self.assertEqual(set(evidence), {'rule_status', 'gaps', 'comparability', 'references', 'actions'})
            self.assertNotIn('not-a-real-key', peer.request.call_args.kwargs['body'].decode())
            set_answer({'reference_ids': ['FAKE'], 'action_numbers': [2]})
            self.assertEqual(model_review(self.report, self.env)['status'], 'invalid_response')
            set_answer({'reference_ids': [citation], 'action_numbers': [2], 'diagnosis': 'invented'})
            self.assertEqual(model_review(self.report, self.env)['status'], 'invalid_response')
            response.status = 302
            self.assertEqual(model_review(self.report, self.env)['status'], 'unavailable')
            self.assertEqual(peer.request.call_count, 4)
            peer.request.side_effect = ConnectionRefusedError()
            self.assertEqual(model_review(self.report, self.env)['status'], 'unavailable')
        self.assertEqual(json.dumps(self.report, sort_keys=True), before)
