import json
import os
import sys
import textwrap
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


class VersionChangeTest(unittest.TestCase):
    def test_compare_candidate_to_exact_base_not_previous_commit(self):
        from scripts.plan_version_hosts import version_change

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                return subprocess.check_output(['git', '-C', str(repo), *args], text=True).strip()
            git('init', '-q')
            git('config', 'user.name', 'CI Test')
            git('config', 'user.email', 'ci@example.invalid')
            (repo / 'README.md').write_text('initial')
            git('add', '.')
            git('commit', '-qm', 'initial')
            initial = git('rev-parse', 'HEAD')
            (repo / 'pyproject.toml').write_text('[project]\nname="demo"\nversion="0.1.0"\n')
            git('add', '.')
            git('commit', '-qm', 'first version')
            base = git('rev-parse', 'HEAD')
            self.assertEqual(version_change(repo, initial, base), (None, '0.1.0'))
            (repo / 'pyproject.toml').write_text('[project]\nname="demo"\nversion="0.1.1"\n')
            git('commit', '-qam', 'version bump')
            (repo / 'README.md').write_text('unrelated')
            git('commit', '-qam', 'follow-up')
            candidate = git('rev-parse', 'HEAD')
            self.assertEqual(version_change(repo, base, candidate), ('0.1.0', '0.1.1'))
            self.assertIsNone(version_change(repo, git('rev-parse', 'HEAD^'), candidate))
            self.assertEqual(version_change(repo, candidate, candidate, force=True), ('0.1.1', '0.1.1'))
            git('switch', '-qc', 'candidate')
            git('switch', '-qc', 'base', base)
            (repo / 'other.md').write_text('base advanced')
            git('add', 'other.md')
            git('commit', '-qm', 'base advanced')
            new_base = git('rev-parse', 'HEAD')
            git('merge', '--no-ff', '-qm', 'candidate merge', 'candidate')
            self.assertEqual(version_change(repo, new_base, git('rev-parse', 'HEAD')), ('0.1.0', '0.1.1'))
            with self.assertRaises(ValueError):
                version_change(repo, 'main', candidate)


class VersionHostPlanTest(unittest.TestCase):
    def test_baseline_required_latest_stable_and_main_informational(self):
        from scripts.plan_version_hosts import plan
        a, b, c = 'a' * 40, 'b' * 40, 'c' * 40
        fetch = Mock(side_effect=[{'sha': a}, {'tag_name': 'v2.3.0', 'draft': False, 'prerelease': False}, {'sha': b}, {'sha': c}])
        self.assertEqual(plan('v2.2.0', fetch=fetch), {'include': [
            {'label': 'baseline', 'host_ref': a, 'required': True},
            {'label': 'latest-stable', 'host_ref': b, 'required': False},
            {'label': 'current-main', 'host_ref': c, 'required': False},
        ]})

    def test_dedup_retains_required_and_all_target_labels(self):
        from scripts.plan_version_hosts import plan
        a = 'a' * 40
        fetch = Mock(side_effect=[{'sha': a}, {'tag_name': 'v2.2.0', 'draft': False, 'prerelease': False}, {'sha': a}, {'sha': a}])
        self.assertEqual(plan('v2.2.0', fetch=fetch), {'include': [
            {'label': 'baseline-latest-stable-current-main', 'host_ref': a, 'required': True},
        ]})

    def test_explicit_required_stable_ref_gates_latest_stable(self):
        from scripts.plan_version_hosts import plan
        a, b, c = 'a' * 40, 'b' * 40, 'c' * 40
        fetch = Mock(side_effect=[{'sha': a}, {'tag_name': 'v2.3.0', 'draft': False, 'prerelease': False}, {'sha': b}, {'sha': c}, {'sha': b}])
        self.assertEqual(plan('v2.2.0', required_stable_refs=['v2.3.0'], fetch=fetch)['include'][1],
                         {'label': 'latest-stable-required-v2-3-0', 'host_ref': b, 'required': True})

    def test_reject_unresolvable_or_nonstable_declared_refs(self):
        from scripts.plan_version_hosts import plan
        with self.assertRaises(ValueError):
            plan('../unexpected', fetch=Mock())
        with self.assertRaises(ValueError):
            plan('v2.2.0', fetch=Mock(return_value={'sha': 'not-a-sha'}))
        with self.assertRaises(ValueError):
            plan('v2.2.0', required_stable_refs=['main'], fetch=Mock())


