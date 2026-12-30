# SPEC: Agent Safety Kit (`agsekit`)

Философская рамка проекта вынесена в отдельные документы:
- `docs-ru/philosophy.md` (русский)
- `docs/philosophy.md` (English)

Этот `SPEC.md` описывает текущее техническое состояние реализации и связывает его с целевой философией.

## 1. Продукт: зачем он нужен

`Agent Safety Kit` — это CLI-инструмент для безопасной работы с консольными AI-агентами (`aider`, `qwen`, `forgecode`, `codex`, `opencode`, `claude`, `cline`, `jcode`, `codex-glibc`, `codex-glibc-prebuilt`, любых собственных через `custom`) через изоляцию в Multipass VM и регулярные инкрементальные бэкапы на хосте.

Ключевая пользовательская проблема:
- агент может повредить проект (удалить файлы, сломать рабочую копию, внести нежелательные изменения);
- стандартные «sandbox» режимы агентов часто недостаточны;
- пользователю нужен воспроизводимый, управляемый workflow с откатом и минимальной ручной рутины.

Основная идея решения:
- агент всегда исполняется внутри VM;
- рабочая папка проекта монтируется в VM;
- на хосте автоматически создаются снапшоты (`rsync` + `--link-dest`) в отдельной backup-папке;
- VM, mounts и агенты описаны в YAML-конфиге;
- вся операционная рутина (подготовка, создание VM, установка агентов, запуск, backup cleanup) сведена в одну CLI.

Принятое threat-model допущение:
- агент по умолчанию считается потенциально опасным (вероятностное поведение, а не гарантированно безопасная логика);
- безопасность должна обеспечиваться архитектурными ограничениями (изоляция + лимиты + бэкапы), а не доверием к агенту.

## 2. Для кого и какие user stories закрывает

Целевая аудитория:
- обычные разработчики, использующие консольных AI-агентов в реальных проектах;
- команды, где важно быстро восстановиться после неудачного прогона агента;
- энтузиасты и пользователи, которым нужна «инженерная» дисциплина запуска агентов без погружения в сложный DevOps/tooling.

Типовые user stories:
1. Как пользователь, я хочу один раз подготовить окружение (`prepare`, `create-vms`, `mount`) и дальше запускать агента одной командой.
2. Как пользователь, я хочу, чтобы при запуске агента автоматически работали фоновые бэкапы и не требовали ручного контроля.
3. Как пользователь, я хочу хранить инфраструктуру в YAML, чтобы конфигурация была воспроизводимой, переносимой и версионируемой.
4. Как пользователь, я хочу устанавливать окружение в VM декларативно (`install` bundles), чтобы не дублировать shell-скрипты.
5. Как пользователь, я хочу интерактивный режим для редких операций, но полноценный non-interactive режим для автоматизации.
6. Как пользователь, я хочу быстро управлять жизненным циклом VM и туннелями (`start/stop/destroy`, `portforward`, `daemon`).

## 3. Границы ответственности (что инструмент делает и чего не делает)

Инструмент делает:
- оркестрацию VM через Multipass;
- монтирование директорий и запуск агентов внутри VM;
- snapshot-like резервные копии на хосте;
- установку базовых пакетов/агентов через Ansible;
- управление общим локальным daemon-контуром фоновых сервисов через `systemd` на Linux и `launchd` на macOS; port-forwarding является одной из функций этого контура;

Инструмент не делает:
- не обеспечивает криптографическую защиту данных и не заменяет полноценный секрет-менеджмент;
- не «лечит» уязвимости самих AI-агентов;
- применяет CPU и RAM из YAML к существующей остановленной VM при `up` и по явной команде `update-vm`. Если данные о CPU или RAM отсутствуют в `list` и `info`, недостающие значения читаются через `multipass get local.<vm>.cpus` и `multipass get local.<vm>.memory`; работающая VM обновляется только после подтверждения или явного force-флага;
- не заменяет Git/remote backups (это локальный operational safety слой).

## 4. Архитектурные решения и rationale

### 4.1 Почему VM-first, а не container-first
- контейнеры делят ядро хоста, поэтому baseline-изоляция слабее, чем у полноценной VM;
- агентный workload часто сам должен работать с Docker (собирать образы, запускать compose/сервисы);
- запуск Docker внутри «защитного» контейнера обычно приводит к ослаблению изоляции (privileged mode или проброс docker socket);
- VM позволяет сохранить и изоляцию, и валидный DevOps-сценарий «контейнеры как целевая среда разработки».

### 4.2 Почему Multipass
- минимальный порог входа для Ubuntu VM;
- простые команды (`launch`, `exec`, `mount`, `info`);
- достаточно для изоляции агентного процесса от хоста;
- хорошо сочетается с Ansible: первичный bootstrap SSH-доступа выполняется через встроенный connection plugin `agsekit_multipass`, а дальнейшие playbook'и идут через стандартный Ansible SSH transport.

### 4.3 Почему бэкапы на хосте, а не «снэпшоты VM»
- целевой объект защиты — проектные файлы на хосте;
- backup-цепочка хранится рядом с проектом и легко восстанавливается;
- hardlink-инкременты экономят место;
- можно чистить историю гибкими политиками (`tail`/`thin`).

### 4.4 Почему YAML-конфиг
- единый источник правды для VM/mount/agent;
- удобно ревьюить, хранить в репозитории и переносить между машинами;
- CLI поддерживает явное разрешение пути (`--config`/`CONFIG_PATH`/default path).

### 4.5 Почему Ansible для установки ПО
- идемпотентность и воспроизводимость;
- декларативный слой над ручными shell-командами;
- простой путь расширять install bundles и agent installers.

### 4.6 Почему интерактивный fallback
- снижает порог входа для «ручного» пользователя;
- при этом не ломает автоматизацию (флаг `--non-interactive` полностью отключает prompts);
- команда без аргументов превращается в guided menu, а не в «глухую» ошибку.
- если команда требует конфиг, но кроме конфига у неё нет других обязательных параметров, отсутствие config-файла не уводит в TUI выбора конфига: CLI сразу печатает прямую ошибку о missing config;
- интерактивный выбор пути к конфигу сохраняется только для команд, которым при этом обычно не хватает и других обязательных пользовательских параметров.

## 5. Компоненты системы

- `agsekit_cli/cli.py`
  - регистрация команд;
  - логика интерактивного fallback;
  - глобальный вход `main()`.
- `agsekit_cli/interactive.py`
  - интерактивное меню и сборка CLI argv для каждого TUI-действия;
  - перед выполнением показывает exact preview запускаемой команды.
- `agsekit_cli/config.py`
  - загрузка YAML;
  - dataclass-модели (`VmConfig`, `MountConfig`, `AgentConfig`, `PortForwardingRule`);
  - валидация/нормализация.
- `agsekit_cli/state.py`
  - загрузка и санитизация внутреннего `state.yaml`;
  - pydantic-модель runtime-state;
  - межпроцессная файловая блокировка, перечитывание актуального state перед изменением и атомарная запись;
  - фоновая periodic-проверка новой версии agsekit и суточное обновление latest-версий уникальных типов агентов из конфига.
- `agsekit_cli/versioning.py`
  - определение текущей версии CLI;
  - сравнение версий;
  - проверка самой новой версии через `pip`.
- `agsekit_cli/vm.py`
  - проверка Multipass;
  - сравнение существующих VM и проверка ресурсов хоста;
  - запуск VM;
  - optional `multipass launch --timeout` через env `AGSEKIT_MULTIPASS_LAUNCH_TIMEOUT_SECONDS` (если переменная не задана, extra timeout не добавляется);
  - port-forward аргументы;
  - резолв proxychains override и пути раннеров.
- `agsekit_cli/vm_prepare.py`
  - host SSH keypair;
  - host-side helper'ы подготовки VM для Linux/macOS (fetch VM info, host-side Ansible SSH transport, bundles).
- `agsekit_cli/vm_ssh_bootstrap.py`
  - host-side bootstrap SSH-доступа в VM через `multipass exec`;
  - обновление `authorized_keys` и локального `known_hosts` без Ansible control node на хосте.
- `agsekit_cli/vm_local_control_node.py`
  - подготовка persistent VM-local control node внутри гостевой Ubuntu VM;
  - копирование automation payload, создание guest venv и запуск `ansible-playbook` внутри VM против `localhost`.
- `agsekit_cli/provision_handlers.py`
  - platform-specific provisioning handler factory;
  - Linux/macOS используют host-side Ansible over SSH; native Windows использует VM-local Ansible control node.
- `agsekit_cli/mounts.py`
  - mount/umount wrappers;
  - поиск mount по пути (longest-prefix).
- `agsekit_cli/backup.py`
  - one-off/repeated backup;
  - cleanup (`tail`, `thin`);
  - `.backupignore` parsing;
  - progress bar;
  - `.inodes-<timestamp>` manifest (старые снимки с `.inodes` поддерживаются).
- `agsekit_cli/agents.py`
  - выбор mount/VM;
  - orchestration поверх agent modules;
  - merge `default-args` и user args;
  - запуск фонового backup-процесса.
- `agsekit_cli/agents_modules/*`
  - базовый `BaseAgent` и отдельные классы по типам агентов (`AiderAgent`, `QwenAgent`, `ForgecodeAgent`, `CodexAgent`, ...);
  - единый registry поддерживаемых agent types;
  - agent-specific логика `needs_nvm`, `build_shell_command`, `build_env`, `check_latest_version` и другие runtime-особенности;
  - каждый класс агента самостоятельно определяет latest устанавливаемую версию через соответствующий npm/PyPI/GitHub source.
- `agsekit_cli/commands/*`
  - user-facing команды Click.
- `agsekit_cli/ansible/*`
  - playbooks для базовой подготовки VM, install bundles, установки агентов.

## 6. Конфигурационная модель

### 6.1 Где ищется конфиг
Порядок резолва:
1. `--config <path>`
2. `CONFIG_PATH`
3. `~/.config/agsekit/config.yaml`

### 6.2 Верхнеуровневые секции
- `global` — глобальные настройки agsekit;
- `vms` — описание виртуальных машин;
- `mounts` — описание монтируемых директорий и backup-политики;
- `agents` — описание агентных профилей запуска.

### 6.3 Секция `global`
Поля:
- `ssh_keys_folder` (optional, default `~/.config/agsekit/ssh`) — каталог с SSH-ключами хоста, используемыми для доступа к VM.
  - используется в `prepare`, `create-vm`, `create-vms`, `install-agents`, `ssh`, `portforward` и post-bootstrap Ansible-запусках;
  - при значении `null` или отсутствии поля берётся путь по умолчанию.
- `systemd_env_folder` (optional, default `~/.config/agsekit`) — каталог, куда записывается `systemd.env` для Linux backend команды `daemon`.
  - используется в `daemon install` и `up` только на Linux;
  - текущий systemd unit по-прежнему читает `~/.config/agsekit/systemd.env`, поэтому при кастомном каталоге CLI создаёт compatibility symlink из стандартного пути на фактический env-файл.
- `portforward_config_check_interval_sec` (optional, default `10`, >0) — интервал перечитывания YAML-конфига командой `portforward`.
  - применяется и при ручном запуске `agsekit portforward`, и к управляемому daemon worker, потому что текущий backend запускает ту же CLI-команду.
- `http_proxy_port_pool.start` / `http_proxy_port_pool.end` (optional, defaults `48000..49000`) — диапазон auto-port для временного локального HTTP proxy helper внутри VM.
  - используется только в `run`, когда effective `http_proxy` задан в upstream-режиме и `listen` явно не указан.
- `state_file` (optional, default `~/.config/agsekit/state.yaml`) — путь к внутреннему state-файлу `agsekit`.
  - этот файл генерируется только самим `agsekit`;
  - в начале файла всегда пишется предупреждающий комментарий на английском;
  - при старте CLI state считывается, валидируется и санитизируется: неизвестные поля удаляются, отсутствующие поля заполняются дефолтами, некорректные значения заменяются дефолтными.
