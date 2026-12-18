"""Regression cases use small synthetic documents, including imperfect inputs. No external file/network access."""
from pathlib import Path
import sys,tempfile,zipfile,io,json,hashlib,shutil,subprocess,contextlib
from unittest.mock import patch
sys.dont_write_bytecode=True
pkg=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(pkg))
from kb import KB,save,sha
from changes import compare
import formats

passed=[]
def ok(test,cond):
    assert cond,test
    passed.append(test)
def fails(test,f):
    try:f()
    except ValueError:passed.append(test)
    else:raise AssertionError(test)
def archive(parts):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        for k,v in parts.items():z.writestr(zipfile.ZipInfo(k),v)
    return buf.getvalue()
def word(changed="17"):
    xml=f"""<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
    <w:p><w:r><w:t>移交备忘</w:t></w:r></w:p><w:p/>
    <w:p><w:del><w:r><w:t>已删除-D45</w:t></w:r></w:del><w:r><w:rPr><w:vanish/></w:rPr><w:t>HIDDEN-A71</w:t></w:r></w:p>
    <w:tbl><w:tr><w:tc><w:p><w:r><w:t>编号 </w:t></w:r><w:hyperlink><w:r><w:t>Ｃ４２</w:t></w:r></w:hyperlink>
    <w:r><w:tab/><w:t>读数 {changed}</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
    <w:p><w:r><w:t>签署</w:t><w:br/><w:t>待补</w:t></w:r></w:p></w:body></w:document>"""
    return archive({"word/document.xml":xml,"word/header1.xml":"unrelated header"})
def workbook():
    return archive({"xl/workbook.xml":'<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet r:id="s1" name="摘要"/><sheet r:id="s2" name="草稿" state="hidden"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels":'<Relationships><Relationship Id="s1" Target="worksheets/sheet1.xml"/><Relationship Id="s2" Target="/xl/worksheets/sheet2.xml"/></Relationships>',
        "xl/sharedStrings.xml":"<sst><si><r><t>分</t></r><r><t>区</t></r></si></sst>",
        "xl/worksheets/sheet1.xml":"""<worksheet><cols><col min="3" max="3" hidden="1"/></cols><sheetData>
         <row><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>观测数</t></is></c></row>
         <row hidden="1"><c r="B2"><v>999</v></c></row>
         <row><c r="A6" t="inlineStr"><is><t>北坡</t></is></c><c r="B6"><v>7</v></c>
         <c r="C6"><v>SECRET</v></c><c r="D6"><f>A2+B6</f><v>7777</v></c></row></sheetData></worksheet>""",
        "xl/worksheets/sheet2.xml":'<worksheet><sheetData><row><c r="A1"><v>999</v></c></row></sheetData></worksheet>'})
def pdf():
    parts=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>"]
    for k in (5,6):
        parts.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 500] /Resources << /Font << /F1 7 0 R >> >> /Contents %d 0 R >>"%k)
    for t in (b"First line",b"Second observation"):
        s=b"BT /F1 12 Tf 32 380 Td ("+t+b") Tj ET\n"
        parts.append(b"<< /Length %d >>\nstream\n"%len(s)+s+b"endstream")
    parts.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    data=b"%PDF-1.4\n";offsets=[]
    for n,part in enumerate(parts,1):
        offsets.append(len(data))
        data+=b"%d 0 obj\n"%n+part+b"\nendobj\n"
    start=len(data)
    data+=b"xref\n0 8\n0000000000 65535 f \n"+b"".join(b"%010d 00000 n \n"%n for n in offsets)
    return data+b"trailer\n<< /Size 8 /Root 1 0 R >>\nstartxref\n%d\n"%start+b"%%EOF\n"

