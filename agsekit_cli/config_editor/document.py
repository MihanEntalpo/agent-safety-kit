"""Round-trip YAML drafts and guarded persistence for configuration editors."""
from __future__ import annotations

import copy
import difflib
import hashlib
import hmac
import io
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from ..config import ConfigError, load_agents_config, load_global_config, load_mounts_config, load_vms_config
from .persistence import ConfigConflictError, write_config


class ConfigDocument:
    """Keep raw YAML separate from the runtime models derived from it."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path).expanduser()
        self.yaml = YAML()
        self.yaml.preserve_quotes = True
        self.yaml.indent(mapping=2, sequence=4, offset=2)
        self._redaction_key = os.urandom(32)
        self.reload()

    def reload(self) -> None:
        self._original = self.path.read_bytes() if self.path.exists() else None
        data = self.yaml.load(self._original.decode("utf-8")) if self._original is not None else None
        if data is not None and not isinstance(data, dict):
            raise ValueError("Configuration root must be a mapping")
        self.data = data if data is not None else CommentedMap()
        self._baseline = self.render()

    def render(self) -> str:
        output = io.StringIO()
        self.yaml.dump(self.data, output)
        return output.getvalue()

    @property
    def dirty(self) -> bool:
        return self.render() != self._baseline

    def diff(self, *, reveal: bool = False) -> str:
        old = self._original.decode("utf-8") if self._original is not None else ""
        if not self.dirty:
            return ""
        if not reveal:
            old = self._redact(old)
            new = self._redact(self.render())
        else:
            new = self.render()
        return "".join(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True), fromfile="original", tofile="draft"))

    def _redact(self, payload: str) -> str:
        """Mask secret-like YAML keys while preserving a visible change marker."""
        data = self.yaml.load(payload)
        secret_key = re.compile(r"(?:secret|token|password|passwd|credential|api[_-]?key|private[_-]?key|auth)", re.I)

        def visit(value: Any) -> None:
            if isinstance(value, dict):
                for key in list(value):
                    if secret_key.search(str(key)):
                        digest = hmac.new(self._redaction_key, repr(value[key]).encode("utf-8"), hashlib.sha256).hexdigest()[:8]
                        value[key] = "<hidden:" + digest + ">"
                    else:
                        visit(value[key])
            elif isinstance(value, list):
                for item in value:
                    visit(item)

        visit(data)
        output = io.StringIO()
        self.yaml.dump(data, output)
        lines = []
        for line in output.getvalue().splitlines(keepends=True):
            if line.lstrip().startswith("#"):
                lines.append("# <comment hidden>\n")
            elif " #" in line:
                lines.append(line.split(" #", 1)[0] + " # <comment hidden>\n")
            else:
                lines.append(line)
        return "".join(lines)

    def validate(self) -> Dict[str, Any]:
        for name, entry in (self.data.get("vms") or {}).items():
            if isinstance(entry, dict) and entry.get("cloud-init") is not None and not isinstance(entry["cloud-init"], dict):
                raise ConfigError(f"vms.{name}.cloud-init must be a mapping")
        return {
            "global": load_global_config(self.data),
            "vms": load_vms_config(self.data),
            "agents": load_agents_config(self.data),
            "mounts": load_mounts_config(self.data),
        }

    def duplicate(self, section: str, name: str, new_name: str) -> None:
        if section not in ("vms", "agents"):
            raise ValueError("Expected vms or agents")
        entries = self.data[section]
        if not new_name.strip() or new_name in entries:
            raise ValueError("Name must be non-empty and unique")
        entries[new_name] = copy.deepcopy(entries[name])

    def add(self, section: str, name: Optional[str] = None) -> Any:
        if section == "vms":
            if not name or name in (self.data.get("vms") or {}):
                raise ValueError("VM name must be unique")
            entry = CommentedMap({"cpu": 2, "ram": "4G", "disk": "20G"})
            self.data.setdefault("vms", CommentedMap())[name] = entry
        elif section == "agents":
            if not name or name in (self.data.get("agents") or {}):
                raise ValueError("Agent name must be unique")
            entry = CommentedMap({"type": "codex"})
            self.data.setdefault("agents", CommentedMap())[name] = entry
        elif section == "mounts":
            from ruamel.yaml.comments import CommentedSeq

            entry = CommentedMap({"source": ""})
            self.data.setdefault("mounts", CommentedSeq()).append(entry)
        else:
            raise ValueError("Unknown section")
        return entry

    def set_field(self, section: str, name: Optional[str], key: str, value: Any) -> None:
        if section == "global":
            entry = self.data.setdefault("global", CommentedMap())
        elif section == "mounts":
            entry = self.data["mounts"][int(name)]
        else:
            entry = self.data[section][name]
        if value is None:
            entry.pop(key, None)
        else:
            entry[key] = value

    def save(self, *, overwrite: bool = False) -> Optional[Path]:
        if not self.dirty:
            return None
        self.validate()
        content = self.render().encode("utf-8")
        backup = write_config(self.path, content, self._original, overwrite=overwrite)
        self._original = content
        self._baseline = self.render()
        return backup

    def rename(self, section: str, old: str, new: str) -> None:
        """Rename an agent profile and update its access references."""
        if section != "agents":
            raise ValueError("Only agent profiles can be renamed")
        entries = self.data[section]
        if old not in entries:
            raise KeyError(old)
        if not new.strip() or new in entries:
            raise ValueError("Name must be non-empty and unique")
        index = list(entries).index(old)
        value = entries[old]
        entries.insert(index, new, value)
        del entries[old]
        for vm in (self.data.get("vms") or {}).values():
            if isinstance(vm, dict):
                self._rename_in_list_or_csv(vm, "allowed_agents", old, new)
        for mount in self.data.get("mounts") or []:
            if isinstance(mount, dict):
                self._rename_in_list_or_csv(mount, "allowed_agents", old, new)

    @staticmethod
    def _rename_in_list_or_csv(entry: dict, key: str, old: str, new: str) -> None:
        value = entry.get(key)
        if isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, str) and item.strip() == old:
                    value[index] = new
        elif isinstance(value, str):
            parts = value.split(",")
            for index, part in enumerate(parts):
                if part.strip() == old:
                    left = len(part) - len(part.lstrip())
                    right = len(part) - len(part.rstrip())
                    parts[index] = part[:left] + new + (part[len(part) - right:] if right else "")
            entry[key] = ",".join(parts)

    def references(self, section: str, name: str) -> list:
        """List explicit and implicit references before an entity is removed."""
        refs = []
        if section == "vms":
            vms = self.data.get("vms") or {}
            first = next(iter(vms), None)
            for index, mount in enumerate(self.data.get("mounts") or []):
                if isinstance(mount, dict) and (mount.get("vm") == name or (not mount.get("vm") and first == name)):
                    refs.append(f"mounts[{index}].vm")
            for agent_name, agent in (self.data.get("agents") or {}).items():
                if not isinstance(agent, dict):
                    continue
                vm = agent.get("vm")
                vms_value = agent.get("vms")
                names = vms_value if isinstance(vms_value, list) else (vms_value.split(",") if isinstance(vms_value, str) else [])
                if vm == name or name in [str(item).strip() for item in names] or (not vm and not any(str(item).strip() for item in names)):
                    refs.append(f"agents.{agent_name}.vm")
        elif section == "agents":
            for vm_name, vm in (self.data.get("vms") or {}).items():
                if isinstance(vm, dict) and self._contains(vm.get("allowed_agents"), name):
                    refs.append(f"vms.{vm_name}.allowed_agents")
            for index, mount in enumerate(self.data.get("mounts") or []):
                if isinstance(mount, dict) and self._contains(mount.get("allowed_agents"), name):
                    refs.append(f"mounts[{index}].allowed_agents")
        else:
            raise ValueError("Expected vms or agents")
        return refs

    @staticmethod
    def _contains(value: Any, name: str) -> bool:
        items = value if isinstance(value, list) else (value.split(",") if isinstance(value, str) else [])
        return any(isinstance(item, str) and item.strip() == name for item in items)

    def delete(self, section: str, name: str) -> None:
        """Delete unreferenced entities only; callers must resolve dependencies."""
        if self.references(section, name):
            raise ValueError("Entity is referenced")
        del self.data[section][name]

    def delete_agent_and_restrict(self, name: str) -> None:
        """Drop an agent profile while keeping every affected allowlist restrictive."""
        for entry in list((self.data.get("vms") or {}).values()) + list(self.data.get("mounts") or []):
            if not isinstance(entry, dict):
                continue
            value = entry.get("allowed_agents")
            if isinstance(value, list):
                entry["allowed_agents"] = [item for item in value if str(item).strip() != name]
            elif isinstance(value, str):
                entry["allowed_agents"] = ",".join(item for item in value.split(",") if item.strip() != name)
                if not entry["allowed_agents"]:
                    entry["allowed_agents"] = []
        del self.data["agents"][name]

    def delete_vm_and_reassign(self, name: str, replacement: str) -> None:
        """Reassign explicit and first-VM implicit mounts before dropping a VM."""
        entries = self.data["vms"]
        if replacement == name or replacement not in entries:
            raise ValueError("Choose another configured VM")
        first = next(iter(entries))
        for mount in self.data.get("mounts") or []:
            if isinstance(mount, dict) and (mount.get("vm") == name or (not mount.get("vm") and first == name)):
                mount["vm"] = replacement
        for agent in (self.data.get("agents") or {}).values():
            if not isinstance(agent, dict):
                continue
            if agent.get("vm") == name:
                agent["vm"] = replacement
            value = agent.get("vms")
            if isinstance(value, list):
                agent["vms"] = [replacement if item == name else item for item in value]
            elif isinstance(value, str):
                self._rename_in_list_or_csv(agent, "vms", name, replacement)
        del entries[name]

    def effective_agent_network(self, name: str) -> list:
        """Report the runtime network settings for each bound VM."""
        from ..agents import configured_agent_vms, resolve_http_proxy
        from ..vm import resolve_proxychains

        runtime = self.validate()
        agent = runtime["agents"][name]
        result = []
        for vm_name in configured_agent_vms(agent, runtime["vms"]):
            vm = runtime["vms"][vm_name]
            override = (agent.proxychains or "") if agent.proxychains_defined else None
            socks = resolve_proxychains(vm, override)
            http = resolve_http_proxy(agent, vm)
            result.append((vm_name, socks, http))
        return result

    def warnings(self) -> list:
        """Environment-independent advisory findings; validation remains authoritative."""
        warnings = []
        try:
            runtime = self.validate()
        except Exception:
            return warnings
        for agent_name in runtime["agents"]:
            for vm_name, socks, http in self.effective_agent_network(agent_name):
                if socks and http:
                    warnings.append(f"agents.{agent_name}: both proxychains and http_proxy are effective in {vm_name}")
        seen = set()
        for vm_name, vm in runtime["vms"].items():
            for rule in vm.port_forwarding:
                key = (vm_name, rule.type, rule.vm_addr)
                if key in seen:
                    warnings.append(f"vms.{vm_name}: duplicate forwarding rule {rule.vm_addr}")
                seen.add(key)
                listener = rule.host_addr if rule.type == "local" else rule.vm_addr
                if listener and not (listener.startswith("127.") or listener.startswith("[::1]") or listener.startswith("localhost:")):
                    warnings.append(f"vms.{vm_name}: non-loopback {rule.type} listener {listener}")
        mounts = runtime["mounts"]
        for index, mount in enumerate(mounts):
            for earlier in mounts[:index]:
                if mount.vm_name != earlier.vm_name:
                    continue
                if mount.source == earlier.source:
                    warnings.append(f"mounts[{index}]: source also mounted in {mount.vm_name}")
                if mount.target == earlier.target:
                    warnings.append(f"mounts[{index}]: target also used in {mount.vm_name}")
        return warnings
