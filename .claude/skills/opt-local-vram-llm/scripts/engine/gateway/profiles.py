# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Engine profiles for llmserve.py: file paths, arguments and switches of each model. Data only."""
import datetime as dt, json, os, sys
import home
HERE = os.path.dirname(os.path.abspath(__file__))
BLOBS = os.path.expanduser(r'~\.ollama\models\blobs')
LIVE_S = 0.2   # seconds between two lines of the live file while a model writes: 7 lines in the 1.5 s that rt-dashboard uses for `now`
GLIMMER = BLOBS + r'\sha256-ded20b3bb3e98b9872a53e6e4c59b4b2e4c77d793c9559ac5c534d415addeb91'
DRAFT = BLOBS + r'\sha256-f60ab6dee1087d830cea161e8b9aa0190fe4e1dd857a78caa892aa2664f461d2'
QWEN = BLOBS + r'\sha256-daea797ee6a0390bb39e5326cc8655400d2adaff038a9ef663991723546af1f5'

GLIMMER_EYE = BLOBS + r'\sha256-7b7ccaf0d05732d42c6c41add16616086cffdf426c7c55b9460db82429da2827'
QWEN_EYE = BLOBS + r'\sha256-fa3362663e3f003bf4b5af85b263beab3f9ca2deb1375b4237445cba3e159b2e'

CONVERTED = home.data('converted'); SWIFT = home.data() + '\\downloads\\swift-qwen4-35b-a3b\\Swift-Qwen4-35B-A3B-'   # the first file holds the weights, the second the n-gram table


def machine(gpu=None, root=os.path.dirname(HERE)):
    """Purpose: settings of the card to use. Inputs: name of a card of 'otherGpus' in config\\machine.json (default: variable LLM_GPU, set by -Gpu of the scripts; empty for the first card), project folder. Output: dict. Raises ValueError for an unknown card."""
    m = home.load(home.config('machine.json', root))
    gpu = os.environ.get('LLM_GPU', '') if gpu is None else gpu
    if gpu and gpu not in m.get('otherGpus', {}): raise ValueError(f"unknown card {gpu}. Known: {', '.join(m.get('otherGpus', {}))}")
    return dict(m, **m['otherGpus'][gpu]) if gpu else m


CARD = machine()['gpuUuid']; MAX_C = machine()['maxTemperatureC']   # above MAX_C the guard stops the engine


def today(form):
    """Purpose: the date that a chat template writes in the prompt. Input: strftime format. Output: text. LLM_DATE (ISO date) replaces today: a measuring program sets it, because another date gives other answers and another speed.
    Raises ValueError when LLM_DATE is not a date."""
    d = os.environ.get('LLM_DATE'); return (dt.datetime.fromisoformat(d) if d else dt.datetime.now()).strftime(form)


def too_large(profile, card=None):
    """Purpose: refuse a model before it is loaded, instead of moving a part of it to the RAM or to another card. Inputs: profile, settings of the card. Output: the reason, None when the weights fit."""
    m = card or machine(); need = sum(os.path.getsize(f) for f in profile.get('weights', []) if os.path.exists(f)) // 2**20
    if need + m['vramMarginMiB'] > m['vramMiB']: return f"the model needs {need} MiB for its weights alone, {m['gpuName']} has {m['vramMiB']} MiB and {m['vramMarginMiB']} MiB stay free"


def engine(name, program=None, root=os.path.dirname(HERE)):
    """Purpose: path of an engine installed by Build-Engine.ps1. Inputs: name in config\\engines.json, other program of the same folder. Output: full path. Raises KeyError for an unknown engine."""
    read = lambda f: home.load(home.config(f, root)); e = read('engines.json')[name]
    if 'filePath' in e: return os.path.expandvars(e['filePath'])   # installed by its own program
    return os.path.join(read('machine.json')['enginesFolder'], e.get('folder', name), e['version'], program or e['executable'])