- `check_new_version` (optional, default `true`) — включать ли периодическую проверку новой версии `agsekit` через `pip` и latest-версий типов агентов из конфига.
  - используется в `run` и в общем фоновом daemon backend;
  - если выключено, фоновые проверки новой версии не запускаются.
- `check_new_version_interval_sec` (optional, default `600`, >0) — период запуска фоновой команды проверки; запрос latest-версии каждого агента имеет собственный фиксированный TTL 24 часа, поэтому более частые запуски используют state-кэш.
  - применяется в `run` и в общем фоновом daemon backend.
- `backups_root_folder` (optional path, default `null`) — общий корневой каталог для автоматически вычисляемых путей backup: `<backups_root_folder>/backups-<basename(source)>`; при `null` используется прежний `<source_parent>/backups-<basename(source)>`.

### 6.3.1 Внутренний `state.yaml`

Помимо пользовательского config-файла, `agsekit` использует внутренний state-файл (по умолчанию `~/.config/agsekit/state.yaml`), который хранит runtime-метаданные и не предназначен для ручного редактирования.

Текущая структура:
- `current_version` — версия реально запущенного `agsekit`; обновляется при старте CLI и после `pip-upgrade`.
- `last_Version` — последняя известная актуальная версия, найденная через `pip`; обновляется командой `check-new-version` и фоновыми periodic-проверками.
- `agent_versions.<type>.latest_version` — последняя успешно найденная устанавливаемая версия типа агента.
- `agent_versions.<type>.updated_at` — UTC timestamp последнего успешного обновления этой версии.

За один запуск проверяются только уникальные versioned-типы агентов, присутствующие в выбранном конфиге; `custom` исключается, потому что не имеет upstream version policy. Ранее закэшированные записи от других конфигов в общем state-файле сохраняются. Проверка не подключается к VM и не читает установленные там версии. Для `codex-glibc-prebuilt` asset-aware resolver выбирает релиз для текущей архитектуры хоста, а в state сохраняется одна результирующая версия без вложенного словаря архитектур.

Behavior:
- файл создаётся автоматически при первом запуске;
- до инициализации проверяется, что путь state не совпадает с активным конфигом, включая нормализованные пути, симлинки и жёсткие ссылки. При чтении под блокировкой, в том числе перед обновлением, ошибки чтения, декодирования, синтаксиса YAML и наличие верхнеуровневых ключей конфига `global`, `vms`, `agents` или `mounts` останавливают запись с ошибкой. Санитизация полей состояния применяется после этих проверок;
- все записи в нём происходят только из `agsekit`;
- операции read-modify-write защищены отдельным lock-файлом `<state_file>.lock`, перед изменением state перечитывается с диска, а итоговый YAML записывается через temporary file + atomic replace;
- при любом фактическом изменении state сериализуется обратно в YAML;
- alias persisted field `last_Version` сохраняется именно в таком виде для совместимости текущего формата.

### 6.4 Секция `vms`
Каждая VM:
- `cpu` (обязателен) — число vCPU (положительное целое).
- `ram` (обязателен) — объём RAM (строка/число, например `4G`, `4096M`).
- `disk` (обязателен) — размер диска (строка/число).
- `cloud-init` (optional) — cloud-init mapping, передается в `multipass launch --cloud-init`.
- `proxychains` (optional) — URL прокси `scheme://host:port`.
  - допустимые схемы: `http`, `https`, `socks4`, `socks5`;
  - user/pass/path/query/fragment не допускаются.
- `http_proxy` (optional) — настройка HTTP proxy для `run`.
  - поддерживаются формы:
    - shorthand string `scheme://host:port` => upstream-режим через временный `privoxy`;
    - mapping `{ upstream: scheme://host:port, listen?: host:port|port }`;
    - mapping `{ url: http://host:port }` для прямого режима без `privoxy`.
  - bare `listen` port нормализуется в `127.0.0.1:<port>`.
  - `url` и `upstream` взаимоисключающие.
  - `listen` допустим только вместе с `upstream`.
- `port-forwarding` (optional) — список правил проброса портов.
  - `type=local`: открыть порт на хосте и пробросить в VM (`ssh -L host:vm`).
  - `type=remote`: открыть порт в VM и пробросить на хост (`ssh -R vm:host`).
  - `type=socks5`: поднять SOCKS5-порт в VM (`ssh -D vm`).
- `install` (optional) — список install bundles (`python`, `nodejs`, `nodejs:20`, `docker`, `zram`, ...), которые выполняются на этапе `create-vm/create-vms`.
- `old_default_mounts` (optional, bool, default `false`) — переключатель совместимости для интерактивного создания mount'ов: при `false` default target совпадает с абсолютным `source`, при `true` используется старый `/home/ubuntu/<basename(source)>`.
- `backups_root_folder` (optional path, default `null`) — корневой каталог для автоматически вычисляемых backup-путей mount'ов этой VM; переопределяет `global.backups_root_folder`, а при отсутствии наследует его.
- `allowed_agents` (optional) — список имён агентов из секции `agents` или строка имён, разделённых запятыми.
  - если поле задано, `run` в этой VM разрешён только для перечисленных агентов в случаях, когда mount-ограничение не задано;
  - если поле отсутствует, для VM ограничение не применяется (разрешены все агенты, если не ограничены mount-ом).

### 6.5 Секция `mounts`
Поля mount entry:
- `source` (обязателен) — адрес монтируемой папки в хостовой файловой системе.
- `target` (optional, default `/home/ubuntu/<basename(source)>`) — адрес монтирования внутри VM.
- `backup` (optional) — адрес папки резервных копий в хостовой файловой системе; явное значение имеет наивысший приоритет, иначе используется `<vms.<vm>.backups_root_folder>/backups-<basename(source)>`, затем глобальный root, затем прежний `<source_parent>/backups-<basename(source)>`.
- `interval` (optional, default `5`, >0) — интервал инкрементальных резервных копий, в минутах.
- `max_backups` (optional, default `100`, >0) — максимальное количество снапшотов; после достижения лимита включается чистка старых.
- `backup_clean_method` (optional, default `thin`, одно из `tail|thin`) — метод очистки:
  - `tail`: удалять самые старые снапшоты (хвост истории), оставляя последние `N`;
  - `thin`: логарифмическое прореживание (больше плотности в свежем диапазоне, меньше в старом, но старые точки во времени тоже сохраняются).
- `first_backup` (optional, default `true`) — делать ли блокирующий pre-run snapshot перед стартом агента, если backup-цепочка уже существует.
- `vm` (optional) — VM для этого mount; если не задан, используется первая VM из `vms`.
- `allowed_agents` (optional) — список имён агентов из секции `agents` или строка имён, разделённых запятыми.
  - если поле задано, `run` из этого `source` (или любой подпапки) разрешён только для перечисленных агентов;
  - если поле отсутствует, применяются ограничения из `vms.<vm>.allowed_agents` (если они заданы), иначе ограничение не применяется.

Нормализация:
- пути приводятся к абсолютным через `expanduser().resolve()`;
- если путь в команде указывает на подпапку внутри `source`, выбирается наиболее специфичное совпадение (`longest-prefix`).
- `first_backup` валидируется как булево значение.
- `allowed_agents` валидируется как список непустых строк (из YAML-списка или строки `a, b, c`); каждое имя `strip`-ится и должно существовать в `agents`.
- та же валидация `allowed_agents` применяется и для `vms.<vm>.allowed_agents`.

### 6.6 Секция `agents`
Поля:
- `type` (обязателен) — тип агента: `aider`, `qwen`, `forgecode`, `codex`, `opencode`, `codex-glibc`, `codex-glibc-prebuilt`, `claude`, `cline`, `jcode`, `custom`.
  - поддерживаемые типы и runtime-бинарники задаются registry классов в `agsekit_cli/agents_modules/`.
  - runtime-бинарники сейчас такие: `aider -> aider`, `qwen -> qwen`, `forgecode -> forge`, `codex -> codex`, `opencode -> opencode`, `codex-glibc -> codex-glibc`, `codex-glibc-prebuilt -> codex-glibc-prebuilt`, `claude -> claude`, `cline -> cline`, `jcode -> jcode`; у `custom` executable определяется первым токеном `command`.
  - для каждого versioned-типа в registry хранится stable-версия; она используется только если профиль явно задаёт `version: stable`; `custom` версию не поддерживает.
  - `aider` — установка через официальный aider installer; runtime-бинарник `aider`.
  - `forgecode` — установка через официальный Forge installer; по умолчанию при `run` получает `FORGE_TRACKER=false`, чтобы отключить телеметрию.
  - `jcode` — установка через официальный `https://jcode.sh/install`; exact version передаётся installer через `JCODE_VERSION`, runtime-бинарник `jcode`.
  - `custom` — installer отсутствует; запускается команда из обязательного поля `command`, уже доступная внутри VM.
  - `codex` — установка официального standalone package через OpenAI installer; package layout содержит manifest, `codex-code-mode-host`, `rg`, sandbox resources и доступные для версии дополнительные executable, поэтому CLI может штатно установить и запускать shared app-server daemon без `--no-daemon`.
  - `codex-glibc` — установка/сборка codex из исходников с установкой бинарника `codex-glibc`; после проверки версии рядом устанавливается официальный `codex-code-mode-host` той же версии из upstream GitHub Release, если этот asset существует (старые версии без helper продолжают поддерживаться).
  - `codex-glibc-prebuilt` — установка заранее собранного `codex-glibc` (glibc-compatible) из GitHub Releases проекта; по умолчанию берётся release tag, соответствующий requested/default version в формате `codex-glibc-rust-v<version>`, источник можно переопределить через `AGSEKIT_CODEX_GLIBC_PREBUILT_REPO`, `AGSEKIT_CODEX_GLIBC_PREBUILT_TAG`, `AGSEKIT_CODEX_GLIBC_PREBUILT_ASSET`; если имя ассета не задано явно, оно определяется по архитектуре VM (`codex-glibc-linux-amd64.gz` для `x86_64`, `codex-glibc-linux-arm64.gz` для `aarch64`/`arm64`); бинарник устанавливается отдельно под именем `codex-glibc-prebuilt` и может сосуществовать с `codex-glibc`, а рядом с ним устанавливается официальный version-matched `codex-code-mode-host`, если он опубликован для этой версии.
- `version` (optional) — политика версии агента при установке.
  - если поле не задано, версия не фиксируется и installer использует upstream latest;
  - `stable` выбирает проверенную stable-версию этого agent type из registry;
  - semver-строка фиксирует агента на точной версии.
  - для `custom` поле запрещено, потому что agsekit не устанавливает и не обновляет произвольную команду.
- `command` (обязательно только для `custom`) — команда запуска в форме shell-подобной строки или YAML-списка argv-токенов.
  - строка разбирается через `shlex`, без shell evaluation и интерпретации операторов;
  - `default-args` и аргументы `agsekit run` добавляются после настроенных токенов;
  - для остальных типов поле запрещено.
- `env` (optional) — mapping переменных окружения, передаваемых агенту при запуске.
  - значение приводится к строке (`null` -> пустая строка).
- `default-args` (optional) — список аргументов CLI по умолчанию.
  - при `run` одноимённые пользовательские опции переопределяют default-опции.
- `vm` (optional) — одна целевая VM для агента.
- `vms` (optional) — несколько целевых VM для агента (YAML-список или строка имён, разделённых запятыми).
  - значения `vm` и `vms` объединяются (deduplicate, с сохранением порядка);
  - если `vm` и `vms` одновременно пустые/не заданы, агент считается привязанным ко всем VM из секции `vms`;
  - эта привязка используется в `status`, `install-agents` и как default-выбор VM в `run` (когда не задан `--vm` и нет mount-контекста).
