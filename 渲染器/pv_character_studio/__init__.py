"""PV Character Studio for Blender 5.3."""
from math import pi
import bpy
from bpy.types import PropertyGroup, Operator, Panel, UIList
from bpy.props import (PointerProperty, CollectionProperty, StringProperty,
                       EnumProperty, IntProperty, FloatProperty, BoolProperty)
from . import pipeline, roles, optics

__version__='1.2.0'

def _unit(name,default):
    return FloatProperty(name=name,min=0.,max=1.,default=default,subtype='FACTOR',options=set())

def _live(key,name,default):
    def update(self,context):
        pipeline.sync_detail(self,key)
    return FloatProperty(name=name,min=0.,max=1.,default=default,subtype='FACTOR',options=set(),update=update)

def _sync_lighting(cfg,context):
    pipeline.sync_lighting(cfg)

def _light(name,default,description):
    return FloatProperty(name=name,description=description,min=0.,max=1.,default=default,
                         subtype='FACTOR',options=set(),update=_sync_lighting)

def _has_lighting(cfg):
    return cfg.active and any(r.edited and r.edited.get('pvcs_12') for r in cfg.rows)

def _lamp_update(key):
    def update(cfg, context):
        from .studio import sync_lamps
        sync_lamps(cfg,key)
    return update

def _lamp_power(key,name):
    return FloatProperty(name=name,default=1.,min=0.,max=5.,soft_max=2.,
                         description='相对当前灯光方案的功率倍率，零为关闭',
                         options=set(),update=_lamp_update(key))

_SWITCH=[('AUTO','自动','根据现有场景决定是否新增'),('ON','开启','创建独立影棚组件'),('OFF','关闭','保留原场景')]
_SHOTS=[('AUTO','自动','优先保留原机位，无相机时建立半身镜头'),('KEEP','沿用原运镜','从原相机复制运镜并启用双眼跟焦'),
        ('FULL','全身','55 mm'),('HALF','半身','70 mm'),('PORTRAIT','特写','85 mm')]

class PVCS_Target(PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)

class PVCS_Slot(PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)
    index: IntProperty()
    orig: PointerProperty(type=bpy.types.Material)
    edited: PointerProperty(type=bpy.types.Material)
    link: StringProperty()
    inferred: StringProperty()
    role: EnumProperty(name='材质分区',items=roles.CHOICES,default='AUTO',options=set())
    message: StringProperty()

