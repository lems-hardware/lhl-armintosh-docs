import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import a64_extensions
import state_codegen

class ExtensionAdmissionTests(unittest.TestCase):
    def test_reserved_single_lane_vector_arithmetic_rejected(self):
        for word in (0x0ee28420,0x2ee28420):
            with self.assertRaises(ValueError):state_codegen.emit([word])

    def test_unimplemented_exclusive_and_atomic_widths_rejected(self):
        # LDXR/STXR, byte LDADD, pair CASP and DSB need separate contracts.
        for word in (0xc85f7e80,0xc8017e80,0x38210280,0x48217e80,0xd5033b9f):
            with self.subTest(word=hex(word)),self.assertRaises(ValueError):state_codegen.emit([word])

    def test_partial_barriers_elide_only_with_tso_mapping(self):
        words=[0xd50339bf,0xd5033abf,0xd5033bbf]
        optimized=state_codegen.emit(words,batch_budget=False)
        conservative=state_codegen.emit(words,batch_budget=False,barrier_elision=False)
        self.assertEqual(optimized.count('mfence'),1)
        self.assertEqual(conservative.count('mfence'),3)

    def test_store_release_keeps_rcsc_fence(self):
        self.assertIn('mfence',state_codegen.emit([0xc89ffe80],batch_budget=False))

    def test_lse_lowering_has_native_atomicity(self):
        for word,instruction in [(0xf8210280,'lock xaddq'),(0xf8218280,'xchgq'),(0xc8a17e80,'lock cmpxchgq')]:
            with self.subTest(word=hex(word)):
                self.assertIn(instruction,state_codegen.emit([word],batch_budget=False))

    def test_extensions_disable_unaware_load_forwarding(self):
        assembly=state_codegen.emit([0xf940028f,0xf8e10280,0xf940028f],forward_loads=True)
        self.assertNotIn('.Lforwarded',assembly)

    def test_vector_memory_decode_widths(self):
        for word,size in [(0x3dc00280,16),(0xfd400280,8)]:
            self.assertEqual(a64_extensions.decode(word)['size'],size)
