import subprocess
from unittest.mock import Mock

import pytest
from click.testing import CliRunner

from agsekit_cli.commands import destroy_vm


@pytest.mark.parametrize(
    "selection, names, expected, code",
    [
        (["first"], ["first", "second"], ["first"], 0),
        (["--all"], ["first", "second"], ["first", "second"], 0),
        ([], ["only"], ["only"], 0),
        (["missing"], ["first"], [], 1),
        (["--all"], ["first", "--all"], [], 1),
    ],
)
def test_destroy_only_purges_selected_instances(tmp_path, monkeypatch, selection, names, expected, code):
    config = tmp_path / "config.yaml"
    config.write_text(
        "vms:\n" + "".join(f"  '{name}': {{cpu: 1, ram: 1G, disk: 5G}}\n" for name in names),
        encoding="utf-8",
    )
    run = Mock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(destroy_vm, "ensure_multipass_available", lambda: None)
    monkeypatch.setattr(destroy_vm, "multipass_command", lambda: "multipass")
    monkeypatch.setattr(destroy_vm, "run_multipass_subprocess", run)

    result = CliRunner().invoke(
        destroy_vm.destroy_vm_command, ["--config", str(config), "-y", *selection]
    )

    assert result.exit_code == code, result.output
    assert [call.args[0] for call in run.call_args_list] == [
        ["multipass", "delete", "--purge", name] for name in expected
    ]
