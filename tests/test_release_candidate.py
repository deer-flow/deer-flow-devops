import copy
import hashlib
import io
import json
import unittest
import zipfile
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from scripts import release_candidate as gate

SHA = "a"*40
TREE = "b"*40
PIN = "c"*40
HOST = "d"*40
REPO = "deer-flow/deerflow-extension-demo"
WHEEL = "deerflow_extension_demo-0.1.0-py3-none-any.whl"
PAYLOAD = b"candidate wheel bytes"
SDIST = "deerflow_extension_demo-0.1.0.tar.gz"
SOURCE = b"candidate source distribution"
SOURCE_DIGEST = hashlib.sha256(SOURCE).hexdigest()
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()
RUN_ID = 123
RUN_URL = f"https://github.com/{REPO}/actions/runs/{RUN_ID}"
DELTAS = {"charset-normalizer":{"before":"3.4.7","after":"3.5.3"}}
TARGETS = [{"label":"baseline","host_ref":HOST,"required":True},{"label":"current-main","host_ref":"e"*40,"required":False}]

def fixture():
    evidence = dict(schema_version=2,stage="release-candidate",source_repository=REPO,
        source_sha=SHA,source_tree=TREE,devops_ref=PIN,version="0.1.0",wheel=WHEEL,
        wheel_sha256=DIGEST,sdist=SDIST,sdist_sha256=SOURCE_DIGEST,run_id=RUN_ID,run_attempt=2,event="push",
        baseline_ref="v2.2.0",required_stable_refs=[],required_targets=[TARGETS[0]],
        registry_required_hosts=["2.2.0"],release_check=False,required_release_checks={"baseline":"not_configured"},required_dependency_deltas={"baseline":DELTAS})
    run = dict(id=RUN_ID,run_attempt=2,event="push",status="completed",conclusion="success",
        head_sha=SHA,head_branch="main",head_repository={"full_name":REPO},
        repository={"full_name":REPO},path=".github/workflows/ci.yml",
        referenced_workflows=[{"path":f"deer-flow/deer-flow-devops/.github/workflows/{name}@{PIN}","sha":PIN}
            for name in ("extension-reusable-version-ci.yml","extension-reusable-candidate-check.yml")])
    jobs=[{"name":"version-compatibility / version-policy","conclusion":"success",
           "steps":[{"name":"Seal reviewed release candidate evidence","conclusion":"success"}]},
          {"name":"version-compatibility / compatibility (baseline, dddddddddddddddddddddddddddddddddddddddd, true) / Candidate wheel (baseline)",
           "conclusion":"success","steps":[{"name":"Run compatibility tests against the candidate wheel","conclusion":"success"},
                                           {"name":"Write successful candidate test receipt","conclusion":"success"}]}]
    return evidence,run,jobs

