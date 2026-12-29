# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Tokenizer and chat template read from a GGUF file.
Purpose: turn chat messages into token ids and ids into text for the Strata engines, which only speak token ids.
Check: python gguftok.py MODEL.gguf TEXTS.json compares with ids produced by llama.cpp. Exit 0 identical, 1 different."""
import json, re, struct, sys
from tokenizers import Tokenizer, AddedToken, Regex, decoders, models, pre_tokenizers

Z = {0: 'B', 1: 'b', 2: 'H', 3: 'h', 4: 'I', 5: 'i', 6: 'f', 7: '?', 10: 'Q', 11: 'q', 12: 'd'}
# Splitting rules, as in llama.cpp (src/llama-vocab.cpp): rule, and whether a whole word of the vocabulary wins over the merges.
QWEN35 = r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?[\p{L}\p{M}]+|\p{N}| ?[^\s\p{L}\p{M}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"
O200K = (r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]*[\p{Ll}\p{Lm}\p{Lo}\p{M}]+(?i:'s|'t|'re|'ve|'m|'ll|'d)?"
         r"|[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]+[\p{Ll}\p{Lm}\p{Lo}\p{M}]*(?i:'s|'t|'re|'ve|'m|'ll|'d)?"
         r"|\p{N}{1,3}| ?[^\s\p{L}\p{N}]+[\r\n/]*|\s*[\r\n]+|\s+(?!\S)|\s+")
SPLIT = {'qwen35': (QWEN35, False), 'qwen4': (QWEN35, True), 'inkling2': (O200K, True), 'llama4': (O200K, False)}


def metadata(path):
    """Inputs: path of a GGUF file. Output: dictionary of its metadata, arrays included."""
    with open(path, 'rb') as f:
        if f.read(4) != b'GGUF': raise ValueError(f'{path}: not a GGUF file')
        _, _, n = struct.unpack('<IQQ', f.read(20))
        text = lambda: f.read(struct.unpack('<Q', f.read(8))[0])
        def value(t):
            if t == 8: return text().decode('utf-8', 'replace')
            if t == 9:
                e, c = struct.unpack('<IQ', f.read(12))
                if e == 8: return [text().decode('utf-8', 'replace') for _ in range(c)]
                return list(struct.unpack(f'<{c}{Z[e]}', f.read(c * struct.calcsize(Z[e]))))
            return struct.unpack('<' + Z[t], f.read(struct.calcsize(Z[t])))[0]
        out = {}
        for _ in range(n):
            k = text().decode(); out[k] = value(struct.unpack('<I', f.read(4))[0])
        return out


def tokenizer(meta):
    """Inputs: metadata. Output: tokenizers.Tokenizer. Raises ValueError for an unknown splitting rule (never a silent guess)."""
    pre, tokens, types = meta.get('tokenizer.ggml.pre'), meta['tokenizer.ggml.tokens'], meta['tokenizer.ggml.token_type']
    if pre not in SPLIT: raise ValueError(f'unknown tokenizer rule: {pre}')
    t = Tokenizer(models.BPE({x: i for i, x in enumerate(tokens)}, [tuple(m.split(' ', 1)) for m in meta['tokenizer.ggml.merges']], ignore_merges=SPLIT[pre][1]))
    t.pre_tokenizer = pre_tokenizers.Sequence([pre_tokenizers.Split(Regex(SPLIT[pre][0]), 'isolated'), pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False)])
    t.decoder = decoders.ByteLevel()
    t.add_special_tokens([AddedToken(x, special=True, normalized=False) for x, k in zip(tokens, types) if k == 3])
    t.add_tokens([AddedToken(x, special=False, normalized=False) for x, k in zip(tokens, types) if k == 4])
    return t


if __name__ == '__main__':
    m = metadata(sys.argv[1]); print('rule', m.get('tokenizer.ggml.pre'), 'tokens', len(m['tokenizer.ggml.tokens']), 'eos', m.get('tokenizer.ggml.eos_token_id'), 'eot', m.get('tokenizer.ggml.eot_token_id'))
    t = tokenizer(m); bad = 0
    for c in json.load(open(sys.argv[2], encoding='utf-8-sig')):
        got = t.encode(c['text'], add_special_tokens=False).ids
        if got != c['ids']:
            i = next((i for i, (a, b) in enumerate(zip(got, c['ids'])) if a != b), min(len(got), len(c['ids']))); bad += 1
            print(c['id'], 'DIFFERENT at', i, len(got), len(c['ids']), [t.id_to_token(x) for x in got[i:i + 4]], [t.id_to_token(x) for x in c['ids'][i:i + 4]])
        elif t.decode(got, skip_special_tokens=False) != c['text']: bad += 1; print(c['id'], 'decoded text differs')
        else: print(c['id'], len(got), 'identical')
    sys.exit(bool(bad))
