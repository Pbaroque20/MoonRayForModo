# SPDX-License-Identifier: Apache-2.0
"""Check the lens table and embed it in the experimental renderer only."""
import math
import struct
from pathlib import Path
from profiles import header
folder=Path(__file__).resolve().parent
out=folder.parents[1]/'build/vintage-camera'
def table(file,tag,name,count):
    data=(folder/file).read_bytes()
    if data[:12]!=tag+struct.pack('<I',4096):
        raise ValueError('Bad Mie table version in '+file)
    values=struct.unpack(f'<{count*4098}d',data[12:])
    rows=[]
    for i in range(count):
        row=values[4098*i:4098*(i+1)]
        if not (all(map(math.isfinite,row)) and row[0]>=row[1]>0 and
                row[2]>0 and all(a<=b for a,b in zip(row[2:],row[3:])) and row[-1]==1):
            raise ValueError('Invalid scattering CDF')
        rows.append('{'+',\n'.join(','.join(map(repr,row[j:j+8])) for j in range(0,len(row),8))+'}')
    return f'inline constexpr double {name}[{count}][4098]={{'+',\n'.join(rows)+'};\n'

def embed():
    out.mkdir(exist_ok=True,parents=True)
    header(out)
    tables=table('helios_mie.bin',b'H44MIE01','mie',6)+table('diffuser_mie.bin',b'VDFMIE02','diffuserMie',9)
    (out/'mie_data.inc').write_bytes(('namespace helios {\n'+tables+'}\n').encode())
if __name__=='__main__':embed()
