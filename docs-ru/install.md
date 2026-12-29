# Установка

## Содержание

- [Python и pyenv на Linux/macOS](#python-и-pyenv-на-linuxmacos)
- [Linux](#linux)
- [MacOS](#macos)
- [Windows](#windows)

## Python и pyenv на Linux/macOS

`install.sh` запрашивает у найденного через PATH Python путь к базовому интерпретатору (`sys._base_executable`, с fallback на `sys.executable`), затем проверяет, что он запускается вне venv и соответствует требованию Python 3.9+. Для старых версий Python, которые возвращают скопированный интерпретатор venv, он также проверяет `sys.base_prefix/bin`. Так активированное окружение проекта и shim pyenv разрешаются в настоящий интерпретатор. Если кандидат непригоден, установщик пробует следующий Python, включая стандартные системные пути и пути Homebrew. Проверка интерпретатора и создание venv игнорируют `PYTHONHOME` и `PYTHONPATH`.

У agsekit собственный venv в `~/.local/share/agsekit/venv`. Удаление исходного venv проекта или переключение выбранной версии pyenv не меняет его интерпретатор. Удаление **базовой установки Python** (включая `pyenv uninstall` этой версии) всё ещё может сломать запуск; пересоздайте окружение agsekit с доступным Python.

Установщик дописывает `export PATH="$HOME/.local/bin:$PATH"` после существующих команд в startup-файлах соответствующего shell, даже если этот каталог уже присутствует в текущем PATH. Это даёт установленной команде приоритет перед старыми shim pyenv. Если такая строка уже есть выше, она может быть добавлена ещё раз после инициализации pyenv; повторная установка без других изменений файлов больше строк не добавляет.

В текущем терминале выполните команды, напечатанные установщиком:

```shell
export PATH="$HOME/.local/bin:$PATH"
hash -r 2>/dev/null || true
```

Если позже добавляете или переносите `pyenv init` в конфигурации shell, оставляйте export **после** него. Для диагностики существующей установки используйте `command -v agsekit`; команда, созданная установщиком, находится в `~/.local/bin/agsekit`.

## Linux

### Требования:

* Поддерживаются Deb-based и Arch-based дистрибутивы
* WSL не поддерживается. Используйте обычный Linux-хост или native Windows PowerShell.
* В репозитории должен быть snapd, через него ставится multipass.
* Если у вас неподдерживаемый дистрибутив, или нет snapd - просто установите в системе multipass доступным вам способом вручную, этого достаточно для работы.

### Установка:

* Нужен Python 3.9+. Если его нет, `install.sh` спрашивает подтверждение и пытается установить его автоматически.
* На Debian/Ubuntu `install.sh` ставит `python3`, `python3-pip` и `python3-venv`.
* На Arch `install.sh` ставит `python` и `python-pip`.
* Если Python на Linux уже есть, но нет поддержки `venv`, `install.sh` автоматически доставляет нужные пакеты `pip`/`venv` и повторяет создание окружения.
* Если у вас не Deb/Arch-based дистрибутив, и/или нет snapd, установите multipass вручную

**1) Автоматически:**

Скрипт по ссылке создаёт venv, ставит agsekit, добавляет его в PATH

```shell
curl -fsSL https://agsekit.org/install.sh | sh 
```

Перезапускаем shell:
```shell
$SHELL
```

**2) Вручную:**

Создаём venv и ставим agsekit:

```shell
INSTALL_ROOT="$HOME/.local/share/agsekit" && \
BASE_PYTHON=$(python3 -I -c 'import os, sys; print(os.path.join(sys.base_prefix, "bin", "python%d.%d" % sys.version_info[:2]))') && \
"$BASE_PYTHON" -I -m venv "$INSTALL_ROOT/venv" && \
"$INSTALL_ROOT/venv/bin/python" -m pip install -U agsekit pip && \
mkdir -p "$HOME/.local/bin" && \
ln -s "$INSTALL_ROOT/venv/bin/agsekit" "$HOME/.local/bin"
```

Добавляем папку ~/.local/bin в PATH:
(добавляет только в те файлы, что существуют, и где ещё нет такой строки)

```shell
PATH_LINE='export PATH="$HOME/.local/bin:$PATH"'

for FILE in "$HOME/.bashrc" "$HOME/.profile" "$HOME/.zshrc" "$HOME/.zprofile"; do
    if [ -f "$FILE" ] && ! grep -Fxq "$PATH_LINE" "$FILE"; then
      printf '\n%s\n' "$PATH_LINE" >> "$FILE"
    fi
done
```

Размещайте этот export после команд `pyenv init`; если его копия уже есть выше, перенесите её в конец файла. Затем выполните `hash -r` или откройте новый терминал.

## MacOS

### Требования:

* Основной поддерживаемый сценарий - MacOs 13+, HomeBrew нужен для автоматической установки Python и для `agsekit prepare`
* Если у вас более старая ОС и вы используете `agsekit prepare`, он поставит зафиксированную legacy cask Multipass 1.14.1 через Homebrew
* Если вы ставите Multipass вручную на старой ОС, используйте более старый Multipass; версия 1.14.1 работает на более старых MacOs
* Если у вас нет HomeBrew, но вы можете как-то иначе установить multipass, этого достаточно для работы

### Установка:

* Нужен Python 3.9+. Если его нет, `install.sh` спрашивает подтверждение и пытается поставить его через HomeBrew.
* Если HomeBrew отсутствует, `install.sh` выводит ссылку на официальную страницу (`https://brew.sh/`) и завершает работу.
* Установите HomeBrew, если не можете, установите любым удобным способом multipass
* Если у вас старая система (<13), `agsekit prepare` при установке через Homebrew будет использовать Multipass 1.14.1


**1) Автоматически:**

Скрипт по ссылке создаёт venv, ставит agsekit, добавляет его в PATH

```shell
curl -fsSL https://agsekit.org/install.sh | sh 
```

Перезапускаем shell:
```shell
$SHELL
```

**2) Вручную:**

