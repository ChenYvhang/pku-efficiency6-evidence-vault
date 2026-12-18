"""Portable readers for evidentiary units. Copied verbatim into an offline verifier when needed."""
import io
import posixpath
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile

def media_kind(raw,path):
    lower=str(path).casefold()
    if raw[:1024].lstrip().startswith(b"%PDF-") or lower.endswith(".pdf"):
        return "pdf"
    if raw[:2]==b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                if "word/document.xml" in z.NameToInfo:return "docx"
                if "xl/workbook.xml" in z.NameToInfo:return "xlsx"
        except (OSError,zipfile.BadZipFile):pass
        return "container"
    if lower.endswith((".docx",".xlsx",".doc",".xls",".ppt",".pptx",".png",".jpeg",".jpg",".gif",".tif",".tiff",".webp")):
        return "binary"
    return "text"

def _part(z,name):
    info=z.getinfo(name)
    if info.file_size>16*1024*1024:raise ValueError("XML 部件过大")
    b=z.read(info)
    if b"<!DOCTYPE" in b.upper() or b"<!ENTITY" in b.upper() or b"\x00" in b:
        raise ValueError("不处理外部声明或非常规 XML 编码")
    return ET.fromstring(b)

def _local(node):return node.tag.rsplit("}",1)[-1]

def _docx(z):
    def walk(node):
        tag=_local(node)
        if tag in ("del","moveFrom","txbxContent","fallback","Fallback","drawing","pict"):return
        if tag=="r" and any(_local(t) in ("vanish","webHidden") and not any(v in ("0","false","off") for v in t.attrib.values()) for t in node.iter()):return
        if tag=="t":yield node.text or ""
        if tag=="tab":yield "\t"
        if tag in ("cr","br"):yield " "
        for c in node:yield from walk(c)
    def paragraphs(node):
        tag=_local(node)
        if tag in ("del","moveFrom","drawing","pict","txbxContent","Fallback"):return
        if tag=="p":
            s="".join(walk(node)).replace("\r"," ").replace("\n"," ").strip()
            if s:yield s
            return
        for c in node:yield from paragraphs(c)
    body=_part(z,"word/document.xml").find("{*}body")
    if body is None:raise ValueError("没有 Word 正文")
    return [(p,f"Word 正文第 {i} 段") for i,p in enumerate(paragraphs(body),1)]

def _xlsx(z):
    def strings(node):
        return "".join(t.text or "" for t in node.iter() if _local(t)=="t").replace("\r"," ").replace("\n"," ").strip()
    pool=[]
    if "xl/sharedStrings.xml" in z.NameToInfo:
        pool=[strings(n) for n in _part(z,"xl/sharedStrings.xml") if _local(n)=="si"]
    links={r.get("Id"):r.get("Target","") for r in _part(z,"xl/_rels/workbook.xml.rels")
           if r.get("TargetMode","Internal")=="Internal"}
    units=[]
    for sheet in _part(z,"xl/workbook.xml").findall(".//{*}sheet"):
        if sheet.get("state","visible")!="visible":continue
        rid=next((val for k,val in sheet.attrib.items() if k.endswith("}id")),None)
        target=posixpath.normpath(posixpath.join("xl",links[rid])).lstrip("/")
        if not target.startswith("xl/worksheets/"):continue
        doc=_part(z,target)
        hidden=[(int(c.get("min")),int(c.get("max"))) for c in doc.findall(".//{*}col") if c.get("hidden") in ("true","1")]
        for row in doc.findall(".//{*}sheetData/{*}row"):
            if row.get("hidden") in ("true","1"):continue
            for c in row.findall("{*}c"):
                address=c.get("r","").upper()
                match=re.fullmatch("([A-Z]{1,3})[1-9][0-9]*",address)
                if not match or c.find("{*}f") is not None or c.get("t")=="e":continue
                col=0
                for letter in match[1]:col=col*26+ord(letter)-64
                if any(lo<=col<=hi for lo,hi in hidden):continue
                s=c.findtext("{*}v","").strip()
                if c.get("t")=="s":
                    if not s.isdigit() or int(s)>=len(pool):raise ValueError("共享字符串引用无效")
                    s=pool[int(s)]
                if c.get("t")=="inlineStr":s=strings(c)
                if s:units.append((s,f"{sheet.get('name','Sheet')}!{address}"))
    return units

def pdf_engine():
    return "pdftotext" if shutil.which("pdftotext") else "pypdf"

def read_units(raw,kind,engine=None):
    if kind=="pdf":
        engine=engine or pdf_engine()
        if engine=="pdftotext":
            exe=shutil.which("pdftotext")
            if not exe:raise ValueError("复核此文件需要 pdftotext")
            try:
                p=subprocess.run([exe,"-layout","-enc","UTF-8","-","-"],input=raw,capture_output=True,timeout=20)
            except (OSError,subprocess.TimeoutExpired) as error:raise ValueError("PDF 文本提取失败") from error
            if p.returncode:raise ValueError("PDF 解析失败，可能损坏、受保护或缺少可用文字层")
            pages=p.stdout.decode("utf-8").split("\f")
        elif engine=="pypdf":
            try:from pypdf import PdfReader
            except ImportError as exc:raise ValueError("未安装可用的 PDF 提取器，需 pypdf 或 pdftotext") from exc
            try:
                reader=PdfReader(io.BytesIO(raw),strict=True)
                if reader.is_encrypted or len(reader.pages)>500:raise ValueError("PDF 加密或超过 500 页")
                pages=[p.extract_text() or "" for p in reader.pages]
            except Exception as error:raise ValueError("PDF 解析失败或超过读取范围") from error
        else:raise ValueError("不支持的 PDF 提取器")
        units=[(s.strip(),f"PDF 第 {pno} 页第 {i} 行") for pno,page in enumerate(pages,1)
               for i,s in enumerate(page.splitlines(),1) if s.strip()]
    elif kind in ("docx","xlsx"):
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                parts=z.infolist()
                if len(parts)>5000 or len(set(z.namelist()))!=len(parts) or sum(f.file_size for f in parts)>96*1024*1024:
                    raise ValueError("Office 包超限或部件重名")
                units=_docx(z) if kind=="docx" else _xlsx(z)
        except (ET.ParseError,OSError,KeyError,RuntimeError,TypeError,zipfile.BadZipFile,LookupError,RecursionError) as exc:
            raise ValueError(f"无法解析 {kind} 文件") from exc
    else:raise ValueError("没有可引用的文本")
    if not units:raise ValueError("没有提取到可引用的正文")
    return [s for s,_ in units],[pos for _,pos in units]

def text_position(lines,n):
    """A stable secondary coordinate, without changing physical line numbering."""
    title=""
    for s in reversed(lines[:n]):
        m=re.match(r"^\s*#{1,6}\s+(.{1,96})$",s)
        if m:
            title=m[1].strip()
            break
    return (title+" · " if title else "")+f"第 {n} 行"
