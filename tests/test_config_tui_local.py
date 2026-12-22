"""Host-side integration tests; no VM, SSH, or network is needed."""
import asyncio

from click.testing import CliRunner
from textual.widgets import Input

from agsekit_cli.commands.config_tui import config_tui_command
from agsekit_cli.config_editor import ConfigDocument
from agsekit_cli.tui.app import ConfigEditorApp, mount_source_labels


def test_mount_source_labels_use_shortest_unique_path_suffix():
    entries = [
        {"source": "/work/main/project"},
        {"source": "/work/home/project"},
        {"source": "/archive/home/project"},
        {"source": "/work/notes"},
    ]
    assert mount_source_labels(entries) == [
        "main/project", "work/home/project", "archive/home/project", "notes",
    ]
    assert mount_source_labels([{"source": "/main/project"}, {"source": "/home/project"}]) == [
        "main/project", "home/project",
    ]


def test_mount_tree_labels_update_when_source_changes(tmp_path):
    from textual.widgets import Tree

    path = tmp_path / "config.yaml"
    path.write_text("mounts:\n  - {source: /main/project}\n  - {source: /home/project}\n",
                    encoding="utf-8")

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            tree = app.query_one("#navigation", Tree)
            mount_section = tree.root.children[3]
            assert [node.label.plain.split(" → ")[0] for node in tree.root.children[3].children] == [
                "1: main/project", "2: home/project",
            ]
            app.selection = ("mounts", "1")
            await app._render_form()
            source = next(field for field in app.query(Input) if
                          getattr(field, "_config_field", (None, None))[1] == "source")
            source.value = "/home/other"
            await pilot.pause()
            assert tree.root.children[3] is mount_section
            assert [node.label.plain.split(" → ")[0] for node in tree.root.children[3].children] == [
                "1: project", "2: other",
            ]

    asyncio.run(run())


def test_tui_rejects_noninteractive(tmp_path):
    path = tmp_path / "new.yaml"
    result = CliRunner().invoke(config_tui_command, ["--config", str(path), "--non-interactive"])
    assert result.exit_code != 0
    assert not path.exists()


def test_tui_create_vm_and_discard(tmp_path):
    path = tmp_path / "new.yaml"
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(100, 40)) as pilot:
            assert not app.document.dirty
            app.selection = ("vms", None)
            app.action_add()
            await pilot.pause()
            app.screen.query_one("#object-name", Input).value = "dev"
            await pilot.press("enter")
            await pilot.pause()
            assert app.document.data["vms"]["dev"]["cpu"] == 2
            assert app.document.dirty
            app.action_exit_editor()
            await pilot.pause()
            await pilot.click("#choice-discard")
            await pilot.pause()
    asyncio.run(run())
    assert not path.exists()


def test_tui_creates_complete_configuration_without_vm_operations(tmp_path):
    path = tmp_path / "new.yaml"

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(100, 40)) as pilot:
            app.selection = ("vms", None)
            app.action_add()
            await pilot.pause()
            app.screen.query_one("#object-name", Input).value = "dev"
            await pilot.press("enter")
            await pilot.pause()
            app.selection = ("agents", None)
            app.action_add()
            await pilot.pause()
            app.screen.query_one("#object-name", Input).value = "bot"
            await pilot.press("enter")
            await pilot.pause()
            app.selection = ("mounts", None)
            app.action_add()
            await pilot.pause()
            source = next(field for field in app.query(Input) if
                          getattr(field, "_config_field", (None, None))[1] == "source")
            source.value = str(tmp_path / "project")
            await pilot.pause()
            app.action_save()
            await pilot.pause()
            await pilot.click("#choice-save")
            await pilot.pause()
            assert not app.document.dirty

    asyncio.run(run())
    saved = ConfigDocument(path)
    runtime = saved.validate()
    assert set(runtime["vms"]) == {"dev"}
    assert set(runtime["agents"]) == {"bot"}
    assert len(runtime["mounts"]) == 1


