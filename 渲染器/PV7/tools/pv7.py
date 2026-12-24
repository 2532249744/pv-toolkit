"""Apply selected PV7 operations to a NEW project in Blender 5.3 background mode."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

def process(args):
    import bpy
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import sculpt, guard, fabric, secondary7
    s=bpy.context.scene
    obj=s.objects[args.mesh]
    if obj.type!='MESH' or obj.mode!='OBJECT':
        raise ValueError('Expected mesh in Object Mode')
    bpy.context.view_layer.objects.active=obj
    if args.panels:
        guard.apply(s,obj,obj,args.panels,args.body)
    if args.sculpt:
        sculpt.install(s,obj,obj,args.sculpt)
    if args.wind is not None:
        if not (0 <= args.wind <= 3 and s.frame_end>s.frame_start):
            raise ValueError('Supply wind in 0..3 and an animation range')
        fabric.bake(s,obj,args.wind)
    if args.chains:
        chains=json.loads(args.chains.read_text(encoding='utf-8-sig'))
        secondary7.apply(s,chains)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    if args.output.exists():raise FileExistsError(args.output)
    result=bpy.ops.wm.save_as_mainfile(filepath=str(args.output),copy=True,compress=True,relative_remap=True)
    if 'FINISHED' not in result:raise RuntimeError('Save failed')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--mesh',required=True)
    p.add_argument('--sculpt',type=int,nargs='+',help='Sculpt material indices, first slot gets extra subdivision')
    p.add_argument('--panels',type=int,nargs='+',help='Garment material indices')
    p.add_argument('--body',type=int,nargs='+',help='Contact surface material indices')
    p.add_argument('--wind',type=float,help='Bake cloth, strength 0..3')
    p.add_argument('--chains',type=Path,help='Head-relative secondary motion JSON')
    inside='bpy' in sys.modules and '--' in sys.argv
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:] if inside else None)
    a.source=a.source.resolve(strict=True)
    a.output=a.output.resolve()
    if a.source.suffix.lower()!='.blend' or a.output.suffix.lower()!='.blend' or a.output.exists():
        p.error('Use a .blend source and a new .blend destination')
    if bool(a.panels)!=bool(a.body):p.error('Use --panels and --body together')
    if not (a.sculpt or a.panels or a.wind is not None or a.chains):
        p.error('Select at least one operation')
    if inside:
        return process(a)
    standard=Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Blender Foundation'/'Blender 5.3'/'blender.exe'
    exe=os.environ.get('BLENDER_BIN') or (str(standard) if standard.is_file() else shutil.which('blender'))
    if not exe:p.error('Set BLENDER_BIN to the Blender executable')
    subprocess.run([exe,'-b','--factory-startup','--disable-autoexec','--python-exit-code','1',str(a.source),
                    '-P',str(Path(__file__).resolve()),'--',*sys.argv[1:]],check=True)

if __name__=='__main__':main()
