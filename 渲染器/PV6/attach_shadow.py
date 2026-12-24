"""Attach a dynamic hair shadow to a copy of a Blender project. Blender 5.3.

python attach_shadow.py model.blend result.blend --mesh Body --key Sun --face 0 --hair 1,2
Use --hair-object for a separate hair mesh. Indices start at zero.
"""
import argparse
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

def indices(arg):
    ids=tuple(dict.fromkeys(int(k) for k in arg.split(',')))
    if not ids or min(ids)<0:raise argparse.ArgumentTypeError('Slot indices start at zero')
    return ids

def parse(argv):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--mesh',required=True)
    p.add_argument('--key',required=True)
    p.add_argument('--face',type=indices,required=True)
    p.add_argument('--hair',type=indices,required=True)
    p.add_argument('--hair-object')
    p.add_argument('--strength',type=float,default=.6)
    p.add_argument('--unit',type=float,default=1.,help='Local mesh units per metre')
    a=p.parse_args(argv)
    a.source=a.source.resolve(strict=True)
    a.out=a.out.resolve()
    if a.source.suffix.lower()!='.blend' or a.out.suffix.lower()!='.blend':
        p.error('Expected .blend input and output')
    if a.out.exists():p.error('Output already exists. Choose a new .blend name.')
    if not (0<a.unit<1.e6 and 0<=a.strength<=1):p.error('Invalid unit or strength')
    return a

def install(a):
    import bpy as b
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from model6 import occlusion
    from shading import prop,connect,drive
    if Path(b.data.filepath).resolve()!=a.source:raise ValueError('Input file mismatch')
    s=b.context.scene
    o=s.objects[a.mesh]
    hair=s.objects[a.hair_object] if a.hair_object else o
    sun=s.objects[a.key]
    if o.type!='MESH' or hair.type!='MESH' or not o.is_editable:
        raise ValueError('Use an editable face mesh and a mesh for hair')
    if sun.type!='LIGHT' or sun.data.type!='SUN':
        raise ValueError('A Sun light is required for directional shadows')
    if 'PV6 • 发片投影' in o.modifiers or 'PV6.Penumbra' in o.data.attributes or 'PV6 发片遮光' in o:
        raise ValueError('PV6 shadow or attribute already present')
    if o==hair and set(a.hair)&set(a.face):raise ValueError('Hair and face slots overlap')
    for ob,ids in ((o,a.face),(hair,a.hair)):
        used={p.material_index for p in ob.data.polygons}
        if not set(ids)<=used:raise ValueError(f'{ob.name} used slots: {sorted(used)}')
    # Only modify the requested object's material slots. Copied materials retain
    # their original shader groups and bindings. Other material users stay intact.
    def surface_inputs(mat):
        if not mat or not mat.node_tree:raise ValueError('Missing node material')
        t=mat.node_tree
        stack=[n for n in t.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output]
        seen=set()
        pins=[]
        while stack:
            n=stack.pop()
            if n in seen or n.mute:continue
            seen.add(n)
            if n.type in ('BSDF_PRINCIPLED','EMISSION','BSDF_DIFFUSE','BSDF_TOON'):
                pins.append(n.inputs['Base Color' if n.type=='BSDF_PRINCIPLED' else 'Color'])
                continue
            sockets=[n.inputs['Surface']] if n.type=='OUTPUT_MATERIAL' else [i for i in n.inputs if i.type=='SHADER']
            for pin in sockets:
                stack.extend(l.from_node for l in pin.links if l.is_valid and not l.is_muted)
        if not pins:raise ValueError(f'{mat.name}: no supported top-level surface shader')
        return pins
    for slot in a.face:surface_inputs(o.material_slots[slot].material)
    prop(o,'PV6 发片遮光',a.strength,'沿太阳灯方向计算的发片柔影与近距离遮蔽')
    occlusion(o,sun,casters=a.hair,receivers=a.face,unit=a.unit,hair_object=None if hair==o else hair)
    for idx in a.face:
        slot=o.material_slots[idx]
        mat=slot.material.copy()
        slot.link='OBJECT';slot.material=mat
        t=mat.node_tree
        for pin in surface_inputs(mat):
            x,y=pin.node.location
            prev=pin.links[0].from_socket if pin.is_linked else tuple(pin.default_value)
            attr=t.nodes.new('ShaderNodeAttribute')
            attr.attribute_name='PV6.Penumbra'
            attr.location=(x-720,y-350)
            power=t.nodes.new('ShaderNodeMath')
            power.operation='MULTIPLY'
            power.location=(x-472,y-340)
            connect(t,power.inputs[0],attr.outputs['Fac'])
            power.inputs[1].default_value=a.strength
            drive(power.inputs[1],o,'PV6 发片遮光')
            mix=t.nodes.new('ShaderNodeMixRGB')
            mix.blend_type='MULTIPLY';mix.label='PV6 • 发片色影'
            mix.location=(x-235,y-245)
            connect(t,mix.inputs[0],power.outputs[0])
            connect(t,mix.inputs[1],prev)
            mix.inputs[2].default_value=(.76,.445,.555,1.)
            connect(t,pin,mix.outputs[0])
    o.update_tag()
    b.context.view_layer.update()
    me=o.evaluated_get(b.context.evaluated_depsgraph_get()).data
    mask=me.attributes.get('PV6.Penumbra')
    if not mask or mask.data_type!='FLOAT':raise RuntimeError('Shadow attribute absent from evaluated geometry')
    peak=max((v.value for v in mask.data),default=0.)
    if not math.isfinite(peak):raise RuntimeError('Invalid shadow values')
    if peak==0:print('PV6 warning | No occlusion at this frame. Check light, scale and selected slots.')
    a.out.parent.mkdir(exist_ok=True,parents=True)
    if a.out.exists():raise FileExistsError(a.out)
    b.ops.wm.save_as_mainfile(filepath=str(a.out),copy=True,relative_remap=True,compress=True)
    print('PV6 |',o.name,'shadow peak',round(peak,4),'saved',a.out)

if __name__=='__main__':
    if 'bpy' in sys.modules and '--' in sys.argv:install(parse(sys.argv[sys.argv.index('--')+1:]))
    else:
        args=parse(sys.argv[1:])
        default=Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Blender Foundation/Blender 5.3/blender.exe'
        exe=os.environ.get('BLENDER_BIN') or (str(default) if default.exists() else shutil.which('blender'))
        if not exe:raise FileNotFoundError('Set BLENDER_BIN to blender.exe')
        subprocess.run([exe,'-b','-t','9','--factory-startup','--disable-autoexec','--python-exit-code','1',
                        str(args.source),'-P',str(Path(__file__).resolve()),'--',*sys.argv[1:]],check=True)