class CandidateApiApplicabilityTest(unittest.TestCase):
    def wheel(self, directory, *requirements, name="deerflow-extension-bots",
              version="0.1.0"):
        from zipfile import ZipFile
        path = Path(directory) / "deerflow_extension_bots-0.1.0-py3-none-any.whl"
        metadata = f"Metadata-Version: 2.3\nName: {name}\nVersion: {version}\n"
        metadata += "".join(f"Requires-Dist: {value}\n" for value in requirements)
        with ZipFile(path, "w") as archive:
            archive.writestr("deerflow_extension_bots-0.1.0.dist-info/METADATA", metadata)
        return path

    def assess(self, path, api, required):
        from scripts.candidate_dependencies import candidate_api_applicable
        return candidate_api_applicable(
            path, package="deerflow-extension-bots", candidate_version="0.1.0",
            host_api=api, required=required)

    def test_incompatible_optional_host_is_not_applicable_but_required_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            wheel = self.wheel(directory, "deerflow-extension-api>=0.2.10,<0.3")
            self.assertFalse(self.assess(wheel, "0.2.9", False))
            with self.assertRaisesRegex(ValueError, "required host"):
                self.assess(wheel, "0.2.9", True)
            self.assertTrue(self.assess(wheel, "0.2.16", False))
            self.assertTrue(self.assess(wheel, "0.2.16", True))

    def test_inactive_marker_missing_api_or_bad_metadata_cannot_be_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            for requirements in ((), ("deerflow-extension-api>=0.2.10; extra == 'optional'",),
                                 ("deerflow-extension-api=>0.2.10",)):
                with self.subTest(requirements=requirements), self.assertRaises(ValueError):
                    self.assess(self.wheel(directory, *requirements), "0.2.9", False)
            with self.assertRaises(ValueError):
                self.assess(self.wheel(directory, "deerflow-extension-api>=0.2.10",
                                       name="some-other-package"), "0.2.9", False)

    def test_multiple_active_requirements_follow_pep508_and_upper_bounds(self):
        with tempfile.TemporaryDirectory() as directory:
            wheel = self.wheel(directory, "deerflow-extension-api>=0.2.10",
                               "DeerFlow_Extension_API<0.3; extra == ''")
            self.assertTrue(self.assess(wheel, "0.2.16", False))
            self.assertFalse(self.assess(wheel, "0.3.0", False))

    def test_candidate_workflow_requires_applicability_for_every_install_test_receipt(self):
        verifier = (ROOT / ".github/workflows/extension-reusable-candidate-check.yml").read_text()
        for name in (
            "Install the exact wheel with the host API and harness constrained",
            "Smoke test installed report-sections wheel through host loader",
            "Stage compatibility tests apart from the source package",
            "Run compatibility tests against the candidate wheel",
            "Run declared release check", "Write successful candidate test receipt",
        ):
            with self.subTest(step=name):
                step = verifier.split(f"- name: {name}", 1)[1].split("\n      - ", 1)[0]
                self.assertIn("steps.api-check.outputs.applicable == 'true'", step)
        upload = verifier.split("uses: actions/upload-artifact@", 1)[1].split("\n      - ", 1)[0]
        self.assertIn("steps.api-check.outputs.applicable == 'true'", upload)
        self.assertIn("not_applicable", verifier)


