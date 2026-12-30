# Agent-Safety-Kit versions history

## 1.8.3 - zram installation fix

* If the zram module is missing, install the matching `linux-modules-extra` package for the running VM kernel before starting `zramswap.service`

## 1.8.2 - macOS daemon and backup fixes

* Set the launchd daemon PATH on installation and reinstallation so it can find Multipass and Homebrew tools on Intel and Apple Silicon Macs
* Raise the soft open file limit for backup rsync processes on macOS to reduce “Too many open files” failures during incremental snapshots. Show limit details with `--debug`

## 1.8.1 - Backup safety, VM lifecycle and installer fixes

* Reject unsafe backup paths and conflicting backup chains before copying. Prompt for a source when several match, or require an explicit selection in non-interactive mode
* Keep the last complete snapshot when rsync fails or files disappear during transfer. Limit retention cleanup to recognized snapshots and store inode metadata in `.inodes-<snapshot-name>` to preserve user files named `.inodes`
* Allow manual backups and cleanup between scheduled runs, prevent duplicate background workers and report worker failures
* Protect the active YAML config from state-file collisions. Save unique config backups and detect concurrent edits when adding or removing mounts
* Verify live mounts before running agents or backing up files, preserve SSH command arguments, hide agent environment values in debug output and keep active tunnels when a config reload fails
* Limit permanent VM deletion to selected instances. Skip missing VMs in `down` and require confirmation or an explicit force option when the running-agent check fails
* Read CPU and RAM settings through `multipass get` when runtime statistics are missing for a stopped VM, so `update-vm` and `up` can apply the configured resources
* Resolve the base Python interpreter when installing from an active virtual environment or through pyenv. Restore the previous installation if rebuilding the environment fails and report pip failures in PowerShell
* Add fallback downloads for Codex and ForgeCode when their installer scripts are unavailable. Verify the ForgeCode binary against the release SHA-256 digest and use the checksum-verified GitHub release for jcode when its installer download fails or times out

## 1.8.0 - VM CPU/RAM reconciliation

* Added `agsekit update-vm <vm>|--all-vms` to apply configured CPU and RAM to existing Multipass VMs, with confirmation before restarting a running VM and `--force` for automation
* Changed `agsekit up` to apply CPU/RAM differences to stopped VMs before provisioning; running VMs are reported at the end or can be stopped, updated, and restarted with `--force-update-vm`
* Added explicit handling for suspended VMs: they are skipped until resumed through Multipass

## 1.7.9 - zram bundle

* Added the `zram` VM software bundle, which installs `zram-tools`, creates compressed RAM-backed swap immediately, and enables it at boot

## 1.7.8 - config edit + interactive mount point selection

* Added primary `agsekit config example` and `agsekit config gen` commands; the former top-level `config-example` and `config-gen` commands remain deprecated aliases
* Changed `agsekit run` to offer an interactive `VM: target` mount selection when the workdir matches several equally specific mounts, and added `--mount-target` for explicit non-interactive selection alongside `--vm`; non-interactive ambiguity errors now list valid selector combinations
* Changed `agsekit run` to automatically select a unique matching mount when `mounts[].allowed_agents` or the VM allowlist excludes the requested agent from every other candidate
* Added `agsekit config edit`, which opens the resolved host configuration in `EDITOR` or interactively selects an installed `vim`, `vi`, `nano`, or `pico`

## 1.7.7 - jcode and custom agent support

* Added the `jcode` agent type with installation through the official jcode installer and a checksum-verified GitHub API asset fallback, exact/stable/latest version policies, latest-release checks, and normal runtime, proxy, status, and lifecycle integration
* Added the `custom` agent type for launching any command already available inside a VM through a required `command` setting, with string and argv-list forms, environment/default-argument support, and no installer or version policy

## 1.7.6 - Added official stand-alone codex installer

* Changed the `codex` agent installer and latest-version lookup from the npm wrapper to OpenAI's official standalone package and GitHub releases, including the package manifest, Code Mode host, bundled sandbox resources, ripgrep, optional exec server, and app-server daemon support
* Changed the HTTP proxy runner to export HTTP, HTTPS, WebSocket, and fallback proxy variables with loopback exclusions, and to manage the Codex app-server daemon within the proxy session, allowing the official package to use a SOCKS upstream through agsekit's Privoxy bridge without retaining a stale proxy endpoint

## 1.7.5 - Same path mounts, default backup folders root

* Changed interactive mount creation in `addmount` and `config-gen` to suggest the absolute host source path unchanged as the default path inside the VM, with a per-VM `old_default_mounts: true` compatibility switch for the previous `/home/ubuntu/<folder>` default
* Changed mounting to create every missing guest target-path component through `sudo` as `ubuntu:ubuntu` with mode `0755` before calling `multipass mount`, while leaving existing directories unchanged
* Added optional `global.backups_root_folder` and per-VM `vms.<name>.backups_root_folder` settings for choosing the default parent of generated `backups-<folder>` directories, with the VM setting taking precedence over the global setting

