# Networking Commands

## Contents

- [`portforward`](#portforward)
- [`ssh`](#ssh)
- [`shell`](#shell)

## Commands

## `portforward`

```bash
agsekit portforward [--config <path>] [--debug]
```

Maintains configured SSH tunnels and periodically rereads the config to adapt to forwarding rule changes.

## `ssh`

```shell
agsekit ssh <vm_name> [--config <path>] [--debug] [<ssh_args...>]
```

Connects to the VM over SSH using a host-side key managed by `agsekit`.

Allows passing arbitrary ssh keys, like in the regular ssh command.

Typical uses:

- manual debugging;
- ad-hoc command execution;
- additional forwards through `-L`, `-R`, and `-N`.

## `shell`

```
agsekit shell [<vm_name>] [--config <path>] [--debug]
```

Opens an interactive `multipass shell` session in the selected VM; essentially works the same way through ssh, but uses Multipass keys and does not allow passing standard ssh arguments.

## See Also

- [Networking and proxies](../networking.md)
- [daemon](daemon.md)

For a remote command, place SSH options before `--`, then the command and its arguments, for example `agsekit ssh agent -t -- ls -la`. The VM address is inserted between the options and the remote command.

If the forwarding service cannot read or decode the YAML config, it keeps the current tunnels and warns once for the same error until a valid config is loaded.