class VersionWorkflowTest(unittest.TestCase):
    def test_release_uses_trusted_fast_path_or_automatic_read_only_fallback(self):
        template = (ROOT / 'template/extension-release.yml').read_text()
        self.assertIn('extension-reusable-version-ci.yml@PINNED_DEVOPS_COMMIT', template)
        self.assertIn('force_candidate: true', template)
        self.assertIn('needs.prepare.outputs.reused', template)
        self.assertIn('needs.fallback.result', template)
        self.assertIn('!cancelled()', template)
        self.assertIn('Match tag to package version and name', template)
        self.assertIn('Require tag commit on main', template)
        self.assertNotIn('uv build --sdist', template)
        self.assertIn('name: release-assets-${{ github.run_attempt }}', template)
        self.assertIn('needs: release-assets', template)
        prefix, suffix = template.split('  publish:\n', 1)
        self.assertNotIn('id-token: write', prefix)
        self.assertIn('id-token: write', suffix)
        self.assertNotIn('actions/checkout@', suffix)

    def test_publish_explicitly_requires_verified_assets_despite_skipped_ancestor(self):
        template = (ROOT / 'template/extension-release.yml').read_text()
        publish = template.split('  publish:\n', 1)[1].split('  github-release:', 1)[0]
        self.assertIn("if: ${{ !cancelled() && needs.release-assets.result == 'success' }}", publish)

    def test_github_release_requires_both_successful_jobs(self):
        template = (ROOT / 'template/extension-release.yml').read_text()
        release = template.split('  github-release:\n', 1)[1].split('  release-status:', 1)[0]
        self.assertIn("if: ${{ !cancelled() && needs.publish.result == 'success' && needs.release-assets.result == 'success' }}", release)

    def test_terminal_status_prevents_an_unpublished_green_release(self):
        template = (ROOT / 'template/extension-release.yml').read_text()
        self.assertIn('  release-status:\n', template)
        status = template.split('  release-status:\n', 1)[1]
        self.assertIn('needs: [prepare, release-assets, publish, github-release]', status)
        self.assertIn('if: ${{ !cancelled() }}', status)
        for name in ('prepare', 'release-assets', 'publish', 'github-release'):
            self.assertIn('needs.' + name + '.result', status)

    def test_real_actions_simulation_matches_production_job_dependencies_and_guards(self):
        import re
        template = (ROOT / 'template/extension-release.yml').read_text()
        simulation = (ROOT / '.github/workflows/release-dag-simulation.yml').read_text()
        for job in ('fallback', 'release-assets', 'publish', 'github-release', 'release-status'):
            def scheduling(workflow):
                block = workflow.split('  ' + job + ':\n', 1)[1]
                block = re.split(r'^  [a-z-]+:', block, maxsplit=1, flags=re.M)[0]
                return re.search(r'^    needs:.*$', block, re.M).group(), re.search(
                    r'^    if:.*(?:\n      [^\n]+)*', block, re.M).group()
            with self.subTest(job=job):
                self.assertEqual(scheduling(template), scheduling(simulation))
        self.assertIn('permissions: {}', simulation)
        self.assertNotIn('id-token: write', simulation)
        self.assertNotIn('contents: write', simulation)
        self.assertNotIn('environment:', simulation)
        self.assertNotIn('uses:', simulation)

    def test_channel_callers_keep_one_stable_reference_and_no_mutable_tool_checkout(self):
        ci = (ROOT / 'template/extension-ci-channel-v1.yml').read_text()
        release = (ROOT / 'template/extension-release-channel-v1.yml').read_text()
        for caller, file in ((ci, 'extension-channel-ci-v1.yml'), (release, 'extension-channel-release-v1.yml')):
            self.assertEqual(caller.count('uses: deer-flow/deer-flow-devops/'), 1)
            self.assertIn(f'{file}@ci-v1', caller)
            self.assertNotIn('PINNED_DEVOPS_COMMIT', caller)
        for file in ('extension-channel-ci-v1.yml', 'extension-channel-release-v1.yml'):
            workflow = (ROOT / '.github/workflows' / file).read_text()
            self.assertIn('job.workflow_sha', workflow)
            self.assertIn('job.workflow_repository', workflow)
            self.assertIn('git -C version-tools rev-parse HEAD', workflow)
            self.assertNotIn('id-token: write', workflow)
            self.assertNotIn('contents: write', workflow)
            self.assertNotIn('pypa/gh-action-pypi-publish', workflow)
            self.assertNotIn('secrets: inherit', workflow)
            self.assertNotIn('@ci-v1', workflow)
        for privileged in ('id-token: write', 'contents: write'):
            self.assertEqual(release.count(privileged), 1)
        self.assertIn("needs.release-assets.result == 'success'", release)
        self.assertIn("needs.publish.result == 'success'", release)
        self.assertIn('release-status:', release)
        self.assertNotIn('actions/checkout@', release)
        self.assertIn('--channel-v1', (ROOT / '.github/workflows/extension-channel-release-v1.yml').read_text())

    def test_local_publisher_independently_checks_actual_release_channel_reference(self):
        import json
        from unittest.mock import patch
        template = (ROOT / 'template/extension-release-channel-v1.yml').read_text()
        verify = template.split('  verify-channel:\n', 1)[1].split('  publish:', 1)[0]
        self.assertIn('actions: read', verify)
        self.assertNotIn('id-token: write', verify)
        publish = template.split('  publish:\n', 1)[1].split('  github-release:', 1)[0]
        self.assertIn("needs.verify-channel.result == 'success'", publish)
        code = textwrap.dedent(verify.split('        run: |\n', 1)[1])
        sha, source, tip, main = ('a' * 40, 'c' * 40, 'd' * 40, 'e' * 40)
        repo = 'deer-flow/deerflow-extension-demo'
        center = 'repos/deer-flow/deer-flow-devops'
        base = 'deer-flow/deer-flow-devops/.github/workflows/extension-channel-release-v1.yml'
        run = {'id': 42, 'run_attempt': 2, 'event': 'push', 'path': '.github/workflows/release.yml',
               'head_branch': 'v0.1.0', 'head_sha': source, 'repository': {'full_name': repo},
               'head_repository': {'full_name': repo}, 'referenced_workflows': [
            {'path': base + '@ci-v1', 'ref': 'refs/heads/ci-v1', 'sha': sha}]}
        env = {'GITHUB_REPOSITORY': repo, 'GITHUB_RUN_ID': '42',
               'GITHUB_RUN_ATTEMPT': '2', 'GITHUB_EVENT_NAME': 'push', 'GITHUB_REF_NAME': 'v0.1.0',
               'GITHUB_REF': 'refs/tags/v0.1.0', 'SOURCE_SHA': source,
               'DEVOPS_REF': sha, 'ARTIFACT_NAME': 'release-assets-2'}
        channel = {'name': 'ci-v1', 'protected': True, 'commit': {'sha': tip}}
        main_branch = {'name': 'main', 'protected': True, 'commit': {'sha': main}}
        def validate(received=run, overrides=None, responses=None):
            endpoints = {
                f'repos/{repo}/actions/runs/42/attempts/2': received,
                f'repos/{repo}/git/ref/tags/v0.1.0': {'ref': 'refs/tags/v0.1.0', 'object': {'type': 'commit', 'sha': source}},
                center + '/branches/ci-v1': channel,
                center + '/branches/main': main_branch,
                center + '/git/matching-refs/tags/ci-v1': [],
                center + f'/compare/{sha}...{tip}': {'merge_base_commit': {'sha': sha}, 'status': 'ahead'},
                center + f'/compare/{tip}...{main}': {'merge_base_commit': {'sha': tip}, 'status': 'ahead'},
            }
            endpoints.update(responses or {})
            def api(command, **kwargs):
                return json.dumps(endpoints[command[-1]])
            with patch.dict(os.environ, {**env, **(overrides or {})}, clear=True), \
                 patch('subprocess.check_output', side_effect=api):
                exec(code, {})
        validate()
        for bad in (
            {**run, 'run_attempt': 1}, {**run, 'event': 'pull_request'},
            {**run, 'path': '.github/workflows/other.yml'}, {**run, 'head_branch': 'v0.2.0'},
            {**run, 'head_sha': 'f' * 40}, {**run, 'head_repository': {'full_name': 'fork/demo'}},
            {**run, 'repository': {'full_name': 'wrong/demo'}},
            {**run, 'referenced_workflows': [{'path': base + '@ci-v1', 'ref': 'refs/tags/ci-v1', 'sha': sha}]},
            {**run, 'referenced_workflows': [{'path': base + '@ci-v1', 'ref': 'refs/heads/ci-v1', 'sha': 'b' * 40}]},
            {**run, 'referenced_workflows': []},
        ):
            with self.subTest(bad=bad), self.assertRaises((AssertionError, ValueError)):
                validate(bad)
        for bad in ({'ARTIFACT_NAME': 'release-assets-1'}, {'GITHUB_REF': 'refs/heads/main'},
                    {'SOURCE_SHA': 'f' * 40}, {'GITHUB_EVENT_NAME': 'workflow_dispatch'}):
            with self.subTest(bad=bad), self.assertRaises((AssertionError, ValueError)):
                validate(overrides=bad)
        for responses in (
            {f'repos/{repo}/git/ref/tags/v0.1.0': {'ref': 'refs/tags/v0.1.0', 'object': {'type': 'commit', 'sha': 'f' * 40}}},
            {f'repos/{repo}/git/ref/tags/v0.1.0': {'ref': 'refs/tags/v0.1.0', 'object': {'type': 'tree', 'sha': source}}},
            {center + '/branches/ci-v1': {**channel, 'protected': False}},
            {center + '/branches/main': {**main_branch, 'protected': False}},
            {center + '/git/matching-refs/tags/ci-v1': [{'ref': 'refs/tags/ci-v1'}]},
            {center + f'/compare/{sha}...{tip}': {'merge_base_commit': {'sha': 'f' * 40}, 'status': 'diverged'}},
            {center + f'/compare/{tip}...{main}': {'merge_base_commit': {'sha': 'f' * 40}, 'status': 'diverged'}},
        ):
            with self.subTest(responses=responses), self.assertRaises((AssertionError, ValueError)):
                validate(responses=responses)
        # No promotion during validation, or a later fast-forward, are both safe.
        validate(responses={center + '/branches/ci-v1': {**channel, 'commit': {'sha': sha}},
                            center + f'/compare/{sha}...{main}': {'merge_base_commit': {'sha': sha}, 'status': 'ahead'}})
        validate(responses={center + '/git/matching-refs/tags/ci-v1': [{'ref': 'refs/tags/ci-v1-test'}]})
        # Annotated and lightweight tags both resolve to the same commit.
        tag_sha = 'b' * 40
        validate(responses={f'repos/{repo}/git/ref/tags/v0.1.0': {
                                'ref': 'refs/tags/v0.1.0', 'object': {'type': 'tag', 'sha': tag_sha}},
                            f'repos/{repo}/git/tags/{tag_sha}': {'object': {'type': 'commit', 'sha': source}}})
        with self.assertRaises(ValueError):
            validate(responses={f'repos/{repo}/git/ref/tags/v0.1.0': {
                                    'ref': 'refs/tags/v0.1.0', 'object': {'type': 'tag', 'sha': tag_sha}},
                                f'repos/{repo}/git/tags/{tag_sha}': {'object': {'type': 'tag', 'sha': tag_sha}}})


    def test_all_seed_manifests_render_shared_policy_with_channel_workflows(self):
        from scripts.host_policy import read_policy
        script = (ROOT / 'scripts/seed_extension.sh').read_text()
        self.assertIn('template/extension-$workflow-channel-v1.yml', script)
        self.assertNotIn('PINNED_DEVOPS_COMMIT', script)
        with tempfile.TemporaryDirectory() as tmp:
            policy_path = Path(tmp) / 'compatibility.toml'
            for manifest in sorted((ROOT / 'extensions').glob('*.json')):
                with self.subTest(manifest=manifest.name):
                    host_ref = json.loads(manifest.read_text())['host_ref']
                    policy_path.write_text((ROOT / 'template/extension-host-policy.toml').read_text().replace('v2.2.0', host_ref))
                    self.assertEqual(read_policy(policy_path).host_ref, host_ref)
        for kind in ('ci', 'release'):
            rendered = (ROOT / 'template' / f'extension-{kind}-channel-v1.yml').read_text()
            self.assertNotIn('PINNED_DEVOPS_COMMIT', rendered)
            self.assertNotIn('host_ref: v2.2.0', rendered)
            self.assertIn(f'extension-channel-{kind}-v1.yml@ci-v1', rendered)

    def test_version_matrix_builds_once_and_skips_unchanged_version(self):
        workflow = (ROOT / '.github/workflows/extension-reusable-version-ci.yml').read_text()
        self.assertIn("if: steps.plan.outputs.changed == 'true'", workflow)
        self.assertIn("if: needs.candidate.outputs.changed == 'true'", workflow)
        self.assertEqual(workflow.count('uv build '), 1)
        self.assertIn("uv build --out-dir ../dist", workflow)
        self.assertIn("version-candidate-sdist-${{ github.run_attempt }}", workflow)
        self.assertIn("github.event.before", workflow)
        self.assertIn('pull_request.base.sha', workflow)
        self.assertIn('fromJSON(needs.candidate.outputs.matrix)', workflow)
        self.assertNotIn('pull_request_target', workflow)
        self.assertNotIn('id-token: write', workflow)

    def test_candidate_verifier_never_rebuilds_or_claims_publication_evidence(self):
        verifier = (ROOT / '.github/workflows/extension-reusable-candidate-check.yml').read_text()
        self.assertNotIn('uv build', verifier)
        self.assertIn('actions/download-artifact@', verifier)
        self.assertIn('check_wheel(', verifier)
        self.assertIn('continue-on-error: ${{ !inputs.required }}', verifier)
        self.assertIn('if: failure()', verifier)
        self.assertIn('candidate-compatibility-${{ inputs.label }}', verifier)
        self.assertIn("'stage': 'candidate'", verifier)
        self.assertNotIn('release_tag', verifier)

    def test_report_sections_smoke_tests_configure_storage_path(self):
        for name in ('extension-reusable-ci.yml', 'extension-reusable-candidate-check.yml'):
            with self.subTest(workflow=name), tempfile.TemporaryDirectory() as directory:
                workflow = (ROOT / '.github/workflows' / name).read_text()
                step = workflow.split('- name: Smoke test installed report-sections wheel through host loader', 1)[1]
                setup = step.split('with TemporaryDirectory() as directory:\n', 1)[1].split('loaded, diagnostics =', 1)[0]
                # Capture the configuration passed to the loader without installing DeerFlow.
                scope = {'Path': Path, 'directory': directory, 'ExtensionSpec': dict}
                exec(textwrap.dedent(setup), scope)
                self.assertEqual(scope['spec']['config'], {
                    'enabled': True, 'storage_path': str(Path(directory) / 'sections.sqlite'),
                })

    def test_test_stage_copies_installed_wheel_files_not_checkout_source(self):
        workflow = (ROOT / '.github/workflows/extension-reusable-candidate-check.yml').read_text()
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


    def test_stable_policy_check_runs_even_if_matrix_failed_or_skipped(self):
        workflow = (ROOT / '.github/workflows/extension-reusable-version-ci.yml').read_text()
        policy = workflow.split('  policy:\n', 1)[1]
        self.assertIn('name: version-policy', policy)
        self.assertIn('if: always()', policy)
        self.assertIn('needs: [candidate, compatibility]', policy)
        self.assertIn('CANDIDATE_RESULT: ${{ needs.candidate.result }}', policy)
        self.assertIn('COMPATIBILITY_RESULT: ${{ needs.compatibility.result }}', policy)

    def test_policy_gate_rejects_failures_and_accepts_unchanged_or_passed(self):
        workflow = (ROOT / '.github/workflows/extension-reusable-version-ci.yml').read_text()
        policy = workflow.split('  policy:\n', 1)[1]
        code = textwrap.dedent(policy.split('        run: |\n', 1)[1].split('      - name: Check out trusted evidence tools', 1)[0])
        for candidate, changed, compatibility, expected in [
            ('success', 'false', 'skipped', 0),
            ('success', 'true', 'success', 0),
            ('success', 'true', 'failure', 1),
            ('success', 'true', 'cancelled', 1),
            ('success', 'true', 'skipped', 1),
            ('failure', '', 'skipped', 1),
            ('cancelled', '', 'skipped', 1),
            ('success', '', 'skipped', 1),
        ]:
            with self.subTest(candidate=candidate, changed=changed, compatibility=compatibility):
                env = {**os.environ, 'CANDIDATE_RESULT': candidate, 'VERSION_CHANGED': changed,
                       'COMPATIBILITY_RESULT': compatibility}
                result = subprocess.run(['bash', '-e', '-c', code], env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

class SharedReleasePolicyTest(unittest.TestCase):
    def test_one_policy_maps_to_both_ci_inputs_and_registry_claims(self):
        from scripts.host_policy import read_policy
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'compatibility.toml'
            path.write_text('host_ref = "' + 'a' * 40 + '"\nrequired_stable_refs = ["v2.2.0"]\n')
            policy = read_policy(path)
            self.assertEqual(policy.host_ref, 'a' * 40)
            self.assertEqual(policy.required_stable_refs, ('v2.2.0',))
            self.assertEqual(policy.registry_claims, ['dev:' + 'a' * 40, '2.2.0'])
            path.write_text('host_ref = "main"\nrequired_stable_refs = []\n')
            self.assertEqual(read_policy(path).registry_claims, ['current-main'])

    def test_invalid_policy_cannot_silently_fall_back(self):
        from scripts.host_policy import read_policy
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'compatibility.toml'
            for content in ('host_ref = "feature"\nrequired_stable_refs = []',
                            'host_ref = "v2.2.0"\nrequired_stable_refs = ["main"]',
                            'host_ref = "v2.2.0"\nrequired_stable_refs = ["v2.2.0", "v2.2.0"]',
                            'host_ref = "v2.2.0"\nrequired_stable_refs = []\nextra = true'):
                path.write_text(content)
                with self.subTest(content=content), self.assertRaises(ValueError):
                    read_policy(path)

    def test_manual_candidate_refresh_does_not_run_standalone_baseline_or_main(self):
        template = (ROOT / 'template/extension-ci.yml').read_text()
        baseline = template.split('  compatible-release:\n', 1)[1].split('  version-compatibility:', 1)[0]
        main = template.split('  current-main:\n', 1)[1]
        self.assertIn("github.event_name != 'workflow_dispatch' || !inputs.verify_release_candidate", baseline)
        self.assertIn("github.event_name == 'schedule' || (github.event_name == 'workflow_dispatch' && !inputs.verify_release_candidate)", main)
        self.assertIn("needs.host-policy.outputs.host_ref", baseline)
        version = template.split('  version-compatibility:\n',1)[1].split('  current-main:',1)[0]
        self.assertIn("!cancelled()", version) # still produce a failed policy check on invalid/failed host config


    def test_dependency_delta_records_added_removed_and_changed_versions(self):
        from scripts.candidate_dependencies import dependency_delta
        self.assertEqual(
            dependency_delta({'unchanged':'1','charset-normalizer':'3.4.7','removed':'2'},
                {'unchanged':'1','charset-normalizer':'3.5.3','opendockit':'0.4.3'}),
            {'charset-normalizer': {'before':'3.4.7','after':'3.5.3'},
             'opendockit': {'before':None,'after':'0.4.3'}, 'removed':{'before':'2','after':None}})

    def test_invalid_policy_fails_planner_before_unchanged_version_skip(self):
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/plan_version_hosts.py'),
            '--host-ref', '', '--extension', '.', '--base', 'a' * 40,
            '--candidate', 'a' * 40], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('host_ref must be', result.stderr)
        self.assertNotIn('changed=false', result.stdout)