## 1.7.4 - Cached agent version discovery and upgrades

* Fixed `codex-glibc` and `codex-glibc-prebuilt` installations to provision the official version-matched `codex-code-mode-host` helper beside the main binary when the upstream release provides it, restoring Code Mode tool and filesystem operations in Codex versions that require the helper while retaining support for older releases
* Added daily latest-version discovery for the unique configured agent types, persisted with UTC refresh timestamps in the generated state file and protected by an inter-process file lock with atomic writes
* Added `install-agents --upgrade`, which upgrades selected agents to the latest versions cached in `state.yaml` without making registry requests during installation
* Added `install-agents --upgrade --force-check-versions` to bypass the daily agent-version cache, refresh selected agent types from upstream immediately, and stop instead of using stale versions when a forced refresh fails
* Fixed invalid YAML syntax in the Claude installer playbook

## 1.7.3 - Reliable Linux distribution detection

* Changed Linux host preparation to detect Debian-based and Arch-based distributions from `ID` / `ID_LIKE` in `os-release`, with an unambiguous package-manager fallback when distribution metadata is unavailable
* Fixed Ubuntu hosts with an unrelated `pacman` executable in `PATH` being incorrectly routed through the Arch Linux Multipass installation flow
* Added direct errors for conflicting Linux-family metadata and for a missing package manager after a distribution family has been selected

## 1.7.2 - Flexible agent version policies

* Changed agent version handling: versions are no longer pinned by default, so an omitted `agents.<name>.version` uses the upstream latest release without reinstalling an already installed agent
* Added `version: stable`, which selects the tested version defined in agsekit's agent registry
* Kept support for exact semver pins through `agents.<name>.version`

## 1.7.1 - TUI command generation validation

* Fixed interactive TUI command generation for `mount` and `umount`: the preview and execution now use the real positional `SOURCE_DIR` argument instead of a nonexistent `--source-dir` flag
* Added interactive-menu coverage that validates every TUI action against the real Click CLI parser, so builder/CLI signature mismatches are caught automatically by tests

## 1.7.0 - Clearer run launch messaging

* Changed `agsekit run` launch messaging so users now see the planned VM/workdir/backup destination before startup, a concise confirmation when background backups have already started, and a separate explicit `Launching ...` step before control is handed to the agent
* Fixed the non-debug `agsekit run` dots spinner so it no longer keeps showing `Starting background backups` while the agent itself is already being launched

## 1.6.12 - Agent version pinning and default update-disable env

* Added version-aware agent installation: every agent profile can now declare `agents.<name>.version`, omitted versions resolve to pinned tested defaults, `install-agents` verifies already installed binaries and reinstalls them on mismatch, and `codex-glibc` / `codex-glibc-prebuilt` now resolve exact Git tags/releases instead of following moving latest targets
* Added agent-specific default runtime env variables for update/telemetry control: `forgecode` now uses the same generic default-env mechanism as other agents, and `aider`, `opencode`, `claude`, and `cline` now start with built-in update-disable env defaults
* Fixed `aider` installation on newer Ubuntu guests where `python3` is already `3.13+`: the installer now follows the upstream `aider-install` approach and installs exact `aider-chat` versions through `uv tool install --python 3.12 ...`

## 1.6.11 - Stable Node LTS and doctor cleanup

* Changed VM Node.js bootstrap so `nodejs` without an explicit version installs the current LTS once, pins `nvm default` to that exact resolved version, and does not auto-upgrade it on later `up` / `create-vms` runs when a newer LTS appears
* Changed Node-based agent installers (`codex`, `qwen`, `opencode`, `cline`) to resolve the current Node.js LTS only when `node` is missing, and to keep the already installed Node.js version otherwise
* Added a new `agsekit doctor` repair path for VMs where Node-based agents ended up scattered across multiple `nvm` Node.js versions: doctor now keeps the newest agent-bearing Node.js version, removes the other agent-bearing versions, leaves user Node.js versions without agents untouched, and reinstalls only the configured agents that were actually detected in that VM
* Added host integration coverage for both behaviors: keeping an already installed older LTS during `create-vms` / `install-agents`, and consolidating scattered Node-based agents through `agsekit doctor`

## 1.6.10 - Internal state and version checks

