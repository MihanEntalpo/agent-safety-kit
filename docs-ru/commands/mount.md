# Команды монтирования

## Содержание

- [`mount`](#mount)
- [`umount`](#umount)
- [`addmount`](#addmount)
- [`removemount`](#removemount)

## Команды

```bash
agsekit mount [SOURCE_DIR] [--all] [--config <path>] [--non-interactive] [--debug]
agsekit umount [SOURCE_DIR] [--all] [--config <path>] [--non-interactive] [--debug]
agsekit addmount [SOURCE_DIR] [TARGET_DIR] [BACKUP_DIR] [INTERVAL] [--vm <vm_name>] [--max-backups <count>] [--backup-clean-method tail|thin] [--mount] [--allowed-agents <a,b,c>] [-y] [--config <path>] [--non-interactive] [--debug]
agsekit removemount [SOURCE_DIR] [--vm <vm_name>] [-y] [--config <path>] [--non-interactive] [--debug]
```

Общие аргументы:

- `--config <path>` - путь к YAML-конфигу. Если не указан, используется `CONFIG_PATH` или `~/.config/agsekit/config.yaml`.
- `--non-interactive` - отключает интерактивные prompt'ы. Для `mount` и `umount` сейчас почти не влияет на поведение, но для `addmount` и `removemount` делает обязательными параметры, которые иначе можно было бы спросить.
- `--debug` - печатает выполняемые команды и диагностический вывод.

## `mount`

Монтирует хостовую директорию, указанную в конфигурации, в соответствующую VM.

Сигнатура:

```bash
agsekit mount [SOURCE_DIR] [--all] [--config <path>] [--non-interactive] [--debug]
```

Аргументы:

- `SOURCE_DIR` - путь к папке на хосте. Команда ищет подходящую запись `mounts[]` по `source`; можно указать сам `source` или подпапку внутри него.
- `--all` - примонтировать все записи из `mounts[]`.
- `--config <path>` - какой YAML-конфиг читать.
- `--non-interactive` - общий флаг CLI; у этой команды не добавляет отдельных prompt'ов.
- `--debug` - показать команды Multipass и отладочный вывод.

Правила выбора:

- `SOURCE_DIR` и `--all` нельзя указывать вместе.
- Если `SOURCE_DIR` не указан и в конфиге один mount, используется он.
- Если `SOURCE_DIR` не указан и mount'ов несколько, команда просит указать путь или `--all`.
- Если mount уже зарегистрирован в Multipass, команда пишет об этом и не падает.

Примеры:

```bash
agsekit mount /path/to/project
agsekit mount --all
```

## `umount`

Размонтирует настроенный mount из VM.

Сигнатура:

```bash
agsekit umount [SOURCE_DIR] [--all] [--config <path>] [--non-interactive] [--debug]
```

Аргументы:

- `SOURCE_DIR` - путь к папке на хосте. Команда ищет подходящую запись `mounts[]` по `source`; можно указать сам `source` или подпапку внутри него.
- `--all` - размонтировать все записи из `mounts[]`.
- `--config <path>` - какой YAML-конфиг читать.
- `--non-interactive` - общий флаг CLI; у этой команды не добавляет отдельных prompt'ов.
- `--debug` - показать команды Multipass и отладочный вывод.

Правила выбора такие же, как у `mount`: `SOURCE_DIR` и `--all` конфликтуют, один mount выбирается автоматически, при нескольких mount'ах нужен путь или `--all`.

Примеры:

```bash
agsekit umount /path/to/project
agsekit umount --all
```

## `addmount`

Добавляет mount entry в YAML-конфиг и при необходимости может сразу примонтировать его.

Имеет удобный интерактивный режим, можно выполнить просто как:
```shell
agsekit addmount [SOURCE_DIR]
```

Сигнатура:

```bash
agsekit addmount [SOURCE_DIR] [TARGET_DIR] [BACKUP_DIR] [INTERVAL] [--vm <vm_name>] [--max-backups <count>] [--backup-clean-method tail|thin] [--mount] [--allowed-agents <a,b,c>] [-y] [--config <path>] [--non-interactive] [--debug]
```

Позиционные аргументы:

- `SOURCE_DIR` - папка на хосте, которую нужно добавить в `mounts[].source`. В интерактивном режиме, если не указана, мастер спрашивает её явно. В non-interactive режиме обязательна.
- `TARGET_DIR` - путь внутри VM для `mounts[].target`. Если он не указан в интерактивном режиме, мастер предлагает неизменённый абсолютный путь `SOURCE_DIR`, либо `/home/ubuntu/<имя SOURCE_DIR>` для выбранной VM с `old_default_mounts: true`; в non-interactive режиме сохраняется старый fallback.
- `BACKUP_DIR` - папка на хосте для `mounts[].backup`. Если не указана, родитель берётся из `backups_root_folder` выбранной VM, затем из `global.backups_root_folder`, затем рядом с `SOURCE_DIR`; имя создаётся как `backups-<имя SOURCE_DIR>`.
- `INTERVAL` - значение `mounts[].interval`, интервал бэкапов в минутах. Если не указан, по умолчанию `5`; в интерактивном режиме спрашивается prompt.

Опции:

- `--vm <vm_name>` - значение `mounts[].vm`, VM для новой записи. Если в конфиге одна VM, она выбирается автоматически. Если VM несколько и флаг не указан, в интерактивном режиме будет prompt, а в non-interactive режиме будет выбрана первая VM из секции `vms`.
- `--max-backups <count>` - значение `mounts[].max_backups`, сколько снапшотов хранить. По умолчанию `100`; значение должно быть положительным.
- `--backup-clean-method tail|thin` - значение `mounts[].backup_clean_method`. По умолчанию `thin`.
- `--mount` - сразу выполнить `multipass mount` после сохранения записи.
- `--allowed-agents <a,b,c>` - записать `mounts[].allowed_agents`, список разрешённых агентов через запятую. Имена должны существовать в секции `agents`.
- `-y`, `--yes` - пропустить подтверждение перед изменением конфига. В non-interactive режиме нужен, иначе команда завершится ошибкой на этапе подтверждения.
- `--config <path>` - какой YAML-конфиг изменить.
- `--non-interactive` - отключить prompt'ы и использовать переданные/default значения.
- `--debug` - показать отладочный вывод.

Что записывается в конфиг:

- `source`
- `vm`
- `target`
- `backup`
- `interval`
- `max_backups`
- `backup_clean_method`
- `allowed_agents`, если он был задан или выбран интерактивно

Интерактивное поведение теперь намеренно похоже на шаг добавления mount в `config gen`:

- спрашиваются `source`, `target`, `backup`, целевая VM, `interval`, `max_backups` и `backup_clean_method`
- в качестве default `target` предлагается абсолютный путь `source` на хосте, поэтому нажатие Enter сохраняет внутри VM тот же путь к проекту; `vms.<name>.old_default_mounts: true` возвращает для выбранной VM вариант `/home/ubuntu/<имя source>`
- default `backup` предлагается с учётом `vms.<name>.backups_root_folder`, затем `global.backups_root_folder`, затем каталога рядом с `source`
- если агенты настроены, показывается checkbox-список с пунктом `Без ограничений` и именами доступных агентов
- предлагается создать дефолтный `.backupignore` в исходной директории

Перед записью команда показывает summary, проверяет, что такого `source + vm` ещё нет, дополнительно проверяет, что такая же комбинация `target + vm` не используется другой mount-записью, создаёт timestamp backup YAML-файла рядом с конфигом и сохраняет файл с сохранением комментариев.

Если `--mount` не передан, но команда работает интерактивно, после сохранения будет вопрос: `Сразу примонтировать папку? [Y/n]`. По умолчанию ответ yes.

Перед каждым `multipass mount` agsekit подготавливает target-путь внутри VM. Все отсутствующие компоненты пути создаются через `sudo` с владельцем и группой `ubuntu` и режимом `0755`; существующие директории и их владелец не изменяются. Если существующий компонент пути не является директорией, монтирование завершается ошибкой.

## `removemount`

Удаляет mount entry из конфига. CLI сначала пытается размонтировать mount и сохраняет конфиг без изменений, если размонтирование не удалось.

Сигнатура:

```bash
agsekit removemount [SOURCE_DIR] [--vm <vm_name>] [-y] [--config <path>] [--non-interactive] [--debug]
```

Аргументы:

- `SOURCE_DIR` - `mounts[].source`, который нужно удалить. Сравнение идёт по нормализованному абсолютному пути. В интерактивном режиме, если путь не указан, команда предложит выбрать mount из списка. В non-interactive режиме путь обязателен.
- `--vm <vm_name>` - уточнить VM, если есть несколько mount-записей с одинаковым `source`, но разными VM.
- `-y`, `--yes` - пропустить подтверждение перед удалением. В non-interactive режиме нужен, иначе команда завершится ошибкой на этапе подтверждения.
- `--config <path>` - какой YAML-конфиг изменить.
- `--non-interactive` - отключить prompt выбора mount и prompt подтверждения.
- `--debug` - показать команды Multipass и отладочный вывод.

Правила выбора:

- Если `SOURCE_DIR` найден ровно в одной записи, удаляется она.
- Если найдено несколько записей с тем же `SOURCE_DIR`, используйте `--vm <vm_name>`; в интерактивном режиме можно выбрать запись из списка.
- Если `SOURCE_DIR` не указан, интерактивный режим предложит выбор из всех mount'ов, non-interactive режим завершится ошибкой.

Порядок действий:

1. Команда показывает summary выбранного mount.
2. Если не передан `-y`, спрашивает подтверждение.
3. Сначала выполняет `umount` выбранного mount.
4. Только после успешного `umount` удаляет запись из YAML.
5. Перед сохранением создаёт timestamp backup конфига рядом с YAML-файлом.

## См. также

- [Конфигурация](../configuration.md)
- [Бэкапы](../backups.md)
- [run](run.md)

Команды `addmount` и `removemount` сохраняют уникальные резервные копии YAML с отметкой времени и атомарно заменяют конфиг с сохранением прав доступа. При обнаружении параллельного изменения после диалога требуется повторить команду. `addmount` проверяет итоговые пути бэкапов перед сохранением.
