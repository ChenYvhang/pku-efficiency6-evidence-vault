"""Check a completed snapshot against a new authorized tree without editing either."""
from pathlib import Path
import json,tempfile
from decimal import Decimal
import calctrace
from vault import _atomic,_path,_scope,_under,need,sha,save

def previous(out):
    out=Path(out).resolve(strict=True)
    def read(name):
        p=_path(out,name)
        need(p.is_file(),f"缺少 {name}")
        return json.loads(p.read_text(encoding="utf8"))
    hashes=read("_vault/checksums.json")
    names=["result.json","_vault/manifest.json","_vault/citations.json","_vault/audit.json"]
    for p in names:
        need(sha(_path(out,p))==hashes.get(p),f"旧交付已变化，请先核对 {p}")
    result,manifest,ev,audit=map(read,names)
    need(manifest.get("closed_by")=="finish" and audit.get("complete") is True,"原交付未完成工具核查")
    need(result.get("case_id")==manifest.get("case_id")==ev.get("case_id"),"原交付案例编号不一致")
    return result,manifest,ev

def compare(cls,old,src,work,manual=None,recalculate=False):
    roots=[Path(p).resolve() for p in (old,src,work)]
    need(len(set(roots))==3 and all(a not in b.parents for a in roots for b in roots),"原交付、新输入和工作区应分别放置")
    old,src,work=roots
    result,manifest,ev=previous(old)
    oldscope=manifest["scope"]
    need((src/"case.json").is_file() and not (src/"case.json").is_symlink(),"新输入缺少可核对的 case.json")
    from vault import read,scope
    case=read(src/"case.json")
    need(isinstance(case,dict) and case.get("case_id") is not None and case.get("case_id")==manifest.get("case_id"),
         "请使用同一 case_id 的新输入")
    auto=scope(src,case)
    if oldscope["only"]:
        need(set(auto["roots"])==set(oldscope["only"]),"资料根发生变化，请确认新的授权范围后重新建库")
    denied=sorted(set(oldscope["skip"]) | set(auto["skip"]) | {_scope(s) for s in (manual or [])})
    with tempfile.TemporaryDirectory() as d:
        # No writes in either snapshot. Missing previously allowed material should be reported, not guessed.
        now=cls(src,Path(d)/"o",Path(d)/"w",skip=denied or manual)
        return report(now,result,manifest,ev,work,recalculate)

def trial_values(v,result,ev,changed,admin):
    """Counterfactual only. Never promote changed bytes to registered evidence."""
    out=[]
    for trace in ev.get("calculations",[]):
        fields=trace["parts"]
        affected=[k for k,p in fields.items() if p["path"] in changed]
        if not affected:continue
        key,i,value=trace["answer_at"]
        answer=result[key][i]
        q=next((answer[k] for k in ("question_id","qid","id") if k in answer),f"{key}[{i}]")
        row=dict(question=q,variables=affected,
                 scope="group" if any(p.get("op") for p in fields.values()) else "fixed")
        out.append(row)
        if trace.get("kind")=="metric":
            row.update(status="blocked",reason="原始样本已改变，请用新快照重建筛选范围、时间配对和分组，再执行统计")
            continue
        if any(_under(p["path"],v.skip) for p in fields.values()):
            row.update(status="blocked",reason="包含受限来源，未重读或显示变量")
            continue
        if admin:
            row.update(status="blocked",reason="工单或依据有变，请先确认公式与版本")
            continue
        if any(p["path"] not in v.files and p["path"] not in v.controls for p in fields.values()):
            row.update(status="blocked",reason="原路径缺失，不自动替换或选择副本")
            continue
        try:
            raw={k:p["raw"] for k,p in fields.items()}
            def recompute():
                if any("quantity" in p for p in fields.values()):
                    parts={k:dict(p,raw=raw[k]) for k,p in fields.items()}
                    return calctrace.measured(trace["expr"],parts,trace["unit"],trace["places"])
                return calctrace.compute(trace["expr"],raw,trace["places"])
            old,_=recompute()
            need(Decimal(str(old))==Decimal(str(answer[value])),"旧答案与算式不一致")
            details=[]
            for var in affected:
                part=fields[var]
                need("column" in part,"原文操作数已变化，不按行号猜新数值")
                p=part["path"]
                x,lines,info=calctrace.observation(v.lines(p),part)
                if "quantity" in part:
                    need("unit_column" in part,"原表已改变，须重新确认声明的单位")
                    u,loc=calctrace.get_cell(v.lines(p),part["selector"],part["unit_column"],part["delimiter"])
                    need(loc==lines and u==part["quantity"],"单位或位置变动，请重新确认")
                raw[var]=x
                details.append(dict(name=var,source=p,column=part["column"],selector=part["selector"],
                                    old=part["raw"],new=x,old_winners=part.get("winners",[]),
                                    new_winners=info.get("winners",[]),old_count=part.get("count",1),
                                    new_count=info.get("count",1),locations=lines,
                                    population_changed=info.get("population")!=part.get("population"),
                                    keys_changed=(part["members_sha256"]!=info.get("members_sha256")
                                                  if "members_sha256" in part else None),
                                    prior_sha256=part["sha256"],observed_sha256=v._sha(p)))
            val,printed=recompute()
            row.update(status="provisional",original=old,estimate=val,display=printed,unit=trace.get("unit",""),
                       formula=trace["expr"],value_changed=val!=old,observations=details,
                       membership_changed=any(d["keys_changed"] or d["old_winners"]!=d["new_winners"]
                                              or d["old_count"]!=d["new_count"] for d in details))
        except (ValueError,ArithmeticError,UnicodeError,OSError) as exc:
            row.update(status="blocked",reason=str(exc)[:250])
    return out

