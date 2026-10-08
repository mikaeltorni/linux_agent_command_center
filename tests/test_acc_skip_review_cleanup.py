"""Regression coverage for removing the misplaced global review shortcut."""

from test_acc_hotkeys import (
    SCHEMA,
    WINDOW_SELECT,
    _bash,
    _list_file,
    _select_slot,
    _slot_file,
)


def test_install_removes_legacy_ctrl_enter_review_shortcut(tmp_path):
    """Clear the old global binding and generated files during install.

    Parameters: tmp_path - isolated fake GSettings and binary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    legacy_slot = _select_slot("skip-review")
    other_slot = _select_slot("next-unviewed")
    list_path = tmp_path / f"{SCHEMA}.custom-keybindings"
    list_path.write_text(f"['{legacy_slot}', '{other_slot}']", encoding="utf-8")
    _slot_file(tmp_path, legacy_slot, "name").write_text(
        "ACC Skip Next Task Review", encoding="utf-8"
    )
    _slot_file(tmp_path, legacy_slot, "binding").write_text(
        "<Control>Return", encoding="utf-8"
    )
    _slot_file(tmp_path, legacy_slot, "command").write_text(
        f"{bin_dir}/acc-skip-review", encoding="utf-8"
    )
    (bin_dir / "acc-skip-review").write_text("legacy wrapper", encoding="utf-8")
    (bin_dir / "acc_skip_review.py").write_text("legacy module", encoding="utf-8")

    _bash(
        f'acc_install_window_select_hotkeys "{bin_dir}"',
        tmp_path,
        extra_lib=WINDOW_SELECT,
    )

    listed = _list_file(tmp_path)
    assert legacy_slot not in listed
    assert other_slot in listed
    assert not (bin_dir / "acc-skip-review").exists()
    assert not (bin_dir / "acc_skip_review.py").exists()
    print(None)
