# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
# SPDX-FileContributor: Martin J.-D. Otis
# Created: 2026-11-13

import json
import logging
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# Add loop-engineer scripts to path
_LOOP_ENGINEER_SCRIPTS = Path(__file__).resolve().parent.parent.parent / "loop-engineer" / "scripts"
if str(_LOOP_ENGINEER_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_LOOP_ENGINEER_SCRIPTS))

from bridge_text import strip_reasoning, unwrap_sole_code_fence, ReasoningAnomalyError
from bridge_images import ImageError, attach_images

logger = logging.getLogger(__name__)


def _truncate_count_over_budget(window: int) -> None:
    """
    Purpose: Raise NotRun("over_budget") for the truncation signature.
    Details: When the prompt exceeds the window the bridge's own truncation guard raises
        BridgeError.  This helper translates it into a NotRun that the grader understands,
        so the whole-report count falls through to keyword page selection.
    Inputs:
        window (int): The context window (num_ctx) the probe was called with.
    Outputs:
        Never returns: raises NotRun("over_budget").
    Raises:
        NotRun: kind "over_budget" with a fixed reason that names the window and the
            truncation signature (num_ctx // 2 + 2), never any report text.
    """
    sig = window // 2 + 2
    raise NotRun("over_budget",
                 f"prompt exceeds the context window ({window}); "
                 f"the daemon truncated the probe to {sig} tokens (num_ctx // 2 + 2)")


class NotRun(RuntimeError):
    """Raised when a model call cannot be completed."""
    def __init__(self, kind: str, reason: str):
        super().__init__(f"NotRun({kind}): {reason}")
        self.kind = kind
        self.reason = reason
        self.retryable = kind in ("unparsable", "invalid", "timeout")


# HTTP status codes that carry a meaning of their own here (protocol constants, not configuration).
HTTP_REQUEST_TIMEOUT = 408
HTTP_CLIENT_ERROR_FIRST = 400
HTTP_CLIENT_ERROR_LAST = 499

# What a socket read or connect raises when it runs out of time. socket.timeout is an alias of TimeoutError from
# Python 3.10 on; it is listed for the interpreters before that.
_TIMEOUT_TYPES = (TimeoutError, socket.timeout)


def _cause_chain(exc: BaseException) -> List[BaseException]:
    """
    Purpose: List an exception and each exception it was raised from, in order.
    Details: The real client raises its own error `from` the transport error, so the kind sits one or two links
        down the __cause__ chain. A set of seen identities stops a cycle; a chain is otherwise finite.
    Inputs:
        exc (BaseException): the exception that reached the bridge.
    Outputs:
        List[BaseException]: exc first, then its causes, each listed once.
    """
    chain: List[BaseException] = []
    seen = set()
    current: Optional[BaseException] = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__
    return chain


def _is_timeout(link: BaseException) -> bool:
    """
    Purpose: Tell whether one link of a failure chain is a timeout.
    Details: urllib reports a connect timeout as a URLError whose reason is the timeout, so that reason counts.
        An HTTPError is a URLError too, and is judged by its status code instead, never here.
    Inputs:
        link (BaseException): one exception of the chain.
    Outputs:
        bool: True for a timeout error or a URLError whose reason is one.
    """
    if isinstance(link, _TIMEOUT_TYPES):
        return True
    if isinstance(link, urllib.error.HTTPError):
        return False
    if isinstance(link, urllib.error.URLError):
        return isinstance(link.reason, _TIMEOUT_TYPES)
    return False