class CustomReleaseCheckTest(unittest.TestCase):
    def test_opt_in_validates_fixed_non_symlink_script(self):
        from scripts.host_policy import read_policy
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / '.github'
            root.mkdir()
            config = root / 'deerflow-compatibility.toml'
            base = 'host_ref = "v2.2.0"\nrequired_stable_refs = []\n'
            config.write_text(base)
            self.assertFalse(read_policy(config).release_check)
            config.write_text(base + 'release_check = true\n')
            with self.assertRaises(ValueError):
                read_policy(config)
            (root / 'scripts').mkdir()
            script = root / 'scripts/release-check.sh'
            script.write_text('#!/bin/bash\nexit 0\n')
            self.assertTrue(read_policy(config).release_check)
            config.write_text(base + 'release_check = "true"\n')
            with self.assertRaises(ValueError):
                read_policy(config)
            config.write_text(base + 'release_check = true\n')
            script.unlink()
            script.symlink_to(config)
            with self.assertRaises(ValueError):
                read_policy(config)

    def test_run_custom_release_check_from_host_with_exact_wheel_environment(self):
        from scripts.host_policy import run_release_check
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            extension, host = root/'extension', root/'host'
            script = extension/'.github/scripts/release-check.sh'
            script.parent.mkdir(parents=True)
            host.mkdir()
            wheels = root/'dist'
            wheels.mkdir()
            wheel = wheels/'demo-0.1-py3-none-any.whl'
            wheel.write_bytes(b'candidate')
            script.write_text('test "$PWD" = "$DEERFLOW_HOST_DIR/backend"\n'
                'test "$DEERFLOW_EXTENSION_SOURCE" = "' + str(extension.resolve()) + '"\n'
                'test "$DEERFLOW_WHEEL" = "' + str(wheel.resolve()) + '"\n'
                'test -x "$DEERFLOW_PYTHON"\n'
                'test "$DEERFLOW_HOST_SHA" = "' + 'a'*40 + '"\n')
            (host/'backend').mkdir()
            run_release_check(extension, host, wheel, Path(sys.executable), 'a'*40)
            script.write_text('exit 9\n')
            with self.assertRaises(subprocess.CalledProcessError):
                run_release_check(extension, host, wheel, Path(sys.executable), 'a'*40)
            script.unlink()
            with self.assertRaises(ValueError):
                run_release_check(extension, host, wheel, Path(sys.executable), 'a'*40)

    def test_shared_gate_wired_before_receipt_in_both_ci_paths(self):
        candidate = (ROOT/'.github/workflows/extension-reusable-candidate-check.yml').read_text()
        ordinary = (ROOT/'.github/workflows/extension-reusable-ci.yml').read_text()
        version = (ROOT/'.github/workflows/extension-reusable-version-ci.yml').read_text()
        ci = (ROOT/'template/extension-ci.yml').read_text()
        release = (ROOT/'template/extension-release.yml').read_text()
        self.assertLess(candidate.index('Run declared release check'), candidate.index('Write successful candidate test receipt'))
        self.assertIn('Run declared release check', ordinary)
        self.assertIn('release_check: ${{ inputs.release_check }}', version)
        self.assertIn('release_check: ${{ needs.host-policy.outputs.release_check == \'true\' }}', ci)
        self.assertIn('release_check: ${{ needs.prepare.outputs.release_check == \'true\' }}', release)
        self.assertNotIn('Run declared release check', release.split('  publish:\n')[1])

    def test_ordinary_release_check_validates_pin_before_checkout(self):
        workflow=(ROOT/'.github/workflows/extension-reusable-ci.yml').read_text()
        gate=workflow.split('- name: Validate declared release check revision',1)[1].split('- name: Check out pinned release-check runner',1)[0]
        source=textwrap.dedent(gate.split('run: |\n',1)[1])
        for ref, expected in [('',1),('main',1),('abc123',1),('a'*40,0)]:
            result=subprocess.run(['bash','-e','-c',source],env={**os.environ,'DEVOPS_REF':ref},capture_output=True,text=True)
            self.assertEqual(result.returncode,expected,result.stdout+result.stderr)

    def test_ordinary_install_and_release_gate_require_one_wheel(self):
        workflow=(ROOT/'.github/workflows/extension-reusable-ci.yml').read_text()
        for step, folder in [('Build and install the extension wheel','dist'),('Run declared release check','host/dist')]:
            code=workflow.split('- name: '+step,1)[1].split('        run: |\n',1)[1].split('      - name:',1)[0]
            guard=textwrap.dedent(code[code.index('          shopt -s nullglob'):code.index('          # Exactly one wheel has been selected.')])
            for n in (0,1,2):
                with tempfile.TemporaryDirectory() as tmp:
                    root=Path(tmp); dist=root/folder;dist.mkdir(parents=True)
                    for i in range(n): (dist/(str(i)+'.whl')).write_bytes(b'wheel')
                    result=subprocess.run(['bash','-e','-c',guard],cwd=root,capture_output=True,text=True)
                    self.assertEqual(result.returncode,0 if n==1 else 1,result.stdout+result.stderr)


