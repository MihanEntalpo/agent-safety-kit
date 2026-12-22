"""Local integration tests for round-trip configuration drafts."""
import os

import pytest

from agsekit_cli.config import ConfigError
from agsekit_cli.config_editor import ConfigConflictError, ConfigDocument


CONFIG = """# retained comment
vms:
  main:
    cpu: 2
    ram: 4G
    disk: 20G
    extension: keep
agents: {}
mounts: []
"""


def test_roundtrip_save_backup_and_permissions(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    path.chmod(0o600)
    draft = ConfigDocument(path)
    assert not draft.dirty
    assert draft.save() is None
    assert path.read_text(encoding="utf-8") == CONFIG
    draft.data["vms"]["main"]["cpu"] = 4
    backup = draft.save()
    assert backup.read_text(encoding="utf-8") == CONFIG
    assert "# retained comment" in path.read_text(encoding="utf-8")
    assert "extension: keep" in path.read_text(encoding="utf-8")
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600
        assert backup.stat().st_mode & 0o777 == 0o600
    assert not draft.dirty


def test_conflict_preserves_external_file_and_draft(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    draft = ConfigDocument(path)
    draft.data["vms"]["main"]["cpu"] = 4
    external = CONFIG.replace("cpu: 2", "cpu: 8")
    path.write_text(external, encoding="utf-8")
    with pytest.raises(ConfigConflictError):
        draft.save()
    assert path.read_text(encoding="utf-8") == external
    assert draft.dirty


def test_invalid_draft_cannot_be_saved(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    draft = ConfigDocument(path)
    draft.data["vms"]["main"]["cpu"] = 0
    with pytest.raises(ConfigError):
        draft.save()
    assert path.read_text(encoding="utf-8") == CONFIG


def test_duplicate_is_independent(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    draft = ConfigDocument(path)
    draft.duplicate("vms", "main", "other")
    draft.data["vms"]["other"]["cpu"] = 5
    assert draft.data["vms"]["main"]["cpu"] == 2


def test_agent_rename_preserves_order_and_updates_references(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  main: {cpu: 2, ram: 4G, disk: 20G, allowed_agents: [bot]}
  other: {cpu: 2, ram: 4G, disk: 20G}
agents:
  bot: {type: codex, vm: main, vms: 'main, other'}
mounts:
  - {source: /tmp/project, vm: main, allowed_agents: bot}
  - {source: /tmp/implicit}
""", encoding="utf-8")
    draft = ConfigDocument(path)
    with pytest.raises(ValueError, match="Only agent"):
        draft.rename("vms", "main", "renamed")
    draft.rename("agents", "bot", "helper")
    assert list(draft.data["vms"]) == ["main", "other"]
    assert draft.data["mounts"][0]["vm"] == "main"
    assert "vm" not in draft.data["mounts"][1]
    assert draft.data["agents"]["helper"]["vms"] == "main, other"
    assert draft.data["vms"]["main"]["allowed_agents"] == ["helper"]
    assert draft.data["mounts"][0]["allowed_agents"] == "helper"
    draft.validate()


def test_deletion_refuses_implicit_or_allowlist_references(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  main: {cpu: 2, ram: 4G, disk: 20G, allowed_agents: [bot]}
  other: {cpu: 2, ram: 4G, disk: 20G}
agents:
  bot: {type: codex}
mounts:
  - {source: /tmp/project}
""", encoding="utf-8")
    draft = ConfigDocument(path)
    assert "mounts[0].vm" in draft.references("vms", "main")
    assert "agents.bot.vm" in draft.references("vms", "other")
    with pytest.raises(ValueError):
        draft.delete("vms", "main")
    with pytest.raises(ValueError):
        draft.delete("agents", "bot")


def test_diff_hides_secrets_without_explicit_reveal(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG + "# secret: original\n", encoding="utf-8")
    draft = ConfigDocument(path)
    draft.data["vms"]["main"]["secret"] = "new-secret"
    assert "new-secret" not in draft.diff()
    assert "# secret: original" not in draft.diff()
    assert "new-secret" in draft.diff(reveal=True)


def test_delete_last_allowed_agent_keeps_restriction(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev: {cpu: 2, ram: 4G, disk: 20G, allowed_agents: [bot]}
agents:
  bot: {type: codex}
mounts:
  - {source: /tmp/project, allowed_agents: [bot]}
""", encoding="utf-8")
    draft = ConfigDocument(path)
    draft.delete_agent_and_restrict("bot")
    assert draft.data["vms"]["dev"]["allowed_agents"] == []
    assert draft.data["mounts"][0]["allowed_agents"] == []
    draft.validate()


def test_delete_first_vm_reassigns_implicit_mount(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  first: {cpu: 2, ram: 4G, disk: 20G}
  second: {cpu: 2, ram: 4G, disk: 20G}
agents:
  bot: {type: codex, vm: first, vms: [first]}
mounts:
  - {source: /tmp/project}
""", encoding="utf-8")
    draft = ConfigDocument(path)
    draft.delete_vm_and_reassign("first", "second")
    assert draft.data["mounts"][0]["vm"] == "second"
    assert draft.data["agents"]["bot"]["vm"] == "second"
    assert draft.data["agents"]["bot"]["vms"] == ["second"]
    draft.validate()


def test_atomic_replace_failure_keeps_draft_and_original(tmp_path, monkeypatch):
    import agsekit_cli.config_editor.persistence as persistence

    path = tmp_path / "config.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    draft = ConfigDocument(path)
    draft.data["vms"]["main"]["cpu"] = 6
    def fail_replace(_source, _target):
        raise OSError("replace failed")
    monkeypatch.setattr(persistence.os, "replace", fail_replace)
    with pytest.raises(OSError):
        draft.save()
    assert path.read_text(encoding="utf-8") == CONFIG
    assert draft.dirty
    assert not list(tmp_path.glob(".config.yaml.*"))


def test_second_editor_cannot_overwrite_first(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    first = ConfigDocument(path)
    second = ConfigDocument(path)
    first.data["vms"]["main"]["cpu"] = 3
    first.save()
    second.data["vms"]["main"]["cpu"] = 5
    with pytest.raises(ConfigConflictError):
        second.save()
    assert ConfigDocument(path).data["vms"]["main"]["cpu"] == 3


def test_secret_diff_masks_env_value_and_marks_change(tmp_path):
    path = tmp_path / "config.yaml"
    text = CONFIG.replace("agents: {}", "agents:\n  bot:\n    type: codex\n    env: {OPENAI_API_KEY: old-value}")
    path.write_text(text, encoding="utf-8")
    draft = ConfigDocument(path)
    draft.data["agents"]["bot"]["env"]["OPENAI_API_KEY"] = "new-value"
    diff = draft.diff()
    assert "old-value" not in diff and "new-value" not in diff
    assert "<hidden:" in diff


def test_effective_proxy_inheritance_and_explicit_disable(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev:
    cpu: 2
    ram: 4G
    disk: 20G
    proxychains: socks5://127.0.0.1:18881
agents:
  inherited: {type: codex}
  disabled: {type: codex, proxychains: ''}
""", encoding="utf-8")
    draft = ConfigDocument(path)
    inherited = draft.effective_agent_network("inherited")
    disabled = draft.effective_agent_network("disabled")
    assert inherited[0][1] == "socks5://127.0.0.1:18881"
    assert disabled[0][1] is None


def test_mount_and_port_conflicts_are_advisory(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev:
    cpu: 2
    ram: 4G
    disk: 20G
    port-forwarding:
      - {type: local, vm-addr: '127.0.0.1:8000', host-addr: '0.0.0.0:8000'}
mounts:
  - {source: /tmp/project, target: /tmp/target}
  - {source: /tmp/project, target: /tmp/target}
""", encoding="utf-8")
    draft = ConfigDocument(path)
    draft.validate()
    warnings = draft.warnings()
    assert any("non-loopback" in warning for warning in warnings)
    assert any("source also mounted" in warning for warning in warnings)
    assert any("target also used" in warning for warning in warnings)


def test_unrelated_edit_preserves_effective_mount_backup_destination(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""global:
  backups_root_folder: /tmp/global-backups
vms:
  dev: {cpu: 2, ram: 4G, disk: 20G, backups_root_folder: /tmp/vm-backups}
agents:
  bot: {type: codex}
mounts:
  - {source: /tmp/project, backup: /tmp/custom-backup, allowed_agents: [bot]}
  - {source: /tmp/other}
""", encoding="utf-8")
    draft = ConfigDocument(path)
    before = draft.validate()
    backup_paths = [mount.backup for mount in before["mounts"]]
    draft.set_field("global", None, "check_new_version", False)
    draft.save()
    after = ConfigDocument(path).validate()
    assert [mount.backup for mount in after["mounts"]] == backup_paths
    assert after["mounts"][0].allowed_agents == ["bot"]
    assert before["agents"]["bot"] == after["agents"]["bot"]