* Added an internal generated state file, `~/.config/agsekit/state.yaml` by default, with configurable path via `global.state_file`; agsekit now sanitizes this file through a Pydantic model, rewrites invalid or incomplete state to defaults, and keeps `current_version` / `last_Version` in sync
* Added `agsekit check-new-version`, which checks the latest published agsekit version through `pip`, updates the internal state file, and reports whether a newer version is available
* Changed periodic version checks so they run in `agsekit run` and only in daemon-managed `portforward` processes; manual `agsekit portforward` no longer starts background version-check threads on its own

## 1.6.9 - Improved config-gen wizard

* Reworked `agsekit config-gen` into a more practical interactive wizard: the first VM is now mandatory, optional sections are asked in a clearer order, install bundles and agent restrictions use checkbox selection, and port-forwarding / proxy prompts better match the resulting YAML structure
* Reworked `agsekit addmount` to be more useful
* Added end-to-end `pexpect` coverage for `config-gen`, including VM creation, agent assignment, mounts, proxy overrides, backupignore creation, port-forwarding branches, and optional global overrides

## 1.6.8 - Windows pip-upgrade fix

* Now pip-upgrade is working fine on windows

## 1.6.7 - Windows installer reliability fixes

* Fixed `scripts/install/install.ps1` end-to-end on clean Windows hosts: Python auto-install now reliably falls back from `winget` to the latest official installer from `python.org`, waits for the installed interpreter to become discoverable, and keeps the installer log when post-install detection fails
* Fixed Windows Python detection and wrapper setup in `scripts/install/install.ps1`: the installer now ignores broken/stub Python launchers, uses a deterministic managed Python install path, writes an additional `agsekit.cmd` shim into the managed Python `Scripts` directory, and gives clearer PATH refresh guidance for already running terminal sessions

## 1.6.6 - Installer Python auto-install and prompt visibility fix

* Updated `scripts/install/install.sh`: when Python 3.9+ is missing, the installer now asks before installing it automatically on Debian/Ubuntu (`apt`), Arch (`pacman`), or macOS (`brew`); on Linux it also auto-installs missing `venv` support when Python exists but cannot create a virtual environment
* Updated `scripts/install/install.ps1`: when Python 3.9+ is missing, the installer now asks before installing it automatically through `winget`, or by downloading and running the latest official Windows installer from `python.org` if `winget` is unavailable

## 1.6.5 - Added dots spinner on run

* Added a `dots` spinner to `agsekit run` in the normal interactive non-debug mode for pre-launch checks and backup preparation
* Fixed `agsekit run` so interactive confirmation prompts stay visible: the dots spinner now pauses while prompts are shown

## 1.6.4 - Blocking pre-run backup option

* Changed `agsekit run` first-backup behavior: blocking pre-run snapshots are now enabled by default through `mounts[].first_backup` (default `true`), and the new CLI overrides `--first-backup` / `--no-first-backup` can force or skip that step for one run
* Kept initial snapshots mandatory for empty backup chains and defined the interaction with `--disable-backups`: background repeated backups can be disabled while the initial/pre-run snapshot logic still follows the effective first-backup policy
* Changed `--debug` output to include a local timestamp on every debug record, which makes slow external steps easier to spot

## 1.6.3 - Windows Ansible rework and qwen installer fix

* Reworked provisioning on native Windows: `create-vm`, `install-agents`, and `up` now prepare and use a VM-local Ansible control node inside the guest instead of relying on host-side Ansible execution
* Fixed Node version resolution for Node-based agent installers, including `qwen`: fresh installs now resolve the latest supported Node 24 release through `nvm version-remote`, which avoids fragile parsing of `nvm ls-remote`

## 1.6.2 - Faster agent run startup

* Sped up `agsekit run`: after host-side mount checks, agent binary validation and agent startup are now combined into one `multipass exec` through a VM-side run wrapper
* Kept `agsekit run` compatible with VMs that do not have the new wrapper installed yet: in that case the same remote call falls back to the previous inline shell startup path

## 1.6.1 - Faster agent installation

* Sped up `install-agents` when several agents are installed into the same VM: SSH key bootstrap is now cached per VM within one run and is not repeated for every agent installer

## 1.6.0 - Cross-platform daemon command

* Added `agsekit daemon` as the main command group for managing background services, including `portforward`
* Added Linux and macOS daemon backends: Linux continues to use user-level `systemd`, while macOS now uses user-level `launchd` with logs in `~/Library/Logs/agsekit/daemon.stdout.log` and `~/Library/Logs/agsekit/daemon.stderr.log`
* Kept `agsekit systemd` as a deprecated alias that prints a warning and delegates to the matching `agsekit daemon` command
* Updated `up` and `down` to use the cross-platform daemon backend instead of Linux-only systemd helpers
* Added host integration coverage for `agsekit daemon`, `agsekit systemd`, and `up/down` daemon lifecycle behavior

## 1.5.21 - Systemd portforward executable resolution