class SeedChannelTest(unittest.TestCase):
    @staticmethod
    def git(repo, *args, env=None):
        return subprocess.check_output(['git', '-C', str(repo), *args], env=env, text=True).strip()

    @staticmethod
    def required_rules(*contexts):
        return [{'type': 'pull_request'}, {'type': 'required_status_checks',
                 'parameters': {'required_status_checks': [
                     {'context': context, 'integration_id': app} for context, app in contexts]}}]

    def run_seed(self, mode, collision=None, invalid_host=False, rules=None,
                 expected_gate='extension-required', second_rules=None):
        """Run the actual shell Seed with local git only and an offline gh stub."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            target, source, base = (tmp / name for name in ('target.git', 'source', 'base'))
            bindir = tmp / 'bin'
            bindir.mkdir()
            if rules is None:
                rules = self.required_rules(('extension-required', 15368))
            env = {**os.environ, 'PATH': str(bindir) + os.pathsep + os.environ['PATH'],
                   'GIT_ALLOW_PROTOCOL': 'file', 'GIT_CONFIG_NOSYSTEM': '1',
                   'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_TERMINAL_PROMPT': '0',
                   'GIT_AUTHOR_NAME': 'Seed test', 'GIT_AUTHOR_EMAIL': 'seed@example.invalid',
                   'GIT_COMMITTER_NAME': 'Seed test', 'GIT_COMMITTER_EMAIL': 'seed@example.invalid',
                   'SEED_TEST_TARGET': str(target), 'SEED_TEST_PR': str(tmp / 'pr.json'),
                   'SEED_TEST_RULES': json.dumps([rules]),
                   'SEED_TEST_RULES_SECOND': json.dumps([second_rules if second_rules is not None else rules]),
                   'SEED_TEST_GATE_COUNTER': str(tmp / 'rules-count'),
                   'REPOSITORY': 'deerflow-extension-notebook-preview', 'EXTENSION_ID': 'notebook-preview',
                   'EXTENSION_TEMPLATE': 'python' if mode == 'starter' else '',
                   'EXTENSION_LICENSE': '', 'LEGACY_TEST_PATH': '', 'LEGACY_TEST_SOURCE': '',
                   'SOURCE_PATH': 'extension' if mode == 'subpath' else '.',
                   'CODEOWNERS': '@example-owner',
                   'HOST_REF': 'invalid' if invalid_host else ('a' * 40 if mode != 'root' else 'v2.2.0')}
            env.pop('GH_TOKEN', None)
            env.pop('GITHUB_TOKEN', None)
            gh = bindir / 'gh'
            gh.write_text(textwrap.dedent('''\
                #!/usr/bin/env python3
                import json, os, pathlib, subprocess, sys
                args = sys.argv[1:]
                if args == ['auth', 'setup-git']:
                    pass
                elif args[:3] == ['repo', 'clone', 'deer-flow/deerflow-extension-notebook-preview'] and args[4:] == ['--', '--quiet']:
                    subprocess.run(['git', 'clone', '--quiet', os.environ['SEED_TEST_TARGET'], args[3]], check=True)
                elif args == ['api', '--paginate', '--slurp', 'repos/deer-flow/deerflow-extension-notebook-preview/rules/branches/main']:
                    counter = pathlib.Path(os.environ['SEED_TEST_GATE_COUNTER'])
                    count = int(counter.read_text()) if counter.exists() else 0
                    print(os.environ['SEED_TEST_RULES' if count == 0 else 'SEED_TEST_RULES_SECOND'])
                    counter.write_text(str(count + 1))
                elif args[:2] == ['pr', 'create'] and '--draft' in args:
                    pathlib.Path(os.environ['SEED_TEST_PR']).write_text(json.dumps(args))
                else:
                    raise SystemExit('Unexpected gh command: ' + repr(args))
                '''))
            gh.chmod(0o755)
            for repo, flags in ((target, ('--bare',)), (source, ()), (base, ())):
                repo.mkdir()
                self.git(repo, 'init', '-q', '--initial-branch=main', *flags, env=env)
            (base / 'README.md').write_text('initial README')
            self.git(base, 'add', 'README.md', env=env)
            self.git(base, 'commit', '-qm', 'initial', env=env)
            self.git(base, 'push', str(target), 'main', env=env)
            src = source / 'extension' if mode == 'subpath' else source
            src.mkdir(exist_ok=True)
            (src / 'pyproject.toml').write_text('[project]\nname="deerflow-extension-notebook-preview"\nversion="0.1.0"\n')
            (src / 'source-marker.txt').write_text('source bytes')
            if collision:
                kind, path = collision
                dest = src / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                if kind == 'symlink':
                    dest.symlink_to('missing-target')
                else:
                    dest.write_text('source-owned content')
            self.git(source, 'add', '.', env=env)
            self.git(source, 'commit', '-qm', 'source', env=env)
            result = subprocess.run(['bash', str(ROOT / 'scripts/seed_extension.sh'), str(source)],
                                    cwd=tmp, env=env, text=True, capture_output=True, timeout=60)
            heads = self.git(target, 'for-each-ref', '--format=%(refname)', 'refs/heads', env=env).splitlines()
            self.assertEqual(self.git(target, 'ls-tree', '--name-only', 'main', env=env), 'README.md')
            if collision or invalid_host or expected_gate is None or second_rules is not None:
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(heads, ['refs/heads/main'])
                self.assertFalse((tmp / 'pr.json').exists())
                if collision:
                    self.assertIn('Source already provides', result.stdout + result.stderr)
                if expected_gate is None:
                    self.assertIn('Cannot determine target required CI check', result.stdout + result.stderr)
                if second_rules is not None:
                    self.assertIn('Required CI check changed during Seed', result.stdout + result.stderr)
                return
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(heads, ['refs/heads/bootstrap/import-source', 'refs/heads/main'])
            pr = json.loads((tmp / 'pr.json').read_text())
            self.assertIn('--draft', pr)
            self.assertEqual(pr[pr.index('--base') + 1], 'main')
            branch = 'bootstrap/import-source'
            for kind in ('ci', 'release'):
                actual = subprocess.check_output(['git', '-C', str(target), 'show', f'{branch}:.github/workflows/{kind}.yml'], env=env)
                expected = (ROOT / 'template' / f'extension-{kind}-channel-v1.yml').read_bytes()
                if kind == 'ci':
                    expected = expected.replace(b'    name: extension-required\n', f'    name: {expected_gate}\n'.encode())
                self.assertEqual(actual, expected)
            actual = self.git(target, 'show', f'{branch}:.github/deerflow-compatibility.toml', env=env)
            import tomllib
            self.assertEqual(tomllib.loads(actual)['host_ref'], env['HOST_REF'])
            self.assertEqual(tomllib.loads(actual)['required_stable_refs'], [])
            self.assertEqual(self.git(target, 'show', f'{branch}:.github/CODEOWNERS', env=env), '* @example-owner')
            if mode == 'starter':
                self.assertIn('test_registration.py', self.git(target, 'ls-tree', '-r', '--name-only', branch, env=env))
            else:
                self.assertEqual(self.git(target, 'show', f'{branch}:source-marker.txt', env=env), 'source bytes')
            # A repeat invocation must not overwrite an existing import branch or open another PR.
            (tmp / 'pr.json').unlink()
            again = subprocess.run(['bash', str(ROOT / 'scripts/seed_extension.sh'), str(source)],
                                   cwd=tmp, env=env, text=True, capture_output=True, timeout=60)
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            self.assertIn('already exists', again.stdout)
            self.assertFalse((tmp / 'pr.json').exists())
            self.assertEqual((tmp / 'rules-count').read_text(), '2')

    def test_starter_seed_with_selected_development_host(self):
        self.run_seed('starter')

    def test_source_seed_root_and_subpath(self):
        for mode in ('root', 'subpath'):
            with self.subTest(mode=mode):
                self.run_seed(mode)

    def test_source_collision_never_pushes_or_creates_pr(self):
        for path in ('.github/workflows/ci.yml', '.github/workflows/release.yml',
                     '.github/deerflow-compatibility.toml', '.github/CODEOWNERS'):
            with self.subTest(path=path):
                self.run_seed('root', ('file', path))
        for path in ('.github', '.github/workflows', '.github/workflows/release.yml'):
            with self.subTest(path=path):
                self.run_seed('root', ('symlink', path))

    def test_legacy_target_uses_existing_required_name(self):
        self.run_seed('root', rules=self.required_rules(('compatible-release / integration', 15368)),
                      expected_gate='compatible-release / integration')

    def test_invalid_required_rule_stops_actual_seed(self):
        for rules in ([], self.required_rules(('extension-required', 99)),
                      self.required_rules(('unexpected', 15368)),
                      self.required_rules(('extension-required', 15368), ('compatible-release / integration', 15368))):
            with self.subTest(rules=rules):
                self.run_seed('root', rules=rules, expected_gate=None)

    def test_changed_required_rule_stops_seed_before_push(self):
        self.run_seed('root', second_rules=self.required_rules(('compatible-release / integration', 15368)))

    def test_effective_rules_selector(self):
        from scripts.select_seed_gate import select_gate
        for gate in ('extension-required', 'compatible-release / integration'):
            # The same exact context may be required by multiple active rulesets.
            self.assertEqual(select_gate(self.required_rules((gate, 15368), (gate, 15368))), gate)
        for rules in ({}, [None], [{'type': 'required_status_checks', 'parameters': {}}],
                      self.required_rules(('extension-required', None)),
                      self.required_rules(('extension-required', 15368.0))):
            with self.subTest(rules=rules), self.assertRaises(ValueError):
                select_gate(rules)

    def test_invalid_host_never_pushes_or_creates_pr(self):
        self.run_seed('root', invalid_host=True)

    def test_required_bridge_matches_provisioned_rule_and_fails_closed(self):
        ci = (ROOT / 'template/extension-ci-channel-v1.yml').read_text()
        gate = ci.split('  extension-required:\n', 1)[1]
        self.assertIn('name: extension-required', gate)
        self.assertIn('context        = "extension-required"', (ROOT / 'template/extension.tf.tmpl').read_text())
        self.assertIn('integration_id = 15368', (ROOT / 'template/extension.tf.tmpl').read_text())
        self.assertIn('needs: shared-ci', gate)
        self.assertIn('always()', gate)
        self.assertIn("github.event_name == 'pull_request'", gate)
        self.assertIn('permissions: {}', gate)
        self.assertIn('SHARED_CI_RESULT: ${{ needs.shared-ci.result }}', gate)
        run = gate.split('        run: ', 1)[1].strip()
        for result in ('success', 'failure', 'skipped', 'cancelled', ''):
            with self.subTest(result=result):
                proc = subprocess.run(['bash', '-e', '-c', run], env={**os.environ, 'SHARED_CI_RESULT': result})
                self.assertEqual(proc.returncode == 0, result == 'success')

    def test_preflight_before_app_credentials_and_fail_closed(self):
        from scripts.verify_ci_channel import CENTER, WORKFLOWS, verify_channel
        workflow = (ROOT / '.github/workflows/seed-report-sections.yml').read_text()
        preflight = workflow.index('python3 scripts/verify_ci_channel.py')
        self.assertLess(preflight, workflow.index('actions/create-github-app-token'))
        self.assertLess(preflight, workflow.index('- name: Grant the provisioning App access'))
        self.assertIn('GH_TOKEN: ${{ github.token }}', workflow[:preflight])
        channel, main = 'a' * 40, 'b' * 40
        responses = {f'{CENTER}/branches/ci-v1': {'name': 'ci-v1', 'protected': True, 'commit': {'sha': channel}},
                     f'{CENTER}/branches/main': {'name': 'main', 'protected': True, 'commit': {'sha': main}},
                     f'{CENTER}/git/matching-refs/tags/ci-v1': [],
                     f'{CENTER}/compare/{channel}...{main}': {'status': 'ahead', 'merge_base_commit': {'sha': channel}}}
        for filename in WORKFLOWS:
            path = f'.github/workflows/{filename}'
            responses[f'{CENTER}/contents/{path}?ref={channel}'] = {'type': 'file', 'path': path}
        self.assertEqual(verify_channel(fetch=responses.__getitem__), channel)
        good = {**responses, f'{CENTER}/branches/main': {'name': 'main', 'protected': True, 'commit': {'sha': channel}},
                f'{CENTER}/git/matching-refs/tags/ci-v1': [{'ref': 'refs/tags/ci-v1-test'}]}
        self.assertEqual(verify_channel(fetch=good.__getitem__), channel)
        for bad in (
            {f'{CENTER}/branches/ci-v1': {'name': 'ci-v1', 'protected': False, 'commit': {'sha': channel}}},
            {f'{CENTER}/branches/main': {'name': 'main', 'protected': False, 'commit': {'sha': main}}},
            {f'{CENTER}/git/matching-refs/tags/ci-v1': [{'ref': 'refs/tags/ci-v1'}]},
            {f'{CENTER}/compare/{channel}...{main}': {'status': 'diverged', 'merge_base_commit': {'sha': channel}}},
            {f'{CENTER}/contents/.github/workflows/{WORKFLOWS[0]}?ref={channel}': {'type': 'dir', 'path': '.github/workflows'}},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verify_channel(fetch={**responses, **bad}.__getitem__)
        with self.assertRaises(subprocess.CalledProcessError):
            verify_channel(fetch=Mock(side_effect=subprocess.CalledProcessError(1, 'gh api')))
