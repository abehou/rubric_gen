"""Focused checks for the new whole-task reconciliation and scope plumbing."""
import unittest
from trajectory import POLICY, report_groups, synthesis_job


class CompletionTests(unittest.TestCase):
    def test_final_wire_has_binary_high_reasoning_verdict(self):
        case = dict(benchmark='biomnibench', case_id='u1', assignment_id='a', submission_id='s', task_context='original task')
        reports = [dict(source_id='C1', reason='earlier allegation'), dict(source_id='C2', reason='later successful repair')]
        job = synthesis_job(case, reports, ['C1', 'C2'], 'u1-ROOT', model="example", final=True)
        wire = job['requests']['openai']
        self.assertEqual(wire['reasoning'], {'effort': 'high'})
        self.assertEqual(wire['model'], 'example')
        self.assertNotIn(5, wire['text']['format']['schema']['properties']['score']['enum'])
        self.assertIn('genuinely and completely repaired later', wire['input'][0]['content'])
        self.assertIn('later successful repair', wire['input'][1]['content'])

    def test_hierarchy_retains_every_ordered_segment(self):
        reports = [dict(source_id=f'C{i}', reason='x' * 70) for i in range(20)]
        groups = report_groups(reports, limit=220)
        self.assertGreater(len(groups), 1)
        self.assertEqual([r for group in groups for r in group], reports)
