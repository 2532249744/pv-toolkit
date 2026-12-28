"""Small, portable reading view bundled only with a local review."""
from html import escape
from .plan import HOME, read


def save(directory):
    guides = HOME / 'guides'
    book = read(guides / '运镜指导.json')
    takes = read(guides / '长镜头.json')
    page = ['''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>运镜速查 · PV Toolkit</title>
<style>
body{max-width:48rem;margin:auto;padding:2rem;color:#ecf1fa;background:#10191f;
font:17px/1.75 system-ui,sans-serif}a,b{color:#98e0d9}nav{display:grid;
grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:.6em 1.5em}
article{margin:2rem 0;padding:1.3rem;background:#1c2a38;border-radius:1rem}
:target{outline:2px solid #98e0d9;outline-offset:4px}small{color:#cadae2}
</style><a href="打开复盘.html">返回画面复盘</a><h1 id="index">运镜速查</h1>
<p>先选要让人看见的动作，再试机位。每次改一个变量，用同一段画面对照。</p><nav>
<a href="#takes">一镜到底</a>''']
    for key, card in book['guides'].items():
        page.append(f'<a href="#{escape(key)}">{escape(card["title"])}</a>')
    page.append('</nav><h2 id="takes">一镜到底</h2>')
    for take in takes.values():
        page.append(f'<article><h3>{escape(take["title"])} · {take["duration"]} 秒示例</h3>')
        for beat in take['beats']:
            page.append(f'<p><b>{beat["at"]}s　{escape(beat["goal"])}</b><br>' +
                        ' '.join(escape(beat[k]) for k in ('actor','camera','check')) + '</p>')
        page.append('<a href="#index">回目录</a></article>')
    fields = {'use':'场景','start':'起幅','move':'运动','hold':'停留','face':'表情',
              'body':'身体','recipe':'试拍','fix':'纠偏','test':'验收'}
    for key, card in book['guides'].items():
        page.append(f'<article id="{escape(key)}"><h2>{escape(card["title"])}</h2>')
        for field, title in fields.items():
            if field in card:
                page.append(f'<p><b>{title}</b>　{escape(str(card[field]))}</p>')
        page.append('<a href="#index">回目录</a></article>')
    page.append('</html>')
    (directory / '运镜速查.html').write_text('\n'.join(page), encoding='utf-8')
