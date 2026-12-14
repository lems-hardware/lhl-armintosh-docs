import struct
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from elf_image import Image,R,W,X


def fixture():
    b=bytearray(4104);b[:7]=b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HHIQQQIHHHHHH',b,16,2,183,1,0x420000,64,0,0,64,56,1,0,0,0)
    struct.pack_into('<IIQQQQQQ',b,64,1,5,4096,0x420000,0,8,4096,4096)
    struct.pack_into('<II',b,4096,0xd503201f,0xd65f03c0)
    return b

class LoaderTests(unittest.TestCase):
    def test_zero_fill_permissions_guard_and_configurable_stack(self):
        im=Image.load(fixture(),stack_size=8192);memory,flags=im.initial_memory()
        self.assertEqual(memory[:8],fixture()[4096:]);self.assertEqual(memory[8:4096],bytes(4088))
        self.assertEqual(list(flags),[R|X,0,R|W,R|W])

    def test_rejects_malformed_headers_and_segments(self):
        original=fixture()
        mutations=[lambda b:b.__setitem__(5,2),lambda b:struct.pack_into('<H',b,18,62),
          lambda b:struct.pack_into('<Q',b,32,1<<63),lambda b:struct.pack_into('<I',b,64,3),
          lambda b:struct.pack_into('<Q',b,96,8192),lambda b:struct.pack_into('<Q',b,80,0x420001),
          lambda b:struct.pack_into('<I',b,68,6),lambda b:struct.pack_into('<Q',b,24,0x420002),
          lambda b:struct.pack_into('<Q',b,104,1<<40)]
        for mutation in mutations:
            b=bytearray(original);mutation(b)
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):Image.load(b)
        for length in (0,63,100,4100):
            with self.subTest(length=length),self.assertRaises(ValueError):Image.load(original[:length])

    def test_rejects_overlapping_load_pages(self):
        b=fixture();struct.pack_into('<H',b,56,2);b[120:176]=b[64:120]
        with self.assertRaises(ValueError):Image.load(b)

    def test_runtime_reserves_the_monitor_return_address(self):
        from dataclasses import replace
        from elf_runtime import Runtime,STOP
        image=replace(Image.load(fixture()),entry=STOP)
        with self.assertRaises(ValueError):Runtime(image,'.',None,None)