def test_tui_open_existing_and_edit_vm(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("vms:\n  dev: {cpu: 2, ram: 4G, disk: 20G}\n", encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(90, 30)) as pilot:
            app.selection = ("vms", "dev")
            await app._render_form()
            cpu = next(field for field in app.query(Input) if getattr(field, "_config_field", (None, None))[1] == "cpu")
            cpu.value = "4"
            await pilot.pause()
            assert app.document.data["vms"]["dev"]["cpu"] == 4
            app.action_diff()
            await pilot.pause()
            assert app.screen.__class__.__name__ == "DiffScreen"
            await pilot.click("#close-diff")
            app.action_save()
            await pilot.pause()
            await pilot.click("#choice-save")
            await pilot.pause()
            assert not app.document.dirty
    asyncio.run(run())
    assert "cpu: 4" in path.read_text(encoding="utf-8")


def test_existing_cloud_init_mapping_opens_without_rewriting_comments(tmp_path):
    path = tmp_path / "config.yaml"
    original = """vms:
  dev:
    cpu: 2
    ram: 4G
    disk: 20G
    cloud-init:
      # retain cloud-init comment
      package_update: true
"""
    path.write_text(original, encoding="utf-8")

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            app.selection = ("vms", "dev")
            await app._render_form()
            await pilot.pause()
            assert not app.document.dirty

    asyncio.run(run())
    assert path.read_text(encoding="utf-8") == original


def test_semantically_invalid_existing_entry_can_be_repaired(tmp_path):
    from textual.widgets import Button
    path = tmp_path / "config.yaml"
    path.write_text("vms:\n  dev: broken\n", encoding="utf-8")

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            app.selection = ("vms", "dev")
            await app._render_form()
            repair = next(button for button in app.query(Button) if hasattr(button, "_repair_target"))
            repair.press()
            await pilot.pause()
            await pilot.click("#choice-repair")
            await pilot.pause()
            assert app.document.data["vms"]["dev"]["cpu"] == 2
            app.document.validate()

    asyncio.run(run())


def test_cloud_init_edit_preserves_its_comments(tmp_path):
    from textual.widgets import TextArea
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev:
    cpu: 2
    ram: 4G
    disk: 20G
    cloud-init:
      # retain this note
      package_update: true
""", encoding="utf-8")

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            app.selection = ("vms", "dev")
            await app._render_form()
            area = app.query_one(TextArea)
            area.text = area.text.replace("true", "false")
            await pilot.pause()
            assert app.document.data["vms"]["dev"]["cloud-init"]["package_update"] is False
            assert "# retain this note" in app.document.render()

    asyncio.run(run())


def test_opening_forms_does_not_modify_yaml(tmp_path):
    path = tmp_path / "config.yaml"
    original = """# retain
vms:
  dev: {cpu: 2, ram: 4G, disk: 20G, http_proxy: 'socks5://localhost:1080'}
agents:
  bot: {type: codex, vm: dev}
mounts:
  - {source: /tmp/project}
"""
    path.write_text(original, encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(80, 24)) as pilot:
            for selection in (("vms", "dev"), ("agents", "bot"), ("mounts", "0"), ("global", None)):
                app.selection = selection
                await app._render_form()
                await pilot.pause()
            assert not app.document.dirty
    asyncio.run(run())
    assert path.read_text(encoding="utf-8") == original


def test_agent_rename_from_tui_updates_allowlist(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev: {cpu: 2, ram: 4G, disk: 20G, allowed_agents: [bot]}
agents:
  bot: {type: codex}
""", encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(80, 24)) as pilot:
            app.selection = ("agents", "bot")
            app.action_rename()
            await pilot.pause()
            app.screen.query_one("#object-name", Input).value = "helper"
            await pilot.press("enter")
            await pilot.pause()
            assert "helper" in app.document.data["agents"]
            assert app.document.data["vms"]["dev"]["allowed_agents"] == ["helper"]
    asyncio.run(run())


