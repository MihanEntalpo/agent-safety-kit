# `config example` / `config gen` / `config edit`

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

## See Also

- [Getting started](../getting-started.md)
- [Configuration](../configuration.md)

The configuration wizard validates backup destinations before saving the YAML.