* Fixed Linux `systemd` portforward services after reinstalling `agsekit` from another location: `systemd install` now stores the path to the current CLI instead of accidentally reusing a stale `agsekit` from `PATH`
* Fixed `agsekit portforward` child tunnel startup in restricted environments such as user-level `systemd`: the command now reuses the current `agsekit` executable first and falls back to `python -m agsekit_cli.cli` when needed, so SSH tunnel workers no longer depend on `~/.local/bin` being present in `PATH`

## 1.5.20 - Speed up install-agents

* Made proxychains be installed on VM setup
* Made nvm/node install only once if multiple agents needs them

## 1.5.19 - Codex log rotation setup

* Added automatic `logrotate` setup for `codex`, `codex-glibc`, and `codex-glibc-prebuilt` installers inside the VM: `~/.codex/log/codex-tui.log` now gets a policy with `size 100M`, `rotate 10`, `compress`, `delaycompress`, `missingok`, `notifempty`, and `copytruncate`

## 1.5.18 - Installer and agent installation fixes

* Fixed Node-based agent installers (`codex`, `qwen`, `opencode`, `cline`): Node detection now also checks the default `nvm` environment, and fresh installs resolve the latest available `v24.x.y` release through `nvm ls-remote` instead of relying on `nvm install 24`
* Fixed `codex-glibc-prebuilt` installation: release metadata resolution now runs controller-side without inheriting remote SSH connection vars, so the installer no longer tries to execute the host Python interpreter path inside the VM

## 1.5.17 - Windows installer and prepare fixes

* Fixed the Windows PowerShell installer PATH refresh command so it rebuilds the current session PATH from Machine+User PATH and does not hide existing tools such as `winget`
* Changed native Windows `agsekit prepare` MSYS2 installation confirmation to default to yes
* Fixed native Windows VM launch resource checks by falling back to `psutil.virtual_memory()` when POSIX `os.sysconf` memory detection is unavailable

## 1.5.16 - Legacy macOS Multipass support

* Added support for preparing older macOS hosts: when `agsekit prepare` needs to install Multipass on macOS <13, it now uses a pinned legacy Multipass 1.14.1 Homebrew cask instead of the current cask

## 1.5.15 - Native Windows preparation workflow

* Added native Windows host preparation through MSYS2: `agsekit prepare` can install MSYS2 through `winget`, then install `rsync` and `openssh` through MSYS2 `pacman`
* Added Windows host tool resolution for `multipass`, `rsync`, `ssh`, and `ssh-keygen`: commands are used from `PATH` first and then from standard Windows installation paths
* Changed WSL host preparation to fail explicitly because WSL is not a supported host workflow
* Added a Windows PowerShell installer script that creates a per-user venv, installs `agsekit`, creates an `agsekit.cmd` wrapper, and updates the user PATH

## 1.5.14 - Moved from multipass exec to ssh on heavy ansible playbooks

* Multipass in windows has troubles running heavy playbooks over exec, so moved to ssh (all except initial preparation steps which itself syncs ssh keys to VM)

## 1.5.13 - Http_proxy in agsekit run argument

* Added `agsekit run --http-proxy <scheme://host:port>` to override configured `http_proxy` for one run; `--http-proxy ""` disables configured `http_proxy` temporarily

## 1.5.12 - Fixed rsync non-UTF-8 progress output

* Fixed backup progress handling for rsync output that contains non-UTF-8 bytes, so such output no longer aborts `agsekit run` or `backup-once`
* Fixed `agsekit run` temporary-folder fallback so it also works when the current directory exists but is not configured as a mount

## 1.5.11 - Temporary run fallback and platform-aware rsync progress

* Added an interactive `agsekit run` fallback for missing project folders: the CLI can now create `/tmp/run-*` inside the target VM and start the agent there without backups
* Fixed rsync progress flags on macOS and Windows hosts by omitting Linux-only `--info=progress2` outside Linux
* Changed the interactive `addmount` immediate-mount prompt to say `Сразу примонтировать папку?` / `Mount the folder right away?` and default to yes

## 1.5.10 - Fixed MacOS problems + rebuilt agsekit run command 

