"""scripts/rate_limit_timer.py — quota slice.
"""
from __future__ import annotations

from typing import Any, Mapping




def codex_quota_account_id(entry: Mapping[str, Any], account: Mapping[str, Any]) -> int:
    """Identify the account described by a scoped or legacy Codex quota reading.

    Parameters: entry - complete Codex quota record; account - scoped quota record.
    Returns: the reading's account id, or 0 for an unrecognized account.
    """
    print(f"entry={object.__repr__(entry)} account={object.__repr__(account)}")
    if entry.get("instances"):
        result = _instance_id(account) if account is not entry else 0
    else:
        selected = entry.get("selected")
        result = _instance_id(account) or (selected if type(selected) is int else 1)
    print(result)
    return result


def available_cli_instances(
    status: Mapping[str, Any] | None = None,
) -> dict[str, tuple[str, int]]:
    """Read verified login availability for CLIs with ACC console launchers.

    Parameters: status - optional poller snapshot, read locally when omitted.
    Returns: ordered eligible badge tags mapped to their runtime kind and account id.
    """
    print(f"status={object.__repr__(status)}")
    document = read_status() if status is None else status
    clis = document.get("clis")
    available: dict[str, tuple[str, int]] = {}
    restricted = codex_weekly_restrictions(document)
    if isinstance(clis, Mapping):
        for kind, cli in KIND_TO_CLI.items():
            snapshot = clis.get(cli)
            if kind == "opencode":
                snapshot = opencode_free_entry(clis) or snapshot
            if not isinstance(snapshot, Mapping) or snapshot.get("enabled") is not True:
                continue
            accounts = snapshot.get("instances") if kind == "codex" else None
            if isinstance(accounts, list) and accounts:
                eligible = sorted({
                    int(account["id"]) for account in accounts
                    if usable_cli_account(account)
                    and account.get("authenticated") is True
                    and type(account.get("id")) is int and account["id"] > 0
                })
            else:
                account_id = codex_quota_account_id(snapshot, snapshot) if kind == "codex" else 1
                eligible = [account_id] if account_id > 0 and usable_cli_account(snapshot) and (
                    kind != "codex" or snapshot.get("authenticated") is True
                ) else []
            for account_id in eligible:
                if kind == "codex" and account_id in restricted:
                    continue
                available[f"{KIND_IDENTITY_TAGS[kind]}{account_id}"] = (kind, account_id)
    print(available)
    return available


def usable_cli_account(account: object) -> bool:
    """Check that the poller currently verifies an account's availability.

    Parameters: account - one provider or account snapshot.
    Returns: whether the account published usable live readings.
    """
    print(f"account={object.__repr__(account)}")
    result = (
        isinstance(account, Mapping)
        and account.get("available") is True
        and account.get("enabled") is not False
        and account.get("authenticated") is not False
        and account.get("stale") is not True
        and not account.get("error")
    )
    print(result)
    return result
