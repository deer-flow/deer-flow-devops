import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


class ReleaseHostPlanTest(unittest.TestCase):
    def test_baseline_required_and_latest_release_optional(self):
        from scripts.plan_release_hosts import plan

        a, b = 'a' * 40, 'b' * 40
        fetch = Mock(side_effect=[{'sha': a}, {'tag_name': 'v2.3.0', 'draft': False, 'prerelease': False}, {'sha': b}])
        self.assertEqual(plan('v2.2.0', fetch), {'include': [
            {'label': 'baseline', 'host_ref': a, 'required': True},
            {'label': 'latest-stable', 'host_ref': b, 'required': False},
        ]})
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [
            '/commits/v2.2.0', '/releases/latest', '/commits/v2.3.0',
        ])

    def test_duplicate_host_commit_runs_once(self):
        from scripts.plan_release_hosts import plan

        a = 'a' * 40
        fetch = Mock(side_effect=[{'sha': a}, {'tag_name': 'v2.2.0', 'draft': False, 'prerelease': False}, {'sha': a}])
        self.assertEqual(plan('v2.2.0', fetch), {'include': [{'label': 'baseline', 'host_ref': a, 'required': True}]})

    def test_invalid_release_is_not_treated_as_stable(self):
        from scripts.plan_release_hosts import plan

        fetch = Mock(side_effect=[{'sha': 'a' * 40}, {'tag_name': 'v2.3.0-rc1', 'draft': False, 'prerelease': True}])
        with self.assertRaises(ValueError):
            plan('v2.2.0', fetch)

    def test_unresolvable_or_untrusted_ref_fails_closed(self):
        from scripts.plan_release_hosts import plan

        with self.assertRaises(ValueError):
            plan('../unexpected', Mock())
        with self.assertRaises(ValueError):
            plan('v2.2.0', Mock(return_value={'sha': 'not-a-sha'}))


class ReleaseWorkflowTest(unittest.TestCase):
    def test_publish_depends_on_verification_of_built_artifact(self):
        template = (ROOT / 'template/extension-release.yml').read_text()
        self.assertRegex(template, r'(?m)^  verify:\n    needs: build\n')
        self.assertIn('extension-reusable-release-check.yml@PINNED_DEVOPS_COMMIT', template)
        self.assertRegex(template, r'(?m)^  publish:\n    needs: verify\n')
        self.assertIn('artifact_name: distributions', template)
        self.assertIn('fromJSON(needs.build.outputs.matrix)', template)

    def test_all_seed_manifests_render_their_baseline_and_immutable_devops_ref(self):
        template = ROOT / 'template/extension-release.yml'
        script = (ROOT / 'scripts/seed_extension.sh').read_text()
        # Use the actual Seed sed expressions, not an independently written renderer.
        self.assertIn('s/PINNED_DEVOPS_COMMIT/$devops_commit/g', script)
        self.assertIn('s#HOST_REF: v2.2.0#HOST_REF: $HOST_REF#g', script)
        commit = 'a' * 40
        for manifest in sorted((ROOT / 'extensions').glob('*.json')):
            with self.subTest(manifest=manifest.name):
                host_ref = json.loads(manifest.read_text())['host_ref']
                rendered = subprocess.check_output(['sed', '-e', f's/PINNED_DEVOPS_COMMIT/{commit}/g',
                    '-e', f's#host_ref: v2.2.0#host_ref: {host_ref}#g',
                    '-e', f's#HOST_REF: v2.2.0#HOST_REF: {host_ref}#g', str(template)], text=True)
                self.assertNotIn('PINNED_DEVOPS_COMMIT', rendered)
                self.assertIn(f'HOST_REF: {host_ref}', rendered)
                self.assertIn(f'ref: {commit}', rendered)
                self.assertIn(f'extension-reusable-release-check.yml@{commit}', rendered)

    def test_test_stage_copies_installed_wheel_files_not_checkout_source(self):
        workflow = (ROOT / '.github/workflows/extension-reusable-release-check.yml').read_text()
        stage_step = workflow.split('- name: Stage compatibility tests apart from the source package', 1)[1]
        code = stage_step.split("<<'PY'\n", 1)[1].split('          PY\n', 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'extension'
            (source / 'tests').mkdir(parents=True)
            (source / 'demo').mkdir()
            (source / 'demo/__init__.py').write_text('SOURCE_ONLY = True\n')
            (source / 'tests/test_demo.py').write_text('from demo import INSTALLED\nassert INSTALLED\n')
            site = root / 'site'
            (site / 'demo').mkdir(parents=True)
            (site / 'demo/__init__.py').write_text('INSTALLED = True\n')
            metadata = site / 'deerflow_demo-0.1.0.dist-info'
            metadata.mkdir()
            (metadata / 'METADATA').write_text('Name: deerflow-demo\nVersion: 0.1.0\n')
            (metadata / 'RECORD').write_text('demo/__init__.py,,\n')
            env = {**os.environ, 'SOURCE_REPOSITORY': 'deer-flow/deerflow-demo', 'PYTHONPATH': str(site)}
            subprocess.run([sys.executable, '-c', textwrap.dedent(code)], cwd=root, env=env, check=True)
            self.assertEqual((root / 'extension-tests/demo/__init__.py').read_text(), 'INSTALLED = True\n')
            subprocess.run([sys.executable, '-c', 'from demo import INSTALLED; assert INSTALLED'], cwd=root / 'extension-tests', env=env, check=True)

    def test_release_verifier_does_not_rebuild(self):
        path = ROOT / '.github/workflows/extension-reusable-release-check.yml'
        verifier = path.read_text()
        self.assertNotIn('uv build', verifier)
        self.assertIn('actions/download-artifact@', verifier)
        self.assertIn('check_wheel(', verifier)
        self.assertIn('id: integration-tests', verifier)
        self.assertIn('compatibility-${{ inputs.label }}', verifier)
        self.assertIn('continue-on-error: ${{ !inputs.required }}', verifier)


if __name__ == '__main__':
    unittest.main()
