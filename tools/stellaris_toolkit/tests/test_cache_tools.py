import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.stellaris_toolkit import cache_tools


class CacheTests(unittest.TestCase):
    def test_hit_and_content_change(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            save = root / 'sample.sav'
            save.write_text('date="2200.01.01"', encoding='utf8')
            first = cache_tools.summary(save, root / 'cache')
            self.assertEqual(first['cache'], 'miss')
            with patch('tools.stellaris_toolkit.save_tools.summary', side_effect=AssertionError('must not rescan')):
                self.assertEqual(cache_tools.summary(save, root / 'cache')['cache'], 'hit')
            cached = next((root / 'cache').glob('*.json'))
            original = json.loads(cached.read_text(encoding='utf8'))
            for invalid in ([], {'identity': original['identity'], 'result': []}):
                cached.write_text(json.dumps(invalid), encoding='utf8')
                self.assertEqual(cache_tools.summary(save, root / 'cache')['cache'], 'miss')
            save.write_text('date="2201.01.01"\nextra=yes', encoding='utf8')
            self.assertEqual(cache_tools.summary(save, root / 'cache')['cache'], 'miss')


if __name__ == '__main__':
    unittest.main()