def test_vm_rename_is_unavailable(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("vms:\n  dev: {cpu: 2, ram: 4G, disk: 20G}\n", encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            app.selection = ("vms", "dev")
            app.action_rename()
            await pilot.pause()
            assert "dev" in app.document.data["vms"]
            assert not app.document.dirty
    asyncio.run(run())


def test_cli_path_precedence_and_invalid_yaml(tmp_path, monkeypatch):
    import agsekit_cli.commands.config_tui as command_module
    import agsekit_cli.config as config_module
    from agsekit_cli.tui.app import ConfigEditorApp
    calls = []
    monkeypatch.setattr(command_module, "is_interactive_terminal", lambda: True)
    monkeypatch.setattr(ConfigEditorApp, "run", lambda self: calls.append(self.document.path))
    monkeypatch.setattr(config_module, "DEFAULT_CONFIG_PATH", tmp_path / "default.yaml")
    monkeypatch.setenv("CONFIG_PATH", str(tmp_path / "env.yaml"))
    runner = CliRunner()
    explicit = tmp_path / "explicit.yaml"
    assert runner.invoke(config_tui_command, ["--config", str(explicit)]).exit_code == 0
    assert calls[-1] == explicit
    assert runner.invoke(config_tui_command, []).exit_code == 0
    assert calls[-1] == tmp_path / "env.yaml"
    monkeypatch.delenv("CONFIG_PATH")
    assert runner.invoke(config_tui_command, []).exit_code == 0
    assert calls[-1] == tmp_path / "default.yaml"
    assert not explicit.exists()
    explicit.write_text("vms: [", encoding="utf-8")
    result = runner.invoke(config_tui_command, ["--config", str(explicit)])
    assert result.exit_code != 0
    assert "config edit" in result.output


def test_tui_small_terminal_and_cyrillic_input(tmp_path, monkeypatch):
    from agsekit_cli.i18n import set_language
    path = tmp_path / "конфиг.yaml"
    monkeypatch.setenv("AGSEKIT_LANG", "ru")
    set_language("ru")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(60, 18)) as pilot:
            app.selection = ("vms", None)
            app.action_add()
            await pilot.pause()
            app.screen.query_one("#object-name", Input).value = "рабочая"
            await pilot.press("enter")
            await pilot.resize_terminal(45, 15)
            await pilot.pause()
            assert "рабочая" in app.document.data["vms"]
            assert not path.exists()
    asyncio.run(run())


def test_navigation_tree_selects_entity(tmp_path):
    from textual.widgets import Tree
    path = tmp_path / "config.yaml"
    path.write_text("vms:\n  dev: {cpu: 2, ram: 4G, disk: 20G}\n", encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            tree = app.query_one("#navigation", Tree)
            vm_node = tree.root.children[1].children[0]
            tree.select_node(vm_node)
            await pilot.pause()
            assert app.selection == ("vms", "dev")
    asyncio.run(run())


def test_tree_create_items_and_localized_footer(tmp_path, monkeypatch):
    from textual.widgets import Tree

    monkeypatch.setenv("AGSEKIT_LANG", "ru")
    path = tmp_path / "new.yaml"

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(100, 35)) as pilot:
            tree = app.query_one("#navigation", Tree)
            assert not tree.root.children[0].allow_expand
            assert app._bindings.key_to_bindings["f1"][0].description == "Помощь"
            assert app._bindings.key_to_bindings["f4"][0].description == "Добавить"
            vm_add = tree.root.children[1].children[-1]
            assert vm_add.label.plain == "[ ... Создать ВМ ... ]"
            tree.select_node(vm_add)
            await pilot.pause()
            app.screen.query_one("#object-name", Input).value = "dev"
            await pilot.press("enter")
            await pilot.pause()
            assert "dev" in app.document.data["vms"]
            agent_add = tree.root.children[2].children[-1]
            assert agent_add.label.plain == "[ ... Добавить агента ... ]"
            tree.select_node(agent_add)
            await pilot.pause()
            app.screen.query_one("#object-name", Input).value = "bot"
            await pilot.press("enter")
            await pilot.pause()
            assert "bot" in app.document.data["agents"]

    asyncio.run(run())
    assert not path.exists()


def test_agent_type_version_row_and_renamed_env_multiline(tmp_path):
    from textual.widgets import Button, Label, Select, TextArea

    path = tmp_path / "config.yaml"
    path.write_text("vms:\n  dev: {cpu: 2, ram: 4G, disk: 20G}\nagents:\n  bot: {type: codex, version: 1.2.3, env: {OLD: value}}\n", encoding="utf-8")

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(100, 40)) as pilot:
            app.selection = ("agents", "bot")
            await app._render_form()
            row = app.query_one(".agent-type-version")
            assert len(list(row.query(Label))) == 2
            assert len(list(row.query(Select))) == 2
            exact_version = row.query_one("#agent-version-exact", Input)
            assert exact_version.value == "1.2.3"
            assert exact_version.region.height == 1
            name = next(field for field in app.query(Input) if hasattr(field, "_env_name"))
            name.value = "NEW"
            await pilot.pause()
            edit = next(button for button in app.query(Button) if hasattr(button, "_env_multiline"))
            edit.press()
            await pilot.pause()
            assert app.screen.__class__.__name__ == "MultilineDialog"
            app.screen.query_one(TextArea).text = "one\ntwo"
            await pilot.click("#accept")
            await pilot.pause()
            assert app.document.data["agents"]["bot"]["env"] == {"NEW": "one\ntwo"}

    asyncio.run(run())


