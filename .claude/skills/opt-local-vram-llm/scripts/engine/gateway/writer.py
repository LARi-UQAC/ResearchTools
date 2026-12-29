# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""Prepares the fast server of the writer role (local-writer) from files already on the disk. Downloads nothing, changes nothing in the installed Ollama.

Purpose: 1 join the draft layer of the base model; 2 write the output table in its new type; 3 put our engine in a separate copy of Ollama; 4 create the model there
under the SAME tag, with the same window and texts; 5 write the settings read by model_server.py. A step already done is not done again.
Usage: python writer.py [--dry-run] [--config FILE]
Exit: 0 ready, 2 refused (missing file, changed window), 1 a step failed.
Author: Martin Otis, with Claude. Date: 2026-12-28."""
import argparse, glob, json, os, re, shutil, socket, subprocess, sys, time, urllib.request
import draftlayer
from runner import ROOT, Refused, load, save

LIBRARIES = ('ggml-cuda.dll', 'cublas64_13.dll', 'cublasLt64_13.dll', 'cudart64_13.dll')   # Ollama looks for them in cuda_v13, the engine beside itself


def manifest(store, tag):
    """Purpose: the description of a tag in a model store, in the layout of today or in the older one. Inputs: store, tag. Output: path, None when the tag is absent."""
    name, _, version = tag.partition(':')
    for top in (('manifests-v2', 'ollama.com'), ('manifests', 'registry.ollama.ai')):
        f = os.path.join(store, *top, *(name.split('/') if '/' in name else ['library', name]), version or 'latest')
        if os.path.exists(f): return f


def model_file(store, tag):
    """Purpose: the weights of an installed Ollama tag. Inputs: model store, tag. Output: path. Raises Refused when the tag is absent."""
    f = manifest(store, tag)
    if not f: raise Refused(f'{tag} is not installed in Ollama')
    for x in load(f)['layers']:
        if x['mediaType'] == 'application/vnd.ollama.image.model': return os.path.join(store, 'blobs', x['digest'].replace(':', '-'))
    raise Refused(f'{tag} has no weights')


def modelfile(text, weights, parameters):
    """Purpose: the definition of the installed model with other weights and more parameters. Inputs: text of 'ollama show --modelfile', path, dictionary. Output: text.
    Raises Refused when a parameter would change the window, which belongs to the role."""
    if 'num_ctx' in parameters: raise Refused('the window belongs to the role: num_ctx is not a parameter here')
    if not re.search(r'^PARAMETER num_ctx \d+$', text, re.M): raise Refused('the installed model has no num_ctx: its window is unknown')
    text = re.sub(r'^FROM .*$', lambda _: 'FROM ' + weights.replace('\\', '/'), text, count=1, flags=re.M)
    more = '\n'.join(f'PARAMETER {k} {v}' for k, v in parameters.items()); return re.sub(r'^(PARAMETER num_ctx \d+)$', lambda m: m[1] + '\n' + more, text, count=1, flags=re.M)


class Server:
    """A temporary Ollama without any card, only to read or create a definition."""

    def __init__(self, program, store):
        """Inputs: ollama.exe, model store."""
        with socket.socket() as s: s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
        self.program, self.env = program, dict(os.environ, OLLAMA_HOST=f'127.0.0.1:{port}', OLLAMA_MODELS=store, CUDA_VISIBLE_DEVICES='-1', OLLAMA_NOPRUNE='1'); self.url = f'http://127.0.0.1:{port}/api/version'

    def __enter__(self):
        """Output: the server, ready. Raises RuntimeError after 30 s."""
        self.p = subprocess.Popen([self.program, 'serve'], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000 if os.name == 'nt' else 0); end = time.monotonic() + 30
        while time.monotonic() < end:
            try: urllib.request.urlopen(self.url, timeout=2).close(); return self
            except OSError: time.sleep(.3)
        self.__exit__(); raise RuntimeError('Ollama did not start')

    def __exit__(self, *_):
        """Stops the server and its children."""
        if os.name == 'nt': subprocess.run(['taskkill', '/PID', str(self.p.pid), '/T', '/F'], capture_output=True)
        else: self.p.terminate()
        self.p.wait(20)

    def run(self, *a):
        """Input: arguments of ollama. Output: its text. Raises RuntimeError on an error."""
        r = subprocess.run([self.program, *a], env=self.env, capture_output=True, encoding='utf-8', errors='replace', timeout=900)
        if r.returncode: raise RuntimeError(f"ollama {a[0]}: {(r.stderr or r.stdout).strip()[-300:]}")
        return r.stdout


def settings(c, card):
    """Purpose: the entry read by model_server.py. Inputs: configuration, UUID of the card. Output: dictionary."""
    host = f"127.0.0.1:{c['port']}"; env = dict(c['environment'], OLLAMA_HOST=host, OLLAMA_MODELS=c['store'], CUDA_VISIBLE_DEVICES=card)
    return dict(url='http://' + host, program=os.path.join(c['program'], 'ollama.exe'), arguments=['serve'], environment=env, start_timeout_s=c['startTimeoutS'], log=c['log'])


def prepare(c, dry):
    """Purpose: the five steps. Inputs: configuration, dry run. Raises Refused or RuntimeError."""
    x = os.path.expandvars; store = x(c['installedModels']); ollama = x(c['ollama']); model, base = model_file(store, c['tag']), model_file(store, c['base'])
    for f in (ollama, c['quantizer'], os.path.join(c['engine'], 'llama-server.exe'), c['ggufLibrary']):
        if not os.path.exists(f): raise Refused(f'missing: {f}. Run Build-Engine.ps1 -Name llama.cpp-rtx first')
    card = load(os.path.join(ROOT, 'config', 'machine.json'))['otherGpus'][c['card']]['gpuUuid']; joined, final = (os.path.join(c['files'], f'{n}.gguf') for n in ('joined', 'writer-' + c['outputTable']))
    program = os.path.join(c['program'], 'ollama.exe'); made = manifest(c['store'], c['tag'])
    todo = [n for n, done in (('draft layer', made or os.path.exists(joined) or os.path.exists(final)), ('output table', made or os.path.exists(final)), ('engine', os.path.exists(program)), ('model', made), ('settings', False)) if not done]
    print('Steps to run: ' + ', '.join(todo), flush=True)
    if dry: return
    os.makedirs(c['files'], exist_ok=True); os.makedirs(c['store'], exist_ok=True)
    if 'draft layer' in todo:
        try: draftlayer.join(model, base, joined, c['ggufLibrary'])
        except draftlayer.Refused as e: raise Refused(str(e))
        print('  draft layer joined', flush=True)
    if 'output table' in todo:
        r = subprocess.run([c['quantizer'], '--allow-requantize', '--output-tensor-type', c['outputTable'], joined, final + '.part', c['fileType'], '4'], env=dict(os.environ, CUDA_VISIBLE_DEVICES='-1'), capture_output=True, text=True, errors='replace', timeout=1800)
        if r.returncode: raise RuntimeError('quantizer: ' + (r.stderr or r.stdout).strip()[-300:])
        os.replace(final + '.part', final); os.remove(joined); print('  output table written', flush=True)
    if 'engine' in todo:
        lib = os.path.join(c['program'], 'lib', 'ollama'); os.makedirs(os.path.join(lib, 'cuda_v13'), exist_ok=True)
        for f in glob.glob(os.path.join(c['engine'], '*.exe')) + glob.glob(os.path.join(c['engine'], '*.dll')): shutil.copy2(f, lib)
        for f in LIBRARIES: shutil.copy2(os.path.join(c['engine'], f), os.path.join(lib, 'cuda_v13'))
        shutil.copy2(ollama, program); print('  engine installed', flush=True)   # last: its presence says that the folder is complete
    if 'model' in todo:
        with Server(ollama, store) as s: text = modelfile(s.run('show', '--modelfile', c['tag']), final, c['parameters'])
        f = os.path.join(c['files'], 'Modelfile')
        with open(f, 'w', encoding='utf-8', newline='\n') as o: o.write(text)
        with Server(program, c['store']) as s: s.run('create', c['tag'], '-f', f)
        os.remove(final); print('  model created', flush=True)   # the store has its own copy
    f = os.path.join(ROOT, c['settings']); d = load(f) if os.path.exists(f) else dict(comment='Own local server of a model, read by model_server.py. Machine-local, written by Install-Writer.ps1.', models={})
    d['models'][c['tag']] = settings(c, card); save(f, d); print(f"Ready: {c['tag']} answers at http://127.0.0.1:{c['port']} when local-writer asks.")


def main(argv=None):
    """Purpose: command line. Output: exit code (0 ready, 2 refused, 1 failure)."""
    p = argparse.ArgumentParser(); p.add_argument('--config', default=os.path.join(ROOT, 'config', 'writer.json')); p.add_argument('--dry-run', action='store_true'); a = p.parse_args(argv)
    try: prepare(load(a.config), a.dry_run); return 0
    except Refused as e: print(f'REFUSED: {e}'); return 2
    except (RuntimeError, OSError, subprocess.SubprocessError) as e: print(f'ERROR: {e}'); return 1


if __name__ == '__main__': sys.exit(main())
