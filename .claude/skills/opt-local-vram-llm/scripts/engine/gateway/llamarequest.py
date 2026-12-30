# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-12-29

"""Requests of llamaserve.py: what is refused, and the body sent to llama-server. No card, no engine: tested offline (Test\\test_llamaserve.py)."""
import json, time


def text_only(messages):
    """Purpose: this server reads text. Input: OpenAI messages. Output: the same messages with each content as one text. Raises ValueError for a picture: it is refused, never ignored."""
    def one(c):
        if not isinstance(c, list): return c
        if any(x.get('type') != 'text' for x in c): raise ValueError('this engine was started for text only: pictures are refused')
        return ''.join(x['text'] for x in c)
    return [dict(m, content=one(m.get('content'))) for m in messages]


def body(q, ids, context, top_k, limit):
    """Purpose: body of a /completion request. Inputs: OpenAI request, token ids of the prompt, context window, top_k of the model, output limit when the request gives none.
    Output: dict. Raises ValueError when the prompt does not fit in the window: it is never shortened."""
    if len(ids) >= context: raise ValueError(f'the prompt has {len(ids)} tokens, the window {context}')
    t = q.get('temperature') or 0; stops = [q['stop']] if isinstance(q.get('stop'), str) else list(q.get('stop') or [])
    b = dict(prompt=ids, n_predict=int(q.get('max_completion_tokens') or q.get('max_tokens') or limit), temperature=t, seed=q.get('seed') or 1, cache_prompt=True, return_tokens=True)
    if t: b.update(top_p=q.get('top_p') or .95, top_k=int(q.get('top_k') or top_k or 0), min_p=0)
    return dict(b, stop=stops) if stops else b


def events(message, finish, usage, model):
    """Purpose: a streamed answer for a client that asked for one. The engine is measured on complete answers, so the text comes in one piece at the end, never as plain JSON the client cannot read.
    Inputs: OpenAI message, reason of the end, token counts, model name. Output: bytes of a text/event-stream."""
    made = dict(id=f'r{time.time_ns()}', object='chat.completion.chunk', created=int(time.time()), model=model)
    lines = [dict(made, choices=[dict(index=0, delta=message, finish_reason=None)]), dict(made, choices=[dict(index=0, delta={}, finish_reason=finish)], usage=usage)]
    return b''.join(b'data: ' + json.dumps(x).encode() + b'\n\n' for x in lines) + b'data: [DONE]\n\n'
