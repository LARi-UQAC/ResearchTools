# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Data folder of the engines, named by the variable RT_ENGINE_HOME. It holds what belongs to one computer and never enters the repository:
engines, models, converted files, results\\, state\\, and config\\ with machine.json, tuned.json, converted.json, gateway.json and models\\.
The settings files of this project write %RT_ENGINE_HOME% for that folder. Same rules in lib\\EngineHome.ps1 for PowerShell."""
import json, os, re, sys

KEY = 'RT_ENGINE_HOME'; MARK = f'%{KEY}%'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWN = ('machine.json', 'tuned.json', 'converted.json')   # always in the data folder; gateway.json only when an optimizer wrote one


class NotReady(SystemExit):
    """The data folder or a file of this computer is missing: the message is shown and the program ends with exit code 2 (refused)."""

    def __init__(self, message):
        """Purpose: show the reason, then ask for exit code 2. Input: message (str)."""
        print('REFUSED: ' + message, file=sys.stderr); super().__init__(2); self.message = message


def folder():
    """Purpose: the data folder. Inputs: None (variable RT_ENGINE_HOME). Output: full path (str), without a final slash.
    Raises: NotReady when the variable is not set, is not a full path, or names a folder that does not exist."""
    h = os.environ.get(KEY, '').strip()
    if not h: raise NotReady(f'{KEY} is not set. It names the data folder of the engines (engines, models, settings of this computer, results), for example D:\\engines')
    if not re.match(r'[A-Za-z]:[\\/]|[\\/]', h): raise NotReady(f'{KEY} must be a full path, it is: {h}')
    if not os.path.isdir(h): raise NotReady(f'{KEY} names a folder that does not exist: {h}')
    return h.rstrip('\\/')


def data(*names):
    """Purpose: a path in the data folder. Input: names (str) under it. Output: full path (str), which may not exist. Raises: NotReady."""
    return os.path.join(folder(), *names)


def config(name, root=ROOT):
    """Purpose: where a settings file is read. Inputs: name (str), project folder (str). Output: full path (str): the data folder for the files of this
    computer, and for gateway.json when it holds one; the project otherwise. Raises: NotReady."""
    if name in OWN or (name == 'gateway.json' and os.path.exists(data('config', name))): return data('config', name)
    return os.path.join(root, 'config', name)


def fill(text):
    """Purpose: put the data folder in a JSON text. Input: text (str). Output: text (str). Raises: NotReady when the text needs the folder and it is missing."""
    return text.replace(MARK, json.dumps(folder())[1:-1]) if MARK in text else text


def load(path):
    """Purpose: read a JSON settings file. Input: path (str). Output: its content. Raises: NotReady when it is missing, ValueError when it is not JSON."""
    if not os.path.exists(path):
        more = '. Copy config\\machine.example.json there and write your cards in it (nvidia-smi -L)' if os.path.basename(path) == 'machine.json' else ''
        raise NotReady(f'missing file: {path}{more}')
    with open(path, encoding='utf-8-sig') as f: return json.loads(fill(f.read()))
