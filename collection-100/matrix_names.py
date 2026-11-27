"""Evaluate the small Actions expression subset used in archived job display names."""
import re

TOKENS=re.compile(r"\s*('(?:''|[^'])*'|[\w.-]+|&&|\|\||[(),])")
EXPR=re.compile(r"\$\{\{\s*(.*?)\s*\}\}")


def parse(source):
    tokens=[]
    offset=0
    while offset<len(source):
        m=TOKENS.match(source,offset)
        if not m:raise ValueError('Unsupported job name expression')
        tokens.append(m[1])
        offset=m.end()
    pos=0

    def take(expected):
        nonlocal pos
        if tokens[pos:pos+1]==[expected]:
            pos+=1
            return True
        return False

    def atom():
        nonlocal pos
        if take('('):
            node=disjunction()
            if not take(')'):raise ValueError('Unclosed name expression')
            return node
        if pos==len(tokens):raise ValueError('Missing name expression')
        t=tokens[pos]
        pos+=1
        if t.startswith("'"):return ('literal',t[1:-1].replace("''","'"))
        if t.startswith('matrix.'):return ('axis',t[7:])
        if t.lower()=='startswith' and take('('):
            left=disjunction()
            if not take(','):raise ValueError('Missing startsWith argument')
            right=disjunction()
            if not take(')'):raise ValueError('Unclosed startsWith')
            return ('prefix',left,right)
        raise ValueError('Unsupported job name expression')

    def conjunction():
        node=atom()
        while take('&&'):node=('and',node,atom())
        return node

    def disjunction():
        node=conjunction()
        while take('||'):node=('or',node,conjunction())
        return node

    node=disjunction()
    if pos!=len(tokens):raise ValueError('Unexpected tokens in job name')
    return node


def value(node,axes):
    op,arg,*rest=node
    if op=='literal':return arg
    if op=='axis':
        result=axes
        for key in arg.split('.'):
            result=result.get(key,'') if isinstance(result,dict) else ''
        return result
    left=value(arg,axes)
    if op=='prefix':return str(left).casefold().startswith(str(value(rest[0],axes)).casefold())
    # The YAML reader preserves spelling but loses scalar tags. Avoid guessing
    # when quoted and unquoted false/zero would have different truth values.
    if left in ('false','0','null'):raise ValueError('Matrix condition needs YAML scalar type')
    if op=='and':return value(rest[0],axes) if left else left
    return left or value(rest[0],axes)


def render(name,axes):
    def replace(match):
        try:answer=value(parse(match[1]),axes)
        except ValueError:return match[0]
        return answer if isinstance(answer,str) else match[0]
    return EXPR.sub(replace,name)


def same_template(left,right):
    if left==right:return True
    if EXPR.split(left)[::2]!=EXPR.split(right)[::2]:return False
    try:return [parse(s) for s in EXPR.findall(left)]==[parse(s) for s in EXPR.findall(right)]
    except ValueError:return False
