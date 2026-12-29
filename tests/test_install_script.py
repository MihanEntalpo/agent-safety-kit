import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INSTALL_SCRIPT = PROJECT_ROOT / "scripts" / "install" / "install.sh"
WINDOWS_INSTALL_SCRIPT = PROJECT_ROOT / "scripts" / "install" / "install.ps1"


def test_posix_install_script_exists() -> None:
    assert INSTALL_SCRIPT.is_file()


def test_windows_install_script_exists() -> None:
    assert WINDOWS_INSTALL_SCRIPT.is_file()


# Exercise installer functions without installing packages or modifying the host.
POSIX_FUNCTIONS = INSTALL_SCRIPT.read_text(encoding="utf-8").rsplit('\nmain "$@"', 1)[0]
PATH_LINE = 'export PATH="$HOME/.local/bin:$PATH"'


def _run_functions(body, env):
    return subprocess.run(
        ["/bin/sh"],
        input=POSIX_FUNCTIONS + "\n" + body,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )


def _installer_env(home, path):
    return dict(os.environ, HOME=str(home), PATH=path, SHELL="/bin/bash")


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer")
@pytest.mark.parametrize("copies", [False, True])
def test_python_resolves_project_venv_to_base(tmp_path, copies):
    project = tmp_path / "project with spaces" / "venv"
    app = tmp_path / "app"
    command = [sys.executable, "-m", "venv", "--without-pip"]
    if copies:
        command.append("--copies")
    subprocess.run(command + [str(project)], check=True)
    env = _installer_env(tmp_path, str(project / "bin") + os.pathsep + os.defpath)
    env["VIRTUAL_ENV"] = str(project)
    # Isolated probing must also tolerate a project's Python environment vars.
    env["PYTHONHOME"] = str(tmp_path / "missing-home")
    env["PYTHONPATH"] = str(project)
    result = _run_functions(
        'find_python\nprintf "%s\\n" "$PYTHON_BIN"\n'
        '"$PYTHON_BIN" -I -m venv --without-pip ' + shlex.quote(str(app)),
        env,
    )
    assert result.stdout.strip() == os.path.realpath(sys._base_executable)
    project.rename(project.with_name("removed-venv"))
    subprocess.run([str(app / "bin/python"), "-I", "-c", "import sys"], check=True)


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer")
def test_python_resolves_pyenv_shim_before_version_switch(tmp_path):
    shims = tmp_path / "shims"
    shims.mkdir()
    shim = shims / "python3"
    shim.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' "$@"\n')
    shim.chmod(0o755)
    env = _installer_env(tmp_path, str(shims) + os.pathsep + os.defpath)
    result = _run_functions('find_python\nprintf "%s\\n" "$PYTHON_BIN"\n', env)
    base = result.stdout.strip()
    assert base == os.path.realpath(sys._base_executable)
    shim.write_text('#!/bin/sh\necho "Python version switched" >&2\nexit 127\n')
    subprocess.run([base, "-I", "-c", "import sys"], env=env, check=True)


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer")
def test_missing_base_falls_back_to_next_python(tmp_path):
    candidates = tmp_path / "bin"
    candidates.mkdir()
    invalid = candidates / "python3"
    invalid.write_text('#!/bin/sh\nprintf "%s\\n" /missing/base/python\n')
    invalid.chmod(0o755)
    (candidates / "python").symlink_to(sys._base_executable)
    result = _run_functions(
        'find_python\nprintf "%s\\n" "$PYTHON_BIN"\n',
        _installer_env(tmp_path, str(candidates) + os.pathsep + os.defpath),
    )
    assert result.stdout.strip() == os.path.realpath(sys._base_executable)


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer")
@pytest.mark.parametrize(
    "shell,platform,files",
    [
        ("bash", "linux", [".bashrc", ".profile"]),
        ("zsh", "linux", [".zshrc"]),
        ("zsh", "macos", [".zprofile", ".zshrc"]),
        ("unknown", "linux", [".profile"]),
    ],
)
def test_path_overrides_pyenv_shim_and_repeat_install_is_stable(tmp_path, shell, platform, files):
    shims = tmp_path / "shims"
    local_bin = tmp_path / ".local" / "bin"
    shims.mkdir()
    local_bin.mkdir(parents=True)
    for folder, text in [(shims, "exit 127"), (local_bin, "echo installed-agsekit")]:
        command = folder / "agsekit"
        command.write_text("#!/bin/sh\n" + text + "\n")
        command.chmod(0o755)
    # Reproduce an old export followed by pyenv init putting shims first.
    for name in files:
        (tmp_path / name).write_text(PATH_LINE + '\nexport PATH="$HOME/shims:$PATH"\n')
    env = _installer_env(tmp_path, os.pathsep.join([str(shims), str(local_bin), os.defpath]))
    env["SHELL"] = "/bin/" + shell
    setup = (
        'BIN_DIR="$HOME/.local/bin"\nSYMLINK_PATH="$BIN_DIR/agsekit"\n'
        'PATH_LINE=' + shlex.quote(PATH_LINE) + '\nPLATFORM=' + platform + '\n'
    )
    result = _run_functions(setup + 'configure_path\necho "$PATH_HINT_NEEDED $PATH_FILES_CHANGED"', env)
    assert result.stdout.strip() == "1 1"
    contents = [(tmp_path / name).read_text() for name in files]
    for name, content in zip(files, contents):
        assert content.rstrip().endswith(PATH_LINE)
        command = subprocess.run(
            ["/bin/sh", "-c", '. "$HOME/' + name + '"; agsekit'],
            env=env, text=True, capture_output=True, check=True,
        )
        assert command.stdout.strip() == "installed-agsekit"
    _run_functions(setup + 'configure_path\ntest "$PATH_FILES_CHANGED" = 0', env)
    assert contents == [(tmp_path / name).read_text() for name in files]


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer")
def test_path_persisted_even_when_current_command_already_works(tmp_path):
    local_bin = tmp_path / ".local" / "bin"
    local_bin.mkdir(parents=True)
    executable = local_bin / "agsekit"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o755)
    result = _run_functions(
        'BIN_DIR="$HOME/.local/bin"\nSYMLINK_PATH="$BIN_DIR/agsekit"\n'
        'PATH_LINE=' + shlex.quote(PATH_LINE) + '\nPLATFORM=linux\n'
        'configure_path\necho "$PATH_FILES_CHANGED"',
        _installer_env(tmp_path, str(local_bin) + os.pathsep + os.defpath),
    )
    assert result.stdout.strip() == "1"
    assert (tmp_path / ".bashrc").read_text().strip() == PATH_LINE


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer")
def test_unsupported_python_reports_error_without_offering_install(tmp_path):
    result = subprocess.run(
        ["/bin/sh"],
        input=POSIX_FUNCTIONS + '\nfind_python() { PYTHON_BIN=/old/python; PYTHON_VERSION=3.8.0; return 2; }\nensure_python\n',
        env=_installer_env(tmp_path, os.defpath), text=True, capture_output=True,
    )
    assert result.returncode != 0
    assert "found Python 3.8.0 at /old/python" in result.stderr
    assert "interactive terminal" not in result.stderr


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer")
@pytest.mark.parametrize("fail_install", [False, True])
def test_reinstall_rebuilds_broken_venv_and_rolls_back(tmp_path, fail_install):
    root = tmp_path / "app"
    old = root / "venv"
    (old / "bin").mkdir(parents=True)
    (old / "bin/python").symlink_to(tmp_path / "missing-python")
    (old / "old-launcher").write_text("previous installation")
    body = (
        'INSTALL_ROOT=' + shlex.quote(str(root)) + '\n'
        'VENV_PATH="$INSTALL_ROOT/venv"\n'
        'PYTHON_BIN=' + shlex.quote(os.path.realpath(sys._base_executable)) + '\n'
        'PLATFORM=linux\n'
        'create_or_update_venv\n'
        'test "$(python_identity "$VENV_PYTHON")" = "$EXPECTED_PYTHON_ID"\n'
        + ('exit 23\n' if fail_install else 'exit 0\n')
    )
    result = subprocess.run(["/bin/sh"], input=POSIX_FUNCTIONS + "\n" + body,
                            env=_installer_env(tmp_path, os.environ["PATH"]),
                            text=True, capture_output=True)
    if fail_install:
        assert result.returncode == 23, result.stderr
        assert (old / "old-launcher").read_text() == "previous installation"
        assert (old / "bin/python").is_symlink()
        assert not (old / "bin/python").exists()
    else:
        assert result.returncode == 0, result.stderr
        assert not (old / "old-launcher").exists()
        subprocess.run([str(old / "bin/python"), "-I", "-c", "import pip"], check=True)
    assert not list(root.glob("venv-rollback.*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell required")
@pytest.mark.parametrize("failed_step", ["venv", "pip", "package"])
def test_windows_installer_stops_before_path_updates(tmp_path, failed_step):
    import shutil

    powershell = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
    if not powershell:
        pytest.skip("PowerShell unavailable")
    profile = tmp_path / "profile"
    scripts = profile / ".local/share/agsekit/venv/Scripts"
    scripts.mkdir(parents=True)
    (scripts / "agsekit.exe").write_text("old launcher")
    fake = tmp_path / "fake-python.cmd"
    fake.write_text(
        "@echo off\n"
        + ("if \"%2\"==\"venv\" exit /b 23\n" if failed_step == "venv" else "")
        + ("if \"%5\"==\"pip\" exit /b 23\n" if failed_step == "pip" else "")
        + ("if \"%5\"==\"agsekit\" exit /b 23\n" if failed_step == "package" else "")
        + "exit /b 0\n",
        encoding="ascii",
    )
    script = WINDOWS_INSTALL_SCRIPT.read_text()
    quote = lambda path: "'" + str(path).replace("'", "''") + "'"
    script = script.replace("$PythonCommand = Ensure-Python", "$PythonCommand = " + quote(fake))
    script = script.replace('$VenvPython = Join-Path $VenvPath "Scripts\\python.exe"',
                            "$VenvPython = " + quote(fake))
    script = script.replace("$pathChanged = Ensure-UserPath $BinDir", 'throw "unexpected PATH update"')
    test_script = tmp_path / "test.ps1"
    test_script.write_text(script, encoding="utf-8")
    env = dict(os.environ, USERPROFILE=str(profile), AGSEKIT_PACKAGE="agsekit")
    result = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                             "-File", str(test_script)], env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "exit code 23" in result.stderr
    assert "agsekit installed." not in result.stdout
    assert not (profile / ".local/bin/agsekit.cmd").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer")