def test_keyboard_shortcuts_open_diff_and_exit(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("vms:\n  dev: {cpu: 2, ram: 4G, disk: 20G}\n", encoding="utf-8")

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            await pilot.press("f3")
            await pilot.pause()
            assert app.screen.__class__.__name__ == "DiffScreen"
            await pilot.press("escape")
            await pilot.pause()
            await pilot.press("f10")
            await pilot.pause()
            assert not app.document.dirty

    asyncio.run(run())


def test_opening_legacy_list_representations_is_noop(tmp_path):
    path = tmp_path / "config.yaml"
    original = """vms:
  dev: {cpu: 2, ram: 4G, disk: 20G, allowed_agents: bot}
agents:
  bot: {type: codex, vms: dev}
mounts:
  - {source: /tmp/project, allowed_agents: bot}
"""
    path.write_text(original, encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            for selection in (("vms", "dev"), ("agents", "bot"), ("mounts", "0")):
                app.selection = selection
                await app._render_form()
                await pilot.pause()
            assert not app.document.dirty
    asyncio.run(run())
    assert path.read_text(encoding="utf-8") == original


def test_env_table_masks_secret_without_changing_value(tmp_path):
    from textual.widgets import DataTable
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev: {cpu: 2, ram: 4G, disk: 20G}
agents:
  bot: {type: codex, env: {OPENAI_API_KEY: very-secret, RUST_LOG: warn}}
""", encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            app.selection = ("agents", "bot")
            await app._render_form()
            await pilot.pause()
            table = app.query_one(DataTable)
            assert table.get_row_at(0) == ["OPENAI_API_KEY", "********"]
            assert app.document.data["agents"]["bot"]["env"]["OPENAI_API_KEY"] == "very-secret"
            assert not app.document.dirty
    asyncio.run(run())


def test_env_rename_keeps_value_editor_and_reveal_in_sync(tmp_path):
    from textual.widgets import Button, DataTable
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev: {cpu: 2, ram: 4G, disk: 20G}
agents:
  bot: {type: codex, env: {OPENAI_API_KEY: very-secret}}
""", encoding="utf-8")

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            app.selection = ("agents", "bot")
            await app._render_form()
            name = next(field for field in app.query(Input) if hasattr(field, "_env_name"))
            value = next(field for field in app.query(Input) if hasattr(field, "_env_value"))
            table = app.query_one(DataTable)
            name.value = "SERVICE_TOKEN"
            await pilot.pause()
            value.value = "changed-secret"
            await pilot.pause()
            assert app.document.data["agents"]["bot"]["env"] == {"SERVICE_TOKEN": "changed-secret"}
            assert table.get_row_at(0) == ["SERVICE_TOKEN", "********"]
            reveal = next(button for button in app.query(Button) if getattr(button, "_reveal", None) is value)
            reveal.press()
            await pilot.pause()
            assert table.get_row_at(0) == ["SERVICE_TOKEN", "changed-secret"]
            reveal.press()
            await pilot.pause()
            assert table.get_row_at(0) == ["SERVICE_TOKEN", "********"]

    asyncio.run(run())


def test_env_multiline_editor_preserves_newlines_and_requires_secret_reveal(tmp_path):
    from textual.widgets import Button, TextArea
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev: {cpu: 2, ram: 4G, disk: 20G}
agents:
  bot: {type: codex, env: {SERVICE_TOKEN: old}}
""", encoding="utf-8")

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            app.selection = ("agents", "bot")
            await app._render_form()
            edit = next(button for button in app.query(Button) if hasattr(button, "_env_multiline"))
            edit.press()
            await pilot.pause()
            assert app.screen.__class__.__name__ != "MultilineDialog"
            reveal = next(button for button in app.query(Button) if hasattr(button, "_reveal"))
            reveal.press()
            await pilot.pause()
            edit.press()
            await pilot.pause()
            assert app.screen.__class__.__name__ == "MultilineDialog"
            app.screen.query_one(TextArea).text = "first line\nsecond line"
            await pilot.click("#accept")
            await pilot.pause()
            assert app.document.data["agents"]["bot"]["env"]["SERVICE_TOKEN"] == "first line\nsecond line"

    asyncio.run(run())


def test_tui_edits_global_mount_and_bundle(tmp_path):
    from textual.widgets import Button, Switch
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev: {cpu: 2, ram: 4G, disk: 20G}
mounts:
  - {source: /tmp/project}
""", encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(100, 40)) as pilot:
            global_path = next(field for field in app.query(Input) if getattr(field, "_config_field", (None, None))[1] == "backups_root_folder")
            global_path.value = "/tmp/backups"
            await pilot.pause()
            assert app.document.data["global"]["backups_root_folder"] == "/tmp/backups"
            app.selection = ("vms", "dev")
            await app._render_form()
            bundle = next(item for item in app.query(Switch) if getattr(item, "_list_choice", (None, None, None))[2] == "zram")
            bundle.value = True
            await pilot.pause()
            assert "zram" in app.document.data["vms"]["dev"]["install"]
            add_rule = next(item for item in app.query(Button) if hasattr(item, "_rule_add"))
            add_rule.press()
            await pilot.pause()
            assert app.document.data["vms"]["dev"]["port-forwarding"][0]["type"] == "local"
            app.selection = ("mounts", "0")
            await app._render_form()
            source = next(field for field in app.query(Input) if getattr(field, "_config_field", (None, None))[1] == "source")
            source.value = "/tmp/другой проект"
            await pilot.pause()
            assert app.document.data["mounts"][0]["source"] == "/tmp/другой проект"
    asyncio.run(run())


