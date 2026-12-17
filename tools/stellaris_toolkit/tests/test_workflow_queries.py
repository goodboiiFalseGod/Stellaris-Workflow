import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools.stellaris_toolkit import file_queries, index_tools, script_queries


class FixtureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / 'index.sqlite'

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf8')
        return path

    def index(self):
        index_tools.build(self.root, self.root / 'data', self.db)

    def test_event_reports_each_top_level_inline_call(self):
        self.write('events/test.txt', '''
country_event = {
 id = test.1
 option = { name = test.a ai_chance = { inline_script = weights } }
 inline_script = { script = tech TECH = first TECH = second }
 inline_script = "tech"
}
country_event = {
 id = test.2
 option = { name = test.a ai_chance = { inline_script = weights } }
}
''')
        self.index()
        result = script_queries.event_options(self.db, 'test.1')
        self.assertFalse(result['options_complete'])
        self.assertEqual(result['direct_option_count'], 1)
        self.assertEqual(result['unresolved_option_source_count'], 2)
        calls = result['unresolved_option_sources']
        self.assertEqual(calls[0]['parameters'], [('TECH', 'first'), ('TECH', 'second')])
        self.assertEqual([call['template'] for call in calls], ['tech', 'tech'])
        self.assertLess(calls[0]['line'], calls[1]['line'])
        self.assertTrue(script_queries.event_options(self.db, 'test.2')['options_complete'])

    def test_job_level_inline_includes_resources_and_keeps_unknown_subtotal(self):
        self.write('common/inline_scripts/jobs/output.txt',
                   'resources = { produces = { energy = 3 } }')
        self.write('common/inline_scripts/jobs/priority.txt', 'weight = { weight = 1 }')
        self.write('common/inline_scripts/jobs/cycle.txt', 'inline_script = jobs/cycle')
        job = self.write('common/pop_jobs/tech.txt', '''
technician = {
 inline_script = jobs/output
 inline_script = jobs/output
 inline_script = jobs/priority
}
''')
        self.index()
        result = script_queries.job_output(self.db, 'technician', 'regular')
        self.assertEqual(result['scenarios'][0]['total'], 6)
        self.assertEqual(result['base_energy'], 6)
        self.assertEqual(result['unresolved_production_sources'], [])
        job.write_text(job.read_text().replace('jobs/priority', 'jobs/cycle'), encoding='utf8')
        self.index()
        result = script_queries.job_output(self.db, 'technician', 'regular', compare=True)
        self.assertIsNone(result['base_energy'])
        self.assertEqual([scenario['total'] for scenario in result['scenarios']], [None, None])
        self.assertEqual([scenario['known_subtotal'] for scenario in result['scenarios']], [6, 6])
        self.assertEqual(result['unresolved_production_sources'][0]['reason'], 'cycle')

    def test_job_reports_known_and_unknown_energy(self):
        self.write('common/scripted_variables/cost.txt', '@fee=-3')
        self.write('common/pop_jobs/tech.txt', '''
technician_drone = {
    resources = {
        produces = { energy = 6 }
        produces = { trigger = { owner? = { is_robot_empire = yes } } energy = 2 }
        produces = { trigger = { owner? = { is_nomadic = yes } } energy = 4 }
        produces = { trigger = { has_carrier_flag = has_energy_requisitorium } energy = @fee }
    }
}
'''.lstrip())
        self.index()
        job = script_queries.job_output(self.db, 'tech_drone', 'hive', compare=True)
        self.assertEqual(job['key'], 'technician_drone')
        self.assertEqual(job['base_energy'], 6)
        self.assertEqual([s['known_subtotal'] for s in job['scenarios']], [6, 10])
        self.assertEqual([s['total'] for s in job['scenarios']], [None, None])
        self.assertEqual(job['scenarios'][1]['term_statuses'], ['applied', 'excluded', 'applied', 'unknown'])
        self.assertEqual(job['energy_terms'][-1]['energy'], -3)
        self.assertEqual(job['energy_terms'][-1]['line'], 6)
        self.assertEqual(job['energy_terms'][-1]['variable_source']['line'], 1)
        machine = script_queries.job_output(self.db, 'tech_drone', 'machine-intelligence',
                                            compare=True, requisitorium='no')
        self.assertEqual([s['total'] for s in machine['scenarios']], [8, 12])
        invalid = script_queries.job_output(self.db, 'tech_drone', 'machine', requisitorium='no')
        self.assertIsNone(invalid['scenarios'][0]['total'])

    def test_inline_unsupported_conditions_and_stale_job(self):
        path = self.write('common/pop_jobs/tech.txt', '''
technician = { resources = {
    produces = { energy=6 }
    produces = { trigger={ owner?=yes } energy=40 }
    inline_script = { script=extra }
} }
''')
        self.index()
        job = script_queries.job_output(self.db, 'technician', 'regular')
        self.assertEqual(job['scenarios'][0]['known_subtotal'], 6)
        self.assertEqual(job['scenarios'][0]['term_statuses'], ['unknown', 'applied', 'unknown'])
        self.assertIsNone(job['scenarios'][0]['total'])
        path.unlink()
        self.assertTrue(script_queries.job_output(self.db, 'technician', 'regular')['stale'])

    def test_job_local_variable_has_precedence_over_global_variable(self):
        self.write('common/scripted_variables/fee.txt', '@fee=3')
        self.write('common/pop_jobs/tech.txt',
                   '@fee=6\ntechnician={resources={produces={energy=@fee}}}')
        self.index()
        job = script_queries.job_output(self.db, 'technician', 'regular')
        self.assertEqual(job['scenarios'][0]['total'], 6)
        self.assertEqual(job['source']['path'], job['energy_terms'][0]['variable_source']['path'])

    def test_mining_profiles_cover_different_colonies_and_side_outputs(self):
        self.write('common/scripted_triggers/mining.txt', '''
miner_is_scrap_miner_trigger = {
    OR = {
        has_deposit = d_fallen_orbital_shipyard
        is_planet_class = pc_shattered_ring_habitable
    }
}
miner_is_turtle_miner_trigger = { has_deposit = d_turtle_miner }
miner_is_thermoforger_trigger = { is_planet_class = pc_volcanic }
''')
        self.write('common/pop_jobs/miners.txt', '''
miner = { resources = {
    produces = { minerals = 4 }
    produces = { trigger = { colony? = { miner_is_scrap_miner_trigger = yes } } minerals = -2 alloys = 1 }
    produces = { trigger = { colony? = { miner_is_turtle_miner_trigger = yes } } minerals = -1 food = 3 }
    produces = { trigger = { colony? = { miner_is_thermoforger_trigger = yes } } minerals = 1 alloys = 0.5 }
} }
mining_drone = { resources = {
    produces = {
        trigger = { colony? = { NOR = { has_deposit = d_space_ship_graveyard is_planet_class = pc_shattered_ring_habitable } } }
        minerals = 4
    }
    produces = { trigger = { colony? = { is_planet_class = pc_shattered_ring_habitable } } minerals = 2 }
    produces = { trigger = { colony? = { has_deposit = d_space_ship_graveyard } } minerals = 99 }
} }
''')
        self.index()
        unknown = script_queries.job_output(self.db, 'mining_drone', 'hive')
        self.assertEqual(unknown['base_minerals'], 0)
        self.assertIsNone(unknown['scenarios'][0]['total'])
        for job, empire, variant, resource, expected in [
            ('miner', 'regular', 'standard', 'minerals', 4),
            ('miner', 'regular', 'scrap', 'alloys', 1),
            ('miner', 'regular', 'turtle', 'food', 3),
            ('miner', 'regular', 'volcanic', 'alloys', 0.5),
            ('mining_drone', 'hive', 'standard', 'minerals', 4),
            ('mining_drone', 'hive', 'scrap', 'minerals', 2),
        ]:
            with self.subTest(job=job, variant=variant, resource=resource):
                result = script_queries.job_output(self.db, job, empire,
                                                   mining_variant=variant, resource=resource)
                self.assertEqual(result['scenarios'][0]['total'], expected)

    def test_foundry_uses_indexed_inline_and_preserves_unknown_terms(self):
        self.write('common/pop_jobs/metal.txt', '''
foundry = { resources = { inline_script = "output/foundry_output" } }
fabricator = { resources = { inline_script = "output/foundry_output" } }
''')
        inline = self.write('common/inline_scripts/output/foundry_output.txt', '''
produces = { alloys = 3 }
produces = { trigger = { industrial_jobs_are_catalytic_trigger = yes } alloys = 0.75 }
produces = { trigger = { exists = owner owner = { is_robot_empire = yes } } alloys = 1 }
produces = {
    trigger = { exists = owner owner = { is_robot_empire = yes } industrial_jobs_are_catalytic_trigger = yes }
    alloys = 0.25
}
produces = { trigger = { has_carrier_flag = has_material_requisitorium } alloys = -1 }
upkeep = { minerals = 6 }
'''.lstrip())
        self.index()
        base = script_queries.job_output(self.db, 'metallurgist', 'regular')
        self.assertEqual(base['base_alloys'], 3)
        self.assertIsNone(base['scenarios'][0]['total'])
        self.assertEqual(Path(base['alloys_terms'][0]['source']['path']), inline.resolve())
        drone = script_queries.job_output(self.db, 'fabricator', 'machine-intelligence',
                                         catalytic='yes', material_requisitorium='yes')
        self.assertEqual(drone['scenarios'][0]['total'], 4)
        self.write('data/dlc_load.json', '{"enabled_mods": ["override.mod"]}')
        self.write('data/override.mod', 'path = "override"')
        self.write('data/override/common/inline_scripts/output/foundry_output.txt', 'produces={alloys=8}')
        self.index()
        duplicate = script_queries.job_output(self.db, 'foundry', 'regular',
                                             catalytic='no', material_requisitorium='no')
        self.assertIsNone(duplicate['scenarios'][0]['total'])
        self.write('data/dlc_load.json', '{"enabled_mods": []}')
        self.index()
        inline.unlink()
        stale = script_queries.job_output(self.db, 'foundry', 'regular',
                                         catalytic='no', material_requisitorium='no')
        self.assertIsNone(stale['scenarios'][0]['total'])

    def test_event_sources_branches_localisation_and_shared_project(self):
        self.write('events/a.txt', '''
country_event = {
    id = test.1
    immediate = { enable_special_project = { name = "TEST_PROJECT" } }
    option = {
        name = option.a
        trigger = { is_ai = no }
        if = {
            limit = { has_country_flag = selected }
            random_list = {
                40 = { country_event = { id = test.2 days = 2 random_days = 4 } }
                60 = { country_event = { id = $EVENT$ } }
            }
        }
        inline_script = "branch"
    }
    option = { name = option.b trigger = { exists = root } }
    after = { owner = { country_event = { id = test.2 } } }
}
country_event = { id = test.2 }
''')
        self.write('events/b.txt', 'country_event = { id = test.1 }')
        self.write('common/special_projects/test.txt', 'special_project = { key = "TEST_PROJECT" }')
        self.write('localisation/russian/test_l_russian.yml', 'l_russian:\n option.a:0 "Выбор"')
        self.write('localisation/english/test_l_english.yml', 'l_english:\n option.a:0 "Choice"')
        self.index()
        choices = script_queries.event_options(self.db, 'test.1')
        self.assertTrue(choices['ambiguous'])
        result = script_queries.event_options(self.db, 'test.1', choices['choices'][0]['selector'])
        self.assertEqual(len(result['options']), 2)
        option = result['options'][0]
        self.assertEqual(option['labels'][0]['text']['russian'][0]['value'], 'Выбор')
        self.assertEqual(option['labels'][0]['text']['english'][0]['value'], 'Choice')
        self.assertEqual(option['conditions'][0]['script'], 'trigger = { is_ai = no }')
        static, dynamic, inline = option['transitions']
        self.assertEqual(static['target'], 'test.2')
        self.assertTrue(static['conditional'])
        self.assertTrue(static['random'])
        self.assertEqual(static['delay'], {'days': '2', 'random_days': '4'})
        self.assertEqual(dynamic['resolution'], 'unresolved')
        self.assertEqual(inline['kind'], 'unexpanded_dispatch')
        immediate, after = result['shared']
        self.assertEqual(immediate['transitions'][0]['target'], 'TEST_PROJECT')
        self.assertEqual(immediate['transitions'][0]['resolution'], 'indexed')
        self.assertEqual(after['phase'], 'after')

    def test_save_uses_meta_date_and_preserves_campaign_ties(self):
        saves = self.root / 'save games'
        for folder, filename, date, name in [
            ('first', 'unrelated', '2200.01.05', 'Север'),
            ('first', 'copy', '2200.01.05', 'Север'),
            ('first', 'after', '2200.01.07', 'Север'),
            ('second', 'exact', '2200.01.06', 'Юг'),
        ]:
            path = saves / folder / f'{filename}.sav'
            path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(path, 'w') as archive:
                archive.writestr('meta', f'name="{name}"\ndate="{date}"')
                archive.writestr('gamestate', '\x00invalid state')
        self.write('save games/first/bad.sav', 'not a ZIP')
        result = file_queries.save_find(self.root, '2200.01.06')
        self.assertEqual([m['campaign'] for m in result['matches']], ['second', 'first'])
        self.assertEqual(len(result['matches'][0]['exact']), 1)
        self.assertEqual(len(result['matches'][1]['before']), 2)
        self.assertEqual(result['matches'][1]['after'][0]['date'], '2200.01.07')
        self.assertEqual(len(result['errors']), 1)
        self.assertEqual(len(file_queries.save_find(self.root, '2200.01.06', 'СЕВЕР')['matches']), 1)
        with self.assertRaises(ValueError):
            file_queries.save_find(self.root, '2200.13.06')

    def test_save_find_caches_metadata_and_tracks_file_changes(self):
        data = self.root / 'data'
        folder = data / 'save games' / 'campaign'
        folder.mkdir(parents=True)
        cache = self.root / 'derived' / 'save-meta.sqlite'

        def save(filename, date):
            with zipfile.ZipFile(folder / filename, 'w') as archive:
                archive.writestr('meta', f'date={date} name="Campaign"')

        def find():
            return file_queries.save_find(data, '2200.01.01', 'campaign', cache_path=cache)

        save('first.sav', '2200.01.01')
        save('second.sav', '2200.01.02')
        cold = find()
        with patch.object(file_queries, '_save_meta', wraps=file_queries._save_meta) as metadata:
            warm = find()
            metadata.assert_not_called()
            self.assertEqual(warm['matches'], cold['matches'])
            self.assertEqual(warm['cache_hits'], 2)
            save('first.sav', '2200.01.03')
            self.assertEqual(find()['metadata_reads'], 1)
            metadata.assert_called_once_with(folder / 'first.sav')
        (folder / 'second.sav').unlink()
        save('third.sav', '2200.01.01')
        (folder / 'bad.sav').write_bytes(b'broken ZIP')
        result = find()
        self.assertEqual(result['cache_hits'], 1)
        self.assertEqual(result['metadata_reads'], 2)
        self.assertEqual(len(result['errors']), 1)
        self.assertTrue(result['matches'][0]['exact'][0]['path'].endswith('third.sav'))
        self.assertEqual(find()['metadata_reads'], 1)

    def test_save_find_retries_unstable_files_and_falls_back_without_cache(self):
        data = self.root / 'data'
        folder = data / 'save games'
        folder.mkdir(parents=True)
        path = folder / 'test.sav'
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('meta', 'date=2200.01.01 name=test')
        bad_cache = self.root / 'blocked'
        bad_cache.write_text('file', encoding='utf8')
        result = file_queries.save_find(data, '2200.01.01', cache_path=bad_cache / 'cache.sqlite')
        self.assertEqual(result['metadata_reads'], 1)
        self.assertTrue(result['warnings'])
        self.assertTrue(result['matches'])

        real_read = file_queries._save_meta

        def change_during_read(save):
            metadata = real_read(save)
            with save.open('ab') as stream:
                stream.write(b'changed')
            return metadata

        cache = self.root / 'cache.sqlite'
        with patch.object(file_queries, '_save_meta', side_effect=change_during_read):
            result = file_queries.save_find(data, '2200.01.01', cache_path=cache)
        self.assertIn('changed during', result['errors'][0]['error'])
        result = file_queries.save_find(data, '2200.01.01', cache_path=cache)
        self.assertEqual(result['metadata_reads'], 1)
        self.assertTrue(result['matches'])

        with closing(sqlite3.connect(cache)) as conn, conn:
            conn.execute("UPDATE save_meta SET date = 'invalid'")
        result = file_queries.save_find(data, '2200.01.01', cache_path=cache)
        self.assertEqual(result['metadata_reads'], 1)
        self.assertTrue(result['matches'])

        def partial_inventory(root, errors):
            errors.append(PermissionError('campaign directory unavailable'))
            return []

        with patch.object(file_queries, '_save_paths', side_effect=partial_inventory):
            result = file_queries.save_find(data, '2200.01.01', cache_path=cache)
        self.assertTrue(result['warnings'])
        result = file_queries.save_find(data, '2200.01.01', cache_path=cache)
        self.assertEqual(result['cache_hits'], 1)

    def test_report_matches_paths_tabs_shared_and_inline_heading(self):
        workbook = self.root / 'outputs/archive/cost.xlsx'
        workbook.parent.mkdir(parents=True)
        with zipfile.ZipFile(workbook, 'w') as archive:
            archive.writestr('_rels/.rels', '<Relationships><Relationship Type="ns/officeDocument" Target="xl/workbook.xml"/></Relationships>')
            archive.writestr('xl/workbook.xml', '<workbook xmlns:r="urn:rel"><sheets><sheet name="Pop Upkeep" r:id="w"/></sheets></workbook>')
            archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="w" Type="ns/worksheet" Target="worksheets/sheet.xml"/><Relationship Id="s" Type="ns/sharedStrings" Target="/xl/strings.xml"/></Relationships>')
            archive.writestr('xl/strings.xml', '<sst><si><r><t>Supporting </t></r><r><t>jobs</t></r></si></sst>')
            archive.writestr('xl/worksheets/sheet.xml', '<worksheet><sheetData><row r="4"><c r="F4" t="s"><v>0</v></c><c r="G4" t="inlineStr"><is><t>Energy</t></is></c></row><row r="13"><c r="F13" t="inlineStr"><is><t>Invisible</t></is></c></row></sheetData></worksheet>')
        self.write('outputs/broken.xlsx', 'invalid')
        before = workbook.read_bytes()
        findings = file_queries.report_find(self.root, 'supporting jobs')
        self.assertEqual(findings['results'][0]['matches'][0]['cell'], 'F4')
        self.assertEqual(len(findings['errors']), 1)
        self.assertEqual(file_queries.report_find(self.root, 'energy')['results'][0]['matches'][0]['cell'], 'G4')
        self.assertEqual(file_queries.report_find(self.root, 'апкип')['results'],
                         file_queries.report_find(self.root, 'upkeep')['results'])
        self.assertEqual(file_queries.report_find(self.root, 'archive')['results'][0]['matches'][0]['kind'], 'path')
        self.assertFalse(file_queries.report_find(self.root, 'Invisible')['results'])
        self.assertEqual(workbook.read_bytes(), before)
        with patch.object(file_queries, '_HEADER_BYTES', 32):
            limited = file_queries.report_find(self.root, 'Supporting jobs')
        self.assertFalse(limited['results'])
        self.assertTrue(any('heading XML' in failure['error'] for failure in limited['errors']))
