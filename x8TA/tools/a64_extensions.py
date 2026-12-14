"""Admission for the bounded integer SIMD and ordinary-RAM atomic slice.

No execution semantics live here; the Rust reference decodes independently.
"""
def decode(w):
    key=w&0xbf20fc00
    if key in (0x0e208400,0x2e208400):
        q=(w>>30)&1;size=(w>>22)&3
        if not q and size==3:raise ValueError('reserved 64-bit one-lane SIMD arithmetic')
        return dict(kind='simd',op='sub' if key==0x2e208400 else 'add',q=q,lane=1<<size)
    key=w&0xbfe0fc00
    if key in (0x0e201c00,0x0ea01c00,0x2e201c00):
        return dict(kind='simd',op={0x0e201c00:'and',0x0ea01c00:'or',0x2e201c00:'xor'}[key],q=(w>>30)&1,lane=1)
    key=w&0xffc00000
    if key in (0x3dc00000,0x3d800000,0xfd400000,0xfd000000):
        return dict(kind='memory',op='vector',size=16 if key>>24==0x3d else 8,load=bool(key&(1<<22)))
    key=w&0x3ffffc00
    if key in (0x08dffc00,0x089ffc00):
        return dict(kind='memory',op='ordered',size=1<<(w>>30),load=key==0x08dffc00)
    if w>>30 in (2,3):
        key=w&0x3f20fc00
        if key in (0x38200000,0x38208000):
            return dict(kind='memory',op='add' if key==0x38200000 else 'swap',size=1<<(w>>30),load=False)
        if w&0x3fa07c00==0x08a07c00:
            return dict(kind='memory',op='cas',size=1<<(w>>30),load=False)
    if w in (0xd5033bbf,0xd50339bf,0xd5033abf):
        return dict(kind='barrier',full=w==0xd5033bbf)
    return None
