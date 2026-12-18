"""Render a review-only comparison from changes.json, never from the old raw result page."""
from html import escape
from decimal import Decimal
from pathlib import Path

def esc(x):
    return escape(str(x),quote=True)
def short(x):
    x=str(x)
    return esc(x if len(x)<24 else x[:19]+"…")
def badges(values):
    return " ".join('<span class="tag">'+esc(x)+'</span>' for x in values) or "—"
def figures(r,buttons=None):
    out=[]
    for t in r.get("recalculations",[]):
        q=t["question"]
        label=esc(q)
        if buttons and q in buttons:
            label=f'<button class="action" data-q="{buttons[q]}">{label} ↗</button>'
        mode="按组重筛" if t["scope"]=="group" else "固定条件"
        title=f'<div class="between"><b>{label}</b><span class="meta">{mode}</span></div>'
        if t["status"]!="provisional":
            out.append(f'<section class="tile">{title}<h3 class="pause">停止试算</h3><p>{esc(t["reason"])}</p></section>')
            continue
        x,y=Decimal(str(t["original"])),Decimal(str(t["estimate"]))
        delta=y-x
        flag="数值变化" if delta else ("记录变化" if t["membership_changed"] else "数值不变")
        tint=" waiting" if delta or t["membership_changed"] else ""
        caption="差值 "+format(delta,"+f") if delta else ("检查原并列项或样本数" if t["membership_changed"] else "按原精度比较")
        out.append(f'<section class="tile">{title}<div class="shift7"><span>{x}</span> → <strong>{esc(t["display"])}</strong> {esc(t["unit"])}</div>'
                   f'<span class="tag{tint}">{flag}</span> <small>{esc(caption)}</small></section>')
    return '<div class="summary7">'+"".join(out)+'</div>' if out else ""
def details(r):
    lines=[]
    for t in r.get("recalculations",[]):
        if not t.get("observations"):continue
        for item in t["observations"]:
            text=f'<b>{esc(t["question"])}　{esc(item["column"])}</b>　<span class="num">{short(item["old"])} → {short(item["new"])}</span>'
            info='，'.join(esc(k)+' = '+esc(v) for k,v in item["selector"].items())
            below=f'<p>{info}　入选 {item["old_count"]} → {item["new_count"]} 条</p>'
            if item["old_winners"] or item["new_winners"]:
                below+=f'<p>极值记录　{badges(item["old_winners"])} → {badges(item["new_winners"])}</p>'
            if item.get("keys_changed"):below+='<p>唯一编号集合变化</p>'
            below+=f'<div class="meta">{esc(item["source"])}　位置 {esc(", ".join(map(str,item["locations"])))}</div>'
            lines.append('<div class="obs7">'+text+below+'</div>')
    return "".join(lines)
def body(r,buttons=None):
    n=len(r["review"]); m=r["questions_compared"]
    report=f'<div class="meta">案例 {esc(r["case_id"])}　共 {m} 题，建议复核 {n} 题</div>'
    report+=figures(r,buttons)
    if r.get("caution"):report+='<div class="alert">'+esc(r["caution"])+'</div>'
    detail=details(r)
    if detail:report+='<h2>取数变化</h2>'+detail
    report+='<h2>需复查的问题</h2>'
    if not n:report+='<p>未发现与已记录来源直接相关的变化。</p>'
    for item in r["review"]:
        q=item["question"]
        label=esc(q)
        if buttons and q in buttons:label=f'<button class="action" data-q="{buttons[q]}">{label} ↗</button>'
        report+='<div class="part"><b>'+label+'</b><div>'+'<br>'.join(map(esc,item["reasons"]))+'</div></div>'
    if r["newly_matched"]:report+='<p>原缺件找到同摘要实物　'+badges(r["newly_matched"])+'</p>'
    if r["restricted_old_count"]:report+='<p>部分原来源当前受限，内部位置已省略。</p>'
    if r["changes"]:
        report+='<h2>输入差异</h2>'
        for row in r["changes"]:
            key={"added":"新增","modified":"修改","removed":"缺失"}[row["change"]]
            report+='<div class="obs7"><b>'+key+'　'+esc(row["path"])+'</b>'
            if row["same_bytes_elsewhere"]:report+='<p>同摘要副本　'+esc("、".join(row["same_bytes_elsewhere"]))+'</p>'
            report+='<details><summary>核对完整 SHA-256</summary><code>'+esc(row["old_sha"] or "—")+'<br>→ '+esc(row["new_sha"] or "—")+'</code></details></div>'
    return report+'<p class="foot">'+esc(r["limit"])+'</p>'
CSS="""
.summary7{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr));gap:12px;margin:16px 0}
.summary7 .tile{background:#f4f8f6;border-color:#dce6de;border-radius:10px}
.shift7{display:flex;align-items:baseline;gap:10px;padding:10px 0;font-family:Consolas,monospace;color:#607773;flex-wrap:wrap}
.shift7 span{font-size:18px}.shift7 strong{color:var(--sea);font-size:26px}
.waiting{background:#fbeacc;color:#88500b}.summary7 small{color:#5a6b70;margin-left:4px}
.obs7{padding:9px 0;border-bottom:1px solid #dfe6e2;overflow-wrap:anywhere;line-height:1.9}
.obs7 p{font-size:13px}.obs7 summary{font-size:12px;color:var(--sea)}.obs7 code{font-size:12px}
.obs7 .tag{padding:1px 5px}.panel7 h2{margin:22px 0 2px}.panel7 h3.pause{margin:14px 0 7px;color:var(--amber)}
.panel7 .alert{font-size:13px;line-height:1.75}.panel7 .part{overflow-wrap:anywhere}
"""
def render_change(data):
    from reader import PAGE
    style=PAGE.split("<style>",1)[1].split("</style>",1)[0]
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
            '<title>资料变动复核</title><style>'+style+CSS+'</style></head><body>'
            '<div class="top"><div class="bar"><strong>证据手册　资料变动复核</strong></div></div>'
            '<div class="shell"><main class="card panel7"><h1>复查清单</h1>'+body(data)+'</main></div></body></html>')