* Changed `agsekit run` syntax to `agsekit run [run-options...] <agent> [agent_args...]`: all CLI options now have to appear before the agent name, and everything after the agent name is forwarded to the agent unchanged
* Removed the positional source path from `agsekit run`: it now defaults to the current directory and uses `--workdir` for explicit directory selection
* Tightened `agsekit run` mount resolution: the effective workdir must exist and match a configured mount, and the old fallback launch outside the mount context in `/home/ubuntu` is no longer used
* Made backup lock owner detection cross-platform: `agsekit` now uses `psutil.Process(pid).cmdline()` instead of Linux-only `/proc/<pid>/cmdline` when deciding whether to show the waiting backup PID
* Limited `systemd` integration to Linux hosts: `agsekit up` now skips the systemd installation stage on macOS and Windows, while `agsekit systemd *` commands on unsupported platforms print a warning instead of failing on missing `systemctl`
* Fixed macOS host preparation with Homebrew under Rich progress: `prepare`/`up` now suspend the progress renderer while `brew install multipass` runs, so interactive `sudo` prompts are visible and accept password input normally
* Fixed installed-package VM preparation on all platforms: `run_with_http_proxy.sh` is now included in the Python package data, so the Ansible playbook can copy `/usr/bin/agsekit-run_with_http_proxy.sh` from an installed `agsekit` instead of failing with `AnsibleFileNotFound`

## 1.5.9 - Fixed cli output on agsekit up

* Fixed `agsekit up` without a config file: in interactive terminals it now reports a direct error telling the user to create a config with `config-gen`/`config-example` or pass `--config`, instead of opening the interactive config-selection flow
* Extended the same direct missing-config behavior to other commands that do not require any additional mandatory parameters beyond the config, so they now fail immediately instead of opening the config-selection TUI

## 1.5.8 - Removed Ansible Galaxy dependency

* Removed the external `ansible-galaxy` dependency on `theko2fi.multipass`: `agsekit` now ships its own built-in `agsekit_multipass` Ansible connection plugin based on `multipass exec` and `multipass transfer`
* Fixed the built-in `agsekit_multipass` Ansible connection plugin for snap-based Multipass hosts: local uploads/downloads are now staged through a non-hidden directory inside `HOME`, so Ansible file transfer does not fail on hidden paths such as `~/.ansible/tmp` and does not rely on `/tmp` visibility inside the snap

## 1.5.7 - MacOs with Homebrew support

* Added macOS host support for `agsekit prepare`: when Multipass is missing on macOS, the CLI now installs it via `brew install multipass`

## 1.5.6 - HTTP proxy support for agent runs, improved error logs, fixed claude installation

* Added `http_proxy` support at VM and agent levels, with override rules independent from `proxychains`
* Added direct HTTP proxy mode via `http_proxy.url`, which injects `HTTP_PROXY`/`http_proxy` into the agent runtime without starting additional processes
* Added upstream HTTP proxy mode via `http_proxy.upstream` with optional `listen`; `agsekit run` now starts a temporary `privoxy` inside the VM for the duration of the agent session
* Added `global.http_proxy_port_pool` to control automatic port selection for temporary HTTP proxy listeners
* Updated VM preparation to install `privoxy` and the bundled HTTP proxy runner script required by `agsekit run`
* Updated `config-gen` and the example config to support HTTP proxy settings
* Added runtime validation that rejects agent launch when effective `http_proxy` and effective `proxychains` are both enabled at the same time
* Improved `install-agents`/VM-preparation error reporting in Rich progress mode: on Ansible failure the CLI now stops the progress bars cleanly, inserts a blank separator line, and prints the last hidden Ansible lines to preserve useful diagnostics
* Expanded buffered Ansible failure details to include the failed command, the `FAILED ...` summary line, return code, duration, and non-empty stderr/stdout fragments when available
* Fixed `claude` installation fallback: when the official bootstrap script does not finish installation, `agsekit` now resolves the current Claude release base dynamically from the official `https://claude.ai/install.sh` redirect and then downloads the latest release using `latest` + `manifest.json` with SHA-256 verification instead of relying on the installer cache in `~/.claude/downloads`
* Added an explicit success message after standalone `agsekit install-agents`: a single target now reports that the agent is ready to use in the VM, while multi-target runs print a compact success summary

## 1.5.5 - forgecode rename

* Renamed the supported agent type from `codeforge` to `forgecode` in configuration, examples, runtime mapping, installer selection, and CLI documentation
* Changed the expected config value for Forge-based agents: configs should now use `type: forgecode`
* Kept Forge runtime behavior unchanged under the new name: `forgecode` still launches the `forge` binary and always forces `FORGE_TRACKER=false`
* Added `aider` agent type

## 1.5.4 - codeforge agent support

* Added `codeforge` as a first-class agent type in configuration, runtime mapping, and `install-agents`
* Added a dedicated CodeForge installer playbook that installs the official Forge CLI and verifies the `forge` binary
* Changed `agsekit run` for `codeforge` agents to force `FORGE_TRACKER=false` on every launch, disabling Forge telemetry inside the VM
* Refactored agent-specific behavior into `agsekit_cli/agents_modules` with a shared `BaseAgent` and per-agent classes for runtime binary resolution, env building, shell command generation, and installer playbook selection
* Added unit and host integration coverage for `codeforge`, including a runtime check that `FORGE_TRACKER=false` is present during execution