def test_form_layout_and_reset_do_not_rebuild_form(tmp_path):
    from textual.containers import VerticalScroll
    from textual.widgets import Button, Footer, Label
    path = tmp_path / "config.yaml"
    path.write_text("""global:
  ssh_keys_folder: /tmp/explicit-keys
vms:
  dev: {cpu: 2, ram: 4G, disk: 20G}
""", encoding="utf-8")

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(100, 30)) as pilot:
            assert app.query(Footer)
            assert not app.query("#actions")
            form = app.query_one("#form", VerticalScroll)
            field = next(widget for widget in app.query(Input) if
                         getattr(widget, "_config_field", (None, None))[1] == "ssh_keys_folder")
            label = field.parent.query_one(Label)
            assert label.region.height == field.region.height == field.parent.region.height == 1
            assert label.styles.content_align_vertical == "middle"
            assert field._source_hint.styles.margin.bottom == 1
            before = tuple(form.children)
            reset = next(button for button in app.query(Button) if
                         getattr(button, "_reset_field", (None, None))[1] == "ssh_keys_folder")
            assert reset.region.height == 1
            reset.press()
            await pilot.pause()
            assert tuple(form.children) == before
            assert field.value == ""
            assert "ssh_keys_folder" not in app.document.data["global"]
            assert "Source:" in str(field._source_hint.render()) or "Источник" in str(field._source_hint.render())

    asyncio.run(run())


def test_forwarding_row_selection_edits_selected_rule(tmp_path):
    from textual.widgets import DataTable, Select
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev:
    cpu: 2
    ram: 4G
    disk: 20G
    port-forwarding:
      - {type: local, vm-addr: '127.0.0.1:8000', host-addr: '127.0.0.1:8080'}
      - {type: remote, vm-addr: '127.0.0.1:9000', host-addr: '127.0.0.1:9090'}
