"""Textual configuration editor. All file operations live in ConfigDocument."""
from __future__ import annotations

import asyncio
import copy
import io
from pathlib import Path
from typing import Any, Iterable, List, Optional, Tuple

from rich.text import Text
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, Select, Static, Switch, TextArea, Tree

from ..agents_modules import SUPPORTED_AGENT_TYPES
from ..config import ConfigError, default_global_config, default_mount_backup, default_mount_target
from ..config_editor import ConfigConflictError, ConfigDocument
from ..i18n import tr
from ..vm_bundle_definitions import BUNDLE_DEFINITIONS
from ..vm_bundles import resolve_bundles


def t(key: str, **params: Any) -> str:
    return tr("config_tui." + key, **params)


def mount_source_labels(entries: list) -> List[str]:
    """Show the shortest trailing path that distinguishes each mount source."""
    paths = []
    for entry in entries:
        source = str(entry.get("source") or "") if isinstance(entry, dict) else ""
        normalized = source.replace("\\", "/").rstrip("/")
        parts = tuple(part for part in normalized.split("/") if part)
        paths.append((("/",) if normalized.startswith("/") else ()) + parts if parts else ("?",))

    labels = []
    for index, parts in enumerate(paths):
        depth = 1
        while depth < len(parts) and any(
            other_index != index and other[-depth:] == parts[-depth:]
            for other_index, other in enumerate(paths)
        ):
            depth += 1
        chosen = parts[-depth:]
        labels.append("/" + "/".join(chosen[1:]) if chosen[0] == "/" else "/".join(chosen))
    return labels


class ChoiceDialog(ModalScreen[str]):
    BINDINGS = [("escape", "close", "Cancel")]
    DEFAULT_CSS = """ChoiceDialog {align: center middle; background: $background 70%;}
    ChoiceDialog > Vertical {width: 75%; max-width: 90; height: auto; padding: 1 2; border: heavy $accent; background: $surface;}
    ChoiceDialog Button {margin: 1 1 0 0;}"""

    def __init__(self, message: str, choices: List[Tuple[str, str]]) -> None:
        super().__init__()
        self.message = message
        self.choices = choices

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.message)
            with Horizontal():
                for key, label in self.choices:
                    yield Button(label, id="choice-" + key)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id[7:])

    def action_close(self) -> None:
        self.dismiss("cancel")