## 1.5.3 - global config and adaptive portforward

* Added a top-level `global` config section with shared settings for the whole CLI: SSH keys folder override, systemd env folder override, and portforward config reload interval
* Updated `config-gen` to prompt for all `global` settings first and include them in generated configs
* Updated `prepare`, `create-vm`, `create-vms`, and `ssh` to use the configurable SSH key directory from `global.ssh_keys_folder`
* Updated `systemd install`/`up` to write `systemd.env` into `global.systemd_env_folder` while keeping compatibility via the default `~/.config/agsekit/systemd.env` path
* Extended `agsekit portforward` to reload the config periodically and reconcile SSH tunnels when VMs or forwarded ports are added, changed, or removed
* Improved `portforward` empty-rules behavior: it now stays running and watches the config for future forwarding rules
* Added dedicated `systemd install`, `systemd uninstall`, and `systemd status` actions to the interactive menu and moved `up` before `prepare`
* Added the `agsekit systemd status` command with extended user-systemd state and recent log output
* Fixed the bundled systemd unit so environment variables from `systemd.env` are expanded correctly in `ExecStart`

## 1.5.2 - fixed systemd portforward

* Made system portforward actually work
* Added systemd status command

## 1.5.1 - added down command, polishing agsekit up command

* Added a final success message after `agsekit up` completes successfully
* Added the `down` command to stop all configured VMs, with a safety confirmation when configured agents are still running
* Updated `up` to register and start the user systemd `agsekit-portforward` service automatically, and `down` to stop that service before shutting VMs down
* Updated `systemd install`/`up` to relink and restart an existing user `agsekit-portforward` service when it still points to another agsekit installation

## 1.5.0 - added agsekit up command

* Added the `up` command to run `prepare`, `create-vms`, and `install-agents` as one non-interactive workflow with shared overall and nested progress
* Added a dedicated `up` error message for a missing default config file, with guidance to create one via `config-gen` or `config-example`, while keeping the standard missing-file error for explicit config paths
* Fixed `codex-glibc-prebuilt` installation to resolve release metadata on the control host with a local Ansible connection instead of SSH to `localhost`
* Fixed `codex-glibc-prebuilt` installation to run the delegated local release resolver with `ansible_playbook_python` instead of a broken auto-discovered pyenv shim

## 1.4.2 - codex-glibc-prebuilt fixes, http proxy  

* Changed prebuilt release publishing to attach `*-info.txt` build metadata files instead of placeholder README assets
* Added Linux `arm64` prebuilt publishing for `codex-glibc-prebuilt` and automatic architecture-based asset selection during installation
* Fixed the `codex-glibc-prebuilt` GitHub Actions workflow to rebuild and upload missing assets when a release tag already exists but is incomplete
* Fixed the `codex-glibc-prebuilt` publish job to talk to GitHub Releases without requiring a checked-out `.git` repository
* Added the `restart-vm` command as a `stop-vm` + `start-vm` flow with the same arguments and target selection rules


## 1.4.1 - Run source-dir validation

* `run` now reports a clear error when the provided source directory does not exist
* Added `codex-glibc-prebuilt` agent type that installs a glibc-compatible Codex binary from project GitHub Releases instead of building it in the VM
* Added GitHub Actions automation to build and publish versioned `codex-glibc` prebuilt artifacts from upstream Codex release tags
* Changed `codex-glibc-prebuilt` to install and run as a separate `codex-glibc-prebuilt` binary, so it can coexist with a source-built `codex-glibc`
* Updated `codex`, `codex-glibc`, and `codex-glibc-prebuilt` installers to install system `bubblewrap`
* Updated base VM preparation to install `7zip`, `gzip`, `zip`, and `zstd`
* Updated single-VM `create-vm` progress output to use the same Rich/Ansible progress engine as `install-agents` and `create-vms`
* Changed `create-vm`, `create-vms`, and `install-agents` debug mode to disable Rich progress bars and keep only detailed log output

## 1.4.0 - Backup locking, systemd fix, integration tests 

* Added filesystem-based backup locking for backup-once and backup-repeated to prevent concurrent snapshots per backup folder
* Fixed systemd uninstall to remove the user unit link without relying on unsupported systemctl verbs
* Removed WorkingDirectory from the systemd unit to avoid bad unit settings on env expansion
* Increased integration test coverage

## 1.3.9 - Rich progress for long operations

* Updated create-vms progress output to use Rich multi-progress bars for long operations
* Added Rich progress bars to install-agents, including Ansible task progress
* Added detailed progress steps for VM creation and preparation

## 1.3.8 - Debug info on unsuccessful remote port forwarding

