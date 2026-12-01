"""Archive compact upstream dependency source/configuration with reproducible gzip and tar headers."""
from shared import *
import tarfile,gzip,io,platform,torch,sklearn,duckdb,pandas
def main():
    old=read(F/'protocol.json');manifest=read(Z/'manifest.json')
    paths={F/'software'/f:h for f,h in old['software'].items()}
    paths.update({F/'frozen'/f:h for f,h in old['hashes'].items() if f.endswith('.json')})
    for f,h in manifest['files'].items():
        if f.startswith('research/dsp/examples/zip_extension/') and f.endswith('.py'):paths[ROOT/f]=h
    for f in [Z/'charter.json',Z/'registration.json',Z/'completion.json',P/'config.json',P/'splits.json',F/'protocol.json']:paths[f]=sha(f)
    stream=io.BytesIO()
    with gzip.GzipFile(fileobj=stream,mode='wb',mtime=0) as zipped:
        with tarfile.open(fileobj=zipped,mode='w') as archive:
            for p,h in sorted(paths.items()):
                assert sha(p)==h
                info=tarfile.TarInfo(str(p.relative_to(ROOT)));info.size=p.stat().st_size
                with p.open('rb') as f:archive.addfile(info,f)
    out=DOC/'upstream-sources.tar.gz';out.write_bytes(stream.getvalue())
    write(E/'dependency-bundle.json',dict(archive=out.name,sha256=sha(out),files={str(p.relative_to(ROOT)):h for p,h in sorted(paths.items())},runtime=dict(python=platform.python_version(),torch=torch.__version__,cuda=torch.version.cuda,gpu=torch.cuda.get_device_name(0),sklearn=sklearn.__version__,duckdb=duckdb.__version__,pandas=pandas.__version__,numpy=np.__version__)))
if __name__=='__main__':main()

