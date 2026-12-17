import json
import unittest
from tools.stellaris_toolkit.output_tools import compact


class OutputTests(unittest.TestCase):
    def test_budget_preserves_valid_json_counts_and_marks_truncation(self):
        data = {'total': 100, 'results': [{'id': i, 'text': 'я' * 4000} for i in range(100)]}
        text = compact(data, 2000)
        self.assertLessEqual(len(text), 2000)
        result = json.loads(text)
        self.assertEqual(result['total'], 100)
        self.assertTrue(result['_output']['truncated'])
        self.assertEqual(len(data['results']), 100)

    def test_small_output_unchanged(self):
        self.assertEqual(json.loads(compact({'x': 1})), {'x': 1})
