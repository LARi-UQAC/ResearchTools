# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin Otis
# Created: 2026-12-29

"""Run a Python program written by a model without giving it the computer. Windows only, no administrator right.

How: an AppContainer (Windows refuses the network, and every file that is not explicitly shared) inside a job (limits of memory, number of processes, time;
nothing survives the end). The program gets its own folder, a private copy of Python and an empty environment: no key, no name, no path of the user.
Other languages (Go, Rust, Node): private copies too, on the path of the container only, with their libraries beside them because there is no network.
Usage: python sandbox.py --install                    once: private copy of Python in the folder of config\\sandbox.json
       python sandbox.py --install-tools              once: private copies of the other languages, those that are not there yet
       python sandbox.py --uninstall                  removes the container from Windows; the folder stays, delete it by hand
       python sandbox.py [--seconds N] [--source DIR] -- ARGUMENTS OF PYTHON     runs in a new copy of DIR (default: current folder)
Exit: code of the program; 124 too long; 2 refused (not installed); 1 failure. References: CreateProcessW, SECURITY_CAPABILITIES, JOBOBJECT_EXTENDED_LIMIT_INFORMATION (Microsoft Learn)."""
import argparse, ctypes as C, json, os, shutil, subprocess, sys, time, uuid
from ctypes import wintypes as W

HERE = os.path.dirname(os.path.abspath(__file__)); CONFIG = os.path.join(os.path.dirname(HERE), 'config', 'sandbox.json')
TOO_LONG = 124
K, U, A = (C.WinDLL(x, use_last_error=True) for x in ('kernel32', 'userenv', 'advapi32'))
P, S = C.c_void_p, C.c_size_t


class Startup(C.Structure): _fields_ = [('cb', W.DWORD), ('r', P), ('desktop', P), ('title', P), ('x', W.DWORD), ('y', W.DWORD), ('w', W.DWORD), ('h', W.DWORD), ('cx', W.DWORD), ('cy', W.DWORD), ('fill', W.DWORD), ('flags', W.DWORD), ('show', W.WORD), ('n', W.WORD), ('r2', P), ('stdin', W.HANDLE), ('stdout', W.HANDLE), ('stderr', W.HANDLE)]
class StartupEx(C.Structure): _fields_ = [('s', Startup), ('list', P)]
class Process(C.Structure): _fields_ = [('process', W.HANDLE), ('thread', W.HANDLE), ('pid', W.DWORD), ('tid', W.DWORD)]
class Capabilities(C.Structure): _fields_ = [('sid', P), ('caps', P), ('count', W.DWORD), ('r', W.DWORD)]
class Security(C.Structure): _fields_ = [('n', W.DWORD), ('d', P), ('inherit', W.BOOL)]
class Basic(C.Structure): _fields_ = [('t1', C.c_int64), ('t2', C.c_int64), ('flags', W.DWORD), ('wmin', S), ('wmax', S), ('processes', W.DWORD), ('affinity', S), ('priority', W.DWORD), ('sched', W.DWORD)]
class Limits(C.Structure): _fields_ = [('b', Basic), ('io', C.c_uint64 * 6), ('pmem', S), ('jmem', S), ('ppeak', S), ('jpeak', S)]


for lib, name, back, args in ((K, 'CreateJobObjectW', W.HANDLE, [P, P]), (K, 'SetInformationJobObject', W.BOOL, [W.HANDLE, C.c_int, P, W.DWORD]), (K, 'InitializeProcThreadAttributeList', W.BOOL, [P, W.DWORD, W.DWORD, C.POINTER(S)]),
                              (K, 'UpdateProcThreadAttribute', W.BOOL, [P, W.DWORD, S, P, S, P, P]), (K, 'CreateFileW', W.HANDLE, [W.LPCWSTR, W.DWORD, W.DWORD, P, W.DWORD, W.DWORD, P]),
                              (K, 'CreateProcessW', W.BOOL, [W.LPCWSTR, W.LPWSTR, P, P, W.BOOL, W.DWORD, W.LPWSTR, W.LPCWSTR, P, P]), (K, 'AssignProcessToJobObject', W.BOOL, [W.HANDLE, W.HANDLE]), (K, 'ResumeThread', W.DWORD, [W.HANDLE]),
                              (K, 'WaitForSingleObject', W.DWORD, [W.HANDLE, W.DWORD]), (K, 'GetExitCodeProcess', W.BOOL, [W.HANDLE, C.POINTER(W.DWORD)]), (K, 'TerminateJobObject', W.BOOL, [W.HANDLE, W.UINT]), (K, 'TerminateProcess', W.BOOL, [W.HANDLE, W.UINT]),
                              (K, 'CloseHandle', W.BOOL, [W.HANDLE]), (K, 'LocalFree', P, [P]), (A, 'ConvertSidToStringSidW', W.BOOL, [P, C.POINTER(W.LPWSTR)]), (A, 'FreeSid', P, [P]), (U, 'DeriveAppContainerSidFromAppContainerName', C.c_long, [W.LPCWSTR, C.POINTER(P)]),
                              (U, 'CreateAppContainerProfile', C.c_long, [W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, P, W.DWORD, C.POINTER(P)]), (U, 'DeleteAppContainerProfile', C.c_long, [W.LPCWSTR])):
    f = getattr(lib, name); f.restype, f.argtypes = back, args


