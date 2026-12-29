"""Structural LuaJIT editing, with named-function discovery and branch relocation."""
import struct
from luajit_base import Reader, prototypes, need


def uleb(n):
    out=bytearray()
    while n>=128:out.append((n&127)|128);n>>=7
    out.append(n);return bytes(out)


def abc(op,a,b=0,c=0):
    need(all(0<=v<256 for v in (op,a,b,c)), 'Instruction operand overflow.')
    return op|(a<<8)|(c<<16)|(b<<24)


def ad(op,a,d):
    need(0<=d<65536, 'Instruction operand overflow.')
    return abc(op,a,d>>8,d&255)


def parts(word):return word&255,(word>>8)&255,word>>24,(word>>16)&255
def target(i,word):return i+1+(word>>16)-32768


class Function:
    def __init__(self,raw,proto,stripped):
        self.raw,self.proto,self.stripped=raw,proto,stripped
        r=Reader(raw)
        self.flags,self.params,self.frame,nuv=r.take(4)
        ngc,self.nnum,nbc=r.uleb(),r.uleb(),r.uleb()
        nd=0 if stripped else r.uleb()
        if nd:r.uleb();r.uleb()
        self.code=list(struct.unpack('<'+'I'*nbc,r.take(nbc*4)))
        self.uv=list(struct.unpack('<'+'H'*nuv,r.take(nuv*2)))
        self.constants=raw[r.pos:len(raw)-nd if nd else len(raw)]
        self.keys=list(proto.constants);self.extra=[]

    def key(self,name):
        if name not in self.keys:
            self.keys.append(name);b=name.encode();self.extra.insert(0,uleb(len(b)+5)+b)
        index=self.keys.index(name)
        need(index<256, 'Too many constants for a table instruction.')
        return index

    def field(self,word,op=54,name=None):
        kind,a,b,c=parts(word)
        return kind==op and c<len(self.keys) and (name is None or self.keys[c]==name)

    def upvalue(self,descriptor):
        if descriptor not in self.uv:self.uv.append(descriptor)
        need(len(self.uv)<256, 'Too many captured variables.')
        return self.uv.index(descriptor)

    def insert(self,at,block,enter=True):
        need(0<=at<len(self.code), 'Invalid insertion point.')
        need(at==0 or self.code[at-1]&255>17, 'A conditional directly precedes the insertion point.')
        delta=len(block);result=[]
        # Loops/iterator branches use other PC encodings. Do not relocate them
        # without an audited dialect mapping. Ordinary conditionals use JMP.
        need(not any((w&255)==72 or 77<=(w&255)<=87 for w in self.code),
             'Unsupported control flow in target function.')
        for i,w in enumerate(self.code):
            if w&255 in (51,88):
                dest=target(i,w)
                need(0<=dest<len(self.code), 'Branch leaves target function.')
                shifted=i+(delta if i>=at else 0)
                newdest=dest+(delta if dest>at or (dest==at and not enter) else 0)
                w=ad(w&255,(w>>8)&255,newdest-shifted-1+32768)
            result.append(w)
        result[at:at]=block;self.code=result

    def encode(self):
        need(self.frame<256, 'Register frame overflow.')
        return (bytes((self.flags,self.params,self.frame,len(self.uv)))+
                uleb(len(self.keys))+uleb(self.nnum)+uleb(len(self.code))+
                (b'' if self.stripped else b'\0')+
                struct.pack('<'+'I'*len(self.code),*self.code)+
                struct.pack('<'+'H'*len(self.uv),*self.uv)+b''.join(self.extra)+self.constants)


class Chunk:
    def __init__(self,data):
        self.data=data;self.protos=prototypes(data)
        r=Reader(data);need(r.take(4)==b'\x1bLJ\x02','Unsupported bytecode.')
        flags=r.uleb();need(flags in (8,10),'Unsupported bytecode flags.')
        self.stripped=bool(flags&2)
        if not self.stripped:r.take(r.uleb())
        self.header=data[:r.pos];self.functions=[]
        for proto in self.protos:
            size=r.uleb();self.functions.append(Function(r.take(size),proto,self.stripped))
        need(r.uleb()==0 and r.pos==len(data),'Invalid chunk end.')

    def named(self,name):
        matches=[]
        for parent,p in enumerate(self.functions):
            for i,w in enumerate(p.code[:-1]):
                nxt=p.code[i+1]
                if w&255==50 and p.field(nxt,63,name) and (w>>8)&255==(nxt>>8)&255:
                    key=w>>16
                    need(key<len(p.keys),'Invalid function constant.')
                    child=p.keys[key]
                    if isinstance(child,tuple) and child[0]=='child':matches.append((parent,child[1]))
        need(len(matches)==1, 'Target method is missing or ambiguous: '+name)
        parent,index=matches[0]
        return parent,index,self.functions[index]

    def encode(self,changed):
        out=bytearray(self.header)
        for i,f in enumerate(self.functions):
            raw=f.encode() if i in changed else f.raw
            out+=uleb(len(raw))+raw
        out+=b'\0';result=bytes(out)
        check=Chunk(result)
        need(len(check.functions)==len(self.functions),'Prototype count changed.')
        for i,f in enumerate(self.functions):
            if i not in changed:need(check.functions[i].raw==f.raw,'Unrelated function changed.')
        return result
