"""Synthetic recovery decisions only: no publication or network."""
import tempfile
import argparse
import json
import os
import subprocess
import textwrap
import hashlib
import io
import zipfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import release_recovery as recovery

REPO="deer-flow/deerflow-extension-demo"
SOURCE="a"*40
RUN=42
TAG="v0.1.0"
WHEEL="deerflow_extension_demo-0.1.0-py3-none-any.whl"
SDIST="deerflow_extension_demo-0.1.0.tar.gz"
EXPECTED={WHEEL:"1"*64,SDIST:"2"*64}

def row(name,digest):
    return {"filename":name,"digests":{"sha256":digest},"yanked":False}

def github_asset(name,digest):
    return {"name":name,"digest":"sha256:"+digest,"state":"uploaded"}

class RecoveryTests(unittest.TestCase):
    def pypi(self, rows, verify=None):
        verifier=verify or (lambda name,digest:None)
        return recovery.pypi_missing(EXPECTED, {"urls":rows} if rows is not None else None, verifier)

    def test_empty_partial_and_complete_pypi(self):
        self.assertEqual(self.pypi(None),sorted(EXPECTED))
        self.assertEqual(self.pypi([row(WHEEL,EXPECTED[WHEEL])]),[SDIST])
        self.assertEqual(self.pypi([row(k,v) for k,v in EXPECTED.items()]),[])
        def verify(name,digest):
            self.assertEqual(digest,EXPECTED[name])
            raise ValueError("mismatched provenance")
        with self.assertRaises(ValueError):self.pypi([row(WHEEL,EXPECTED[WHEEL])],verify)

    def test_pypi_conflict_unknown_duplicate_yanked_rejected(self):
        for rows in ([row(WHEEL,"3"*64)],[row("unknown.whl","1"*64)],[row(WHEEL,EXPECTED[WHEEL])]*2,[{**row(WHEEL,EXPECTED[WHEEL]),"yanked":True}]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):self.pypi(rows)

    def test_github_absent_partial_complete_and_conflicting(self):
        self.assertEqual(recovery.github_missing(EXPECTED,None,TAG),("create",sorted(EXPECTED)))
        def release(assets):return {"tag_name":TAG,"draft":False,"assets":assets}
        self.assertEqual(recovery.github_missing(EXPECTED,release([github_asset(WHEEL,EXPECTED[WHEEL])]),TAG),("upload",[SDIST]))
        self.assertEqual(recovery.github_missing(EXPECTED,release([github_asset(k,v) for k,v in EXPECTED.items()]),TAG),("none",[]))
        for bad in (release([github_asset(WHEEL,"f"*64)]),release([{"name":WHEEL,"digest":None}]),{**release([]),"draft":True},{**release([]),"tag_name":"v0.2.0"}):
            with self.subTest(bad=bad),self.assertRaises(ValueError):recovery.github_missing(EXPECTED,bad,TAG)

    def test_stage_only_missing_no_symlink_or_unexpected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);assets=root/"dist";assets.mkdir()
            (assets/WHEEL).write_bytes(b"wheel");(assets/SDIST).write_bytes(b"sdist")
            expected=recovery.asset_hashes(assets,REPO,TAG)
            recovery.stage(assets,root/"out",[SDIST],expected)
            self.assertEqual([p.name for p in (root/"out").iterdir()],[SDIST])
            (assets/WHEEL).unlink();(assets/WHEEL).symlink_to(assets/SDIST)
            with self.assertRaises(ValueError):recovery.asset_hashes(assets,REPO,TAG)

    def test_archive_hash_and_path_safety(self):
        def zipped(names):
            data=io.BytesIO()
            with zipfile.ZipFile(data,"w") as z:
                for name in names:z.writestr(name,b"asset")
            return data.getvalue()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            blob=zipped([WHEEL,SDIST])
            digest="sha256:"+hashlib.sha256(blob).hexdigest()
            recovery.extract_release_zip(blob,digest,root/"ok")
            self.assertEqual(sorted(x.name for x in (root/"ok").iterdir()),sorted(EXPECTED))
            with self.assertRaises(ValueError):recovery.extract_release_zip(blob,"sha256:"+"0"*64,root/"wrong")
            evil=zipped(["../"+WHEEL,SDIST])
            with self.assertRaises(ValueError):recovery.extract_release_zip(evil,"sha256:"+hashlib.sha256(evil).hexdigest(),root/"evil")

    def provenance_fixture(self, run=RUN, source=SOURCE, tag=TAG, filename=WHEEL, digest=EXPECTED[WHEEL], attested_attempt=1):
        import base64,datetime,json
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes,serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key=ec.generate_private_key(ec.SECP256R1())
        now=datetime.datetime.now(datetime.timezone.utc)
        uri=f"https://github.com/{REPO}/.github/workflows/release.yml@refs/tags/{TAG}"
        name=x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,"inert test")])
        cert=x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now+datetime.timedelta(days=1))
        claims={"8":"https://token.actions.githubusercontent.com","9":uri,"13":source,"14":f"refs/tags/{tag}","18":uri,"19":SOURCE,"20":"push","23":"release","21":f"https://github.com/{REPO}/actions/runs/{run}/attempts/{attested_attempt}"}
        for oid,value in claims.items():
            raw=value.encode();assert len(raw)<128
            cert=cert.add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier(recovery.CERT_OID+oid),bytes([12,len(raw)])+raw),critical=False)
        der=cert.sign(key,hashes.SHA256()).public_bytes(serialization.Encoding.DER)
        statement={"predicateType":"https://docs.pypi.org/attestations/publish/v1","subject":[{"name":filename,"digest":{"sha256":digest}}]}
        return {"version":1,"attestation_bundles":[{"publisher":{"kind":"GitHub","repository":REPO,"workflow":"release.yml","environment":"release"},"attestations":[{"envelope":{"statement":base64.b64encode(json.dumps(statement).encode()).decode()},"verification_material":{"certificate":base64.b64encode(der).decode()}}]}]}

    def test_provenance_exact_source_tag_run_and_digest(self):
        fixture = self.provenance_fixture
        recovery.verify_provenance(fixture(),WHEEL,EXPECTED[WHEEL],REPO,TAG,SOURCE,RUN,1,2)
        for bad in (fixture(run=99),fixture(source="b"*40),fixture(tag="v0.2.0"),fixture(digest="f"*64),fixture(attested_attempt=3)):
            with self.assertRaises(ValueError):
                recovery.verify_provenance(bad,WHEEL,EXPECTED[WHEEL],REPO,TAG,SOURCE,RUN,1,2)


    def test_execute_rejects_mixed_build_but_allows_selective_retry(self):
        # The original wheel is byte-identical across builds, but the rebuilt
        # sdist is different. Provenance, not just the digest, binds the pair.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "dist"
            assets.mkdir()
            (assets / WHEEL).write_bytes(b"identical wheel")
            (assets / SDIST).write_bytes(b"rebuilt sdist")
            expected = recovery.asset_hashes(assets, REPO, TAG)
            original = root / "original"
            original.mkdir()
            (original / WHEEL).write_bytes(b"identical wheel")
            (original / SDIST).write_bytes(b"original sdist")
            original_expected = recovery.asset_hashes(original, REPO, TAG)
            self.assertEqual(expected[WHEEL], original_expected[WHEEL])
            self.assertNotEqual(expected[SDIST], original_expected[SDIST])
            env = {"GITHUB_REPOSITORY": REPO, "GITHUB_REF_NAME": TAG,
                   "GITHUB_RUN_ID": str(RUN), "GITHUB_RUN_ATTEMPT": "2",
                   "GITHUB_EVENT_NAME": "push", "GITHUB_REF": f"refs/tags/{TAG}",
                   "GITHUB_OUTPUT": str(root / "output")}
            pypi = {"info": {"name": REPO.split("/")[1], "version": TAG[1:]},
                    "urls": [row(WHEEL, expected[WHEEL])]}
            github_release = None
            def api(url, **kwargs):
                if "/git/ref/tags/" in url:
                    return {"ref": f"refs/tags/{TAG}", "object": {"type": "commit", "sha": SOURCE}}
                if url.endswith("/json"):
                    return pypi
                if url.endswith("/provenance"):
                    name = WHEEL if WHEEL in url else SDIST
                    return self.provenance_fixture(filename=name, digest=original_expected[name],
                                                   attested_attempt=1 if name == WHEEL else 2)
                return github_release
            args = argparse.Namespace(source_sha=SOURCE, assets=assets, download_original=False,
                                      asset_attempt=2, phase="publish", output=root / "mixed")
            with patch.dict(os.environ, env, clear=True), patch.object(recovery, "get_json", side_effect=api):
                with self.assertRaisesRegex(ValueError, "No PyPI-verified attestation"):
                    recovery.execute(args)
                self.assertFalse(args.output.exists())
                self.assertFalse((root / "output").exists())
                args.asset_attempt = 1
                args.assets = original
                args.output = root / "selective"
                recovery.execute(args)
                self.assertEqual([p.name for p in args.output.iterdir()], [SDIST])
                self.assertEqual((args.output / SDIST).read_bytes(), b"original sdist")
                # After a selective retry publishes the missing sdist, both
                # attempts belong to the original immutable asset build.
                pypi["urls"].append(row(SDIST, original_expected[SDIST]))
                args.phase = "github"
                args.output = root / "github"
                recovery.execute(args)
                self.assertEqual(sorted(p.name for p in args.output.iterdir()), sorted(EXPECTED))
                github_release = {"tag_name": TAG, "draft": False,
                                  "assets": [github_asset(k, v) for k, v in original_expected.items()]}
                args.phase = "verify"
                args.output = root / "verify"
                recovery.execute(args)
                self.assertFalse(args.output.exists())
                self.assertTrue((root / "output").read_text().endswith("action=none\nneeds_upload=false\n"))

    def test_caller_blocks_create_on_draft_or_unknown_absence_after_tag_404(self):
        # Exercise the real caller script, not a duplicate of its guard.
        template = (Path(__file__).resolve().parents[1] / "template/extension-release-channel-v1.yml").read_text()
        block = template.split("      - name: Create or recover GitHub Release without overwriting\n", 1)[1].split("\n  verify-publication:", 1)[0]
        script = textwrap.dedent(block.split("        run: |\n", 1)[1])
        action, _ = recovery.github_missing(EXPECTED, None, TAG)  # tag lookup 404
        self.assertEqual(action, "create")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = root / "gh"
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_GH_LOG"\ncase "$1" in api) test "$FAKE_GH_FAIL" = 0 || exit 1; printf "%s\\n" "$FAKE_GH_RESPONSE";; release) exit 0;; *) exit 9;; esac\n')
            fake.chmod(0o755)
            log = root / "calls"
            env = {**os.environ, "PATH": str(root) + os.pathsep + os.environ["PATH"],
                   "GITHUB_REPOSITORY": REPO, "GITHUB_REF_NAME": TAG,
                   "ACTION": action, "UPLOAD": "true", "GH_TOKEN": "synthetic-token",
                   "FAKE_GH_LOG": str(log), "FAKE_GH_FAIL": "0"}
            def run(pages, fail=False):
                log.write_text("")
                result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], cwd=root,
                                        env={**env, "FAKE_GH_RESPONSE": json.dumps(pages), "FAKE_GH_FAIL": str(int(fail))},
                                        capture_output=True, text=True)
                return result, log.read_text().splitlines()
            for pages, fail in (([[{"tag_name": "v0.0.9", "draft": False}], [{"tag_name": TAG, "draft": True}]], False),
                                ([[{"tag_name": TAG, "draft": False}]], False), ([[]], True),
                                ({"message": "unexpected"}, False), ([[] , [{"tag_name": TAG}]], False), ([], False)):
                with self.subTest(pages=pages, fail=fail):
                    result, calls = run(pages, fail)
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertFalse(any(line.startswith("release create") for line in calls), calls)
            result, calls = run([[{"tag_name": "v0.0.9", "draft": True}], []])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(any(line.startswith("api --paginate --slurp") for line in calls), calls)
            self.assertEqual(sum(line.startswith("release create") for line in calls), 1)

    def test_terraform_full_suite_declares_provenance_dependency(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/terraform-check.yml").read_text()
        install = next(line for line in workflow.splitlines() if "pip install" in line)
        self.assertIn("cryptography==50.0.0", install)

    def test_caller_gates_pypi_upload_on_draft_visibility(self):
        template = (Path(__file__).resolve().parents[1] / 'template/extension-release-channel-v1.yml').read_text()
        self.assertIn('  publish-guard:\n', template)
        guard = template.split('  publish-guard:\n',1)[1].split('  publish:\n',1)[0]
        publisher = template.split('  publish:\n',1)[1].split('  github-plan:\n',1)[0]
        self.assertIn('contents: write', guard)
        self.assertNotIn('id-token: write', guard)
        self.assertNotIn('contents: write', publisher)
        self.assertIn("needs.publish-guard.result == 'success'", publisher)
        self.assertIn("needs.publish-guard.outputs.attempt == format('{0}', github.run_attempt)", publisher)
        code = textwrap.dedent(guard.split('        run: |\n',1)[1])
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'out'
            env = {'GITHUB_REPOSITORY': REPO, 'GITHUB_REF_NAME': TAG, 'GITHUB_RUN_ATTEMPT':'2',
                   'GITHUB_OUTPUT': str(output), 'ACTION':'upload', 'UPLOAD':'true'}
            for pages in ([[{'tag_name':TAG,'draft':True}]], [[{'tag_name':TAG,'draft':False}]],
                          [[{'tag_name':'v0.0.9','draft':False}], [{'tag_name':TAG,'draft':True}]], [],
                          [[{'tag_name':TAG}]]):
                with self.subTest(pages=pages), patch.dict(os.environ,env,clear=True), \
                        patch('subprocess.check_output',return_value=json.dumps(pages)):
                    with self.assertRaises(ValueError): exec(code,{})
                    self.assertFalse(output.exists())
            with patch.dict(os.environ,env,clear=True), patch('subprocess.check_output',return_value='[[]]'):
                exec(code,{})
                self.assertRegex(output.read_text(),r'^attempt=2\nchecked_at=[1-9][0-9]*\n$')
            output.unlink()
            # The same gate applies after PyPI completion: a published release
            # can be recovered, but a draft must still halt the workflow.
            with patch.dict(os.environ,{**env,'ACTION':'none','UPLOAD':'false'},clear=True), \
                    patch('subprocess.check_output',return_value=json.dumps([[{'tag_name':TAG,'draft':False}]])):
                exec(code,{})
                self.assertRegex(output.read_text(),r'^attempt=2\nchecked_at=[1-9][0-9]*\n$')

    def test_planner_requires_live_source_at_final_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); assets=root/'dist'; assets.mkdir()
            (assets/WHEEL).write_bytes(b'wheel'); (assets/SDIST).write_bytes(b'sdist')
            hashes=recovery.asset_hashes(assets,REPO,TAG)
            pypi={'info':{'name':REPO.split('/')[1],'version':TAG[1:]},'urls':[row(k,v) for k,v in hashes.items()]}
            release={'tag_name':TAG,'draft':False,'assets':[github_asset(k,v) for k,v in hashes.items()]}
            env={'GITHUB_REPOSITORY':REPO,'GITHUB_REF_NAME':TAG,'GITHUB_RUN_ID':str(RUN),'GITHUB_RUN_ATTEMPT':'2',
                 'GITHUB_EVENT_NAME':'push','GITHUB_REF':f'refs/tags/{TAG}','GITHUB_OUTPUT':str(root/'out')}
            calls=[]
            def api(url, **kwargs):
                calls.append(url)
                if '/git/ref/tags/' in url: return {'ref':f'refs/tags/{TAG}','object':{'type':'commit','sha':'b'*40}}
                if url.endswith('/json'): return pypi
                if url.endswith('/provenance'):
                    name=WHEEL if WHEEL in url else SDIST
                    return self.provenance_fixture(filename=name,digest=hashes[name])
                return release
            args=argparse.Namespace(source_sha=SOURCE,assets=assets,download_original=False,asset_attempt=1,phase='verify',output=root/'staged')
            with patch.dict(os.environ,env,clear=True),patch.object(recovery,'get_json',side_effect=api):
                with self.assertRaisesRegex(ValueError,'tag moved'): recovery.execute(args)
            self.assertFalse((root/'out').exists())
            self.assertTrue('/git/ref/tags/' in calls[-1])

    def test_terminal_failure_prints_job_details_before_missing_attempt(self):
        template=(Path(__file__).resolve().parents[1]/'template/extension-release-channel-v1.yml').read_text()
        status=template.split('  release-status:\n',1)[1]
        code=textwrap.dedent(status.split('        run: |\n',1)[1])
        env={**os.environ,'CHANNEL':'success','ASSETS':'success','PLAN':'success','PUBLISH':'failure',
             'GUARD':'success','GITHUB_PLAN':'skipped','GITHUB_RELEASE':'skipped','VERIFY':'skipped',
             'VERIFIED_ATTEMPT':'','GITHUB_RUN_ATTEMPT':'2'}
        result=subprocess.run(['bash','-e','-c',code],env=env,capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0);self.assertIn('publish=failure',result.stdout)
        green={**env,'PUBLISH':'success','GITHUB_PLAN':'success','GITHUB_RELEASE':'success','VERIFY':'success'}
        for value in ('','1'):
            result=subprocess.run(['bash','-e','-c',code],env={**green,'VERIFIED_ATTEMPT':value},capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0);self.assertIn('attempt',result.stdout.lower())
        self.assertEqual(subprocess.run(['bash','-e','-c',code],env={**green,'VERIFIED_ATTEMPT':'2'}).returncode,0)

    def test_github_repair_never_uploads_to_new_draft_or_missing_release(self):
        template=(Path(__file__).resolve().parents[1]/'template/extension-release-channel-v1.yml').read_text()
        block=template.split('      - name: Create or recover GitHub Release without overwriting\n',1)[1].split('\n  verify-publication:',1)[0]
        code=textwrap.dedent(block.split('        run: |\n',1)[1])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); fake=root/'gh'; log=root/'calls'
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_GH_LOG"\ncase "$1" in api) printf "%s\\n" "$FAKE_GH_RESPONSE";; release) exit 0;; *) exit 9;; esac\n')
            fake.chmod(0o755)
            env={**os.environ,'PATH':str(root)+os.pathsep+os.environ['PATH'],'GITHUB_REPOSITORY':REPO,'GITHUB_REF_NAME':TAG,
                 'FAKE_GH_LOG':str(log),'GH_TOKEN':'synthetic','ACTION':'upload','UPLOAD':'true'}
            for pages in ([[{'tag_name':TAG,'draft':True}]], [[]], [[{'tag_name':TAG,'draft':False},{'tag_name':TAG,'draft':True}]]):
                log.write_text('')
                proc=subprocess.run(['bash','-e','-o','pipefail','-c',code],cwd=root,env={**env,'FAKE_GH_RESPONSE':json.dumps(pages)},capture_output=True,text=True)
                self.assertNotEqual(proc.returncode,0);self.assertNotIn('release upload',log.read_text())
            proc=subprocess.run(['bash','-e','-o','pipefail','-c',code],cwd=root,env={**env,'FAKE_GH_RESPONSE':json.dumps([[{'tag_name':TAG,'draft':False}]])},capture_output=True,text=True)
            self.assertEqual(proc.returncode,0,proc.stderr);self.assertIn('release upload',log.read_text())

    def test_actual_write_jobs_recheck_lightweight_annotated_and_moved_tag(self):
        template=(Path(__file__).resolve().parents[1]/'template/extension-release-channel-v1.yml').read_text()
        for target in ('PyPI upload','GitHub Release write'):
            block=template.split('      - name: Recheck live tag before '+target+'\n',1)[1].split('\n      - name:',1)[0]
            code=textwrap.dedent(block.split('        run: |\n',1)[1])
            env={'GITHUB_REPOSITORY':REPO,'GITHUB_REF_NAME':TAG,'SOURCE_SHA':SOURCE,'UPLOAD':'false'}
            tagsha='c'*40
            for obj, next_obj, should_pass in (({'type':'commit','sha':SOURCE},None,True),
              ({'type':'commit','sha':'b'*40},None,False),({'type':'tag','sha':tagsha},{'type':'commit','sha':SOURCE},True),
              ({'type':'tag','sha':tagsha},{'type':'tag','sha':tagsha},False)):
                def api(argv, **_):
                    endpoint=argv[-1]
                    return json.dumps({'ref':f'refs/tags/{TAG}','object':obj} if '/ref/tags/' in endpoint else {'object':next_obj})
                with self.subTest(target=target,obj=obj,next_obj=next_obj),patch.dict(os.environ,env,clear=True),patch('subprocess.check_output',side_effect=api):
                    if should_pass: exec(code,{})
                    else:
                        with self.assertRaises(ValueError): exec(code,{})

    def test_pypi_guard_freshness_blocks_delayed_environment_approval(self):
        template=(Path(__file__).resolve().parents[1]/'template/extension-release-channel-v1.yml').read_text()
        block=template.split('      - name: Recheck live tag before PyPI upload\n',1)[1].split('\n      - name:',1)[0]
        code=textwrap.dedent(block.split('        run: |\n',1)[1])
        env={'GITHUB_REPOSITORY':REPO,'GITHUB_REF_NAME':TAG,'SOURCE_SHA':SOURCE,'UPLOAD':'true'}
        valid=json.dumps({'ref':f'refs/tags/{TAG}','object':{'sha':SOURCE,'type':'commit'}})
        for when in ('', 'not-a-number', '1','10001'):
            with self.subTest(when=when),patch.dict(os.environ,{**env,'GUARD_CHECKED_AT':when},clear=True),patch('time.time',return_value=10000),patch('subprocess.check_output',return_value=valid):
                with self.assertRaises(ValueError): exec(code,{})
        with patch.dict(os.environ,{**env,'GUARD_CHECKED_AT':'9999'},clear=True),patch('time.time',return_value=10000),patch('subprocess.check_output',return_value=valid): exec(code,{})