def must(ok):
    """Purpose: stop at the first Windows call that fails, so a program never runs with less protection. Input: result of the call. Output: the same. Raises OSError."""
    if not ok or ok == W.HANDLE(-1).value: raise C.WinError(C.get_last_error())
    return ok


def settings(path=CONFIG):
    """Output: content of config\\sandbox.json."""
    with open(path, encoding='utf-8-sig') as f: return json.load(f)


def identity(name):
    """Purpose: identity of the container, computed from its name. Input: name. Output: (SID to free, SID as text)."""
    sid, text = P(), W.LPWSTR()
    if U.DeriveAppContainerSidFromAppContainerName(name, C.byref(sid)): raise OSError('no identity for the container ' + name)
    must(A.ConvertSidToStringSidW(sid, C.byref(text))); t = text.value; K.LocalFree(text); return sid, t


def register(name):
    """Purpose: make the container known to Windows for this user, needed before a program can start in it. Input: name. Raises OSError. Undone by --uninstall."""
    sid = P(); code = U.CreateAppContainerProfile(name, name, 'Programs written by a model, in the coding bench', None, 0, C.byref(sid)) & 0xFFFFFFFF
    if sid: A.FreeSid(sid)
    if code not in (0, 0x800700B7): raise OSError(f'the container was refused by Windows: 0x{code:08X}')   # the second one: it exists already


def install(c):
    """Purpose: private copy of Python with the packages of the settings, readable by the container, and the folder of the runs, writable. Input: settings. Output: None. Raises OSError, RuntimeError."""
    home = os.path.join(c['folder'], 'python'); runs = os.path.join(c['folder'], 'run'); part = home + '.part-' + uuid.uuid4().hex[:6]
    if os.path.exists(home): raise RuntimeError(f'{home} exists already. To install again, rename or delete this folder first')
    base = sys.base_prefix; site = os.path.join(base, 'Lib', 'site-packages'); missing = [m for m in c['packages'] if not os.path.exists(os.path.join(site, m))]
    if missing: raise RuntimeError(f"not installed for {sys.executable}: {', '.join(missing)}")
    os.makedirs(part); os.makedirs(runs, exist_ok=True); skip = shutil.ignore_patterns('__pycache__', 'tests')
    for f in os.listdir(base):
        if f.lower().endswith('.dll') or f == 'python.exe': shutil.copy(os.path.join(base, f), part)
    shutil.copytree(os.path.join(base, 'DLLs'), os.path.join(part, 'DLLs')); shutil.copytree(os.path.join(base, 'Lib'), os.path.join(part, 'Lib'), ignore=shutil.ignore_patterns(*c['libraryLeftOut']))
    for m in c['packages']:
        a, b = os.path.join(site, m), os.path.join(part, 'Lib', 'site-packages', m)
        if os.path.isdir(a): shutil.copytree(a, b, ignore=skip)
        else: os.makedirs(os.path.dirname(b), exist_ok=True); shutil.copy(a, b)
    register(c['container']); sid, text = identity(c['container']); A.FreeSid(sid)
    for folder, right in ((part, 'RX'), (runs, 'M')): subprocess.run(['icacls', folder, '/grant', f'*{text}:(OI)(CI)({right})', '/Q'], check=True, capture_output=True, timeout=300)
    os.rename(part, home)
    code, out = run(['-c', 'import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot, numpy; print("ready")'], None, c, 300, lambda box: shutil.copytree(os.path.join(box, 'mpl'), os.path.join(home, 'mpl')))   # list of fonts, made once
    if code or 'ready' not in out: raise RuntimeError('the private Python does not work: ' + out[-400:])