class PVCS_Settings(PropertyGroup):
    rows: CollectionProperty(type=PVCS_Slot)
    targets: CollectionProperty(type=PVCS_Target)
    index: IntProperty()
    owner: StringProperty()
    active: BoolProperty()
    comparing: BoolProperty()
    base_only: BoolProperty()
    source_cam: PointerProperty(type=bpy.types.Object)
    post_added: BoolProperty()
    rig: PointerProperty(name='指定骨架',type=bpy.types.Object,poll=lambda me,obj:obj.type=='ARMATURE')
    head: StringProperty(name='头骨')
    left_eye: StringProperty(name='左眼')
    right_eye: StringProperty(name='右眼')
    status: StringProperty()
    detected: StringProperty()
    warning: StringProperty()
    palette: EnumProperty(name='风格',items=[('NEUTRAL','中性柔光','低反差与冷色轮廓'),
        ('WINE','酒红写真','暖金和酒红'),('EMBER','赤金电影','红金高光和青灰补光')],options=set())
    strength: _unit('材质强度',.66)
    detail: _unit('表面细节',.42)
    portrait: _unit('基础局部光',.46)
    face_detail: _live('face_detail','面部明暗',.66)
    eye_detail: _live('eye_detail','虹膜与下睑',.74)
    hair_detail: _live('hair_detail','发束反射',.76)
    bangs: _live('bangs','刘海柔影',.5)
    hair_axis: EnumProperty(name='发丝方向',items=[('AUTO','自动','优先原切线，再按发片的主方向估计'),
                  ('U','沿 UV 的 U 轴','沿纹理横向'),('V','沿 UV 的 V 轴','沿纹理纵向')],options=set())
    show_detail: BoolProperty(default=True)
    show_lighting: BoolProperty(default=True)
    light_mix: _light('场景布光占比',1.,'调节角色受场景灯光影响的程度，降至零可查看原材质明暗')
    light_floor: _light('暗部保留',.08,'保留背光处的底色细节，过高会减弱明暗反差')
    light_steps: _light('分色强度',.68,'调节明暗交界处的分色效果')
    light_color: _light('灯光染色',.65,'调节场景灯的颜色对角色底色的影响')
    face_clean: _light('脸部柔化',.5,'平滑鼻翼和嘴角受光，高于一半时同时减轻侧光阴影')
    light_gloss: _light('材质反光',.5,'调整头发、缎面、金属、漆皮和宝石的实灯高光')
    hair_rim: _light('发丝轮廓',.5,'调节发束在掠射角的彩色边光')
    lit_strength: _light('已有光照叠加',.5,'控制原本已有场景受光的材质额外明暗，降为零可保留原受光')
    show_light_fine: BoolProperty(default=False)
    lamp_look: EnumProperty(name='棚灯方案',items=[
        ('ORIGINAL','原始棚灯','沿用所选风格的配色和灯位'),
        ('DAWN','晨光 · 冷暖轮廓','暖色主光与青蓝轮廓'),
        ('MOON','月夜 · 冷色逆光','降低正面照度，加亮冷色发梢'),
        ('SUNSET','日落 · 琥珀侧光','低角度暖色调与蓝紫补光')],
        options=set(),update=_lamp_update('LOOK'))
    light_angle: FloatProperty(name='灯组水平角',subtype='ANGLE',min=-pi,max=pi,
        default=0.,options=set(),update=_lamp_update('angle'),
        description='主光、补光和轮廓光绕角色旋转，眼神灯保留原位')
    key_scale: _lamp_power('key_scale','主灯倍率')
    fill_scale: _lamp_power('fill_scale','补光倍率')
    rim_scale: _lamp_power('rim_scale','轮廓光倍率')
    eye_scale: _lamp_power('eye_scale','眼神灯倍率')
    light_bypass: BoolProperty(name='暂时关闭布光',default=False,options=set(),update=_sync_lighting,
                               description='只暂停角色对场景灯光的响应，保留布光参数和精修开关')
    contact: _unit('接触暗部',.22)
    follow: BoolProperty(name='跟随双眼位移',default=True,options=set(),
               description='半身或特写相机随双眼平移，保持选定拍摄角度')
    auto_face: BoolProperty(name='正对当前脸部',default=True,options=set(),
                   description='按当前眼位估算正面，再叠加水平角。只在更新时定位')
    shot: EnumProperty(name='镜头',items=_SHOTS,options=set())
    angle: FloatProperty(name='水平角',default=0.,subtype='ANGLE',min=-pi,max=pi,options=set(),
                         description='0° 从 −Y 方向拍摄，90° 从 +X 方向拍摄')
    fstop: FloatProperty(name='光圈 f/',min=.7,max=64.,soft_max=16.,default=7.4,options=set())
    breath: _unit('镜头呼吸',0.)
    studio: EnumProperty(name='补充灯光',items=_SWITCH,options=set())
    background: EnumProperty(name='渐变背景',items=_SWITCH,options=set())
    outline: _unit('彩色细线',0.)
    dust: _unit('漂浮微尘',0.)
    post: _unit('镜头后期',.52)
    bloom: _unit('高光柔晕',.09)
    vignette: _unit('暗角',.09)
    fringe: _unit('边缘色散',0.)
    grain: _unit('颗粒',0.)
    ev: FloatProperty(name='起始 EV', default=0.,min=-3.,max=3.,options=set())
    end_ev: FloatProperty(name='结束 EV', default=0.,min=-3.,max=3.,options=set())
    ev_start: IntProperty(name='起始帧',default=1,options=set())
    ev_end: IntProperty(name='结束帧',default=48,options=set())
    show_bones: BoolProperty()
    show_output: BoolProperty()
    show_mats: BoolProperty()
    show_optics: BoolProperty()

class PVCS_UL_slots(UIList):
    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index=0,flt_flag=0):
        split=layout.split(factor=.55,align=True)
        split.label(text=item.orig.name if item.orig else item.name,
                    icon='CHECKMARK' if item.edited else 'MATERIAL')
        if item.role=='AUTO':
            split.prop(item,'role',text=roles.NAMES.get(item.inferred,''),emboss=False)
        else:
            split.prop(item,'role',text='',emboss=False)

