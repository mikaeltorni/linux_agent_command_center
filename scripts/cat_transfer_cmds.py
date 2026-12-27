"""codex-agent-tracker — transfer/copy/prompt-history command handlers.
"""
#!/usr/bin/python3
import argparse
import json
import os
import sys
from contextlib import redirect_stdout
from datetime import datetime, timezone




def cmd_copy_window(args) -> int:
    """Export a registered session's transfer handoff prompt.

    Parameters: args - parsed exact session id or focused Kitty title.
    Returns: copy status, or 2 if the source cannot be resolved.
    """
    print(f"args={args}", file=sys.stderr)
    source = _desktop_command_source(args)
    if source is None:
        selector = "that id" if getattr(args, "session_id", None) else "focused window title"
        print(f"prompt copy refused: no ACC session matches {selector}", file=sys.stderr)
        append_log("focused prompt copy refused unmatched source")
        print(2, file=sys.stderr)
        return 2
    status = cmd_transfer(argparse.Namespace(source_session=source["id"], copy_only=True))
    print(status, file=sys.stderr)
    return status


def _prompt_history_entry(args) -> dict | None:
    """Find the session selected by title, id or the current tmux session.

    Parameters: args - parsed history selectors.
    Returns: the registry entry, or None when nothing matches.
    """
    print(f"args={args}", file=sys.stderr)
    title = str(getattr(args, "title", "") or "").strip()
    session_id = str(getattr(args, "session_id", "") or "").strip()
    if title:
        entry = resolve_transfer_session_by_window_title(title)
    elif session_id:
        entry = get_session(session_id)
    else:
        entry = get_session_by_tmux_name(current_tmux_session_name())
    print(f"matched={entry is not None}", file=sys.stderr)
    return entry


def _prompt_history_payload(entry: dict, popup_title: str, image_dir) -> dict:
    """Collect the history fields read by the desktop overlays.

    Parameters: entry - registry row; popup_title - heading; image_dir - viewable image cache.
    Returns: the JSON-ready title, prompts, prompt images and turns.
    """
    print(f"entry=<private session> popup_title={popup_title} image_dir={image_dir}", file=sys.stderr)
    records = prompt_records_for_session(entry)
    payload = {
        "title": popup_title,
        "prompts": [text for text, _ in records],
        "prompt_images": [viewable_images(sources, image_dir) for _, sources in records],
        "turns": turns_with_viewable_images(discussion_for_session(entry), image_dir),
    }
    print(f"payload=<redacted prompts={len(records)}>", file=sys.stderr)
    return payload


def cmd_prompt_history(args) -> int:
    """Open or emit the user-prompt history for one registered session.

    A console can identify itself through its tmux session; desktop hotkeys can
    pass its exact published title. Neither path falls back to a recent session.
    With ``--json``, stdout carries only the JSON document.

    Parameters: args - parsed history selectors and output mode.
    Returns: 0 on success, 2 when no session matches, or the popup status.
    """
    print(f"args={args}", file=sys.stderr)
    # Shared readers print diagnostics to stdout, which would corrupt the JSON.
    with redirect_stdout(sys.stderr):
        entry = _prompt_history_entry(args)
    if entry is None:
        print("prompt history: no matching ACC session", file=sys.stderr)
        append_log("prompt history refused: no matching ACC session")
        print(2, file=sys.stderr)
        return 2
    append_log(f"prompt history requested session={entry.get('id')}")
    label = str(entry.get("summary") or entry.get("project_name") or "Agent session")
    popup_title = f"Prompt history — {label}"
    image_dir = STATE_DIR / "prompt-images"
    if getattr(args, "json", False):
        with redirect_stdout(sys.stderr):
            payload = _prompt_history_payload(entry, popup_title, image_dir)
        print(json.dumps(payload, ensure_ascii=False))
        print(0, file=sys.stderr)
        return 0
    status = show_prompt_history_popup(
        popup_title, turns_with_viewable_images(discussion_for_session(entry), image_dir))
    print(status, file=sys.stderr)
    return status


def cmd_sessions_attach(args) -> int:
    """Attach to one recorded agent session by id."""
    return _attach_session_with_restore(args.session_id)