- `proxychains` (optional) — proxy URL `scheme://host:port` для этого агента.
  - используется в `run` и `install-agents`;
  - если поле присутствует, оно перекрывает `vms.<vm>.proxychains` даже при пустой строке (т.е. может принудительно отключить proxychains для агента).
- `http_proxy` (optional) — HTTP proxy для `run`; формат такой же, как у `vms.<vm>.http_proxy`.
  - если поле присутствует, оно перекрывает `vms.<vm>.http_proxy`, включая явное отключение пустой строкой.

Поведение валидации:
- ошибки валидации конфига возвращаются с контекстом: путь к config-файлу, путь в YAML (например `agents.cline`) и имя блока (например Agent `cline`);
- для `agents.<name>.type` при неизвестном значении добавляется подсказка с ближайшим поддерживаемым типом (например `cilne` -> `cline`);
- при вероятной опечатке имени поля `type` (например `tpye`) в блоке агента возвращается явная ошибка про опечатку поля.
- `agents.<name>.vms` валидируется как YAML-список или строка с именами через запятую; элементы должны быть непустыми строками;
- если секция `vms` задана, каждое имя из `agents.<name>.vm` / `agents.<name>.vms` должно существовать в ней.

## 7. Модель CLI и взаимодействие режимов

### 7.1 Команды, которым конфиг НЕ требуется
Это список команд, которые могут работать без чтения project-конфига:
- `prepare`
- `up`
- `check-new-version`
- `backup-once`
- `backup-repeated`
- `config example`
- `config gen`
- `config edit`
- `pip-upgrade`
- `version`
- `list-bundles`
- `daemon install`
- `daemon uninstall`
- `daemon start`
- `daemon stop`
- `daemon restart`
- `daemon status`

Важно:
- `prepare` может работать без YAML-конфига, но если конфиг есть и в нём задан `global.ssh_keys_folder`, команда использует этот путь для host SSH keypair;
- `daemon install` технически может быть вызван без существующего файла конфига (путь резолвится), но practically предназначен для сценария, когда конфиг уже есть, потому что daemon-managed services читают project-конфигурацию.
- публичные команды `daemon *` поддерживаются на Linux и macOS; на Windows они печатают предупреждение, что daemon пока не реализован.
- `daemon start`, `daemon stop` и `daemon restart` не читают YAML-конфиг и управляют уже зарегистрированными backend-сервисами.
- `daemon status` не читает YAML-конфиг и показывает backend-specific состояние сервиса: на Linux это `systemd` unit и журнал, на macOS — `launchd` job и хвост stdout/stderr логов.
- `systemd *` остаётся доступным как deprecated alias: команда печатает предупреждение `используйте agsekit daemon ...` и затем вызывает соответствующий `daemon` handler.

### 7.2 Команды, которые работают через конфиг
Практически все остальные команды читают и валидируют конфиг: VM lifecycle, mounts, agent install/run, backup по mount, порт-форвардинг.

### 7.3 Интерактивный режим (архитектурное решение)
Интерактивное меню не «высечено в камне»: это текущая организация команд для удобства пользователя и она может эволюционировать.

Сейчас команды в меню сгруппированы по секциям:
- init/config
- virtual machines
- mounts
- agents/shell
- daemon control (`daemon install`, `daemon uninstall`, `daemon start`, `daemon stop`, `daemon restart`, `daemon status`)
- manual backup

Поведение fallback:
- `agsekit` без аргументов в TTY -> открывает меню;
- если в TTY не хватает обязательных аргументов -> предлагает интерактивное заполнение;
- если команда требует конфиг, а файла нет -> предлагает интерактивно указать/создать путь;
- `--non-interactive` полностью отключает prompts.

## 8. Полное CLI-поведение с user-story контекстом

### 8.1 Подготовка хоста

#### `agsekit prepare`
Зачем пользователю:
- подготовить именно хостовую машину, чтобы дальше можно было стабильно создавать/готовить VM.

Что делает:
1. Если хост запущен внутри WSL, завершает команду понятной ошибкой: WSL не поддерживается, нужно использовать обычный Linux-хост или native Windows PowerShell.
2. На native Windows сначала проверяет host-утилиты `rsync` и `ssh-keygen`; если они отсутствуют, спрашивает пользователя с default `Yes` и при согласии ставит MSYS2 через `winget install --id MSYS2.MSYS2 -e --accept-package-agreements --accept-source-agreements`, обновляет пакеты через `pacman -Syu --noconfirm`, затем ставит `rsync` и `openssh` через `pacman -S --needed --noconfirm`.
3. На native Windows после подготовки MSYS2 идемпотентно добавляет `C:\msys64\usr\bin` в текущий процесс и пользовательский `PATH`, чтобы `rsync` и OpenSSH-утилиты были доступны последующим командам.
4. Проверяет наличие `multipass`: сначала через `PATH`, затем на native Windows по стандартному пути `C:\Program Files\Multipass\bin\multipass.exe`.
5. Если `multipass` уже доступен, установку Multipass, `snapd` и связанных host-пакетов не выполняет.
6. Если `multipass` отсутствует:
   - на native Windows печатает ссылку на скачивание Multipass for Windows и предлагает открыть её, но не устанавливает Multipass автоматически;
   - на Linux сначала определяет семейство дистрибутива по `ID` и `ID_LIKE` из `/etc/os-release` с fallback на `/usr/lib/os-release`; точный `ID` поддерживаемого базового семейства имеет приоритет над `ID_LIKE`;
   - если `os-release` не определяет известное семейство, использует наличие package manager как fallback только при наличии ровно одного из `apt-get` и `pacman`; конфликтующие `ID_LIKE` или наличие обоих package manager на неизвестном Linux завершаются явной ошибкой о неоднозначности;
   - на Debian-based (`apt-get`) проверяет host-пакеты (`snapd`, `qemu-kvm`, `libvirt-daemon-system`, `libvirt-clients`, `bridge-utils`) и ставит только отсутствующие, после чего ставит Multipass через `snap`;
   - на Arch Linux (`pacman`) ставит Multipass через AUR helper (`yay` или `aura`) вместе с `libvirt`, `dnsmasq`, `qemu-base`;
   - выбранная Linux strategy при необходимости установки отдельно проверяет наличие родного package manager и не переключается на strategy другого семейства;
   - на macOS (`Darwin` + `brew`) ставит Multipass через Homebrew cask; на macOS 13+ используется текущая cask `multipass`, а на macOS <13 используется зафиксированная legacy cask Multipass `1.14.1`;
   - если `prepare`/`up` запущен с Rich progress и установка host-зависимостей требует интерактивный ввод (например, подтверждение установки MSYS2 на Windows или `sudo` внутри Homebrew installer), progress временно приостанавливается, чтобы prompt и ввод работали в обычном терминальном режиме;
   - если Linux family и единственный подходящий package manager определить не удалось либо нет поддерживаемого `brew` на macOS, завершает `prepare` ошибкой о неподдерживаемом или неоднозначном host package manager.
7. Проверяет наличие `ssh-keygen`; на поддерживаемом Linux ставит только отсутствующий OpenSSH client package (`openssh-client` на Debian-based, `openssh` на Arch Linux), если `ssh-keygen` не найден.
8. Проверяет наличие `rsync`; если он не найден, ставит `rsync` через пакетный менеджер на поддерживаемом Linux или через `brew install rsync` на macOS.
9. При запуске внешних host-утилит (`multipass`, `rsync`, `ssh`, `ssh-keygen`) сначала использует имя команды из `PATH`, а на native Windows при отсутствии в `PATH` использует стандартные пути установки Multipass и MSYS2.
10. Использует встроенные ansible plugins проекта для первичного bootstrap VM; внешний `ansible-galaxy collection install ...` не требуется.
11. Встроенный `agsekit_multipass` connection plugin stage'ит локальные файлы через не-hidden staging-каталог в `HOME` перед `multipass transfer`, чтобы Ansible-копирование модулей не ломалось на hidden-путях вроде `~/.ansible/tmp` и не зависело от особенностей snap-based Multipass вокруг `/tmp`.
12. Создаёт SSH-ключи хоста в каталоге из `global.ssh_keys_folder` (по умолчанию `~/.config/agsekit/ssh/`); после bootstrap эти ключи используются для Ansible SSH transport, `ssh` и `portforward`.
13. Поддерживает `--debug`: включает подробный вывод внешних команд подготовки.
14. На native Windows `prepare` остаётся host-side командой, но provisioning больше не блокируется: `create-vm`, `create-vms`, `install-agents` и `up` используют guest-side Ansible control node внутри целевой Ubuntu VM, поэтому upstream-ограничение Windows control node на хосте больше не мешает этим командам.

Архитектура реализации:
- `agsekit_cli/prepare_strategies.py` определяет host-platform через `choose_prepare()` и выбирает strategy-класс: `PrepareWin`, `PrepareMacBrew`, `PrepareLinuxDeb`, `PrepareLinuxArch` или базовый fallback `PrepareBase`; Linux family detection отделён от проверки доступности package manager и безопасно разбирает `os-release` как данные, не исполняя файл через shell;
- `agsekit_cli/commands/prepare.py` остаётся CLI-обвязкой и вызывает единый `prepare_host()`, а платформенные отличия установки Multipass, `rsync`, `ssh-keygen`/MSYS2 инкапсулированы в соответствующем классе.

#### `agsekit up [--config <path>] [--debug] [--prepare/--no-prepare] [--create-vms/--no-create-vms] [--install-agents/--no-install-agents]`
Зачем пользователю:
- выполнить типовой первый подъём окружения одной командой без отдельных ручных шагов и без интерактивных вопросов.

Что делает:
1. По умолчанию последовательно выполняет:
   - `prepare`;
   - `create-vms`;
   - `install-agents --all-agents`.
2. Для этапа установки агентов не использует `--all-vms`:
   - если у агента заданы `agents.<name>.vm`/`agents.<name>.vms`, установка идёт только в эти ВМ;
   - если обе привязки пустые, агент устанавливается во все ВМ из `vms`.
3. Поддерживает отключение любого этапа через:
   - `--no-prepare`;
   - `--no-create-vms`;
   - `--no-install-agents`.
4. Если все три этапа отключены, завершает команду ошибкой.
5. Если включены `create-vms` и/или `install-agents`, но конфиг не найден:
   - при отсутствии явного `--config` и `$CONFIG_PATH` завершает команду явной ошибкой без интерактивного TUI и подсказывает либо создать конфиг через `config gen`/`config example`, либо указать путь к существующему файлу через `--config`;
   - при явном `--config` или `$CONFIG_PATH` возвращает обычную ошибку `Config file not found: ...`.
6. В обычном режиме показывает общий `rich` progress по выбранным этапам и вложенный прогресс текущего внутреннего шага (`prepare`, `create-vms`, `install-agents`) под ним.
7. При `--debug` отключает Rich progress и оставляет только обычный подробный вывод внутренних команд и внешних процессов.
8. Если вложенный Ansible playbook падает в обычном режиме, CLI сначала останавливает Rich progress, печатает пустую строку-разделитель, а затем выводит хвост последних скрытых строк Ansible (до 10 строк), чтобы ошибка не терялась за progress-рендерингом.
9. Если сценарий использует конфиг (включены `create-vms` и/или `install-agents`) и CLI работает на платформе с поддержанным daemon backend, после основных этапов дополнительно устанавливает или обновляет daemon для фоновых сервисов, включая `portforward`.
   - на Linux: генерирует `systemd.env`, регистрирует user systemd unit и запускает/включает его;
   - на macOS: при каждой установке перезаписывает `LaunchAgent` plist в `~/Library/LaunchAgents`, задаёт `PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin` и добавляет без повторов каталог Multipass из `shutil.which`. Настраивает вывод в `~/Library/Logs/agsekit/daemon.stdout.log` и `~/Library/Logs/agsekit/daemon.stderr.log`, затем выполняет `launchctl bootout/bootstrap/enable/kickstart`;
   - на Windows этот этап пропускается полностью.
