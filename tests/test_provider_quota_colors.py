"""Public quota display checks for the taskbar and Kitty."""


from rate_limit_timer import terminal_banners_for_entries


def test_banner_recovers_when_one_account_resets():
    """Clear the quota border immediately when another login regains capacity.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    accounts = [dict(id=i, windows=[dict(label="5h", used_percent=100, resets_at=1000 * i)])
                for i in (1, 2)]
    status = {"clis": {"codex": {"enabled": True, "instances": accounts}}}
    entries = [dict(kind="codex", codex_instance="2", tmux_name="acc-two")]
    for now, expected in [(999, True), (1000, False)]:
        banner = terminal_banners_for_entries(entries, status=status, now=now)["acc-two"]
        assert (banner.prefix, banner.limited) == ("CX2", expected), now
    print(None)
