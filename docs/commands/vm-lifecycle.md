# VM Lifecycle Commands

## Contents

- [`start-vm`](#start-vm)
- [`stop-vm`](#stop-vm)
- [`restart-vm`](#restart-vm)
- [`update-vm`](#update-vm)
- [`down`](#down)
- [`destroy-vm`](#destroy-vm)

## Commands

## `start-vm`

Starts the selected VM or all configured VMs.

```bash
agsekit start-vm <vm_name>|--all-vms [--config <path>] [--debug]
```

## `stop-vm`

Stops the selected VM or all configured VMs. If required by the current implementation, active mounts are unmounted first.

```bash
agsekit stop-vm <vm_name>|--all-vms [--config <path>] [--debug]
```

## `restart-vm`

Performs the stop/start sequence for selected targets.

```bash
agsekit restart-vm <vm_name>|--all-vms [--config <path>] [--debug]
```

## `update-vm`

Applies configured CPU and RAM to an existing VM. A stopped VM is updated directly. For a running VM, the command asks before stopping and restarting it; use `--force` for automation. Suspended VMs are skipped and must first be resumed with `multipass start`.

```bash
agsekit update-vm <vm_name>|--all-vms [-f|--force] [--config <path>] [--debug]
```

## `down`

Stops all configured VMs. If configured agents are still running, `agsekit` shows them and asks for confirmation unless `--force` is passed.

On supported platforms, `down` also first tries to stop daemon-managed background services.

```bash
agsekit down [--config <path>] [-f|--force] [--debug]
```

## `destroy-vm`

Permanently deletes the selected VM after confirmation. `--all` targets only the VMs named in the selected configuration. Each target is removed with `multipass delete --purge <name>`. Other instances previously marked for deletion remain recoverable. The `-y` flag skips confirmation.

```bash
agsekit destroy-vm <vm_name>|--all [--config <path>] [-y] [--debug]
```

## See Also

- [create-vm](create-vm.md)
- [status](status.md)

With `down`, absent and stopped VMs are skipped. If the list of running agent processes cannot be obtained for an active VM, confirmation or `--force` is required. If the Multipass VM list cannot be read, shutdown fails with a diagnostic.
