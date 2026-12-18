"""Generate a self-contained offline review page from the delivery. No raw input files embedded."""
import json
from collections import Counter

def render(v, result, rows, warnings):
    asked, entries = v._answers(result)
    items=[]
    seen=set()
    for position,(where,a) in enumerate(entries,1):
        key=next((str(a[k]) for k in ("question_id","qid","id") if a.get(k) is not None),str(position))
        refs=[i for i,r in enumerate(rows) if r["where"].startswith(where+".")]
        seen.update(refs)
        trace=[tr for tr in v._traces if "%s[%s]"%tuple(tr["answer_at"][:2])==where]
        items.append(dict(id=key,question=asked.get(key) or a.get("question") or "问题 "+key,
                          status=a.get("status",""),value=a.get("value",a.get("answer")),missing=a.get("missing") or a.get("note"),
                          claims=[c.get("text",c.get("claim","")) if isinstance(c,dict) else str(c)
                                  for c in (a["claims"] if isinstance(a.get("claims"),list) else [])],
                          refs=refs,trace=trace))
    rest=[n for n in range(len(rows)) if n not in seen]
    if rest:
        items.append(dict(id="·",question="其他证据",status="",value=None,missing=None,claims=[],refs=rest,trace=[]))
    dataset=dict(case=v.case.get("case_id",""),status=result.get("status",""),items=items,
         references=[{k:r.get(k) for k in ("path","line","position","doc_id","version_status","quote","role","sha256","reason","claim_index","encoding")} for r in rows],
         warnings=[*warnings,*getattr(v,"_warnings",[])],uncertainties=result.get("uncertainties") or [],
         skipped=[s["path"] for s in v.skipped],unrecovered=[s["target"] for s in v.unrecovered],
         errors=[e["path"] for e in v.errors], searches=v.searches,registry=v.registry,
         totals=[len(v.files),len(v.duplicates()),len(v.recovered),len(v._traces)])
    raw=json.dumps(dataset,ensure_ascii=False,separators=(",",":"),default=str)
    raw=raw.replace("&",r"\u0026").replace("<",r"\u003c").replace(">",r"\u003e")
    return PAGE.replace("<!--DATA-->",raw)

