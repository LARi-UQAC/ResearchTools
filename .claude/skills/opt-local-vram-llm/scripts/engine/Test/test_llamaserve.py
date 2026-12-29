# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Requests and models of llamaserve.py (llama.cpp behind the gateway), without a card, an engine or a model."""
import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'gateway'))
import enginefixture, llamarequest, profiles


class RequestTest(unittest.TestCase):
    def test_a_picture_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'pictures are refused'): llamarequest.text_only([dict(role='user', content=[dict(type='image_url', image_url=dict(url='data:')), dict(type='text', text='x')])])
        self.assertEqual([dict(role='user', content='ab'), dict(role='user', content='c')], llamarequest.text_only([dict(role='user', content=[dict(type='text', text='a'), dict(type='text', text='b')]), dict(role='user', content='c')]))

    def test_a_prompt_that_is_too_long_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'has 8 tokens, the window 8'): llamarequest.body({}, list(range(8)), 8, 40, 100)
        self.assertEqual(list(range(7)), llamarequest.body({}, list(range(7)), 8, 40, 100)['prompt'], 'and never shortened')

    def test_the_options_of_the_caller_reach_the_engine(self):
        b = llamarequest.body(dict(max_tokens=5, temperature=.6, top_p=.9, top_k=7, seed=3, stop='END'), [1], 8, 40, 100)
        self.assertEqual((5, .6, .9, 7, 3, ['END']), tuple(b[k] for k in ('n_predict', 'temperature', 'top_p', 'top_k', 'seed', 'stop')))

    def test_without_options_the_model_decides(self):
        b = llamarequest.body({}, [1], 8, None, 100); self.assertEqual((100, 0), (b['n_predict'], b['temperature'])); self.assertFalse({'top_p', 'top_k', 'stop'} & set(b), 'no sampling at temperature 0')
        self.assertEqual(40, llamarequest.body(dict(temperature=1), [1], 8, 40, 100)['top_k'])


    def test_a_streamed_answer_can_be_read_by_a_client(self):
        lines = [x for x in llamarequest.events(dict(role='assistant', content='a\n\nb'), 'length', dict(total_tokens=3), 'm').decode().split('\n\n') if x]; self.assertEqual('data: [DONE]', lines[-1])
        first, last = (json.loads(x[len('data: '):]) for x in lines[:-1]); self.assertEqual('a\n\nb', first['choices'][0]['delta']['content'], 'an empty line inside the text does not cut the event')
        self.assertEqual(('length', 3), (last['choices'][0]['finish_reason'], last['usage']['total_tokens']))


class PlainModelTest(unittest.TestCase):
    def add(self, **more):
        """A project folder with one GGUF model of an unknown kind in converted.json."""
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); (Path(folder.name) / 'config').mkdir()
        (Path(folder.name) / 'config/converted.json').write_text(json.dumps(dict(new=dict(dict(family='gguf', gguf='m.gguf', off=dict(effort='off', start=''), think_end='</think>'), **more))))
        return profiles.merge({}, folder.name)['new']

    def test_llama_cpp_serves_it_and_strata_refuses_it(self):
        p = self.add()(); self.assertEqual((0, ['m.gguf'], False), (p['drafts'], p['weights'], 'draft' in p))
        with self.assertRaisesRegex(ValueError, 'use the engine llama.cpp'): p['args'](1000)

    def test_a_draft_model_is_used_and_counted(self):
        p = self.add(draft='d.gguf')(); self.assertEqual((15, 'd.gguf', ['m.gguf', 'd.gguf']), (p['drafts'], p['draft'], p['weights']))

    def test_a_missing_file_name_is_an_error(self):
        with self.assertRaises(KeyError): profiles.merge({}, self.bad())['new']()

    def bad(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); (Path(folder.name) / 'config').mkdir(); (Path(folder.name) / 'config/converted.json').write_text('{"new": {"family": "gguf"}}'); return folder.name


if __name__ == '__main__': unittest.main()
