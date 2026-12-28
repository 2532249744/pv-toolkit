"""Role hints for illustrated human materials. No per-file slot conventions."""
import re
from unicodedata import normalize

NAMES = {
    'FACE':'面部', 'SKIN':'皮肤', 'IRIS':'虹膜', 'SCLERA':'眼白',
    'HAIR':'发束', 'CLOTH':'织物', 'SATIN':'缎面', 'SHEER':'薄纱',
    'LEATHER':'漆皮', 'METAL':'金属', 'GEM':'宝石', 'SKIP':'保留原样',
    'OTHER':'待识别', 'LIGHT_ONLY':'仅跟随光照',
}
CHOICES = [('AUTO','自动','按材质名称识别')]+[(k,v,v) for k,v in NAMES.items() if k!='OTHER']
_RULES = [
    ('SKIP', r'outline|eye[ _-]?(?:brow|lash|line|lid|hi|light|shadow|tear)|brow|lash|eyelid|lipstick|highlight|blush|cheek|tongue|teeth|tooth|mouth|decal|shadow|mask|overlay|tattoo|(?:^|[^a-z])(?:emo|hi|kou)(?:[^a-z]|$)|表情|高光|线稿|眉|睫|腮红|泪|眼线|阴影|口腔|舌|嘴|牙齿|歯|纹身|花纹|贴花|透明遮罩|[+]'),
    ('SCLERA', r'sclera|eye[ _-]?white|white[ _-]?eye|眼白|白目|白眼'),
    ('IRIS', r'iris|pupil|瞳|虹膜|眼球|眼睛|眼珠|黒目|(?:^|[^a-z])eyes?(?:ball)?(?:[^a-z]|$)'),
    ('GEM',r'gem|jewel|crystal|ruby|diamond|pearl|宝石|水晶|珍珠|钻石|翡翠|玉石|宝珠'),
    ('METAL', r'metal|brass|chain|armor|earring|gold|silver|steel|金属|金屬|黄金|黄金色|金饰|银饰|鎧|铁|耳环|耳坠|锁链|链条|铠甲'),
    ('SATIN',r'silk|satin|ribbon|缎|緞|丝绸|发带|髪飾|蝴蝶结'),
    ('SHEER',r'sheer|chiffon|veil|lace|薄纱|纱裙|网纱|蕾丝|透纱|薄紗'),
    ('LEATHER',r'leather|latex|boots?|gloves?|shoes?|皮革|漆皮|皮衣|皮鞋|皮靴|手套|长靴'),
    ('HAIR',r'(?<!c)hair|bangs?|fringe|ponytail|髪|頭髮|头发|发丝|发束|发梢|刘海|前发|后发|前髮|後髮|鬓发'),
    ('FACE',r'(?:^|[^a-z])(?:face|head)(?:[^a-z]|$)|facebase|顔|脸|面部|脸部|臉|面肌'),
    ('SKIN',r'skin|肌肤|肌膚|皮肤|皮膚|素肌|(?:^|[_ .])肌(?:$|[_ .0-9])'),
    ('CLOTH',r'cloth|fabric|dress|shirt|skirt|sock|stocking|uniform|jacket|outfit|pants|sleeve|cotton|cape|suit|衣|袖|裙|裤|袜|围巾|披风|上半身|下半身|布料|布地|着物|靴下'),
]
def classify(name):
    s=normalize('NFKC',name or '').casefold()
    return next((role for role,pattern in _RULES if re.search(pattern,s)), 'OTHER')
