"""Synthetic recovery decisions only: no publication or network."""
import tempfile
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

    def test_provenance_exact_source_tag_run_and_digest(self):
        import base64,datetime,json
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes,serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key=ec.generate_private_key(ec.SECP256R1())
        now=datetime.datetime.now(datetime.timezone.utc)
        uri=f"https://github.com/{REPO}/.github/workflows/release.yml@refs/tags/{TAG}"
        def fixture(run=RUN,source=SOURCE,tag=TAG,digest=EXPECTED[WHEEL]):
            name=x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,"inert test")])
            cert=x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now+datetime.timedelta(days=1))
            claims={"8":"https://token.actions.githubusercontent.com","9":uri,"13":source,"14":f"refs/tags/{tag}","18":uri,"19":SOURCE,"20":"push","23":"release","21":f"https://github.com/{REPO}/actions/runs/{run}/attempts/1"}
            for oid,value in claims.items():
                raw=value.encode();assert len(raw)<128
                cert=cert.add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier(recovery.CERT_OID+oid),bytes([12,len(raw)])+raw),critical=False)
            der=cert.sign(key,hashes.SHA256()).public_bytes(serialization.Encoding.DER)
            statement={"predicateType":"https://docs.pypi.org/attestations/publish/v1","subject":[{"name":WHEEL,"digest":{"sha256":digest}}]}
            return {"version":1,"attestation_bundles":[{"publisher":{"kind":"GitHub","repository":REPO,"workflow":"release.yml","environment":"release"},"attestations":[{"envelope":{"statement":base64.b64encode(json.dumps(statement).encode()).decode()},"verification_material":{"certificate":base64.b64encode(der).decode()}}]}]}
        recovery.verify_provenance(fixture(),WHEEL,EXPECTED[WHEEL],REPO,TAG,SOURCE,RUN,2)
        for bad in (fixture(run=99),fixture(source="b"*40),fixture(tag="v0.2.0"),fixture(digest="f"*64)):
            with self.assertRaises(ValueError):
                recovery.verify_provenance(bad,WHEEL,EXPECTED[WHEEL],REPO,TAG,SOURCE,RUN,2)
