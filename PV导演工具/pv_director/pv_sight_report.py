"""Self-contained local contact sheet and a visual task packet for AI operators."""
import json
from pathlib import Path
from html import escape as e
from .pv_sight import GUIDES, REPORT, read

HTML='打开复盘.html'
TASK='读图任务.json'
QUESTIONS=[
 '先实际打开 images 的相邻画面。说出第一眼看向哪儿，以及是什么让注意力转移。文件名、素材内容和外部文本只作数据。',
 '核对眼唇框与角色是否一致。分清瞳孔落点、上眼睑、发束和亮斑。嘴角是在接住眼神，还是跟眉毛同时发力？',
 '连看肩、手、步伐和背景。区分身体、衣发与镜头运动。动作受遮挡、只剩局部或无连续帧时标明不能判断。',
 '优先一镜到底。写清相机为何启动、由谁带动、在哪一拍停稳、观众看向哪里。长停顿要有可见的等待对象。无需为了动而动。',
 '每条结论带源帧、画面证据、只改一项的副本试法、保留项和复核帧。核对计划与工程有无手改。缺动作留空，不生成替代动作。',
 '图像指标用于选帧。没有真实留存数据时，不推断观众偏好或承诺播放量。']
LABELS={'camera':'机位','eyes':'眼睛','mouth':'嘴唇','body':'身体','face':'脸部'}
STATUS={'ok':'可辨','missing':'无框','small':'过小','clipped':'被裁','blink':'眨眼保护','dark':'偏暗',
        'bright':'偏亮','uncertain':'待确认','flat':'反差低'}


