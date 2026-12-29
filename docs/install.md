# Installation

## Contents

- [Python and pyenv on Linux/macOS](#python-and-pyenv-on-linuxmacos)
- [Linux](#linux)
- [macOS](#macos)
- [Windows](#windows)

## Python and pyenv on Linux/macOS

`install.sh` asks the Python found through PATH for its base executable (`sys._base_executable`, falling back to `sys.executable`), then checks that it runs outside a venv and meets the Python 3.9+ requirement. For older Python versions that report a copied venv executable, it also looks in `sys.base_prefix/bin`. This resolves activated project venvs and pyenv shims to the actual interpreter. If that candidate is unusable, the installer tries the next Python candidate, including standard system/Homebrew locations. Interpreter probing and venv creation ignore `PYTHONHOME` and `PYTHONPATH`.

agsekit has its own venv at `~/.local/share/agsekit/venv`. Removing the original project venv or switching the selected pyenv version does not change its interpreter. Removing the **base Python installation** (including `pyenv uninstall` for that version) can still break it; recreate agsekit's venv using an available Python.

The installer appends `export PATH="$HOME/.local/bin:$PATH"` after existing startup commands in the appropriate shell files, even if this directory is already in the current PATH. This gives the installed command priority over stale pyenv shims. If that export exists earlier in the file, it may be appended once more after pyenv initialization; repeated installation without other file changes adds no further lines.

For the current terminal, run the commands printed by the installer:

```shell
export PATH="$HOME/.local/bin:$PATH"
hash -r 2>/dev/null || true
```

If you later add or move `pyenv init` in your shell configuration, keep the export **after** it. To diagnose an existing installation, use `command -v agsekit`; the installer-managed command is `~/.local/bin/agsekit`.

## Linux

### Requirements:

* Deb-based and Arch-based distributions are supported
* WSL is not supported. Use a regular Linux host or native Windows PowerShell.
* The repository must have snapd; Multipass is installed through it.
* If you have an unsupported distribution, or no snapd, simply install Multipass manually in the system using any method available to you. That is enough for operation.

### Installation:

* Python 3.9+ is required. If it is missing, `install.sh` asks before installing it automatically.
* On Debian/Ubuntu, `install.sh` installs `python3`, `python3-pip`, and `python3-venv`.
* On Arch, `install.sh` installs `python` and `python-pip`.
* If Python is already present on Linux but `venv` support is missing, `install.sh` automatically installs the required `pip`/`venv` packages and retries.
* If you do not have a Deb/Arch-based distribution and/or snapd, install Multipass manually

**1. Automatically:**

The script at the link creates a venv, installs agsekit, and adds it to PATH

```shell
curl -fsSL https://agsekit.org/install.sh | sh
```

Restart the shell:

```shell
$SHELL
```

**2. Manually:**

Create a venv and install agsekit:

```shell
INSTALL_ROOT="$HOME/.local/share/agsekit" && \
BASE_PYTHON=$(python3 -I -c 'import os, sys; print(os.path.join(sys.base_prefix, "bin", "python%d.%d" % sys.version_info[:2]))') && \
"$BASE_PYTHON" -I -m venv "$INSTALL_ROOT/venv" && \
"$INSTALL_ROOT/venv/bin/python" -m pip install -U agsekit pip && \
mkdir -p "$HOME/.local/bin" && \
ln -s "$INSTALL_ROOT/venv/bin/agsekit" "$HOME/.local/bin"
```

Add the ~/.local/bin folder to PATH:
(adds only to files that exist and do not yet contain this line)

```shell
PATH_LINE='export PATH="$HOME/.local/bin:$PATH"'

for FILE in "$HOME/.bashrc" "$HOME/.profile" "$HOME/.zshrc" "$HOME/.zprofile"; do
    if [ -f "$FILE" ] && ! grep -Fxq "$PATH_LINE" "$FILE"; then
      printf '\n%s\n' "$PATH_LINE" >> "$FILE"
    fi
done
```

Keep this export after any `pyenv init` commands; if an earlier copy already exists, move it to the end of the file. Then run `hash -r` or open a new terminal.

## macOS

### Requirements:

* macOS 13+ is the primary supported workflow, Homebrew is required for automatic Python installation and for `agsekit prepare`
* If you have an older OS and use `agsekit prepare`, it installs the pinned legacy Multipass 1.14.1 cask through Homebrew
* If you install Multipass manually on an older OS, use an older Multipass; version 1.14.1 works on older macOS versions
* If you do not have Homebrew but can install Multipass some other way, that is enough for operation

### Installation:

* Python 3.9+ is required. If it is missing, `install.sh` asks before installing it automatically through Homebrew.
* If Homebrew is missing, `install.sh` prints the official Homebrew page (`https://brew.sh/`) and exits.
* Install Homebrew; if you cannot, install Multipass in any convenient way
* If you have an old system (<13), `agsekit prepare` will use Multipass 1.14.1 when installing through Homebrew

**1. Automatically:**

The script at the link creates a venv, installs agsekit, and adds it to PATH

```shell
curl -fsSL https://agsekit.org/install.sh | sh
```

Restart the shell:

```shell
$SHELL
```

**2. Manually:**

Create a venv and install agsekit:

```shell
INSTALL_ROOT="$HOME/.local/share/agsekit" && \
BASE_PYTHON=$(python3 -I -c 'import os, sys; print(os.path.join(sys.base_prefix, "bin", "python%d.%d" % sys.version_info[:2]))') && \
"$BASE_PYTHON" -I -m venv "$INSTALL_ROOT/venv" && \
"$INSTALL_ROOT/venv/bin/python" -m pip install -U agsekit pip && \
mkdir -p "$HOME/.local/bin" && \
ln -s "$INSTALL_ROOT/venv/bin/agsekit" "$HOME/.local/bin"
```

Add the ~/.local/bin folder to PATH:
(adds only to files that exist and do not yet contain this line)

```shell
PATH_LINE='export PATH="$HOME/.local/bin:$PATH"'

for FILE in "$HOME/.bashrc" "$HOME/.profile" "$HOME/.zshrc" "$HOME/.zprofile"; do
    if [ -f "$FILE" ] && ! grep -Fxq "$PATH_LINE" "$FILE"; then
      printf '\n%s\n' "$PATH_LINE" >> "$FILE"
    fi
done
```

Keep this export after any `pyenv init` commands; if an earlier copy already exists, move it to the end of the file. Then run `hash -r` or open a new terminal.

## Windows

### Requirements

* Native Windows PowerShell is supported for installation and host-side tooling.
* Python 3.9+ is required. If it is missing, the installer asks before installing it automatically.
* When `winget` is available, `install.ps1` installs Python through `winget`.
* When `winget` is unavailable, `install.ps1` downloads the latest official Windows installer from `python.org` and runs it.
* Multipass for Windows must be installed: https://canonical.com/multipass/install
* `agsekit prepare` can install MSYS2 through `winget` and then install `rsync` and `openssh` through MSYS2 `pacman`.

### Installation

* `install.ps1` can install Python 3.9+ for you after confirmation. Manual installation still requires you to install Python yourself.
* Install Multipass for Windows.
* Open PowerShell.

**1. Automatically:**

The script at the link creates a venv, installs agsekit, creates an `agsekit.cmd` wrapper, and adds it to the user PATH.

```powershell
irm https://agsekit.org/install.ps1 | iex
```

The installer refreshes `PATH` in the current PowerShell session from Machine+User PATH. If another terminal still does not see `agsekit`, run the refresh command printed by the installer.

After installation, run:

```powershell
agsekit prepare
```

If MSYS2 or required MSYS2 packages are missing, `prepare` will ask before installing them. The default answer is yes.

To provision VMs and install agents after that, switch to a Linux or macOS host.

**2. Manually:**

Create a venv and install agsekit:

```powershell
$InstallRoot = "$env:USERPROFILE\.local\share\agsekit"
py -3 -m venv "$InstallRoot\venv"
& "$InstallRoot\venv\Scripts\python.exe" -m pip install -U pip agsekit
```

Create a command wrapper:

```powershell
$BinDir = "$env:USERPROFILE\.local\bin"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
Set-Content -Path "$BinDir\agsekit.cmd" -Value "@echo off`r`n`"$InstallRoot\venv\Scripts\agsekit.exe`" %*`r`n" -Encoding ASCII
```

Add the wrapper directory to user PATH:

```powershell
$CurrentPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not (($CurrentPath -split ";") -contains $BinDir)) {
    $NewPath = if ([string]::IsNullOrEmpty($CurrentPath)) { $BinDir } else { "$CurrentPath;$BinDir" }
    [Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
}
```

Prepare host dependencies:

```powershell
agsekit prepare
```

For `up`, `create-vm`, `create-vms`, and `install-agents`, use Linux or macOS.

On POSIX, reinstalling with a different base interpreter or a broken venv rebuilds the managed environment. The old environment is moved aside and restored if installation fails. The actual venv Python is checked before and after installing the package. On Windows, failures of venv creation and either pip command stop the installer before wrapper and PATH updates.
