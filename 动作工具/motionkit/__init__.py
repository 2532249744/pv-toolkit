bl_info={"name":"MotionKit · 动作精修","author":"MotionKit","version":(0,5,0),"blender":(5,3,0),"location":"3D 视图 > N > MotionKit","category":"Animation"}
import bpy,json
from pathlib import Path
from . import core,performance,hair,natural
from .core import inspect,edit,measure
from bpy.props import StringProperty,FloatProperty,IntProperty,EnumProperty,PointerProperty

class MKASettings(bpy.types.PropertyGroup):
    file:StringProperty(name="FlowHMR NPZ",subtype='FILE_PATH')
    out:StringProperty(name="报告目录",subtype='DIR_PATH',default="//MotionReports")
    start:IntProperty(name="起帧",default=1)
    end:IntProperty(name="止帧",default=24)
    index:IntProperty(name="源起点",default=0,min=0)
    weight:FloatProperty(name="动捕混合",min=0,max=1,default=.22)
    yaw:FloatProperty(name="源朝向 °",default=0.)
    fade:IntProperty(name="渐入渐出帧",min=0,default=4)
    wind:FloatProperty(name="发束风力",min=0,max=25,default=2)
    region:EnumProperty(name="裙片",items=[(k,n,'') for k,n in zip(core.REGIONS,['前','左前','左侧','左后','后','右后','右侧','右前'])])
    bend:FloatProperty(name="各节局部 X 角度 °",min=-30,max=30,default=1)
    panels:StringProperty(name="衣料槽号",default="")
    body:StringProperty(name="身体槽号",default="")
    recipe:StringProperty(name="配方文本",default="Motion.json")

class MKAOp(bpy.types.Operator):
    bl_idname='mka.run'
    bl_label='动作操作'
    bl_options={'REGISTER','UNDO'}
    task:StringProperty()
    def execute(self,context):
        p=context.scene.mka_settings
        try:
            def indices(s):return [int(i) for i in s.split(',') if i.strip()]
            fs=[p.start,p.end];config=dict(frames=fs,fade=p.fade)
            out=Path(bpy.path.abspath(p.out));w=p.weight
            if self.task=='undo':msg=performance.previous().name
            elif self.task=='model':
                r=inspect();core.dump(out/'model.json',r);msg=str(r['bones'])+' 根骨骼'
            elif self.task=='natural':msg=str(natural.scan(fs,out)['affected_frames'])
            elif self.task=='measure':msg=str(len(measure(fs,out/'contacts.json',indices(p.panels),indices(p.body))))+' 帧'
            elif self.task=='hair':msg=hair.bake(dict(config,wind=p.wind,strength=.48,radius_mm=5,limit_deg=15),out/'hair.json').name
            elif self.task=='flow':msg=performance.transfer(bpy.path.abspath(p.file),dict(config,start_index=p.index,yaw=p.yaw,smooth_ms=65,weights=dict(arms=w,head=w,chest=w,palm=w,fingers=w))).name
            elif self.task=='skirt':msg=edit(dict(frames=fs,layers=[dict(region=p.region,segments=[1,3],fade=p.fade,xyz_deg=[p.bend,0,0])])).name
            else:msg=edit(json.loads(bpy.data.texts[p.recipe].as_string())).name
            self.report({'INFO'},msg);return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'},str(e));return {'CANCELLED'}

class MKA_PT_panel(bpy.types.Panel):
    bl_label='MotionKit · 动作精修'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='MotionKit'
    def draw(self,context):
        l=self.layout;p=context.scene.mka_settings
        def op(k,t):l.operator('mka.run',text=t).task=k
        def fields(*names):
            for n in names:l.prop(p,n)
        fields('start','end','fade','out')
        op('model','导出模型报告');op('natural','诊断抖动、滑步和关节');fields('panels','body');op('measure','测两组材质相交')
        fields('file','index','yaw','weight');op('flow','混合上身与手指 · 保留腿')
        fields('wind');op('hair','烘焙后发')
        fields('region','bend');op('skirt','局部裙摆修正')
        fields('recipe');op('edit','应用 JSON 修正层');op('undo','退回上层动作')
classes=(MKASettings,MKAOp,MKA_PT_panel)
def register():
    for c in classes:bpy.utils.register_class(c)
    bpy.types.Scene.mka_settings=PointerProperty(type=MKASettings)
def unregister():
    del bpy.types.Scene.mka_settings
    for c in reversed(classes):bpy.utils.unregister_class(c)
