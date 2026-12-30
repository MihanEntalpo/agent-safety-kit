# Configuration

`agsekit` uses a YAML file, usually `~/.config/agsekit/config.yaml`.

Also, in any `agsekit` command you can override the path to the config file when launching:

1. with the command-line argument `--config <path>`
2. with the `CONFIG_PATH` environment variable

## Contents

- [Full Example Config File with Comments](#full-example-config-file-with-comments)
- [Detailed Description of Each Parameter](#detailed-description-of-each-parameter)

## Full Example Config File with Comments:

```yaml
# Global configuration for all of agsekit as a whole
global:
  # Override the folder for ssh keys, default ~/.config/agsekit/ssh. agsekit puts ssh keys here.
  ssh_keys_folder: null
  # Override the env variables folder for the systemd service (used in linux)
  systemd_env_folder: null
  # Override the generated internal state file, default ~/.config/agsekit/state.yaml
  state_file: null
  # Shared root for generated backups-<folder> directories; null keeps them next to the source
  backups_root_folder: null
  # How often the portforward worker reloads configuration, by default every 10 seconds
  portforward_config_check_interval_sec: 10
  # Whether agsekit should periodically check for new versions through pip
  check_new_version: true
  # How often agsekit should check for new versions, in seconds
  check_new_version_interval_sec: 600
  # Port range for dynamic allocation when launching a proxy server, default from 48000 to 49000
  http_proxy_port_pool:
    start: 48000
    end: 49000

# Description of virtual machines. At least one is required, any number can be set
vms:
  # VM name, better not change it after creation
  agents-personal:
    # Number of CPU cores
    cpu: 2
    # RAM amount
    ram: 4G
    # Disk size
    disk: 20G
    # Backup root for mounts assigned to this VM; inherits the global setting when omitted
    backups_root_folder: /home/user/backups-personal
    # Here you can set a full cloud-init configuration for multipass
    cloud-init: {}
    # Enable proxychains for all agents running in this VM and configure it to the specified address
    proxychains: socks5://127.0.0.1:18881
    # Enable port forwarding - forwarding ports into and out of the VM, based on SSH tunnels
    port-forwarding:
      # Types are: remote, local, socks
      # remote means connection from inside the VM to the host
      - type: remote
        host-addr: 127.0.0.1:28881
        vm-addr: 127.0.0.1:18881
      # local means connection from the host into the VM
      - type: local
        host-addr: 127.0.0.1:8080
        vm-addr: 127.0.0.1:80
      # socks5 - open a socks5 proxy port inside the VM leading to the host
      - type: socks5
        vm-addr: 127.0.0.1:11800
    # Install ready "software packages" when creating the VM
    install:
      - docker
      - pyenv
      - python
  # Another VM; in this example there are 2, one for personal projects, the second for work
  agents-nda:
    # Also, cpu, ram, disk amount
    cpu: 2
    ram: 4G
    disk: 20G
    cloud-init: {}
    install:
      - docker
      - pyenv
      - python
    # List of agents that can be run in the VM; the rest cannot. If not specified, everything is allowed.
    allowed_agents: qwen, cline

# Mounting folders into the VM
mounts:
  # source is the path to the folder in the main system
  - source: /home/user/work/work-project-1
    # Explicit backup folder; when omitted, VM root, global root, then the source parent are tried in order
    backup: /home/user/work/backups-work-project-1
    # Where the folder is mounted inside the VM
    target: /home/ubuntu/work-project-1
    # List of agents that can be run with this folder; the rest cannot. If not specified, all are allowed.
    allowed_agents: [qwen, cline]
    # VM where this folder should be mounted. If not specified, it will be mounted into the FIRST VM from the list
    vm: agents-nda
    # Backup creation interval, in minutes, default 5
    interval: 5
    # Maximum number of backups to keep, default 100
    max_backups: 100
    # Method for cleaning old backups: thin or tail.
    # "thin" - logarithmic thinning (fewer old backups, more fresh ones), storage for greater depth
    # 'tail' - simply delete from the end
    backup_clean_method: thin
    # Whether to make a blocking pre-run snapshot before the agent starts when snapshots already exist
    first_backup: true

# Agent configuration
agents:
  # Agent name can be anything, for example "superagent"; this is what is used when running `agsekit run <agent>`
  qwen:
    # Agent type - one of supported: qwen, codex, claude, cline, aider, forgecode, opencode, jcode, custom, codex-glibc, codex-glibc-prebuilt
    type: qwen
    # Optional: omit for upstream latest, use stable for agsekit's tested version, or set an exact semver
    version: stable
    # Environment variables for the agent
    env:
      # Here, for example, a self-hosted model is configured.
      OPENAI_API_KEY: "Your-Api-Key"
      OPENAI_BASE_URL: "http://127.0.0.1:8080"
      OPENAI_MODEL: "Qwen/Qwen3-Coder-9B"
    # In which VM it runs by default if there is no working folder, or it exists in both VMs
    vm: agents-nda
  # Here is an example of an agent of the same type as before, but with a different name
  qwen-cloud:
    type: qwen
    vm: agents-personal
  codex:
    # Official standalone Codex package with Code Mode and shared daemon support
    type: codex
    version: 0.166.0
    # A SOCKS upstream is converted to an HTTP proxy through temporary Privoxy
    http_proxy: socks5://127.0.0.1:18881
    # The agent can receive default command-line arguments
    default-args:
      - "--sandbox=danger-full-access"
  claude:
    type: claude
    # In the agent, you can override proxychains (empty string disables it)
    proxychains: ""
    # Also, the agent can set http-proxy
    http_proxy: socks5://127.0.0.1:18881
  local-script:
    # custom runs a command that is already installed in the VM; it has no version setting or installer
    type: custom
    command: [python3, -m, my_agent]
    default-args: ["--safe"]

```

For `custom`, `command` is required and accepts either a shell-like string or a YAML list of argv tokens. Shell operators are not evaluated. Runtime arguments are appended after the configured command and `default-args`.

## Detailed Description of Each Parameter:

* `global.ssh_keys_folder`
  * Specifies the path to the folder with ssh keys. Commands `agsekit up`, `agsekit prepare`, `agsekit create-vm`, `agsekit create-vms`, and `agsekit install-agents` idempotently create ssh keys and add them to the VM. The same key is used by `agsekit ssh`, `agsekit portforward`, and post-bootstrap Ansible runs.
  * See [prepare](commands/prepare.md) and [networking commands](commands/networking.md)
  * Default: ~/.config/agsekit/ssh
* `global.systemd_env_folder`
  * Specifies the path to the folder with the `.env` file for the Linux `systemd` backend used by `agsekit daemon`
  * This setting only affects Linux; macOS `launchd` does not use it
  * See [daemon](commands/daemon.md)
  * Default: ~/.config/agsekit
* `global.state_file`
  * Use a separate file. If this path points to the configuration itself (including a symlink or hard link), agsekit stops before writing. It also refuses to overwrite a file containing top-level configuration keys (`global`, `vms`, `mounts`, `agents`) or unreadable YAML. Check the path and move any conflicting file aside before retrying.
  * Specifies the path to agsekit's generated internal state file
  * The file is not meant to be edited by hand; agsekit writes it automatically and keeps a warning comment at the top
  * The state stores the running/latest agsekit versions and the latest installable versions of configured agent types with their UTC refresh timestamps
  * Default: `~/.config/agsekit/state.yaml`
* `global.backups_root_folder`
  * Optional host-side root directory for generated backup folders
  * When set, the default is `<backups_root_folder>/backups-<source_name>`
  * When `null` or omitted, the legacy `<source_parent>/backups-<source_name>` default is used
* `global.portforward_config_check_interval_sec`
  * How often the configuration should be reread so that when the port list changes, SSH tunnels are changed
  * The `agsekit portforward` command performs port forwarding and dynamically updates tunnels when the configuration changes; the agsekit daemon currently manages this command as one of its background workers
  * See [Port Forwarding](networking.md#port-forwarding) and [portforward](commands/networking.md)
* `global.check_new_version`
  * Enables or disables periodic checks for newer agsekit and configured-agent versions
  * Used by `agsekit run` and by the agsekit background daemon
  * Default: `true`
* `global.check_new_version_interval_sec`
  * How often agsekit should launch the background checker; each successfully refreshed agent type has a separate fixed 24-hour cache lifetime
  * Used by `agsekit run` and by the agsekit background daemon
  * Default: `600`
* `global.http_proxy_port_pool`
  * Port range from which a port is selected when launching a proxy server
  * The `agsekit run <agent>` command can launch a proxy server if this is set in the configuration or command-line argument, and if it has no listen port, a random one is taken from the range
  * See [HTTP_PROXY](networking.md#http_proxy)
  * Default: `{"start": 48000, "end": 49000}`

## Internal State File

In addition to the user-editable config, agsekit keeps an internal state file, by default at `~/.config/agsekit/state.yaml`.

Current fields:

- `current_version` — the version of the currently running agsekit CLI
- `last_Version` — the latest version last discovered through `agsekit check-new-version` or a background check
- `agent_versions.<type>.latest_version` — the latest installable version found for a unique agent type present in the config
- `agent_versions.<type>.updated_at` — the UTC timestamp of that successful refresh

Behavior:

- the file is created automatically;
- agsekit sanitizes it on load through a Pydantic model;
- unknown keys are removed;
- missing or invalid values are replaced with defaults;
- state read-modify-write operations use an inter-process lock file;
- changes are written through an atomic file replacement, preserving updates made by concurrent agsekit processes.
* `vms`
  * Set of virtual machines; there can be any number of virtual machines, but at least one
* `vms.<vm_name>`
  * Configuration of a specific virtual machine. Its name is a unique identifier that should not be changed if the VM has already been created, otherwise serious confusion will begin
  * Multipass cannot rename VMs, so the simplest thing if you want to rename one is to destroy the old VM and create a new one.
* `vms.<vm_name>.cpu`
  * Number of processor cores
  * Utilized as the virtual machine uses them
  * At least 2 cores are recommended, but if resources are tight it will somehow work with one
* `vms.<vm_name>.ram`
  * Amount of RAM for the VM
  * Values in Multipass format are allowed, for example `4G` or `4096M`
* `vms.<vm_name>.disk`
  * VM disk size
  * Values in Multipass format are allowed, for example `20G`
* `vms.<vm_name>.cloud-init`
  * Full `cloud-init` configuration passed to `multipass launch` [create-vm / create-vms](commands/create-vm.md)
  * Can be omitted if no additional initial VM setup is needed
* `vms.<vm_name>.old_default_mounts`
  * Boolean compatibility switch for interactive mount creation
  * `false` makes `addmount` and `config gen` suggest the absolute host `source` path unchanged as `target`
  * `true` restores the legacy `/home/ubuntu/<source_name>` suggestion for this VM
  * Default: `false`
* `vms.<vm_name>.backups_root_folder`
  * Optional root directory for backups of mounts assigned to this VM
  * Overrides `global.backups_root_folder` when set; `null` or omission inherits the global value
  * An explicit `mounts[].backup` always takes precedence
* `vms.<vm_name>.proxychains`
  * Proxy URL for launching agents through `proxychains` in this VM, see [Proxychains](networking.md#proxychains)
  * Supported schemes are `http`, `https`, `socks4`, `socks5`
  * An agent can override this value through `agents.<agent_name>.proxychains`; an empty string disables `proxychains`
* `vms.<vm_name>.http_proxy`
  * HTTP proxy for `agsekit run` at VM level, see [HTTP_PROXY](networking.md#http_proxy)
  * Can be a string `scheme://host:port`, then agsekit will start a temporary `privoxy` inside the VM
  * Can be an object `{url: http://host:port}`, then the agent will simply receive `HTTP_PROXY` and `http_proxy`
  * Can be an object `{upstream: scheme://host:port, listen: 127.0.0.1:48080}`, then `privoxy` will listen on the explicitly specified address
  * An agent can override this value through `agents.<agent_name>.http_proxy`
* `vms.<vm_name>.http_proxy.url`
  * Ready HTTP/HTTPS proxy URL for direct mode
  * In this mode `privoxy` is not started
* `vms.<vm_name>.http_proxy.upstream`
  * Upstream proxy for upstream mode through a temporary `privoxy`
  * Supported schemes are `http`, `https`, `socks4`, `socks5`
* `vms.<vm_name>.http_proxy.listen`
  * Address or port on which the temporary `privoxy` will listen inside the VM
  * If only a port is specified, for example `48080`, it turns into `127.0.0.1:48080`
  * If not specified, the port is selected from `global.http_proxy_port_pool`
* `vms.<vm_name>.port-forwarding`
  * List of port forwarding rules for the `agsekit portforward` command
  * Each rule is raised through an SSH tunnel
  * See [Port Forwarding](networking.md#port-forwarding) and [networking commands](commands/networking.md)
* `vms.<vm_name>.port-forwarding[].type`
  * Rule type: `local`, `remote`, or `socks5`
  * `local` opens a port on the host and leads it into the VM
  * `remote` opens a port in the VM and leads it to the host
  * `socks5` opens a SOCKS5 port inside the VM
* `vms.<vm_name>.port-forwarding[].host-addr`
  * Address on the host side in `host:port` format
  * Required for `local` and `remote` rules
  * Not used for `socks5`
* `vms.<vm_name>.port-forwarding[].vm-addr`
  * Address on the VM side in `host:port` format
  * Required for all `port-forwarding` rules
* `vms.<vm_name>.install`
  * List of ready install bundles that will be installed during `create-vm`, `create-vms`, or `up` [create-vm / create-vms](commands/create-vm.md) and [up](commands/up.md)
  * Available bundles:
    * `pyenv` - installs pyenv and dependencies for building Python
    * `nvm` - installs nvm and shell-init hooks
    * `python` - installs pyenv and Python; supports a version, for example `python:3.12.2`
    * `nodejs` - installs nvm and Node.js; without an explicit version it installs the current LTS once and keeps it on later runs; supports a version override, for example `nodejs:20`
    * `rust` - installs rustup and Rust toolchain
    * `golang` - installs Go toolchain through apt
    * `docker` - installs Docker Engine and Docker Compose through Docker's apt repository
    * `zram` - installs `zram-tools`, creates compressed RAM-backed swap, and enables it at boot. If the running kernel lacks the zram module, the bundle first installs the matching `linux-modules-extra` package.
* `vms.<vm_name>.allowed_agents`
  * List of agents that are allowed to run in this VM
  * See [run](commands/run.md)
  * Can be specified as a YAML list or comma-separated string
  * If not specified, the VM-level restriction is not applied
  * The mount restriction has higher priority than the VM restriction
* `mounts`
  * List of host folders that agsekit can mount into the VM
  * Each entry also sets a backup policy for this folder
  * See [mount commands](commands/mount.md)
* `mounts[].source`
  * Path to a folder on the host
  * Required parameter
  * When started from a subfolder, agsekit selects the most exact match by `source`
* `mounts[].backup`
  * Folder on the host where snapshots are placed
  * See [Backups](backups.md)
  * An explicit value takes precedence over all defaults
  * Otherwise the parent is selected from `vms.<vm_name>.backups_root_folder`, then `global.backups_root_folder`, then `source_parent`; the folder name is always `backups-<source_name>`
* `mounts[].target`
  * Path inside the VM where `source` is mounted
  * If not specified, `/home/ubuntu/<source_name>` is used
  * Interactive `addmount` and `config gen` suggest the absolute `source` path itself, unless the selected VM has `old_default_mounts: true`
  * Before mounting, agsekit creates missing path components in the VM as `ubuntu:ubuntu` with mode `0755`
* `mounts[].allowed_agents`
  * List of agents allowed to work with this folder
  * See [run](commands/run.md)
  * Can be specified as a YAML list or comma-separated string
  * If specified, overrides `vms.<vm_name>.allowed_agents`
* `mounts[].vm`
  * Name of the VM where the folder is mounted
  * If not specified, the first VM from the `vms` section is used
* `mounts[].interval`
  * Repeated backup interval in minutes
  * See [Backups](backups.md)
  * Default: `5`
* `mounts[].max_backups`
  * Maximum number of snapshots for this folder
  * See [Backups](backups.md)
  * Default: `100`
* `mounts[].backup_clean_method`
  * Old backup cleanup method: `thin` or `tail`
  * See [Backups](backups.md)
  * `thin` logarithmically thins history and preserves greater depth
  * `tail` simply deletes the oldest snapshots
  * Default: `thin`
* `mounts[].first_backup`
  * Whether `agsekit run` should make a blocking pre-run snapshot for this mount when snapshots already exist
  * See [run](commands/run.md) and [Backups](backups.md)
  * Can be overridden for one launch by `agsekit run --first-backup <agent>` or `agsekit run --no-first-backup <agent>`
  * If the backup chain does not exist yet, the initial snapshot is still created regardless of this setting
  * Default: `true`
* `agents`
  * Set of agent profiles
  * The profile name is used in the `agsekit run <agent_name>` command
  * See [Supported agents](agents.md)
* `agents.<agent_name>`
  * Configuration of a specific agent
  * The same agent type can be described by several profiles with different settings
* `agents.<agent_name>.type`
  * Agent type
  * See [Supported agents](agents.md)
  * Supported values: `aider`, `qwen`, `forgecode`, `codex`, `opencode`, `codex-glibc`, `codex-glibc-prebuilt`, `claude`, `cline`, `jcode`, `custom`
  * Required parameter
* `agents.<agent_name>.version`
  * Optional version policy for installation
  * If omitted, the agent is installed from the upstream latest channel and versions are not pinned
  * `stable` selects the tested version stored in agsekit's agent registry
  * A semver string such as `1.2.3` pins the agent to that exact version
  * Not supported for `custom`
* `agents.<agent_name>.command`
  * Required for `custom` and rejected for other types
  * Accepts a shell-like string parsed into argv without shell evaluation, or a YAML list of argv tokens
  * The command must already be available inside the VM; `install-agents` does not install it
* `agents.<agent_name>.env`
  * Environment variables that will be passed to the agent process
  * Values are converted to strings; `null` turns into an empty string
* `agents.<agent_name>.default-args`
  * Command-line arguments that agsekit adds when starting the agent
  * See [run](commands/run.md)
  * If the user manually passed an option with the same name, the value from `default-args` is skipped
  * All default-args can be disabled with the flag `agsekit run --skip-default-args <agent>`
* `agents.<agent_name>.vm`
  * One default VM for this agent
  * See [run](commands/run.md)
  * Used when the agent is started outside a mount folder and the VM is not selected through the `--vm` argument
  * Default is the first VM in the list (if this agent is allowed in it)
* `agents.<agent_name>.vms`
  * List of VMs to which the agent is bound; used not for launch restrictions, but for install-agents / status commands
  * See [install-agents](commands/install-agents.md) and [status](commands/status.md)
  * Can be specified as a YAML list or comma-separated string
  * By default, all VMs are considered to be here
* `agents.<agent_name>.proxychains`
  * Proxychains setting for a specific agent
  * See [Proxychains](networking.md#proxychains)
  * Overrides `vms.<vm_name>.proxychains`
  * Empty string disables `proxychains` for the agent
* `agents.<agent_name>.http_proxy`
  * HTTP proxy for a specific agent
  * See [HTTP_PROXY](networking.md#http_proxy)
  * Format is the same as `vms.<vm_name>.http_proxy`
  * Overrides `vms.<vm_name>.http_proxy`; empty string disables `http_proxy` for the agent
* `agents.<agent_name>.http_proxy.url`
  * Ready HTTP/HTTPS proxy URL for direct mode
  * The agent receives `HTTP_PROXY` and `http_proxy` variables
* `agents.<agent_name>.http_proxy.upstream`
  * Upstream proxy for upstream mode through a temporary `privoxy`
  * Supported schemes are `http`, `https`, `socks4`, `socks5`
* `agents.<agent_name>.http_proxy.listen`
  * Address or port of the temporary `privoxy` inside the VM
  * If not specified, the port is selected from `global.http_proxy_port_pool`

Backup destinations must not overlap any configured source or one another. Identical source/destination pairs are allowed when their interval, maximum snapshot count and cleanup method match. Conflicts are configuration errors, including collisions between default destinations generated from equal source basenames.