def install_tools(c):
    """Purpose: private copy of each language of the settings that is not installed yet, readable by the container. Input: settings. Output: names copied. Raises RuntimeError when a source is missing, OSError."""
    done = []; register(c['container']); sid, text = identity(c['container']); A.FreeSid(sid)
    for name, x in c['tools'].items():
        home, source = os.path.join(c['folder'], name), os.path.expandvars(x['from']); part = home + '.part-' + uuid.uuid4().hex[:6]
        if os.path.exists(home): continue
        if not os.path.exists(os.path.join(source, x['proof'])): raise RuntimeError(f"{name}: {os.path.join(source, x['proof'])} is missing")
        if x.get('only'):
            os.makedirs(part)
            for f in x['only']: shutil.copy(os.path.join(source, f), part)
        else: shutil.copytree(source, part, ignore=shutil.ignore_patterns(*x.get('leftOut', [])))
        subprocess.run(['icacls', part, '/grant', f'*{text}:(OI)(CI)(RX)', '/Q'], check=True, capture_output=True, timeout=600); os.rename(part, home); done.append(name)
    return done


def languages(c, box):
    """Purpose: what the programs of the container need to find the other languages. Inputs: settings, folder of the run. Output: (folders for the path, variables). Only what is installed; {home} is the private copy, {box} the folder of the run."""
    path, env = [], {}
    for name, x in c.get('tools', {}).items():
        home = os.path.join(c['folder'], name)
        if not os.path.exists(home): continue
        fill = lambda v: os.path.expandvars(v.replace('{home}', home).replace('{box}', box)); path += [fill(p) for p in x.get('path', [])]; env.update({k: fill(v) for k, v in x.get('env', {}).items()})
    return path, env


def remove(folder):
    """Purpose: delete a folder that an antivirus may hold for a moment. Input: folder. Output: True when it is gone after at most 6 s."""
    for _ in range(20):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder): return True
        time.sleep(0.3)
    return False


def run(arguments, source, c, seconds=None, after=None, files=(), program=None):
    """Purpose: run the private Python in a new folder that is deleted at the end. Inputs: arguments of Python, folder to copy into it (None: empty), settings, time limit,
    function called with the folder before its deletion, other files to put in the folder (a path, or a path and the folder of the project that receives it), program of an installed language instead of Python (such as go\\bin\\go.exe). Output: (exit code, text). Raises RuntimeError when not installed, OSError when the protection is refused."""
    home = os.path.join(c['folder'], 'python'); exe = os.path.join(c['folder'], program) if program else os.path.join(home, 'python.exe'); top = os.path.join(c['folder'], 'run', uuid.uuid4().hex[:12]); box = os.path.join(top, 'work')
    if not os.path.exists(exe): raise RuntimeError(f"{exe} is missing: python gateway\\sandbox.py --install{'-tools' if program else ''}")
    try:
        if source: shutil.copytree(source, box, ignore=shutil.ignore_patterns('.git', '.logs', '.aider*', '__pycache__', '.venv'))
        else: os.makedirs(box)
        for f in files:
            f, to = (f, '') if isinstance(f, str) else f; to = os.path.join(box, to); os.makedirs(to, exist_ok=True); shutil.copy(f, to)
        for name, text in c.get('runFiles', {}).items():   # settings of a tool, beside the project and not in it
            os.makedirs(os.path.dirname(os.path.join(top, name)), exist_ok=True)
            with open(os.path.join(top, name), 'w', encoding='utf-8') as f: f.write(text.replace('{folder}', c['folder'].replace('\\', '/')))
        if os.path.exists(os.path.join(home, 'mpl')): shutil.copytree(os.path.join(home, 'mpl'), os.path.join(box, 'mpl'), dirs_exist_ok=True)
        code = start([exe, *arguments], box, top + '.txt', c, seconds or c['seconds'])
        with open(top + '.txt', encoding='utf-8', errors='replace') as f: text = f.read(c['outputKiB'] * 1024)
        if after: after(box)
        return code, text
    finally:
        remove(top)
        if os.path.exists(top + '.txt'): os.remove(top + '.txt')