* Added info in case of -R port forwarding unsuccessful in case of remote port < 1024

## 1.3.7 - VM SSH key sync fixes

* Fixed `create-vm`/`create-vms` SSH key preparation to repair stale or mismatched `~/.config/agsekit/ssh/id_rsa.pub` before syncing it into the VM `authorized_keys`
* Fixed `create-vm`/`create-vms` local `known_hosts` sync to run with the current `agsekit` Python interpreter instead of a broken auto-discovered `pyenv` shim

## 1.3.6 - Run warning confirmation

* Added an explicit confirmation prompt in `agsekit run` after the empty-mounted-directory warning, so the agent does not start immediately when the VM-side mount looks empty
* Added an interactive mount prompt in `agsekit run` for configured-but-currently-unmounted folders, with automatic mounting on confirmation and a non-interactive failure mode when prompting is not possible
* Improved `agsekit doctor` after `snap restart multipass`: it now waits for the Multipass socket to come back and keeps rechecking affected mounts for a short time instead of relying on a single immediate post-restart snapshot
* Updated `stop-vm` to unmount all currently registered mounts of the target VM before shutting it down

## 1.3.5 - Doctor diagnostics

* Added the `agsekit doctor` command for diagnostics and safe auto-repair of known installation and configuration issues

## 1.3.4 - Ansible progress mode

* Added a compact default progress output for `ansible-playbook` runs (task counter + progress bar) with automatic fallback to standard Ansible output in `--debug` mode
* Unified Ansible playbook execution through a shared runner used by VM preparation and agent installation flows
* Added `--debug` support to `prepare`
* Switched Ansible playbook execution to `sys.executable -m ansible.cli.playbook`, so playbooks always run with the same Python interpreter as `agsekit`

## 1.3.3 - Opencode agent support

* Added support for `opencode` as a first-class agent type in configuration, installation, and runtime mapping

## 1.3.2 - Status output improvements

* Improved `status` resource formatting: RAM/Disk now show factual values in two representations (`GiB` and converted `G`) for easier comparison
* Improved `status` mismatch highlighting for RAM/Disk by applying tolerance to avoid false-positive differences from effective Multipass sizes

## 1.3.1 - Multi-VM agent bindings

* Added `agents.<name>.vms` support (YAML list or comma-separated string) and merged it with `agents.<name>.vm` for agent-to-VM bindings
* Changed empty `agents.<name>.vm` + `agents.<name>.vms` behavior: agents are now treated as configured for all VMs
* Updated `status` to show agents per VM using the new binding rules
* Updated `install-agents` default target selection: without explicit VM flags it now installs into all VMs bound to each agent

## 1.3.0 - Cline agent support

* Added support for `cline` as a first-class agent type in configuration, installation, and runtime mapping

## 1.2.6 - VM SSH automation and bundle idempotency fixes

* Reworked VM SSH preparation to use Ansible playbooks for `authorized_keys` and local `known_hosts` updates, removing interactive host-auth prompts during `create-vm`/`create-vms`
* Fixed Docker bundle user-group step to work without Ansible facts by using a fact-free VM user reference
* Fixed `pyenv`/`python` bundle idempotency checks to rely on the `~/.pyenv/bin/pyenv` marker instead of shell `PATH` lookup, preventing false reinstall failures on repeated runs

## 1.2.5 - Faster proxychains startup in run

* Moved proxychains helper scripts to VM preparation (`vm_packages.yml`): `prepare_vm` now installs `/usr/bin/proxychains_common.sh` and `/usr/bin/agsekit-run_with_proxychains.sh`
* Removed per-run proxychains helper upload to `/tmp` from `run`, reducing agent startup latency for proxychains-enabled launches

## 1.2.4 - Addmount VM selection

* Improved `addmount`: VM can now be chosen explicitly via `--vm`, selected interactively when multiple VMs are configured, and auto-selected when exactly one VM is configured

## 1.2.3 - VM-level allowed_agents

* Added `vms.<name>.allowed_agents` support (list or comma-separated string) with validation against configured agent names
* Updated `run` restrictions to use `mounts[].allowed_agents` first, then fall back to `vms.<vm>.allowed_agents`; when neither is set, all configured agents are allowed
* Extended `config-gen` to prompt for VM `allowed_agents` as a comma-separated string

## 1.2.2 - Addmount allowed_agents option

* Added `addmount` support for setting `allowed_agents` during mount creation in both non-interactive (`--allowed-agents a,b,c`) and interactive flows

## 1.2.1 - Arch Linux host support

* Added `prepare` support for Arch Linux hosts via `pacman` and AUR helpers (`yay`/`aura`) for Multipass installation
* Added coverage for Arch Linux `prepare` flow in integration tests (Docker-based)

