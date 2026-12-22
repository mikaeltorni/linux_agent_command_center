"""scripts/agent_workflow_status.py — completion slice.
"""
from __future__ import annotations


import fcntl
import json
import sys
from pathlib import Path




def update_workflow_recovery(
    plan: Path, *, turn_id: str = "", awaiting_input: bool | None = None,
    boot_continuation_ns: int = 0,
) -> None:
    """Record a recovery launch or a native input wait beside the owning turn.

    Parameters: plan - exact registered plan; turn_id - native input turn id;
        awaiting_input - whether this turn still has outstanding input requests;
        boot_continuation_ns - launch time of the resumed process.
    Returns: None after updating the checkpoint or ignoring an obsolete turn.
    """
    print(f"plan={plan} turn_id={turn_id} awaiting_input={awaiting_input} "
          f"boot_continuation_ns={boot_continuation_ns}", file=sys.stderr)
    if plan.is_absolute():
        checkpoint = plan.with_suffix('.request.json')
        try:
            with plan.with_suffix('.request.lock').open('a') as lock:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                request = read_workflow_request(plan)
                if request:
                    if awaiting_input is not None and turn_id and turn_id == request.get('turn_id'):
                        request['awaiting_input'] = awaiting_input
                    elif boot_continuation_ns > request['requested_at_ns']:
                        request['boot_continuation_ns'] = boot_continuation_ns
                    else:
                        print(None, file=sys.stderr)
                        return
                    temporary = checkpoint.with_suffix('.json.tmp')
                    temporary.write_text(json.dumps(request) + '\n', encoding='utf-8')
                    temporary.replace(checkpoint)
        except OSError:
            pass
    print(None, file=sys.stderr)


def read_workflow_completion(source: str | Path) -> dict:
    """Read a bounded backend-only turn-end checkpoint.

    Parameters: source - assigned plan or launch directory.
    Returns: validated end time, owning request and outcome, or an empty mapping.
    """
    print(f'source={source}')
    result = {}
    try:
        path = _plan_path(source).with_suffix('.completion.json')
        if path.stat().st_size <= 4096:
            document = json.loads(path.read_text(encoding='utf-8'))
            if (isinstance(document, dict)
                    and type(document.get('requested_at_ns')) is int
                    and type(document.get('completed_at_ns')) is int
                    and 0 < document['requested_at_ns'] <= document['completed_at_ns']
                    and document.get('outcome') in {'Complete', 'Interrupted'}):
                result = document
    except (OSError, UnicodeError, ValueError):
        pass
    print(result)
    return result


def _write_workflow_completion(plan: Path, completion: dict) -> None:
    """Replace a completion checkpoint atomically while the request lock is held.

    Parameters: plan - assigned Markdown path; completion - validated turn-end fields.
    Returns: None.
    """
    print(f'plan={plan} completion={completion}')
    checkpoint = plan.with_suffix('.completion.json')
    temporary = checkpoint.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(completion) + '\n', encoding='utf-8')
    temporary.replace(checkpoint)
    print(None)


def record_workflow_completion(
    source: str | Path, completed_at: float, outcome: str, *, shutdown_interrupted: bool = False,
) -> bool:
    """Record an observed end under the same UI lock used for prompt starts.

    Parameters: source - absolute assigned plan; completed_at - actual end epoch;
        outcome - Complete or Interrupted; shutdown_interrupted - OS shutdown
        was observed at this specific completion time.
    Returns: whether a new end checkpoint was written for the current request.
    """
    print(f'source={source} completed_at={completed_at} outcome={outcome} shutdown_interrupted={shutdown_interrupted}')
    plan = _plan_path(source)
    if not plan.is_absolute() or outcome not in {'Complete', 'Interrupted'}:
        print(False)
        return False
    ended_ns = int(completed_at * 1_000_000_000)
    try:
        with plan.with_suffix('.request.lock').open('a') as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            requested = read_workflow_request_time(plan)
            previous = read_workflow_completion(plan)
            if not requested or ended_ns < requested:
                print(False)
                return False
            same_request = previous.get('requested_at_ns') == requested
            prior_end = previous.get('completed_at_ns', 0) if same_request else 0
            new_shutdown_evidence = (
                shutdown_interrupted and outcome == 'Interrupted'
                and previous.get('outcome') == 'Interrupted'
                and previous.get('shutdown_interrupted') is not True
            )
            if prior_end > ended_ns or (prior_end == ended_ns and not new_shutdown_evidence):
                print(False)
                return False
            completion = {'requested_at_ns': requested, 'completed_at_ns': ended_ns, 'outcome': outcome}
            if outcome == 'Interrupted' and shutdown_interrupted:
                completion['shutdown_interrupted'] = True
            _write_workflow_completion(plan, completion)
    except OSError:
        print(False)
        return False
    print(True)
    return True
