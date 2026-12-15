"""An offline, passive overlay on a PNG export. Never embeds source SVG markup."""
from pathlib import Path
from html import escape
import json,math,base64,hashlib
from lxml import etree

def esc(v):
    return escape(str(v if v is not None else ""),quote=True)

def coord(v):
    f=float(v)
    if not math.isfinite(f) or abs(f)>1000000:
        raise ValueError('invalid diagram coordinates')
    return f'{f:.4f}'

def draw(el):
    kind=etree.QName(el).localname
    if kind in ("polygon","polyline"):
        pts=[coord(x) for x in el.get("points","").replace(","," ").split()]
        if len(pts)<4 or len(pts)%2:
            raise ValueError("invalid points")
        dash=' stroke-dasharray="4 3"' if el.get('stroke-dasharray') else ''
        return '<%s points="%s" fill="%s" stroke-width="2.1"%s/>'%(kind,' '.join(pts),'currentColor' if kind=='polygon' else 'none',dash)
    if kind=='line':
        return ('<line '+ ' '.join(k+'="'+coord(el.get(k))+'"' for k in ['x1','y1','x2','y2'])+
                ' stroke-width="2.6" stroke-linecap="round"/>')
    return ''

STYLE="""
*{box-sizing:border-box}body{margin:0;color:#15324a;background:#f3f6f8;font:15px/1.6 system-ui,'Microsoft YaHei',sans-serif}
main{max-width:1480px;margin:auto;padding:24px}h1{font-size:23px;margin:0}p{margin:.4em 0}header{padding-bottom:14px}
article{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(300px,1fr);gap:18px;align-items:start}
section{grid-area:1/1;position:sticky;top:16px;background:white;border:1px solid #d7e0e5;border-radius:12px;overflow:hidden}
section div{position:relative}img{width:100%;display:block}svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
aside{grid-area:1/2;min-width:0}label{display:block;cursor:pointer;padding:14px 17px;background:white;border:1px solid #ccd8df;border-radius:10px;margin-bottom:9px;overflow-wrap:anywhere}
label:hover,label:focus-within{border-color:#008076}input{accent-color:#006e68}label:has(input:checked){border-color:#006e68;background:#e9f8f4}
b{font-size:16px}code{color:#186594}small{display:block;color:#516474}footer,summary{padding:12px 16px}
details{background:white;border-radius:10px;margin-top:16px}summary{cursor:pointer}details p{padding:7px 16px;overflow-wrap:anywhere}
.warn{color:#974318}g{display:none;stroke:currentColor;color:#00796e}g.pending{color:#be5018}
@media(max-width:800px){main{padding:12px}article{display:flex;flex-direction:column}section{z-index:1;position:relative;top:0;width:100%}aside{width:100%}}
@media print{article{display:block}section{position:static}label{break-inside:avoid}g{display:none!important}}
"""
def build(out,work,result):
    rows=result.get('qa',{}).get('edge_readback') or []
    if not rows or result.get("status") not in ('success','partial'):
        return
    d=Path(out); w=Path(work)
    raw=(d/'figure.svg').read_bytes()
    svg=etree.fromstring(raw,etree.XMLParser(resolve_entities=False,no_network=True))
    vb=" ".join(coord(x) for x in svg.get('viewBox').split())
    geo={el.get('data-el'):el for el in svg.iter() if el.get('data-el')}
    links={'e_'+r['id']:r for r in json.loads((w/'cim.json').read_text('utf8'))['relations']}
    # Keep an undirected line visually and textually distinct from an asserted direction.
    names={e['id']:e['label'] for e in json.loads((w/'cim.json').read_text('utf8'))['entities']}
    rows=list(rows)
    known={row['edge'] for row in rows}
    for edge,rel in links.items():
        if edge in known or rel.get('direction')!='undetermined' or edge not in geo:
            continue
        unmarked=all(edge+suffix not in geo for suffix in ('_head','_bar','_o1','_o2'))
        dotted=bool(geo[edge].get('stroke-dasharray')) and geo.get(edge+'_lbl') is not None and geo[edge+'_lbl'].text=='?'
        rows.append(dict(edge=edge,source=names[rel['src']],target=names[rel['dst']],symbol='unknown',
                         relation='方向未定',condition=rel.get('condition'),ok=bool(unmarked and dotted)))
    mats=json.loads((w/'materials.json').read_text('utf8'))
    files={s['source_id']:Path(s.get('path','')).name for s in mats['sources']}
    lookup={b['locator']:b.get('text','') for b in mats['blocks'] if b.get('locator')}
    cards=[];rules=[];overlay=[];refs={};verified=0
    for i,r in enumerate(rows):
        key=r['edge']; link=links[key];ev=link.get('evidence') or {}
        loc=ev.get('locator','');quote=ev.get('quote') or link.get('quote') or ''
        text=lookup.get(loc,'')
        exact=bool(ev.get('checked') and quote and quote in text)
        passed=r['symbol']!='unknown' and exact and r['ok'] and link.get('confidence')=='verified'
        verified+=int(passed)
        if loc in lookup:refs.setdefault(loc,[]).append((i,key))
        shape=''.join(draw(geo[code]) for code in [key,key+'_head',key+'_bar'] if code in geo)
        if shape and r['ok']:
            rules.append(f'article:has(#r{i}:checked) #g{i}{{display:inline}}')
            overlay.append(f'<g id="g{i}" class="{"" if passed else "pending"}">{shape}</g>')
        symbol={'bar':'⊣','arrow':'→'}.get(r['symbol'],'⋯ ? ⋯')
        phrase=str(r['source'])+' '+symbol+' '+str(r['target'])
        note='端点与引文位置匹配' if passed else '需复核原文或端点'
        condition=esc(r.get('condition') or '未单独提取条件')
        cards.append(f'<label><input id="r{i}" type="radio" name="edge"><b>{esc(phrase)}</b>'
            f'<small><code>{esc(key)}</code> · {esc(r["relation"])} · {condition}</small>'
            f'<p>{esc(quote)}</p><small>{esc(files.get(ev.get("source_id"),""))} · {esc(loc)} · {note}</small></label>')
    if not cards:return
    index=[]
    for loc,items in refs.items():
        buttons=' '.join(f'<label for="r{i}" style="display:inline-block;padding:2px 8px">{esc(k)}</label>' for i,k in items)
        index.append('<div style="padding:10px 16px;overflow-wrap:anywhere"><code>'+esc(loc)+'</code>　'+buttons+'<br>'+esc(lookup[loc])+'</div>')
    png=base64.b64encode((d/'figure.png').read_bytes()).decode('ascii')
    page=('''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>逐线核对 · 图稿与引文</title><style>'''+STYLE+''.join(rules)+'''</style><main>
<header><h1>逐线核对 · 图稿与引文</h1><p>选择一条记录，查看原图上的连线与端点。方向以图形为准，未核实的标记请回查材料。</p></header>
<article><aside><label><input type="radio" name="edge" checked>原图　'''+str(verified)+' / '+str(len(rows))+''' 条方向、端点与引文位置匹配</label>'''+
        ''.join(cards)+f'</aside><section><div><img alt="当前导出图稿" src="data:image/png;base64,{png}"><svg viewBox="{vb}" aria-hidden="true">'+
        ''.join(overlay)+'''</svg></div><footer>→ 箭头　⊣ 横杠　·　虚线与问号不表示方向。未定关系和遗漏须另查原材料。</footer></section></article>
<details><summary>按来源回查 · 同一句支持了哪些线</summary>'''+''.join(index)+'''</details>
<footer><small>图稿快照 · SVG SHA-256　'''+hashlib.sha256(raw).hexdigest()+'''</small></footer></main></html>''')
    (d/'review.html').write_text(page,encoding='utf8')