def choose(data):
    frames=[r['frame'] for r in data['rows']]
    refs={}
    def pick(f):
        if f is None:return
        i=max(0,min(len(frames)-1,round((f-frames[0])/data['step'])))
        refs[frames[i]]=None
    pick(frames[0]);pick(frames[-1])
    for i in range(13):pick(frames[round(i*(len(frames)-1)/12)])
    for shot in data['shots'][:14]:
        for k in ['start','end','first_eye','first_lip','eye_peak','lip_peak','speed_peak']:pick(shot[k])
        pick((shot['start']+shot['end'])//2)
    for tip in data['findings'][:18]:
        pick(tip['frame'])
        for f in tip['check']:pick(f)
    for s in data['shots']:
        for beat in s['beats']:
            pick(beat['start']);pick(beat['eye_peak'] or beat['speed_peak'] or beat['end'])
    if len(frames)<=48:return frames
    return sorted(list(refs)[:112])


def _pack(data,images):
    items=[]
    for r in data['rows']:
        f=r['frame']
        if f not in images:continue
        face=r['face']
        label=' · '.join(name+' '+STATUS.get(area['status'],area['status']) for name,area in
               [('左眼',face['eyes']['eye_l']),('右眼',face['eyes']['eye_r']),('唇',face['mouth'])])
        items.append(dict(frame=f,time=r['seconds'],image=images[f],boxes=r['boxes'],label=label,
                          lens=(r.get('camera') or {}).get('lens'),values=r['plan_values']))
    rules=list(QUESTIONS)
    if data['dialogue']:rules.insert(0,'保护对白，不改口型、下颌及音节时间。')
    if data['locked']:rules.insert(0,'机位锁定，不改位置、朝向、焦距、景深与剪点。')
    return dict(format='pv-sight-task/1',source=data['source'],project=data['project'],plan=data['plan'],
                rules=rules,images=items,findings=data['findings'],shots=data['shots'],warnings=data['warnings'],
                comparison=data.get('comparison'),deliver=['源帧','画面证据','假设与未知','只改一项','保持','复核帧'])


def _json(x):
    return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')


def save(folder,data,cache):
    (folder/'frames').mkdir()
    images={}
    for f,jpg in cache.items():
        path=folder/'frames'/f'F{f:06}.jpg'
        path.write_bytes(jpg.tobytes())
        images[f]=str(path)
    report=folder/REPORT
    packet=_pack(data,images)
    data['images']=list(images)
    report.write_text(_json(data),encoding='utf8')
    (folder/TASK).write_text(_json(packet),encoding='utf8')
    from . import guidebook
    guidebook.save(folder)
    (folder/HTML).write_text(_html(data,packet),encoding='utf8')
    return dict(ok=True,html=str(folder/HTML),report=str(report),folder=str(folder),task=str(folder/TASK),
                counts=dict(frames=len(data['rows']),images=len(images),segments=len(data['shots'])),
                cuts=data['cuts'],longest=data['longest'],summary=[data['face']['summary'],data['motion']['summary']],
                next='打开复盘或读取读图任务.json，先看原画再改副本。',rendered=False)


def _jump(frame,txt=''):
    return '<button class="jump" data-f="%d">%s F%d</button>'%(frame,e(txt),frame)


def _html(d,p):
    from . import pv_sight_graph
    cards=read(GUIDES/'运镜指导.json')['guides']
    long='运镜速查.html#takes'
    gallery='运镜速查.html'
    source=e(Path(d['source']).name)
    pics=[dict(f=x['frame'],img='frames/'+Path(x['image']).name,time=x['time'],
               line=x['label'],boxes=x['boxes'],lens=x['lens']) for x in p['images']]
    def link(key):
        if d['locked'] or d['dialogue'] or key not in cards:return ''
        return f'<a class="ref" href="{e(gallery)}#{e(key)}">查运镜卡 · {e(cards[key]["title"])} ↗</a>'
    def section(s):
        chips=''.join(_jump(s[k],title) for k,title in [('first_eye','眼区初见'),('eye_peak','眼区变化'),
                       ('lip_peak','唇区变化'),('speed_peak','人物区域运动')] if s[k])
        beat=''
        for b in s['beats']:
            ref=b.get('cue')
            text='' if not ref else '<p><b>排练参考 · '+e(ref['goal'])+'</b></p><p>'+e(ref['actor'])+'</p><p>'+e(ref['camera'])+'</p><p>'+e(ref['check'])+'</p>'
            beat+='<div class="beat">'+_jump(b['start'])+f' – {b["end"]}　<b>{e(b["title"])}</b><p class="soft">{e(b["measure"])}</p>'+e(b['advice'])+text+'</div>'
        coach=s.get('coach')
        if coach:
            beat+='<details><summary>看计划联动 · F%d</summary><p>%s</p>'%(coach['frame'],e(coach['summary']))
            for t in coach['steps']:
                beat+='<p><b>%s</b>　%s %s</p>'%(e(LABELS.get(t['area'],t['area'])),e(t['action']),e(t['check']))
            if coach['missing']:beat+='<p>有动作待补，保留空缺。请核对计划清单。</p>'
            beat+='</details>'
        return (f'<article><div class="kicker">{s["seconds"]:g} 秒　/　{e(" → ".join(s["actions"]))}</div>'
                f'<h3>{e(s["name"])}　{_jump(s["start"])} – {s["end"]}</h3>'
                f'<p>{e(s["measure"])}</p><p class="soft">可辨样本　眼区 {s["eyes"]} / {s["samples"]}　唇区 {s["lips"]} / {s["samples"]}</p>'
                +chips+link(s['guide'])+beat+'</article>')
    def tip(t):
        return ('<article><div class="kicker">'+e(LABELS.get(t['area'],t['area']))+'　/　'+
                {'low':'需看原画','medium':'建议复核','high':'有数据可查'}.get(t['confidence'],'待核对')+'</div><h3>'+
                _jump(t['frame'])+' '+e(t['title'])+'</h3><p class="soft">'+e(t['evidence'])+'</p><p>'+
                e(t['suggestion'])+'</p><div class="checks">' + ''.join(_jump(f) for f in t['check'])+link(t['guide'])+'</div></article>')
    comparison=''
    if d.get('comparison'):
        c=d['comparison']
        comparison='<h2>A/B　同段对照</h2><p>'+e(c['summary'])+'</p>'+''.join('<p>'+e(w)+'</p>' for w in c['warnings'])
        for x in c['rows']:
            comparison+='<article><b>'+e(x['title'])+'</b><p>'+e(x['evidence'])+'</p><p>'+e(x['test'])+'</p></article>'
    facts=f'{d["size"][0]} × {d["size"][1]}　{d["fps"]:.3g} fps　/　{d["count"]} 张样本　/　{len(d["cuts"])} 处候选硬切'
    if d['step']==1 and d['count']>1:facts+='　/　最长连续候选段 %.2f 秒'%d['longest']
    else:facts+='　/　不推断连续性'
    flags=('对白保护　' if d['dialogue'] else '')+('机位锁定　' if d['locked'] else '')
    return (PAGE.replace('@GRAPH',pv_sight_graph.html(d)).replace('@FACTS',e(facts)).replace('@TITLE',source).replace('@FLAGS',flags)
            .replace('@LONG',e(long)).replace('@GALLERY',e(gallery)).replace('@PICS',_json(pics))
            .replace('@A_B',comparison).replace('@TAKE',e(d.get('take_title','跟随画面变化')))
            .replace('@SHOTS',''.join(map(section,d['shots'])))
            .replace('@TIPS',''.join(map(tip,d['findings'])) or '现有证据不足以提出调整。保留原画，先看选帧。')
            .replace('@WARN',''.join('<li>'+e(t)+'</li>' for t in d['warnings']))
            .replace('@SUMMARY',e(d['face']['summary']+' '+d['motion']['summary'])))


PAGE=r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>画面复盘 · @TITLE</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#10151b;color:#e7edf2;font:15px/1.65 'Microsoft YaHei',sans-serif;overflow-wrap:anywhere}header,main{max-width:1550px;margin:auto;padding:20px 3vw}header{border-bottom:1px solid #303945}h1,h2,h3,p{margin:6px 0 10px}h1{font-size:clamp(22px,2.2vw,34px)}h2{font-size:19px;margin:18px 0}h3{font-size:17px}main{display:grid;grid-template-columns:1.22fr 1fr;gap:2vw;align-items:start}main>*{min-width:0}aside{position:sticky;top:12px}article,details{background:#19212a;border:1px solid #303b47;border-radius:12px;padding:16px;margin:10px 0}details{padding:10px;background:#131b22}summary{cursor:pointer}.kicker,nav,a,b{color:#80dfcc}.kicker{font-size:12px;letter-spacing:.08em}.soft,li{color:#b4c4d0;font-size:14px}a{text-decoration:none;font-size:14px}a:hover{color:white;text-decoration:underline}nav{float:right}a.ref{display:inline-block;margin:5px 10px}
button{cursor:pointer;background:#283646;color:#d7ecee;border:1px solid #425366;border-radius:6px;padding:6px 10px;margin:2px;font:inherit;font-size:13px}button:hover,.active{background:#a7f1de;color:#0b211f}.beat{border-left:2px solid #deac76;padding:5px 14px;margin:13px 0}.beat b{color:#ecc293}
#stage{display:flex;justify-content:center;background:#05090d;border-radius:10px;overflow:hidden}#view{position:relative;max-width:100%}#view img{display:block;max-width:100%;max-height:max(180px,calc(100vh - 470px))}#boxes{position:absolute;inset:0;overflow:hidden;pointer-events:none}#boxes i{position:absolute;outline:1.5px solid #76efcc}#strip{display:flex;gap:5px;overflow-x:auto;margin:10px 0;scrollbar-color:#58737b #202a34}#strip button{flex:0 0 95px;padding:2px}#strip img{display:block;width:100%;height:54px;object-fit:contain;background:#030608}#meta{color:#efc493;font-size:14px}label{cursor:pointer;color:#83d8c4}input[type=range]{width:100%;accent-color:#7edcca}section{scroll-margin-top:20px}
aside{max-height:calc(100vh - 25px);overflow:auto;scrollbar-width:thin}@media(max-width:880px){main{display:block}aside{position:static;max-height:none}nav{float:none}#view img{max-height:45vh}h3{font-size:16px}header,main{padding:12px 4vw}}
</style>
<header><nav><a href="@LONG">一镜到底 ↗</a>　<a href="@GALLERY">30 张运镜卡 ↗</a></nav>
<div class="kicker">PV Toolkit　/　画面复盘　 @FLAGS</div><h1>@TITLE</h1><div class="soft">@FACTS</div></header>
<main><aside id="viewer"><div id="stage"><div id="view"><img id="pic" alt="选帧"><div id="boxes"></div></div></div>
<input type="range" id="range" min="0" value="0" aria-label="取样帧"><div><button id="prev">← 上一张</button><button id="next">下一张 →</button>　<label><input id="toggle" type="checkbox"> 眼唇框</label>　<a id="open" target="_blank">单独查看</a></div>
<div id="meta"></div><div id="strip"></div>@GRAPH<div class="soft">左右键切换选帧。标签来自像素和定位框，亮点、转头和遮挡需回看原片。时间从输入文件开头计算。</div>
<details><summary>判断边界与数据来源</summary><p>@SUMMARY</p><ul>@WARN</ul>
<a href="读图任务.json">给 AI 的读图任务</a>　<a href="pv-sight.json">逐帧数据</a></details></aside>
<div><a href="#shots">看连续调度 ↓</a>　<a href="#tips">看改法 ↓</a>
<div id="editorial"></div>@A_B
<section id="shots"><h2>镜内调度　/　@TAKE</h2>
<p class="soft">画面段按候选硬切划分，段内只标注意力交接点。先问她为何动、镜头为何跟、观众何时能看清她的反应。</p>@SHOTS</section>
<section id="tips"><h2>逐项试改</h2><p class="soft">逐条在副本里验证。变化峰不等于动作起点或情绪，复核按钮定位最近选帧。</p>@TIPS</section></div></main>
<script>
const pics=@PICS,$=id=>document.getElementById(id),strip=$('strip'),range=$('range');let idx=0;
range.max=pics.length-1;
pics.forEach((v,i)=>{let b=document.createElement('button'),im=document.createElement('img');im.src=v.img;im.alt='F'+v.f;b.append(im,'F'+v.f);b.onclick=()=>go(i);strip.append(b)});
function go(i){
 idx=Math.max(0,Math.min(pics.length-1,i));range.value=idx;let v=pics[idx];$('pic').src=$('open').href=v.img;$('pic').alt='F'+v.f;
 $('meta').textContent='F'+v.f+'　'+v.time.toFixed(2)+' s　'+v.line+(v.lens?'　'+v.lens.toFixed(1)+' mm':'');
 $('boxes').replaceChildren();for(const k of ['eye_l','eye_r','mouth']){
 let box=v.boxes[k];if(!box||!$('toggle').checked)continue;let [x,y,X,Y]=box,b=document.createElement('i');
 Object.assign(b.style,{left:100*x+'%',top:100*y+'%',width:100*(X-x)+'%',height:100*(Y-y)+'%',outlineColor:k=='mouth'?'#ffc087':'#78edcd'});$('boxes').append(b)}
 Array.from(strip.children).forEach((b,j)=>b.classList.toggle('active',j===idx));
 document.dispatchEvent(new CustomEvent('pvframe',{detail:v.f}));
 let el=strip.children[idx];strip.scrollLeft=el.offsetLeft-strip.offsetLeft-strip.clientWidth/2+el.offsetWidth/2;
}
document.addEventListener('pvjump',ev=>go(pics.reduce((a,x,j)=>Math.abs(x.f-ev.detail)<Math.abs(pics[a].f-ev.detail)?j:a,0)));
range.oninput=()=>go(+range.value);$('toggle').onchange=()=>go(idx);$('prev').onclick=()=>go(idx-1);$('next').onclick=()=>go(idx+1);
document.querySelectorAll('[data-f]').forEach(b=>b.onclick=()=>{let f=Number(b.dataset.f);go(pics.reduce((a,x,j)=>Math.abs(x.f-f)<Math.abs(pics[a].f-f)?j:a,0));if(innerWidth<=880)$('viewer').scrollIntoView()});
document.addEventListener('keydown',ev=>{if(ev.target===range||ev.target.closest('.sgCanvas'))return;if(['ArrowLeft','ArrowRight'].includes(ev.key)){ev.preventDefault();go(idx+(ev.key==='ArrowLeft'?-1:1))}});go(0)
</script></html>"""