def report(v,result,manifest,ev,work,recalculate=False):
    old={x["path"]:x["sha256"] for x in manifest["inputs"]+manifest["controls"]}
    new={p:r["sha256"] for p,r in {**v.controls,**v.files}.items()}
    restricted=lambda p:_under(p,v.skip)
    controls={x["path"] for x in manifest["controls"]}|set(v.controls)
    changed={p for p in old.keys()|new.keys() if old.get(p)!=new.get(p)}
    touched=bool(changed & controls)
    gaps=[d for d,r in ev.get("registry",{}).items() if not r.get("paths") and v.find(r["sha256"])]
    # Additional sources can qualify a previously negative answer even if no positive source changed.
    novel={new[p] for p in changed if p in new} - set(old.values())
    lookup={h:v.find(h) for h in set(old.values())}
    rows=[]
    for p in sorted(changed):
        if restricted(p):continue
        kind="added" if p not in old else "removed" if p not in new else "modified"
        rows.append(dict(path=p,change=kind,old_sha=old.get(p),new_sha=new.get(p),
                         same_bytes_elsewhere=lookup.get(old.get(p),[])[:10]))
    _,answers=v._answers(result)
    review=[]
    for prefix,a in answers:
        q=next((a[k] for k in ("question_id","qid","id") if k in a),prefix)
        why=[]
        if touched:why.append("工单或管理依据变化，重新核对权限、问题与版本")
        if v.errors:why.append("新快照存在读取错误，范围可能不完整")
        if (novel or gaps) and a.get("status") not in ("answered","completed","success","ok"):
            why.append("有新增或更新内容，重做缺证或冲突检索")
        for r in ev["citations"]:
            if not r["where"].startswith(prefix+".") or r["path"] not in changed:continue
            p=r["path"]
            role="支持" if r["role"]=="support" else "排除"
            if restricted(p):
                why.append(f"{role}来源当前受限，未读取")
                continue
            why.append(f"{role}来源{('内容变动' if p in new else '原路径缺失')} {p}")
            if lookup.get(r["sha256"]):why.append("授权范围有同摘要副本，可核对后重新定位")
        if why:review.append(dict(question=q,reasons=list(dict.fromkeys(why))))
    data=dict(case_id=result.get("case_id"),questions_compared=len(answers),review=review,
              changes=rows,newly_matched=gaps,administrative_change=touched,restricted_old_count=sum(restricted(p) for p in old),
              rerun_searches=bool(novel or v.errors or touched or any(p not in new for p in old)),
              read_errors=[r["path"] for r in v.errors if not restricted(r["path"])],
              limit="仅比较已登记来源和范围变化。新增资料也可能影响已有答案，请另核证据充分性。")
    data["recalculations"]=trial_values(v,result,ev,changed,touched) if recalculate else []
    lines=["# 资料变更复核清单","",f"在 {len(answers)} 题中标记了 {len(review)} 题。未改写原结论。",data["limit"],""]
    if recalculate:
        data["caution"]="仅按同路径文件试算。未确认新文件的登记资格，不能直接作为答案。单行算式只会重取指定记录，不会新增参比对象或重选峰值。"
        lines += ["## 修订试算",data["caution"],""]
        for t in data["recalculations"]:
            if t["status"]=="blocked":
                lines.append(f"- {t['question']}　停止试算，{t['reason']}")
                continue
            mode="重新筛选整组" if t["scope"]=="group" else "仅按原单行条件"
            lines.append(f"- {t['question']}　{mode}，原值 {t['original']} → 试算值 {t['display']} {t['unit']}")
            for d in t["observations"]:
                lines.append(f"  - {d['name']}　{d['column']}，{d['old_count']} → {d['new_count']} 条，{d['old']} → {d['new']}")
                if d["old_winners"]!=d["new_winners"]:
                    lines.append(f"  - 极值记录变化　{d['old_winners']} → {d['new_winners']}")
        lines.append("")
    if data["restricted_old_count"]:lines+=["部分原路径现受限，未展示内部位置。",""]
    if data["rerun_searches"]:lines+=["资料范围有变化或读取不完整，请重新检索。",""]
    if gaps:lines+=["原先缺件、现在有相同摘要的编号　"+"、".join(gaps),""]
    for q in review:lines += [f"## {q['question']}"]+["- "+s for s in q["reasons"]]+[""]
    lines+=["## 资料变更"]+["- "+r["change"]+"　"+r["path"]+("　相同字节另见 "+str(r["same_bytes_elsewhere"]) if r["same_bytes_elsewhere"] else "") for r in rows]
    work.mkdir(parents=True,exist_ok=True)
    save(_path(work,"changes.json"),data)
    _atomic(_path(work,"changes.md"),("\n".join(lines)+"\n").encode())
    from impact import render_change
    _atomic(_path(work,"changes.html"),render_change(data).encode())
    return data