def start(command, box, output, c, seconds):
    """Purpose: start one program in the container and the job, wait, and end everything it started. Inputs: command, its folder, file for its text, settings, limit. Output: exit code or TOO_LONG. Raises OSError."""
    local = os.path.join(os.path.dirname(box), 'local'); os.makedirs(os.path.join(local, 'Packages', c['container'], 'AC', 'Temp'), exist_ok=True)   # Windows sends the temporary files of a container there
    more, own = languages(c, box); env = dict(own, SystemRoot=os.environ['SystemRoot'], PATH=';'.join([os.path.dirname(command[0]), os.path.join(c['folder'], 'python'), *more, os.path.join(os.environ['SystemRoot'], 'System32')]), TEMP=box, TMP=box, HOME=box, USERPROFILE=box, LOCALAPPDATA=local, APPDATA=local,
               MPLBACKEND='Agg', MPLCONFIGDIR=os.path.join(box, 'mpl'), PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1', OPENBLAS_NUM_THREADS='4')
    block = C.create_unicode_buffer(''.join(f'{k}={v}\0' for k, v in sorted(env.items(), key=lambda x: x[0].upper())) + '\0'); sid, _ = identity(c['container']); open_, job, p = [], None, Process()
    try:
        shared = Security(C.sizeof(Security), None, True); h = lambda path, access, how: open_.append(must(K.CreateFileW(path, access, 3, C.byref(shared), how, 0x80, None))) or open_[-1]
        out, nul = h(output, 0x40000000, 2), h('NUL', 0x80000000, 3)
        job = must(K.CreateJobObjectW(None, None)); l = Limits(); l.b.flags = 0x2000 | 0x200 | 0x8 | 0x400; l.b.processes = c['processes']; l.jmem = c['memoryMiB'] << 20   # end with the job, memory, processes, no error window
        if c.get('processors'): l.b.flags |= 0x10; l.b.affinity = sum(1 << n for n in c['processors'])
        if c.get('belowNormalPriority'): l.b.flags |= 0x20; l.b.priority = 0x4000
        must(K.SetInformationJobObject(job, 9, C.byref(l), C.sizeof(l))); ui = W.DWORD(0xFF); must(K.SetInformationJobObject(job, 4, C.byref(ui), 4))   # no clipboard, no window of another program, no log-off
        n = S(); K.InitializeProcThreadAttributeList(None, 2, 0, C.byref(n)); room = C.create_string_buffer(n.value); must(K.InitializeProcThreadAttributeList(room, 2, 0, C.byref(n)))
        cap = Capabilities(sid, None, 0, 0); handles = (W.HANDLE * 2)(out, nul)   # no capability at all: no network
        must(K.UpdateProcThreadAttribute(room, 0, 0x20009, C.byref(cap), C.sizeof(cap), None, None)); must(K.UpdateProcThreadAttribute(room, 0, 0x20002, handles, C.sizeof(handles), None, None))
        x = StartupEx(); x.s.cb = C.sizeof(x); x.s.flags = 0x100; x.s.stdin, x.s.stdout, x.s.stderr = nul, out, out; x.list = C.cast(room, P)
        must(K.CreateProcessW(command[0], C.create_unicode_buffer(subprocess.list2cmdline(command)), None, None, True, 0x4 | 0x400 | 0x80000 | 0x08000000, block, box, C.byref(x), C.byref(p)))   # suspended until it is in the job
        try: must(K.AssignProcessToJobObject(job, p.process))
        except OSError: K.TerminateProcess(p.process, 1); raise
        must(K.ResumeThread(p.thread) != 0xFFFFFFFF); late = K.WaitForSingleObject(p.process, int(seconds * 1000)) != 0; code = W.DWORD(); must(K.GetExitCodeProcess(p.process, C.byref(code)))
        K.TerminateJobObject(job, 1); K.WaitForSingleObject(p.process, 5000); return TOO_LONG if late else C.c_int32(code.value).value
    finally:
        for x in [*open_, job, p.process, p.thread]:
            if x: K.CloseHandle(x)
        A.FreeSid(sid)


def main(argv=None):
    """Purpose: command line. Output: exit code, see the header."""
    argv = list(sys.argv[1:] if argv is None else argv); cut = argv.index('--') if '--' in argv else len(argv)
    a = argparse.ArgumentParser(); a.add_argument('--install', action='store_true'); a.add_argument('--install-tools', action='store_true'); a.add_argument('--uninstall', action='store_true'); a.add_argument('--program'); a.add_argument('--seconds', type=int); a.add_argument('--source', default='.'); a.add_argument('--config', default=CONFIG); a = a.parse_args(argv[:cut])
    try:
        c = settings(a.config)
        if a.install: install(c); print('Installed in ' + c['folder']); return 0
        if a.install_tools: print('Installed: ' + (', '.join(install_tools(c)) or 'nothing new')); return 0
        if a.uninstall: U.DeleteAppContainerProfile(c['container']); print('Removed: container ' + c['container']); return 0
        if not argv[cut + 1:]: print('REFUSED: no program after --'); return 2
        code, text = run(argv[cut + 1:], os.path.abspath(a.source), c, a.seconds, program=a.program); sys.stdout.reconfigure(encoding='utf-8', errors='replace'); print(text)
        if code == TOO_LONG: print(f"STOPPED: more than {a.seconds or c['seconds']} s")
        return code
    except RuntimeError as x: print(f'REFUSED: {x}'); return 2
    except (OSError, subprocess.SubprocessError, shutil.Error) as x: print(f'ERROR: {x}'); return 1


if __name__ == '__main__': sys.exit(main())