def test_reinstall_switches_python_minor_version(tmp_path):
    selected = Path(sys._base_executable).resolve()
    candidates = list(selected.parent.parent.parent.glob("*/bin/python")) + [Path("/usr/bin/python3")]
    old_base = None
    for candidate in candidates:
        if candidate.is_file():
            result = subprocess.run([str(candidate), "-I", "-c", "import sys; print(sys.version_info[:2])"],
                                    text=True, capture_output=True)
            if result.returncode == 0 and result.stdout.strip() != str(sys.version_info[:2]):
                old_base = candidate
                break
    if old_base is None:
        pytest.skip("No other Python minor version available")
    root = tmp_path / "app"
    old = root / "venv"
    result = subprocess.run([str(old_base), "-I", "-m", "venv", str(old)], capture_output=True)
    if result.returncode != 0:
        pytest.skip("Alternative interpreter lacks venv support")
    (old / "old-launcher").write_text("old")
    _run_functions(
        'INSTALL_ROOT=' + shlex.quote(str(root)) + '\n'
        'VENV_PATH="$INSTALL_ROOT/venv"\n'
        'PYTHON_BIN=' + shlex.quote(str(selected)) + '\n'
        'PLATFORM=linux\ncreate_or_update_venv\n',
        _installer_env(tmp_path, os.environ["PATH"]),
    )
    assert not (old / "old-launcher").exists()
    result = subprocess.check_output([str(old / "bin/python"), "-I", "-c",
                                      "import sys; print(sys.version_info[:2])"], text=True)
    assert result.strip() == str(sys.version_info[:2])
