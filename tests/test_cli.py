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

    def manager_findings(self, report):
        return [f for f in report['findings'] if f['code'] in ('tool-present', 'tool-missing')
                and f['evidence'] == 'package.json / lockfile']

    def test_invalid_package_manager_does_not_default_to_npm(self):
        declarations = ('pmpm@9', 'npm', 'npm@', 'npm@  ', 'npm@9 extra', '', None, 9, [], {},
                        'unknown@PRIVATE_VALUE')
        for value in declarations:
            with self.subTest(value=value):
                self.write('package.json', json.dumps({'packageManager': value}))
                out = io.StringIO()
                with patch('setupdoctor.cli.shutil.which', return_value='/bin/tool'), contextlib.redirect_stdout(out):
                    status = main([str(self.root), '--json'])
                report = json.loads(out.getvalue())
                self.assertEqual(status, 1)
                invalid = [f for f in report['findings'] if f['code'] == 'node-manager-invalid']
                self.assertEqual(len(invalid), 1)
                self.assertEqual(invalid[0]['evidence'], 'package.json:packageManager')
                self.assertEqual(invalid[0]['severity'], 'error')
                self.assertEqual(self.manager_findings(report), [])
                self.assertNotIn('PRIVATE_VALUE', out.getvalue())

    def test_valid_package_manager_is_preserved(self):
        for value in ('npm@10', 'pnpm@9.0.0', 'yarn@4.1.0+sha224.hash', 'bun@1.1.0'):
            with self.subTest(value=value):
                self.write('package.json', json.dumps({'packageManager': value}))
                with patch('setupdoctor.cli.shutil.which', return_value='/bin/tool'):
                    report = self.scan()
                self.assertNotIn('node-manager-invalid', self.codes(report))
                self.assertEqual(len(self.manager_findings(report)), 1)
                self.assertTrue(self.manager_findings(report)[0]['message'].startswith(value.split('@')[0]+' '))

    def test_absent_package_manager_defaults_to_npm(self):
        self.write('package.json', '{}')
        with patch('setupdoctor.cli.shutil.which', return_value='/bin/tool'):
            report = self.scan()
        self.assertNotIn('node-manager-invalid', self.codes(report))
        self.assertEqual(len(self.manager_findings(report)), 1)
        self.assertTrue(self.manager_findings(report)[0]['message'].startswith('npm '))

    def test_invalid_package_manager_preserves_lockfile_evidence(self):
        self.write('package.json', '{"packageManager":"pmpm@9"}')
        self.write('pnpm-lock.yaml', '')
        with patch('setupdoctor.cli.shutil.which', return_value='/bin/tool'):
            report = self.scan()
        self.assertIn('node-manager-invalid', self.codes(report))
        self.assertNotIn('node-lock-missing', self.codes(report))
        self.assertEqual(len(self.manager_findings(report)), 1)
        self.assertTrue(self.manager_findings(report)[0]['message'].startswith('pnpm '))

    def test_invalid_workspace_manager_preserves_inherited_lockfile(self):
        self.write('package.json', '{"workspaces":["apps/*"]}')
        self.write('yarn.lock', '')
        self.write('apps/web/package.json', '{"packageManager":null}')
        with patch('setupdoctor.cli.shutil.which', return_value='/bin/tool'):
            report = scan_workspace(self.root)['projects'][1]
        self.assertIn('node-manager-invalid', self.codes(report))
        self.assertIn('node-lock-inherited', self.codes(report))
        self.assertEqual(len(self.manager_findings(report)), 1)
        self.assertTrue(self.manager_findings(report)[0]['message'].startswith('yarn '))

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

    def test_docker_detects_each_standard_compose_filename(self):
        names = ('Dockerfile', 'compose.yaml', 'compose.yml',
                 'docker-compose.yaml', 'docker-compose.yml')
        for name in names:
            for present in (False, True):
                with self.subTest(name=name, present=present):
                    self.write(name, '')
                    try:
                        with patch('setupdoctor.cli.shutil.which',
                                   side_effect=lambda tool: '/bin/docker' if present and tool == 'docker' else None):
                            findings = self.scan()['findings']
                        docker = [f for f in findings if f['message'].startswith('docker ')]
                        self.assertEqual(len(docker), 1)
                        self.assertEqual(docker[0]['code'], 'tool-present' if present else 'tool-missing')
                        self.assertEqual(docker[0]['severity'], 'info' if present else 'error')
                        self.assertEqual(docker[0]['evidence'], name)
                    finally:
                        (self.root / name).unlink()

    def test_docker_multiple_files_have_one_check_with_relative_evidence(self):
        for name in ('docker-compose.yml', 'compose.yml', 'Dockerfile', 'compose.yaml'):
            self.write(name, '')
        with patch('setupdoctor.cli.shutil.which', return_value=None):
            docker = [f for f in self.scan()['findings'] if f['message'].startswith('docker ')]
        self.assertEqual(len(docker), 1)
        self.assertEqual(docker[0]['evidence'], 'Dockerfile, compose.yaml, compose.yml, docker-compose.yml')
        self.assertEqual(docker[0]['code'], 'tool-missing')

    def test_docker_unrelated_directory_and_symlink_files_are_ignored(self):
        self.write('docker-compose.override.yml', '')
        self.write('nested/compose.yml', '')
        (self.root / 'docker-compose.yaml').mkdir()
        with tempfile.TemporaryDirectory() as outside:
            target = Path(outside) / 'external.yml'
            target.write_text('services: {}')
            (self.root / 'compose.yaml').symlink_to(target)
            (self.root / 'Dockerfile').symlink_to(target)
            with patch('setupdoctor.cli.shutil.which', return_value=None):
                self.assertFalse(any(f['message'].startswith('docker ') for f in self.scan()['findings']))
                self.write('compose.yml', '')
                docker = [f for f in self.scan()['findings'] if f['message'].startswith('docker ')]
                self.assertEqual(len(docker), 1)
                self.assertEqual(docker[0]['evidence'], 'compose.yml')
                self.assertNotIn(str(target), json.dumps(docker))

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

    def test_nested_requirements_resolve_from_including_file(self):
        self.write('requirements.txt', '-r deps/main.txt\n')
        self.write('deps/main.txt', '--constraint=constraints.txt # pinned\n-r absent.txt\n')
        self.write('deps/constraints.txt', 'example-package==1.0\n')
        findings = [f for f in self.scan()['findings'] if f['code'] == 'requirements-include']
        self.assertEqual([f['evidence'] for f in findings], ['deps/main.txt:2'])

    def test_requirements_cycle_and_shared_file(self):
        self.write('requirements.txt', '-r a.txt\n-r b.txt\n')
        self.write('a.txt', '-r common.txt\n-r b.txt\n')
        self.write('b.txt', '-r common.txt\n-r a.txt\n')
        self.write('common.txt', 'example-package\n')
        findings = [f for f in self.scan()['findings'] if f['code'] == 'requirements-include-cycle']
        self.assertEqual([f['evidence'] for f in findings], ['b.txt:2'])

    def test_requirements_diamond_has_no_cycle(self):
        self.write('requirements.txt', '-r a.txt\n-r b.txt\n')
        self.write('a.txt', '-r common.txt\n')
        self.write('b.txt', '-r common.txt\n')
        self.write('common.txt', '-c absent.txt\n')
        findings = self.scan()['findings']
        self.assertFalse(any(f['code'] == 'requirements-include-cycle' for f in findings))
        self.assertEqual([f['evidence'] for f in findings if f['code'] == 'requirements-include'],
                         ['common.txt:1'])

    def test_requirements_external_and_symlinks_not_read(self):
        with tempfile.TemporaryDirectory() as outside:
            external = Path(outside) / 'private.txt'
            external.write_text('-r private-marker.txt\n')
            (self.root / 'link.txt').symlink_to(external)
            (self.root / 'linked').symlink_to(external.parent, target_is_directory=True)
            self.write('requirements.txt',
                       f'-r {external}\n-r link.txt\n-r linked/private.txt\n'
                       '-r https://example.invalid/SECRET_URL_MARKER\n')
            report = self.scan()
        data = json.dumps(report)
        self.assertNotIn(str(external), data)
        self.assertNotIn('SECRET_URL_MARKER', data)
        self.assertNotIn('private-marker', data)
        self.assertEqual([f['evidence'] for f in report['findings'] if
                          f['code'] == 'requirements-include-unverified'],
                         ['requirements.txt:2', 'requirements.txt:3', 'requirements.txt:4'])
        self.assertEqual([f['evidence'] for f in report['findings'] if
                          f['code'] == 'requirements-include'], ['requirements.txt:1'])

    def test_requirements_bounds(self):
        self.write('requirements.txt', '-r first.txt\n')
        self.write('first.txt', '-r second.txt\n')
        self.write('second.txt', '-r third.txt\n')
        self.write('third.txt', '-r absent.txt\n')
        for bound in ('MAX_REQUIREMENTS_DEPTH', 'MAX_REQUIREMENTS_FILES'):
            with self.subTest(bound=bound), patch('setupdoctor.cli.'+bound, 1):
                report = self.scan()
                self.assertIn('requirements-scan-limit', self.codes(report))
                self.assertNotIn('requirements-include', self.codes(report))

    def test_requirements_workspace_relative_include_evidence(self):
        self.write('apps/api/requirements.txt', '-r ../../common/base.txt\n')
        self.write('common/base.txt', '-r missing.txt\n')
        report = scan_workspace(self.root)['projects'][1]
        self.assertEqual([f['evidence'] for f in report['findings'] if
                          f['code'] == 'requirements-include'], ['common/base.txt:1'])

    def test_cli_json_and_exit_code(self):
        self.write('package.json', '{invalid')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = main([str(self.root), '--json'])
        self.assertEqual(result, 1)
        self.assertEqual(json.loads(out.getvalue())['summary']['error'], 1)

if __name__ == '__main__':
    unittest.main()