def classify_transport_error(exc: BaseException) -> NotRun:
    """
    Purpose: Name the kind of a failed transport call, so the grading batch can tell a slow model from a dead daemon.
    Details: A timeout is kind "timeout" and retryable: the daemon was reached and the model is slow. An HTTP 408
        is the server's own request timeout and is the same kind. Any other 4xx answer is "bad_request": the
        request was refused, and sending it again changes nothing. Everything else (a refused connection, a name
        that does not resolve, a daemon that is down, a 5xx) stays "unreachable" and is not retryable.
        The message names the kind and the classes of the chain, never the text of an error, since that text can
        quote the request or the reply, and the log and the reasons must hold no report text.
    Inputs:
        exc (BaseException): the exception the transport raised, with its causes.
    Outputs:
        NotRun: the classified refusal, for the caller to raise.
    """
    chain = _cause_chain(exc)
    names = " <- ".join(link.__class__.__name__ for link in chain)
    if any(_is_timeout(link) for link in chain):
        return NotRun("timeout", f"the daemon did not answer in time ({names})")
    for link in chain:
        if isinstance(link, urllib.error.HTTPError):
            if link.code == HTTP_REQUEST_TIMEOUT:
                return NotRun("timeout", f"the daemon timed out the request ({names})")
            if HTTP_CLIENT_ERROR_FIRST <= link.code <= HTTP_CLIENT_ERROR_LAST:
                return NotRun("bad_request", f"the daemon refused the request with HTTP {link.code} ({names})")
    return NotRun("unreachable", f"the daemon could not be reached ({names})")


def _now_iso() -> str:
    """
    Purpose: The default clock of this module, a UTC ISO 8601 stamp to the millisecond.
    Details: Milliseconds, not seconds: a grading run makes calls back to back, and a start record
        stamped in the same second as the previous end would not read as generating.
    Inputs: None.
    Outputs: str: for example 2026-11-15T16:30:05.123+00:00. A caller may inject another clock (R19).
    """
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _write_log(deps: Any, record: Dict[str, Any]) -> None:
    """
    Purpose: Hand one bridge log record to the deps object when it can write one.
    Details: The log only feeds the dashboard, so any failure of the writer is reported on the logger and the
        call goes on.
        A deps object without a callable `log` writes nothing, which keeps every test fake working.
    Inputs:
        deps: the deps object of the call.
        record (dict): the log record.
    Outputs: None.
    """
    write = getattr(deps, "log", None)
    if not callable(write):
        return
    try:
        write(record)
    except Exception as exc:  # noqa: BLE001 - best effort by design, and reported
        logger.warning("[UGS-BRIDGE] bridge log not written: %s: %s", exc.__class__.__name__, exc)


def validate_answer(answer: Any, schema: Dict[str, Any]) -> List[str]:
    """
    Purpose: Validate an answer against a JSON schema.
    Inputs:
        answer: The answer to validate.
        schema: The JSON schema.
    Outputs:
        List of error strings. Empty if valid.
    """
    errors: List[str] = []
    
    def _validate(value: Any, sch: Dict[str, Any], path: str) -> None:
        expected_types = sch.get("type")
        if expected_types:
            if isinstance(expected_types, str):
                expected_types = [expected_types]
            
            type_ok = False
            for t in expected_types:
                if t == "object" and isinstance(value, dict):
                    type_ok = True
                    break
                elif t == "array" and isinstance(value, list):
                    type_ok = True
                    break
                elif t == "string" and isinstance(value, str):
                    type_ok = True
                    break
                elif t == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
                    type_ok = True
                    break
                elif t == "integer" and isinstance(value, int) and not isinstance(value, bool):
                    type_ok = True
                    break
                elif t == "boolean" and isinstance(value, bool):
                    type_ok = True
                    break
                elif t == "null" and value is None:
                    type_ok = True
                    break
            
            if not type_ok:
                errors.append(f"{path}: expected type {expected_types}, got {type(value).__name__}")
                return # No point checking further properties if type is wrong

        if "enum" in sch and value not in sch["enum"]:
            errors.append(f"{path}: value not in the allowed enum")

        if "minimum" in sch and isinstance(value, (int, float)) and not isinstance(value, bool):
            if value < sch["minimum"]:
                errors.append(f"{path}: value below the minimum {sch['minimum']}")

        if "maximum" in sch and isinstance(value, (int, float)) and not isinstance(value, bool):
            if value > sch["maximum"]:
                errors.append(f"{path}: value above the maximum {sch['maximum']}")

        if isinstance(value, dict):
            for req in sch.get("required", []):
                if req not in value:
                    errors.append(f"{path}: missing required property '{req}'")
            
            for key, sub_schema in sch.get("properties", {}).items():
                if key in value:
                    _validate(value[key], sub_schema, f"{path}.{key}" if path else key)

        if isinstance(value, list):
            if "minItems" in sch and len(value) < sch["minItems"]:
                errors.append(f"{path}: array has {len(value)} items, less than minItems {sch['minItems']}")
            
            if "items" in sch:
                for i, item in enumerate(value):
                    _validate(item, sch["items"], f"{path}[{i}]")

    _validate(answer, schema, "")
    return errors