def exercise(tmp):
    src,out,work=tmp/"input",tmp/"output",tmp/"work"
    folder=src/"docs"
    folder.mkdir(parents=True)
    p="docs/a.docx"; x="docs/data.zip!/src/notes.xlsx"
    (src/p).write_bytes(word())
    (folder/"data.zip").write_bytes(archive({"src/notes.xlsx":workbook()}))
    (folder/"other.txt").write_text("# 记录\n\n排除原始草稿\n",encoding="utf8")
    (folder/"scan.pdf").write_bytes(b"%PDF-1.4\n/Title (SHOULD NOT BE CITED)\n%%EOF")
    (folder/"plain.pdf").write_bytes(pdf())
    (folder/"uncertain.bin").write_bytes(hashlib.sha512(b"84").digest()+bytes((0,1)))
    (folder/"valid.txt").write_bytes("观测记录\n经复查询证，当前版本与登记摘要一致。".encode("utf-16-le"))
    (folder/"extra.docx").write_bytes(archive({"word/document.xml":"<broken"}))
    (folder/"a-copy.bin").write_bytes(word())
    (folder/"optout").mkdir()
    (folder/"optout/secret.txt").write_bytes(b"PROTECTED")
    case=dict(case_id="formats",material_root="docs",restricted_paths=["docs/optout"],
              questions=[dict(id=k,question=k) for k in ("read","sheet","missing")],
              output_contract={"result.json":dict(status="partial",answers=[])})
    save(src/"case.json",case)
    v=KB(src,out,work)
    ok("body units",v.lines(p)==["移交备忘","编号 Ｃ４２\t读数 17","签署 待补"])
    fails("ambiguous binary is not cited as inferred UTF16",lambda:v.lines("docs/uncertain.bin"))
    ok("BOM-less text with real separators",v.lines("docs/valid.txt")[0]=="观测记录")
    ok("detect renamed OOXML",v.lines("docs/a-copy.bin")==v.lines(p))
    ok("no header or deleted text",not v.search("HIDDEN","已删除","unrelated",any=True))
    ok("wide text search resolves full width",len(v.search("c42"))==1)
    ok("quote stays original",v.cite(p,line=2)["quote"]=="编号 Ｃ４２\t读数 17")
    ok("paragraph number",v.spot(p,2)=="Word 正文第 2 段")
    ok("absolute cell position",v.spot(x,4)=="摘要!B6")
    ok("visible cells only",v.lines(x)==["分区","观测数","北坡","7"])
    ok("same row value has one character",v.at(x,"摘要!B6")["quote"]=="7")
    ok("section position","记录" in v.spot("docs/other.txt",3))
    fails("damaged office",lambda:v.lines("docs/extra.docx"))
    fails("no cached formula citation",lambda:v.at(x,"摘要!D6"))
    fails("no hidden cell",lambda:v.at(x,"摘要!C6"))
    fails("no hidden sheet",lambda:v.at(x,"草稿!A1"))
    fails("not authorized",lambda:v.lines("docs/optout/secret.txt"))
    fails("no quoting PDF header",lambda:v.cite("docs/scan.pdf","%PDF-1.4"))
    fails("no XML external declaration",lambda:formats.read_units(archive({"word/document.xml":'<!DOCTYPE word><body/>'}),"docx"))
    try:
        result=v.lines("docs/plain.pdf")
        ok("two real pages",result==["First line","Second observation"])
        ok("second page","第 2 页" in v.spot("docs/plain.pdf",2))
        pdf_ok=True
    except ValueError:
        import importlib.util
        if shutil.which("pdftotext") or importlib.util.find_spec("pypdf"):raise
        ok("no extractor does not expose PDF syntax",v.encoding("docs/plain.pdf")=="pdf")
        pdf_ok=False
    with patch("formats.shutil.which",return_value="pdftotext"),patch("formats.subprocess.run") as rr:
        rr.return_value=subprocess.CompletedProcess([],0,b"first\n\f\nsecond\n\f")
        ok("physical line within page",formats.read_units(pdf(),"pdf")[1][-1]=="PDF 第 2 页第 2 行")
    with patch("formats.shutil.which",return_value=None):
        fails("recorded PDF reader cannot be silently changed",lambda:formats.read_units(pdf(),"pdf","pdftotext"))
    missing=b"new primary record\n"
    h=hashlib.sha256(missing).hexdigest()
    catalog=v.catalog([dict(id="A",sha256=sha(src/p)),dict(id="B",sha256=v.files[x]["sha256"]),dict(id="C",sha256=h)],
                      dict(A="current",B="current",C="current"))
    ok("no copy not citable",not catalog.evidence[2]["citable"])
    ok("all original copies recorded",len(catalog.evidence[0]["paths"])==2)
    fails("no claiming a missing source",lambda:v.refs("C",1))
    fails("no fabricated value",lambda:v.answer("missing",7,status="insufficient",missing="未找到"))
    fails("missing citations",lambda:v.claim("unsupported"))
    if pdf_ok:v.allow("docs/plain.pdf","page")
    answer=v.answer("read",17,v.claim("读数 17",v.refs("A",2)),rejected=[v.reject("docs/other.txt","排除原始草稿","草稿")])
    if pdf_ok:answer["claims"].append(v.claim("第二页的观测",v.refs("docs/plain.pdf",2)))
    result=dict(case_id="formats",status="partial",answers=[answer,
        v.answer("sheet",7,v.claim("北坡 7",v.at(x,"摘要!A6"),v.at(x,"摘要!B6"))),
        v.answer("missing",None,status="insufficient",missing="原件未到")])
    with contextlib.redirect_stdout(io.StringIO()):v.finish(result)
    check=lambda:subprocess.run([sys.executable,"-I","-B",out/"_vault/verify.py","--input",src],capture_output=True,encoding="utf8")
    run=check()
    ok("stand-alone verifier "+run.stdout+run.stderr,run.returncode==0)
    page=(out/"_vault/review.html").read_text(encoding="utf8")
    ok("locations in page","摘要!B6" in page and "Word 正文第 2 段" in page)
    ok("no hidden values even though search terms recorded","PROTECTED" not in page and "SECRET" not in page and "HIDDEN-A71" not in page and "已删除-D45" not in page)
    saved={p:sha(p) for p in out.rglob("*") if p.is_file()}
    newsrc=tmp/"new";shutil.copytree(src,newsrc)
    review=lambda:compare(KB,out,newsrc,tmp/"check")
    ok("unchanged",review()["review"]==[])
    (newsrc/p).write_bytes(word("19"))
    r=review()
    ok("affected and negative answers",{x["question"] for x in r["review"]}=={"read","missing"})
    ok("byte twins",r["changes"][0]["same_bytes_elsewhere"]==["docs/a-copy.bin"])
    (newsrc/"docs/new.txt").write_bytes(missing)
    ok("missing material supplied",review()["newly_matched"]==["C"])
    (newsrc/"docs/other.txt").write_text("改变草稿",encoding="utf8")
    ok("rejected also checked",any("排除来源" in t for row in review()["review"] for t in row["reasons"]))
    save(newsrc/"case.json",dict(case,restricted_paths=["docs/optout","docs/a.docx"]))
    r=review()
    ok("recheck administrative rules",r["administrative_change"] and len(r["review"])==3)
    ok("newly restricted source not exposed",r["restricted_old_count"]==1 and p not in json.dumps(r,ensure_ascii=False))
    save(newsrc/"case.json",dict(case,case_id="other"))
    fails("different case refused",review)
    ok("old snapshot never rewritten",all(sha(p)==h for p,h in saved.items()))
    changed=out/"_vault/citations.json"
    data=json.loads(changed.read_text(encoding="utf8"))
    data["citations"][0]["position"]="Word 正文第 8 段"
    save(changed,data)
    fails("reject corrupt prior record",review)
    hashes=json.loads((out/"_vault/checksums.json").read_text(encoding="utf8"))
    hashes["_vault/citations.json"]=sha(changed)
    save(out/"_vault/checksums.json",hashes)
    bad=check()
    ok("re-extract positions independently",bad.returncode==1 and "source position differs" in bad.stdout)
    print("real PDF extraction",pdf_ok)