Создаём venv и ставим agsekit:

```shell
INSTALL_ROOT="$HOME/.local/share/agsekit" && \
BASE_PYTHON=$(python3 -I -c 'import os, sys; print(os.path.join(sys.base_prefix, "bin", "python%d.%d" % sys.version_info[:2]))') && \
"$BASE_PYTHON" -I -m venv "$INSTALL_ROOT/venv" && \
"$INSTALL_ROOT/venv/bin/python" -m pip install -U agsekit pip && \
mkdir -p "$HOME/.local/bin" && \
ln -s "$INSTALL_ROOT/venv/bin/agsekit" "$HOME/.local/bin"
```

Добавляем папку ~/.local/bin в PATH:
(добавляет только в те файлы, что существуют, и где ещё нет такой строки)

```shell
PATH_LINE='export PATH="$HOME/.local/bin:$PATH"'

for FILE in "$HOME/.bashrc" "$HOME/.profile" "$HOME/.zshrc" "$HOME/.zprofile"; do
    if [ -f "$FILE" ] && ! grep -Fxq "$PATH_LINE" "$FILE"; then
      printf '\n%s\n' "$PATH_LINE" >> "$FILE"
    fi
done
```

Размещайте этот export после команд `pyenv init`; если его копия уже есть выше, перенесите её в конец файла. Затем выполните `hash -r` или откройте новый терминал.

## Windows

### Требования

* Native Windows PowerShell поддерживается для установки и хостовых утилит.
* Нужен Python 3.9+. Если его нет, установщик спрашивает подтверждение и пытается установить его автоматически.
* Если доступен `winget`, `install.ps1` ставит Python через `winget`.
* Если `winget` недоступен, `install.ps1` скачивает с `python.org` самый свежий официальный Windows installer и запускает его.
* Нужно установить Multipass for Windows: https://canonical.com/multipass/install
* `agsekit prepare` умеет поставить MSYS2 через `winget`, а затем `rsync` и `openssh` через MSYS2 `pacman`.

### Установка

* `install.ps1` может установить Python 3.9+ сам после подтверждения. При ручной установке Python нужно поставить отдельно.
* Установите Multipass for Windows.
* Откройте PowerShell.

**1) Автоматически:**

Скрипт по ссылке создаёт venv, ставит agsekit, создаёт wrapper `agsekit.cmd` и добавляет его в пользовательский PATH.

```powershell
irm https://agsekit.org/install.ps1 | iex
```

Установщик обновляет `PATH` в текущей PowerShell-сессии из Machine+User PATH. Если другой терминал всё ещё не видит `agsekit`, выполните команду обновления PATH, которую напечатает установщик.

После установки запустите:

```powershell
agsekit prepare
```

Если MSYS2 или нужных MSYS2-пакетов нет, `prepare` спросит перед установкой. Ответ по умолчанию - yes.

Чтобы после этого поднимать VM и ставить агентов, используйте Linux или macOS как хост.

**2) Вручную:**

Создаём venv и ставим agsekit:

```powershell
$InstallRoot = "$env:USERPROFILE\.local\share\agsekit"
py -3 -m venv "$InstallRoot\venv"
& "$InstallRoot\venv\Scripts\python.exe" -m pip install -U pip agsekit
```

Создаём command wrapper:

```powershell
$BinDir = "$env:USERPROFILE\.local\bin"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
Set-Content -Path "$BinDir\agsekit.cmd" -Value "@echo off`r`n`"$InstallRoot\venv\Scripts\agsekit.exe`" %*`r`n" -Encoding ASCII
```

Добавляем wrapper-каталог в пользовательский PATH:

```powershell
$CurrentPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not (($CurrentPath -split ";") -contains $BinDir)) {
    $NewPath = if ([string]::IsNullOrEmpty($CurrentPath)) { $BinDir } else { "$CurrentPath;$BinDir" }
    [Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
}
```

Готовим host-зависимости:

```powershell
agsekit prepare
```

Для `up`, `create-vm`, `create-vms` и `install-agents` используйте Linux или macOS.

На POSIX при переустановке с другим базовым интерпретатором или повреждённым venv управляемое окружение пересоздаётся. Предыдущий venv временно перемещается и восстанавливается при сбое установки. Фактический Python проверяется до и после установки пакета. На Windows ошибка создания venv или любой команды pip останавливает установщик до обновления wrapper и PATH.