def cmd_reassert_session_title(args) -> int:
    """Re-apply the full Kitty/tmux title for one ACC session (post-launch)."""
    return reassert_session_title(str(getattr(args, "session_id", "") or ""))


def cmd_sessions_reload(args) -> int:
    """Reload one recorded session in its default project checkout."""
    reloaded = reload_session(
        args.session_id,
        runtime_id_resolver=resolve_runtime_session_id_for_restore,
        runtime_id_validator=runtime_session_id_exists,
    )
    if not reloaded:
        print(f"Could not reload session: {args.session_id}", file=sys.stderr)
        return 1
    entry = get_session(args.session_id)
    if entry:
        set_tmux_window_title(str(entry.get("tmux_name") or ""), session_window_title(entry))
    return 0


def cmd_sessions_record_model(args) -> int:
    """Record a model observed in one live ACC tmux pane."""
    updated = record_observed_model(args.tmux_name, args.model)
    return 0 if updated is not None else 1


def cmd_sessions_restore(_args) -> int:
    """Restore selected detached tmux panes without opening terminal windows.

    Parameters: _args - parsed sessions restore command namespace.
    Returns: zero after reporting the restore count or disabled preference.
    """
    print(f"_args={_args}", file=sys.stderr)
    kinds = boot_restore_selection()
    if not kinds:
        print("Session restore on boot is disabled (ACC_SESSIONS_RESTORE_ON_BOOT).")
    else:
        restored = restore_all_sessions(
            runtime_id_resolver=resolve_runtime_session_id_for_restore,
            runtime_id_validator=runtime_session_id_exists,
            kinds=kinds,
        )
        print(f"Restored {restored} agent session(s).")
    print(0, file=sys.stderr)
    return 0


def cmd_sessions_prune_greeting(_args) -> int:
    """Kill and unregister greeting-harness rows under installation_scripts."""
    pruned = prune_greeting_harness_sessions()
    if pruned:
        print(f"Pruned {len(pruned)} greeting harness session(s).")
        return 0
    print("No greeting harness sessions to prune.")
    return 0


def cmd_sessions_prune(_args) -> int:
    """Kill and unregister every wrapped session except the caller's current one."""
    try:
        pruned = prune_sessions()
    except PruneNoCurrentSession as exc:
        print(f"Cannot prune: {exc}", file=sys.stderr)
        return 1
    remaining = list_sessions()
    if not remaining:
        print("Cannot prune: no session would remain.", file=sys.stderr)
        return 1
    if pruned:
        entry = remaining[0]
        print(f"Pruned {len(pruned)} agent session(s).")
        print(
            "Kept session "
            f"{entry.get('summary') or entry.get('id')} "
            f"({entry.get('tmux_name')})."
        )
        return 0
    print("Nothing to prune.")
    return 0


def _mark_transfer_source_finish_suppression(source: dict, closing: bool) -> bool:
    """Keep the transfer close marker through the old wrapper's exit.

    The receiver may close its source after the old registry row is deleted,
    so the launch feature key is stored in tracker state before tmux is killed.
    ``cmd_finish`` consumes that key when the old wrapper exits. Wrapper exits
    are silent; retaining this marker preserves the transfer close handshake.
    """
    launch_env = source.get("launch_env") or {}
    feature_key = str(launch_env.get("ACC_FEATURE_KEY") or "").strip() if isinstance(launch_env, dict) else ""
    if not feature_key:
        append_log(f"transfer source finish suppression refused missing feature key session={source.get('id')}")
        return False
    with locked_state() as state:
        markers = state.setdefault("transfer_source_finish_suppressed", {})
        if closing:
            cutoff = datetime.now(timezone.utc)
            for key, timestamp in list(markers.items()):
                parsed = parse_time(timestamp)
                if not parsed or (cutoff - parsed).total_seconds() > 3600:
                    markers.pop(key, None)
            markers[feature_key] = now()
        else:
            markers.pop(feature_key, None)
    append_log(f"transfer source finish suppression {'marked' if closing else 'rolled back'} session={source.get('id')}")
    return True


