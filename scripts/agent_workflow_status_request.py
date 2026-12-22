"""scripts/agent_workflow_status.py — request slice.
"""
from __future__ import annotations
import sys


import fcntl
import json
import os
from html import escape
from pathlib import Path




def read_workflow_request(source: str | Path) -> dict:
    """Read bounded turn and plan freshness checkpoints for one session.

    Parameters: source - absolute project or private workflow file.
    Returns: validated checkpoint fields, or an empty mapping without valid metadata.
    """
    print(f'source={source}')
    plan = _plan_path(source)
    result = {}
    try:
        checkpoint = plan.with_suffix('.request.json')
        if checkpoint.stat().st_size <= 4096:
            document = json.loads(checkpoint.read_text(encoding='utf-8'))
            value = document.get('requested_at_ns') if isinstance(document, dict) else None
            if type(value) is int and value > 0:
                plan_value = document.get('plan_requested_at_ns', value)
                if type(plan_value) is int and 0 <= plan_value <= value:
                    result = {'requested_at_ns': value, 'plan_requested_at_ns': plan_value}
                    mode = document.get('mode', '')
                    if mode in {'task', 'continue', 'question'}:
                        result['mode'] = mode
                    turn = document.get('turn_id')
                    if isinstance(turn, str):
                        result['turn_id'] = turn
                    retained = document.get('retained_plan_requested_at_ns', plan_value)
                    if type(retained) is int and 0 <= retained <= value:
                        result['retained_plan_requested_at_ns'] = retained
                    if document.get('steering') is True:
                        result['steering'] = True
                    receipt = document.get('steering_receipt_ns')
                    if type(receipt) is int and receipt > 0:
                        result['steering_receipt_ns'] = receipt
                    if document.get('awaiting_input') is True:
                        result['awaiting_input'] = True
                    recovery = document.get('boot_continuation_ns')
                    if type(recovery) is int and recovery > value:
                        result['boot_continuation_ns'] = recovery
    except (OSError, UnicodeError, ValueError):
        pass
    print(result)
    return result


def read_workflow_request_time(source: str | Path) -> int:
    """Read the current turn's epoch for completion and publication guards.

    Parameters: source - absolute project or private workflow file.
    Returns: latest turn epoch in nanoseconds, or zero without valid metadata.
    """
    print(f'source={source}')
    result = read_workflow_request(source).get('requested_at_ns', 0)
    print(result)
    return result


