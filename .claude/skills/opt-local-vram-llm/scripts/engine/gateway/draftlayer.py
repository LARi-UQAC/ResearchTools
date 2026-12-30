# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Joins the draft layer of a base model to a fine-tuned model of the same family that lost it. No language model runs.

Purpose: some fine-tuned models lose the multi-token prediction (MTP) layer of their base model. When the base model is on the disk, its layer can draft for
the fine-tuned one. The model checks every draft itself, so its answers stay its own; only the speed changes.
Usage: python draftlayer.py MODEL.gguf BASE.gguf OUT.gguf --library FOLDER   (FOLDER: gguf-py of the llama.cpp sources)
Exit: 0 written, 2 refused (another family or size, no draft layer in the base, one already in the model, OUT exists).
Author: Martin Otis, with Claude. Date: 2026-12-28."""
import argparse, os, sys

# Names in an Ollama file -> names that llama.cpp loads. True: the norm is stored 1 too low, because the converter of Ollama only raises names that end in "norm.weight".
SPECIAL = {'mtp.fc.weight': ('nextn.eh_proj.weight', False), 'mtp.pre_fc_norm_embedding.weight': ('nextn.enorm.weight', True),
           'mtp.pre_fc_norm_hidden.weight': ('nextn.hnorm.weight', True), 'mtp.norm.weight': ('nextn.shared_head_norm.weight', False)}
SAME = ('embedding_length', 'feed_forward_length', 'attention.head_count', 'attention.key_length', 'block_count')


class Refused(Exception):
    """The two files cannot be joined: exit 2, the message tells why."""


def draft_tensors(base, layer):
    """Purpose: the draft tensors under their llama.cpp names. Inputs: base (GGUFReader), layer (index of the added block). Output: list of (name, data, type).
    Raises Refused when an input norm is already corrected (a newer Ollama file: SPECIAL must then be reviewed)."""
    import numpy as np
    out = []
    for t in base.tensors:
        if not t.name.startswith('mtp.'): continue
        data = t.data
        if t.name in SPECIAL:
            tail, shift = SPECIAL[t.name]
            if shift:
                if float(np.mean(data)) > 0: raise Refused(f'{t.name} is already corrected in the base file')
                data = np.asarray(data, dtype=np.float32) + 1.0
        else: tail = t.name.split('.', 3)[3]
        out.append((f'blk.{layer}.{tail}', data, t.tensor_type))
    return out


def join(model, base, out, library):
    """Purpose: write the joined file. Inputs: the three paths, folder of gguf-py. Output: number of draft tensors. Raises Refused."""
    sys.path.insert(0, library)
    import numpy as np
    from gguf import GGMLQuantizationType, GGUFReader, GGUFValueType, GGUFWriter
    if os.path.exists(out): raise Refused(f'{out} exists')
    m, b = GGUFReader(model), GGUFReader(base); get = lambda r, k: r.fields[k].contents() if k in r.fields else None; arch = get(m, 'general.architecture')
    if arch != get(b, 'general.architecture'): raise Refused(f"different families: {arch} and {get(b, 'general.architecture')}")
    for k in SAME:
        x, y = get(m, f'{arch}.{k}'), get(b, f'{arch}.{k}')
        if x != y: raise Refused(f'{k}: {x} and {y}')
    if f'{arch}.nextn_predict_layers' in m.fields: raise Refused('the model already has a draft layer')
    extra = draft_tensors(b, get(m, f'{arch}.block_count'))
    if not extra: raise Refused(f'no draft layer in {base}')
    w = GGUFWriter(out + '.part', arch)
    for k, f in m.fields.items():
        if k.startswith('GGUF.') or k == 'general.architecture': continue
        v, kind = f.contents(), f.types[0]
        if k == f'{arch}.block_count': v += 1
        if k == f'{arch}.attention.head_count_kv' and isinstance(v, list): v = v + [max(v)]
        w.add_key_value(k, v, kind, sub_type=f.types[-1] if kind == GGUFValueType.ARRAY else None)
    w.add_uint32(f'{arch}.nextn_predict_layers', 1); plain = (GGMLQuantizationType.F32, GGMLQuantizationType.F16)
    for name, data, kind in [(t.name, t.data, t.tensor_type) for t in m.tensors] + extra: w.add_tensor(name, np.asarray(data), raw_dtype=None if kind in plain else kind)
    w.write_header_to_file(); w.write_kv_data_to_file(); w.write_tensors_to_file(); w.close(); os.replace(out + '.part', out); return len(extra)


def main(argv=None):
    """Purpose: command line. Output: exit code (0 written, 2 refused)."""
    p = argparse.ArgumentParser(); p.add_argument('model'); p.add_argument('base'); p.add_argument('out'); p.add_argument('--library', required=True); a = p.parse_args(argv)
    try: n = join(a.model, a.base, a.out, a.library)
    except Refused as x: print(f'REFUSED: {x}'); return 2
    print(f'{n} draft tensors joined: {a.out}'); return 0


if __name__ == '__main__': sys.exit(main())
