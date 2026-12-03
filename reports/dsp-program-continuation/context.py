"""Verify upstream ZIP and recover reference sources without importing executable code."""
import importlib.metadata
import json
from pathlib import Path
import subprocess
import tarfile
import zipfile
from common import OUT,HERE,ROOT,RT,HASH_REF,sha,dump,attempt

ZIP=Path("/mnt/c/Users/melli/Downloads/centrypto-research-v3.zip")
PROV=ROOT/"reports/dsp-continuation-2026-12-02"
REPORTS=["dsp-five-minute-2026-12-01","dsp-continuation-2026-12-02","dsp-conclusions-2026-12-02",
         "dsp-measurement-2026-12-02","dsp-offline-2026-12-02"]
ZIP_DOCS=["RESEARCH_PATH","LIMITATIONS_AND_FALSIFICATION","IMPLEMENTATION_MAP","DATA_CONTRACT",
          "DATA_PREPARATION","EVIDENCE_REVIEW"]

def git(*args):
    return subprocess.check_output(["git",*args],cwd=ROOT)

def run():
    recovered=OUT/"reference"
    recovered.mkdir(exist_ok=True)
    pack=PROV/"upstream-sources.tar.gz"
    bundle=json.loads((PROV/"evidence/dependency-bundle.json").read_text())
    if sha(pack)!=bundle["sha256"]:
        raise ValueError("archive digest")
    import hashlib
    with tarfile.open(pack) as t:
        checked={}
        for m in t:
            if not m.isfile():
                continue
            dst=Path(m.name)
            if dst.is_absolute() or ".." in dst.parts or m.name not in bundle["files"]:
                raise ValueError(m.name)
            data=t.extractfile(m).read()
            if hashlib.sha256(data).hexdigest()!=bundle["files"][m.name]:
                raise ValueError(m.name)
            name=recovered/"source"/dst
            name.parent.mkdir(parents=True,exist_ok=True)
            name.write_bytes(data)
            checked[m.name]=bundle["files"][m.name]
        assert checked==bundle["files"]
    zip_status=None
    if ZIP.exists():
        zip_status=sha(ZIP)
        if zip_status!="b91bebc38dcacc7dd2df59f28e1151920fe3f26f400da4101156523c83f4b50c":
            raise ValueError("ZIP digest mismatch")
        with zipfile.ZipFile(ZIP) as z:
            for name in ZIP_DOCS:
                (recovered/(name+".md")).write_bytes(z.read("centrypto-research-v3/docs/"+name+".md"))
    reports={}
    for name in REPORTS:
        files=git("ls-tree","-r","--name-only",HASH_REF,"--","reports/"+name).decode().splitlines()
        reports[name]=dict(count=len(files),changed=[p for p in files if not (ROOT/p).is_file()
            or hashlib.sha256(git("show",HASH_REF+":"+p)).hexdigest()!=sha(ROOT/p)])
    env={n:importlib.metadata.version(n) for n in
         ["numpy","pandas","scipy","scikit-learn","joblib","pyarrow","duckdb","torch"]}
    search=RT/"full-history/research-ledger.jsonl"
    dump(HERE/"CONTEXT.json",dict(evidence_reference=HASH_REF,head=git("rev-parse","HEAD").decode().strip(),
        branch=git("branch","--show-current").decode().strip(),dependencies=env,source_archive_sha256=sha(pack),
        verified_archive_members=len(checked),zip_sha256=zip_status,reference_reports=reports,search_ledger_sha256=sha(search),
        preexisting_ledger_events=sum(1 for _ in search.open()),new_research_alpha=0))

if __name__=="__main__":
    with attempt("CONTEXT"):
        run()