def version(exe, root=os.path.dirname(HERE)):
    """Input: path of an engine. Output: its name and version in config\\engines.json, or the path when it is not one of them."""
    with open(os.path.join(root, 'config', 'engines.json'), encoding='utf-8-sig') as f: known = json.load(f)
    for k, e in known.items():
        if isinstance(e, dict) and 'version' in e and os.path.normcase(os.path.dirname(engine(k, root=root))) == os.path.normcase(os.path.dirname(exe)): return f"{k} {e['version']}"
    return exe


def switches():
    """Output: the 35 speed switches of Qwen4 plus the 4 loading ones, from switches.json."""
    return json.load(open(os.path.join(HERE, 'switches.json'), encoding='utf-8'))


EXPERTS = str(40 * 256)   # all of them, 40 layers of 256: 'auto' keeps some on the disk when another model is on the card. The start fails when they do not fit
EYE_EXE = engine('strata-moe', 'strata-vision.exe')


def qwen(folder, table, exe=engine('strata-qwen4-rtx8000'), cache=0, eye=QWEN_EYE, block=4096, meta=None, more=None):
    """Inputs: converted folder, GGUF that holds the n-gram table, engine, number of prompt checkpoints, image part, tokens read at once (4096 beside another model, 8192 alone), file that holds the tokenizer when it is not the one of the table, extra switches. Output: profile."""
    return dict(exe=exe, gguf=meta or table, weights=[folder + r'\trunk40.gguf', folder + r'\pack\dense.bin'], ram=1400, env=dict(switches(), STRATA_PF_FUSED_SM75_Q4KD='1', **(more or {})), off={'effort': 'off', 'start': '</think>'},
                think_end='</think>', cancel='STOP', slots=lambda n: ['--batch', str(n)], vision=dict(args=['--vision'], reader=[EYE_EXE, '--mmproj', eye, '--gpu']), pin='I have *added these files to the chat*',
                args=lambda ctx: ['--serve', '--pack', folder + r'\pack', '--native', folder + r'\trunk40.gguf', '--native-dense-gguf', folder + r'\trunk40.gguf',
                      '--ple-gguf', table, '--ple-io', 'direct', '--expert-profile', folder + r'\expert-profile.bin', '--expert-cache', EXPERTS, '--mmap-experts', '--ssd-experts',
                      '--pool-workers', '1', '--prefill', str(block), '--no-prefill-borrow', '--mtp', folder + r'\mtp', '--spec', '4', '--spec-min-p', '0.3', '--max-context', str(ctx), '--kv', 'int8',
                      '--vram-reserve-mib', '512', '--prompt-cache', str(cache), '--conversation-cache-mib', '0', '--stats'])


def glimmer(k, tiles, model=GLIMMER, draft=DRAFT, eye=GLIMMER_EYE):
    """Inputs: number of drafts, weight tiles on or off, files of the model, of its draft model and of its image part. Output: profile."""
    return dict(exe=engine('strata-glimmer-rtx8000'), gguf=model, draft=draft, weights=[model, draft], ram=1500, env={'GLIMMER_TILES_SM75': '1', 'GLIMMER_SWA_ROLLBACK': '24576', 'GLIMMER_SPEC_MODE': 'ze', 'GLIMMER_SM75_INT8_PREFILL': '2', 'GLIMMER_VISION_GPU_FAST': '1'} if tiles else {},
                off={'effort': 'low', 'start': ' to=user<|message|>'}, think_end=' to=user<|message|>', marks=('<|start|>', '<|message|>'), cancel='STOP', slots=lambda n: ['--parallel', str(n)], vision=dict(args=['--mmproj', eye, '--vision-mode', 'gpu', '--image-cache-mib', '0', '--image-cache-disk-mib', '0']),
                args=lambda ctx: ['--serve', '--model', model, '--draft', draft, '--draft-k', str(k), '--suffix', '0', '--ctx', str(ctx), '--kv', 'fp16',
                      '--gpus', '1', '--cpu-ffn', '0', '--host-selector', '0', '--elastic', '0'])