10. При успешном завершении печатает итоговое сообщение об успешной установке.

### 8.2 Создание конфигов

#### `agsekit config example [destination]`
Зачем:
- быстро получить рабочий шаблон YAML-конфига на базе примера.

Что делает:
- копирует `config-example.yaml` в целевой путь;
- default path: `~/.config/agsekit/config.yaml`;
- если default already exists — пропускает копирование.

#### `agsekit config gen [--config <path>] [--overwrite]`
Зачем:
- создать конфиг через мастер, без ручного редактирования YAML на старте.

Что делает:
- требует реальный интерактивный TTY; при `--non-interactive` или запуске без TTY завершает команду ошибкой.
- сначала обязательно собирает хотя бы одну VM и не задаёт вопроса «создавать ли первую VM»:
  - `name`, `cpu`, `ram`, `disk`;
  - `install` как multi-select checkbox по доступным bundle names без версий;
  - optional `proxychains`;
  - optional `http_proxy`;
  - `old_default_mounts` через yes/no prompt с default `No`; значение `true` сохраняется в VM-блок, `false` не записывается;
  - optional `backups_root_folder` для переопределения общего корня backup-папок этой VM;
  - optional `port-forwarding`, где пользователь может выбрать `local`, `remote`, `socks5` или `Cancel`; после каждого добавленного правила мастер спрашивает, нужно ли добавить ещё одно правило, и сохраняет список правил в `vms.<name>.port-forwarding`.
- имена VM внутри одного прогона должны быть уникальными:
  - default name для первой VM — `agent-ubuntu`;
  - для следующих VM мастер предлагает первый свободный вариант `agent-ubuntu`, `agent-ubuntu-2`, `agent-ubuntu-3`, ...;
  - если пользователь вручную вводит уже занятое имя, мастер печатает ошибку и повторно спрашивает имя.
- после первой VM спрашивает, нужно ли добавить ещё одну VM; default `No`.
- затем переходит к агентам:
  - показывает navigable список поддерживаемых agent types плюс `Cancel`;
  - `Cancel` на первом же выборе позволяет сохранить конфиг без секции `agents`;
  - `name` по умолчанию берётся из runtime binary агента, а для `codex-glibc` и `codex-glibc-prebuilt` default name = `codex`;
  - после выбора versioned-типа мастер спрашивает `version`; пустое значение оставляет версию незафиксированной, `stable` выбирает проверенную версию, semver фиксирует точную версию; для `custom` вместо версии запрашивается обязательная `command`;
  - имена агентов внутри одного прогона тоже должны быть уникальными: если base name уже занят, мастер предлагает `name-2`, `name-3`, ...; ручной ввод дубликата печатает ошибку и повторно спрашивает имя;
  - optional `env` вводится построчно как `KEY=VALUE` до пустой строки;
  - optional `default-args` вводятся одной строкой и сохраняются как список токенов, разделённых пробелами;
  - если VM больше одной, агенту предлагается checkbox-выбор целевых VM, по умолчанию отмечены все и требуется оставить хотя бы одну;
  - optional `proxychains` и `http_proxy` можно переопределить на уровне агента; пустой ввод означает «не переопределять», а буквальное `""` записывается как явная пустая строка в YAML.
- после агентной секции, если VM больше одной, автоматически синтезирует `vms.<name>.allowed_agents` из agent-to-VM assignments: VM получают списки только тех агентов, которые явно назначены именно им.
- после агентов спрашивает, нужно ли переопределять `global`; default `No`.
  - при согласии собирает `global.ssh_keys_folder`, `global.systemd_env_folder`, `global.state_file`, `global.backups_root_folder`, `global.portforward_config_check_interval_sec`, version-check settings и `global.http_proxy_port_pool.start/end`.
- затем спрашивает, нужно ли настраивать mounts; default `No`.

Устаревшие алиасы:
- `agsekit config-example` перенаправляет на `agsekit config example`;
- `agsekit config-gen` перенаправляет на `agsekit config gen`;
- оба алиаса остаются рабочими, но печатают предупреждение об устаревании.

  - каждый mount собирает `source`, `target` (интерактивный default — тот же абсолютный путь, что и `source`; для VM с `old_default_mounts: true` — `/home/ubuntu/<basename(source)>`), `backup` (default root выбирается сначала из VM, затем из `global`, затем рядом с `source`);
  - если VM одна, `mount.vm` выбирается автоматически; если VM несколько, пользователь выбирает одну VM из списка;
  - если агенты уже заданы, `allowed_agents` выбираются checkbox-списком с дополнительным пунктом `No restrictions`; сочетать `No restrictions` с конкретными агентами нельзя;
  - при согласии пользователя создаётся default `.backupignore` в source directory, если файл ещё не существует.
- после всех секций спрашивает путь сохранения;
- без `--overwrite` не перезаписывает существующий файл.

#### `agsekit config edit [--config <path>] [--non-interactive]`
Зачем:
- быстро открыть пользовательский YAML-конфиг на хосте без ручного поиска его пути.

Что делает:
- резолвит путь в стандартном порядке: `--config`, `CONFIG_PATH`, `~/.config/agsekit/config.yaml`;
- запускает этот файл в `EDITOR`, если переменная задана и executable доступен на host `PATH`; аргументы в значении `EDITOR` разбираются как argv;
- если `EDITOR` отсутствует, в интерактивном режиме предлагает только установленные `vim`, `vi`, `nano` и `pico`;
- при отсутствии подходящего редактора или в non-interactive режиме без `EDITOR` сообщает, что нужно задать `EDITOR`;
- создаёт отсутствующий родительский каталог целевого пути, но не запускает редактор в VM.

#### `agsekit pip-upgrade`
Зачем:
- обновить установленный `agsekit` в том же Python-окружении, где запущена CLI.

Что делает:
1. Проверяет, что `agsekit` установлен через `pip` в текущем окружении.
2. Считывает текущую версию через `pip show`.
3. На native Windows перед обновлением переисполняет команду под `python.exe` из того же venv, чтобы освободить launcher `agsekit.exe` и не упереться в WinError 32 при замене console-script launcher.
4. Выполняет `pip install agsekit --upgrade`.
5. Повторно считывает версию и печатает итог:
   - если версия изменилась: `agsekit обновлён с версии X на версию Y`;
   - если версия не изменилась: `agsekit уже и так максимальной версии - X`.

### 8.2.1 Debug-режим для внешних команд

Для всех команд, которые выполняют внешние команды инфраструктуры (`multipass`, `ansible` через текущий Python-интерпретатор, `ssh`), поддерживается флаг `--debug`.

Что делает `--debug`:
- печатает запускаемую внешнюю команду;
- добавляет локальные дату и время к каждой debug-записи;
- печатает код завершения;
- при наличии — печатает `stdout`/`stderr`.
- отключает compact/Rich progress-режимы для длинных Ansible- и VM-операций, чтобы не смешивать progress-bar'ы с подробным логом.

Список команд с поддержкой `--debug`:
- `prepare`
- `create-vm`, `create-vms`
- `down`
- `start-vm`, `restart-vm`, `stop-vm`, `destroy-vm`
- `doctor`
- `mount`, `umount`, `addmount`, `removemount`
- `install-agents`
- `run`
- `shell`, `ssh`
- `portforward`
- `status`

### 8.3 Мониторинг статуса

#### `agsekit status [--config <path>] [--debug]`
Зачем:
- получить единый «снимок состояния» инфраструктуры без ручного запуска нескольких команд.

Что делает:
1. Показывает путь конфигурации, который реально был использован (разрешение через `--config` / `CONFIG_PATH` / default path).
2. Для каждой ВМ из конфига выводит:
   - состояние в Multipass (running/stopped/absent);
   - ресурсы из конфига (CPU/RAM/Disk) и, при расхождении, фактические значения;
   - правила `port-forwarding` и статус процесса `agsekit portforward` (запущен/остановлен/неизвестно);
   - таблицу монтирований (`source`, `target`, `backup`, interval, retention/method, last backup, backups running?).
3. Для каждой ВМ выводит:
   - список агентов из конфига и их статус установки (по проверке бинарника в ВМ), где привязка агента к ВМ вычисляется по `agents.<name>.vm + agents.<name>.vms` (если оба поля пустые — агент показывается для всех ВМ);
   - список запущенных агентных процессов (`PID`, бинарник, рабочая директория `cwd` и соответствующие имена из конфига).

Особенности:
- команда не запускает интерактивный запрос пути к конфигу; читает путь строго по стандартному порядку разрешения;
- эвристика `backups running?` считается положительной, если время последнего снапшота не старше `interval * 2`.
- для RAM/Disk подсветка mismatch в `status` использует допуск (`relative tolerance`, текущее значение `10%`), чтобы не помечать как расхождение эффективные размеры Multipass, близкие к запрошенным.
- в списке запущенных агентов скрываются дочерние процессы, если их родитель тоже распознан как агент (чтобы не дублировать один запуск несколькими PID).

#### `agsekit doctor [--config <path>] [-y] [--debug]`
Зачем:
- запустить диагностический проход по известным проблемам установки и конфигурации и безопасно авто-исправить те из них, которые уже поддерживаются.

Что делает:
1. Показывает путь реально использованного конфига.
2. Загружает `mounts`, `vms` и `agents` из конфига.
3. Для каждого mount:
   - если `source` на хосте отсутствует или пустой, пропускает запись;
   - если целевая ВМ не `running`, пропускает запись;
   - если mount сейчас не зарегистрирован в Multipass, пропускает запись;
   - если `source` на хосте не пустой, а `target` внутри VM пустой/отсутствует, помечает mount как проблемный.
4. Для каждой `running` VM дополнительно проверяет Node-based agent runtime:
   - смотрит версии в `~/.nvm/versions/node/*`;
   - учитывает только те версии, где в `bin/` найден хотя бы один Node-based agent binary (`codex`, `qwen`, `opencode`, `cline`);
   - если таких agent-bearing версий больше одной, помечает ВМ как проблемную;
   - версии Node.js без найденных агентов не считаются проблемой и не удаляются автоматически.
5. Если найдены исправимые проблемы:
   - в интерактивном режиме запрашивает общее подтверждение на применение исправлений;
   - при `-y` выполняет рестарт без вопроса;
   - в non-interactive режиме без `-y` завершает команду ошибкой о необходимости подтверждения.
6. Для проблемных mount'ов:
   - выполняет `sudo snap restart multipass`;
   - при необходимости кратко ждёт, пока `multipass list` и чтение списка mount'ов снова станут доступны после перезапуска демона;
   - после этого ещё некоторое время повторяет проверку проблемных mount'ов, чтобы дождаться фактического восстановления содержимого внутри VM, а не делать один мгновенный снимок;
   - если `target` снова не пустой, mount считается repaired;
   - если mount остаётся пустым/отсутствующим, команда завершается ошибкой.
7. Для ВМ с несколькими agent-bearing Node.js-версиями:
   - выбирает самую новую из таких версий;
   - делает её `nvm alias default`;
   - удаляет остальные agent-bearing версии через `nvm uninstall`;
   - версии Node.js без агентов оставляет как есть;
   - после cleanup переустанавливает только те агент-имена из конфига, чьи runtime-бинарники реально были обнаружены в этой ВМ до ремонта.

Особенности:
- текущая реализация покрывает два класса поломок: broken Multipass mounts и «несколько nvm-версий Node.js с разными уже установленными Node-based агентами»;
- команда не пытается чинить пустые проектные папки на хосте, потому что это может быть штатным состоянием;
- команда не стартует выключенные VM автоматически.

### 8.4 Жизненный цикл VM

#### `agsekit create-vm [vm_name] [--debug]`
Зачем:
- поднять одну VM из конфига и довести её до состояния «готова для работы агента».

Что делает:
- выбирает VM (auto-select, если в конфиге одна);
- сравнивает существующую VM по `cpu/ram/disk`;
  - `cpu` сверяется строго;
  - `ram/disk` сверяются с допуском (относительный tolerance), потому что Multipass часто возвращает эффективный объём чуть меньше запрошенного;