## 1.2.0 - Claude agent support

* Added support for `claude` as a first-class agent type in configuration and runtime mapping

## 1.1.6 - Allowed agents improvements

* Improved `mounts[].allowed_agents`: now `run` also applies mount restrictions when the source path is inferred from the current working directory
* Improved `mounts[].allowed_agents` config format: it now accepts both YAML lists and comma-separated strings (for example, `allowed_agents: qwen, codex`)

## 1.1.5 - Mount-level agent restrictions

* Added `mounts[].allowed_agents` to restrict which configured agents can run from a mount source path (including its subdirectories)

## 1.1.4 - Agent-level proxychains override

* Added support for overriding proxychains at the agent level (`agents.<name>.proxychains`), including explicit empty-string override to disable VM-level proxychains for a specific agent

## 1.1.3 - Proxychains script copy from hidden paths

* Fixed proxychains helper/runner delivery into VMs when `agsekit` is installed under hidden host paths (for example, `~/.pyenv/...`): scripts are now uploaded via `stdin` + `multipass exec` instead of direct local-file transfer

## 1.1.2 - Debug coverage and stop-vm reliability

* Added the `--debug` argument across Multipass-related CLI commands to print executed commands, exit codes, and command output
* Updated host integration tests for VM lifecycle and related command behavior
* Made `stop-vm` more reliable: it now powers off the guest from inside the VM, waits up to 30 seconds, and falls back to `multipass stop --force` if needed

## 1.1.1 - Pip-upgrade output improvements

* Improved `agsekit pip-upgrade` result messages: now it reports old/new versions when upgraded and explicitly says when the current version is already the latest

## 1.1.0 - Status command

* Added the `agsekit status` command for consolidated VM, mounts, backups, and agents status reporting

## 1.0.5 - Ansible compatibility pin

* Pinned `ansible-core` dependency to `<2.19` for Python 3.10+ to keep Multipass collection compatibility during agent installation

## 1.0.4 - Mount/umount signature simplification

* Simplified `agsekit mount` and `agsekit umount` signatures to accept a positional source path with automatic mount source resolution

## 1.0.3 - Codex-glibc post-build cleanup

* Added mandatory codex-glibc binary verification after installation and cleanup of rust/cargo toolchains downloaded for codex-glibc build

## 1.0.2 - Version command

* Added the `agsekit version` command to show installed and project versions

## 1.0.1 - Backup cleanup defaults

* Made `backup-clean` available in interactive mode
* Switched the default backup cleanup method to `thin`

## 1.0.0 - VM software bundles

* Added software bundles that can be configured per VM for automatic installation during create-vm/create-vms
* Added backup cleanup functionality with the tail (removes oldest) and thin (logarithmic thinning) methods for old snapshots

## 0.9.13 - Create VM flow and agent lookup

* Allowed create-vm/create-vms to continue setup steps even when VM resources differ, reporting mismatches at the end
* Improved run error message when an agent is missing by listing available agents

## 0.9.12 - Self-update via pip

* Added the `pip-upgrade` command to update agsekit inside the active Python environment

## 0.9.11 - Mount config management

* Added the `removemount` command to delete mount entries from the YAML config after unmounting

## 0.9.10 - Add addmount command

* Added the `addmount` command to append mount entries to the YAML config with confirmation and optional immediate mounting

## 0.9.9 - Prepare/create-vm behavior alignment

* Aligned prepare with host-only setup and moved VM preparation into create-vm/create-vms

## 0.9.8 - Backup unicode workaround

* Added a workaround for corrupted unicode in file names when writing backup inode snapshots

## 0.9.7 - Proxychains installer fix

* Fixed agent installation failing when proxychains helper was missing inside the VM

## 0.9.6 - Interactive menu sections

* Updated the interactive command picker format to show sectioned command groups

## 0.9.5 - Interactive config example

* Added interactive-mode support for the `config-example` command

## 0.9.4 - Proxychains and agent run errors

* Improved proxychains handling for agent runs
* Improved error logging when agent startup fails

## 0.9.3 - Codex and proxychains updates

* Codex agent is now confirmed working
* Codex-glibc dynamic build now works
* Proxychains integration refined for agent runs and installs

## 0.9.2 - CLI localization

* Added ru/en localization for CLI messages

## 0.9.1 - Destroy VM command

* Added `destroy-vm` for deleting one or all Multipass VMs with confirmation or `-y`

## 0.9.0 - First functional version

* CLI for preparing Multipass hosts, creating VMs, and managing mounts
* Backup tooling for one-off and scheduled syncs with rsync progress and inode manifests
* Agent management for installing, configuring, and running supported AI agents
* Interactive configuration generator and workflow helpers (SSH, port forwarding, systemd)