def _tag_key(name: str) -> str:
    """A model name as the daemon lists it: a tag with no version is the `latest` one."""
    return name if ":" in name else name + ":latest"


class Residency:
    """
    Keeps one model on the graphics card at a time (owner, 2026-12-17): the voice panel of the dashboard needs the card for its
    own language and speech models, so a run never loads a model beside another one. Before a request for a model with a
    context window, every other model the daemon holds is unloaded and the unload is read back from the daemon (R9), and the
    same model with another context window is unloaded too, since the daemon would otherwise keep two copies (measured 2026-12-17:
    an out-of-memory error of the CUDA runtime on a 6 GB card with NUM_PARALLEL=2 and MAX_LOADED_MODELS=4).
    """

    def __init__(self, host: str, request_timeout_s: float, wait_s: float, poll_s: float,
                 get: Optional[Callable[[str, float], str]] = None, post: Optional[Callable[[str, dict, float], None]] = None,
                 sleep: Optional[Callable[[float], None]] = None, clock: Optional[Callable[[], float]] = None,
                 notify: Optional[Callable[[str], None]] = None, others: Optional[Callable[[], List[str]]] = None):
        """
        Purpose: Set the daemon address, the bounds (R10) and the injectable effects.
        Inputs:
            host (str): the daemon base URL.
            request_timeout_s (float): the bound of each request to the daemon.
            wait_s (float): how long an unloaded model may take to leave the list of loaded models.
            poll_s (float): the pause between two reads of that list.
            get, post, sleep, clock, notify (Callable | None): effects replaced by tests; notify(text) says what was unloaded.
            others (Callable | None): unloads what another server holds on the same card and returns the names; it raises a
                RuntimeError when a model does not leave (model_server.release). None: the daemon is alone on the card.
        """
        self.host, self.request_timeout_s, self.wait_s, self.poll_s = host, request_timeout_s, wait_s, poll_s
        self._get, self._post = get or self._http_get, post or self._http_post
        self._sleep, self._clock = sleep or time.sleep, clock or time.monotonic
        self._notify, self._others = notify, others
        self.current: Optional[Tuple[str, int]] = None

    def _http_get(self, url: str, timeout: float) -> str:
        with urllib.request.urlopen(url, timeout=timeout) as answer:  # nosec - the daemon of this machine
            return answer.read().decode("utf-8")

    def _http_post(self, url: str, body: dict, timeout: float) -> None:
        request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout):  # nosec
            return None

    def loaded(self) -> Optional[List[str]]:
        """The names of the models the daemon holds, None when it does not answer (the request that follows will say why)."""
        try:
            data = json.loads(self._get(f"{self.host}/api/ps", self.request_timeout_s))
        except (OSError, ValueError, urllib.error.URLError):
            return None
        return [model["name"] for model in data.get("models", []) if model.get("name")]

    def before(self, tag: str, num_ctx: int) -> List[str]:
        """
        Purpose: Make room for a request: unload what must not stay beside the model it is for.
        Inputs:
            tag (str): the model of the request.
            num_ctx (int): its context window.
        Outputs:
            list: the names unloaded, empty when the card already held only this model at this window.
        Raises:
            NotRun: kind `unreachable`, a model the daemon, or the other server, would not unload within `wait_s`.
        """
        held = self.loaded()
        if held is None:
            return []
        key = (_tag_key(tag), num_ctx)
        if tag and self._others is not None and (self.current != key or key[0] not in [_tag_key(name) for name in held]):
            try:  # only when this request loads a model: the other server keeps its own the rest of the time
                gone = self._others()
            except RuntimeError as exc:
                raise NotRun("unreachable", str(exc)) from exc
            if gone and self._notify is not None:
                self._notify(f"{len(gone)} model(s) of the second Ollama unloaded before the next one loads")
        other = [name for name in held if _tag_key(name) != key[0]]
        names = held if self.current != key else other  # the first request of a run unloads everything: a copy at another window may be there
        self.current = key
        if not names:
            return []
        for name in names:
            try:
                self._post(f"{self.host}/api/generate", {"model": name, "keep_alive": 0}, self.request_timeout_s)
            except (OSError, urllib.error.URLError) as exc:
                raise NotRun("unreachable", f"the daemon would not unload a model ({type(exc).__name__})") from exc
        deadline = self._clock() + self.wait_s
        while True:
            left = [name for name in (self.loaded() or []) if name in names]
            if not left:
                break
            if self._clock() >= deadline:
                raise NotRun("unreachable", f"{len(left)} model(s) still on the card {self.wait_s:g} s after the unload request")
            self._sleep(self.poll_s)
        if self._notify is not None:
            self._notify(f"{len(names)} Ollama model(s) unloaded before the next one loads")
        return names


    def release(self) -> List[str]:
        """
        Purpose: Leave the card free at the end of a run, so the voice panel of the dashboard can load its own models.
        Outputs:
            list: the names unloaded.
        Raises:
            NotRun: as before().
        """
        self.current = None
        return self.before("", 0)


