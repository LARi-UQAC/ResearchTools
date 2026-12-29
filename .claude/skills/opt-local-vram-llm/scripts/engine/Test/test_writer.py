# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""Offline tests of gateway\\draftlayer.py and gateway\\writer.py with very small files: no language model, no card, no Ollama.
Proves: the draft layer gets the right names, sizes and corrected norms; wrong pairs are refused; the definition keeps its window; a missing model or engine is refused.
Usage: python Test\\test_writer.py"""
import json, os, pathlib, sys, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / 'gateway'))
import draftlayer, writer
LIBRARY = json.loads((ROOT / 'config/writer.json').read_text(encoding='utf-8'))['ggufLibrary']; sys.path.insert(0, LIBRARY)
SHOW = 'FROM C:\\old\\blob\nTEMPLATE {{ .Prompt }}\nPARAMETER num_ctx 16384\nPARAMETER top_k 20\n'


@unittest.skipUnless(os.path.isdir(LIBRARY), 'gguf-py of the llama.cpp sources is absent')
class DraftLayerTest(unittest.TestCase):
    """Two small files of one family."""

    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(t.cleanup); self.t = pathlib.Path(t.name)

    def write(self, name, draft=False, arch='qwen35', width=4, norm=-0.4, more=None):
        """Purpose: a model with one block, with or without a draft layer. Output: path."""
        import numpy as np
        from gguf import GGUFWriter
        w = GGUFWriter(str(self.t / name), arch); a = lambda v: np.full((width,), v, dtype=np.float32)
        for k, v in dict(embedding_length=width, feed_forward_length=8, block_count=1, **{'attention.head_count': 2, 'attention.key_length': 2}, **(more or {})).items(): w.add_uint32(f'{arch}.{k}', v)
        w.add_array(f'{arch}.attention.head_count_kv', [1]); w.add_string('general.name', name); w.add_tensor('output_norm.weight', a(2.0)); w.add_tensor('blk.0.attn_norm.weight', a(1.0))
        if draft:
            for n, v in {'mtp.fc.weight': .5, 'mtp.norm.weight': 1.4, 'mtp.pre_fc_norm_embedding.weight': norm, 'mtp.pre_fc_norm_hidden.weight': -0.2, 'mtp.layers.0.attn_norm.weight': 1.1}.items(): w.add_tensor(n, a(v))
        w.write_header_to_file(); w.write_kv_data_to_file(); w.write_tensors_to_file(); w.close(); return str(self.t / name)

    def test_the_joined_file(self):
        from gguf import GGUFReader
        out = str(self.t / 'out.gguf'); self.assertEqual(draftlayer.join(self.write('m'), self.write('b', True), out, LIBRARY), 5); r = GGUFReader(out)
        got = {t.name: round(float(t.data[0]), 3) for t in r.tensors}; f = lambda k: r.fields['qwen35.' + k].contents()
        self.assertEqual(got, {'output_norm.weight': 2.0, 'blk.0.attn_norm.weight': 1.0, 'blk.1.nextn.eh_proj.weight': .5, 'blk.1.nextn.shared_head_norm.weight': 1.4,
                               'blk.1.nextn.enorm.weight': .6, 'blk.1.nextn.hnorm.weight': .8, 'blk.1.attn_norm.weight': 1.1})
        self.assertEqual((f('block_count'), f('nextn_predict_layers'), f('attention.head_count_kv')), (2, 1, [1, 1])); self.assertEqual(r.fields['general.name'].contents(), 'm')

    def test_wrong_pairs_are_refused(self):
        m = self.write('m'); out = str(self.t / 'out.gguf')
        for base, why in ((self.write('n'), 'no draft layer'), (self.write('o', True, arch='llama'), 'different families'), (self.write('p', True, width=8), 'embedding_length'), (self.write('q', True, norm=.5), 'already corrected')):
            with self.assertRaisesRegex(draftlayer.Refused, why): draftlayer.join(m, base, out, LIBRARY)
        with self.assertRaisesRegex(draftlayer.Refused, 'already has'): draftlayer.join(self.write('r', more={'nextn_predict_layers': 1}), self.write('s', True), out, LIBRARY)
        self.assertFalse(os.path.exists(out)); pathlib.Path(out).write_text('x')
        with self.assertRaisesRegex(draftlayer.Refused, 'exists'): draftlayer.join(m, self.write('u', True), out, LIBRARY)


class WriterTest(unittest.TestCase):
    """Definition of the model, files, settings."""

    def test_the_window_and_the_texts_stay(self):
        t = writer.modelfile(SHOW, 'C:\\new\\w.gguf', dict(draft_num_predict=5)); self.assertEqual(t, SHOW.replace('C:\\old\\blob', 'C:/new/w.gguf').replace('16384\n', '16384\nPARAMETER draft_num_predict 5\n'))
        with self.assertRaisesRegex(writer.Refused, 'belongs to the role'): writer.modelfile(SHOW, 'w', dict(num_ctx=8192))
        with self.assertRaisesRegex(writer.Refused, 'window is unknown'): writer.modelfile('FROM x\n', 'w', {})

    def test_the_weights_of_a_tag(self):
        with tempfile.TemporaryDirectory() as t:
            f = pathlib.Path(t, 'manifests/registry.ollama.ai/library/a'); f.mkdir(parents=True); (f / 'b').write_text(json.dumps(dict(layers=[dict(mediaType='application/vnd.ollama.image.model', digest='sha256:12')])))
            self.assertEqual(writer.model_file(t, 'a:b'), os.path.join(t, 'blobs', 'sha256-12'))
            with self.assertRaisesRegex(writer.Refused, 'not installed'): writer.model_file(t, 'a:c')
            n = pathlib.Path(t, 'manifests-v2/ollama.com/library/a'); n.mkdir(parents=True); (n / 'b').write_text('{}'); self.assertEqual(writer.manifest(t, 'a:b'), str(n / 'b'))   # the layout of today first

    def test_the_settings_are_those_of_model_server(self):
        sys.path.insert(0, str(ROOT / 'writer-kit/.claude/skills/loop-engineer/scripts')); import model_server
        c = json.loads((ROOT / 'config/writer.json').read_text(encoding='utf-8')); s = writer.settings(c, 'GPU-test'); self.assertEqual([k for k in model_server.REQUIRED_KEYS if k not in s], [])
        self.assertEqual((s['environment']['CUDA_VISIBLE_DEVICES'], s['environment']['OLLAMA_HOST']), ('GPU-test', '127.0.0.1:11435')); self.assertNotIn('num_ctx', c['parameters'])

    def test_a_missing_engine_is_refused_before_any_step(self):
        c = json.loads((ROOT / 'config/writer.json').read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as t:
            f = pathlib.Path(t, 'manifests/registry.ollama.ai/library/m'); f.mkdir(parents=True); (f / '1').write_text(json.dumps(dict(layers=[dict(mediaType='application/vnd.ollama.image.model', digest='sha256:1')])))
            c.update(tag='m:1', base='m:1', installedModels=t, engine=t, files=os.path.join(t, 'files'))
            with self.assertRaisesRegex(writer.Refused, 'Build-Engine'): writer.prepare(c, False)
            self.assertFalse(os.path.exists(c['files']))


if __name__ == '__main__': unittest.main()
