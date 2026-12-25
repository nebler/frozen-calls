#!/usr/bin/env python3
"""Read the demo's small, unfiltered or filtered grayscale PNG on Linux."""
from pathlib import Path
import struct
import sys
import zlib


def decode(data):
    if data[:8]!=b'\x89PNG\r\n\x1a\n':
        raise ValueError('need PNG')
    pos=8
    stream=bytearray()
    while True:
        size=int.from_bytes(data[pos:pos+4],'big')
        tag=data[pos+4:pos+8]
        end=pos+8+size
        if end+4>len(data) or zlib.crc32(data[pos+4:end])!=int.from_bytes(data[end:end+4],'big'):
            raise ValueError('broken PNG chunk')
        payload=data[pos+8:end]
        if pos==8:
            if tag!=b'IHDR' or payload!=struct.pack('>IIBBBBB',64,48,8,0,0,0,0):
                raise ValueError('need 64 by 48 grayscale 8-bit PNG without interlacing')
        elif tag==b'IDAT':
            stream.extend(payload)
        elif tag==b'IEND' and not size and end+4==len(data):
            break
        elif tag==b'tRNS' or tag[:1].isupper():
            raise ValueError('unsupported PNG chunk')
        pos=end+4
    reader=zlib.decompressobj()
    try:
        raw=reader.decompress(stream,65*48+1)
    except zlib.error as e:
        raise ValueError('bad PNG data') from e
    if len(raw)!=65*48 or not reader.eof or reader.unused_data:
        raise ValueError('bad PNG size')
    pixels=bytearray()
    prev=bytes(64)
    for i in range(0,len(raw),65):
        mode=raw[i]
        if mode>4: raise ValueError('bad filter')
        row=bytearray()
        for x,v in enumerate(raw[i+1:i+65]):
            a,b,c=row[-1] if x else 0,prev[x],prev[x-1] if x else 0
            p=a+b-c
            paeth=min((a,b,c),key=lambda q: abs(p-q))
            row.append((v+(0,a,b,(a+b)//2,paeth)[mode])%256)
        pixels.extend(row)
        prev=row
    return bytes(26+v*229//255 for v in pixels)


if __name__=='__main__':
    sys.stdout.buffer.write(decode(Path(sys.argv[1]).read_bytes()))
