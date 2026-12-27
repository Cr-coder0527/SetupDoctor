import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from setupdoctor.cli import Scan, compare_python, main, scan_workspace

class TestSetupDoctor(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, content):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding='utf-8')

    def scan(self):
        return Scan(self.root).result()

    def codes(self, report):
        return {item['code'] for item in report['findings']}

    def test_manifest_and_lock_mismatch(self):
        self.write('package.json', '{"packageManager":"pnpm@9","scripts":{"dev":"node x"}}')
        self.write('package-lock.json', '{}')
        report = self.scan()
        self.assertIn('node-manager-mismatch', self.codes(report))
        self.assertIn('node-entrypoints', self.codes(report))
        self.assertGreater(report['summary']['error'], 0)

    def test_python_version_requirements(self):
        self.write('pyproject.toml', '[project]\nrequires-python = ">=99"\n')
        self.write('requirements.txt', '-r missing.txt')
        report = self.scan()
        self.assertIn('requirements-include', self.codes(report))
        self.assertTrue(any(f['code']=='python-version' and f['severity']=='error' for f in report['findings']))
        self.assertIsNone(compare_python('~=3.11'))

    def test_environment_names_never_values(self):
        self.write('.env.example', 'SD_MISSING_TOKEN=example_secret_literal\nSD_DEFINED_TOKEN=dummy1\n')
        self.write('.env', 'SD_DEFINED_TOKEN=definitely-not-a-real-secret\n')
        self.write('main.py', 'import os\nkey=os.getenv("SD_UNDOC_TOKEN")\n')
        report = json.dumps(self.scan())
        self.assertIn('SD_MISSING_TOKEN', report)
        self.assertIn('SD_UNDOC_TOKEN', report)
        self.assertNotIn('example_secret_literal', report)
        self.assertNotIn('definitely-not-a-real-secret', report)
        self.assertNotIn('SD_DEFINED_TOKEN', report)

    def test_project_code_never_executed(self):
        self.write('package.json', '{"scripts":{"dev":"touch DO_NOT_CREATE"}}')
        self.write('setup.py', 'from pathlib import Path; Path("DO_NOT_CREATE").touch()')
        with patch('subprocess.run', side_effect=AssertionError('unexpected execution')):
            self.scan()
        self.assertFalse((self.root / 'DO_NOT_CREATE').exists())

    def test_invalid_manifest_does_not_echo_content(self):
        self.write('package.json', '{"secret":"DO_NOT_ECHO"')
        report = self.scan()
        self.assertIn('manifest-invalid', self.codes(report))
        self.assertNotIn('DO_NOT_ECHO', json.dumps(report))

    def test_symlink_skipped(self):
        with tempfile.TemporaryDirectory() as outside:
            target = Path(outside) / 'secret.py'
            target.write_text('import os; os.getenv("SD_LINK_TOKEN")')
            (self.root / 'link.py').symlink_to(target)
            (self.root / 'linkdir').symlink_to(Path(outside), target_is_directory=True)
            self.assertNotIn('SD_LINK_TOKEN', json.dumps(self.scan()))

    def test_clean_cli_exit(self):
        self.write('pyproject.toml', '[project]\nrequires-python = ">=3.11"\n')
        self.write('main.py', 'print("hello")')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = main([str(self.root), '--json'])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(out.getvalue())['summary']['error'], 0)

    def test_node_main_unresolved(self):
        self.write('package.json', '{"main":"dist/index.js"}')
        self.assertIn('node-main-unresolved', self.codes(self.scan()))

    def test_workspace_detects_members_and_deduplicates_source(self):
        self.write('package.json', '{"workspaces":["apps/*"]}')
        self.write('package-lock.json', '{}')
        self.write('apps/web/package.json', '{"scripts":{"dev":"node app.js"}}')
        self.write('apps/web/app.js', 'const x = process.env.SD_WEB_ONLY;')
        self.write('apps/api/pyproject.toml', '[project]\nrequires-python = ">=99"\n')
        self.write('node_modules/fake/package.json', '{}')
        result = scan_workspace(self.root)
        self.assertEqual([p['project'] for p in result['projects']], ['.', 'apps/api', 'apps/web'])
        web = result['projects'][2]
        self.assertIn('node-lock-inherited', self.codes(web))
        self.assertNotIn('node-lock-missing', self.codes(web))
        self.assertEqual(json.dumps(result).count('SD_WEB_ONLY'), 1)
        self.assertGreater(result['summary']['error'], 0)

    def test_workspace_manager_mismatch(self):
        self.write('package.json', '{"workspaces":{"packages":["apps/*"]}}')
        self.write('package-lock.json', '{}')
        self.write('apps/web/package.json', '{"packageManager":"pnpm@9"}')
        result = scan_workspace(self.root)
        self.assertIn('workspace-manager-mismatch', self.codes(result['projects'][1]))

    def test_workspace_cross_package_requirements(self):
        self.write('requirements-common.txt', 'example-package')
        self.write('apps/api/requirements.txt', '-r ../../requirements-common.txt')
        result = scan_workspace(self.root)
        self.assertNotIn('requirements-include', self.codes(result['projects'][1]))

    def test_workspace_symlink_and_scope(self):
        self.write('apps/web/package.json', '{}')
        with tempfile.TemporaryDirectory() as outside:
            other = Path(outside)
            (other/'package.json').write_text('{}')
            (self.root/'linked').symlink_to(other, target_is_directory=True)
            result = scan_workspace(self.root)
        self.assertEqual([p['project'] for p in result['projects']], ['.', 'apps/web'])

    def test_cli_json_and_exit_code(self):
        self.write('package.json', '{invalid')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = main([str(self.root), '--json'])
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(out.getvalue())['summary']['error'], 1)

if __name__ == '__main__':
    unittest.main()
