"""Run inside Blender with -P and -- path/to/shot.json. Paths in the shot are relative to that file."""
import bpy,sys,os,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
job=Path(sys.argv[sys.argv.index('--')+1]).resolve()
cfg=json.loads(job.read_text(encoding='utf-8-sig'))
def path(v):return str((job.parent/v).resolve())
lib={'__name__':'facekit_api'}
exec((ROOT/'FaceKit.py').read_text(encoding='utf-8-sig'),lib)
dst=Path(path(cfg['save']))
if dst.suffix.lower()!='.blend' or dst.exists():raise ValueError('save 必须是新 .blend 文件')
s=bpy.context.scene
ob=s.objects[cfg['mesh']] if 'mesh' in cfg else lib['mesh'](bpy.context)
ks=lib['channels'](ob)
if not ks:raise ValueError('没有匹配的表情键')
lib['duplicate_action'](ob)
rate=lib['fps'](s)
offset=int(cfg.get('start',1))
end=offset
if 'vmd' in cfg:
    part=cfg.get('area','UPPER')
    if part not in ['UPPER','LIPS','ALL']:raise ValueError(part)
    report=lib['import_vmd'](ob,path(cfg['vmd']),rate,offset,cfg.get('vmdGain',1.),part)
    print('VMD',report);end=max(end,report['end'])
for f,name,gain in cfg.get('poses',[]):
    lib['pose'](ob,name,gain,f);end=max(end,f)
for f,d in cfg.get('tweaks',[]):
    for n,x in d.items():lib['put'](ks[n],x,f)
    end=max(end,f)
for f in cfg.get('blinks',[]):
    s.frame_set(f)
    lib['blink'](ob,f,max(4,round(rate*.19)));end=max(end,f+max(4,round(rate*.19)))
if 'csv' in cfg:
    end=max(end,lib['track'](ob,rate,lib['read_csv'](path(cfg['csv'])),offset,cfg.get('lipGain',1)))
if 'audio' in cfg:
    sq=s.sequence_editor_create()
    if any(q.type!='SOUND' for q in sq.strips):raise ValueError('请在无视频剪辑轨的副本上配音，保留原有剪辑')
    strip=sq.strips.new_sound('FaceKit',path(cfg['audio']),1+max([0]+[q.channel for q in sq.strips]),offset)
    end=max(end,strip.frame_final_end-1)
    s.render.use_sequencer=False;s.sync_mode='AUDIO_SYNC'
s.frame_end=int(cfg.get('end',max(end,s.frame_end)))
s.frame_set(offset)
if not bpy.data.texts.get('FaceKit.py'):bpy.data.texts.new('FaceKit.py').write((ROOT/'FaceKit.py').read_text(encoding='utf-8-sig'))
bpy.ops.file.pack_all()
dst.parent.mkdir(exist_ok=True,parents=True)
bpy.ops.wm.save_as_mainfile(filepath=str(dst),compress=True)
print('FaceKit',ob.name,len(ks),dst)
