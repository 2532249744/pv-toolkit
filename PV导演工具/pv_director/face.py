"""Independent, non-destructive animation controls for local facial corrections."""
import unicodedata

CHANNELS={}
for prefix,title,group,desc in (
    ('brow_lift','眉毛高度','眉毛','抬高 / 压低'),
    ('brow_tilt','眉头倾斜','眉毛','抬内眉 / 蹙眉'),
    ('upper_lid','上睑高度','眼睑','上抬 / 下垂'),
    ('lower_lid','下睑高度','眼睑','收紧 / 放松'),
    ('corner','嘴角','嘴部','上扬 / 下撇')):
    for side,cn,other in (('L','左','R'),('R','右','L')):
        CHANNELS[prefix+'_'+side]=dict(label=cn+title,group=group,min=-1.,max=1.,
            mirror=prefix+'_'+other,description=desc)
CHANNELS['mouth_width']=dict(label='嘴宽',group='嘴部',min=-1.,max=1.,mirror='mouth_width',description='拉宽 / 收窄')
CHANNELS['mouth_open']=dict(label='张口',group='嘴部',min=0.,max=1.,mirror='mouth_open',description='微张嘴')
# Base performance and existing expressions stay intact under these offsets.
_DEFAULTS=[
 ('单边挑眉',{'brow_lift_L':.66,'brow_lift_R':-.08,'brow_tilt_L':.16,'upper_lid_L':.19}),
 ('左侧浅笑',{'corner_L':.64,'corner_R':.18,'mouth_width':.10,'lower_lid_L':.27,'lower_lid_R':.10}),
 ('藏住笑意',{'corner_L':.32,'corner_R':.40,'mouth_width':-.23,'lower_lid_L':.21,'lower_lid_R':.26}),
 ('欲言又止',{'mouth_open':.45,'mouth_width':-.13,'corner_L':-.19,'corner_R':-.08,'brow_tilt_R':.30}),
 ('疑惑',{'brow_lift_L':.35,'brow_tilt_L':.44,'brow_tilt_R':-.24,'upper_lid_R':-.21,'mouth_open':.16}),
 ('疲惫',{'upper_lid_L':-.63,'upper_lid_R':-.58,'lower_lid_L':-.16,'lower_lid_R':-.12,'brow_lift_L':-.18,'brow_lift_R':-.12}),
 ('克制的怒意',{'brow_tilt_L':-.75,'brow_tilt_R':-.66,'lower_lid_L':.40,'lower_lid_R':.44,'mouth_width':-.25,'corner_L':-.3,'corner_R':-.28}),
 ('忽然一愣',{'brow_lift_L':.5,'brow_lift_R':.53,'upper_lid_L':.36,'upper_lid_R':.4,'mouth_open':.52}),
]
EASING=('smooth','linear','hold','ease_in','ease_out')

def poses(channels,opts):
    result=[]
    bank=opts.get('poses',[dict(name=k,values=v) for k,v in _DEFAULTS])
    for p in bank:
        values={k:v for k,v in p['values'].items() if k in channels}
        if values:result.append(dict(name=unicodedata.normalize('NFC',p['name'].strip()),values=values))
    return result
