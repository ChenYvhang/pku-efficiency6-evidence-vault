"""Explicit dimension arithmetic. Input readings are converted to rational SI before any arithmetic."""
import ast, math, re
from fractions import Fraction
from decimal import Decimal

# mass, length, time, current, amount, temperature, angle
def _dim(m=0,x=0,t=0,i=0,n=0,k=0,r=0):return (m,x,t,i,n,k,r)
def _combine(a,b,sign=1):return tuple(x+sign*y for x,y in zip(a,b))
def _check_u(ok,msg):
    if not ok:raise ValueError(msg)
_ONE=_dim()
_UNITS={
    "1":(1,_ONE),"%":(Fraction(1,100),_ONE),"‰":(Fraction(1,1000),_ONE),
    "ppm":(Fraction(1,10**6),_ONE),"m":(1,_dim(x=1)),"g":(Fraction(1,1000),_dim(m=1)),
    "s":(1,_dim(t=1)),"min":(60,_dim(t=1)),"h":(3600,_dim(t=1)),"d":(86400,_dim(t=1)),
    "L":(Fraction(1,1000),_dim(x=3)),"mol":(1,_dim(n=1)),"M":(1000,_dim(n=1,x=-3)),
    "A":(1,_dim(i=1)),"V":(1,_dim(m=1,x=2,t=-3,i=-1)),"C":(1,_dim(i=1,t=1)),
    "N":(1,_dim(m=1,x=1,t=-2)),"Pa":(1,_dim(m=1,x=-1,t=-2)),
    "bar":(100000,_dim(m=1,x=-1,t=-2)),"J":(1,_dim(m=1,x=2,t=-2)),
    "W":(1,_dim(m=1,x=2,t=-3)),"Wh":(3600,_dim(m=1,x=2,t=-2)),
    "Hz":(1,_dim(t=-1)),"K":(1,_dim(k=1)),"Δ°C":(1,_dim(k=1)),
    "arcsec":(1,_dim(r=1)),"arcmin":(60,_dim(r=1)),"deg":(3600,_dim(r=1)),
    "mas":(Fraction(1,1000),_dim(r=1))}
_PREFIX={c:Fraction(10)**p for c,p in
         zip(("p","n","u","m","c","d","da","h","k","M","G","T"),(-12,-9,-6,-3,-2,-1,1,2,3,6,9,12))}
_AFFINE={"°C":(1,Fraction("273.15")),"°F":(Fraction(5,9),Fraction("459.67")*Fraction(5,9)),"K":(1,0)}
def _u_text(u):
    _check_u(isinstance(u,str) and 0<len(u.strip())<=80,"单位不能为空，无量纲写 1")
    return (u.strip().replace("µ","u").replace("μ","u").replace("℃","°C").replace("℉","°F")
            .replace("⋅","*").replace("·","*").replace("²","^2").replace("³","^3")
            .replace("⁻¹","^-1").replace("⁻^","^-"))
def _unit(u):
    """Symbols are case sensitive. One slash per expression; chain negative exponents explicitly."""
    u=_u_text(u)
    u=re.sub(r"\s*([*/])\s*",r"\1",u)
    u=re.sub(r"\s+","*",u)
    _check_u(u.count("/")<=1 and not ("/" in u and "*" in u.split("/")[1]),
             "单位分母不明确，改用负指数，如 kg*m^-2*s^-1")
    factor=Fraction(1);dims=_ONE
    for j,side in enumerate(u.split("/")):
        for token in side.split("*"):
            hit=re.fullmatch(r"(1|[a-zA-Z%‰Δ°]+)(?:\^?(-?[123456]))?",token)
            _check_u(hit,f"单位 {token} 无法解析，复合量请写 m/s 或 m*s^-1")
            name=hit[1]; power=int(hit[2] or 1)*(-1 if j else 1)
            scale=Fraction(1)
            if name not in _UNITS:
                prefix="da" if name.startswith("da") else name[0]
                base=name[len(prefix):]
                _check_u(prefix in _PREFIX and base in ("m","g","s","L","mol","M","A","V","C","N","Pa","bar","J","W","Wh","Hz","K"),
                         f"未知单位 {name}，核对大小写或明确写出有证据的换算关系")
                name=base;scale=_PREFIX[prefix]
            ratio,dim=_UNITS[name]
            factor*=(scale*ratio)**power
            dims=_combine(dims,dim,power)
    return factor,dims