class ReleaseCandidateTest(unittest.TestCase):
    def validate(self, ev, run, jobs, **overrides):
        kwargs=dict(repository=REPO,version="0.1.0",tree=TREE,devops_ref=PIN,
                    source_tree=TREE,wheel=PAYLOAD,sdist=SOURCE,required_hosts={HOST},
                    baseline_ref="v2.2.0",required_stable_refs=[])
        kwargs.update(overrides)
        return gate.validate_candidate(ev,run,jobs,**kwargs)

    def test_matching_trusted_main_tree_reuses_both_artifacts(self):
        ev,run,jobs=fixture()
        self.assertEqual(self.validate(ev,run,jobs),(WHEEL, SDIST))

    def channel_fixture(self):
        ev, run, jobs = fixture()
        run["referenced_workflows"].insert(0, {
            "path": f"{gate.DEVOPS}/.github/workflows/extension-channel-ci-v1.yml@ci-v1",
            "ref": "refs/heads/ci-v1", "sha": PIN,
        })
        for item in run["referenced_workflows"]:
            item["ref"] = "refs/heads/ci-v1"
        for job in jobs:
            job["name"] = "shared-ci / " + job["name"]
        return ev, run, jobs

    def test_channel_candidate_requires_actual_shared_revision_and_nested_job_identity(self):
        ev, run, jobs = self.channel_fixture()
        self.assertEqual(self.validate(ev, run, jobs, channel_v1=True), (WHEEL, SDIST))
        self.assertTrue(gate.trusted_candidate_workflows(run, PIN, channel_v1=True))
        for index in range(3):
            bad = copy.deepcopy(run)
            bad["referenced_workflows"][index]["sha"] = "f" * 40
            self.assertFalse(gate.trusted_candidate_workflows(bad, PIN, channel_v1=True))
            with self.assertRaises(ValueError):
                self.validate(ev, bad, jobs, channel_v1=True)
        for path, ref in (("ci-v2", "refs/heads/ci-v2"), ("main", "refs/heads/main"),
                          ("ci-v1", "refs/tags/ci-v1")):
            bad = copy.deepcopy(run)
            bad["referenced_workflows"][0].update(
                path=f"{gate.DEVOPS}/.github/workflows/extension-channel-ci-v1.yml@{path}", ref=ref)
            with self.assertRaises(ValueError):
                self.validate(ev, bad, jobs, channel_v1=True)
        bad = copy.deepcopy(run)
        bad["referenced_workflows"].append({**bad["referenced_workflows"][1], "sha": "f" * 40})
        with self.assertRaises(ValueError):
            self.validate(ev, bad, jobs, channel_v1=True)
        with self.assertRaises(ValueError):
            self.validate(ev, run, fixture()[2], channel_v1=True)
        with self.assertRaises(ValueError):
            self.validate(ev, fixture()[1], jobs, channel_v1=True)
        with self.assertRaises(ValueError):
            self.validate(ev, run, jobs, channel_v1=True, devops_ref="f" * 40)

    def test_channel_nested_workflow_path_may_be_branch_or_exact_commit(self):
        ev, run, jobs = self.channel_fixture()
        for workflow in run["referenced_workflows"][1:]:
            workflow["path"] = workflow["path"].split("@")[0] + "@ci-v1"
            workflow["ref"] = "refs/heads/ci-v1"
        self.assertEqual(self.validate(ev, run, jobs, channel_v1=True), (WHEEL, SDIST))

    def test_reject_changed_source_tree_or_wheel(self):
        ev,run,jobs=fixture()
        for overrides in ({"tree":"f"*40},{"source_tree":"f"*40},{"wheel":b"different"},{"sdist":b"different"},{"required_hosts":{"e"*40}}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.validate(ev,run,jobs,**overrides)

    def test_reject_untrusted_wrong_attempt_or_failed_required_job(self):
        ev,run,jobs=fixture()
        for key,value in [("event","pull_request"),("head_branch","feature"),("head_sha","f"*40),("head_repository",{"full_name":"fork/demo"}),("path",".github/workflows/evil.yml"),("run_attempt",3),("conclusion","failure"),("referenced_workflows",[])]:
            bad={**run,key:value}
            with self.subTest(key=key),self.assertRaises(ValueError):
                self.validate(ev,bad,jobs)
        with self.assertRaises(ValueError):
            self.validate({**ev,"registry_required_hosts":["current-main"]},run,jobs)
        badjobs=copy.deepcopy(jobs);badjobs[1]["steps"][0]["conclusion"]="failure"
        with self.assertRaises(ValueError):
            self.validate(ev,run,badjobs)

    def test_required_receipt_must_match_exact_wheel_and_host(self):
        ev,run,jobs=fixture()
        receipt=dict(schema_version=1,stage="candidate",source_repository=REPO,source_sha=SHA,
            package=REPO.split("/")[1],version="0.1.0",host_ref=HOST,required=True,status="passed",
            wheel=WHEEL,wheel_sha256=DIGEST,event="pull_request",run_url=RUN_URL,dependency_delta=DELTAS,release_check="not_configured")
        self.assertEqual(gate.verify_receipts(TARGETS,{"baseline":receipt},repository=REPO,
            version="0.1.0",source_sha=SHA,wheel_name=WHEEL,wheel_sha256=DIGEST,event="pull_request",run_url=RUN_URL),[TARGETS[0]])
        for bad in ({},{"baseline":{k:v for k,v in receipt.items() if k!="dependency_delta"}},{"baseline":{**receipt,"wheel_sha256":"f"*64}},{"baseline":{**receipt,"host_ref":"f"*40}}):
            with self.assertRaises(ValueError):
                gate.verify_receipts(TARGETS,bad,repository=REPO,version="0.1.0",source_sha=SHA,
                    wheel_name=WHEEL,wheel_sha256=DIGEST,event="pull_request",run_url=RUN_URL)

    def test_zip_must_contain_one_expected_file(self):
        for names in (["../evil"],["candidate.json","extra.json"],["candidate.json"]):
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,"w") as z:
                for name in names:z.writestr(name,b"ok")
            if names==["candidate.json"]:self.assertEqual(gate.read_zip(buf.getvalue(),"candidate.json",1024),b"ok")
            else:
                with self.assertRaises(ValueError):gate.read_zip(buf.getvalue(),"candidate.json",1024)


    def test_seal_writes_attempt_bound_evidence_without_optional_receipt(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); wheels=root/"wheels"; wheels.mkdir()
            (wheels/WHEEL).write_bytes(PAYLOAD)
            sdists=root/"sdists";sdists.mkdir();(sdists/SDIST).write_bytes(SOURCE)
            receipts=root/"receipts"; receipts.mkdir()
            folder=receipts/"candidate-compatibility-baseline-2"; folder.mkdir()
            receipt=dict(schema_version=1,stage="candidate",source_repository=REPO,source_sha=SHA,
                package=REPO.split("/")[1],version="0.1.0",host_ref=HOST,required=True,status="passed",
                wheel=WHEEL,wheel_sha256=DIGEST,event="pull_request",run_url=RUN_URL,dependency_delta=DELTAS,release_check="not_configured")
            (folder/"compatibility.json").write_text(json.dumps(receipt))
            output=root/"release-candidate.json"
            env=dict(SOURCE_REPOSITORY=REPO,SOURCE_SHA=SHA,SOURCE_TREE=TREE,CANDIDATE_VERSION="0.1.0",
                     DEVOPS_REF=PIN,BASELINE_REF="v2.2.0",REQUIRED_STABLE_REFS="",RELEASE_CHECK="false",GITHUB_RUN_ATTEMPT="2",
                     GITHUB_RUN_ID=str(RUN_ID),GITHUB_EVENT_NAME="pull_request",GITHUB_REPOSITORY=REPO,
                     MATRIX=json.dumps({"include":TARGETS}))
            with patch.dict(os.environ,env,clear=True):
                gate.seal(SimpleNamespace(wheels=wheels,sdists=sdists,receipts=receipts,output=output))
            evidence=json.loads(output.read_text())
            self.assertEqual(evidence["source_tree"],TREE)
            self.assertEqual(evidence["wheel_sha256"],DIGEST)
            self.assertEqual(evidence["sdist_sha256"],SOURCE_DIGEST)
            self.assertEqual(evidence["required_targets"],[TARGETS[0]])
            self.assertEqual(evidence["registry_required_hosts"],["2.2.0"])
            self.assertEqual(evidence["required_dependency_deltas"],{"baseline":DELTAS})
            self.assertEqual(evidence["run_attempt"],2)
            self.assertEqual(evidence["required_release_checks"], {"baseline":"not_configured"})
            args = SimpleNamespace(wheels=wheels,sdists=sdists,receipts=receipts,output=output)
            with patch.dict(os.environ,{**env,"RELEASE_CHECK":"true"},clear=True):
                with self.assertRaises(ValueError):
                    gate.seal(args)
                (folder/"compatibility.json").write_text(json.dumps({**receipt,"release_check":"passed"}))
                gate.seal(args)
            custom_evidence=json.loads(output.read_text())
            self.assertTrue(custom_evidence["release_check"])
            self.assertEqual(custom_evidence["required_release_checks"], {"baseline":"passed"})
            assets=root/"assets"; assets.mkdir()
            (assets/WHEEL).write_bytes(PAYLOAD)
            (assets/SDIST).write_bytes(SOURCE)
            self.assertEqual(gate.verify_bundle(custom_evidence, assets, {"release_check":True}), (WHEEL, SDIST))
            with self.assertRaises(ValueError):
                gate.verify_bundle({**custom_evidence,"required_release_checks":{}}, assets, {"release_check":True})
            with self.assertRaises(ValueError):
                gate.verify_bundle(custom_evidence, assets, {"release_check":False})

    def test_manual_candidate_only_from_main(self):
        ev,run,jobs=fixture()
        ev["event"]="workflow_dispatch";run["event"]="workflow_dispatch"
        run["head_sha"]=SHA;run["head_branch"]="main"
        self.assertEqual(self.validate(ev,run,jobs),(WHEEL, SDIST))
        run["head_branch"]="unreviewed-feature"
        with self.assertRaises(ValueError):self.validate(ev,run,jobs)

    def test_prepare_outputs_the_exact_tested_wheel(self):
        ev,run,jobs=fixture()
        run["created_at"]="2026-12-26T03:00:00Z"
        with TemporaryDirectory() as tmp:
            root=Path(tmp); ext=root/"extension";ext.mkdir()
            (ext/"pyproject.toml").write_text('[project]\nname="deerflow-extension-demo"\nversion="0.1.0"\n')
            out=root/"dist"
            args=SimpleNamespace(extension=ext,tools=root,devops_ref=PIN,output=out,host_ref="v2.2.0",required_stable_refs="",release_check="false")
            def github(path,**kw):
                if "workflows/ci.yml/runs?" in path:
                    return {"workflow_runs":[run] if "event=push" in path else []}
                if "/git/commits/" in path:return {"tree":{"sha":TREE}}
                raise AssertionError(path)
            def artifact(repo,rid,name,expected_file,limit):
                if name.startswith("candidate-release-evidence"):return json.dumps(ev).encode()
                if name.startswith("version-candidate-wheel"):return PAYLOAD
                if name.startswith("version-candidate-sdist"):return SOURCE
                raise AssertionError(name)
            with patch.dict(os.environ,{"GITHUB_REPOSITORY":REPO}), \
                 patch.object(gate,"git",side_effect=[TREE,PIN]), \
                 patch.object(gate,"github",side_effect=github), \
                 patch.object(gate,"artifact",side_effect=artifact), \
                 patch.object(gate,"resolve",return_value=HOST), \
                 patch.object(gate,"pages",return_value=jobs):
                gate.prepare(args)
            self.assertEqual((out/WHEEL).read_bytes(),PAYLOAD)
            self.assertEqual((out/SDIST).read_bytes(),SOURCE)

    def test_channel_prepare_rechecks_resolved_attempt_before_loading_candidate(self):
        ev, run, jobs = self.channel_fixture()
        run["created_at"] = "2026-12-30T03:00:00Z"
        with TemporaryDirectory() as tmp:
            root = Path(tmp); extension = root / "extension"; extension.mkdir()
            (extension / "pyproject.toml").write_text('[project]\nname="deerflow-extension-demo"\nversion="0.1.0"\n')
            args = SimpleNamespace(extension=extension, tools=root, devops_ref=PIN,
                output=root / "dist", host_ref="v2.2.0", required_stable_refs="", release_check="false", channel_v1=True)
            stale = copy.deepcopy(run)
            stale["referenced_workflows"][0]["sha"] = "f" * 40
            def github(path, **kw):
                if "workflows/ci.yml/runs?" in path:
                    return {"workflow_runs": [run] if "event=push" in path else []}
                if path.endswith(f"actions/runs/{RUN_ID}/attempts/2"):
                    return stale
                raise AssertionError("Unexpected API call: " + path)
            with patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}), \
                 patch.object(gate, "git", side_effect=[TREE, PIN]), \
                 patch.object(gate, "github", side_effect=github), \
                 patch.object(gate, "artifact") as artifact:
                with self.assertRaises(gate.NoCandidate):
                    gate.prepare(args)
                artifact.assert_not_called()
            self.assertFalse(args.output.exists())
            stale = run
            def github_ok(path, **kw):
                if "/git/commits/" in path:
                    return {"tree": {"sha": TREE}}
                return github(path)
            def load_artifact(repository, rid, name, expected_file, limit):
                if name.startswith("candidate-release-evidence"):
                    return json.dumps(ev).encode()
                if name.startswith("version-candidate-wheel"):
                    return PAYLOAD
                if name.startswith("version-candidate-sdist"):
                    return SOURCE
                raise AssertionError(name)
            with patch.dict(os.environ, {"GITHUB_REPOSITORY": REPO}), \
                 patch.object(gate, "git", side_effect=[TREE, PIN]), \
                 patch.object(gate, "github", side_effect=github_ok), \
                 patch.object(gate, "artifact", side_effect=load_artifact), \
                 patch.object(gate, "resolve", return_value=HOST), \
                 patch.object(gate, "pages", return_value=jobs):
                gate.prepare(args)
            self.assertEqual((args.output / WHEEL).read_bytes(), PAYLOAD)
            self.assertEqual((args.output / SDIST).read_bytes(), SOURCE)

    def test_prepare_no_candidate_is_distinct_from_api_failure(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp); ext=root/"extension";ext.mkdir()
            (ext/"pyproject.toml").write_text('[project]\nname="deerflow-extension-demo"\nversion="0.1.0"\n')
            args=SimpleNamespace(extension=ext,tools=root,devops_ref=PIN,output=root/"dist",host_ref="v2.2.0",required_stable_refs="",release_check="false")
            with patch.dict(os.environ,{"GITHUB_REPOSITORY":REPO}), patch.object(gate,"git",side_effect=[TREE,PIN]), patch.object(gate,"github",return_value={"workflow_runs":[]}):
                with self.assertRaises(gate.NoCandidate):gate.prepare(args)
            with patch.dict(os.environ,{"GITHUB_REPOSITORY":REPO}), patch.object(gate,"git",side_effect=[TREE,PIN]), patch.object(gate,"github",side_effect=RuntimeError("API unavailable")):
                with self.assertRaises(RuntimeError):gate.prepare(args)

    def test_verify_bundle_rejects_extra_assets_and_wrong_identity(self):
        ev, _, _ = fixture()
        expected = {"source_repository": REPO, "source_sha": SHA, "version": "0.1.0",
                    "event": "push", "run_id": RUN_ID, "run_attempt": 2, "devops_ref": PIN}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / WHEEL).write_bytes(PAYLOAD)
            (root / SDIST).write_bytes(SOURCE)
            self.assertEqual(gate.verify_bundle(ev, root, expected), (WHEEL, SDIST))
            with self.assertRaises(ValueError):
                gate.verify_bundle({**ev, "required_dependency_deltas": {}}, root, expected)
            with self.assertRaises(ValueError):
                gate.verify_bundle({**ev, "registry_required_hosts": ["current-main"]}, root, expected)
            with self.assertRaises(ValueError):gate.verify_bundle(ev, root, {**expected, "source_sha": "f"*40})
            (root / SDIST).write_bytes(b"different")
            with self.assertRaises(ValueError):gate.verify_bundle(ev, root, expected)
            (root / SDIST).write_bytes(SOURCE)
            (root / "unverified.txt").write_text("extra")
            with self.assertRaises(ValueError):gate.verify_bundle(ev, root, expected)

    def test_advisory_failure_does_not_prevent_trusted_candidate_reuse(self):
        ev,run,jobs=fixture()
        jobs.append({"name":"version-compatibility / compatibility (current-main, " + "e"*40 + ", false) / Candidate wheel (current-main)",
                     "conclusion":"failure","steps":[]})
        self.assertEqual(self.validate(ev,run,jobs), (WHEEL, SDIST))

    def test_opt_in_requires_gate_receipt_and_actual_successful_step(self):
        ev, run, jobs = fixture()
        ev.update(release_check=True, required_release_checks={"baseline":"passed"})
        with self.assertRaises(ValueError):
            self.validate(ev, run, jobs, release_check=True)
        jobs[1]["steps"].append({"name":"Run declared release check","conclusion":"success"})
        jobs.append({"name":"advisory current-main", "conclusion":"failure", "steps":[{"name":"Run declared release check","conclusion":"failure"}]})
        self.assertEqual(self.validate(ev, run, jobs, release_check=True), (WHEEL, SDIST))
        for bad in ({**ev,"release_check":False}, {**ev,"required_release_checks":{}},
                    {**ev,"required_release_checks":{"baseline":"not_configured"}}):
            with self.assertRaises(ValueError):
                self.validate(bad,run,jobs,release_check=True)
        jobs[1]["steps"][-1]["conclusion"]="failure"
        with self.assertRaises(ValueError):
            self.validate(ev,run,jobs,release_check=True)

    def test_declared_check_requires_matching_receipt(self):
        receipt=dict(schema_version=1,stage="candidate",source_repository=REPO,source_sha=SHA,
            package=REPO.split("/")[1],version="0.1.0",host_ref=HOST,required=True,status="passed",
            wheel=WHEEL,wheel_sha256=DIGEST,event="pull_request",run_url=RUN_URL,dependency_delta=DELTAS,release_check="not_configured")
        kw=dict(repository=REPO,version="0.1.0",source_sha=SHA,wheel_name=WHEEL,
                wheel_sha256=DIGEST,event="pull_request",run_url=RUN_URL,release_check=True)
        for status in (None,"not_configured","failed"):
            with self.assertRaises(ValueError):
                gate.verify_receipts(TARGETS,{"baseline":{**receipt,"release_check":status}},**kw)
        self.assertEqual(gate.verify_receipts(TARGETS,{"baseline":{**receipt,"release_check":"passed"}},**kw),[TARGETS[0]])

    def test_planner_to_seal_with_extra_required_stable_and_custom_gate(self):
        from scripts.plan_version_hosts import plan
        from scripts.host_policy import policy_from_values

        for same_host in (False, True):
            latest = HOST if same_host else "e"*40
            refs = {"v2.2.0":HOST, "v2.3.0":latest, "main":"f"*40}
            def fetch(path):
                if path == "/releases/latest":
                    return {"tag_name":"v2.3.0","draft":False,"prerelease":False}
                return {"sha":refs[path.removeprefix("/commits/")]}
            targets = plan("v2.2.0", required_stable_refs=["v2.3.0"], fetch=fetch)["include"]
            required = [x for x in targets if x["required"]]
            self.assertEqual(len(required), 1 if same_host else 2)
            for enabled in (False, True):
                with self.subTest(same_host=same_host, enabled=enabled), TemporaryDirectory() as tmp:
                    root=Path(tmp)
                    wheels=root/"wheels"; wheels.mkdir(); (wheels/WHEEL).write_bytes(PAYLOAD)
                    sdists=root/"sdists"; sdists.mkdir(); (sdists/SDIST).write_bytes(SOURCE)
                    receipts=root/"receipts"; receipts.mkdir()
                    for target in required:
                        folder=receipts/f"candidate-compatibility-{target['label']}-2"; folder.mkdir()
                        receipt=dict(schema_version=1, stage="candidate", source_repository=REPO,
                            source_sha=SHA, package=REPO.split("/")[1], version="0.1.0",
                            host_ref=target["host_ref"], required=True, status="passed",
                            wheel=WHEEL, wheel_sha256=DIGEST, event="push", run_url=RUN_URL,
                            dependency_delta=DELTAS, release_check="passed" if enabled else "not_configured")
                        (folder/"compatibility.json").write_text(json.dumps(receipt))
                    output=root/"release-candidate.json"
                    env=dict(SOURCE_REPOSITORY=REPO,SOURCE_SHA=SHA,SOURCE_TREE=TREE,CANDIDATE_VERSION="0.1.0",
                        DEVOPS_REF=PIN,BASELINE_REF="v2.2.0",REQUIRED_STABLE_REFS="v2.3.0",
                        RELEASE_CHECK=str(enabled).lower(),GITHUB_RUN_ATTEMPT="2",GITHUB_RUN_ID=str(RUN_ID),
                        GITHUB_EVENT_NAME="push",GITHUB_REPOSITORY=REPO,MATRIX=json.dumps({"include":targets}))
                    with patch.dict(os.environ,env,clear=True):
                        gate.seal(SimpleNamespace(wheels=wheels,sdists=sdists,receipts=receipts,output=output))
                    ev=json.loads(output.read_text())
                    self.assertEqual(ev["registry_required_hosts"], policy_from_values("v2.2.0",["v2.3.0"]).registry_claims)
                    self.assertTrue(all(gate.LABEL.fullmatch(x["label"]) for x in targets))
                    assets=root/"assets";assets.mkdir()
                    (assets/WHEEL).write_bytes(PAYLOAD);(assets/SDIST).write_bytes(SOURCE)
                    self.assertEqual(gate.verify_bundle(ev,assets,{"release_check":enabled}), (WHEEL, SDIST))
                    _,run,jobs=fixture()
                    jobs=jobs[:1]
                    for target in required:
                        steps=[{"name":"Run compatibility tests against the candidate wheel","conclusion":"success"},
                               {"name":"Write successful candidate test receipt","conclusion":"success"}]
                        if enabled:steps.append({"name":"Run declared release check","conclusion":"success"})
                        jobs.append({"name":f"version-compatibility / compatibility ({target['label']}, {target['host_ref']}, true) / Candidate wheel ({target['label']})","conclusion":"success","steps":steps})
                    self.assertEqual(self.validate(ev,run,jobs,required_hosts={x["host_ref"] for x in required},
                        required_stable_refs=["v2.3.0"],release_check=enabled), (WHEEL,SDIST))
