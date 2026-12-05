import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from dq_lab.core import QualityError, validate

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = {
    'version': 1,
    'columns': {'reserved': {'type': 'integer'}, 'available': {'type': 'decimal'},
                'start': {'type': 'date'}, 'end': {'type': 'date', 'required': False}},
    'rules': [{'id': 'stock-limit', 'left': 'reserved', 'op': 'le', 'right': 'available'},
              {'id': 'date-order', 'left': 'start', 'op': 'le', 'right': 'end'}]}


def run(*rows, schema=SCHEMA):
    return validate(('reserved,available,start,end\n' + ''.join(rows)).encode(), schema)


class CrossFieldTests(unittest.TestCase):
    def test_equal_boundaries_and_normalization(self):
        result = run(' +02 ,2.000,2024-02-29,2024-02-29\n',
                     '0,0.00001,2024-02-29,2024-03-01\n')
        self.assertEqual(result['report']['summary']['accepted'], 2)
        self.assertEqual(result['clean'][0]['reserved'], '2')

    def test_independent_failures_and_raw_cells(self):
        result = run(' 3 ,2,2024-03-01,2024-02-29\n')
        self.assertEqual([(e['code'], e['rule_id']) for e in result['rejected'][0]['errors']],
                         [('cross_field', 'stock-limit'), ('cross_field', 'date-order')])
        self.assertEqual(result['rejected'][0]['raw'][0], ' 3 ')
        self.assertEqual(result['report']['summary']['errors_by_code'], {'cross_field': 2})

    def test_optional_blank_invalid_and_missing_operands(self):
        result = run('0,1,2024-02-29,\n', 'x,1,2024-02-29,invalid\n', '0,1\n')
        self.assertEqual(len(result['clean']), 1)
        self.assertEqual(result['report']['summary']['errors_by_code'],
                         {'invalid_value': 2, 'row_width': 1})

    def test_decimal_comparison_avoids_float_rounding(self):
        schema = copy.deepcopy(SCHEMA)
        schema['columns']['reserved']['type'] = 'decimal'
        result = run('9007199254740992.000000001,9007199254740992,2024-01-01,\n', schema=schema)
        self.assertEqual(result['rejected'][0]['errors'][0]['rule_id'], 'stock-limit')

    def test_rule_failure_does_not_hide_duplicate_group(self):
        schema = dict(SCHEMA, unique_by=['reserved'])
        result = run('2,1,2024-01-01,\n', '02,3,2024-01-01,\n', schema=schema)
        self.assertEqual(len(result['clean']), 0)
        self.assertEqual(result['report']['summary']['errors_by_code'],
                         {'cross_field': 1, 'duplicate_key': 2})

    def test_bad_rules_rejected_even_without_records(self):
        cases = [None, {}, [None], [{'id': 'a'}], [SCHEMA['rules'][0]] * 2]
        for patch in ({'id': ''}, {'id': []}, {'left': []}, {'right': 'unknown'},
                      {'right': 'reserved'}, {'op': 'lt'}, {'extra': True}, {'right': 'end'}):
            cases.append([dict(SCHEMA['rules'][0], **patch)])
        for rules in cases:
            with self.subTest(rules=rules), self.assertRaises(QualityError):
                run(schema=dict(SCHEMA, rules=rules))

    def test_omitted_rules_preserve_existing_behavior(self):
        schema = dict(SCHEMA)
        schema.pop('rules')
        self.assertEqual(run('3,2,2024-03-01,2024-02-29\n', schema=schema)['report']['summary']['accepted'], 1)

    def test_real_cli_repeatability_rule_ids_and_fatal_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / 'input.csv'
            source.write_text('reserved,available,start,end\n3,2,2024-01-01,\n')
            original = source.read_bytes()
            schema = base / 'schema.json'
            schema.write_text(json.dumps(SCHEMA))
            def cli(name):
                return subprocess.run([sys.executable, '-m', 'dq_lab', str(source), '--schema',
                                       str(schema), '--output', str(base / name)],
                                      cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(cli('a').returncode, 1)
            self.assertEqual(cli('b').returncode, 1)
            for name in ('clean.csv', 'rejected.jsonl', 'report.json'):
                self.assertEqual((base / 'a' / name).read_bytes(), (base / 'b' / name).read_bytes())
            self.assertIn('stock-limit', (base / 'a/rejected.jsonl').read_text())
            schema.write_text(json.dumps(dict(SCHEMA, rules=[{'id': 'broken'}])))
            self.assertEqual(cli('invalid').returncode, 2)
            self.assertFalse((base / 'invalid').exists())
            self.assertEqual(source.read_bytes(), original)