class PVCS_OT_action(Operator):
    bl_idname='pvcs.action'
    bl_label='角色工作室'
    bl_options={'UNDO'}
    task: EnumProperty(items=[('SCAN','识别所选角色',''),('APPLY','应用或更新',''),('RESTORE','恢复',''),('COMPARE','对比材质',''),('TOGGLE','精修对比',''),('LIGHT','布光对比','')])

    @classmethod
    def poll(cls,context):
        return context.scene is not None and context.mode=='OBJECT'

    @classmethod
    def description(cls,context,properties):
        return {'SCAN':'选择一个角色的网格或骨架，识别材质和眼位',
                'APPLY':'从原材质重建效果和相机，生成层的手工改动会被替换',
                'TOGGLE':'只切换面部、眼睛、头发和刘海柔影，保留其余材质、跟焦、机位和后期',
                'LIGHT':'切换角色的场景布光响应，保留布光参数及脸、眼、发精修状态',
                'COMPARE':'在同一机位、光照、描边、景深和后期下切换原材质与增强材质',
                'RESTORE':'移除工作室生成的组件，恢复原材质及机位'}.get(properties.task,'')

    def execute(self,context):
        scene=context.scene
        try:
            if self.task=='SCAN':
                pipeline.scan(scene,context.selected_objects)
            elif self.task=='APPLY':
                pipeline.apply(scene)
            elif self.task=='TOGGLE':
                self.report({'INFO'},pipeline.compare_details(scene))
                return {'FINISHED'}
            elif self.task=='LIGHT':
                cfg=scene.pvcs
                if cfg.comparing:
                    raise ValueError('请先切回增强材质')
                if not _has_lighting(cfg):
                    raise ValueError('请先应用或更新效果，创建场景布光层')
                cfg.light_bypass=not cfg.light_bypass
                self.report({'INFO'},'已暂时关闭场景布光' if cfg.light_bypass else '已恢复场景布光')
                return {'FINISHED'}
            elif self.task=='COMPARE':
                self.report({'INFO'},pipeline.compare_materials(scene))
                return {'FINISHED'}
            elif self.task=='RESTORE':
                pipeline.restore(scene)
            self.report({'INFO'},scene.pvcs.status)
            return {'FINISHED'}
        except Exception as exc:
            import traceback
            traceback.print_exc()
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}

def _section(layout,cfg,flag,label):
    box=layout.box()
    opened=getattr(cfg,flag)
    box.prop(cfg,flag,text=label,icon='TRIA_DOWN' if opened else 'TRIA_RIGHT',emboss=False)
    if opened: return box.column(align=True)

class PVCS_OT_reset_lamps(Operator):
    bl_idname='pvcs.reset_lamps'
    bl_label='重置棚灯'
    bl_description='重置工作室的灯位、配色和倍率，不修改角色材质或原场景的灯'
    bl_options={'UNDO'}

    def execute(self,context):
        cfg=context.scene.pvcs
        cfg.lamp_look='ORIGINAL'
        cfg.light_angle=0.
        for field in ('key_scale','fill_scale','rim_scale','eye_scale'):
            setattr(cfg,field,1.)
        return {'FINISHED'}

class PVCS_OT_quality(Operator):
    bl_idname='pvcs.quality'
    bl_label='设置输出'
    bl_options={'UNDO'}
    mode: EnumProperty(items=[(v,v,'') for v in ('PREVIEW','FINAL','PNG','SDR','HDR')])

    @classmethod
    def description(cls,context,properties):
        return '保持画幅比例和时间线，仅设置画质' if properties.mode in ('PREVIEW','FINAL') else '更改输出格式和相对路径，不启动渲染'

    def execute(self,context):
        from . import quality
        fn=quality.resolution if self.mode in ('PREVIEW','FINAL') else quality.delivery
        try:
            self.report({'INFO'},fn(context.scene,self.mode))
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}

