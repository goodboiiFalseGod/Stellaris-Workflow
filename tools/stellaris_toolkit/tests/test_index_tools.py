import json
import tempfile
import unittest
from pathlib import Path

from tools.stellaris_toolkit import index_tools as idx


class IndexTests(unittest.TestCase):
    def test_source_slices_duplicate_and_quoted_braces(self):
        text = '# } fake = {\nfoo = { name = "a \\\" } # b" owner? = { x = yes } }\nfoo={ n=2 }\nx=3'
        items = idx.definitions(text)
        self.assertEqual([x.key for x in items], ['foo', 'foo', 'x'])
        self.assertEqual(items[0].line, 2)
        self.assertEqual(text[items[1].start:items[1].end], 'foo={ n=2 }')
        with self.assertRaises(ValueError):
            idx.definitions('foo={')

    def test_incremental_index_localisation_references_and_removal(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            game, data, db = base / 'game', base / 'data', base / 'cache.sqlite'
            scripts = game / 'common/technology'
            scripts.mkdir(parents=True)
            loc = game / 'localisation/russian'
            loc.mkdir(parents=True)
            data.mkdir()
            (data / 'dlc_load.json').write_text(json.dumps({'enabled_mods': []}))
            source = scripts / 'tech.txt'
            source.write_text('tech_one={ cost=10 }\ntech_two={ prerequisites={ tech_one } }', encoding='utf8')
            (loc / 'test_l_russian.yml').write_text('l_russian:\n tech_one:0 "Лазеры"', encoding='utf8')
            result = idx.build(game, data, db)
            self.assertEqual(result['counts']['objects'], 2)
            self.assertEqual(idx.search(db, 'Лазеры')['results'][0]['key'], 'tech_one')
            self.assertEqual(idx.search(db, 'лазеры')['results'][0]['key'], 'tech_one')
            self.assertEqual(idx.localise(db, 'лазеры', language='russian')['results'][0]['value'], 'Лазеры')
            self.assertEqual(len(idx.references(db, 'tech_one')['results']), 3)
            self.assertTrue(idx.references(db, 'tech_one', 1)['truncated'])
            self.assertEqual(idx.show(db, 'tech_one')['results'][0]['text'], 'tech_one={ cost=10 }')
            self.assertEqual(idx.build(game, data, db)['updated_files'], 0)
            source.write_text('tech_one={ cost=200 }', encoding='utf8')
            self.assertTrue(idx.show(db, 'tech_one')['results'][0]['stale'])
            idx.build(game, data, db)
            missing = idx.search(db, 'tech_two')
            self.assertEqual(missing['results'], [])
            self.assertEqual(missing['coverage']['indexed_roots'], [['vanilla', str(game.resolve())]])
            self.assertEqual(missing['coverage']['file_errors'], 0)
            source.unlink()
            self.assertEqual(idx.build(game, data, db)['removed_files'], 1)
            self.assertEqual(idx.references(db, 'tech_one')['results'][0]['line'], 2)

    def test_event_id_ignores_comment_string_and_nested_block(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'events').mkdir()
            (root / 'events/a.txt').write_text('country_event={ # id = false.1\n desc="id = false.2"\n option={id=false.3}\n id=actual.1\n}', encoding='utf8')
            (root / 'events/plain.txt').write_text('event={id=plain.1 immediate={always=yes}}', encoding='utf8')
            db = root / 'index.sqlite'
            idx.build(root, root / 'no-data', db)
            self.assertEqual(idx.search(db, 'actual.1')['results'][0]['key'], 'actual.1')
            self.assertEqual(idx.search(db, 'false.1')['results'], [])
            self.assertEqual(idx.search(db, 'plain.1')['results'][0]['key'], 'plain.1')

    def test_job_display_names_and_category(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for category in ('pop_jobs', 'technology'):
                folder = root / 'common' / category
                folder.mkdir(parents=True)
                (folder / 'a.txt').write_text('technician={} legacy_job={}', encoding='utf8')
            loc = root / 'localisation'
            loc.mkdir()
            (loc / 'l_russian.yml').write_text(
                'l_russian:\n job_technician: "Техник"\n technician: "Старый ключ"\n legacy_job: "Другой"', encoding='utf8')
            (loc / 'l_english.yml').write_text('l_english:\n technician: "Power worker"', encoding='utf8')
            db = root / 'index.sqlite'
            idx.build(root, root / 'no-data', db)
            job, = idx.search(db, 'ТЕХНИК')['results']
            self.assertEqual((job['key'], job['category'], job['russian'], job['english']),
                             ('technician', 'common/pop_jobs', 'Техник', 'Power worker'))
            self.assertEqual(idx.search(db, 'Power worker', category='common/pop_jobs')['results'][0]['key'], 'technician')
            self.assertEqual(idx.search(db, 'Старый ключ', category='common/pop_jobs')['results'], [])
            self.assertEqual(idx.search(db, 'Другой', category='common/pop_jobs')['results'][0]['key'], 'legacy_job')
            other, = idx.search(db, 'Старый ключ', category='common/technology')['results']
            self.assertEqual(other['russian'], 'Старый ключ')

    def test_references_to_adjacent_localisation_substitutions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            loc = root / 'localisation'
            loc.mkdir()
            (loc / 'l_english.yml').write_text(
                'l_english:\n a: "$icon$$tech_1$"\n b: "$tech_10$"\n c: "$tech_1$$tech_1$"\n d: "$prefix_tech_1$"',
                encoding='utf8')
            db = root / 'index.sqlite'
            idx.build(root, root / 'no-data', db)
            self.assertEqual([r['line'] for r in idx.references(db, 'tech_1')['results']], [2, 4])
            self.assertTrue(idx.references(db, 'tech_1', 1)['truncated'])

    def test_component_key_and_duplicate_definitions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / 'common/component_templates'
            folder.mkdir(parents=True)
            text = ('@cost=20\nweapon_component_template={key="SMALL_LASER"}\n'
                    'weapon_component_template={key = # source\n "SMALL_LASER" damage=3}\n'
                    'weapon_component_template=invalid\n'
                    'weapon_component_template={nested={key=wrong}}')
            (folder / 'a.txt').write_text(text, encoding='utf8')
            db = root / 'index.sqlite'
            idx.build(root, root / 'no-data', db)
            self.assertEqual(len(idx.show(db, 'SMALL_LASER')['results']), 2)
            self.assertIsNone(idx.definition_key(text, idx.definitions(text)[-1], 'common/component_templates/a.txt'))
            self.assertEqual(len(idx.show(db, 'weapon_component_template')['results']), 2)


if __name__ == '__main__':
    unittest.main()
