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
    if kind=="ellipse":
        return '<ellipse '+ ' '.join(k+'="'+coord(el.get(k))+'"' for k in ('cx','cy','rx','ry'))+' fill="currentColor"/>'
    if kind=="line":
        return ('<line '+ ' '.join(k+'="'+coord(el.get(k))+'"' for k in ['x1','y1','x2','y2'])+
                ' stroke-width="2.6" stroke-linecap="round"/>')
    return ''

STYLE="""
:root{
  --bg:#f4f6f8;--surface:#fff;--surface-soft:#f7fafb;--ink:#162d42;--muted:#4a5d6d;
  --border:#d2dce2;--border-strong:#8ca3b2;--focus:#0b5588;--code:#165c87;
  --ok:#0b6b63;--ok-bg:#ebf6f3;--ok-border:#0b6b63;--ok-ink:#074c46;
  --warn:#a63f10;--warn-bg:#fdf3ec;--warn-border:#a63f10;--warn-ink:#7a2c09;
  --reset:#275478;--reset-bg:#eef4f8;
}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:var(--bg);font:15px/1.6 system-ui,-apple-system,'Segoe UI','Microsoft YaHei',sans-serif;-webkit-text-size-adjust:100%}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.skip{position:absolute;left:12px;top:-48px;z-index:10;padding:8px 14px;background:var(--ink);color:#fff;border-radius:6px;text-decoration:none;font-weight:600}
.skip:focus{top:12px;outline:2.5px solid var(--focus);outline-offset:2px}
main{max-width:1480px;margin:0 auto;padding:24px}
header{padding-bottom:16px;border-bottom:1px solid #dde5ea;margin-bottom:18px}
h1{font-size:22px;line-height:1.3;margin:0;letter-spacing:.01em}
header p{margin:.45em 0 0;color:var(--muted);max-width:72ch}
p{margin:.4em 0}
article{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(320px,1fr);gap:20px;align-items:start}
section{grid-area:1/1;position:sticky;top:16px;background:var(--surface);border:1.5px solid var(--border);border-radius:12px;overflow:hidden;transition:border-color .15s ease,box-shadow .15s ease}
.canvas-wrap{max-height:calc(100vh - 116px);overflow:auto;background:#fff}
.stage{position:relative;width:100%}
.stage img{width:100%;height:auto;display:block;transition:opacity .15s ease,filter .15s ease}
.stage svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.legend{padding:11px 16px;font-size:13.5px;line-height:1.55;color:var(--muted);background:var(--surface-soft);border-top:1px solid #e1e9ee;overflow-wrap:anywhere}
aside{grid-area:1/2;min-width:0}
.card-group{border:0;margin:0;padding:0;min-width:0}
.section-title{font-size:17px;line-height:1.35;margin:18px 0 4px;color:var(--ink)}
.section-note{font-size:13.5px;color:var(--muted);margin:0 0 10px}
.card{display:block;cursor:pointer;padding:13px 16px;background:var(--surface);border:1px solid var(--border);border-radius:10px;margin-bottom:10px;overflow-wrap:anywhere;transition:border-color .15s ease,background-color .15s ease,box-shadow .15s ease}
.card:hover{border-color:var(--border-strong);background:#fcfdfe}
.card-head{display:flex;align-items:flex-start;gap:10px;line-height:1.45}
.card-head input[type="radio"]{flex:0 0 auto;width:17px;height:17px;margin:3px 0 0;accent-color:var(--ok);cursor:pointer}
.card.is-pending input[type="radio"]{accent-color:var(--warn)}
.card.is-reset input[type="radio"]{accent-color:var(--reset)}
.card-head b{font-size:15.5px;font-weight:650;color:var(--ink)}
.card.is-ok{border-left:3px solid #96c7c1}
.card.is-pending{border-left:3px solid #dfa385}
.card.is-reset{border-left:3px solid #9bb4c7}
.card:has(input:checked){box-shadow:inset 2px 0 0 var(--ok-border),0 2px 8px rgba(22,45,66,.06);border-color:var(--ok-border);background:var(--ok-bg)}
.card.is-pending:has(input:checked){box-shadow:inset 2px 0 0 var(--warn-border),0 2px 8px rgba(22,45,66,.06);border-color:var(--warn-border);background:var(--warn-bg)}
.card.is-reset:has(input:checked){box-shadow:inset 2px 0 0 var(--reset),0 2px 8px rgba(22,45,66,.06);border-color:var(--reset);background:var(--reset-bg)}
.card:has(input:focus-visible){outline:2.5px solid var(--focus);outline-offset:2px;box-shadow:0 0 0 5px rgba(11,85,136,.15)}
.card:has(input:checked:focus-visible){outline:2.5px solid var(--focus);outline-offset:2px;box-shadow:inset 2px 0 0 var(--ok-border),0 0 0 5px rgba(11,85,136,.15)}
.card.is-pending:has(input:checked:focus-visible){box-shadow:inset 2px 0 0 var(--warn-border),0 0 0 5px rgba(11,85,136,.15)}
.card.is-reset:has(input:checked:focus-visible){box-shadow:inset 2px 0 0 var(--reset),0 0 0 5px rgba(11,85,136,.15)}
input[type="radio"]:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
article:has(input[id^="r"]:checked) section{border-color:var(--ok-border);box-shadow:0 0 0 1px rgba(11,107,99,.18),0 4px 14px rgba(15,40,62,.06)}
article:has(.is-pending input:checked) section{border-color:var(--warn-border);box-shadow:0 0 0 1px rgba(166,63,16,.2),0 4px 14px rgba(15,40,62,.06)}
article:has(aside input:focus-visible) section{outline:2px solid rgba(11,85,136,.4);outline-offset:2px}
article:has(input[id^="r"]:checked) .stage img{opacity:.48;filter:saturate(.68)}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.92em;color:var(--code);overflow-wrap:anywhere}
small{display:block;font-size:13px;line-height:1.55;color:var(--muted)}
.meta{margin-top:6px}
.quote{margin:8px 0;padding:8px 12px;font-size:14.5px;line-height:1.72;color:#1d3448;background:var(--surface-soft);border-left:3px solid #b9cad5;border-radius:0 6px 6px 0;overflow-wrap:anywhere;word-break:break-word;hyphens:auto}
.quote:empty{display:none}
.card:has(input:checked) .quote{background:rgba(255,255,255,.78);border-left-color:#7fb4ad}
.card.is-pending:has(input:checked) .quote{border-left-color:#d48c6a}
.foot{margin-top:6px}
.status{display:inline-block;padding:1px 7px;border-radius:999px;font-weight:600;font-size:12px;vertical-align:baseline}
.is-ok .status{color:var(--ok-ink);background:#dceee9}
.is-pending .status{color:var(--warn-ink);background:#f9e4d7}
.warn{color:var(--warn)}
svg g{display:none;stroke:currentColor;color:#007368;filter:drop-shadow(0 0 2px #fff) drop-shadow(0 0 1px #fff) drop-shadow(0 0 4px rgba(255,255,255,.92))}
svg g.pending{color:#b54512}
svg g line,svg g polyline,svg g rect{stroke-width:3.2;stroke-linejoin:round}
svg g rect{fill:rgba(0,115,104,.09)}
svg g.pending rect{fill:rgba(181,69,18,.1)}
details{background:var(--surface);border:1px solid var(--border);border-radius:12px;margin-top:20px}
summary{cursor:pointer;padding:13px 16px;font-weight:600;color:var(--ink);border-radius:11px}
summary:hover{background:var(--surface-soft)}
summary:focus-visible{outline:2.5px solid var(--focus);outline-offset:-2px}
details[open] summary{border-bottom:1px solid #e1e9ee;border-radius:11px 11px 0 0}
.ref-item{padding:12px 16px;border-top:1px solid #e7eef2;overflow-wrap:anywhere}
.ref-item:first-child{border-top:0}
.ref-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:6px}
.ref-chips{display:inline-flex;flex-wrap:wrap;gap:6px}
.ref-chip{display:inline-flex;align-items:center;cursor:pointer;min-height:28px;padding:3px 10px;font-size:13px;line-height:1.3;color:var(--ink);background:var(--surface-soft);border:1px solid var(--border);border-radius:6px;transition:border-color .15s ease,background-color .15s ease}
.ref-chip:hover{border-color:var(--border-strong);background:#edf3f7}
.ref-text{margin:0;max-width:72ch;font-size:14.5px;line-height:1.75;color:#1e3549;overflow-wrap:anywhere;word-break:break-word}
.page-foot{padding:14px 4px 4px;overflow-wrap:anywhere}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
@media(forced-colors:active){.card:has(input:checked),.card:has(input:focus-visible),article:has(input[id^="r"]:checked) section{outline:2px solid Highlight;outline-offset:2px}}
@media(max-width:920px){
  main{padding:12px}
  header{margin-bottom:12px;padding-bottom:12px}
  h1{font-size:20px}
  article{display:block}
  section{position:sticky;top:8px;z-index:2;margin-bottom:14px;box-shadow:0 4px 12px rgba(22,45,66,.08)}
  .canvas-wrap{max-height:38vh}
  .legend{padding:8px 12px;font-size:12.5px;line-height:1.45}
  aside{width:100%}
  .card{padding:12px 13px}
  .quote,.ref-text{font-size:14px;line-height:1.68}
  .ref-item{padding:11px 12px}
}
@media(max-width:920px) and (max-height:540px){
  section{position:static;box-shadow:none}
  .canvas-wrap{max-height:none}
}
@page{margin:12mm}
@media print{
  body{background:#fff;color:#111;font-size:13px}
  .skip{display:none!important}
  main{max-width:none;padding:0}
  header{border-bottom-color:#9aaab5;margin-bottom:12pt;padding-bottom:8pt}
  article{display:block}
  section{position:static;overflow:visible!important;border:1px solid #8c9da8;box-shadow:none!important;outline:none!important;margin-bottom:14pt;break-inside:avoid;page-break-inside:avoid}
  .canvas-wrap{max-height:none!important;overflow:visible!important}
  .stage img{opacity:1!important;filter:none!important;max-height:185mm;width:auto;max-width:100%;margin:0 auto;object-fit:contain}
  svg g{display:none!important}
  .card,.ref-item{break-inside:avoid;page-break-inside:avoid;overflow:visible;background:#fff!important;border:1px solid #9aaab5!important;box-shadow:none!important;outline:none!important}
  .quote{background:#f8f9fa;border-left-color:#7d8f9c;max-width:none}
  .ref-text{max-width:none}
  .status{border:1px solid #8c9da8;background:#fff!important;color:#111!important}
  details{border:1px solid #8c9da8;overflow:visible;margin-top:14pt}
  h1,h2,summary{break-after:avoid;page-break-after:avoid}
}
"""
def build(out,work,result):
    rows=result.get('qa',{}).get('edge_readback') or []
    if result.get("status") not in ('success','partial'):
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
        lo,hi=ev.get("char_start"),ev.get("char_end")
        exact=bool(ev.get("checked") and quote and type(lo) is int and type(hi) is int
                   and 0<=lo<hi<=len(text) and text[lo:hi]==quote
                   and loc.split(":")[0]==ev.get("source_id"))
        passed=r['symbol']!='unknown' and exact and r['ok'] and link.get('confidence')=='verified'
        verified+=int(passed)
        if loc in lookup:refs.setdefault(loc,[]).append((i,key))
        shape=''.join(draw(geo[code]) for code in [key,key+'_head',key+'_bar',key+'_dot',key+'_o1',key+'_o2'] if code in geo)
        if shape and r['ok']:
            rules.append(f'article:has(#r{i}:checked) #g{i}{{display:inline}}')
            overlay.append(f'<g id="g{i}" class="{"" if passed else "pending"}">{shape}</g>')
        if loc in lookup:
            accent='#0b6b63' if passed else '#a63f10'
            bg='#e6f4f1' if passed else '#fdf1e8'
            fg='#084e48' if passed else '#7c2d09'
            rules.append(f'main:has(#r{i}:checked) .ref-chip[for="r{i}"]{{border-color:{accent};background:{bg};color:{fg};font-weight:600}}')
        symbol={'bar':'⊣','arrow':'→','dot':'—●','open':'—＞','line':'—'}.get(r['symbol'],'⋯ ? ⋯')
        phrase=str(r['source'])+' '+symbol+' '+str(r['target'])
        note='端点与引文位置匹配' if passed else '需复核原文或端点'
        condition=esc(r.get('condition') or '未单独提取条件')
        state='is-ok' if passed else 'is-pending'
        span_txt=f'{lo}–{hi}' if exact else '位置待核'
        cards.append(f'<label class="card {state}"><span class="card-head"><input id="r{i}" type="radio" name="edge"><b>{esc(phrase)}</b></span>'
            f'<small class="meta"><code>{esc(key)}</code> · {esc(r["relation"])} · {condition}</small>'
            f'<p class="quote">{esc(quote)}</p><small class="foot">{esc(files.get(ev.get("source_id"),""))} · {esc(loc)} · {esc(span_txt)} · <span class="status">{note}</span></small></label>')
    # Evidence for isolated nodes is distinct from evidence for an interaction.
    touched={r.get(side) for r in links.values() for side in ("src","dst")}
    model=json.loads((w/'cim.json').read_text('utf8'))
    single=[]
    for node in model['entities']:
        ident=node['id']
        if ident in touched:
            continue
        ev=node.get("source") or {}
        loc=ev.get("locator","")
        text=lookup.get(loc,"")
        lo,hi=ev.get("char_start"),ev.get("char_end")
        quote=ev.get("quote","")
        bound=bool(ev.get("checked") and quote and type(lo) is int and type(hi) is int
                   and 0<=lo<hi<=len(text) and text[lo:hi]==quote
                   and loc.split(":")[0]==ev.get("source_id"))
        rect=geo.get("n_"+ident)
        label="".join(el.text or "" for k,el in geo.items() if k.startswith("n_"+ident+"_t") and el.get("data-cim")==ident)
        i=len(rows)+len(single)
        if rect is not None and rect.get("data-cim")==ident and label==node["label"]:
            bounds=" ".join(k+'="'+coord(rect.get(k))+'"' for k in ("x","y","width","height"))
            rules.append(f'article:has(#r{i}:checked) #g{i}{{display:inline}}')
            overlay.append(f'<g id="g{i}" class="{"" if bound else "pending"}"><rect {bounds} fill="none" rx="2" stroke-width="2.4"/></g>')
        else:
            bound=False
        note="节点与引文位置匹配" if bound else "节点或引文位置待核"
        state='is-ok' if bound else 'is-pending'
        single.append(f'<label class="card {state}"><span class="card-head"><input id="r{i}" type="radio" name="edge"><b>{esc(node["label"])}</b></span>'
                      f'<p class="quote">{esc(quote)}</p><small class="foot">{esc(loc)} · <span class="status">{note}</span></small></label>')
    if single:
        cards.append('<h2 class="section-title">图中未连线的节点</h2><p class="section-note">仅表示本图未画连线。是否存在关系须另查材料。</p>')
        cards.extend(single)
    if not cards:return
    index=[]
    for loc,items in refs.items():
        buttons=' '.join(f'<label class="ref-chip" for="r{i}">{esc(k)}</label>' for i,k in items)
        index.append(f'<div class="ref-item"><div class="ref-head"><code>{esc(loc)}</code><span class="ref-chips">{buttons}</span></div><p class="ref-text">{esc(lookup[loc])}</p></div>')
    png=base64.b64encode((d/'figure.png').read_bytes()).decode('ascii')
    page=('''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>逐线核对 · 图稿与引文</title><style>'''+STYLE+''.join(rules)+'''</style></head><body><a class="skip" href="#cards">跳至核对列表</a><main>
<header><h1>逐线核对 · 图稿与引文</h1><p>选择记录，定位原图中的节点或连线。方向以图形为准，未核实的标记请回查材料。</p></header>
<article><section aria-label="图稿与叠加标注"><div class="canvas-wrap"><div class="stage"><img alt="当前导出图稿" src="data:image/png;base64,'''+png+f'''"><svg viewBox="{vb}" aria-hidden="true">'''+
        ''.join(overlay)+'''</svg></div></div><footer class="legend">→ 实心箭头　⊣ 横杠　—● 圆点　—＞ 开口箭头　— 无向线。虚线与问号不表示方向。未定关系和遗漏须另查原材料。</footer></section>
<aside id="cards" aria-label="逐条核对清单"><fieldset class="card-group"><legend class="sr-only">选择要定位的图稿、连线或节点</legend><label class="card is-reset"><span class="card-head"><input type="radio" name="edge" checked><span><b>原图</b>　'''+str(verified)+' / '+str(len(rows))+''' 条线型、端点与引文位置匹配</span></span></label>'''+
        ''.join(cards)+'''</fieldset></aside></article>
<details><summary>按来源回查 · 同一句支持了哪些线</summary><div class="ref-list">'''+''.join(index)+'''</div></details>
<footer class="page-foot"><small>图稿快照 · SVG SHA-256　'''+hashlib.sha256(raw).hexdigest()+'''</small></footer></main></body></html>''')
    (d/'review.html').write_text(page,encoding='utf8')
