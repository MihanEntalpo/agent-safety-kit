# `config example` / `config gen` / `config edit` / `config tui`

These commands help you create an `agsekit` YAML config.

## `agsekit config example [destination]`

Copies the bundled example config to a target path.

- Default destination: `~/.config/agsekit/config.yaml`
- If the default file already exists, the command leaves it unchanged
- Useful when you want to edit YAML manually from a known starting point

## `agsekit config gen [--config <path>] [--overwrite]`

Runs an interactive config wizard and writes the result as YAML.

Important behavior:

- The first VM is always mandatory
- Additional VMs are optional
- Agents are optional
- Mounts are optional
- Global overrides are optional and are asked before mounts so their defaults can affect mount creation

Wizard flow:

1. Configure the first VM: name, CPU, RAM, disk, install bundles, optional proxy settings, the optional legacy mount-default switch, optional `backups_root_folder`, and optional port-forwarding.
2. Optionally add more VMs.
3. Configure agents:
   - choose an agent type from a TUI list
   - choose a name
   - choose an agent version; leave it empty for upstream latest, enter `stable` for the tested agsekit version, or enter an exact version; `custom` asks for its required command instead
   - optionally add `env`
   - optionally add `default-args`
   - when more than one VM exists, assign the agent to one or more VMs
   - optionally override `proxychains` and `http_proxy`
4. Optionally override global settings.
5. Optionally configure mounts:
   - `source`
   - target VM
   - `target` (defaults to the same absolute path as `source`, or `/home/ubuntu/<source_name>` when the selected VM enables `old_default_mounts`)
   - `backup` (default parent: VM backup root, global backup root, then the source parent)
   - optional allowed-agent restrictions
   - optional default `.backupignore`
6. Choose the destination path and save the YAML.

Global overrides currently include:

- `ssh_keys_folder`
- `systemd_env_folder`
- `state_file`
- `backups_root_folder`
- `portforward_config_check_interval_sec`
- `check_new_version`
- `check_new_version_interval_sec`
- `http_proxy_port_pool`

Notes:

- Install bundles are chosen with checkboxes and may be left empty.
- Port-forwarding rules can be added one by one; after each rule the wizard asks whether you want to add another one for the same VM.
- VM names must be unique within one wizard run. The wizard starts from `agent-ubuntu` and then proposes `agent-ubuntu-2`, `agent-ubuntu-3`, and so on when needed.
- Agent names must also be unique. If the default binary-based name is already used, the wizard proposes `name-2`, `name-3`, and so on.
- Empty agent versions are omitted from YAML; use `stable` or an exact version to record a pin.
- Agent `default-args` are stored as a YAML list split by spaces.
- Entering literal `""` for an agent proxy override writes an explicit empty string to YAML; pressing Enter leaves the value inherited.
- When an agent is assigned to specific VMs, the wizard also fills `vms.<name>.allowed_agents` so those VM restrictions stay consistent with the agent assignments.
- Without `--overwrite`, the command does not replace an existing file.

The former top-level commands `agsekit config-example` and `agsekit config-gen` remain available as deprecated aliases. Use `agsekit config example` and `agsekit config gen` in new scripts and documentation.

## `agsekit config edit [--config <path>] [--non-interactive]`

Opens the host-side configuration file resolved by `--config`, `CONFIG_PATH`, or the default `~/.config/agsekit/config.yaml`. If its parent directory does not yet exist, the command creates it so the editor can create the file.

`EDITOR` is used when it is set and names an executable available on `PATH`; values with editor arguments, such as `EDITOR="code --wait"`, are supported. Without `EDITOR`, interactive mode offers the installed editors from `vim`, `vi`, `nano`, and `pico`. If none is available—or when prompts are disabled with `--non-interactive`—the command explains that `EDITOR` must be set. The editor always runs on the host, never in a VM.

## `agsekit config tui [--config <path>]`

Opens a full-screen YAML configuration editor in an interactive terminal. The path is resolved from `--config`, then `CONFIG_PATH`, then `~/.config/agsekit/config.yaml`. If the file is missing, the editor starts a new in-memory draft; it creates the file only when you save. Invalid but parseable configurations can be repaired. YAML syntax errors must first be fixed with `config edit`. `--non-interactive` and terminals without input are rejected.

The navigation tree contains global settings, VMs, agents, and mounts. Mount entries show the source folder name; when names repeat, they show enough parent folders to distinguish the paths. Select an entry to edit it. The last item under VMs creates a VM configuration entry, and the last item under Agents adds an agent profile. F4 also adds an entry, F5 duplicates it, F6 renames an agent profile, and F8 deletes an entry. VM names cannot be renamed because existing Multipass VMs cannot be renamed. Referenced VMs require reassignment before deletion; deleting a referenced agent removes its allowlist references while keeping an empty allowlist restrictive. These actions change configuration only.

F3 reviews a unified diff with secret-like values masked; use Reveal explicitly to inspect those values. F2 or Ctrl+S validates and saves. F7 reverts the draft; F10 asks whether to save, discard, or continue when there are unsaved changes. The footer shows localized keyboard shortcuts. Optional fields can be reset to their built-in defaults or inherited behavior. The agent form places type and version on one line; Exact version adds an editable version field. Agent bindings left unset apply to all current and future configured VMs; explicitly selected VMs apply only to the listed names. An absent agent proxy setting inherits its VM setting, while an explicit disabled setting overrides it. In the forwarding table, select a row to edit that rule in the fields below it.

Saving uses the same YAML file as the other commands. It preserves comments and untouched fields, creates a timestamped backup, uses an atomic file replacement, and refuses to overwrite external edits unless you explicitly choose Overwrite. Saving forwarding rules may trigger an already-running portforward worker to reconcile tunnels. The editor never launches VMs, agents, mounts, backups, or network requests.

## See Also

- [Getting started](../getting-started.md)
- [Configuration](../configuration.md)