class OllamaDeps:
    """Real dependencies for ugs_bridge, lazy-loading ollama_bridge."""
    
    def __init__(self, count_timeout_s: int, residency: Optional[Residency] = None):
        """
        Purpose: Initialize OllamaDeps with the count timeout.
        Inputs:
            count_timeout_s (int): Timeout in seconds for token counting.
            residency (Residency | None): when given, every request first makes room on the card for its model.
        """
        self._bridge = None
        self._log_lock = threading.Lock()
        self.count_timeout_s = count_timeout_s
        self.residency = residency

    def _get_bridge(self):
        if self._bridge is None:
            # Lazy import
            import ollama_bridge
            self._bridge = ollama_bridge
        return self._bridge

    def tag(self, role: str) -> str:
        try:
            return self._get_bridge().resolve_model(role)
        except Exception as e:
            raise NotRun("unadopted", f"Failed to resolve role {role}: {e}")

    def window(self, tag: str, role: str) -> int:
        try:
            return self._get_bridge()._resolve_num_ctx(tag, role)
        except Exception as e:
            raise NotRun("unreachable", f"Failed to resolve window for {tag}: {e}")

    def log(self, record: Dict[str, Any]) -> None:
        """
        Purpose: Append one record to the machine-local bridge log that the dashboard reads.
        Inputs:
            record (dict): the log record.
        Outputs: None. The line goes to the log path and the writer of ollama_bridge.
        Raises:
            OSError: when the log file cannot be written.
        """
        bridge = self._get_bridge()
        with self._log_lock:  # questions asked together (parallel_units) write to the same file
            bridge.append_log(bridge.DEFAULT_LOG_PATH, record)

    def count(self, prompt: str, tag: str, window: int) -> int:
        """
        Purpose: Count tokens in a prompt.
        Details: When the prompt exceeds the window the bridge's truncation guard (R56 in
            ollama_bridge) raises PromptTruncatedError (32 771 = 65 536 // 2 + 2 is the signature).
            Only that subclass is translated to NotRun("over_budget"), so the grader falls through
            to keyword page selection. Every other error, a plain BridgeError included (a dead
            daemon, a timeout, a bad reply), still flows through classify_transport_error unchanged.
        Inputs:
            prompt (str): The prompt text.
            tag (str): The model tag.
            window (int): The context window.
        Outputs:
            int: The token count.
        Raises:
            NotRun: If the count fails.  Kind "over_budget" for truncation, otherwise from
                classify_transport_error ("unreachable", "timeout", "bad_request").
        """
        if self.residency is not None:
            self.residency.before(tag, window)
        try:
            return self._get_bridge().probe_prompt_tokens(prompt, tag, window, timeout=self.count_timeout_s)
        except NotRun as e:
            # Already classified by the bridge itself; propagate without rewrapping.
            raise
        except Exception as e:
            # Only the truncation refusal (PromptTruncatedError, a BridgeError subclass) is over_budget.
            # A plain BridgeError from a dead daemon, a timeout or a bad reply keeps its kind.
            bridge = self._get_bridge()
            truncated_cls = getattr(bridge, "PromptTruncatedError", None)
            if truncated_cls is not None and isinstance(e, truncated_cls):
                return _truncate_count_over_budget(window)
            raise classify_transport_error(e) from e

    def payload(self, prompt: str, tag: str, window: int, schema: Dict[str, Any], reserve: int) -> Dict[str, Any]:
        try:
            return self._get_bridge().build_payload(prompt, tag, self._get_bridge().DEFAULT_SEED, window, fmt=schema, num_predict=reserve)
        except Exception as e:
            raise NotRun("unreachable", f"Failed to build payload: {e}")

    def post(self, payload: Dict[str, Any], timeout: int) -> Dict[str, Any]:
        """
        Purpose: Send the generate request and return the daemon's reply, classifying any transport failure.
        Inputs:
            payload (dict): the request body.
            timeout (int): the socket timeout in seconds, from driver.request_timeout_s.
        Outputs:
            dict: the parsed reply.
        Raises:
            NotRun: kind "timeout" (retryable), "bad_request" or "unreachable" (not retryable). See classify_transport_error.
        """
        if self.residency is not None:
            self.residency.before(str(payload.get("model", "")), int((payload.get("options") or {}).get("num_ctx") or 0))
        try:
            return self._get_bridge()._post_generate(payload, timeout)
        except Exception as e:
            raise classify_transport_error(e) from e