def cmd_sessions_close_transfer_source(_args) -> int:
    """Close the old session authorized on this transfer receiver."""
    closed, reason = close_transfer_source(before_close=_mark_transfer_source_finish_suppression)
    if not closed:
        print(f"Cannot close transferred source session: {reason}", file=sys.stderr)
        append_log(f"transfer source close refused reason={reason}")
        return 1
    print("Closed transferred source session.")
    append_log("transfer source closed by receiver tool")
    return 0


# Process-scoped identity inherited from the source agent must never identify
# the transfer receiver. Launch metadata is rebuilt by ``launch_agent`` after
# these guards are removed; Phrase Automation linkage and transfer-source
# authorization deliberately remain intact.
_TRANSFER_INHERITED_IDENTITY_VARS = (
    "ACC_RUN_ID",
    "ACC_SKIP_TRACKER",
    "ATTS_SUPPRESS_ANNOUNCEMENTS",
    "ACC_RAW_LAUNCH",
    "ACC_MODEL_NAME",
    "ACC_LABEL",
    "ACC_PROJECT_PATH",
    "ACC_AGENT_PROJECT_NAME",
    "ACC_INSTANCE",
)


def _normalize_transfer_effort(raw: str | None) -> str | None:
    """Resolve notes-side effort spellings through the shared effort registry.

    Parameters: raw - effort name, suffix, flag or None.
    Returns: canonical effort or None for empty input.
    """
    print(f"raw={raw}", file=sys.stderr)
    result = normalize_reasoning_effort(raw)
    print(result, file=sys.stderr)
    return result