PAGE = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>科研证据手册 · Evidence Vault</title>
<style>
:root{--ink:#192e35;--faint:#5b6c72;--line:#d9e1de;--sea:#08695c;--mint:#e5f4ed;--sand:#fbf0db;--amber:#8b5115}
*{box-sizing:border-box}body{background:#f4f6f4;color:var(--ink);font:14px/1.65 "Microsoft YaHei",system-ui,sans-serif;margin:0}button,input{font:inherit;color:inherit}button{cursor:pointer;border:none;background:transparent;padding:0;text-align:left}button:hover{color:var(--sea)}:focus-visible{outline:3px solid #2b9684;outline-offset:3px}button,summary{touch-action:manipulation}button,section,article,aside,main,div{min-width:0}pre,code,kbd,.num{font-family:Consolas,"Courier New",monospace}h1,h2,h3,p,pre{margin:0}p,h1,h2,h3,pre,code,summary,button,.wrap{overflow-wrap:anywhere}
.top{background:#112e35;color:#fff}.bar{max-width:1310px;margin:auto;padding:17px 34px;display:flex;align-items:center;gap:13px}.logo{display:grid;place-items:center;width:37px;height:38px;background:#c7ebda;border-radius:9px;color:#104d48}.bar strong{font-size:17px;letter-spacing:.08em}.sub{letter-spacing:.19em;font-size:10px;color:#b8cecc;line-height:1.2}.case{margin-left:auto;color:#cae6e0;font-size:13px}.bar button{border:1px solid #527076;border-radius:7px;padding:5px 12px;font-size:13px}.bar button:hover{background:#27454d;color:white}
.shell{max-width:1310px;margin:auto;padding:20px 34px 36px}.nav{display:flex;align-items:center;gap:28px;margin:0 0 20px;border-bottom:1px solid #cdd7d3}.nav button{font-weight:600;color:#51666b;padding:4px 0 12px;border-bottom:3px solid transparent}.nav button.on{color:var(--sea);border-color:var(--sea)}.stats{margin-left:auto;font-size:13px;color:var(--faint);padding-bottom:8px}
.layout{display:grid;grid-template-columns:minmax(258px,30%) minmax(0,1fr);gap:22px;align-items:start}.side,.card{background:white;border:1px solid var(--line);border-radius:13px}.side{position:sticky;top:15px;max-height:calc(100vh - 30px);display:flex;flex-direction:column;overflow:hidden}.find{padding:16px 16px 10px;border-bottom:1px solid var(--line)}.find input{background:#f7f9f8;border:1px solid var(--line);border-radius:7px;padding:8px 11px;width:100%;font-size:13px}.filters{display:flex;gap:4px;margin-top:11px}.filters button{font-size:12px;padding:4px 9px;border-radius:5px;color:var(--faint)}.filters .on{background:var(--mint);color:var(--sea);font-weight:bold}.list{overflow:auto;scrollbar-width:thin}.qrow{display:flex;align-items:flex-start;width:100%;gap:11px;padding:13px 16px;border-bottom:1px solid #edf0ee;border-left:3px solid transparent}.qrow:last-child{border-bottom:none}.qrow:hover{background:#f6faf8}.qrow.on{background:#eaf5f0;border-left-color:var(--sea)}.qrow .num{font-size:12px;margin-top:2px;color:var(--sea)}.qrow .body{flex:1;min-width:0}.qrow b{font-size:13px;line-height:1.6;font-weight:500;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.qrow small{display:block;margin-top:4px;color:var(--faint);font-size:12px}.qrow small.wait{color:var(--amber)}.qrow.on b{font-weight:700}
.card{padding:24px 28px;margin-bottom:16px}.meta,.between{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.between{justify-content:space-between}.meta{color:var(--faint);font-size:12px}.tag{color:var(--sea);background:var(--mint);border-radius:5px;font-size:12px;padding:3px 8px;font-weight:600;display:inline-block}.tag.wait{background:var(--sand);color:var(--amber)}h1{font-size:clamp(19px,2vw,24px);line-height:1.52;margin:12px 0 16px;letter-spacing:.01em}h2{font-size:17px;margin:0 0 13px}h3{font-size:15px;margin:0 0 9px}.answer{display:flex;align-items:center;gap:18px;flex-wrap:wrap;padding-top:15px;border-top:1px solid var(--line)}.answer strong{color:var(--sea);font-size:29px;line-height:1.35;font-family:Consolas,"Microsoft YaHei",sans-serif}.answer .meta{margin-left:auto}.alert{border-left:3px solid #cf9851;background:#fdf7eb;padding:12px 16px;line-height:1.85;white-space:pre-wrap}.claim{font-size:15px;line-height:1.8;margin:0 0 12px}.claim+.claim{margin-top:16px}.source{border:1px solid var(--line);border-radius:8px;margin-top:10px;overflow:hidden}.source header{padding:9px 14px;background:#f4f7f6;display:flex;align-items:center;gap:9px;flex-wrap:wrap}.source header button,.action{font-weight:bold;color:var(--sea);font-size:13px}.source header button:hover,.action:hover{text-decoration:underline}.quote{display:grid;grid-template-columns:60px 1fr;padding:9px 11px;border-top:1px solid #edf1ef;align-items:start;gap:7px}.quote code{color:var(--faint);font-size:12px;line-height:2}.quote pre{white-space:pre-wrap;tab-size:4;font-size:14px;line-height:1.8}.why{color:var(--amber);font-size:13px;padding:6px 14px;background:#fffaf2}.source details{font-size:12px;color:var(--faint);padding:6px 14px;background:#fafbfb}.source summary,summary{cursor:pointer}.source details code{display:block}.muted{color:var(--faint)}.divider{height:1px;background:var(--line);margin:19px 0}.formula{background:#153a40;color:#effbf5;padding:13px 16px;border-radius:8px;margin:6px 0 10px;white-space:pre-wrap;font-size:15px}.part{display:grid;grid-template-columns:120px 1fr;gap:14px;padding:8px 0;border-bottom:1px solid var(--line);font-size:13px}.part b{color:var(--sea)}.part small{font-size:12px;color:var(--faint)}.empty{color:var(--faint);padding:20px}.back{margin:0 0 12px}.sourcegrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(290px,100%),1fr));gap:12px}.tile{border:1px solid var(--line);border-radius:8px;padding:14px}.tile p{font-size:13px}.tile .tag{margin:4px 2px 0 0}.rowlink{color:var(--sea);border-bottom:1px solid var(--line);padding:11px 0;width:100%}.foot{font-size:12px;color:var(--faint);padding:10px 0 0}.counts{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:14px}.counts div{background:#f0f6f3;border-radius:8px;padding:12px}.counts b{font-size:22px;display:block}.counts small{color:var(--faint)}.break{white-space:pre-wrap}.muted code{font-size:12px}
@media(max-width:800px){.shell{padding:14px 13px}.bar{padding:13px;gap:9px}.case{font-size:11px;max-width:30%;overflow-wrap:anywhere}.nav{gap:21px;margin-bottom:12px}.stats{display:none}.card{padding:17px}.layout{display:block}.side{position:relative;top:0;max-height:222px;margin-bottom:12px}.find{padding:10px}.filters{margin-top:6px}.qrow{padding:7px 12px}.answer .meta{margin-left:0}.quote{grid-template-columns:41px 1fr}.part{grid-template-columns:86px 1fr}.bar button{font-size:12px;padding:4px 7px}.counts{grid-template-columns:repeat(2,1fr)}}
@media print{body,.top{background:white;color:black}.nav,.side,.bar button,.back,.foot{display:none}.layout{display:block}.card{border:none;padding:8px}.source{break-inside:avoid}.formula,.case,.sub{background:white;color:black}.shell{padding:0}.paper{break-before:page}.paper:first-child{break-before:avoid}}
</style></head><body>
<header class="top"><div class="bar"><span class="logo"><svg viewBox="0 0 30 30" width="27" height="27" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round"><path d="M4 6l11 4 11-4v17l-11 3-11-3zM15 10v16M8 3l7 3 7-3M8 13l4 1M8 17l4 1M18 14l5-1M18 18l5-1"/></svg></span><div><strong>科研证据手册</strong><div class="sub">EVIDENCE VAULT</div></div><div id="case" class="case num"></div><button id="print">打印全部</button></div></header>
<div class="shell"><nav class="nav"><button data-tab="qa">逐题查证</button><button data-tab="source">来源反查</button><button data-tab="log">核查记录</button><span class="stats" id="stats"></span></nav>
<div id="layout" class="layout"><aside class="side" id="side"><div class="find"><input type="search" id="search" aria-label="检索问题、答案或原文" placeholder="搜索问题、答案、文件或原文"><div class="filters" id="filters"></div></div><div id="list" class="list"></div></aside><main id="body"></main></div>
<div class="foot">本页依据交付记录生成。引用可定位仍需核对语义、单位和生效条件。请仅在授权范围内传阅。</div></div>
<noscript>请启用浏览器本地脚本，或打开同目录的 qa_report.md。</noscript>
<script type="application/json" id="data"><!--DATA--></script>
<script>
'use strict';
const D=JSON.parse(document.getElementById('data').textContent), Q=D.items, R=D.references;
const el=id=>document.getElementById(id),str=x=>x==null?'':typeof x==='string'?x:JSON.stringify(x);
const e=x=>str(x).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const status=x=>({answered:'已作答',conflict:'证据冲突',insufficient:'证据不足',restricted:'权限受限',unreadable:'无法读取',pending_review:'待审',current:'现行',superseded:'已替换',partial:'部分完成',complete:'已完成',completed:'已完成'})[x]||x||'未标注';
const pending=q=>!['answered','complete','completed','ok','success'].includes(q.status);
const tag=(t,w=false)=>'<span class="tag '+(w?'wait':'')+'">'+e(t)+'</span>';
const label=i=>'Q'+String(i+1).padStart(2,'0'), line=(t)=>'<p class="wrap">'+e(t)+'</p>';
const paths=[...new Set(R.map(r=>r.path))], empty=t=>'<div class="empty">'+e(t)+'</div>';
let tab='qa',filter=0,selected=0,chosen=-1;
const collect=q=>q.refs.map(n=>R[n]);
el('case').textContent=str(D.case);
el('stats').textContent=Q.length+' 项  ·  '+R.length+' 处引用  ·  '+Q.filter(pending).length+' 项待核实';
function groups(rows){
 const map=new Map();
 for(const r of rows){const k=JSON.stringify([r.path,r.doc_id,r.version_status]);if(!map.has(k))map.set(k,[]);map.get(k).push(r)}
 return Array.from(map.values(),group=>{
   const r=group[0], id=paths.indexOf(r.path);
   return '<section class="source"><header><button data-source="'+id+'" title="查看此来源关联的所有问题">'+e(r.path)+' ↗</button>'+
    (r.doc_id!=null?tag(r.doc_id):'')+(r.version_status?tag(status(r.version_status),r.version_status!=='current'):'')+'</header>'+
    group.map(c=>'<div class="quote"><code>L'+e(c.line)+'</code><div>'+
    (c.position&&c.position!=='第 '+c.line+' 行'?'<div class="meta">'+e(c.position)+'</div>':'')+
    '<pre>'+e(c.quote)+'</pre></div></div>'+(c.reason?'<p class="why">'+e(c.reason)+'</p>':'')).join('')+
    '<details><summary>'+e(r.encoding)+' · SHA-256　'+e(r.sha256.slice(0,12))+'…</summary><code>'+e(r.sha256)+'</code></details></section>'
 }).join('')
}
function metrics(x){
 const d=x.details;if(!d||!x.metric)return '';
 if(x.tables)return '<div class="meta">'+e('左表 '+d.left+' 行，右表 '+d.right+' 行，命中范围 '+d.n+' 行')+'</div><details><summary>对照原表与匹配范围</summary>'+x.tables.map(t=>line((t.doc_id||t.path)+' '+(t.sheet||'')+'　'+(t.runs?'限定 '+JSON.stringify(t.runs):'全表'))).join('')+line('选中 '+JSON.stringify(d.used))+'<code>'+e(d.population)+'</code></details>';
 let notes=['纳入 '+d.n+' 条','缺测剔除 '+d.missing_count,'未达门槛 '+d.low_count,'重复剔除 '+d.duplicate_count];
 if(d.groups!==null)notes.push('保留 '+d.groups+'/'+d.seen_groups+' 组');
 if(d.pairs!=null)notes.push('相邻对 '+d.pairs+'，断点 '+d.gaps);
 const strings=a=>(a||[]).map(([i,j])=>i===j?i:i+'–'+j).join('，')||'无';
 let html='<div class="meta">'+e(notes.join(' · '))+'</div>';
 if(d.alternative_label)html+='<div class="alert">改用'+e(d.alternative_label)+'，该项为 '+e(d.alternative??'无法定义')+'。仅对比此操作数，不改主结果。</div>';
 if(d.stricter_groups!=null)html+=line('若每组最少记录数加一，保留 '+d.stricter_groups+' 组，均值 '+(d.stricter_value??'无法定义'));
 return html+'<details><summary>核对样本范围与摘要</summary>'+
 [['入选行',d.used],['缺测行',d.missing],['不足门槛',d.below],['全行去重',d.duplicates]].map(([label,rs])=>line(label+'　'+strings(rs))).join('')+
 (d.first_break?line('首处断点　L'+d.first_break.join(' → L')):'')+
 '<code>'+e(d.population)+'</code></details>';
}
function view(q,i){
 const rows=collect(q),pos=rows.filter(r=>r.role==='support'),neg=rows.filter(r=>r.role==='rejected');
 let html='<article class="card"><div class="between"><span class="meta">问题 '+e(q.id)+'</span>'+tag(status(q.status),pending(q))+'</div><h1>'+e(q.question)+'</h1>'+
 '<div class="answer"><strong>'+e(q.value==null?'暂无法确定':q.value)+'</strong><span class="meta">'+pos.length+' 条支持　'+neg.length+' 条排除　'+new Set(rows.map(r=>r.path)).size+' 个来源</span></div>'+
 (q.missing?'<div class="alert">'+e(q.missing)+'</div>':'')+'</article>';
 for(const tr of q.trace){
  html+='<article class="card"><h2>从原始读数复算</h2><pre class="formula">'+e(q.claims[tr.claim_at[3]])+'</pre>'+
  Object.entries(tr.parts).map(([name,x])=>'<div class="part"><b>'+e(name)+' ≈ '+e(x.raw)+'</b><div class="wrap">'+e(x.column||x.quote)+'　'+e(Object.entries(x.selector||{}).map(([k,v])=>k+' '+v).join(' · '))+'<br><small>'+e(x.path)+'　L'+e(x.lines.join(', '))+'</small>'+metrics(x)+'</div></div>').join('')+'</article>'
 }
 if(q.claims.length||pos.length){
  html+='<article class="card"><h2>论断与原文</h2>';
  q.claims.forEach((t,j)=>{const rr=pos.filter(r=>r.claim_index===j);html+=(j?'<div class="divider"></div>':'')+'<p class="claim">'+e(t)+'</p>'+(rr.length?groups(rr):'<div class="alert">这条论断没有可定位的支持引文。</div>')});
  html+=groups(pos.filter(r=>r.claim_index==null))+'</article>'
 }
 if(neg.length)html+='<article class="card"><h2>排除的证据</h2>'+groups(neg)+'</article>';
 return html
}
function sourceView(){
 if(chosen>=0){
  const p=paths[chosen],r=R.find(x=>x.path===p),same=R.filter(x=>x.sha256===r.sha256);
  return '<article class="card"><button class="action back" data-tab="source">← 全部来源</button><h2>'+e(p)+'</h2><div class="muted wrap"><code>SHA-256 '+e(r.sha256)+'</code></div><p>以下问题引用了这份内容或字节相同的副本。文件变化时请逐题复核。</p>'+
  Q.map((q,i)=>{const refs=collect(q).filter(x=>x.sha256===r.sha256);return refs.length?'<button class="rowlink" data-q="'+i+'">'+e(q.id)+'　'+e(q.question)+'</button>'+groups(refs):''}).join('')+'</article>'
 }
 return '<article class="card"><h2>按引用来源查问题</h2><div class="sourcegrid">'+paths.map((p,i)=>{
   const same=R.filter(x=>x.path===p), r=same[0];
   return '<button class="tile" data-source="'+i+'"><b>'+e(p)+'</b><p class="muted">'+e(r.doc_id)+'　'+same.length+' 处引用</p>'+
   Q.map((q,j)=>collect(q).some(x=>x.path===p)?tag(q.id,pending(q)):'').join('')+'</button>'
 }).join('')+'</div></article><article class="card"><h2>登记版本与副本</h2>'+Object.entries(D.registry).map(([k,r])=>'<div class="part"><b>'+e(k)+'　'+tag(status(r.status),r.status!=='current')+'</b><div class="wrap">'+(r.paths.map(e).join('<br>')||'无匹配实物')+'<br><small>'+e(r.sha256)+'</small></div></div>').join('')+'</article>'
}
function journal(){
 let out='<article class="card"><h2>交付状态　'+tag(status(D.status),D.status==='partial')+'</h2><div class="counts">'+['资料路径','副本组','恢复件','复算式'].map((s,i)=>'<div><b>'+D.totals[i]+'</b><small>'+s+'</small></div>').join('')+'</div>';
 for(const [title,values] of [['核对提醒',D.warnings],['未决事项',D.uncertainties],['未恢复',D.unrecovered],['按权限跳过',D.skipped],['读取错误',D.errors]]){
   const a=Array.isArray(values)?values:[values];if(a.length)out+='<div class="divider"></div><h3>'+title+'</h3>'+a.map(line).join('')
 }
 return out+'</article><article class="card"><h2>检索记录</h2>'+D.searches.map(r=>'<div class="part"><b>'+e(r.terms.join(r.mode==='any'?' / ':' + '))+'</b><div>'+e(r.texts_searched)+' 份可读文本，'+e(r.hits)+' 行命中<br><small>'+e(r.unreadable.length)+' 个无法解码，'+e(r.not_opened.length)+' 处未打开</small></div></div>').join('')+
 '<p class="muted">命中只表示文本中出现检索词，仍须判断内容是否支持结论。</p></article><article class="card"><h2>独立复核</h2><p>在原始交付目录运行，替换输入目录为同一份授权资料的实际位置。</p><pre class="formula">python3 _vault/verify.py --input /input</pre><p class="muted">仅持有此页时可阅读引用。完整复核还需原始资料、结果和证据包。</p></article>'
}
function render(){
 document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.dataset.tab===tab));
 el('side').style.display=tab==='qa'?'':'none'; el('layout').style.display=tab==='qa'?'':'block';
 if(tab!=='qa'){el('body').innerHTML=tab==='source'?sourceView():journal();return}
 const query=el('search').value.trim().toLowerCase();
 const ids=Q.map((q,i)=>i).filter(i=>{const q=Q[i];return (filter===0||filter===1&&pending(q)||filter===2&&q.trace.length)&&
   (!query||JSON.stringify([q,collect(q)]).toLowerCase().includes(query))});
 if(!ids.includes(selected))selected=ids[0];
 el('filters').innerHTML=['全部 '+Q.length,'待核实 '+Q.filter(pending).length,'含算式 '+Q.filter(q=>q.trace.length).length].map((s,i)=>'<button data-filter="'+i+'" class="'+(filter===i?'on':'')+'">'+s+'</button>').join('');
 el('list').innerHTML=ids.map(i=>{const q=Q[i];return '<button data-q="'+i+'" class="qrow '+(i===selected?'on':'')+'"><span class="num">'+e(q.id)+'</span><span class="body"><b>'+e(q.question)+'</b><small class="'+(pending(q)?'wait':'')+'">'+e(status(q.status))+(q.value==null?'':'　'+e(q.value))+'</small></span></button>'}).join('')||empty('无匹配问题');
 el('body').innerHTML=selected==null?empty('没有可显示的问题，可查看来源与核查记录。'):view(Q[selected],selected)
}
document.addEventListener('click',ev=>{
 const b=ev.target.closest('button');if(!b||b.id==='print')return;
 const d=b.dataset;
 if('tab' in d){tab=d.tab;chosen=-1}
 if('source' in d){tab='source';chosen=Number(d.source)}
 if('filter' in d){filter=Number(d.filter)}
 if('q' in d){if(tab!=='qa'){el('search').value='';filter=0}tab='qa';selected=Number(d.q)}
 render();window.scrollTo(0,0);
});
el('search').addEventListener('input',render);
el('print').onclick=()=>window.print();
window.addEventListener('beforeprint',()=>{el('body').innerHTML=Q.map((q,i)=>'<div class="paper">'+view(q,i)+'</div>').join('')+journal()});
window.addEventListener('afterprint',render);
render();
</script></body></html>'''