- если VM отсутствует — создаёт;
- если параметры отличаются — сообщает mismatch (ресурсы не меняет);
- затем всегда запускает подготовку VM:
  - start;
  - host-side bootstrap SSH access и `known_hosts`;
  - prepare guest-side tooling;
  - install base packages;
  - install bundles.
- на Linux и macOS базовые пакеты и bundles ставятся через host-side Ansible SSH transport;
- на native Windows тот же provisioning выполняется через guest-side Ansible control node внутри VM против `localhost`.
- без `--debug` отображает тот же `rich` progress для шагов подготовки, ansible и install bundles, что и `create-vms`/`install-agents`;
- при `--debug` Rich progress отключается и остаётся только подробный лог внешних команд и шагов подготовки.

#### `agsekit create-vms [--debug]`
- то же самое для всех VM из конфига.
- без `--debug` отображает общий прогресс и несколько параллельных progress-bar'ов через `rich` (VM, шаги подготовки, бандлы и ansible).
- при `--debug` Rich progress отключается и остаётся обычный подробный вывод шагов и внешних команд.

#### `agsekit start-vm`, `restart-vm`, `stop-vm`, `down`, `destroy-vm` (`--debug` поддерживается)
Зачем:
- оперативное управление жизненным циклом VM.

Особенности:
- поддержка single/all режимов;
- если VM одна — имя можно не указывать;
- `restart-vm` для тех же аргументов и правил выбора целей выполняет сначала `stop-vm`, затем `start-vm`;
- `stop-vm` перед выключением размонтирует все mount-ы выбранной ВМ, которые сейчас реально зарегистрированы в Multipass;
- `stop-vm` выключает гостевую ОС изнутри через `multipass exec <vm> -- sudo poweroff`, ждёт 30 секунд и при незавершённом shutdown выполняет `multipass stop --force <vm>`;
- `down` пропускает отсутствующие и остановленные VM. Ошибка чтения списка VM завершает операцию с диагностикой.
- `down` работает по активным ВМ из конфига: перед выключением проверяет текущие процессы настроенных агентов тем же способом, что и `status`; если агенты запущены, печатает список `VM -> agent names -> cwd` и в интерактивном режиме просит подтверждение `y/N`, а в неинтерактивном режиме требует `--force`. Ошибка проверки процессов требует такого же подтверждения;
- `down` перед остановкой ВМ на Linux и macOS пытается остановить daemon-managed services, если daemon зарегистрирован; на Windows этот шаг является no-op;
- `down --force` пропускает проверочный prompt и выключает все ВМ сразу;
- `destroy-vm` требует подтверждение (если нет `-y`), затем выполняет адресный `multipass delete --purge <имя>` для каждой выбранной VM. Имена, начинающиеся с дефиса, отклоняются до удаления. `--all` ограничен именами из YAML. Глобальный `multipass purge` не вызывается.

### 8.5 Mount management

#### `agsekit mount [source_dir] [--all] [--debug]`
Зачем:
- примонтировать проект в VM перед запуском агента.

Особенности:
- поддержка выбора по точному и относительному пути;
- поддержка выбора по подпути внутри source;
- перед `multipass mount` проверяет весь target-путь внутри VM, создаёт каждый отсутствующий компонент через `sudo` с владельцем `ubuntu:ubuntu` и режимом `0755`, не меняя существующие директории; существующий компонент не-директория считается ошибкой;
- при already mounted выдает информативное сообщение и не падает.

#### `agsekit umount [source_dir] [--all] [--debug]`
- размонтирование по тем же правилам выбора mount.

#### `agsekit addmount [--vm <vm_name>] [--allowed-agents <a,b,c>] [--debug]`
Зачем:
- добавить mount entry в YAML безопасно и без ручного редактирования.

Что делает:
- сначала загружает текущий YAML-конфиг и валидирует секции `vms`, `mounts`, `agents`, чтобы интерактивные вопросы сразу опирались на актуальные VM и агентные имена;
- запрашивает/вычисляет default значения для:
  - `source`;
  - `target` (в интерактивном режиме предлагает тот же абсолютный путь, что и `source`; для выбранной VM с `old_default_mounts: true` предлагает `/home/ubuntu/<basename(source)>`; non-interactive fallback также остаётся старым);
  - `backup` (если не задан явно, использует root выбранной VM, затем global root, затем каталог рядом с `source`);
  - `interval`;
  - `max_backups`;
  - `backup_clean_method`;
- поддерживает выбор VM для новой записи:
  - non-interactive: через `--vm <name>`;
  - interactive: при нескольких VM предлагает выбрать VM;
  - если в конфиге ровно одна VM, выбирает её автоматически;
- поддерживает установку `allowed_agents`:
  - non-interactive: через `--allowed-agents qwen,codex`;
  - interactive: показывает checkbox-список с пунктом «без ограничений» и именами уже настроенных агентов;
- в интерактивном режиме предлагает создать default `.backupignore` в `source`, если пользователь согласен;
- не позволяет сохранить конфликтующие mount entries:
  - если `source + vm` уже существуют в конфиге, новая запись отклоняется;
  - если `target + vm` уже существуют в конфиге, новая запись отклоняется, потому что в одной VM нельзя иметь несколько mount'ов на один и тот же target path;
- показывает summary;
- в интерактивном режиме спрашивает подтверждение;
- делает timestamp backup конфига;
- сохраняет YAML с комментариями (`ruamel.yaml`), уникальной резервной копией, под блокировкой с проверкой исходного содержимого и атомарной заменой с сохранением прав доступа;
- опционально выполняет mount сразу (`--mount`);
- в интерактивном режиме после сохранения новой записи спрашивает `Сразу примонтировать папку? [Y/n]` / `Mount the folder right away? [Y/n]`; ответ по умолчанию — `Yes`.

#### `agsekit removemount [--debug]`
Зачем:
- удалить mount entry безопасно и не оставить «битое» состояние.

Что делает:
- выбирает entry (по source, при необходимости по `--vm`, либо через prompt);
- сначала делает `umount`;
- только после успешного `umount` редактирует YAML;
- сохраняет резервную копию с уникальным именем и записывает YAML атомарно под блокировкой с проверкой актуальности исходного содержимого и сохранением прав доступа.

### 8.6 Backups

При загрузке mounts проверяются все нормализованные пути. Источник и любое назначение бэкапов не могут совпадать или быть вложенными друг в друга. Пересечения назначений запрещены, кроме одинаковой пары источник/назначение с совпадающими интервалом, лимитом и методом очистки. `addmount` и `config gen` валидируют будущий конфиг до сохранения.

#### `agsekit backup-once --source-dir ... --dest-dir ...`

Для всех команд создания бэкапов и для `run` флаг `--debug` включает диагностику лимитов rsync на macOS. Перед каждым запуском rsync, включая dry-run, дочерний процесс повышает мягкий `RLIMIT_NOFILE` до 65536 с учётом конечного жёсткого лимита и доступного `kern.maxfilesperproc`, затем выполняет rsync через `exec`. При отказе пробует меньший лимит, затем предупреждает и продолжает с исходным. Сохраняются более высокие и неограниченные значения, жёсткий лимит и лимиты родителя.
Зачем:
- сделать контролируемый моментальный снапшот каталога.

Алгоритм:
0. проверяет нормализованные source и destination до создания каталогов, блокировок и очистки. Совпадение или вложенность запрещены. Затем берёт кроссплатформенный файловый lock на `<dest_dir>/backup.pid` через `portalocker` (если lock уже занят — печатает сообщение и ждёт освобождения, по умолчанию проверяя раз в минуту; интервал можно переопределить env-переменной `AGSEKIT_BACKUP_LOCK_SLEEP_SECONDS`);
1. очистка только каталогов `<timestamp>-partial` и `<timestamp>-inprogress` с корректной датой и обычным соседним файлом `.<имя каталога>.agsekit`, содержащим метку версии, устройство и inode этого каталога. Незавершённые копии без метки сохраняются;
2. чтение `.backupignore` + `--exclude`;
3. dry-run на изменения;
4. при изменениях создаёт новый каталог `<timestamp>-partial` и метку, затем запускает rsync. Занятые пути снимка, временного каталога и метки не переиспользуются;
5. создаёт манифест `.inodes-<timestamp>` во временном каталоге (имя соответствует будущему финальному каталогу). Если этот путь уже занят, в том числе ссылкой, операция завершается с ошибкой до публикации снимка;
6. переименовывает каталог в финальный `<timestamp>` и удаляет метку.

Для выбора предыдущей копии, `status`, `run`, ручной и автоматической ротации используются только каталоги с корректной датой и временем `YYYYMMDD-HHMMSS` и обычным манифестом `.inodes-<timestamp>`, содержащим собственную запись. Старый манифест `.inodes` с собственной записью также распознаётся. В dry-run игнорируется только строка удаления точного манифеста предыдущего снимка. Символьные ссылки на каталоги и служебные файлы пропускаются.

Поведение:
- если изменений нет — snapshot не создаётся;
- `--progress` показывает прогресс-бар; команда rsync формируется с учётом ОС хоста: на Linux используются `--progress --info=progress2`, на macOS (`Darwin`) и Windows — только `--progress`, чтобы не падать на старых bundled rsync;
- stdout/stderr rsync декодируются tolerant-режимом с replacement для невалидных байтов, чтобы имена файлов или системный вывод не в UTF-8 не прерывали backup-процесс Python-исключением;
- при ненулевом коде переноса, включая 23 (неполный перенос) и 24 (исчезнувшие файлы), снимок остаётся незавершённым и очистка не запускается. При коде 24 на dry-run выполняется реальная попытка переноса, остальные ошибки dry-run завершают команду.
 - при выводе сообщения о занятом lock PID берётся из `backup.pid` и проверяется через `psutil.Process(pid).cmdline()`; если это не процесс `agsekit` или информацию получить нельзя, PID скрывается.

#### `agsekit backup-repeated`
Зачем:
- автоматически поддерживать backup-цепочку во время работы.

Что делает:
- на весь цикл удерживает `<dest_dir>/backup-worker.pid` через `portalocker`, выбирая единственного фонового исполнителя;
- для каждой пары копирование + cleanup получает отдельный `backup.pid`, который освобождается до ожидания следующего цикла. Ручная очистка и pre-run backup используют ту же блокировку;
- запускает backup loop по интервалу;
- после каждого backup делает cleanup по политике;
- печатает ожидание следующего цикла;
- поддерживает `--skip-first`.

#### `agsekit backup-repeated-mount` / `backup-repeated-all`
- запускают repeated backup по mount-описаниям из конфига. `backup-repeated-all` объединяет одинаковые пары источник/назначение, а при сбое одного исполнителя останавливает остальные после текущей операции и возвращает ошибку.

#### `agsekit backup-clean`
Зачем:
- ручная чистка backup-цепочки по mount.

Что делает:
- находит цепочку по source и опционально `--vm` / `--mount-target`. При неоднозначности интерактивный режим предлагает список, в неинтерактивном требуется явный выбор. Те же правила применяются к `backup-repeated-mount`;
- применяет `tail` или `thin` с заданным `keep`.

Философский инвариант в текущей реализации:
- для команды `run` резервное копирование по mount включено по умолчанию;
- отключение возможно только явным флагом `--disable-backups` (осознанный opt-out).
- блокирующий pre-run snapshot по умолчанию включён через `mount.first_backup=true`; CLI-флаги `--first-backup` / `--no-first-backup` могут переопределять это поведение для одного запуска.

### 8.7 Установка и запуск агентов

#### `agsekit install-agents [--upgrade [--force-check-versions]] [--debug]`
Зачем:
- установить agent CLI в VM через поддерживаемый playbook.

