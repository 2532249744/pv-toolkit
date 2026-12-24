"""python run.py myshot.json [--source path.blend] [--patch delta.json] [--out root]"""
import sys,os,subprocess,json,argparse,shutil
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parent
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def merge(a,d):
    for k,v in d.items():
        if v is None:a.pop(k,None)
        elif isinstance(v,dict) and isinstance(a.get(k),dict):merge(a[k],v)
        else:a[k]=v
    return a
def render(job,source=None,out=None,patch=None,exe=None,wait=True):
    job=merge({},job) if isinstance(job,dict) else read(job)
    if patch:merge(job,patch if isinstance(patch,dict) else read(patch))
    p=source or job.get('source')
    if not p:raise ValueError('Supply --source with your own .blend file')
    src=Path(p).resolve()
    if not src.is_file() or src.suffix.lower()!='.blend':raise FileNotFoundError(str(src))
    job['source']=str(src)
    folder=(Path(out or ROOT/'runs')/datetime.now().strftime('%Y%m%d_%H%M%S_%f')).resolve()
    folder.mkdir(parents=True,exist_ok=False)
    file=folder/'job.json';file.write_text(json.dumps(job,ensure_ascii=False,indent=2),encoding='utf8')
    exe=exe or os.environ.get('BLENDER_BIN') or shutil.which('blender') or r'C:\Program Files\Blender Foundation\Blender 5.3\blender.exe'
    cmd=[exe,'-b','-t','6','--factory-startup','--disable-autoexec','--python-exit-code','1',str(src),'-P',str(ROOT/'PVStudio.py'),'--',str(file),str(folder)]
    print('Output:',folder,flush=True)
    with (folder/'blender.log').open('wb') as f:
        proc=subprocess.Popen(cmd,stdout=f,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if wait and proc.wait():raise RuntimeError((folder/'blender.log').read_text(encoding='utf8',errors='replace')[-1600:])
    return folder
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('job');parser.add_argument('--source');parser.add_argument('--out');parser.add_argument('--patch')
    render(**vars(parser.parse_args()))
