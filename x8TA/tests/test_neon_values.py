import sys
from pathlib import Path
import unittest
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import neon_values as nv
import state_codegen
from elf_runtime import Runtime


def add(d,n,m,q=True):return 0x0e208400|(int(q)<<30)|(2<<22)|(m<<16)|(n<<5)|d


class ValueTests(unittest.TestCase):
    def test_ssa_preserves_old_versions_and_liveouts(self):
        ns,inputs,outputs=nv.lift([add(0,0,1),add(0,0,2),add(3,1,0)])
        self.assertEqual(ns[1].sources[0],ns[0].result)
        self.assertEqual(ns[2].sources[1],ns[1].result)
        self.assertEqual(outputs[0],ns[1].result)
        self.assertEqual(len(set(n.result for n in ns)),3)

    def test_memory_and_branch_are_window_boundaries(self):
        words=[add(0,0,2),add(1,1,3),0x3dc00000,add(0,0,2),add(1,1,3),0x14000000]
        self.assertEqual(nv.windows(words),[(0,2),(3,5)])
        with self.assertRaises(ValueError):nv.lift(words)

    def test_generic_entries_and_precise_path_still_exist(self):
        words=[add(0,0,2),add(1,1,3)]
        asm=state_codegen.emit(words,simd_mode='values-packed')
        self.assertIn('.LV0:',asm);self.assertIn('.Lf1:',asm);self.assertIn('execute_precise:',asm)
        precise=state_codegen.emit(words,simd_mode='values-packed',batch_budget=False)
        self.assertNotIn('.LV0:',precise)
        self.assertNotIn('.LV0:',state_codegen.emit(words,simd_mode='values',exit_pc=False))

    def test_value_lifetimes_release_dead_versions(self):
        words=[add(0,0,1) for _ in range(60)]
        body,stats=nv.compile_window(words,False)
        self.assertEqual(stats['spills'],0)
        self.assertEqual(sum(s.startswith('vmovdqu ') and '(%rdi),%xmm' in s for s in body),2)
        self.assertEqual(sum(s.endswith('288(%rdi)') for s in body),1)

    def test_spills_have_explicit_balanced_stack_frame(self):
        words=[add(i,i,(i+1)%32) for i in range(32)]
        body,stats=nv.compile_window(words,False)
        self.assertGreater(stats['spills'],0)
        self.assertTrue(body[0].startswith('lea -'))
        self.assertTrue(body[-1].startswith('lea '))
        self.assertEqual(body[0].replace('lea -','lea '),body[-1])

    def test_schedule_reorders_only_ready_nodes_and_pairs_nonadjacent_chains(self):
        words=[add(0,0,4),add(10,10,11),add(1,1,5),add(2,0,6),add(3,1,7)]
        nodes,_,_=nv.lift(words);groups=nv.schedule(nodes,True)
        produced={n.result for n in nodes};done=set();nonadjacent=False
        for ns,_ in groups:
            self.assertTrue(all(v not in produced or v in done for n in ns for v in n.sources))
            if len(ns)==2 and ns[1].pc-ns[0].pc>1:nonadjacent=True
            done.update(n.result for n in ns)
        self.assertTrue(nonadjacent)

    def test_broadcast_is_reused_across_a_packed_chain(self):
        words=[w for _ in range(12) for w in (add(7,7,3),add(19,19,3))]
        body,stats=nv.compile_window(words,True)
        self.assertEqual(stats['selected'],'packed')
        self.assertEqual(stats['pairs'],12)
        self.assertEqual(sum(s.startswith('vinserti128 ') for s in body),2)
        self.assertLess(len(body),stats['single_instructions'])

    def test_unprofitable_pack_keeps_identical_individual_body(self):
        words=[add(0,0,2),add(1,1,3)]
        single,_=nv.compile_window(words,False);packed,stats=nv.compile_window(words,True)
        self.assertEqual(single,packed);self.assertEqual(stats['selected'],'single')

    def test_q64_not_widened(self):
        words=[add(0,0,2,False),add(1,1,3,False)]
        body,stats=nv.compile_window(words)
        self.assertEqual(stats['pairs'],0)
        self.assertEqual(sum(s.startswith('vmovq ') for s in body),2)

    def test_overwritten_unused_results_under_pressure(self):
        import random
        rng=random.Random(0x535341)
        for _ in range(24):
            words=[add(*(rng.randrange(32) for _ in range(3)),q=bool(rng.randrange(2))) for _ in range(50)]
            for packing in (False,True):nv.compile_window(words,packing)

    def test_usable_avx2_required(self):
        for mode in ('values','values-packed'):
            with self.assertRaisesRegex(ValueError,'caller-verified AVX2'):
                Runtime(SimpleNamespace(entry=0),None,None,None,compiler_options={'simd_mode':mode})