def measured(expr,parts,target,places):
    """Validate arithmetic on dimensions and round once, including half steps and negative values."""
    _check_u(type(expr)==str and 0<len(expr)<=300 and parts,"请提供算式和来源")
    _check_u(places is None or type(places)==int and 0<=places<=15,"places 应为 0 至 15 的整数")
    expr=expr.strip()
    try:tree=ast.parse(expr,mode="eval")
    except SyntaxError as exc:raise ValueError("算式语法错误") from exc
    _check_u(len(list(ast.walk(tree)))<=100,"算式过长")
    names=set()
    units={k:_u_text(p.get("quantity")) for k,p in parts.items()}
    u=_u_text(target)
    def scalar(s):
        s=s.strip().replace("−","-")
        _check_u(len(s)<=64 and re.fullmatch(r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?",s),
                 f"{s[:64]} 不是独立读数")
        x=Decimal(s)
        _check_u(abs(x.adjusted())<=120 and abs(x.as_tuple().exponent)<=160,"数值超出可核对范围")
        return Fraction(x)
    def walk(node):
        if isinstance(node,ast.Name):
            k=node.id
            _check_u(k in parts,"缺少变量 "+k)
            names.add(k)
            factor,dim=_unit(units[k])
            return scalar(parts[k]["raw"])*factor,dim
        if isinstance(node,ast.Constant) and type(node.value) in (float,int):
            return scalar(ast.get_source_segment(expr,node)),_ONE
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.USub,ast.UAdd)):
            x,d=walk(node.operand)
            return (-x if isinstance(node.op,ast.USub) else x),d
        if isinstance(node,ast.BinOp):
            a,x=walk(node.left);b,y=walk(node.right)
            if isinstance(node.op,(ast.Add,ast.Sub)):
                _check_u(x==y,"量纲不同，不能加减")
                return (a+b if isinstance(node.op,ast.Add) else a-b),x
            if isinstance(node.op,ast.Mult):return a*b,_combine(x,y)
            if isinstance(node.op,ast.Div):
                _check_u(b,"分母为零")
                return a/b,_combine(x,y,-1)
        raise ValueError("只允许变量、十进制常数、括号和四则运算")
    if any(x in ("°C","°F") for x in [u,*units.values()]):
        _check_u(len(parts)==1 and expr in parts and units[expr] in _AFFINE and u in _AFFINE,
                 "绝对温标只支持单值转换；温差请显式用 Δ°C 或 K")
        a,b=_AFFINE[units[expr]];c,d=_AFFINE[u]
        value=(scalar(parts[expr]["raw"])*a+b-d)/c
    else:
        factor,goal=_unit(u)
        value,dim=walk(tree.body)
        _check_u(names==set(parts),"有未使用的来源")
        _check_u(dim==goal,"算式与目标单位 "+target+" 的量纲不一致")
        value/=factor
    _check_u(abs(value)<=10**120,"结果超出范围")
    if places is None:
        x=Decimal(str(float(value))) if value.denominator!=1 else Decimal(value.numerator)
        _check_u(Fraction(x)==value,"结果需要舍入，请按工单设置 places")
        printed=format(x,"f")
    else:
        n,r=divmod(abs(value.numerator)*10**places,value.denominator)
        n+=int(2*r>=value.denominator)
        s=str(n).zfill(places+1)
        printed=("-" if value<0 and n else "")+(s[:-places]+"."+s[-places:] if places else s)
        x=Decimal(printed)
    v=int(x) if x==x.to_integral_value() else float(x)
    _check_u(math.isfinite(v) and Decimal(str(v))==x,"JSON 数值无法精确表示，请复核舍入位数")
    return v,printed
