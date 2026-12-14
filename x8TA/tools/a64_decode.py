"""Small admission helpers shared by emission, never guest execution helpers."""
def logical_immediate(w):
    width=64 if w>>31 else 32
    n=(w>>22)&1;imms=(w>>10)&63;immr=(w>>16)&63
    length=((n<<6)|((~imms)&63)).bit_length()-1
    if length<1 or (width==32 and n):raise ValueError('reserved logical immediate')
    element=1<<length;levels=element-1;s=imms&levels;r=immr&levels
    if element>width or s==levels:raise ValueError('reserved logical immediate')
    bits=(1<<(s+1))-1;mask=(1<<element)-1
    bits=((bits>>r)|(bits<<(element-r)))&mask
    return sum(bits<<i for i in range(0,width,element))
