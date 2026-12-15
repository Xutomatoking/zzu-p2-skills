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
            return '<div class="evidence evidence-warn"><p class="warning">未通过原文定位复查，暂不作为答复。</p></div>'
        return (f'<div class="evidence"><blockquote>{_text(frag)}</blockquote>'
                f'<small class="citation">{_text(source)} · {_text(loc)}[{a}:{b}]</small></div>')
    def button(i):
        return f'<button type="button" data-page="{i}">第 {i} 页</button>'
    html = [_HEAD,
            '<header><div class="title-block"><h1>学术汇报排练</h1><p>'+_text(plan.get("audience"))+" · "+
            _text(plan.get("talk_goal"))+'</p></div>',
            f'<p class="talk-budget">主讲 {_clock(plan["talk_minutes"])}　问答 {_clock(plan["qa_minutes"])}</p></header>']
    if status!="success":
        html.append('<p class="warning banner-warn">本稿尚有待核内容。请结合自检报告复核后再演示。</p>')
    html.append('<main><section id="stage" aria-label="主讲演练"><nav aria-label="主讲页">'+
                "".join(button(i) for i in range(1,len(slides)+1))+
                '<button id="ask" type="button">查备答</button></nav>')
    html.append('<div class="controls"><output id="remaining" aria-label="本页剩余时间"></output>'
                '<div class="actions"><button type="button" id="toggle">开始排练</button>'
                '<button type="button" id="next" disabled>下一页</button>'
                '<button type="button" id="reset" disabled>重新计时</button></div>'
                '<span id="state" role="status">从第 1 页开始，按下一页记录实测用时。</span></div>')
    for i,(page,pace,path) in enumerate(zip(slides,timing["pages"],preview_files),1):
        card = page.get("answer_card") or {}
        caption = card.get("question") or page.get("question")
        hint = card.get("scope") or ""
        explanation = page.get("notes") or ""
        claim_raw = _text(page.get("claim"))
        has_claim = bool(claim_raw.strip())
        claim_cls = "claim" if has_claim else "claim claim-empty"
        claim_body = claim_raw if has_claim else "本页未填写当前主张"
        html.extend([f'<article class="slide" id="page{i}" data-seconds="{pace["target_seconds"]}">',
                     f'<figure class="preview"><img alt="第 {i} 页实稿缩略图" src="{_preview(path)}">',
                     f'<figcaption class="slide-meta">第 {i} / {len(slides)} 页　{_clock(page["start_min"])} – {_clock(page["end_min"])}'
                     f'　目标 {pace["target_seconds"]:g} 秒</figcaption></figure>',
                     f'<div class="brief"><h2 class="{claim_cls}">{claim_body}</h2>'
                     '<p class="purpose"><span class="purpose-label">讲解目的</span>'+_text(page["why"])+'</p>'
                     '<p class="question">'+_text(caption)+'</p>',
                     proof(page["evidence"]),'<p class="scope">'+_text(hint)+'</p>'])
        for key,heading in (("scope_evidence","适用范围"),("note_evidence","补充依据")):
            if page.get(key):
                html.extend([f'<h3 class="sub-evidence">{heading}</h3>',proof(page[key])])
        html.append('<details class="notes-box"><summary>讲者备注与转场</summary><p class="note">'+
                    _text(explanation)+'</p></details></div></article>')
    html.append('<div id="laps" hidden><h2>本轮逐页用时</h2><p id="totals"></p>'
                '<p>将下方两个字段合并到 case.json 的 constraints 后重跑。只记录手动切页耗时，'
                '不含暂停或备答。刷新前请自行保存。</p>'
                f'<textarea rows="5" readonly data-key="{_text(timing["rehearsal_sha256"])}" '
                'aria-label="本轮排练参数"></textarea></div></section>')
    html.extend(['<section id="answers" aria-label="问答备答库"><div class="qa-head"><h2>备答</h2>',
                 '<button id="back" type="button">返回主讲</button></div>',
                 '<p class="qa-note">仅供问答，不计入逐页主讲时间。先读完整引文和适用范围。</p>',
                 '<input type="search" aria-label="查找备答" placeholder="按问题、原文或来源查找">',
                 '<p id="count" role="status"></p>'])
    for i,item in enumerate(plan["qa_backup"],1):
        related = item.get("related_slide")
        label = (f' · 可回看第 {related} 页' if type(related)==int and 1<=related<=len(slides)
                 else ' · 独立备答')
        html.extend(['<article class="reserve">',f'<small class="reserve-meta">备答 {i}{label}</small>',
                     '<h3 class="reserve-q">'+_text(item.get("question"))+'</h3>',proof(item["evidence"]),
                     '<p class="scope">'+_text(item.get("scope"))+'</p></article>'])
    html.extend(['</section></main>',_TAIL])
    return "\n".join(html)