class PVCS_PT_studio(Panel):
    bl_label='PV 角色工作室 1.2'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='PV 角色'

    def draw(self,context):
        layout=self.layout
        scene=context.scene
        c=scene.pvcs
        if context.mode!='OBJECT':
            layout.label(text='先切换到物体模式',icon='INFO')
        if not c.active:
            layout.operator('pvcs.action',text='识别所选角色',icon='VIEWZOOM').task='SCAN'
        if c.targets and c.targets[0].obj:
            layout.label(text=c.targets[0].obj.name,icon='OUTLINER_OB_ARMATURE')
        if c.status: layout.label(text=c.status)
        if c.detected: layout.label(text=c.detected,icon='TRACKING')
        if c.warning:
            import textwrap
            for line in textwrap.wrap(c.warning,18): layout.label(text=line,icon='INFO')
        row=layout.row(align=True)
        row.scale_y=1.35
        has_light=_has_lighting(c)
        apply_label='更新效果' if c.active else '应用效果'
        if c.active and not has_light:
            apply_label='更新效果 · 1.2'
        row.operator('pvcs.action',text=apply_label,icon='CHECKMARK').task='APPLY'
        if c.active: row.operator('pvcs.action',text='恢复原样',icon='LOOP_BACK').task='RESTORE'
        if c.active and any(x.edited for x in c.rows):
            layout.operator('pvcs.action',text='切回增强材质' if c.comparing else '对比原材质',
                            icon='ARROW_LEFTRIGHT',depress=c.comparing).task='COMPARE'
        col=layout.column(align=True)
        col.prop(c,'palette')
        col.prop(c,'strength',slider=True)
        col.prop(c,'detail',slider=True)
        panel=_section(layout,c,'show_lighting','角色与场景布光')
        if panel:
            if has_light:
                row=panel.row(align=True)
                row.enabled=not c.comparing
                row.operator('pvcs.action',text='恢复场景布光' if c.light_bypass else '暂时关闭场景布光',
                             icon='HIDE_ON' if c.light_bypass else 'HIDE_OFF',depress=c.light_bypass).task='LIGHT'
                if c.comparing:
                    panel.label(text='切回增强材质后可查看布光',icon='INFO')
                elif c.light_bypass:
                    panel.label(text='恢复布光时使用下列参数',icon='INFO')
            elif c.active:
                panel.label(text='点「更新效果」为适用材质添加布光',icon='INFO')
            for prop in ('light_mix','light_floor','light_steps','light_color'):
                panel.prop(c,prop,slider=True)
            panel.prop(c,'show_light_fine',text='局部受光',emboss=False,
                       icon='TRIA_DOWN' if c.show_light_fine else 'TRIA_RIGHT')
            if c.show_light_fine:
                modes={r.edited.get('pvcs_toonlight','') for r in c.rows if r.edited}
                if not has_light or any(k.startswith('FACE_') for k in modes):
                    panel.prop(c,'face_clean',slider=True)
                if not has_light or 'HAIR_RAW' in modes:
                    panel.prop(c,'hair_rim',slider=True)
                if not has_light or any(k in modes for k in ('HAIR_RAW','SATIN_RAW','METAL_RAW','GEM_RAW','LEATHER_RAW')):
                    panel.prop(c,'light_gloss',slider=True)
                if not has_light or any(k.endswith('_LIT') for k in modes):
                    panel.prop(c,'lit_strength',slider=True)
            from .studio import managed_lights
            if managed_lights(scene,c.owner) or not c.active:
                panel.separator()
                panel.prop(c,'lamp_look')
                panel.prop(c,'light_angle',slider=True)
                for prop in ('key_scale','fill_scale','rim_scale','eye_scale'):
                    panel.prop(c,prop,slider=True)
                panel.operator('pvcs.reset_lamps',icon='LOOP_BACK')
            elif c.active:
                panel.label(text='场景灯由原工程控制',icon='LIGHT')
        panel=_section(layout,c,'show_detail','脸部、眼睛与头发')
        if panel:
            if c.active and any(r.edited and r.edited.get('pvcs_11') for r in c.rows):
                row=panel.row(align=True)
                row.enabled=not c.comparing
                row.operator('pvcs.action',text='重新开启精修' if c.base_only else '暂时关闭精修',
                             icon='HIDE_ON' if c.base_only else 'HIDE_OFF',depress=c.base_only).task='TOGGLE'
            if c.active and not c.comparing:
                panel.label(text='已创建的精修层可直接调节')
            for prop in ('face_detail','eye_detail','hair_detail','bangs'):
                panel.prop(c,prop,slider=True)
            panel.prop(c,'hair_axis')
            panel.prop(c,'portrait',slider=True)
        col=layout.column(align=True)
        col.prop(c,'contact',slider=True)
        col.separator()
        col.prop(c,'shot')
        col.prop(c,'fstop')
        if c.active:
            diag=optics.eye_blur(scene)
            if diag:
                blur,goal=diag
                col.label(text=f'当前眼位弥散圈约 {blur:.2f} px')
                if blur>1. and goal<=64:
                    col.label(text=f'建议收至 f/{goal:.1f} 后更新',icon='INFO')
                elif blur>1.:
                    col.label(text='双眼景深差大，建议减小侧拍角度',icon='INFO')
        if c.shot!='KEEP' and (c.shot!='AUTO' or not (c.source_cam if c.active else scene.camera)):
            col.prop(c,'auto_face')
            col.prop(c,'angle')
            if c.shot!='FULL': col.prop(c,'follow')
            col.prop(c,'breath',slider=True)
        if c.rows:
            box=_section(layout,c,'show_mats','材质分区与手动调整')
            if box:
                box.template_list('PVCS_UL_slots','',c,'rows',c,'index',rows=6)
                if 0<=c.index<len(c.rows):
                    r=c.rows[c.index]
                    box.label(text=f'{r.index+1}  {r.name}')
                    box.label(text='自动识别为 '+roles.NAMES.get(r.inferred,'未知'))
                    box.prop(r,'role',text='使用')
                    if r.message: box.label(text=r.message)
        box=_section(layout,c,'show_optics','灯光、描边与镜头后期')
        if box:
            for prop in ('studio','background'): box.prop(c,prop)
            for prop in ('outline','dust','post'): box.prop(c,prop,slider=True)
            if c.post:
                for prop in ('bloom','vignette','fringe','grain'): box.prop(c,prop,slider=True)
                box.separator()
                box.label(text='曝光平滑过渡')
                row=box.row(align=True)
                row.prop(c,'ev')
                row.prop(c,'end_ev')
                if c.ev or c.end_ev:
                    row=box.row(align=True)
                    row.prop(c,'ev_start')
                    row.prop(c,'ev_end')
        box=_section(layout,c,'show_output','画质和输出格式')
        if box:
            r=scene.render
            box.label(text=f'{r.resolution_x} × {r.resolution_y}  ·  {r.resolution_percentage}%')
            for items in ((('PREVIEW','轻量预览'),('FINAL','长边 4K')),(('PNG','PNG 16'),('SDR','SDR'),('HDR','HDR PQ'))):
                row=box.row(align=True)
                for key,label in items:
                    row.operator('pvcs.quality',text=label).mode=key
            box.prop(r,'filepath',text='')
            box.label(text='输出设置独立生效，不随恢复改变')
        box=_section(layout,c,'show_bones','手动指定骨架与眼位')
        if box:
            box.prop(c,'rig')
            for key in ('head','left_eye','right_eye'):
                if c.rig: box.prop_search(c,key,c.rig.data,'bones')
                else: box.prop(c,key)
            box.label(text='留空时自动识别')
        if c.active and c.base_only: layout.label(text='脸、眼、发精修暂时关闭',icon='INFO')
        if has_light and c.light_bypass: layout.label(text='角色场景布光暂时关闭',icon='INFO')
        if c.active: layout.label(text='其余参数更改后点「更新效果」')

_CLASSES=(PVCS_Target,PVCS_Slot,PVCS_Settings,PVCS_UL_slots,PVCS_OT_action,PVCS_OT_reset_lamps,PVCS_OT_quality,PVCS_PT_studio)

def register():
    for cls in _CLASSES: bpy.utils.register_class(cls)
    bpy.types.Scene.pvcs=PointerProperty(type=PVCS_Settings)

def unregister():
    del bpy.types.Scene.pvcs
    for cls in reversed(_CLASSES): bpy.utils.unregister_class(cls)