class NameDialog(ModalScreen[Optional[str]]):
    BINDINGS = [("escape", "close", "Cancel")]
    DEFAULT_CSS = """NameDialog {align: center middle; background: $background 70%;}
    NameDialog > Vertical {width: 70%; max-width: 70; height: auto; padding: 1 2; border: heavy $accent; background: $surface;}"""

    def __init__(self, message: str, initial: str = "") -> None:
        super().__init__()
        self.message = message
        self.initial = initial

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.message)
            yield Input(value=self.initial, id="object-name")
            with Horizontal():
                yield Button(t("save"), id="accept")
                yield Button(t("cancel"), id="cancel")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.dismiss(event.value.strip() or None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(self.query_one("#object-name", Input).value.strip() or None if event.button.id == "accept" else None)

    def action_close(self) -> None:
        self.dismiss(None)


class MultilineDialog(ModalScreen[Optional[str]]):
    BINDINGS = [("escape", "close", "Cancel")]
    DEFAULT_CSS = """MultilineDialog {align: center middle; background: $background 70%;}
    MultilineDialog > Vertical {width: 80%; height: 70%; padding: 1 2; border: heavy $accent; background: $surface;}
    MultilineDialog TextArea {height: 1fr;}"""

    def __init__(self, label: str, value: str) -> None:
        super().__init__()
        self.label = label
        self.value = value

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.label)
            yield TextArea(self.value, id="multiline-value")
            with Horizontal():
                yield Button(t("save"), id="accept")
                yield Button(t("cancel"), id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(self.query_one("#multiline-value", TextArea).text if event.button.id == "accept" else None)

    def action_close(self) -> None:
        self.dismiss(None)


class DiffScreen(ModalScreen[None]):
    BINDINGS = [("escape", "close", "Close")]
    DEFAULT_CSS = """DiffScreen {align: center middle; background: $background 70%;}
    DiffScreen > Vertical {width: 95%; height: 90%; border: heavy $accent; background: $surface; padding: 1;}
    DiffScreen #diff-scroll {height: 1fr;} DiffScreen #diff-actions {height: 3;}"""

    def __init__(self, document: ConfigDocument) -> None:
        super().__init__()
        self.document = document
        self.reveal = False

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(t("diff"))
            with VerticalScroll(id="diff-scroll"):
                yield Static("", id="diff-content")
            with Horizontal(id="diff-actions"):
                yield Button(t("reveal"), id="toggle-secret")
                yield Button(t("close"), id="close-diff")

    def on_mount(self) -> None:
        self._refresh()

    def _refresh(self) -> None:
        contents = self.document.diff(reveal=self.reveal) or t("no_changes")
        renderable = Text()
        for line in contents.splitlines(keepends=True):
            style = "green" if line.startswith("+") and not line.startswith("+++") else "red" if line.startswith("-") and not line.startswith("---") else ""
            renderable.append(line, style=style)
        self.query_one("#diff-content", Static).update(renderable)
        self.query_one("#toggle-secret", Button).label = t("hide") if self.reveal else t("reveal")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "close-diff":
            self.dismiss()
        else:
            self.reveal = not self.reveal
            self._refresh()

    def action_close(self) -> None:
        self.dismiss()


class ConfigEditorApp(App[None]):
    TITLE = "AGSEKIT"
    CSS = """#topline {height: 2; padding: 0 1; background: $primary; color: $text;}
    #main {height: 1fr;}
    #navigation {width: 28%; min-width: 20; border-right: solid $accent;}
    #form {width: 1fr; padding: 1 2;}
    #status {height: 2; padding: 0 1; background: $surface;}
    Input {height: 1; min-height: 1; padding: 0 1; border: none;}
    Input:focus {border: none;}
    Input.-invalid, Input.-invalid:focus {border: none; background: $error 20%;}
    .section {text-style: bold; margin: 1 0 0 0;}
    .hint {color: $text-muted; margin-bottom: 1;}
    .row {height: auto; margin: 0 0 1 0;}
    .row Label {width: 28; height: 1; content-align: left middle;}
    .select-row Label, .switch-row Label {height: 3;}
    .row Input {width: 1fr;}
    .row Select {width: 1fr;}
    .row Button {height: 1; min-height: 1; border: none; padding: 0 1;}
    .forwarding-details {height: auto;}
    .agent-type-version {height: 3; margin-bottom: 1;}
    .agent-type-version Label {width: auto; height: 3; content-align: left middle; margin-right: 1;}
    .agent-type-version #agent-type {width: 1fr;}
    .agent-type-version #agent-version-mode {width: 18;}
    .agent-type-version #agent-version-exact {width: 14; margin-top: 1;}
    DataTable {height: auto; max-height: 12;}
    """
    BINDINGS = []

    def __init__(self, document: ConfigDocument) -> None:
        super().__init__()
        self.document = document
        self.selection: Tuple[str, Optional[str]] = ("global", None)
        self._building = False
        self._message = ""
        self._global_entry = None
        self._cloud_text = {}
        self._form_errors = set()
        self._selected_rules = {}
        self._form_lock = asyncio.Lock()
        for key, action in (("f1", "help"), ("f2", "save"), ("ctrl+s", "save"),
                            ("f3", "diff"), ("f4", "add"), ("f5", "duplicate"),
                            ("f6", "rename"), ("f7", "revert"), ("f8", "delete"),
                            ("f10", "exit_editor")):
            self.bind(key, action, description=t("binding." + action))

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("", id="topline")
        with Horizontal(id="main"):
            yield Tree(t("navigation"), id="navigation")
            yield VerticalScroll(id="form")
        yield Static("", id="status")
        yield Footer()

    async def on_mount(self) -> None:
        self._editor_screen = self.screen
        self._refresh_tree()
        await self._render_form()
        self._refresh_status()

    def _refresh_tree(self) -> None:
        tree = self.query_one("#navigation", Tree)
        tree.root.remove_children()
        tree.root.add_leaf(t("global"), data=("global", None))
        for section, label in (("vms", "vms"), ("agents", "agents"), ("mounts", "mounts")):
            parent = tree.root.add(t(label), data=(section, None), expand=True)
            entries = self.document.data.get(section) or ([] if section == "mounts" else {})
            if section == "mounts":
                if isinstance(entries, list):
                    source_labels = mount_source_labels(entries)
                    for index, entry in enumerate(entries):
                        parent.add_leaf(self._mount_tree_label(entry, index, source_labels[index]),
                                        data=(section, str(index)))
            elif isinstance(entries, dict):
                for name in entries:
                    parent.add_leaf(str(name), data=(section, str(name)))
            if section in ("vms", "agents"):
                parent.add_leaf(t("tree_add_vm" if section == "vms" else "tree_add_agent"),
                                data=("add", section))
        tree.root.expand()

    @staticmethod
    def _mount_tree_label(entry: Any, index: int, source_label: str) -> str:
        if not isinstance(entry, dict):
            return f"{index + 1}: {t('invalid_entry')}"
        return (f"{index + 1}: {source_label} → "
                f"{entry.get('vm', t('first_vm'))}:{entry.get('target', t('default'))}")

    def _refresh_mount_tree_labels(self) -> None:
        entries = self.document.data.get("mounts") or []
        if not isinstance(entries, list):
            return
        tree = self.query_one("#navigation", Tree)
        mount_nodes = tree.root.children[3].children
        if len(mount_nodes) != len(entries):
            self._refresh_tree()
            return
        for index, (node, entry, source_label) in enumerate(
            zip(mount_nodes, entries, mount_source_labels(entries))
        ):
            node.set_label(self._mount_tree_label(entry, index, source_label))

    async def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        if event.node.data:
            if event.node.data[0] == "add":
                self._add_section(event.node.data[1])
                return
            self.selection = event.node.data
            await self._render_form()

    async def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        table = event.data_table
        async with self._form_lock:
            if (self._building or not table.is_attached or not hasattr(table, "_rules_entry") or
                    self.selection != ("vms", table._rules_vm)):
                return
            self._selected_rules[table._rules_vm] = event.cursor_row
            await self._render_rule_details(table._rules_details, table, table._rules_entry, event.cursor_row)

    def _entry(self) -> Any:
        section, name = self.selection
        if section == "global":
            if self._global_entry is None:
                value = self.document.data.get("global")
                self._global_entry = {} if value is None else value
            return self._global_entry
        if name is None:
            return None
        if section == "mounts":
            return self.document.data["mounts"][int(name)]
        return self.document.data[section][name]

    def _section(self, label: str) -> Static:
        return Static(t(label), classes="section")

    async def _mount_field(self, container: VerticalScroll, entry: dict, key: str, *, kind: str = "str",
                           label: Optional[str] = None, options: Optional[List[Tuple[str, str]]] = None,
                           optional: bool = True) -> Any:
        row = Horizontal(classes="row " + ("select-row" if kind == "select" else "switch-row" if kind == "bool" else ""))
        await container.mount(row)
        await row.mount(Label(label or t("field." + key)))
        value = entry.get(key)
        if kind == "bool":
            control = Switch(value=bool(value) if key in entry else key in ("check_new_version", "first_backup"))
        elif kind == "select":
            choices = options or []
            if optional:
                choices = [(t("default"), "__unset__")] + choices
            control = Select(choices, value=str(value) if value is not None else "__unset__")
        else:
            control = Input(value="" if value is None else str(value), placeholder=t("default") if optional else "")
        control._config_field = (entry, key, kind, optional)
        await row.mount(control)
        if optional and kind != "select":
            reset = Button(t("reset"), variant="default")
            reset._reset_field = (entry, key, control)
            await row.mount(reset)
        if optional:
            hint = Static(self._field_source(entry, key), classes="hint")
            control._source_hint = hint
            await container.mount(hint)
        return control

    def _field_source(self, entry: dict, key: str) -> str:
        if key not in entry:
            source = t("source_default")
            if entry is self._global_entry and hasattr(default_global_config(), key):
                source += " · " + t("effective") + ": " + str(getattr(default_global_config(), key))
            return source
        if entry[key] is None:
            return t("source_null")
        if entry[key] in ("", [], {}):
            return t("source_empty")
        return t("source_explicit")

    async def _mount_list(self, container: VerticalScroll, entry: dict, key: str, label: Optional[str] = None,
                          *, choices: Optional[Iterable[str]] = None) -> None:
        await container.mount(self._section(label or "field." + key))
        current = entry.get(key)
        if choices is not None:
            items = current if isinstance(current, list) else (current.split(",") if isinstance(current, str) else [])
            selected = [str(x).strip().split(":", 1)[0] for x in items]
            for item in choices:
                row = Horizontal(classes="row switch-row")
                await container.mount(row)
                await row.mount(Label(str(item)))
                toggle = Switch(value=str(item) in selected)
                toggle._list_choice = (entry, key, str(item))
                await row.mount(toggle)
                if str(item) in selected and key == "install" and BUNDLE_DEFINITIONS[item].supports_version:
                    version = next((str(x).partition(":")[2] for x in current if str(x).split(":", 1)[0] == item), "")
                    field = Input(value=version, placeholder=t("version"))
                    field._bundle_version = (entry, key, str(item))
                    await row.mount(field)
            return
        if not isinstance(current, list):
            current = []
        for index, item in enumerate(current):
            row = Horizontal(classes="row")
            await container.mount(row)
            field = Input(value=str(item))
            field._list_field = (entry, key, index)
            await row.mount(field)
            remove = Button("×")
            remove._list_remove = (entry, key, index)
            await row.mount(remove)
            for delta, glyph in ((-1, "↑"), (1, "↓")):
                move = Button(glyph)
                move._list_move = (entry, key, index, delta)
                await row.mount(move)
        add = Button(t("add_item"))
        add._list_add = (entry, key)
        await container.mount(add)

    async def _render_form(self) -> None:
        async with self._form_lock:
            await self._render_form_unlocked()

    async def _render_form_unlocked(self) -> None:
        self._building = True
        form = self.query_one("#form", VerticalScroll)
        await form.remove_children()
        section, name = self.selection
        entry = self._entry()
        if entry is None:
            await form.mount(self._section(section), Static(t("overview", count=len(self.document.data.get(section) or []))))
            raw_section = self.document.data.get(section)
            expected = list if section == "mounts" else dict
            if raw_section is not None and not isinstance(raw_section, expected):
                await form.mount(Static(t("invalid_entry")))
                repair = Button(t("replace_with_defaults"))
                repair._repair_target = (section, None)
                await form.mount(repair)
        elif not isinstance(entry, dict):
            await form.mount(self._section(section), Static(t("invalid_entry")))
            repair = Button(t("replace_with_defaults"))
            repair._repair_target = (section, name)
            await form.mount(repair)
        elif section == "global":
            await form.mount(self._section("paths"))
            for key in ("ssh_keys_folder", "systemd_env_folder", "state_file", "backups_root_folder"):
                await self._mount_field(form, entry, key)
            await form.mount(self._section("background"))
            await self._mount_field(form, entry, "portforward_config_check_interval_sec", kind="int")
            await form.mount(self._section("version_check"))
            await self._mount_field(form, entry, "check_new_version", kind="bool")
            await self._mount_field(form, entry, "check_new_version_interval_sec", kind="int")
            await form.mount(self._section("http_proxy"))
            pool = entry.get("http_proxy_port_pool") or {}
            for key in ("start", "end"):
                await self._mount_field(form, pool, key, kind="int", label=t("field.http_proxy_port_pool") + "." + key)
        elif section == "vms":
            await form.mount(self._section("vm_general"), Static(f"{t('name')}: {name}"))
            for key, kind in (("cpu", "int"), ("ram", "str"), ("disk", "str"),
                              ("old_default_mounts", "bool"), ("backups_root_folder", "str")):
                await self._mount_field(form, entry, key, kind=kind, optional=key not in ("cpu", "ram", "disk"))
            await self._mount_list(form, entry, "install", "software", choices=sorted(BUNDLE_DEFINITIONS))
            try:
                requested = entry.get("install") or []
                dependencies = [item.raw for item in resolve_bundles(requested, str(name)) if item.raw not in requested]
                if dependencies:
                    await form.mount(Static(t("resolved_dependencies") + ": " + ", ".join(dependencies), classes="hint"))
            except ValueError:
                pass
            await form.mount(self._section("network"))
            await self._mount_field(form, entry, "proxychains")
            await self._mount_proxy(form, entry)
            await self._mount_rules(form, entry)
            await self._mount_access(form, entry, "allowed_agents", self.document.data.get("agents") or {})
            if "allowed_agents" not in entry:
                await form.mount(Static(t("access_unrestricted"), classes="hint"))
            await form.mount(self._section("cloud_init"))
            cloud_output = io.StringIO()
            self.document.yaml.dump(entry.get("cloud-init") or {}, cloud_output)
            area = TextArea(self._cloud_text.get(name, cloud_output.getvalue()))
            area._cloud_init = entry
            await form.mount(area)
            await form.mount(self._section("related_agents"))
            for agent_name, agent in (self.document.data.get("agents") or {}).items():
                if not isinstance(agent, dict):
                    continue
                vms = agent.get("vms")
                bound = vms if isinstance(vms, list) else (vms.split(",") if isinstance(vms, str) else [])
                if (not agent.get("vm") and not bound) or agent.get("vm") == name or name in [str(item).strip() for item in bound]:
                    related_button = Button(str(agent_name))
                    related_button._navigate = ("agents", str(agent_name))
                    await form.mount(related_button)
            await form.mount(self._section("related_mounts"))
            first = next(iter(self.document.data.get("vms") or {}), None)
            for index, mount in enumerate(self.document.data.get("mounts") or []):
                if isinstance(mount, dict) and (mount.get("vm") == name or (not mount.get("vm") and name == first)):
                    related_button = Button(str(mount.get("source", index)))
                    related_button._navigate = ("mounts", str(index))
                    await form.mount(related_button)
        elif section == "agents":
            await form.mount(self._section("agent_general"), Static(f"{t('name')}: {name}"))
            type_version = Horizontal(classes="agent-type-version")
            await form.mount(type_version)
            await type_version.mount(Label(t("field.type")))
            agent_type = Select([(x, x) for x in SUPPORTED_AGENT_TYPES],
                                value=str(entry["type"]) if "type" in entry else "__unset__", id="agent-type")
            agent_type._config_field = (entry, "type", "select", False)
            await type_version.mount(agent_type)
            if entry.get("type") == "custom":
                mode = "argv" if isinstance(entry.get("command"), list) else "string"
                command_mode = Select([(t("command_string"), "string"), (t("command_argv"), "argv")], value=mode)
                command_mode._command_mode = entry
                await form.mount(command_mode)
                if mode == "argv":
                    await self._mount_list(form, entry, "command", "command")
                else:
                    await self._mount_field(form, entry, "command")
            else:
                version = entry.get("version")
                mode = "latest" if version is None else ("stable" if version == "stable" else "exact")
                await type_version.mount(Label(t("field.version")))
                selector = Select([(t("latest"), "latest"), (t("stable"), "stable"), (t("exact"), "exact")],
                                  value=mode, id="agent-version-mode")
                selector._version_mode = entry
                await type_version.mount(selector)
                if mode == "exact":
                    exact_version = Input(value=str(version), id="agent-version-exact")
                    exact_version._config_field = (entry, "version", "str", False)
                    await type_version.mount(exact_version)
            await form.mount(self._section("bindings"))
            await form.mount(Static(t("all_vms_hint"), classes="hint"))
            await self._mount_field(form, entry, "vm", kind="select", options=[(x, x) for x in self.document.data.get("vms") or {}])
            await self._mount_list(form, entry, "vms", choices=self.document.data.get("vms") or {})
            await self._mount_env(form, entry)
            await self._mount_list(form, entry, "default-args", "arguments")
            await form.mount(self._section("network"))
            proxy_mode = "inherit" if "proxychains" not in entry else ("disabled" if entry["proxychains"] is None else "custom")
            proxy_selector = Select([(t("inherit"), "inherit"), (t("disabled"), "disabled"), (t("custom"), "custom")], value=proxy_mode)
            proxy_selector._proxychains_mode = entry
            await form.mount(Label(t("field.proxychains")), proxy_selector)
            if proxy_mode == "custom":
                await self._mount_field(form, entry, "proxychains", optional=False)
            await self._mount_proxy(form, entry)
            try:
                for vm_name, socks, http in self.document.effective_agent_network(name):
                    await form.mount(Static(f"{vm_name}: proxychains={socks or t('disabled')}, http_proxy={http or t('disabled')}", classes="hint"))
            except Exception:
                pass
        else:
            await form.mount(self._section("mount_general"))
            for key in ("source", "target", "backup"):
                await self._mount_field(form, entry, key, optional=key == "backup")
            await self._mount_field(form, entry, "vm", kind="select", options=[(x, x) for x in self.document.data.get("vms") or {}])
            await form.mount(self._section("backups"))
            for key in ("interval", "max_backups"):
                await self._mount_field(form, entry, key, kind="int")
            await self._mount_field(form, entry, "backup_clean_method", kind="select", options=[("thin", "thin"), ("tail", "tail")])
            await self._mount_field(form, entry, "first_backup", kind="bool")
            await self._mount_access(form, entry, "allowed_agents", self.document.data.get("agents") or {})
            if "allowed_agents" not in entry:
                vm_name = entry.get("vm") or next(iter(self.document.data.get("vms") or {}), None)
                vm = (self.document.data.get("vms") or {}).get(vm_name, {})
                policy = vm.get("allowed_agents")
                await form.mount(Static(t("inherited_access") + ": " + (", ".join(policy) if isinstance(policy, list) else str(policy) if policy else t("unrestricted")), classes="hint"))
            try:
                source = entry.get("source")
                if source:
                    await form.mount(Static(t("effective_target") + ": " + str(entry.get("target") or default_mount_target(Path(source))), classes="hint"))
                    try:
                        effective = self.document.validate()["mounts"][int(name)]
                        backup = effective.backup
                    except Exception:
                        backup = entry.get("backup") or default_mount_backup(Path(source))
                    await form.mount(Static(t("effective_backup") + ": " + str(backup), classes="hint"))
            except Exception:
                pass
        self._building = False
        self._refresh_status()

    async def _mount_access(self, form: VerticalScroll, entry: dict, key: str, choices: dict) -> None:
        await form.mount(self._section("access"))
        mode = "inherit" if key not in entry or entry[key] is None else "restrict"
        selector = Select([(t("unrestricted"), "inherit"), (t("restricted"), "restrict")], value=mode)
        selector._access_mode = (entry, key)
        await form.mount(selector)
        if mode == "restrict":
            await self._mount_list(form, entry, key, choices=choices)

    async def _mount_proxy(self, form: VerticalScroll, entry: dict) -> None:
        value = entry.get("http_proxy")
        agent = self.selection[0] == "agents"
        mode = ("disabled" if agent and "http_proxy" in entry else "inherit" if agent else "off") if value is None else ("upstream" if isinstance(value, str) or "upstream" in value else "direct")
        choices = [(t("inherit"), "inherit"), (t("disabled"), "disabled")] if agent else [(t("default"), "off")]
        selector = Select(choices + [(t("direct"), "direct"), (t("upstream"), "upstream")], value=mode)
        selector._proxy_mode = entry
        await form.mount(Label(t("field.http_proxy")), selector)
        if mode in ("direct", "upstream"):
            proxy = value if isinstance(value, dict) else {"upstream": value}
            await self._mount_field(form, proxy, "url" if mode == "direct" else "upstream", optional=False)
            if mode == "upstream":
                await self._mount_field(form, proxy, "listen")

    async def _mount_env(self, form: VerticalScroll, entry: dict) -> None:
        await form.mount(self._section("environment"))
        env = entry.get("env") or {}
        if not isinstance(env, dict):
            return
        table = DataTable(cursor_type="row")
        table.add_columns(t("variable"), t("value"))
        table._env_entry = entry
        await form.mount(table)
        for key, value in env.items():
            row = Horizontal(classes="row")
            await form.mount(row)
            name_field = Input(value=str(key), placeholder=t("variable"))
            name_field._env_name = (entry, key)
            await row.mount(name_field)
            secret = self._secret_env_name(str(key))
            value_field = Input(value=str(value), password=secret)
            value_field._env_value = (entry, key)
            value_field._env_table = table
            value_field._env_revealed = False
            name_field._env_value_widget = value_field
            await row.mount(value_field)
            reveal = Button(t("reveal"))
            reveal._reveal = value_field
            await row.mount(reveal)
            multiline = Button(t("edit_multiline"))
            multiline._env_multiline = value_field
            await row.mount(multiline)
            remove = Button("×")
            remove._env_remove = value_field
            await row.mount(remove)
        self._refresh_env_table(table)
        add = Button(t("add_item"))
        add._env_add = entry
        await form.mount(add)

    @staticmethod
    def _secret_env_name(name: str) -> bool:
        return any(token in name.lower() for token in ("key", "token", "secret", "pass", "credential", "auth"))

    def _refresh_env_table(self, table: DataTable) -> None:
        table.clear()
        fields = {field._env_value[1]: field for field in self.query(Input) if
                  getattr(field, "_env_table", None) is table}
        for key, value in table._env_entry.get("env", {}).items():
            field = fields.get(key)
            hidden = self._secret_env_name(str(key)) and not (field and field._env_revealed)
            table.add_row(str(key), "********" if hidden else str(value))

    async def _mount_rules(self, form: VerticalScroll, entry: dict) -> None:
        await form.mount(self._section("forwarding"))
        table = DataTable(cursor_type="row")
        for key in ("type", "vm-addr", "host-addr"):
            table.add_column(t("field." + key), key=key)
        table._rules_entry = entry
        table._rules_vm = self.selection[1]
        await form.mount(table)
        rules = entry.get("port-forwarding") or []
        for index, rule in enumerate(rules):
            table.add_row(str(rule.get("type", "")), str(rule.get("vm-addr", "")),
                          str(rule.get("host-addr", "")), key=str(index))
        details = Vertical(classes="forwarding-details")
        table._rules_details = details
        await form.mount(details)
        if rules:
            selected = min(self._selected_rules.get(self.selection[1], 0), len(rules) - 1)
            self._selected_rules[self.selection[1]] = selected
            table.move_cursor(row=selected)
            await self._render_rule_details(details, table, entry, selected)
        add = Button(t("add_rule"))
        add._rule_add = entry
        await form.mount(add)

    async def _render_rule_details(self, details: Vertical, table: DataTable, entry: dict, index: int) -> None:
        await details.remove_children()
        rules = entry.get("port-forwarding") or []
        if index >= len(rules):
            return
        rule = rules[index]
        await details.mount(Static(f"{index + 1}. {rule.get('type', '?')}"))
        direction = {"local": "local_direction", "remote": "remote_direction", "socks5": "socks_direction"}.get(rule.get("type"))
        if direction:
            await details.mount(Static(t(direction), classes="hint"))
        for key in ("type", "vm-addr", "host-addr"):
            if key == "host-addr" and rule.get("type") == "socks5":
                continue
            control = await self._mount_field(details, rule, key, kind="select" if key == "type" else "str",
                                              options=[(kind, kind) for kind in ("local", "remote", "socks5")] if key == "type" else None,
                                              optional=False)
            control._rule_table = (table, index)
        remove = Button(t("delete"))
        remove._rule_remove = (entry, index)
        await details.mount(remove)
        duplicate = Button(t("duplicate"))
        duplicate._rule_duplicate = (entry, index)
        await details.mount(duplicate)

    def _changed(self) -> None:
        if self.selection[0] == "global" and self._global_entry:
            self.document.data["global"] = self._global_entry
        self._refresh_status()

    def _refresh_status(self) -> None:
        self._editor_screen.query_one("#topline", Static).update(t("title") + "  " + str(self.document.path) +
                                                  ("  *" if self.document.dirty else "") +
                                                  ("  " + t("new") if self.document._original is None else ""))
        try:
            self.document.validate()
            warnings = self.document.warnings()
            result = t("valid") + (f"; {len(warnings)} {t('warnings')}" if warnings else "")
        except Exception as exc:
            result = t("invalid") + ": " + str(exc)
        self._editor_screen.query_one("#status", Static).update(result + "  |  " + (t("unsaved") if self.document.dirty else t("saved")) +
                                                 ("  |  " + self._message if self._message else ""))

    def on_input_changed(self, event: Input.Changed) -> None:
        if self._building or (not self.screen_stack or self.screen_stack[-1] is not self._editor_screen):
            return
        widget = event.input
        if hasattr(widget, "_config_field"):
            entry, key, kind, optional = widget._config_field
            value = event.value
            if optional and not value:
                entry.pop(key, None)
            elif kind == "int":
                try:
                    entry[key] = int(value)
                except ValueError:
                    entry[key] = value
            else:
                entry[key] = value
            if self.selection[0] == "global" and entry is not self._global_entry and entry:
                self._global_entry["http_proxy_port_pool"] = entry
            if key in ("url", "upstream", "listen") and self.selection[0] in ("vms", "agents"):
                self._entry()["http_proxy"] = entry
            if hasattr(widget, "_source_hint"):
                widget._source_hint.update(self._field_source(entry, key))
            if key == "source" and self.selection[0] == "mounts":
                self._refresh_mount_tree_labels()
            if hasattr(widget, "_rule_table"):
                table, index = widget._rule_table
                table.update_cell(str(index), key, str(entry[key]))
        elif hasattr(widget, "_list_field"):
            entry, key, index = widget._list_field
            entry[key][index] = event.value
        elif hasattr(widget, "_bundle_version"):
            entry, key, item = widget._bundle_version
            entry[key] = [item + (":" + event.value if event.value else "") if str(x).split(":", 1)[0] == item else x for x in entry[key]]
        elif hasattr(widget, "_env_value"):
            entry, key = widget._env_value
            entry["env"][key] = event.value
            self._refresh_env_table(widget._env_table)
        elif hasattr(widget, "_env_name"):
            entry, old = widget._env_name
            if event.value in entry["env"] and event.value != old:
                self._message = t("duplicate_variable")
                widget.value = old
            elif event.value and event.value != old:
                entry["env"][event.value] = entry["env"].pop(old)
                widget._env_name = (entry, event.value)
                value_field = widget._env_value_widget
                value_field._env_value = (entry, event.value)
                value_field.password = self._secret_env_name(event.value) and not value_field._env_revealed
                self._refresh_env_table(value_field._env_table)
        self._changed()

    def on_switch_changed(self, event: Switch.Changed) -> None:
        if self._building or (not self.screen_stack or self.screen_stack[-1] is not self._editor_screen):
            return
        widget = event.switch
        if hasattr(widget, "_config_field"):
            entry, key, _, _ = widget._config_field
            if key not in entry and event.value == (key in ("check_new_version", "first_backup")):
                return
            if entry.get(key) == event.value and key in entry:
                return
            entry[key] = event.value
            if hasattr(widget, "_source_hint"):
                widget._source_hint.update(self._field_source(entry, key))
        elif hasattr(widget, "_list_choice"):
            entry, key, item = widget._list_choice
            current = entry.get(key)
            as_csv = isinstance(current, str)
            values = current.split(",") if as_csv else list(current or [])
            values = [str(x).strip() for x in values if str(x).strip()]
            if event.value and not any(str(x).split(":", 1)[0] == item for x in values):
                values.append(item)
            if not event.value:
                values = [x for x in values if str(x).split(":", 1)[0] != item]
            entry[key] = ", ".join(values) if as_csv and values else ([] if as_csv else values)
            if key == "install":
                self.call_after_refresh(self._render_form)
        self._changed()

    async def on_select_changed(self, event: Select.Changed) -> None:
        if self._building or (not self.screen_stack or self.screen_stack[-1] is not self._editor_screen) or event.value is Select.BLANK:
            return
        widget = event.select
        value = str(event.value)
        if hasattr(widget, "_config_field"):
            entry, key, _, _ = widget._config_field
            if (value == "__unset__" and key not in entry) or entry.get(key) == value:
                return
            if value == "__unset__":
                entry.pop(key, None)
            else:
                entry[key] = value
            if hasattr(widget, "_rule_table"):
                table, index = widget._rule_table
                table.update_cell(str(index), key, value)
                await self._render_rule_details(table._rules_details, table, table._rules_entry, index)
            elif key == "type":
                await self._render_form()
        elif hasattr(widget, "_version_mode"):
            entry = widget._version_mode
            current = entry.get("version")
            if (value == "latest" and current is None) or (value == "stable" and current == "stable") or (value == "exact" and current not in (None, "stable")):
                return
            if value == "latest":
                entry.pop("version", None)
            elif value == "stable":
                entry["version"] = "stable"
            else:
                entry["version"] = "0.0.0"
            await self._render_form()
        elif hasattr(widget, "_command_mode"):
            entry = widget._command_mode
            if (value == "argv") == isinstance(entry.get("command"), list):
                return
            if value == "argv":
                entry["command"] = []
            else:
                entry["command"] = ""
            await self._render_form()
        elif hasattr(widget, "_proxychains_mode"):
            entry = widget._proxychains_mode
            if (value == "inherit" and "proxychains" not in entry) or (value == "disabled" and "proxychains" in entry and entry["proxychains"] is None) or (value == "custom" and isinstance(entry.get("proxychains"), str)):
                return
            if value == "inherit":
                entry.pop("proxychains", None)
            elif value == "disabled":
                entry["proxychains"] = None
            else:
                entry["proxychains"] = ""
            await self._render_form()
        elif hasattr(widget, "_access_mode"):
            entry, key = widget._access_mode
            if (value == "inherit" and key not in entry) or (value == "restrict" and key in entry):
                return
            if value == "inherit":
                entry.pop(key, None)
            else:
                entry[key] = []
            await self._render_form()
        elif hasattr(widget, "_proxy_mode"):
            entry = widget._proxy_mode
            current = entry.get("http_proxy")
            if (value in ("off", "inherit") and "http_proxy" not in entry) or (value == "disabled" and "http_proxy" in entry and current is None) or (value == "upstream" and current is not None and (isinstance(current, str) or "upstream" in current)) or (value == "direct" and isinstance(current, dict) and "url" in current):
                return
            if value in ("off", "inherit"):
                entry.pop("http_proxy", None)
            elif value == "disabled":
                entry["http_proxy"] = None
            elif value == "direct":
                entry["http_proxy"] = {"url": ""}
            else:
                entry["http_proxy"] = {"upstream": ""}
            await self._render_form()
        self._changed()

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if self._building or (not self.screen_stack or self.screen_stack[-1] is not self._editor_screen) or not hasattr(event.text_area, "_cloud_init"):
            return
        vm_name = self.selection[1]
        self._cloud_text[vm_name] = event.text_area.text
        try:
            value = self.document.yaml.load(event.text_area.text)
            if not isinstance(value, dict):
                raise ValueError(t("cloud_mapping"))
            event.text_area._cloud_init["cloud-init"] = value
            self._form_errors.discard(("cloud-init", vm_name))
            self._message = ""
        except Exception:
            self._form_errors.add(("cloud-init", vm_name))
            self._message = t("invalid_cloud_init")
        self._changed()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if (not self.screen_stack or self.screen_stack[-1] is not self._editor_screen):
            return
        button = event.button
        if hasattr(button, "_reset_field"):
            entry, key, control = button._reset_field
            entry.pop(key, None)
            if self.selection[0] == "global" and key in ("start", "end") and not entry:
                self._global_entry.pop("http_proxy_port_pool", None)
            self._building = True
            try:
                if isinstance(control, Input):
                    control.value = ""
                elif isinstance(control, Switch):
                    control.value = key in ("check_new_version", "first_backup")
            finally:
                self._building = False
            control._source_hint.update(self._field_source(entry, key))
        elif hasattr(button, "_navigate"):
            self.selection = button._navigate
            await self._render_form()
        elif hasattr(button, "_list_add"):
            entry, key = button._list_add
            entry.setdefault(key, []).append("")
            await self._render_form()
        elif hasattr(button, "_list_remove"):
            entry, key, index = button._list_remove
            del entry[key][index]
            await self._render_form()
        elif hasattr(button, "_list_move"):
            entry, key, index, delta = button._list_move
            other = index + delta
            if 0 <= other < len(entry[key]):
                entry[key][index], entry[key][other] = entry[key][other], entry[key][index]
                await self._render_form()
        elif hasattr(button, "_env_add"):
            entry = button._env_add
            env = entry.setdefault("env", {})
            name = "NEW_VARIABLE"
            while name in env:
                name += "_"
            env[name] = ""
            await self._render_form()
        elif hasattr(button, "_env_remove"):
            entry, key = button._env_remove._env_value
            if key in entry.get("env", {}):
                del entry["env"][key]
                await self._render_form()
        elif hasattr(button, "_reveal"):
            field = button._reveal
            field._env_revealed = not field._env_revealed
            field.password = self._secret_env_name(field._env_value[1]) and not field._env_revealed
            button.label = t("hide") if field._env_revealed else t("reveal")
            self._refresh_env_table(field._env_table)
        elif hasattr(button, "_env_multiline"):
            value_field = button._env_multiline
            entry, key = value_field._env_value
            if key not in entry.get("env", {}):
                return
            if self._secret_env_name(str(key)) and not value_field._env_revealed:
                self._message = t("reveal_first")
            else:
                self.push_screen(MultilineDialog(str(key), str(entry["env"][key])),
                                 lambda value: self._set_multiline_env(entry, key, value))
        elif hasattr(button, "_repair_target"):
            section, name = button._repair_target
            self.push_screen(ChoiceDialog(t("repair_confirm"), [("repair", t("replace_with_defaults")),
                                                               ("cancel", t("cancel"))]),
                             lambda choice: self._repair_choice(choice, section, name))
        elif hasattr(button, "_rule_add"):
            entry = button._rule_add
            entry.setdefault("port-forwarding", []).append({"type": "local", "vm-addr": "127.0.0.1:8000", "host-addr": "127.0.0.1:8000"})
            self._selected_rules[self.selection[1]] = len(entry["port-forwarding"]) - 1
            await self._render_form()
        elif hasattr(button, "_rule_remove"):
            entry, index = button._rule_remove
            del entry["port-forwarding"][index]
            self._selected_rules[self.selection[1]] = min(index, len(entry["port-forwarding"]) - 1)
            await self._render_form()
        elif hasattr(button, "_rule_duplicate"):
            entry, index = button._rule_duplicate
            entry["port-forwarding"].insert(index + 1, copy.deepcopy(entry["port-forwarding"][index]))
            self._selected_rules[self.selection[1]] = index + 1
            await self._render_form()
        self._changed()

    def _set_multiline_env(self, entry: dict, key: str, value: Optional[str]) -> None:
        if value is not None:
            entry["env"][key] = value
            self.call_after_refresh(self._render_form)

    def _repair_choice(self, choice: str, section: str, name: Optional[str]) -> None:
        if choice != "repair":
            return
        if name is None:
            self.document.data[section] = CommentedSeq() if section == "mounts" else CommentedMap()
            if section == "global":
                self._global_entry = self.document.data[section]
        else:
            replacement = ({"cpu": 2, "ram": "4G", "disk": "20G"} if section == "vms" else
                           {"type": "codex"} if section == "agents" else {"source": ""})
            index = int(name) if section == "mounts" else name
            self.document.data[section][index] = CommentedMap(replacement)
        self._refresh_tree()
        self.call_after_refresh(self._render_form)

    def action_help(self) -> None:
        warnings = self.document.warnings()
        details = "\n\n" + t("warnings") + ":\n" + "\n".join(warnings) if warnings else ""
        self.push_screen(ChoiceDialog(t("help_text") + details, [("close", t("close"))]))

    def action_diff(self) -> None:
        self.push_screen(DiffScreen(self.document))

    def action_save(self) -> None:
        if self._form_errors:
            self._message = t("invalid_cloud_init")
            self._refresh_status()
            return
        try:
            self.document.validate()
        except Exception as exc:
            self._message = t("invalid") + ": " + str(exc)
            self._refresh_status()
            return
        self.push_screen(ChoiceDialog(t("save_confirm"), [("save", t("save")), ("cancel", t("cancel"))]), self._save_choice)

    def _save_choice(self, choice: str) -> None:
        if choice != "save":
            return
        try:
            self.document.save()
            self._message = t("saved")
        except ConfigConflictError:
            self.push_screen(ChoiceDialog(t("conflict"), [("reload", t("reload")), ("overwrite", t("overwrite")), ("cancel", t("cancel"))]), self._conflict_choice)
        except Exception as exc:
            self._message = str(exc)
        self._refresh_status()

    def _conflict_choice(self, choice: str) -> None:
        try:
            if choice == "reload":
                self.document.reload()
                self._cloud_text.clear()
                self._form_errors.clear()
                self._global_entry = None
                self._refresh_tree()
                self.call_after_refresh(self._render_form)
            elif choice == "overwrite":
                self.document.save(overwrite=True)
                self._message = t("saved")
        except Exception as exc:
            self._message = str(exc)
        self._refresh_status()

    def action_revert(self) -> None:
        if self.document.dirty:
            self.push_screen(ChoiceDialog(t("revert_confirm"), [("revert", t("revert")), ("cancel", t("cancel"))]), self._revert_choice)

    def _revert_choice(self, choice: str) -> None:
        if choice == "revert":
            self.document.reload()
            self._global_entry = None
            self._cloud_text.clear()
            self._form_errors.clear()
            self.selection = ("global", None)
            self._refresh_tree()
            self.call_after_refresh(self._render_form)

    def action_exit_editor(self) -> None:
        if self.document.dirty:
            self.push_screen(ChoiceDialog(t("exit_confirm"), [("save", t("save")), ("discard", t("discard")), ("cancel", t("cancel"))]), self._exit_choice)
        else:
            self.exit()

    def _exit_choice(self, choice: str) -> None:
        if choice == "discard":
            self.exit()
        elif choice == "save":
            if self._form_errors:
                self._message = t("invalid_cloud_init")
                self._refresh_status()
                return
            try:
                self.document.save()
                self.exit()
            except Exception as exc:
                self._message = str(exc)
                self._refresh_status()

    def action_add(self) -> None:
        section, _ = self.selection
        self._add_section(section)

    def _add_section(self, section: str) -> None:
        if section == "global":
            return
        raw_section = self.document.data.get(section)
        if raw_section is not None and not isinstance(raw_section, list if section == "mounts" else dict):
            self._message = t("repair_section_first")
            self._refresh_status()
            return
        if section == "mounts":
            self.document.add("mounts")
            self.selection = ("mounts", str(len(self.document.data["mounts"]) - 1))
            self._refresh_tree()
            self.call_after_refresh(self._render_form)
        else:
            self.push_screen(NameDialog(t("new_name")), lambda c: self._add_choice(c, section))

    def _add_choice(self, choice: Optional[str], section: str) -> None:
        if not choice:
            return
        entries = self.document.data.get(section) or {}
        name = choice
        if name in entries:
            self._message = t("duplicate_name")
            self._refresh_status()
            return
        self.document.add(section, name)
        self.selection = (section, name)
        self._refresh_tree()
        self.call_after_refresh(self._render_form)

    def action_duplicate(self) -> None:
        section, name = self.selection
        if name is None:
            return
        if section == "mounts":
            self.document.data["mounts"].append(copy.deepcopy(self.document.data["mounts"][int(name)]))
            self.selection = ("mounts", str(len(self.document.data["mounts"]) - 1))
            self._refresh_tree()
            self.call_after_refresh(self._render_form)
            return
        if section not in ("vms", "agents"):
            return
        new = name + "-copy"
        n = 2
        while new in self.document.data[section]:
            new = name + "-copy-" + str(n)
            n += 1
        self.document.duplicate(section, name, new)
        self.selection = (section, new)
        self._refresh_tree()
        self.call_after_refresh(self._render_form)

    def action_rename(self) -> None:
        section, name = self.selection
        if section == "vms":
            self._message = t("vm_rename_unavailable")
            self._refresh_status()
        elif section == "agents" and name:
            self.push_screen(NameDialog(t("new_name"), name), lambda c: self._rename_choice(c, name))

    def _rename_choice(self, new_name: Optional[str], old_name: str) -> None:
        if not new_name or new_name == old_name:
            return
        try:
            self.document.rename("agents", old_name, new_name)
            self.selection = ("agents", new_name)
            self._refresh_tree()
            self.call_after_refresh(self._render_form)
        except Exception as exc:
            self._message = str(exc)
            self._refresh_status()

    def action_delete(self) -> None:
        section, name = self.selection
        if name is None:
            return
        if section == "mounts":
            self.push_screen(ChoiceDialog(t("delete_confirm"), [("delete", t("delete")), ("cancel", t("cancel"))]), lambda c: self._delete_choice(c, section, name))
        else:
            refs = self.document.references(section, name)
            if refs:
                if section == "agents":
                    self.push_screen(ChoiceDialog(t("referenced") + ": " + ", ".join(refs) + "\n" + t("delete_agent_refs"),
                                                  [("remove", t("remove_refs")), ("cancel", t("cancel"))]),
                                     lambda c: self._delete_referenced_agent(c, name))
                else:
                    candidates = [vm for vm in self.document.data["vms"] if vm != name]
                    choices = [("reassign-" + str(index), t("reassign_to", vm=vm)) for index, vm in enumerate(candidates)]
                    choices.append(("cancel", t("cancel")))
                    self.push_screen(ChoiceDialog(t("referenced") + ": " + ", ".join(refs), choices),
                                     lambda c: self._delete_referenced_vm(c, name, candidates))
                return
            self.push_screen(ChoiceDialog(t("delete_confirm"), [("delete", t("delete")), ("cancel", t("cancel"))]), lambda c: self._delete_choice(c, section, name))

    def _delete_choice(self, choice: str, section: str, name: str) -> None:
        if choice != "delete":
            return
        if section == "mounts":
            del self.document.data["mounts"][int(name)]
        else:
            self.document.delete(section, name)
        self.selection = (section, None)
        self._refresh_tree()
        self.call_after_refresh(self._render_form)

    def _delete_referenced_agent(self, choice: str, name: str) -> None:
        if choice == "remove":
            self.document.delete_agent_and_restrict(name)
            self.selection = ("agents", None)
            self._refresh_tree()
            self.call_after_refresh(self._render_form)

    def _delete_referenced_vm(self, choice: str, name: str, candidates: List[str]) -> None:
        if choice and choice.startswith("reassign-"):
            replacement = candidates[int(choice.split("-")[1])]
            self.document.delete_vm_and_reassign(name, replacement)
            self.selection = ("vms", None)
            self._refresh_tree()
            self.call_after_refresh(self._render_form)