def _clear_inherited_transfer_identity() -> None:
    """Remove source-agent identity before building receiver launch metadata.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    cleared = [
        name
        for name in _TRANSFER_INHERITED_IDENTITY_VARS
        if os.environ.pop(name, None)
    ]
    if cleared:
        append_log(
            "transfer cleared inherited receiver identity "
            f"vars={','.join(cleared)}"
        )
    print(None, file=sys.stderr)


def _transfer_receiver(known, source, destination=None):
    """Find a fresh receiver and check live tmux for batch transfers.
    Parameters: known - prior session IDs; source - source tmux name; destination - optional account.
    Returns: the first matching registry row or None.
    """
    print(f"known=<redacted> source=<redacted> destination={destination}", file=sys.stderr)
    snapshot = list_sessions()
    rows = []
    for row in snapshot:
        env = row.get("launch_env") or {}
        rows.append((str(row.get("id") or ""), str(env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or ""),
                     str(env.get(ACC_CODEX_INSTANCE_ENV) or "")))
    indices = acc_native.call(
        None, "session_lifecycle", action="handoff", step="receivers",
        known=sorted(known), source=source, destination=destination, rows=rows,
    )
    receiver = next((snapshot[i] for i in indices if destination is None
                     or tmux_has_session(str(snapshot[i].get("tmux_name") or ""))), None)
    print("result=<redacted receiver>" if receiver is not None else None, file=sys.stderr)
    return receiver


def _apply_transfer_environment(plan, detach, source, instance):
    """Apply receiver linkage and clear the previous launch identity.
    Parameters: plan - prepared transfer; detach - drop inherited notes; source - tmux name; instance - requested account.
    Returns: None.
    """
    print(f"plan=<redacted> detach={detach} source=<redacted> instance={instance}", file=sys.stderr)
    patch = acc_native.call(
        None, "session_lifecycle", action="handoff", step="environment",
        detach=detach, note=plan.note_id or "", file=plan.notes_file or "",
        source=source, instance=str(instance or ""),
    )
    for key, value in patch.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    _clear_inherited_transfer_identity()
    print(None, file=sys.stderr)


def _recover_transfer(known, source, status):
    """Check a wrapped receiver and restore the original session when required.
    Parameters: known - prior IDs; source - source tmux name; status - launch exit code.
    Returns: receiver ID or None if a successful launch failed verification.
    """
    print(f"known=<redacted> source=<redacted> status={status}", file=sys.stderr)
    receiver = _transfer_receiver(known, source)
    receiver_id = str((receiver or {}).get("id") or "")
    facts = dict(registered=receiver is not None, launched=status == 0)
    action = acc_native.call(None, "session_lifecycle", action="handoff", step="recovery", health=None, **facts)
    if action == "probe":
        health = transfer_receiver_health(receiver_id)
        action = acc_native.call(None, "session_lifecycle", action="handoff", step="recovery", health=health, **facts)
    if action == "missing":
        append_log(f"transfer receiver missing source={source}")
        print("Transfer failed: receiving session was not registered.", file=sys.stderr)
        print(None, file=sys.stderr)
        return None
    if action == "restore":
        restore_failed_transfer_source(receiver_id)
        if status == 0:
            append_log(f"transfer receiver unusable source={source} receiver={receiver_id} reason={health}")
            print(f"Transfer failed: receiving session is {health.replace('_', ' ')}; source remains available.", file=sys.stderr)
            print(None, file=sys.stderr)
            return None
    print("result=<redacted receiver ID>", file=sys.stderr)
    return receiver_id


def cmd_transfer(args) -> int:
    """Continue a task inside an existing git worktree (standalone transfer CLI).

    Thin wrapper delegating to _cmd_transfer_impl.
    Parameters: args - parsed transfer command.
    Returns: the _cmd_transfer_impl result.
    """
    print("args=<redacted transfer>", file=sys.stderr)
    _result = _cmd_transfer_impl(args)
    print(_result, file=sys.stderr)
    return _result

def _cmd_transfer_impl(args) -> int:
    """Continue a task inside an existing git worktree (standalone transfer CLI).

    Captures an optional source ACC tmux session transcript, optionally
    packages it as temporary markdown under the worktree, composes continue
    instructions (worktree mandate + free-text or read-history), and launches
    the chosen harness from that worktree. ``--dry-run`` prints the composed
    prompt and exits without launching. ``--copy`` copies that handoff (with
    selected skills but no source-closing instruction) without launch side effects.

    Parameters: args - parsed transfer command with worktree, source, prompt, harness, model, effort, linkage and preview options.
    Returns: 0 on success, 2 on validation failure, or the launch/finalization status.
    """
    print("args=<redacted transfer>", file=sys.stderr)
    worktree = getattr(args, "worktree", "") or ""
    session_id = getattr(args, "session_id", "") or ""
    source_reference = getattr(args, "source_session", "") or ""
    copy_only = bool(getattr(args, "copy_only", False))
    source_note_id = ""
    source_notes_file = ""
    if source_reference:
        source = resolve_transfer_session(source_reference)
        if source is None:
            print(
                f"transfer refused: unknown_source_session:{source_reference}",
                file=sys.stderr,
            )
            append_log(f"transfer refused unknown source={source_reference}")
            print(2, file=sys.stderr)
            return 2
        worktree = worktree or str(source.get("transfer_worktree") or "")
        session_id = session_id or str(source.get("tmux_name") or "")
        source_env = source.get("launch_env") or {}
        if isinstance(source_env, dict):
            source_note_id, source_notes_file = phrase_automation_linkage_from_env(
                source_env
            )
    detach_missing_notes_bridge = (
        bool(source_note_id or source_notes_file)
        and not getattr(args, "note_id", None)
        and not getattr(args, "notes_file", None)
        and not phrase_automation_available()
    )
    if detach_missing_notes_bridge:
        source_note_id = source_notes_file = ""
    plan, reason = prepare_transfer_plan(
        worktree=worktree,
        prompt=getattr(args, "prompt", "") or "",
        session_id=(session_id or None),
        compact=bool(getattr(args, "compact", False)),
        harness=(getattr(args, "harness", None) or None),
        model=(getattr(args, "model", None) or None),
        effort=(getattr(args, "effort", None) or None),
        note_id=(getattr(args, "note_id", None) or source_note_id or None),
        notes_file=(
            getattr(args, "notes_file", None) or source_notes_file or None
        ),
        note_text=getattr(args, "note_text", "") or "",
        dry_run=bool(getattr(args, "dry_run", False)),
        close_source=not copy_only,
    )
    if plan is None:
        print(f"transfer refused: {reason}", file=sys.stderr)
        append_log(f"transfer refused reason={reason}")
        print(2, file=sys.stderr)
        return 2
    if copy_only:
        prompt = annotate_agent_prompt(plan.kind, plan.prompt)
        if not copy_prompt_to_clipboard(prompt):
            append_log("transfer prompt copy failed")
            print(1, file=sys.stderr)
            return 1
        append_log(f"transfer prompt copied to clipboard length={len(prompt)}")
        notify_prompt_copied()
        print(0, file=sys.stderr)
        return 0
    requested_instance = int(getattr(args, "codex_instance", 0) or 0)
    if requested_instance:
        if plan.kind != "codex":
            print(
                "transfer refused: --codex-instance requires the ca harness",
                file=sys.stderr,
            )
            append_log(
                "transfer refused codex instance on non-codex "
                f"harness={plan.harness}"
            )
            print(2, file=sys.stderr)
            return 2
        try:
            resolve_instance(requested_instance)
            require_selectable_codex_instance(requested_instance)
        except CodexInstanceError as exc:
            print(f"transfer refused: {exc}", file=sys.stderr)
            append_log(f"transfer refused invalid codex instance: {exc}")
            print(2, file=sys.stderr)
            return 2
    if plan.dry_run:
        print(plan.prompt)
        if plan.transcript_path:
            print(f"# transcript_path={plan.transcript_path}", file=sys.stderr)
        append_log(
            f"transfer dry-run worktree={plan.worktree} harness={plan.harness}"
        )
        print(0, file=sys.stderr)
        return 0
    # Launch from the chosen worktree so the agent inherits that cwd.
    os.chdir(plan.worktree)
    _apply_transfer_environment(plan, detach_missing_notes_bridge, session_id, requested_instance)
    prompt = plan.prompt
    set_launch_prompt_title(plan.kind, plan.prompt, plan.worktree)
    effort = _normalize_transfer_effort(plan.effort)
    append_log(
        f"transfer launch worktree={plan.worktree} kind={plan.kind} "
        f"harness={plan.harness} model={plan.model or ''} effort={effort or ''} "
        f"note_id={plan.note_id or ''}"
    )
    note_text = (getattr(args, "note_text", "") or "").strip() or None
    known_receiver_ids = {str(row.get("id") or "") for row in list_sessions()} if session_id else set()
    wrapped_exit = False
    try:
        launch_status = launch_agent(
            plan.kind,
            prompt,
            resume=False,
            reasoning_effort=effort,
            model=plan.model,
            note_text=note_text,
            image_paths=getattr(args, "images", None) or [],
        )
    except SystemExit as exc:
        # Wrapped sessions exit their launcher after opening a new terminal.
        # Keep the transfer finalizer reachable for that normal success path.
        launch_status = int(exc.code) if isinstance(exc.code, int) else 1
        wrapped_exit = True
    receiver_id = ""
    if wrapped_exit and session_id:
        receiver_id = _recover_transfer(known_receiver_ids, session_id, launch_status)
        if receiver_id is None:
            print(1, file=sys.stderr)
            return 1
    if launch_status == 0 and plan.note_id and plan.notes_file:
        receiver_instance = requested_instance or None
        if plan.kind == "codex" and receiver_instance is None:
            try:
                receiver_instance = int(resolve_selected_instance()["id"])
            except (CodexInstanceError, KeyError, TypeError, ValueError) as exc:
                append_log(f"transfer receiver instance lookup failed: {exc}")
        marked = mark_phrase_automation_note_transferred(
            plan.note_id,
            notes_file=plan.notes_file,
            harness=plan.harness,
            model=plan.model or default_model_for_kind(plan.kind) or "",
            effort=effort or "",
            codex_instance=receiver_instance,
            worktree=plan.worktree,
            log=append_log,
        )
        if not marked:
            if receiver_id:
                restore_failed_transfer_source(receiver_id)
            append_log(f"transfer note retarget failed note_id={plan.note_id} receiver={receiver_id}")
            print("Transfer failed: linked note could not be retargeted; source remains available.", file=sys.stderr)
            print(1, file=sys.stderr)
            return 1
    print(launch_status, file=sys.stderr)
    return launch_status