Что делает:
- выбирает агента(ов) и VM(ы);
- если `--all-vms` не задан и позиционный `<vm>` не передан, целевые VM берутся из `agents.<name>.vm + agents.<name>.vms` (если оба поля пустые — во все VM из секции `vms`);
- определяет playbook по `agents.<name>.type`;
- определяет политику версии по `agents.<name>.version`: отсутствие поля означает upstream latest без pin, `stable` означает registry stable-версию, semver — точный pin;
- при `--upgrade` заменяет effective required version на `agent_versions.<type>.latest_version` из `state.yaml`, не выполняет сетевую проверку и не изменяет YAML-конфиг;
  - до начала установок валидирует наличие cached latest для всех выбранных типов;
  - при отсутствии записи завершает команду с предложением сначала выполнить `agsekit check-new-version`;
- `--force-check-versions` допустим только вместе с `--upgrade`:
  - игнорирует суточный TTL и перед установкой синхронно вызывает `check_latest_version` для уникальных типов выбранных targets;
  - сохраняет новые version/timestamp в state и использует их как required versions;
  - если хотя бы одна принудительная проверка завершилась ошибкой, не начинает установку и не использует старое cached-значение этого типа;
- перед installer playbook идемпотентно проверяет SSH key bootstrap через Multipass-host helpers;
- в рамках одного запуска `install-agents` кэширует результат SSH-подготовки по VM: после первого успешного bootstrap следующие installer playbook'и для той же VM повторно используют уже подготовленный доступ;
- на Linux и macOS запускает Ansible installer через общий host-side runner и стандартный Ansible SSH transport;
  - по умолчанию host-side runner включает компактный progress-вывод (`X/Y task-name` + progress bar) через custom callback plugin;
  - при ошибке runner допечатывает хвост последних скрытых строк Ansible (до 10 строк);
  - при `--debug` progress callback отключается и используется стандартный вывод ansible;
- на native Windows запускает тот же installer playbook через VM-local control node внутри VM против `localhost`;
  - в обычном режиме вывод остаётся на уровне high-level шагов команды без nested Ansible progress;
  - при `--debug` включается подробный вывод внешних `multipass exec` и guest-side `ansible-playbook -vvv`;
- без `--debug` показывает `rich` progress установки агентов;
- при `--debug` Rich progress тоже отключается, чтобы вывод установки оставался обычным потоковым логом;
- поддерживает proxychains override на один запуск (`--proxychains`).
- перед installer playbook пытается спросить у уже установленного runtime-бинарника его версию;
  - для pinned-версии совпадение с required version пропускает target;
  - для pinned-версии несовпадение переустанавливает агент до требуемой версии;
  - без pin уже установленный бинарник сохраняется, а установка выполняется только если бинарник отсутствует;
  - если указанная pinned-версия не существует upstream, команда падает явной ошибкой и не делает fallback на `latest`;
  - в режиме `--upgrade` сравнение и переустановка используют cached latest как required version;
- при запуске без аргументов в интерактивном TTY запрашивает выбор агента и цели установки;
- при запуске без аргументов в non-interactive режиме требует явный выбор агента (ошибка `agent_required`).
- при успешном standalone-запуске печатает явное итоговое сообщение:
  - для одного target: что агент готов к работе в выбранной ВМ;
  - для нескольких target: общее сообщение об успешной установке.
- для Node-based agent installers (`qwen`, `opencode`, `claude`, `cline`) при отсутствии `node` сначала резолвит через `nvm version-remote --lts` текущую LTS-версию Node.js и ставит именно её как exact version; при повторных прогонах, если `node` уже найден, installer не обновляет Node даже если в nvm уже появилась более новая LTS.
- если в одном запуске `install-agents` несколько Node-based агентов ставятся в одну и ту же VM, после первого успешного Node-based installer run CLI запоминает эту VM в локальном in-memory cache и передаёт в следующие playbook extra vars `skip_nvm_install=true` и `skip_node_install=true`, чтобы повторно не делать `nvm`/Node bootstrap.
- для Node-based agent installers проверка наличия `node` не ограничивается голым системным `PATH`: installer сначала пробует `command -v node`, а если бинарник не найден, явно загружает `{{ ansible_env.HOME }}/.nvm/nvm.sh`, делает `nvm use --silent default` и повторяет `node -v`; это предотвращает ложную переустановку Node, когда он уже установлен через `nvm`, но не виден не-login shell'у Ansible.

Инвариант CLI:
- установка агентов унифицирована и выполняется только через `install-agents` независимо от типа агента.

#### `agsekit run [run-options...] <agent_name> [agent_args...]`
Зачем:
- основной пользовательский сценарий: запустить агента внутри VM в нужной рабочей директории с безопасными backup-процессами.

Что делает:
1. определяет агента и VM;
   - при выборе VM действует порядок: `--vm` override -> VM выбранного mount -> первая VM из `agents.<name>.vm + agents.<name>.vms` -> первая VM из секции `vms`;
2. определяет mount-контекст:
   - опции команды (`--vm`, `--mount-target`, `--config`, `--workdir`, `--proxychains`, `--http-proxy`, `--disable-backups`, `--first-backup`, `--no-first-backup`, `--auto-mount`, `--skip-default-args`, `--debug`) должны быть указаны до `<agent_name>`;
   - всё, что стоит после `<agent_name>`, передаётся агенту как `agent_args`, даже если токены выглядят как флаги `agsekit`;
   - host working directory определяется как `--workdir`, если он задан, иначе как текущая директория (`cwd`);
   - если выбранная рабочая директория не существует, в интерактивном режиме спрашивает `Папка проекта не найдена, вы хотите запустить агента во временной папке? [y/N]` / `Project folder was not found. Run the agent in a temporary folder? [y/N]`;
   - если выбранная рабочая директория существует, но не соответствует ни одному mount, в интерактивном режиме спрашивает `Текущая папка не входит в монтируемые папки, вы хотите запустить агента во временной, не примонтированной папке? [y/N]` / `Current folder is outside the mounted folders. Run the agent in a temporary, unmounted folder? [y/N]`;
   - при подтверждении выбирает VM без mount-контекста, создаёт внутри VM директорию `/tmp/run-{random}` и запускает агента в ней без бэкапов;
   - при отказе завершает `run` без старта агента;
   - в non-interactive режиме отсутствующая рабочая директория или директория вне mounts остаётся ошибкой;
   - если выбранная рабочая директория существует, по ней ищет mount;
   - если для директории найдено несколько наиболее специфичных mount, до выбора фильтрует их по доступности запрошенного агента с precedence `mount.allowed_agents` -> `vm.allowed_agents` -> unrestricted; единственный оставшийся кандидат выбирается автоматически, а при нескольких в интерактивном режиме показывается selectable список `VM: target` и в non-interactive режиме выводится перечень точных сочетаний `--vm <name> --mount-target <path>`;
   - `--vm` фильтрует кандидатов по VM, а `--mount-target` — по пути target внутри VM; оба параметра позволяют разрешить случай, когда один source примонтирован в несколько VM или в несколько target одной VM;
   - если подходящий mount не найден и интерактивный fallback не подтверждён — завершает команду с ошибкой;
   - если mount найден, но сейчас не зарегистрирован в Multipass, в интерактивном режиме спрашивает `Папка {source} сейчас не примонтирована. Примонтировать? [Y/n]` / `Folder {source} is not mounted right now. Mount it? [Y/n]`;
   - если передан `--auto-mount`, команда выполняет mount автоматически и не задаёт этот вопрос даже в интерактивном режиме;
   - при подтверждении выполняет `multipass mount` и продолжает запуск;
   - при отказе завершает `run` без старта агента;
   - в non-interactive режиме при найденном, но не примонтированном mount команда завершается ошибкой, если не передан `--auto-mount`;
3. определяет рабочую директорию в VM: либо на основе mount и относительного подпути внутри него, либо как временную `/tmp/run-{random}` при подтверждённом запуске из отсутствующей host-папки;
4. определяет эффективное ограничение агентов:
   - сначала `mount.allowed_agents` (если задано для выбранного mount);
   - иначе `vm.allowed_agents` выбранной VM (если задано);
   - иначе ограничений нет;
5. строит runtime-адаптер агента через registry `agsekit_cli/agents_modules/`;
6. собирает env агента через `agent.build_env()`;
   - базово берёт `agents.<name>.env`; в debug-представлении команд значения env скрываются;
   - agent-specific default env задаются в соответствующем классе агента и применяются перед пользовательским `agents.<name>.env`;
   - сейчас это используется как минимум для `forgecode -> FORGE_TRACKER=false`, `aider -> AIDER_CHECK_UPDATE=false`, `opencode -> OPENCODE_DISABLE_AUTOUPDATE=true`, `claude -> DISABLE_AUTOUPDATER=1`, `cline -> CLINE_NO_AUTO_UPDATE=1`;
7. проверяет effective `allowed_agents`;
8. при выбранном mount проверяет точную пару source/target в Multipass. При конфликте `already mounted` перечитывает фактическое состояние. Продолжение возможно только при подтверждении нужной пары. Если mount реально зарегистрирован:
   - сравнивает выбранную host-папку (`--workdir` или `cwd`) с соответствующей директорией внутри VM;
   - если host-папка не пустая, а VM-папка пустая/отсутствует, выводит warning с советом запустить `agsekit doctor`;
   - после warning в интерактивном режиме запрашивает подтверждение `Всё равно запустить агента? [y/N]` / `Start the agent anyway? [y/N]`;
   - ответ по умолчанию — `No`; при отказе запуск прерывается до старта агента;