def call_with_usage(
    role: str,
    prompt: str,
    schema: Dict[str, Any],
    images: Optional[List[str]] = None,
    *,
    deps: Any,
    timeout: int,
    reserve: int,
    image_tokens: int,
    max_image_bytes: int,
    clock: Optional[Callable[[], str]] = None
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Purpose: Call the model and return the answer and usage.
    Inputs:
        role: The model role.
        prompt: The prompt text.
        schema: The JSON schema for the answer.
        images: Optional list of image paths.
        deps: The dependencies object (OllamaDeps or fake).
        timeout: Timeout for the call.
        reserve: Reserve tokens for the reply.
        image_tokens: Estimated tokens per image.
        max_image_bytes: Max bytes per image.
        clock: Optional callable giving the stamp of a log record; defaults to the module clock.
    Outputs:
        Tuple of (answer, usage).
    Raises:
        NotRun: If the call fails.
    """
    try:
        tag = deps.tag(role)
    except Exception as e:
        if isinstance(e, NotRun):
            raise
        raise NotRun("unadopted", f"Failed to resolve role: {e}")

    try:
        window = deps.window(tag, role)
    except Exception as e:
        if isinstance(e, NotRun):
            raise
        raise NotRun("unreachable", f"Failed to resolve window: {e}")

    now = clock or _now_iso
    # The start record comes BEFORE the token count: the count is a full prefill of the prompt and can
    # take minutes on this machine, and the model is busy for all of it (Issue 118, review round 1).
    _write_log(deps, {"event": "start", "at": now(), "role": role, "tag": tag,
                      "num_ctx": window, "plan": None})
    try:
        try:
            prompt_tokens = deps.count(prompt, tag, window)
        except Exception as e:
            if isinstance(e, NotRun):
                raise
            raise classify_transport_error(e) from e

        total_image_tokens = 0
        if images:
            total_image_tokens = len(images) * image_tokens

        if prompt_tokens + reserve + total_image_tokens > window:
            raise NotRun("over_budget", f"Prompt ({prompt_tokens}) + reserve ({reserve}) + images ({total_image_tokens}) exceeds window ({window})")

        try:
            payload = deps.payload(prompt, tag, window, schema, reserve)
        except Exception as e:
            if isinstance(e, NotRun):
                raise
            raise NotRun("unreachable", f"Failed to build payload: {e}")

        if images:
            # bridge_images.attach_images expects List[Path]
            paths = [Path(img) for img in images]
            try:
                payload = attach_images(payload, paths, max_image_bytes)
            except ImageError as e:
                raise NotRun("image", f"Image attachment failed: {e}")

        try:
            reply = deps.post(payload, timeout)
        except Exception as e:
            if isinstance(e, NotRun):
                raise
            raise classify_transport_error(e) from e
    except BaseException as exc:
        # Close the start record, also on an interrupt (Ctrl-C, SystemExit): a start with no end reads as
        # a generation in progress for the whole generation limit.
        # Only the kind or the class name is logged: an error text can quote
        # the request or the reply, and the log is plain text that other tools read (confidential reports).
        _write_log(deps, {"event": "failed", "at": now(), "role": role, "tag": tag,
                          "error": exc.kind if isinstance(exc, NotRun) else exc.__class__.__name__})
        raise

    accepted = False
    try:
        response_text = reply.get("response", "")
        try:
            stripped_text = strip_reasoning(response_text)
        except ReasoningAnomalyError:
            # an unterminated or orphan reasoning marker: one bad reply costs a retry, never the report
            raise NotRun("unparsable", "Reasoning markers could not be resolved") from None

        # If the text is still wrapped in code fences, unwrap it
        if stripped_text.startswith("```"):
            stripped_text = unwrap_sole_code_fence(stripped_text)

        try:
            answer = json.loads(stripped_text)
        except json.JSONDecodeError as e:
            raise NotRun("unparsable", f"Failed to parse JSON: {e}")

        errors = validate_answer(answer, schema)
        if errors:
            # Reason holds first three errors, no reply text
            reason = "; ".join(errors[:3])
            raise NotRun("invalid", reason)
        accepted = True
    finally:
        # The model did answer, so the tokens are real even when the answer is refused; `accepted` says
        # whether it was used.
        _write_log(deps, {"at": now(), "role": role, "tag": tag, "num_ctx": window,
                          "prompt_tokens": reply.get("prompt_eval_count"),
                          "completion_tokens": reply.get("eval_count"),
                          "plan": None, "accepted": accepted})

    usage = {
        "prompt_tokens": reply.get("prompt_eval_count"),
        "completion_tokens": reply.get("eval_count")
    }
    
    return answer, usage


def call(
    role: str,
    prompt: str,
    schema: Dict[str, Any],
    images: Optional[List[str]] = None,
    *,
    deps: Any,
    timeout: int,
    reserve: int,
    image_tokens: int,
    max_image_bytes: int,
    clock: Optional[Callable[[], str]] = None
) -> Dict[str, Any]:
    """
    Purpose: Call the model and return the answer.
    Inputs:
        Same as call_with_usage.
    Outputs:
        The answer.
    Raises:
        NotRun: If the call fails.
    """
    answer, _ = call_with_usage(
        role, prompt, schema, images,
        deps=deps, timeout=timeout, reserve=reserve,
        image_tokens=image_tokens, max_image_bytes=max_image_bytes, clock=clock
    )
    return answer