def plain(m):
    """Purpose: any GGUF model, for llama.cpp only. Input: entry of converted.json with gguf, off (effort and start of the answer without thinking), think_end; draft (DFlash) or drafts (MTP tokens) when the model has them. Output: profile."""
    def only(ctx): raise ValueError('this model has no Strata profile: use the engine llama.cpp')
    return dict({k: m[k] for k in ('gguf', 'off', 'think_end')}, weights=[m['gguf'], *([m['draft']] if m.get('draft') else [])], env={}, args=only, drafts=m.get('drafts', 15 if m.get('draft') else 0), **(dict(draft=m['draft']) if m.get('draft') else {}))


PROFILES = {
    'glimmer': lambda: glimmer(15, True), 'glimmer-k7': lambda: glimmer(7, True),
    'glimmer-notiles': lambda: glimmer(15, False), 'glimmer-notiles-k7': lambda: glimmer(7, False),
    'qwen4-plain': lambda: dict(qwen(CONVERTED + r'\qwen4-q4km', QWEN), env=dict(STRATA_STAGER_RING='4', STRATA_STAGER_THREADS='2', STRATA_STAGER_SSD='0', STRATA_PREFILL_CPU_SHARE='0')),   # control: no speed switch
    'qwen4': lambda: qwen(CONVERTED + r'\qwen4-q4km', QWEN), 'qwen4-cache': lambda: qwen(CONVERTED + r'\qwen4-q4km', QWEN, cache=2),
    'swift-q6': lambda: qwen(CONVERTED + r'\swift-q6kxl', SWIFT + r'Q6_K_XL-00002-of-00002.gguf', meta=SWIFT + r'Q6_K_XL-00001-of-00002.gguf', more=dict(STRATA_PF_FUSED_Q6K='1')),
    'swift-q4t8': lambda: qwen(CONVERTED + r'\swift-q4km', SWIFT + r'Q6_K_XL-00002-of-00002.gguf', meta=SWIFT + r'Q4_K_M-00001-of-00002.gguf'),   # n-gram table of the Q6_K_XL file (more precise, read from disk to the card)
    'swift-q4': lambda: qwen(CONVERTED + r'\swift-q4km', SWIFT + r'Q4_K_M-00002-of-00002.gguf', meta=SWIFT + r'Q4_K_M-00001-of-00002.gguf'),
}


def merge(profiles, root=None):
    """Purpose: add the models written by Convert-Model.ps1 (config\\converted.json), then the settings measured by Optimize-Gateway.ps1 (config\\tuned.json).
    Inputs: table of profiles, folder that holds config (None: the data folder, home.py). Output: the same table. LLMSERVE_UNTUNED=1 leaves the measured settings out: the optimizer needs the plain profile.
    Raises: KeyError for a family without a profile function."""
    def read(name):
        f = os.path.join(root, 'config', name) if root else home.config(name)
        if os.path.exists(f): return home.load(f)
        if not root and name == 'tuned.json': print(f'note: no {f}, the models run without the settings measured by Optimize-Gateway.ps1', file=sys.stderr)
        return {}
    families = {'qwen4': lambda m: qwen(m['folder'], m['table'], meta=m.get('meta'), eye=m.get('eye') or QWEN_EYE, more=m.get('env')), 'glimmer': lambda m: glimmer(15, True, m['gguf'], m['draft'], m.get('eye') or GLIMMER_EYE), 'gguf': plain}
    for name, m in read('converted.json').items(): profiles[name] = lambda m=m, make=families[m['family']]: make(m)
    for name, t in ({} if os.environ.get('LLMSERVE_UNTUNED') == '1' else read('tuned.json')).items():
        if name not in profiles: continue   # a model that is not on this computer any more: asking for it is refused as unknown, the others still start
        def tuned(old=profiles[name], t=t):
            p = old(); return dict(p, env=dict(p['env'], **t['env']), args=lambda ctx: p['args'](ctx) + t['args'])
        profiles[name] = tuned
    return profiles


merge(PROFILES)
