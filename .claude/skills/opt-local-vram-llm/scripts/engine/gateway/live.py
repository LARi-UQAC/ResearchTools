# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""What a model does now, for a page that shows it: LABEL-live.csv, one line `time,phase,tokens written since the start`.
Phases: reading (the prompt), writing, idle. One line at each change of phase, and at most one every `every` seconds while the model writes."""
import datetime as dt, threading, time


class Live:
    """The file of one server. Several requests can be in progress: the phase is writing when one of them writes, else reading, else idle."""

    def __init__(self, path, every):
        """Inputs: path of the file, replaced; every, seconds between two lines while writing."""
        self.every, self.total, self.now, self.next, self.lock = every, 0, {}, 0.0, threading.Lock()
        self.file = open(path, 'w', encoding='ascii', buffering=1); self._line()

    def _line(self):
        phases = self.now.values(); phase = 'writing' if 'writing' in phases else 'reading' if 'reading' in phases else 'idle'
        try: self.file.write(f"{dt.datetime.now().isoformat(timespec='microseconds')},{phase},{self.total}\n")
        except (OSError, ValueError): pass   # a display: a full disk or a closed file never stops an answer
        self.next = time.perf_counter() + self.every

    def start(self, key):
        """Purpose: a request arrives and its prompt is read. Input: key, any name of this request."""
        with self.lock: self.now[key] = 'reading'; self._line()

    def token(self, key):
        """Purpose: count one token of a request. Input: its key."""
        with self.lock:
            first = self.now.get(key) != 'writing'; self.now[key] = 'writing'; self.total += not first   # the first token ends the reading: the time of writing starts with it
            if first or time.perf_counter() >= self.next: self._line()

    def end(self, key):
        """Purpose: a request is over, also after an error. Input: its key."""
        with self.lock:
            if self.now.get(key) == 'writing': self._line()   # the last tokens belong to the writing
            self.now.pop(key, None); self._line()

    def close(self): self.file.close()
