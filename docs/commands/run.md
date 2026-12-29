# `run`

## Contents

- [Purpose](#purpose)
- [Command](#command)
- [Important Argument Parsing Rule](#important-argument-parsing-rule)
- [Workdir Rules](#workdir-rules)
- [Mount Checks](#mount-checks)
- [Runtime Helpers](#runtime-helpers)
- [Restrictions](#restrictions)
- [Examples](#examples)

## Purpose

Launch an agent inside the target VM, keeping the project on the host in mounted form and making parallel backups.

## Command

In the simplest form:

```shell
agsekit run <agent_name>
```

With all arguments:

```bash
agsekit run [--vm <vm_name>] [--mount-target <path>] [--config <path>] [--workdir <path>] [--proxychains <value>] [--http-proxy <value>] [--disable-backups] [--first-backup|--no-first-backup] [--auto-mount] [--skip-default-args] [--non-interactive] [--debug] <agent_name> [<agent_args...>]
```

## Important Argument Parsing Rule

All `agsekit run` options must appear before `<agent_name>`. Everything after `<agent_name>` is passed to the agent itself unchanged.

As a result, if you previously used an agent without agsekit, switching to agsekit will not be difficult.

Where you had `claude auth login`, it will now be `agsekit run claude auth login`.

## Workdir Rules

- by default, workdir is the current directory on the host;
- `--workdir` can point to another configured mount path;
- if the selected directory exists and matches a mount from the config, `run` starts in the corresponding path inside the VM;
- if this is a nested subdirectory, the same relative subpath is preserved inside the VM.
- if the directory belongs to several equally specific mounts, `run` first removes candidates that do not permit the requested agent. The effective allowlist is `mounts[].allowed_agents`, otherwise `vms.<vm>.allowed_agents`, otherwise unrestricted. A single remaining candidate is selected automatically; otherwise interactive mode shows a navigable `VM: target` list. In non-interactive mode, the error prints the exact `--vm <name> --mount-target <path>` combinations that can select a remaining mount. `--vm` alone is enough when it makes the choice unique; use `--mount-target` as well when one VM has the source mounted at several targets.
- if the selected directory does not exist in an interactive terminal, `run` asks whether to start the agent in a temporary directory inside the VM (`/tmp/run-*`); in this mode no host mount is used and backups are not started.
- if the selected directory exists but is not inside configured mounts, interactive mode offers the same fallback to a temporary directory inside the VM (`/tmp/run-*`).
- in non-interactive mode, a missing workdir or launch outside configured mount folders is considered an error.

## Mount Checks

- if a suitable mount is found but is not yet mounted in Multipass, `run` can mount it before launch;
- `--auto-mount` does this automatically;
- when the selected mount is already active (the folder is mounted), `run` warns if the folder on the host is non-empty,
but the corresponding path inside the VM is empty. This usually indicates a Multipass failure and requires calling `agsekit doctor`

## Runtime Helpers

After mount checks, `run` starts the agent through one bundled VM-side wrapper script. This wrapper checks that the agent binary exists, prepares `nvm` when needed, applies runtime env, optionally enables `proxychains` or `http_proxy`, and then starts the agent.

For a `custom` profile, the wrapper uses the first token of the required `command` setting as the executable and appends the remaining configured command tokens, `default-args`, and runtime arguments in that order. The configured command is argv, not shell source, so shell operators are not evaluated.

`run` can also:

- automatically mount the source directory through `--auto-mount`;
- use the mount setting `mounts[].first_backup` to decide whether a blocking pre-run backup should be made when snapshots already exist;
- force that blocking pre-run backup through `--first-backup`;
- skip that blocking pre-run backup through `--no-first-backup`;
- NOT start repeated backups if `--disable-backups` is passed;
- still make the initial/pre-run backup when rules require it even if `--disable-backups` is passed; `--disable-backups` only prevents background repeated backups;
- apply agent default arguments if `--skip-default-args` is not passed;
- wrap runtime through `proxychains` or `http_proxy`;
- override `proxychains` through `--proxychains <scheme://host:port>` or disable it through `--proxychains ""`;
- override `http_proxy` in upstream mode through `--http-proxy <scheme://host:port>` or disable it through `--http-proxy ""`.
- start a daemon background thread that periodically runs `agsekit check-new-version` when `global.check_new_version` is enabled; this also refreshes due daily latest-version entries for configured agent types;
- print a startup notice when the internal state file already knows about a newer agsekit version.

## Restrictions

Agent launch rights are checked in this order:

1. First `mounts[].allowed_agents`
2. Then `vms.<vm>.allowed_agents`
3. And if no problems were found in either place, the agent starts

## Examples

```bash
cd /path/to/project
agsekit run qwen
agsekit run claude auth login
agsekit run --vm agent-ubuntu codex --sandbox danger-full-access
agsekit run --vm agent-ubuntu --mount-target /workspace/project codex
agsekit run --workdir /path/to/project/subdir qwen
agsekit run --auto-mount --proxychains socks5://127.0.0.1:1080 qwen
agsekit run --http-proxy socks5://127.0.0.1:8181 qwen
agsekit run local-script --task check
```

## See Also

- [Agents](../agents.md)
- [Networking](../networking.md)
- [Backups](../backups.md)

Before launching the agent, Multipass must confirm the exact source and target of the selected mount. An occupied target with a different source is an error. If background backups exit during the session, a warning identifies `backup.log` and the command returns a failure code after the agent exits. Debug command output shows environment variable names with masked values. An explicit empty proxychains override stays in effect when HTTP proxy is enabled.
