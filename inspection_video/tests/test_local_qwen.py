from inspection_video.local_qwen import direct
from . import test_video
import unittest


class QwenDirectionTests(unittest.TestCase):
    def setUp(self):
        fixture = test_video.VideoPipelineTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.handoff = fixture.handoff()

    def test_director_reorders_without_rewriting(self):
        def ask(_, payload):
            order = [b['id'] for b in payload['beats']][::-1]
            return {'order': order, 'motion':payload['capture_eligible'][0],'style':'wall_orbit'}
        board, log = direct(self.handoff, 120, ask=ask)
        self.assertEqual(log['status'],'available')
        self.assertTrue(board['planner']['llm_used'])
        self.assertIn('+506.8 mm', '\n'.join(s['narration'] for s in board['segments']))
        self.assertEqual(sum('motion_style' in q for s in board['segments'] for q in s['shot_requests']),1)

    def test_rejects_attempt_to_add_model_written_fact(self):
        def ask(_, payload):
            return {'order':[b['id'] for b in payload['beats']], 'motion':payload['capture_eligible'][0],'style':'wall_orbit','narration':'增长'}
        board, log=direct(self.handoff,120,ask=ask)
        self.assertEqual(log['status'],'fallback')
        self.assertFalse(board['planner']['llm_used'])
