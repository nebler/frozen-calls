"""Generate a high-contrast test card with no third-party fonts."""
import struct, zlib, sys

letters = dict(S='744471117', T='722222222', I='722222227', L='444444447',
               H='555575555', E='744474447', R='655564555')
bits = [[235]*64 for _ in range(48)]
for top, word in [(4,'STILL'),(26,'HERE')]:
    for j,c in enumerate(word):
        for y,b in enumerate(letters[c]):
            for x in range(3):
                if int(b) & (4>>x):
                    left=32-5*len(word)+10*j+3*x
                    for row in bits[top+y*2:top+y*2+2]:
                        row[left:left+3]=[15]*3

def chunk(tag,data):
    return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
sys.stdout.buffer.write(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',64,48,8,0,0,0,0))+
    chunk(b'IDAT',zlib.compress(b''.join(b'\0'+bytes(row) for row in bits)))+chunk(b'IEND',b''))