_HEAD = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>学术汇报排练</title>
<style>
:root{
  --bg:#f4f7f6;--surface:#fff;--surface-soft:#f7faf9;--ink:#142b31;--muted:#425b61;
  --border:#cfdcda;--border-strong:#7a9793;--focus:#b85d08;
  --claim:#0f5952;--claim-bg:#edf6f4;--claim-ink:#0d272a;
  --qa:#9a520c;--qa-border:#c47a27;--qa-bg:#fdf6ec;--qa-ink:#422508;
  --ev:#245f59;--ev-border:#2d7068;
  --warn:#a82814;--warn-bg:#fdf0ed;--warn-border:#cf533b;
}
*{box-sizing:border-box}
body{margin:0 auto;max-width:1320px;padding:22px 24px 36px;font:16px/1.65 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;color:var(--ink);background:var(--bg);overflow-wrap:anywhere;-webkit-text-size-adjust:100%}
header,nav,.controls,.actions,.qa-head{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
header,.qa-head{justify-content:space-between}
header{border-bottom:2px solid var(--claim);padding-bottom:14px;margin-bottom:18px;gap:12px 20px}
.title-block h1{margin:0;font-size:24px;line-height:1.25;color:var(--claim-ink);letter-spacing:.01em}
.title-block p{margin:4px 0 0;color:var(--muted);font-size:14.5px}
.talk-budget{margin:0;padding:7px 14px;background:var(--surface);border:1px solid var(--border);border-radius:999px;font-size:14.5px;font-weight:600;color:var(--ink);font-variant-numeric:tabular-nums;white-space:nowrap}
.banner-warn{margin:0 0 16px;padding:10px 14px;background:var(--warn-bg);border:1px solid var(--warn-border);border-left:4px solid var(--warn);border-radius:8px}
nav{margin-bottom:14px;padding:10px 12px;background:var(--surface);border:1px solid var(--border);border-radius:10px}
button,input,textarea{font:inherit;border:1px solid var(--border-strong);color:#173b38;background:var(--surface);padding:7px 14px;border-radius:7px;transition:background-color .14s ease,border-color .14s ease,color .14s ease}
button{cursor:pointer;min-height:38px;font-size:15px;font-weight:500}
button:hover:not(:disabled){background:#eef5f3;border-color:var(--claim)}
button:disabled{opacity:.52;cursor:not-allowed}
button[aria-current="true"],#toggle{background:var(--claim);color:#fff;border-color:var(--claim);font-weight:600}
button[aria-current="true"]:hover:not(:disabled),#toggle:hover:not(:disabled){background:#0b4842;border-color:#0b4842}
#ask{margin-left:auto;background:var(--qa-bg);color:var(--qa-ink);border-color:var(--qa-border);font-weight:600}
#ask:hover:not(:disabled){background:#f8ead5;border-color:var(--qa)}
#back{background:var(--claim-bg);color:var(--claim-ink);border-color:var(--claim);font-weight:600}
:is(button,input,textarea,summary):focus-visible{outline:3px solid var(--focus);outline-offset:2px;box-shadow:0 0 0 5px rgba(184,93,8,.2)}
input,textarea{width:100%}
input[type="search"]{min-height:42px;padding:9px 14px;background:var(--surface);border-color:var(--border-strong)}
.controls{margin:0 0 20px;padding:12px 16px;background:var(--surface);border:1px solid var(--border);border-radius:12px;gap:12px 16px}
#remaining{display:inline-block;min-width:128px;padding:7px 14px;border-radius:9px;background:var(--claim-bg);border:1.5px solid #9dc6c0;color:var(--claim-ink);font:700 32px/1.15 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-variant-numeric:tabular-nums;text-align:center}
#remaining::before{content:"本页剩余";display:block;font:600 11.5px/1.2 system-ui,"Microsoft YaHei",sans-serif;letter-spacing:.08em;color:var(--claim);margin-bottom:3px}
#remaining.over{background:var(--warn-bg);border-color:var(--warn-border);color:var(--warn)}
#remaining.over::before{content:"本页超时";color:var(--warn)}
#state{color:var(--muted);font-size:14.5px;flex:1 1 220px}
.slide{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.08fr);gap:26px;align-items:start}
.preview{margin:0;position:sticky;top:16px;background:var(--surface);border:1px solid var(--border);border-radius:12px;overflow:hidden}
.preview img{display:block;width:100%;height:auto;border-bottom:1px solid #dfe8e6}
.slide-meta{padding:10px 14px;font-size:14px;font-weight:600;color:#214046;background:var(--surface-soft);font-variant-numeric:tabular-nums;line-height:1.45}
.brief{min-width:0}
h2,h3{margin:0 0 10px;line-height:1.38}
.claim{padding:14px 16px;margin:0 0 12px;font-size:22px;font-weight:700;color:var(--claim-ink);background:var(--claim-bg);border:1px solid #bfd9d4;border-left:5px solid var(--claim);border-radius:10px}
.claim::before{content:"当前主张";display:block;font-size:12px;font-weight:700;letter-spacing:.08em;color:var(--claim);margin-bottom:4px}
.claim-empty{font-size:16.5px;font-weight:600;color:var(--muted);background:var(--surface-soft);border-style:dashed;border-color:#b7c9c6;border-left:5px dashed #7f9a96}
.claim-empty::before{color:var(--muted)}
.purpose{margin:0 0 12px;padding:9px 14px;background:var(--surface);border:1px solid var(--border);border-left:4px solid #5c7c87;border-radius:0 9px 9px 0;font-size:15px;line-height:1.6;color:#213d46;overflow-wrap:anywhere}
.purpose-label{display:inline-block;margin-right:8px;padding:1px 7px;border-radius:4px;background:#e8f0f2;color:#244b57;font-size:12.5px;font-weight:700;letter-spacing:.04em;vertical-align:baseline}
.question{margin:0 0 12px;padding:11px 15px;background:var(--qa-bg);border:1px solid #ebd2b2;border-left:4px solid var(--qa-border);border-radius:0 9px 9px 0;color:var(--qa-ink);font-size:16px;font-weight:600;line-height:1.55}
.question::before{content:"回应问题";display:block;font-size:12px;font-weight:700;letter-spacing:.08em;color:var(--qa);margin-bottom:3px}
.question:empty{display:none}
.evidence{margin:0 0 12px;padding:12px 16px;background:var(--surface);border:1px solid var(--border);border-left:4px solid var(--ev-border);border-radius:0 9px 9px 0}
.evidence-warn{background:var(--warn-bg);border-color:#e8b9ae;border-left-color:var(--warn)}
.evidence-warn p{margin:0}
blockquote{margin:0;padding:0;max-width:68ch;font-size:16.5px;line-height:1.74;color:var(--ink);white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word}
.evidence>blockquote::before{content:"核验原文";display:block;font-size:12px;font-weight:700;letter-spacing:.08em;color:var(--ev);margin-bottom:5px;white-space:normal}
.citation,small{display:block;color:var(--muted);font-size:13.5px;line-height:1.5;overflow-wrap:anywhere}
.citation{margin-top:10px;padding-top:8px;border-top:1px solid #e3ecea;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px}
.scope{margin:0 0 12px;padding:9px 13px;background:#eef5f4;border:1px solid #cde0dc;border-radius:8px;font-size:14.5px;line-height:1.6;font-weight:600;color:#144d46}
.scope::before{content:"适用边界：";font-weight:700;color:var(--claim)}
.scope:empty{display:none}
.sub-evidence{margin:16px 0 8px;font-size:15px;font-weight:700;color:var(--ev);letter-spacing:.03em}
.notes-box{margin-top:14px;background:var(--surface);border:1px solid var(--border);border-radius:10px}
summary{cursor:pointer;padding:11px 15px;font-weight:600;font-size:15px;color:#1d4e63;border-radius:9px}
summary:hover{background:var(--surface-soft)}
.notes-box[open] summary{border-bottom:1px solid #e2eae9;border-radius:9px 9px 0 0}
.note{margin:0;padding:12px 15px;max-width:68ch;white-space:pre-wrap;font-size:15.5px;line-height:1.72;color:var(--ink);overflow-wrap:anywhere}
.note:empty{display:none}
.warning,.over{color:var(--warn);font-weight:700}
#laps{margin-top:22px;padding:16px 18px;background:var(--surface);border:1px solid var(--border);border-radius:12px}
#laps h2{font-size:19px;margin-bottom:8px}
#laps textarea{margin-top:8px;font:13.5px/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;background:var(--surface-soft)}
#answers{margin-top:8px}
.qa-head{padding:12px 16px;background:var(--qa-bg);border:1px solid #e8cfa9;border-left:5px solid var(--qa-border);border-radius:10px;margin-bottom:12px}
.qa-head h2{margin:0;font-size:21px;color:var(--qa-ink)}
.qa-note{margin:0 0 12px;color:var(--muted);font-size:14.5px}
#count{margin:10px 0 14px;color:var(--muted);font-size:14px;font-weight:600}
.reserve{background:var(--surface);border:1px solid var(--border);border-left:4px solid var(--qa-border);border-radius:10px;padding:15px 18px;margin-bottom:14px}
.reserve-meta{display:inline-block;padding:2px 9px;margin-bottom:8px;border-radius:999px;background:var(--qa-bg);color:var(--qa);font-weight:600;font-size:12.5px}
.reserve-q{margin:0 0 12px;font-size:19px;line-height:1.42;color:var(--qa-ink)}
.reserve-q::before{content:"现场追问";display:block;font-size:12px;font-weight:700;letter-spacing:.08em;color:var(--qa);margin-bottom:3px}
[hidden]{display:none!important}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
@media(forced-colors:active){button[aria-current="true"],.claim,.purpose,.question,.evidence,.reserve,:is(button,input,textarea,summary):focus-visible{outline:2px solid Highlight;outline-offset:2px}}
@media(max-width:860px){
  body{padding:12px 14px 28px;font-size:15.5px}
  header{padding-bottom:12px;margin-bottom:14px}
  .title-block h1{font-size:20px}
  .talk-budget{font-size:13.5px;padding:5px 11px;white-space:normal}
  nav{padding:8px 10px;gap:8px}
  button{min-height:40px;padding:7px 12px;font-size:14.5px}
  #ask{margin-left:0}
  .controls{padding:10px 12px;gap:10px}
  #remaining{font-size:26px;min-width:108px;padding:6px 11px}
  #state{flex:1 1 100%;font-size:14px}
  .slide{grid-template-columns:1fr;gap:14px}
  .preview{position:static}
  .slide-meta{padding:8px 12px;font-size:13.5px}
  .claim{font-size:19px;padding:12px 13px}
  .claim-empty{font-size:15.5px}
  .purpose{font-size:14.5px;padding:8px 12px}
  .question{font-size:15px;padding:10px 12px}
  .evidence{padding:10px 12px}
  blockquote{font-size:15px;line-height:1.7}
  .citation{font-size:12px}
  .reserve{padding:13px 14px}
  .reserve-q{font-size:17.5px}
}
@page{margin:12mm}
@media print{
  body{max-width:none;padding:0;background:#fff;color:#111;font-size:10.5pt;line-height:1.55}
  nav,.controls,input,button,#count,#laps,#state,textarea{display:none!important}
  header{position:static;border-bottom:1.5pt solid #222;margin-bottom:12pt;padding-bottom:8pt}
  .talk-budget{border:1pt solid #666;background:#fff}
  #stage[hidden],#answers[hidden],.reserve[hidden]{display:block!important}
  .slide,.slide[hidden]{display:block!important;margin:0 0 16pt;padding-bottom:12pt;border-bottom:1pt solid #bfc9c8;break-inside:auto;page-break-inside:auto}
  .preview{position:static;max-width:125mm;margin:0 0 10pt;border:0.75pt solid #8a9b9e;overflow:visible;break-inside:avoid;page-break-inside:avoid}
  .preview img{max-height:90mm;width:auto;max-width:100%;margin:0 auto;object-fit:contain}
  .claim,.purpose,.question,.scope{break-inside:avoid;page-break-inside:avoid}
  .claim{font-size:13pt;background:#f4f8f7;border:0.75pt solid #6c8f8a;border-left:3.5pt solid #164944;padding:8pt 10pt}
  .claim-empty{font-size:11pt;color:#444;background:#f8f9fa;border-style:dashed;border-color:#7f9290;border-left:3.5pt dashed #667b78}
  .purpose{font-size:10.5pt;background:#f7f9fa;border:0.75pt solid #8fa3a0;border-left:3pt solid #4c6770;padding:6pt 10pt}
  .purpose-label{background:#e9eff1;color:#1f3d47;border:0.5pt solid #8fa3a0}
  .question{font-size:11pt;background:#fbf7f0;border:0.75pt solid #9c7a4e;border-left:3.5pt solid #8a5212;padding:7pt 10pt}
  .evidence{overflow:visible;border:0.75pt solid #8fa3a0;border-left:3pt solid #265f58;padding:8pt 10pt;break-inside:auto}
  blockquote{max-width:none;font-size:10.5pt;line-height:1.55}
  .citation,small{font-size:9pt}
  .notes-box{border:0.75pt solid #8fa3a0;overflow:visible;break-inside:auto}
  .note{max-width:none;font-size:10pt;line-height:1.55}
  h1,h2,h3,summary{break-after:avoid;page-break-after:avoid}
  #answers{break-before:page;page-break-before:always}
  .qa-head{background:#fbf7f0;border:0.75pt solid #9c7a4e;border-left:3.5pt solid #8a5212;padding:8pt 10pt}
  .reserve{border:0.75pt solid #8fa3a0;border-left:3pt solid #8a5212;padding:10pt 12pt;margin:10pt 0;overflow:visible;break-inside:auto}
  .reserve-q{font-size:12pt}
}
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
