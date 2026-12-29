# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""Prepares a model file for the Strata engines and records it, without any language model.

Purpose: read the kind of model in the GGUF file, run the conversion steps of config\\convert.json that are not done yet, record the result in
config\\converted.json. The gateway and Optimize-Gateway.ps1 then know the model by its name.
Usage: python convert.py NAME MODEL.gguf [--draft FILE.gguf] [--draft-folder FOLDER --draft-sha256 HASH] [--dry-run]
  --draft         draft model of a Glimmer (GGUF).      --draft-folder  DFlash2 draft model of a Qwen4 (model.safetensors and config.json).
Exit: 0 ready, 2 refused (unknown kind of model, missing file, wrong checksum, no space), 1 a step failed."""
import argparse, glob, hashlib, os, re, shutil, subprocess, sys
import gguftok
from runner import ROOT, Refused, load, save

RECORD = os.path.join(ROOT, 'config', 'converted.json')


def parts(path):
    """Input: model file, or first file of a model in several files. Output: all its files in order. Raises Refused when one is missing."""
    m = re.search(r'-(\d{5})-of-(\d{5})\.gguf$', path)
    if not m: files = [path]
    else: files = [path[:m.start()] + f'-{i:05d}-of-{m[2]}.gguf' for i in range(1, int(m[2]) + 1)]
    for f in files:
        if not os.path.exists(f): raise Refused(f'missing file: {f}')
    return files


def step(command, folder, log):
    """Purpose: run one conversion program at low priority. Inputs: command, its folder, text file of its messages. Raises RuntimeError when it fails."""
    with open(log, 'w', encoding='utf-8') as f: r = subprocess.run(command, cwd=folder, stdout=f, stderr=subprocess.STDOUT, creationflags=0x4000 if os.name == 'nt' else 0)
    if r.returncode:
        with open(log, encoding='utf-8', errors='replace') as f: raise RuntimeError(' '.join(f.read().strip().splitlines()[-3:])[:500] or f'exit {r.returncode}')


def convert(a, c):
    """Purpose: the whole preparation. Inputs: command line, settings. Output: the record. Raises Refused or RuntimeError."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*', a.name): raise Refused('a name holds letters, digits, dots and dashes only')
    files = parts(os.path.abspath(a.gguf)); kind = gguftok.metadata(files[0]).get('general.architecture'); k = c['architectures'].get(kind)
    if not k: raise Refused(f"no conversion for the kind of model '{kind}'. Known: {', '.join(c['architectures'])}")
    record = dict(family=k['family'], source=files[0]); out = os.path.join(c['converted'], a.name); todo = []
    if k['family'] == 'glimmer':
        if not a.draft or not os.path.exists(a.draft): raise Refused('a Glimmer needs its draft model: --draft FILE.gguf')
        record.update(gguf=files[0], draft=os.path.abspath(a.draft))
    else:
        record.update(folder=out, meta=files[0], table=files[-1])
        for s in k['steps']:
            if not os.path.exists(os.path.join(out, s['makes'])): todo.append(s)
    if todo:
        if not os.path.isdir(c['sources']): raise Refused(f"conversion programs not found: {c['sources']}. Run Build-Engine.ps1 -Name strata-glimmer-rtx8000 first")
        need = os.path.getsize(files[0]) * c['spaceFactor']; free = shutil.disk_usage(os.path.splitdrive(os.path.abspath(out))[0] + os.sep).free
        if free < need: raise Refused(f'{need / 1e9:.0f} GB needed, {free / 1e9:.0f} GB free')
    pack = os.path.join(c['converted'], a.name + '-dflash2.pack')
    if a.draft_folder:
        if k['family'] != 'qwen4': raise Refused('--draft-folder is for a Qwen4')
        w = os.path.join(a.draft_folder, 'model.safetensors')
        for f in (w, os.path.join(a.draft_folder, 'config.json')):
            if not os.path.exists(f): raise Refused(f'missing file: {f}')
        if not a.draft_sha256: raise Refused('--draft-folder needs --draft-sha256, given by the page of the model')
        with open(w, 'rb') as f: h = hashlib.file_digest(f, 'sha256').hexdigest()
        if h != a.draft_sha256.lower(): raise Refused(f'wrong checksum of {w}: {h}')
        record['draftPack'] = pack.replace('\\', '/')
    print(f"{a.name}: {kind}, {len(files)} file(s). Steps to run: {', '.join(s['name'] for s in todo) or 'none'}" + (', draft model' if a.draft_folder and not os.path.exists(pack) else ''), flush=True)
    if a.dry_run: return record
    os.makedirs(out, exist_ok=True)
    for s in todo:
        part = os.path.join(out, s['makes'])
        try: step([sys.executable, '-B'] + [x.format(gguf=files[0], out=out) for x in s['arguments']], c['sources'], os.path.join(out, s['name'] + '.log'))
        except RuntimeError as x:   # a half-written part would be taken for a finished one at the next run
            if os.path.exists(part): os.replace(part, part + '.failed-' + str(os.getpid()))
            raise RuntimeError(f"step {s['name']}: {x}")
        if not os.path.exists(part): raise RuntimeError(f"step {s['name']} ended without writing {part}")
        print(f"  {s['name']} done", flush=True)
    if a.draft_folder and not os.path.exists(pack):
        step([sys.executable, '-B', 'tools/dflash2_pack.py', w, os.path.join(a.draft_folder, 'config.json'), pack + '.part', '--q4_0'], c['sources'], pack + '.log'); os.replace(pack + '.part', pack); print('  draft model done', flush=True)
    known = load(RECORD) if os.path.exists(RECORD) else {}; known[a.name] = record; save(RECORD, known); return record


def main(argv=None):
    """Purpose: command line. Output: exit code (0 ready, 2 refused, 1 failure)."""
    p = argparse.ArgumentParser(); p.add_argument('name'); p.add_argument('gguf'); p.add_argument('--draft'); p.add_argument('--draft-folder'); p.add_argument('--draft-sha256'); p.add_argument('--dry-run', action='store_true'); a = p.parse_args(argv)
    try:
        convert(a, load(os.path.join(ROOT, 'config', 'convert.json'))); print('Nothing was written.' if a.dry_run else f'Ready. Next: .\\Optimize-Gateway.ps1 -Model {a.name}'); return 0
    except Refused as x: print(f'REFUSED: {x}'); return 2
    except (RuntimeError, OSError, KeyError, ValueError) as x: print(f'ERROR: {type(x).__name__}: {x}'); return 1


if __name__ == '__main__': sys.exit(main())
