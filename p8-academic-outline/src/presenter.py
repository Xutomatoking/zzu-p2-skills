"""Portable rehearsal companion. Only verified quotations can appear as answers."""
from base64 import b64encode
from html import escape
from io import BytesIO
from pathlib import Path
from PIL import Image


def _text(value):
    return escape(str(value or ""), quote=True)


def _clock(minutes):
    seconds = round(60*minutes)
    return f"{seconds//60:02}:{seconds%60:02}"


def _preview(path):
    with Image.open(path) as image:
        image.thumbnail((880,660))
        buffer = BytesIO()
        image.convert("RGB").save(buffer,format="PNG")
    return "data:image/png;base64,"+b64encode(buffer.getvalue()).decode("ascii")


def handout(plan, materials, preview_files, status):
    """One independent offline HTML file. No links, remote fonts, trackers, storage or fetches."""
    slides = plan["slides"]
    timing = plan["pacing"]
    blocks = {b["locator"]:(s["path"], b["text"]) for s in materials["sources"] for b in s["blocks"]}
    def proof(ev):
        loc = ev.get("locator")
        frag = ev.get("quote")
        a,b = ev.get("char_start"),ev.get("char_end")
        source,text = blocks.get(loc,("", ""))
        if (not ev.get("checked") or not frag or not source or type(a)!=int or type(b)!=int
                or not (0<=a<b<=len(text)) or text[a:b]!=frag):
            return '<p class="warning">未通过原文定位复查，暂不作为答复。</p>'
        return (f'<blockquote>{_text(frag)}</blockquote><small>{_text(source)} · '
                f'{_text(loc)}[{a}:{b}]</small>')
    def button(i):
        return f'<button type="button" data-page="{i}">第 {i} 页</button>'
    html = [_HEAD,
            '<header><div><b>学术汇报排练</b><p>'+_text(plan.get("audience"))+" · "+
            _text(plan.get("talk_goal"))+'</p></div>',
            f'<p>主讲 {_clock(plan["talk_minutes"])}　问答 {_clock(plan["qa_minutes"])}</p></header>']
    if status!="success":
        html.append('<p class="warning">本稿尚有待核内容。请结合自检报告复核后再演示。</p>')
    html.append('<main><section id="stage"><nav aria-label="主讲页">'+
                "".join(button(i) for i in range(1,len(slides)+1))+
                '<button id="ask" type="button">查备答</button></nav>')
    html.append('<div class="controls"><output id="remaining" aria-label="本页剩余时间"></output>'
                '<button type="button" id="toggle">开始排练</button>'
                '<button type="button" id="next" disabled>下一页</button>'
                '<button type="button" id="reset" disabled>重新计时</button>'
                '<span id="state" role="status">从第 1 页开始，按下一页记录实测用时。</span></div>')
    for i,(page,pace,path) in enumerate(zip(slides,timing["pages"],preview_files),1):
        card = page.get("answer_card") or {}
        caption = card.get("question") or page.get("question")
        hint = card.get("scope") or ""
        explanation = page.get("notes") or ""
        html.extend([f'<article class="slide" id="page{i}" data-seconds="{pace["target_seconds"]}">',
                     f'<div class="preview"><img alt="第 {i} 页实稿缩略图" src="{_preview(path)}">',
                     f'<p>第 {i} / {len(slides)} 页　{_clock(page["start_min"])} – {_clock(page["end_min"])}'
                     f'　目标 {pace["target_seconds"]:g} 秒</p></div>',
                     '<div><h2>'+_text(page["why"])+'</h2><p class="question">'+_text(caption)+'</p>',
                     proof(page["evidence"]),'<p class="scope">'+_text(hint)+'</p>'])
        for key,heading in (("scope_evidence","适用范围"),("note_evidence","补充依据")):
            if page.get(key):
                html.extend([f"<h3>{heading}</h3>",proof(page[key])])
        html.append('<details><summary>讲者备注与转场</summary><p class="note">'+
                    _text(explanation)+'</p></details></div></article>')
    html.append('<div id="laps" hidden><h2>本轮逐页用时</h2><p id="totals"></p>'
                '<p>将下方两个字段合并到 case.json 的 constraints 后重跑。只记录手动切页耗时，'
                '不含暂停或备答。刷新前请自行保存。</p>'
                f'<textarea rows="5" readonly data-key="{_text(timing["rehearsal_sha256"])}" '
                'aria-label="本轮排练参数"></textarea></div></section>')
    html.extend(['<section id="answers"><div class="qa-head"><h2>备答</h2>',
                 '<button id="back" type="button">返回主讲</button></div>',
                 '<p>仅供问答，不计入逐页主讲时间。先读完整引文和适用范围。</p>',
                 '<input type="search" aria-label="查找备答" placeholder="按问题、原文或来源查找">',
                 '<p id="count" role="status"></p>'])
    for i,item in enumerate(plan["qa_backup"],1):
        related = item.get("related_slide")
        label = (f' · 可回看第 {related} 页' if type(related)==int and 1<=related<=len(slides)
                 else ' · 独立备答')
        html.extend(['<article class="reserve">',f'<small>备答 {i}{label}</small>',
                     '<h3>'+_text(item.get("question"))+'</h3>',proof(item["evidence"]),
                     '<p class="scope">'+_text(item.get("scope"))+'</p></article>'])
    html.extend(['</section></main>',_TAIL])
    return "\n".join(html)