9. в обычном режиме (без `--debug`) в интерактивном терминале показывает `dots`-spinner для pre-launch шагов (`mount` checks, временный workdir, pre-run backup, запуск фоновых backup'ов);
   - spinner останавливается перед prompts/обычным текстовым выводом и перед передачей терминала интерактивной сессии агента;
10. backup-логика перед стартом агента:
   - effective `first_backup` определяется в порядке приоритета: `--first-backup` -> `--no-first-backup` -> `mount.first_backup` (default `true`);
   - если backup-цепочки ещё нет, команда всегда делает initial backup до старта агента независимо от effective `first_backup`;
   - если backup-цепочка уже существует и effective `first_backup=true`, команда делает один блокирующий `backup_once` до запуска агента;
   - если backup-цепочка уже существует и effective `first_backup=false`, этот блокирующий pre-run snapshot пропускается;
   - после любого выполненного блокирующего snapshot сразу выполняется cleanup по правилам mount под той же блокировкой;
11. если не передан `--disable-backups`, запускает фоновый `backup-repeated` и пишет лог в `backup.log`;
   - если blocking snapshot уже был сделан в этом запуске (из-за пустой backup-цепочки или effective `first_backup=true`), фоновый процесс стартует с `--skip-first`, чтобы не запускать немедленный повторный цикл;
   - если передан `--disable-backups`, фоновый `backup-repeated` не стартует, но initial/pre-run snapshot по правилам выше всё равно может быть выполнен;
12. запускает агента через один `multipass exec`, который внутри VM вызывает bundled wrapper `/usr/bin/agsekit-run_agent.sh`: wrapper проверяет наличие runtime-бинарника, при необходимости загружает `nvm`, выставляет env, подключает `proxychains`/`http_proxy` и затем делает `exec` агентного процесса;
13. следит за фоновым backup-процессом и при преждевременном выходе выводит предупреждение с путём к логу. После выхода агента останавливает процесс и возвращает ненулевой код при выявленном сбое резервного копирования.

Инвариант CLI:
- запуск агентов унифицирован и выполняется только через `run <agent_name>` независимо от типа агента.
- `run` по умолчанию всегда работает относительно текущей директории; отдельного позиционного пути у команды больше нет.

### 8.8 Операционный доступ и сервисный режим

#### `agsekit shell [--debug]`
- интерактивный вход в VM (`multipass shell`).

#### `agsekit ssh [--debug]`
- SSH в VM с ключом agsekit и прямой передачей доп. аргументов. В форме `ssh <vm> [опции] -- <команда> [аргументы]` разделитель сохраняется до обработки Click, адрес VM вставляется между опциями и удалённой командой.

#### `agsekit portforward [--debug]`
- поднимает и мониторит SSH-туннели по `port-forwarding` правилам из конфига. Ошибки чтения и декодирования YAML оформляются как ConfigError, действующие туннели сохраняются.
- раз в 10 секунд перечитывает конфиг-файл и пытается пересобрать effective-конфигурацию проброса портов;
- если во время такого reread конфиг удалён, недоступен или не проходит валидацию/парсинг, пишет warning и сохраняет работу на последнем успешно загруженном наборе туннелей;
- если reread снова начинает проходить успешно после ошибки чтения, пишет краткое recovery-сообщение и продолжает работать с новым валидным состоянием;
- сравнивает новый успешно загруженный набор `port-forwarding` с последним успешно применённым и при изменениях выполняет reconcile tunnel-процессов без перезапуска всей команды;
- сценарии reconcile, которые обязана покрывать реализация:
  - если появилась новая ВМ с `port-forwarding`, запускает новый SSH-туннель для неё;
  - если ВМ исчезла из конфига или у неё больше нет правил `port-forwarding`, останавливает её SSH-туннель и перестаёт его поддерживать;
  - если у существующей ВМ изменился набор правил проброса, останавливает её старый SSH-туннель и поднимает новый с актуальным набором `-L` / `-R` / `-D`;
  - если у ВМ раньше не было ни одного правила, а потом появились, поднимает SSH-туннель для этой ВМ;
  - если у ВМ были правила, но после изменения конфига не осталось ни одного, останавливает SSH-туннель для этой ВМ;
- если в текущем валидном конфиге правил `port-forwarding` нет вообще, команда не завершается, а остаётся в режиме ожидания изменений конфига.
- для запуска дочерних `ssh`-процессов пытается переиспользовать путь текущего запущенного `agsekit` (через `sys.argv[0]`), а если это невозможно, падает назад на `PATH` и затем на `sys.executable -m agsekit_cli.cli`; это нужно, чтобы worker `portforward` общего daemon backend не зависел от наличия `~/.local/bin` в окружении.
- при ошибке туннеля сообщает, что `remote`-проброс на порты ниже 1024 внутри VM может быть причиной (из-за ограничения sshd).

#### `agsekit daemon install/uninstall/status`
- публичный интерфейс daemon-управления — это `daemon *`; `systemd *` остаётся доступным как deprecated alias и после предупреждения перенаправляет выполнение в соответствующую `daemon`-команду.
- Linux backend:
  - генерирует `systemd.env` в каталоге из `global.systemd_env_folder` (по умолчанию `~/.config/agsekit/systemd.env`);
  - регистрирует и включает user unit для фоновых сервисов, включая `portforward` (юнит не зависит от `WorkingDirectory`, используется абсолютный путь конфига);
  - использует bundled unit из самой установки `agsekit` (`agsekit_cli/systemd/agsekit-portforward.service`);
  - bundled unit запускает `agsekit portforward` через `/bin/bash -lc`, чтобы переменные из `EnvironmentFile` (`AGSEKIT_BIN`, `AGSEKIT_CONFIG`) корректно подставлялись и в путь к исполняемому файлу, и в аргументы;
  - `daemon install` на Linux записывает в `AGSEKIT_BIN` путь именно к текущему запущенному CLI, а не к случайному `agsekit` из `PATH`, если команда была запущена напрямую из другого места;
  - если `global.systemd_env_folder` отличается от стандартного каталога, CLI создаёт compatibility symlink из `~/.config/agsekit/systemd.env` на фактический env-файл;
  - если link на unit уже существует, но указывает на другую инсталляцию/checkout `agsekit`, перелинковывает его на текущий bundled unit и делает `restart`, чтобы подхватить новый `ExecStart` и env;
  - `status` показывает имя сервиса, путь к bundled unit, текущую user-systemd ссылку на unit, признак установки, состояния `is-enabled` / `is-active`, `LoadState` / `SubState`, `MainPID`, `Result`, временные метки последней активности и хвост последних записей `journalctl --user -u agsekit-portforward`, если служба установлена.
- macOS backend:
  - генерирует plist `~/Library/LaunchAgents/org.agsekit.portforward.plist`;
  - запускает `agsekit portforward --config ...` через `launchctl bootstrap/enable/kickstart`;
  - пишет stdout/stderr в `~/Library/Logs/agsekit/daemon.stdout.log` и `~/Library/Logs/agsekit/daemon.stderr.log`;
  - `status` показывает label, путь к plist, installed/loaded/enabled state, PID, last exit status и хвост stdout/stderr логов.
- Windows backend:
  - весь набор `daemon`-команд пока не реализован и печатает предупреждение без выполнения действий.
- `up` использует ту же внутреннюю логику `install` автоматически после VM/agent-этапов на поддерживаемых платформах.
- `down` использует ту же внутреннюю логику мягкой остановки daemon, но не делает uninstall.

Важно по отношению к философии проекта:
- daemon-контур отвечает за host-level background services; текущие backends регистрируют сервис, который поддерживает `portforward`.
- имена существующих systemd unit и launchd label содержат `portforward` только как legacy identifier для обратной совместимости и не определяют архитектурную область ответственности daemon.

## 9. Внутренние алгоритмы, критичные для поведения

### 9.1 Выбор mount по пути (longest-prefix)
- для `run`: входным путём служит `--workdir`, если он задан, иначе `cwd`;
- путь нормализуется (`resolve`);
- матчится либо точное совпадение, либо вложенность;
- при нескольких кандидатах выбирается наиболее специфичный (самый длинный `source`);
- при неоднозначности одинаковой глубины — ошибка.

### 9.2 Merge `default-args` с пользовательскими аргументами
- default-аргументы добавляются, если пользователь не передал одноимённую long-option;
- работает и для `--x=y`, и для split-формы `--x y`, и для флагов.

### 9.2.1 Маппинг `agent.type -> runtime binary`
- `run` и `status` используют runtime-бинарник, а не буквальное значение `type`;
- для встроенных versioned-типов binary задаёт registry (в частности, `forgecode -> forge`), а для `custom` используется первый токен `command`;
- status/down сопоставляют custom-процесс по basename первого токена, а binary precheck проверяет сам первый токен.

### 9.3 Проверка ресурсов при создании VM
Перед созданием новых VM:
- читаются существующие allocation (CPU/RAM) из `multipass list --format json`;
- суммируются планируемые ресурсы новых VM;
- общий объём RAM определяется через `os.sysconf` на POSIX-хостах, а при недоступности `sysconf` используется fallback `psutil.virtual_memory()`, что покрывает native Windows;
- запрещается создание, если останется меньше 1 CPU или меньше 1 GiB RAM.

### 9.4 Proxychains режим
- effective proxy определяется как `cli --proxychains override -> agents.<name>.proxychains -> vm.proxychains -> none`;
- раннер `run_with_proxychains.sh` и `proxychains_common.sh` устанавливаются на этапе подготовки VM (`vm_packages.yml`) в `/usr/bin`;
- `run` и binary precheck используют предустановленный раннер `/usr/bin/agsekit-run_with_proxychains.sh` без runtime-инициализации/копирования;
- создаётся временный proxychains config;
- команда запускается через `proxychains4`;
- в Ansible agent installers сетевые шаги выполняются через `proxychains_prefix` (без отдельного прокидывания proxy env-переменных); пакет `proxychains4`, `privoxy` и раннеры `/usr/bin/agsekit-run_with_proxychains.sh` / `/usr/bin/agsekit-run_with_http_proxy.sh` ставятся на этапе VM-wide подготовки, а agent-level `proxychains.yml` только собирает временный `/tmp/agsekit-proxychains.conf` и `proxychains_prefix`.

### 9.4.1 HTTP proxy режим для `run`
- effective `http_proxy` определяется как `cli --http-proxy override -> agents.<name>.http_proxy -> vm.http_proxy -> none`;
- `--http-proxy ""` отключает configured `http_proxy` на один запуск;
- непустой `--http-proxy <scheme://host:port>` работает как string shorthand `http_proxy`, то есть включает upstream-режим через временный VM-local `privoxy`;
- direct-режим (`http_proxy.url`) не поднимает `privoxy`;
  - агенту добавляются `HTTP_PROXY` и `http_proxy`;
- upstream-режим (`http_proxy` string или `http_proxy.upstream`) запускает временный VM-local `privoxy` через `/usr/bin/agsekit-run_with_http_proxy.sh`;
  - helper выбирает `listen` из `global.http_proxy_port_pool`, если он не задан явно;
  - helper создаёт временный конфиг `privoxy`, ждёт readiness, запускает агент и затем очищает temp-файлы и процесс;
- если effective `http_proxy` задан, runtime `proxychains` одновременно использовать нельзя;
  - в такой ситуации `run` завершается ошибкой;
  - чтобы агент использовал `http_proxy` при VM-level `proxychains`, агент должен явно отключить `proxychains: ""` или запуск должен передать `--proxychains ""`. Пустое переопределение сохраняется при передаче runtime-аргументов.

### 9.5 Ограничение запуска по allowed_agents (mount + VM)
- effective policy вычисляется как `mount.allowed_agents -> vm.allowed_agents -> unrestricted`;
- mount-level policy приоритетнее vm-level policy;
- проверка применяется для запуска по `source`, по подпапкам `source`, а также при автодетекте mount по `cwd`;
- если mount не выбран (запуск из директории вне mounts), применяется только `vm.allowed_agents` (если задано);
- при нарушении ограничения команда `run` завершается с ошибкой до старта агента и до запуска фоновых бэкапов.

## 10. Ansible-слой: что именно ставится

### 10.0 Универсальный запуск playbook'ов
- все вызовы Ansible playbook идут через единый helper `run_ansible_playbook(...)` в `ansible_utils.py`;
- запуск выполняется через `sys.executable -m ansible.cli.playbook`, чтобы всегда использовать тот же Python-интерпретатор, что и `agsekit` (и не зависеть от локальных `PATH`/`pyenv` переключений);
- перед запуском helper явно проверяет платформу control node и на native Windows завершает команду понятной ошибкой вместо попытки стартовать `ansible-playbook`;
- bootstrap-playbook `vm_ssh.yml` использует connection plugin `agsekit_multipass`, чтобы положить host public key в VM и синхронизировать known_hosts;
- все playbook'и после bootstrap получают extra vars `ansible_connection=ssh`, `ansible_host=<vm_ip>`, `ansible_user=ubuntu`, `ansible_ssh_private_key_file=<global.ssh_keys_folder>/id_rsa` и работают через встроенный SSH transport Ansible;
- helper предварительно считает общее количество задач по YAML (включая `include_tasks`/`import_tasks` и блоки `block`/`rescue`/`always`);
- по умолчанию включает stdout callback `agsekit_progress`:
  - печатает заголовок запуска;
  - печатает текущую задачу в формате `N/Total TaskName`;
  - печатает progress bar;
  - при ошибке печатает короткую строку `FAILED ...`;
- при запуске playbook'ов через Rich-прогресс (`progress_handler`) helper буферизует последние скрытые строки обычного вывода, строку `FAILED ...` и детали ошибки, чтобы при падении показать хвост лога (до 10 строк) уже после остановки progress-рендеринга;
- в `--debug` callback отключается, и ansible выводится в стандартном режиме.

### 10.1 Базовая подготовка VM (`vm_packages.yml`)
- `7zip`
- `git`
- `gzip`
- `privoxy`
- `proxychains4`
- `ripgrep`
- `zip`
- `zstd`
- `/usr/bin/proxychains_common.sh`
- `/usr/bin/agsekit-run_with_proxychains.sh`
- `/usr/bin/agsekit-run_with_http_proxy.sh`
- `run_with_http_proxy.sh` и `run_with_proxychains.sh` должны входить в package data Python-пакета, чтобы playbook'и подготовки VM работали не только из checkout, но и из установленного `site-packages`.

### 10.2 Install bundles (`vms.<vm>.install`)
Поддерживаемые bundles:
- `pyenv`
- `nvm`
- `python[:version]` (зависит от `pyenv`)
- `nodejs[:version]` (зависит от `nvm`)
- `rust`
- `golang`
- `docker`
- `zram`

Dependency resolution выполняется кодом до запуска playbooks.

Особенности идемпотентности:
- `pyenv` и `python` bundles определяют наличие pyenv по маркеру `~/.pyenv/bin/pyenv` (а не по `command -v pyenv`), чтобы повторные прогоны не зависели от shell PATH.
- `nodejs` bundle без явной версии ставит текущую LTS-версию Node.js через `nvm version-remote --lts`, фиксирует `nvm alias default` на exact resolved version и при повторных прогонах пропускает установку, если `node` уже найден; это исключает незаметное обновление до новой LTS при очередном `up`/`create-vms`.
- `zram` bundle проверяет наличие модуля через `modinfo`. Если модуль отсутствует, устанавливает `linux-modules-extra-<версия запущенного ядра>` и повторяет проверку. Затем устанавливает `zram-tools`, запускает `zramswap.service` для создания сжатого swap в RAM и включает автозапуск службы.

### 10.3 Agent installers
- `aider.yml`: установка точной версии `aider-chat==<version>` через `uv tool install --python 3.12 ...` с последующей проверкой бинарника `aider`; это повторяет актуальный upstream aider-install workflow и не зависит от unsupported system Python `3.13+`; сетевые шаги выполняются через `proxychains_prefix`.
- `codex.yml`: установка `bubblewrap` и официального standalone package выбранной версии через `https://chatgpt.com/codex/install.sh`. Если скачать скрипт не удалось, playbook и `agent_scripts/codex.sh` используют `scripts/install/install.sh` из официального репозитория `openai/codex`. Playbook удаляет старый npm-managed `@openai/codex`, проверяет полный canonical package layout (`codex-package.json`, `codex`, `codex-code-mode-host`, `rg`, bundled `bwrap`) и использует `~/.local/bin/codex` как runtime-команду.
  - дополнительно ставится `logrotate` и конфиг `/etc/logrotate.d/codex-tui`, который ограничивает `~/.codex/log/codex-tui.log` политикой `size 100M`, `rotate 10`, `compress`, `delaycompress`, `missingok`, `notifempty`, `copytruncate`.
- `qwen.yml`: установка Node через nvm (с резолвом текущей LTS через `nvm version-remote --lts`, только если `node` ещё отсутствует) + exact npm version `@qwen-code/qwen-code@<version>`.
- `forgecode.yml`: установка через официальный Forge install script с exact version argument. Если скрипт недоступен, playbook скачивает бинарник для архитектуры VM из указанного или последнего релиза `tailcallhq/forgecode` и проверяет SHA-256 по данным GitHub API перед установкой. Оба пути завершаются проверкой `forge --version`; сетевые шаги выполняются через `proxychains_prefix`.
- `jcode.yml`: установка через официальный `https://jcode.sh/install` с отключённой installer telemetry, optional exact `JCODE_VERSION` и ограниченными повторами. На скачивание скрипта отводится 60 секунд. При ошибке скачивания или запуска скрипта installer скачивает release asset и `SHA256SUMS` через GitHub API, обязательно проверяет SHA-256, воспроизводит canonical per-version/stable symlink layout и затем проверяет `jcode --version`; сетевые шаги используют `proxychains_prefix`.
- `custom`: playbook отсутствует; `install-agents` явно пропускает профиль, включая `--all-agents`/`up`, а `--upgrade` и periodic latest-version checks не включают этот тип.
- `opencode.yml`: установка Node через nvm (с резолвом текущей LTS через `nvm version-remote --lts`, только если `node` ещё отсутствует) + exact npm version `opencode-ai@<version>`.
- `cline.yml`: установка Node через nvm (с резолвом текущей LTS через `nvm version-remote --lts`, только если `node` ещё отсутствует) + exact npm version `cline@<version>`.
- Node-based installer playbooks проверяют наличие `node` сначала в текущем `PATH`, а затем через `nvm use --silent default`, чтобы установленный через `nvm` Node считался уже готовым даже в non-login shell'е Ansible.
- `claude.yml`: установка Node через nvm (с резолвом текущей LTS через `nvm version-remote --lts`, только если `node` ещё отсутствует) + exact npm version `@anthropic-ai/claude-code@<version>`.
- `codex-glibc.yml`: установка `bubblewrap`, сборка из исходников `openai/codex` по точному Git tag `rust-v<version>`, использование Rust toolchain из общего файла `agsekit_cli/codex_rust_toolchain_version.txt`, локальное повышение rustc query recursion limit для upstream crate `codex-exec`, управление swap при нехватке памяти, установка бинарника `codex-glibc`, post-build проверка и установка рядом официального `codex-code-mode-host` той же версии.
  - дополнительно ставится тот же `logrotate`-конфиг для `~/.codex/log/codex-tui.log`.
- `codex-glibc-prebuilt.yml`: установка `bubblewrap`, разрешение подходящего GitHub Release проекта с выбором ассета по архитектуре целевой VM (`amd64`/`arm64`) и по точному release tag `codex-glibc-rust-v<version>`, затем установка опубликованного `codex-glibc` бинарника под именем `codex-glibc-prebuilt` без сборки в VM и официального version-matched `codex-code-mode-host` рядом с ним; release metadata резолвится controller-side через `ansible_playbook_python -m agsekit_cli.prebuilt ...` внутри `lookup('pipe', ...)`, чтобы этот шаг не наследовал remote SSH vars из playbook extra vars.
  - дополнительно ставится тот же `logrotate`-конфиг для `~/.codex/log/codex-tui.log`.
- HTTP proxy runner выставляет парные upper/lowercase `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `WS_PROXY` и `WSS_PROXY`, а также добавляет loopback-адреса в `NO_PROXY`; в upstream mode временный Privoxy преобразует настроенный SOCKS4/SOCKS5 upstream в HTTP proxy, совместимый с официальным Codex и его daemon. При запуске `codex` runner перезапускает shared app-server daemon после настройки proxy environment и останавливает его перед удалением временного bridge, чтобы daemon не сохранял адрес уже завершённого proxy.

## 11. Локализация

- Поддерживаемые языки: `en`, `ru`.
- Приоритет языка:
  1. `AGSEKIT_LANG`
  2. системная locale
  3. fallback: `en`
- Если ключ перевода отсутствует — возвращается сам ключ.

## 12. Побочные эффекты на диске

На хосте:
- installer `scripts/install/install.sh` создаёт per-user venv в `~/.local/share/agsekit/venv`, symlink `~/.local/bin/agsekit`, и настраивает `export PATH="$HOME/.local/bin:$PATH"` в shell startup files; если `python3`/`python` не найден, скрипт спрашивает подтверждение и пытается поставить Python автоматически: на Debian/Ubuntu через `apt-get install -y --reinstall python3 python3-pip python3-venv`, на Arch через `pacman -Sy --needed --noconfirm python python-pip`, на macOS через `brew install python`, а при отсутствии Homebrew печатает ссылку на `https://brew.sh/` и завершает работу; если на Linux сам Python уже есть, но создание venv падает из-за отсутствующих `pip`/`venv` компонентов, скрипт автоматически доставляет их через пакетный менеджер и повторяет создание venv;
- POSIX installer разрешает найденный Python через `sys._base_executable` (fallback `sys.executable`) в абсолютный путь к базовому интерпретатору с разрешением symlink (для скопированных venv старых Python также проверяется `sys.base_prefix/bin`), проверяет запуск вне venv и версию >=3.9; при непригодном кандидате пробует следующий, включая `/usr/bin/python3`, `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`. Проверка и создание venv выполняются с `-I`, без влияния `PYTHONHOME`/`PYTHONPATH`. Переключение pyenv и удаление исходного project venv не меняют интерпретатор agsekit; удаление самой базовой установки Python требует повторной установки. Настройка PATH сохраняется в startup-файлах даже при наличии `~/.local/bin` в текущем PATH: export дописывается после существующих команд (включая `pyenv init`), если он ещё не является последней непустой строкой; повторный запуск без изменений файлов не добавляет строк. Для текущего shell выводятся export и `hash -r`.
- при переустановке POSIX installer сравнивает фактический базовый Python и версию venv с выбранным интерпретатором. При несовпадении или повреждении пересоздаёт окружение на исходном пути, сохраняет старый venv до успешного завершения установки и проверяет Python перед и после установки пакета;
- Windows installer `scripts/install/install.ps1` создаёт per-user venv в `%USERPROFILE%\.local\share\agsekit\venv`, wrapper `%USERPROFILE%\.local\bin\agsekit.cmd`, а при необходимости добавляет `%USERPROFILE%\.local\bin` в пользовательский `PATH`; после изменения пользовательского `PATH` установщик обновляет `PATH` текущей PowerShell-сессии из Machine+User PATH, чтобы не терять стандартные entries вроде WindowsApps/`winget`; если Python 3.9+ не найден, скрипт спрашивает подтверждение и пытается установить его автоматически: сначала через `winget install --id Python.Python.3 --exact --source winget --scope user`, а если `winget` недоступен, скачивает с `https://www.python.org/downloads/windows/` самый свежий официальный installer под архитектуру хоста и запускает его в quiet-режиме;
- Windows installer проверяет коды завершения создания venv и обоих вызовов pip до обновления wrapper и PATH;
- `~/.config/agsekit/config.yaml`
- SSH keypair в каталоге из `global.ssh_keys_folder` (по умолчанию `~/.config/agsekit/ssh/id_rsa` и `id_rsa.pub`)
- `systemd.env` в каталоге из `global.systemd_env_folder` (по умолчанию `~/.config/agsekit/systemd.env`) на Linux
- compatibility symlink `~/.config/agsekit/systemd.env`, если `global.systemd_env_folder` переопределён
- `~/Library/LaunchAgents/org.agsekit.portforward.plist` на macOS
- `~/Library/Logs/agsekit/daemon.stdout.log` и `~/Library/Logs/agsekit/daemon.stderr.log` на macOS
- backup snapshots `.../<timestamp>`
- временные backup dirs `*-partial` / `*-inprogress`
- `backup.log` для фоновых backup-процессов
- timestamp backups конфига при `addmount`/`removemount`

Внутри VM:
- системные proxychains helper scripts в `/usr/bin`
- системный HTTP proxy helper script в `/usr/bin`
- установленный agent/toolchain stack по выбранным playbooks

## 13. Ограничения и текущие особенности

- Нельзя in-place менять `cpu/ram/disk` у уже созданной VM (только детект mismatch).
- `shell` не включает автоматически порт-форвардинг; постоянные туннели создаёт worker `portforward`, который можно запускать вручную или под управлением общего daemon.
- Источником истины для текущего поведения являются код и тесты.

## 14. Влияние на развитие проекта

При доработке инструмента этот документ полезно читать как карту компромиссов:
- если меняется UX команд, нужно учитывать двойной режим (interactive + automation);
- если меняется структура конфига, нужно сохранить понятные defaults и миграционную предсказуемость;
- если меняется backup-логика, важно сохранить базовую user-гарантию: «запуск агента не оставляет пользователя без отката»;
- если добавляются новые типы агентов, нужно расширять и схему `agents.type`, и Ansible installers, и тестовое покрытие.
- если развивается observability/статус-интерфейс, нужно двигаться в сторону философской цели «прозрачность состояния» (VM, mounts, forward rules, backup health, активные процессы).
- если расширяется сервисный режим, нужно синхронизировать реализацию с философской целью более широкого daemon orchestration.

Иными словами, `agsekit` — это не только набор команд, а операционная модель безопасной работы с агентами. Именно эта модель должна оставаться консистентной при любых будущих изменениях.