def open_workflow_plan(plan: Path, requested_at_ns: int, last_receipt_ns: int = 0) -> None:
    """Reserve an empty plan for a user turn and preserve the previous file.

    Parameters: plan - stable Markdown path; requested_at_ns - turn boundary
        in nanoseconds, used to identify its archive and recognize early writes;
        last_receipt_ns - prior ACC append to the old plan, if any.
    Returns: None.
    """
    print(f'plan={plan} requested_at_ns={requested_at_ns} last_receipt_ns={last_receipt_ns}')
    try:
        previous = plan.stat()
    except FileNotFoundError:
        previous = None
    if previous is not None and (previous.st_mtime_ns < requested_at_ns or previous.st_mtime_ns == last_receipt_ns):
        archive = plan.with_name(f'{plan.stem}.{requested_at_ns}.previous.md')
        plan.rename(archive)
        archive_agent_plans(plan, archive)
    try:
        os.close(os.open(plan, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        # A fast agent may have already written its plan for this turn.
        pass
    print(None)


def append_workflow_followup(plan: Path, prompt: str, requested_at_ns: int, last_receipt_ns: int) -> int:
    """Record a steering prompt in the existing file without changing measured rows.

    Parameters: plan - assigned Markdown file; prompt - accepted user input;
        requested_at_ns - event time; last_receipt_ns - previous ACC append time.
    Returns: last ACC append timestamp, or zero when there is no applicable receipt.
    """
    print(f'plan={plan} prompt={prompt} requested_at_ns={requested_at_ns} last_receipt_ns={last_receipt_ns}')
    text = ' '.join(prompt.split())
    excerpt = text[:1000] + ('…' if len(text) > 1000 else '')
    result = 0
    if excerpt:
        entry = f'\n\n> Follow-up received: {escape(excerpt, quote=False)}\n'.encode('utf-8')
        try:
            with os.fdopen(os.open(plan, os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW), 'rb+') as stream:
                observed = os.fstat(stream.fileno())
                already_updated = observed.st_mtime_ns > requested_at_ns and observed.st_mtime_ns != last_receipt_ns
                if not already_updated and 0 < observed.st_size <= PLAN_SIZE_LIMIT - len(entry):
                    stream.seek(max(0, observed.st_size - len(entry)))
                    if stream.read(len(entry)) != entry:
                        stream.write(entry)
                        stream.flush()
                    result = os.fstat(stream.fileno()).st_mtime_ns
        except OSError:
            pass
    print(result)
    return result


def record_workflow_request(source: str | Path, submitted_at: float, continuation: bool = False,
                            mode: str = '', turn_id: str = '', recovered_plan_ns: int | None = None, *,
                            new_plan: bool = False, steering: bool = False, prompt: str = '',
                            retain_plan: bool = False) -> bool:
    """Record turn time and reserve a new plan for a new user turn.

    Thin wrapper delegating to _record_workflow_request_impl.
    Parameters: source, submitted_at, continuation, mode, turn_id, recovered_plan_ns, new_plan, steering, prompt, retain_plan.
    Returns: the _record_workflow_request_impl result.
    """
    print(f"source={source}, submitted_at={submitted_at}, continuation={continuation}, mode={mode}, turn_id={turn_id}, recovered_plan_ns={recovered_plan_ns}, new_plan={new_plan}, steering={steering}, prompt={prompt}, retain_plan={retain_plan}", file=sys.stderr)
    _result = _record_workflow_request_impl(source, submitted_at, continuation, mode, turn_id, recovered_plan_ns, new_plan=new_plan, steering=steering, prompt=prompt, retain_plan=retain_plan)
    print(_result, file=sys.stderr)
    return _result

def _record_workflow_request_impl(source: str | Path, submitted_at: float, continuation: bool = False,
                            mode: str = '', turn_id: str = '', recovered_plan_ns: int | None = None, *,
                            new_plan: bool = False, steering: bool = False, prompt: str = '',
                            retain_plan: bool = False) -> bool:
    """Record turn time and reserve a new plan for a new user turn.

    Parameters: source - private workflow path; submitted_at - actual submission epoch;
        continuation - whether this turn continues the existing user objective;
        mode - parsed task, continue or question activity; turn_id - native identity for reclassification;
        recovered_plan_ns - historical task boundary for a legacy checkpoint recovered from its rollout;
        new_plan - whether a live user-turn start owns a new Markdown file;
        steering - whether a user prompt applies to a turn already in progress;
        prompt - real user input to record in an existing plan during steering;
        retain_plan - launcher flag for a promptless lifecycle turn that must keep the saved plan.
    Returns: True when a newer checkpoint was written, otherwise False.
    """
    print(f'source={source} submitted_at={submitted_at} continuation={continuation} mode={mode} turn_id={turn_id} recovered_plan_ns={recovered_plan_ns} new_plan={new_plan} steering={steering} prompt={prompt} retain_plan={retain_plan}')
    plan = _plan_path(source)
    requested_at_ns = int(submitted_at * 1_000_000_000)
    if not plan.is_absolute():
        print(False)
        return False
    checkpoint = plan.with_suffix('.request.json')
    temporary = checkpoint.with_suffix('.json.tmp')
    try:
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        # Hook previews and the scanner share only this tiny UI transaction,
        # never the tracker's long-held lifecycle lock.
        with plan.with_suffix('.request.lock').open('a') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            previous = read_workflow_request(plan)
            current_mode = mode or ('continue' if continuation else 'task')
            if steering and not turn_id:
                turn_id = previous.get('turn_id', '')
            same_turn = bool(turn_id and turn_id == previous.get('turn_id'))
            recovering = not same_turn and 0 < previous.get('boot_continuation_ns', 0) <= requested_at_ns
            if recovering:
                current_mode = 'continue'
                new_plan = False
                steering = False
            migration = 'mode' not in previous and recovered_plan_ns is not None
            if same_turn and read_workflow_completion(plan).get('requested_at_ns') == previous['requested_at_ns']:
                print(False)
                return False
            if (requested_at_ns < previous.get('requested_at_ns', 0)
                    or (requested_at_ns == previous.get('requested_at_ns', 0)
                        and not migration and (not same_turn or (current_mode == previous.get('mode')
                            and steering == previous.get('steering', False))))):
                print(False)
                return False
            retained = previous.get('retained_plan_requested_at_ns', 0) if same_turn else previous.get('plan_requested_at_ns', 0)
            if migration:
                retained = recovered_plan_ns
            plan_requested = retained if current_mode in {'continue', 'question'} else requested_at_ns
            # A promptless lifecycle hook flagged by the launcher (automatic
            # turn, not a new user request) continues the retained plan instead
            # of archiving it, so a working session never drops back to
            # "awaiting plan".
            promptless_continuation = retain_plan and not prompt and bool(previous)
            if new_plan and not same_turn and not promptless_continuation:
                open_workflow_plan(plan, requested_at_ns, previous.get('steering_receipt_ns', 0))
                plan_requested = requested_at_ns
            elif steering or same_turn or promptless_continuation:
                plan_requested = recovered_plan_ns if migration else previous.get('plan_requested_at_ns', 0)
            receipt = 0
            if steering:
                receipt = append_workflow_followup(plan, prompt, requested_at_ns,
                    previous.get('steering_receipt_ns', 0))
            request = {'requested_at_ns': requested_at_ns,
                'plan_requested_at_ns': plan_requested, 'mode': current_mode,
                'turn_id': turn_id, 'retained_plan_requested_at_ns': retained,
                'steering': steering, 'steering_receipt_ns': receipt}
            if (same_turn or steering) and previous.get('awaiting_input'):
                request['awaiting_input'] = True
            if not recovering and previous.get('boot_continuation_ns', 0) > requested_at_ns:
                request['boot_continuation_ns'] = previous['boot_continuation_ns']
            temporary.write_text(json.dumps(request) + '\n', encoding='utf-8')
            temporary.replace(checkpoint)
    except OSError:
        print(False)
        return False
    print(True)
    return True