_HEAD = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>学术汇报排练</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;max-width:1280px;padding:24px 4%;font:17px/1.6 system-ui,"Microsoft YaHei",sans-serif;color:#162e35;background:#f5f8f7;overflow-wrap:anywhere}
header,nav,.controls,.qa-head{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
header,.qa-head{justify-content:space-between}header{border-bottom:2px solid #1d5653;margin-bottom:20px}header b{font-size:25px}header p,small,#state,.preview p{color:#456268;font-size:15px}
button,input,textarea{font:inherit;border:1px solid #799692;color:#193e3b;background:white;padding:6px 14px;border-radius:5px}button{cursor:pointer}button:disabled{opacity:.55;cursor:default}
button[aria-current=true],#toggle{background:#105b55;color:white;border-color:#105b55}
button:focus-visible,input:focus-visible{outline:3px solid #c27825}input,textarea{width:100%}
.controls{margin:22px 0}output{font:600 32px/1.2 ui-monospace,monospace;min-width:112px;font-variant-numeric:tabular-nums}
.slide{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:32px;align-items:start}
img{display:block;width:100%;border:1px solid #cfdbd9}h2,h3{margin:0 0 10px;line-height:1.4}h2{font-size:24px}
blockquote{margin:14px 0 6px;padding:12px 18px;background:#fff;border-left:4px solid #267064;font-size:20px;white-space:pre-wrap}
.scope{font-weight:600;color:#195c53}.question{margin-bottom:6px}.note{white-space:pre-wrap;font-size:16px}
summary{cursor:pointer;color:#235b73}.warning,.over{color:#aa3611;font-weight:700}.reserve,#laps{border-top:1px solid #acbfbd;padding:18px 0}
[hidden]{display:none!important}#answers{margin-top:12px}
@media(max-width:820px){.slide{grid-template-columns:1fr;gap:10px}body{padding:14px 5%}output{font-size:26px}h2{font-size:21px}}
@media print{header{position:static}nav,.controls,input,button,#count,#laps,#state,textarea{display:none!important}
#stage[hidden],#answers[hidden],.reserve[hidden]{display:block!important}.slide[hidden]{display:grid!important}
.slide,.reserve{break-inside:avoid;margin:16px 0}#answers{break-before:page}body,small,blockquote{font-size:11pt}}
</style></head><body>"""

_TAIL = """<script>
"use strict";
const q=s=>document.querySelector(s),all=s=>Array.from(document.querySelectorAll(s));
const slides=all('.slide'), tabs=all('[data-page]'), reserve=all('.reserve');
const toggle=q('#toggle'), next=q('#next'), reset=q('#reset'), state=q('#state'), clock=q('#remaining');
let page=0, started=0, active=false, spent=0, laps=[], round=false;
const seconds=()=>spent+(active?(performance.now()-started)/1000:0);
const format=s=>String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0');
function tick(){
 const delta=Number(slides[page].dataset.seconds)-seconds();
 clock.classList.toggle('over',delta<0);
 clock.textContent=(delta<0?'−':'')+format(Math.ceil(Math.abs(delta)));
}
function show(n){
 page=n;
 slides.forEach((s,i)=>s.hidden=i!==n);
 tabs.forEach((b,i)=>{b.setAttribute('aria-current',String(i===n)); b.disabled=round});
 next.textContent=n===slides.length-1?'结束并记录':'下一页';
 tick();
}
function pause(){
 if(!active)return;
 spent=seconds();active=false;toggle.textContent='继续排练';next.disabled=true;
 state.textContent='已暂停。返回后点继续排练。';tick();
}
toggle.onclick=()=>{
 if(active){pause();return;}
 if(!round){laps=[];spent=0;round=true;show(0);q('#laps').hidden=true;}
 started=performance.now();active=true;toggle.textContent='暂停';reset.disabled=false;next.disabled=false;
 state.textContent='主讲计时中，切页将记录本页用时。';tick();
};
next.onclick=()=>{
 const lap=Math.round(seconds()*100)/100;
 if(!active || lap<=0 || lap>=86400){state.textContent='本页时长无效，请重新计时。';return;}
 laps.push(lap);spent=0;started=performance.now();
 if(page+1<slides.length){show(page+1);return;}
 active=false;round=false;next.disabled=true;reset.disabled=true;toggle.textContent='再练一轮';
 show(page);q('#laps').hidden=false;state.textContent='已完成，逐页记录见下方。';
 const box=q('textarea'),total=laps.reduce((a,b)=>a+b,0);
 box.value=JSON.stringify({rehearsal_seconds:laps,rehearsal_sha256:box.dataset.key},null,2);
 q('#totals').textContent='主讲共 '+total.toFixed(2)+' 秒。'+laps.map((s,i)=>'第 '+(i+1)+' 页 '+s+' 秒').join('，')+'。';
};
reset.onclick=()=>{
 active=false;round=false;laps=[];spent=0;next.disabled=true;reset.disabled=true;
 state.textContent='已清空本轮计时。';toggle.textContent='开始排练';show(0);
};
tabs.forEach((b,i)=>b.onclick=()=>{if(!round)show(i)});
q('#ask').onclick=()=>{pause();q('#stage').hidden=true;q('#answers').hidden=false;q('input').focus()};
q('#back').onclick=()=>{q('#answers').hidden=true;q('#stage').hidden=false;toggle.focus()};
q('input').oninput=()=>{
 const term=q('input').value.trim().toLowerCase();
 reserve.forEach(a=>a.hidden=!a.textContent.toLowerCase().includes(term));
 q('#count').textContent='找到 '+reserve.filter(a=>!a.hidden).length+' 条备答';
};
let prior=[];
window.onbeforeprint=()=>{prior=all('details').map(d=>d.open);all('details').forEach(d=>d.open=true)};
window.onafterprint=()=>all('details').forEach((d,i)=>d.open=prior[i]);
q('#answers').hidden=true;q('input').oninput();show(0);setInterval(tick,200);
</script></body></html>"""