""", encoding="utf-8")

    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(100, 40)) as pilot:
            app.selection = ("vms", "dev")
            await app._render_form()
            table = next(widget for widget in app.query(DataTable) if hasattr(widget, "_rules_entry"))
            first = next(widget for widget in app.query(Input) if
                         getattr(widget, "_config_field", (None, None))[1] == "vm-addr")
            assert first.value == "127.0.0.1:8000"
            table.move_cursor(row=1)
            await pilot.pause()
            second = next(widget for widget in app.query(Input) if
                          getattr(widget, "_config_field", (None, None))[1] == "vm-addr")
            assert second.value == "127.0.0.1:9000"
            second.value = "127.0.0.1:9010"
            await pilot.pause()
            assert table.get_row_at(1)[1] == "127.0.0.1:9010"
            assert app.document.data["vms"]["dev"]["port-forwarding"][0]["vm-addr"] == "127.0.0.1:8000"
            kind = next(widget for widget in app.query(Select) if
                        getattr(widget, "_config_field", (None, None))[1] == "type")
            kind.value = "socks5"
            await pilot.pause()
            assert not any(getattr(widget, "_config_field", (None, None))[1] == "host-addr"
                           for widget in app.query(Input))
            assert table.get_row_at(1)[0] == "socks5"

    asyncio.run(run())


def test_invalid_existing_config_can_be_repaired_and_saved(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("vms:\n  dev: {cpu: 0, ram: 4G, disk: 20G}\n", encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(80, 24)) as pilot:
            app.selection = ("vms", "dev")
            await app._render_form()
            cpu = next(field for field in app.query(Input) if getattr(field, "_config_field", (None, None))[1] == "cpu")
            cpu.value = "2"
            await pilot.pause()
            app.action_save()
            await pilot.pause()
            await pilot.click("#choice-save")
            await pilot.pause()
            assert not app.document.dirty
    asyncio.run(run())
    assert "cpu: 2" in path.read_text(encoding="utf-8")


def test_tui_conflict_reload_discards_local_draft(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("vms:\n  dev: {cpu: 2, ram: 4G, disk: 20G}\n", encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test(size=(80, 24)) as pilot:
            app.selection = ("vms", "dev")
            await app._render_form()
            cpu = next(field for field in app.query(Input) if getattr(field, "_config_field", (None, None))[1] == "cpu")
            cpu.value = "4"
            await pilot.pause()
            path.write_text("vms:\n  dev: {cpu: 8, ram: 4G, disk: 20G}\n", encoding="utf-8")
            app.action_save()
            await pilot.pause()
            await pilot.click("#choice-save")
            await pilot.pause()
            assert app.screen.__class__.__name__ == "ChoiceDialog"
            await pilot.click("#choice-reload")
            await pilot.pause()
            assert app.document.data["vms"]["dev"]["cpu"] == 8
            assert not app.document.dirty
    asyncio.run(run())


def test_tui_deleting_referenced_agent_preserves_restriction(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  dev: {cpu: 2, ram: 4G, disk: 20G, allowed_agents: [bot]}
agents:
  bot: {type: codex}
""", encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            app.selection = ("agents", "bot")
            app.action_delete()
            await pilot.pause()
            await pilot.click("#choice-remove")
            await pilot.pause()
            assert app.document.data["vms"]["dev"]["allowed_agents"] == []
            assert "bot" not in app.document.data["agents"]
    asyncio.run(run())


def test_tui_deleting_first_vm_reassigns_implicit_mount(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""vms:
  first: {cpu: 2, ram: 4G, disk: 20G}
  second: {cpu: 2, ram: 4G, disk: 20G}
mounts:
  - {source: /tmp/project}
""", encoding="utf-8")
    async def run():
        app = ConfigEditorApp(ConfigDocument(path))
        async with app.run_test() as pilot:
            app.selection = ("vms", "first")
            app.action_delete()
            await pilot.pause()
            await pilot.click("#choice-reassign-0")
            await pilot.pause()
            assert app.document.data["mounts"][0]["vm"] == "second"
            assert "first" not in app.document.data["vms"]
    asyncio.run(run())
