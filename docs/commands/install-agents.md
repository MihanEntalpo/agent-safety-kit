# `install-agents`

## Contents

- [Purpose](#purpose)
- [Commands](#commands)
- [Target Selection Rules](#target-selection-rules)
- [Proxychains Override](#proxychains-override)
- [Examples](#examples)

## Purpose

Install one or more configured agent runtimes into one or more VMs.

Before running the installer playbook, `agsekit` makes sure the VM contains the host SSH key. The key bootstrap is done through Multipass. On Linux and macOS the installer itself runs through Ansible over SSH using `global.ssh_keys_folder`; on native Windows PowerShell it runs inside the target VM against `localhost` through a VM-local control node.

Agent versions come from `agents.<name>.version`. If the field is omitted, `agsekit` installs the upstream latest version without pinning. Use `stable` for agsekit's tested version or a semver string for an exact pin.

If the official ForgeCode installer is unavailable, `install-agents` downloads the binary for the VM architecture from the requested or latest GitHub release and verifies its SHA-256 checksum before installation.

The `jcode` type uses the official `https://jcode.sh/install` script and supports the same latest, `stable`, and exact-version policies. If downloading or running the script fails, the installer uses the GitHub release and verifies the archive against `SHA256SUMS`. The `custom` type has no installer or version; `install-agents` reports it as skipped because its configured command must already exist in the VM.

## Commands

```bash
agsekit install-agents <agent_name> [<vm>|--all-vms] [--upgrade [--force-check-versions]] [--config <path>] [--proxychains <value>] [--debug]
agsekit install-agents --all-agents [--all-vms] [--upgrade [--force-check-versions]] [--config <path>] [--proxychains <value>] [--debug]
```

## Target Selection Rules

- If `<vm>` is not passed, `agsekit` uses the target VM of the agent from the config.
- If the agent has no VM restrictions, all VMs from the config become targets.
- With `--all-vms`, all VMs are selected explicitly.

## Proxychains Override

By default, install-agents uses proxychains from the VM configuration, which can be overridden at launch:

- `--proxychains scheme://host:port` overrides the VM proxy only for this installation.
- `--proxychains ""` disables proxy for one run.

## Examples

```bash
agsekit install-agents qwen
agsekit install-agents qwen agent-ubuntu
agsekit install-agents --all-agents --all-vms
agsekit install-agents --all-agents --upgrade
agsekit install-agents codex --upgrade --force-check-versions
agsekit install-agents claude --debug
```

## Notes

Before running a playbook, `agsekit` asks an existing agent binary for its version. For a pinned version, a match skips installation and a mismatch triggers reinstall. Without a pin, any existing binary is kept and only a missing agent is installed.

With `--upgrade`, the configured pin is temporarily replaced by the latest version cached for that agent type in `state.yaml`. The command does not contact npm, PyPI, or GitHub itself; run `agsekit check-new-version` first if the cache has not been populated. A matching installed version is skipped, while an older or otherwise different version is reinstalled. The YAML config is not modified.

`--force-check-versions` can only be used together with `--upgrade`. It bypasses the 24-hour cache for the selected unique agent types, queries their upstream sources immediately, writes successful results to `state.yaml`, and then installs those freshly resolved versions. If any selected type cannot be refreshed, installation stops instead of falling back to its stale cached value.

The `codex` type uses OpenAI's official standalone installer and does not require Node.js. If the download from `chatgpt.com` fails, agsekit fetches the installer from the official `openai/codex` repository. It installs the complete canonical package instead of only the npm wrapper or individual binaries, which provides the Code Mode host, bundled runtime resources, and shared app-server daemon support.

For Node-based agents (`qwen`, `opencode`, `claude`, `cline`), if `node` is missing, the installer resolves the current Node.js LTS through `nvm version-remote --lts` and installs that exact version. If Node.js is already present, the installer keeps the existing version and does not auto-upgrade it just because a newer LTS appeared.

For the same Node-based agents, the installer checks for an existing Node.js both in the current `PATH` and through `nvm use --silent default`, so a Node version that is already installed through `nvm` does not trigger a redundant reinstall just because Ansible is running in a non-login shell. When multiple Node-based agents are installed into the same VM in one `install-agents` run, `agsekit` remembers after the first successful installer that `nvm` and Node.js are already ready in that VM and passes flags to later installer playbooks so they skip repeated `nvm`/Node preparation.

For `codex-glibc-prebuilt`, agsekit resolves the exact GitHub release tag that corresponds to the requested version. For `codex-glibc`, it clones the exact matching Git tag before building.

Both `codex-glibc` installers also download the version-matched official `codex-code-mode-host` release asset, when that Codex release provides one, and install it beside the main binary. These legacy types still lack OpenAI's complete managed package layout. Prefer `type: codex` for daemon support; when the upstream is SOCKS, configure it through `http_proxy` so agsekit converts it to an HTTP proxy with Privoxy.

If the requested version does not exist upstream, installation fails explicitly instead of silently falling back to `latest`.

For `codex`, `codex-glibc`, and `codex-glibc-prebuilt`, the installer also configures `logrotate` inside the VM for `~/.codex/log/codex-tui.log` with `size 100M`, `rotate 10`, `compress`, `delaycompress`, `missingok`, `notifempty`, and `copytruncate`.


## See Also

- [Agents](../agents.md)
- [run](run.md)
- [Networking](../networking.md)