def search_runs(tmp):
    src=tmp/"source"
    save(src/"case.json",dict(case_id="retained",restricted_paths=["private"]))
    (src/"private").mkdir()
    (src/"private/no.txt").write_text("private phrase",encoding="utf8")
    (src/"case.txt").write_text("Reading　42\npending\n",encoding="utf8")
    (src/"notes.docx").write_bytes(word())
    def fresh():
        return KB(src,tmp/"out",tmp/"work")
    run=lambda *a:subprocess.run([sys.executable,"-B",*map(str,a)],capture_output=True,encoding="utf8")
    r=run(pkg/"kb.py","search","reading42","--src",src,"--out",tmp/"out","--work",tmp/"work")
    ok("command search",r.returncode==0 and "case.txt:1" in r.stdout)
    fresh().search("c42")
    fresh().search("nothing","unseen",any=True)
    v=fresh()
    v.search("c42")
    with contextlib.redirect_stdout(io.StringIO()):
        v.finish(dict(case_id="retained"))
    ok("queries retained once",len(v.searches)==3)
    ok("counts recomputed",[q["hits"] for q in v.searches]==[1,1,0])
    ok("only permitted distinct files",len(v._search_scope)==2 and all(r["path"] in ["case.txt","notes.docx"] for r in v._search_scope))
    pack=tmp/"out/_vault"
    out=run(pack/"verify.py","--input",src)
    ok("standalone replays searches "+out.stderr,out.returncode==0 and "replayed 3 searches on 2" in out.stdout)
    data=json.loads((pack/"citations.json").read_text(encoding="utf8"))
    data["searches"][0]["hits"]=10
    save(pack/"citations.json",data)
    index=json.loads((pack/"checksums.json").read_text(encoding="utf8"))
    index["_vault/citations.json"]=sha(pack/"citations.json")
    save(pack/"checksums.json",index)
    check=run(pack/"verify.py","--input",src)
    ok("changed search result",check.returncode==1 and "hit count differs" in check.stdout)
    v=KB(src,tmp/"out",tmp/"work",skip=["case.txt"])
    v._refresh_searches()
    ok("changed permission",not v.searches)
    (src/"case.txt").write_text("new original",encoding="utf8")
    v=fresh()
    v._refresh_searches()
    ok("changed source",not v.searches)

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        exercise(Path(d))
        search_runs(Path(d)/"search")
    print(len(passed),"checks passed")
