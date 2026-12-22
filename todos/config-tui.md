# Implement a full-featured TUI configuration editor for agsekit

## 1. Objective

Implement a full-screen, interactive, entity-oriented configuration editor for agsekit using the Textual framework.

The editor must allow users to create and modify complete agsekit configurations without manually editing YAML or knowing its structure.

The editor must not replace YAML as the source of truth, introduce a separate configuration format, or duplicate existing configuration semantics.

The implementation should be designed as a standalone configuration editor that can later become part of a larger agsekit TUI management application.

## 2. Preliminary investigation

Before implementing the feature, inspect:

- `README.md`, `SPEC.md`, and `changelog.md`;
- existing configuration models, loading, normalization, and validation;
- existing CLI commands and interactive command selection;
- `config gen`, `config example`, and `config edit`;
- `addmount` and `removemount`;
- agent type registry;
- software bundle registry and dependency resolution;
- localization infrastructure;
- existing YAML round-trip editing and configuration backup mechanisms;
- project dependencies and supported Python versions;
- existing unit and integration tests.

Treat the actual implementation and tests as authoritative if documentation is outdated.

Reuse existing functionality wherever possible. Do not introduce alternative configuration semantics or independent registries.

## 3. CLI integration

Introduce a new command:

```bash
agsekit config tui
```

Support explicit configuration paths:

```bash
agsekit config tui --config /path/to/config.yaml
```

Use the existing configuration path resolution mechanism:

1. Explicit `--config`.
2. `CONFIG_PATH` environment variable.
3. Default configuration path.

Behavior:

- If the configuration exists, open it for editing.
- If the configuration does not exist, offer to create a new configuration.
- Do not create or modify any configuration file until the user explicitly saves it.
- Reject execution without an interactive terminal or with `--non-interactive`, using a clear localized error message.
- Add the new command to the existing interactive command selection menu.

Preserve the behavior of all existing commands, including:

```bash
agsekit config gen
agsekit config example
agsekit config edit
agsekit addmount
agsekit removemount
```

Do not deprecate or replace them as part of this task.

## 4. TUI framework and compatibility

Use Textual:

https://textual.textualize.io/

Verify dependency compatibility with the project's supported Python versions and operating systems before selecting a Textual version.

The editor must support:

- Linux;
- macOS;
- native Windows;
- SSH terminal sessions;
- keyboard-only navigation;
- mouse interaction where supported by the terminal;
- terminal resizing;
- Unicode and Cyrillic input;
- English and Russian localization.

Do not introduce dependencies on a graphical desktop environment, browser, Node.js, or external terminal applications.

Use Textual's built-in widgets and layout mechanisms wherever practical.

## 5. Main interface

Implement a two-panel, full-screen interface.

Conceptual layout:

```text
┌──────────────────────────────────────────────────────────────────────────┐
│ AGSEKIT / Configuration Editor                                Modified * │
│ ~/.config/agsekit/config.yaml                                            │
├───────────────────────┬──────────────────────────────────────────────────┤
│ Configuration         │ VM: agents-work                                  │
│                       │                                                  │
│ Global                │ General | Software | Network | Access            │
│                       │ ──────────────────────────────────────────────── │
│ ▼ Virtual machines    │                                                  │
│   agents-work         │ Name:     [agents-work                         ] │
│   agents-home         │ CPU:      [4                                   ] │
│                       │ RAM:      [8                 ] [G]               │
│ ▼ Agents              │ Disk:     [40                ] [G]               │
│   codex-work          │                                                  │
│   codex-home          │ Related agents: codex-work, jcode                │
│   jcode               │ Related mounts: backend, frontend                │
│                       │                                                  │
│ ▼ Mounts              │                                                  │
│   backend             │                                                  │
│   frontend            │                                                  │
│                       │                                                  │
│ + Add object          │                                                  │
├───────────────────────┴──────────────────────────────────────────────────┤
│ Configuration valid                                  2 unsaved changes │
├──────────────────────────────────────────────────────────────────────────┤
│ F1 Help  F2 Save  F3 Diff  F4 Add  F5 Duplicate  F8 Delete  F10 Exit      │
└──────────────────────────────────────────────────────────────────────────┘
```

The exact visual layout may be adjusted to fit Textual widgets and terminal constraints.

### 5.1 Header

Display:

- application name;
- resolved configuration file path;
- whether the configuration is new;
- whether unsaved changes exist.

### 5.2 Navigation panel

Display a hierarchical tree containing:

- Global;
- Virtual machines;
- Agents;
- Mounts.

VM, agent, and mount objects must be generated dynamically from the current configuration.

Allow expanding and collapsing sections.

Selecting an object opens its corresponding editor in the main panel.

Selecting a collection should display a collection overview with available operations.

### 5.3 Main editor panel

Display a form corresponding to the selected entity.

Group complex forms into tabs or logically separated sections.

Provide scrolling for forms that do not fit the available terminal height.

Preserve pending form edits when switching between objects and tabs.

### 5.4 Status bar

Display:

- configuration validation status;
- number of validation errors and warnings;
- unsaved changes indicator;
- contextual help or operation status.

### 5.5 Keyboard navigation

Provide consistent keyboard shortcuts.

Suggested bindings:

| Key | Action |
|---|---|
| F1 | Help |
| F2 | Save |
| F3 | Review changes / diff |
| F4 | Add entity |
| F5 | Duplicate entity |
| F6 | Rename entity |
| F8 | Delete entity |
| F10 | Exit |
| Tab / Shift+Tab | Change focus |
| Enter | Activate selected item |
| Esc | Cancel or close current dialog |
| Ctrl+S | Alternative save shortcut |

Adjust bindings where necessary to avoid conflicts with Textual widgets or common terminals.

All essential operations must be accessible without a mouse. Also provide visible controls or an action menu for operations triggered by keyboard shortcuts.

## 6. Entity management

Support the following operations where applicable:

- create;
- inspect;
- edit;
- duplicate;
- rename;
- delete.

Global configuration is a singleton and does not require duplication or renaming.

VM and agent names must be unique within their corresponding collections.

Mounts must retain their existing YAML representation. Do not introduce artificial persistent mount IDs or names solely for the TUI.

Use meaningful mount labels derived from source path, VM, and target path. Multiple mounts with the same source must remain distinguishable.

Duplicating an object must create an independent copy, not shared mutable state or an unintended YAML alias.

## 7. Global configuration editor

Provide editing support for all currently supported global configuration fields.

Group them logically.

### Paths

- `ssh_keys_folder`;
- `systemd_env_folder`;
- `state_file`;
- `backups_root_folder`.

### Background services

- `portforward_config_check_interval_sec`.

### Version checking

- `check_new_version`;
- `check_new_version_interval_sec`.

### HTTP proxy

- `http_proxy_port_pool.start`;
- `http_proxy_port_pool.end`.

Support resetting optional fields to their default behavior by removing the corresponding explicit YAML value where appropriate.

Do not expose generated `state.yaml` contents as editable configuration.

## 8. Virtual machine editor

### 8.1 General

Support:

- VM name;
- CPU;
- RAM;
- disk;
- `old_default_mounts`;
- `backups_root_folder`.

Use appropriate input widgets for numeric values and resource sizes.

Display effective defaults where applicable.

### 8.2 Software bundles

Provide a multi-select editor for supported software bundles.

Obtain available bundles from the existing registry or implementation.

Support version-qualified bundles wherever supported by agsekit, for example:

```yaml
install:
  - python:3.12
  - nodejs:22
  - docker
  - zram
```

Do not silently remove version information when editing existing bundle entries.

Use the existing bundle dependency resolution mechanism. Display automatically resolved dependencies where practical.

Removing a bundle from configuration must not uninstall software from an existing VM.

### 8.3 Networking

Support editing:

- `proxychains`;
- `http_proxy`;
- `port-forwarding`.

HTTP proxy configuration must support all existing representations and modes:

- disabled or unset;
- direct HTTP proxy;
- upstream proxy through the temporary proxy helper;
- optional listen address.

Use mode-specific fields instead of requiring users to construct YAML mappings manually.

### 8.4 Access

Provide an agent multi-selection widget for `allowed_agents`.

Clearly distinguish:

- no explicit restriction;
- explicit restriction to selected agents;
- other supported states defined by the current configuration implementation.

Do not assume that an absent field and an explicitly empty list have equivalent semantics.

### 8.5 Cloud-init

Provide a multiline YAML editor for `cloud-init`.

Validate the contents as YAML and ensure that the resulting value matches the expected configuration type.

Do not execute cloud-init content during editing or validation.

### 8.6 Related entities

Display agents and mounts related to the selected VM.

Where practical, selecting a related object should navigate to its editor.

Distinguish agent-to-VM bindings from agent access restrictions. These mechanisms have different semantics and must not be conflated.

## 9. Agent editor

### 9.1 General

Support:

- agent profile name;
- agent type;
- version policy;
- custom command where applicable.

Populate supported agent types dynamically from the existing agent registry.

For versioned agent types, provide the following choices:

- Latest / unpinned;
- Stable;
- Exact version.

Use the actual existing version policy semantics.

For `custom` agents:

- expose the required `command` field;
- support both existing command representations;
- hide or disable version configuration;
- do not treat the profile as an installable agent.

Changing an agent type must not silently discard incompatible configuration fields. Show a confirmation or validation error where appropriate.

### 9.2 VM bindings

Provide multi-selection of configured VMs.

Support the existing semantics of `vm` and `vms`, including the behavior where an agent without explicit VM bindings is associated with all configured VMs.

Do not rewrite an existing representation merely because an equivalent representation is more convenient for the TUI.

Clearly distinguish:

- all VMs, including subsequently added VMs;
- an explicit selection of currently configured VMs.

### 9.3 Environment variables

Implement a reusable key-value table editor for `env`.

Support:

- adding variables;
- editing names and values;
- deleting variables;
- detecting duplicate keys;
- multiline or long values where supported;
- masked display of potentially sensitive values;
- explicit reveal and hide operations.

Example:

```text
┌──────────────────────────┬──────────────────────────────────────┐
│ Variable                 │ Value                                │
├──────────────────────────┼──────────────────────────────────────┤
│ OPENAI_BASE_URL          │ http://192.168.1.10:8000/v1           │
│ OPENAI_API_KEY           │ ********************                 │
│ RUST_LOG                 │ warn                                 │
└──────────────────────────┴──────────────────────────────────────┘

[Add] [Edit] [Reveal] [Delete]
```

Mask potentially sensitive values by default, including common API key, token, password, credential, and secret variable names.

Prefer conservative masking. Allow explicit reveal when necessary.

Do not modify actual stored values as a consequence of masking.

Do not send configuration values to external services or expose secrets in logs, exceptions, telemetry, or debug output.

The editor is not expected to implement secret storage or encryption.

### 9.4 Default arguments

Implement an ordered list editor for `default-args`.

Support:

- adding arguments;
- editing arguments;
- deleting arguments;
- moving arguments up and down.

Preserve argument boundaries exactly.

Do not join arguments into an ordinary whitespace-separated string and subsequently split them, as this could corrupt arguments containing spaces or quotes.

### 9.5 Networking

Support:

- `proxychains`;
- `http_proxy`.

Represent inheritance and explicit overrides correctly.

For example:

```text
Proxychains

(*) Inherit from VM
( ) Explicitly disabled
( ) Custom proxy

Effective configuration:
  agents-work: socks5://192.168.1.10:1080
  agents-home: disabled
```

For agents associated with multiple VMs, display effective proxy settings separately for each applicable VM.

Use existing proxy resolution and validation logic.

Detect configurations that would cause incompatible effective `proxychains` and `http_proxy` settings at runtime. Surface these conflicts without introducing stricter configuration validation rules than the existing implementation.

## 10. Mount editor

Provide editing support for:

### General

- `source`;
- `target`;
- `vm`.

### Backups

- `backup`;
- `interval`;
- `max_backups`;
- `backup_clean_method`;
- `first_backup`.

### Access

- `allowed_agents`.

Use host-side directory selection and path autocompletion where practical.

Preserve the distinction between host filesystem paths and guest Linux paths, particularly on native Windows.

Do not apply Windows path normalization to VM-side target paths.

Display automatically calculated target and backup paths using existing agsekit semantics.

Distinguish between:

- default behavior of the configuration loader;
- suggested values used when creating mounts interactively;
- explicitly configured values.

Do not accidentally change an existing mount's effective target or backup destination when opening or saving it.

Display the effective agent access policy, including inheritance from the corresponding VM.

Detect mount conflicts using existing rules and implementation.

Creating, editing, or deleting a mount in the editor must not directly mount or unmount directories.

Do not create `.backupignore` files implicitly while editing configuration.

## 11. Port forwarding editor

Provide a dedicated table editor within the VM networking section.

Support all existing forwarding rule types:

- local;
- remote;
- socks5.

Display fields appropriate for the selected rule type.

Support:

- adding rules;
- editing rules;
- deleting rules;
- duplicating rules.

Reuse the existing port forwarding configuration model and validation.

Display a human-readable explanation of forwarding direction.

For example:

```text
Local forwarding:
Host 127.0.0.1:8080 → VM 127.0.0.1:8000

Remote forwarding:
VM 127.0.0.1:9000 → Host 127.0.0.1:9000
```

Where applicable, warn about potentially unintended non-loopback listener addresses or conflicting forwarding rules.

Do not start SSH tunnels or modify daemon state from the editor.

## 12. Inheritance and effective configuration

This is an essential feature, not an optional enhancement.

The editor must distinguish, wherever applicable:

- absent YAML fields;
- explicit values;
- explicit null values;
- explicit empty values;
- inherited values;
- built-in defaults.

Only distinguish states that exist in the actual configuration semantics.

For optional and inherited fields, display the effective value and its source.

For example:

```text
Backup directory:

Mode: Inherited from VM
Effective: /mnt/backups/backups-backend
Source: vms.agents-work.backups_root_folder
```

Or:

```text
First backup:

Value: Enabled
Source: Built-in default
```

Provide a reset-to-default or inherit operation for applicable fields.

Do not populate every optional YAML field with its normalized default value during saving.

Reuse existing effective configuration resolution functions. If these functions are currently embedded in CLI commands, extract reusable pure functions where appropriate without changing existing behavior.

## 13. Referential integrity

Implement configuration-aware operations for renaming and deleting entities.

### 13.1 VM renaming

When renaming a VM configuration entry, update references in:

- `mounts[].vm`;
- `agents.<name>.vm`;
- `agents.<name>.vms`;
- any additional references discovered in the current implementation.

Preserve collection order.

Display affected objects before confirmation.

Renaming a configuration entry must not rename, recreate, or delete an actual Multipass VM.

Warn that the resulting configuration may refer to a different actual VM.

### 13.2 Agent renaming

When renaming an agent profile, update corresponding references in:

- VM-level `allowed_agents`;
- mount-level `allowed_agents`;
- any additional references discovered in the current implementation.

Do not change the agent type or installed runtime binary as a consequence of renaming a profile.

### 13.3 Entity deletion

Before deleting a referenced entity, display its dependencies.

Require explicit handling of affected references.

Where appropriate, provide options to:

- cancel;
- remove specific references;
- reassign dependent entities;
- delete selected dependent configuration objects.

Never silently broaden access restrictions.

In particular, deleting the last entry from an agent allowlist or VM binding must not accidentally transform a restricted configuration into an unrestricted one.

Also consider implicit references, including mounts that use the first configured VM and agent profiles associated with all VMs.

Do not automatically delete physical VMs, installed agents, mounted directories, project files, or backup directories.

## 14. Configuration document model

Introduce a reusable configuration editing layer independent of Textual.

It must support:

- loading a YAML document;
- creating a new document;
- maintaining an editable draft;
- entity CRUD operations;
- reference updates;
- validation;
- effective configuration inspection;
- change tracking;
- diff generation;
- safe persistence.

The editable document must retain the original YAML representation wherever practical.

Use existing `ruamel.yaml` round-trip functionality or consolidate existing round-trip editing code into a reusable implementation.

Preserve:

- comments;
- collection ordering;
- unknown or extension fields accepted by the existing loader;
- scalar representations where practical;
- untouched configuration sections;
- distinctions between missing and explicitly configured values.

Do not use normalized runtime dataclasses as the sole source for YAML serialization.

Maintain separate representations for:

1. The editable YAML document.
2. The validated and normalized runtime configuration.

Use normalized configuration for validation and effective value calculation, not for unconditional reconstruction of the original YAML document.

Opening and saving a configuration without changes must not rewrite the file.

## 15. Validation

Reuse the existing agsekit configuration validation mechanisms.

Do not implement a second independent configuration validator in the TUI.

Provide two levels of feedback.

### Field-level validation

Display immediately where practical:

- invalid numbers;
- malformed URLs;
- duplicate names;
- invalid resource sizes;
- invalid field values.

### Full configuration validation

Validate the complete draft:

- after relevant entity changes;
- before showing final save confirmation;
- immediately before writing the configuration file.

Allow temporarily invalid intermediate drafts so that users can edit interdependent objects.

Do not allow saving configurations rejected by the existing configuration validator.

Display validation errors with:

- affected entity;
- YAML field path;
- human-readable explanation.

Allow navigating from a validation error to its corresponding entity or field where practical.

Distinguish actual validation errors from advisory warnings.

Missing host directories, unavailable Multipass instances, or other environment-dependent conditions must not automatically prevent saving unless required by existing configuration semantics.

### Invalid existing configurations

An existing syntactically valid YAML configuration that fails semantic validation should be editable so that users can repair it.

If the existing YAML cannot be parsed safely, display a clear error and provide guidance to use `agsekit config edit`.

Never silently replace an invalid existing configuration with an empty configuration.

## 16. Change management

All edits must initially affect only an in-memory draft.

Support:

- tracking unsaved changes;
- reverting the entire draft;
- discarding changes;
- reviewing changes before saving;
- continuing editing after cancelling a save.

When exiting with unsaved changes, show a dialog:

```text
The configuration contains unsaved changes.

[Save and exit] [Discard changes] [Continue editing]
```

Switching entities or tabs must not lose pending edits.

For the initial implementation, full multi-step undo/redo is optional. Do not introduce a complex command-history framework solely for this feature.

## 17. Configuration diff

Provide a dedicated diff screen accessible through F3 or the corresponding action.

Display a unified diff between the original YAML document and the current draft.

Use distinct colors for added and removed lines.

Example:

```diff
 vms:
   agents-work:
-    cpu: 2
-    ram: 4G
+    cpu: 4
+    ram: 8G
     disk: 40G
     install:
       - python
       - docker
+      - zram
```

Provide scrolling for large configurations.

Mask sensitive values in the diff by default.

If a sensitive value changes, indicate that the value has changed even if both representations are masked.

Allow explicit reveal of sensitive values.

The diff presentation must not modify the actual YAML document.

## 18. Safe persistence

Configuration saving must be implemented in the reusable editing layer, not directly inside TUI widgets.

Required save procedure:

1. Commit pending form edits into the draft.
2. Validate the complete draft.
3. Serialize the resulting YAML.
4. Acquire a cross-platform configuration file lock.
5. Check whether the original file has been modified externally since it was loaded or last saved.
6. Create a timestamped backup of the previous configuration using existing backup conventions.
7. Write the new YAML to a temporary file in the same filesystem.
8. Atomically replace the destination file.
9. Release the lock.
10. Update the editor's baseline and clear the dirty state.

Reuse existing locking and atomic writing utilities where possible.

Ensure that other agsekit commands which modify configuration cooperate with the same locking mechanism. Refactor their persistence layer if necessary, while preserving their CLI behavior.

Preserve existing file permissions and ownership where applicable and supported.

Temporary files and backups must not expose configuration secrets through less restrictive permissions.

Handle write failures without losing either the original configuration or the in-memory draft.

### Concurrent modification

If the configuration was modified externally while the editor was open, do not silently overwrite it.

Display an explicit conflict dialog with options to:

- cancel saving and continue editing;
- reload the current file after confirming that local changes will be discarded;
- explicitly overwrite the external version after confirmation.

Do not implement automatic three-way YAML merging in the initial version.

## 19. Configuration editing versus infrastructure management

The TUI must be a configuration editor, not an infrastructure orchestration tool.

It must not directly execute:

- `prepare`;
- `up`;
- `create-vm`;
- `update-vm`;
- `destroy-vm`;
- `install-agents`;
- `mount`;
- `umount`;
- backup operations;
- daemon lifecycle operations.

The editor must be usable without Multipass installed and without access to any running VM.

Configuration inspection and editing must not require network access.

Do not fetch upstream agent versions merely to populate editor controls. Use existing locally available metadata where appropriate.

After saving, optionally display a summary of configuration changes and suggested CLI actions.

Examples:

| Configuration change | Suggested action |
|---|---|
| Added VM | `agsekit create-vm` |
| Changed VM CPU or RAM | `agsekit update-vm` |
| Added software bundles | `agsekit create-vm` |
| Added installable agent profile | `agsekit install-agents` |
| Added mount | `agsekit mount` |
| Changed agent environment | Effective on the next agent launch |
| Changed forwarding rules | Running portforward worker may reload them automatically |
| Removed mount | Existing active mount may require explicit cleanup |
| Removed VM configuration | Existing physical VM remains unchanged |

Do not automatically execute these actions.

Account for the fact that saving configuration can indirectly affect existing background services that already monitor the YAML file, especially port forwarding.

Display an appropriate warning before saving changes that may trigger automatic tunnel reconciliation.

## 20. Architecture

Separate configuration editing logic from presentation.

Suggested module structure:

```text
agsekit_cli/
├── config.py
├── config_editor/
│   ├── __init__.py
│   ├── document.py
│   ├── operations.py
│   ├── schema.py
│   ├── validation.py
│   └── persistence.py
├── tui/
│   ├── __init__.py
│   ├── app.py
│   ├── styles.tcss
│   ├── screens/
│   │   ├── editor.py
│   │   ├── diff.py
│   │   ├── help.py
│   │   └── dialogs.py
│   ├── forms/
│   │   ├── global_config.py
│   │   ├── vm.py
│   │   ├── agent.py
│   │   ├── mount.py
│   │   └── port_forwarding.py
│   └── widgets/
│       ├── path_input.py
│       ├── inherited_value.py
│       ├── key_value_table.py
│       ├── list_editor.py
│       ├── resource_size.py
│       └── entity_selector.py
└── commands/
    └── config_tui.py
```

This structure is illustrative. Adapt it to existing project conventions and avoid unnecessary abstraction or excessive module fragmentation.

The intended dependency direction is:

```text
Textual TUI
     │
     ▼
Configuration editing service
     │
     ├── Existing configuration validation
     ├── Existing agent and bundle registries
     ├── Existing effective value resolution
     └── Safe YAML persistence
              │
              ▼
          config.yaml
```

The configuration editing service must not depend on Textual.

It must be independently testable and reusable by future interfaces, including:

- existing interactive configuration wizard;
- CLI configuration management commands;
- a future WebUI;
- a future full-featured agsekit control center.

Do not rewrite unrelated CLI components as part of this task.

Avoid introducing Textual initialization or other expensive UI imports into ordinary non-TUI command execution.

Ensure that all required Textual stylesheets and other resources are included in the installed Python package.

## 21. Configuration schema evolution

Design the editor to be maintainable when new configuration fields, agent types, or software bundles are introduced.

Where practical, use declarative field descriptors containing:

- YAML field name;
- localized label;
- localized description;
- widget type;
- required or optional status;
- applicable value constraints;
- default or inheritance behavior;
- visibility conditions.

Use specialized forms for complex configuration structures rather than attempting to generate the entire interface automatically from a generic schema.

Do not introduce a second authoritative configuration schema.

Defaults, validation constraints, supported values, and inheritance semantics must originate from the existing configuration implementation wherever possible.

A newly registered agent type or software bundle should not require modifying a hardcoded TUI selection list.

## 22. Localization

Integrate with existing agsekit localization.

Support English and Russian for:

- labels;
- buttons;
- dialogs;
- help screens;
- validation messages;
- tooltips;
- status messages.

Respect existing language selection rules.

Do not translate YAML field names, agent type identifiers, environment variable names, bundle identifiers, or CLI arguments.

Field help should explain relevant configuration behavior, particularly defaults, inheritance, access restrictions, proxy modes, and backup settings.

## 23. Testing

Implement comprehensive automated tests.

### 23.1 Configuration editing service tests

Cover:

- loading existing configurations;
- creating new configurations;
- entity creation, editing, duplication, renaming, and deletion;
- reference updates;
- implicit VM references;
- collection ordering;
- agent bindings;
- allowlist semantics;
- optional and inherited fields;
- effective configuration values;
- YAML comments and unknown fields preservation;
- no-op editing;
- configuration diff generation;
- validation failures;
- external modification detection;
- concurrent saves;
- backup creation;
- atomic writing;
- write failure recovery.

Include regression tests ensuring that editing or saving unrelated fields does not change the effective configuration of untouched entities.

### 23.2 Security-sensitive regression tests

Explicitly cover:

- deleting the last allowed agent;
- deleting the last explicitly assigned VM;
- deleting or reordering the first configured VM;
- agent-level proxy inheritance;
- explicitly disabled proxies;
- preservation of backup destinations;
- secret masking in tables and diffs;
- absence of sensitive values in ordinary logs and error messages;
- preservation of configuration file permissions.

### 23.3 Textual tests

Use Textual's built-in testing facilities, including `App.run_test()` and `Pilot`, where appropriate.

Test:

- initial application startup;
- opening existing configuration;
- creating configuration from scratch;
- navigation between sections;
- editing all major entity types;
- adding and deleting entities;
- keyboard shortcuts;
- validation feedback;
- diff screen;
- save operation;
- cancel operation;
- exit confirmation;
- persistence of pending edits when navigating;
- small terminal sizes and resizing;
- English and Russian interfaces;
- Unicode input.

### 23.4 CLI integration tests

Cover:

- command registration;
- explicit `--config`;
- `CONFIG_PATH`;
- default configuration path;
- missing configuration;
- invalid YAML;
- non-interactive execution;
- integration with the existing interactive command selection menu.

Ensure that the editor does not invoke Multipass, SSH, Ansible, agent installers, or network requests during ordinary configuration editing.

### 23.5 Existing test suite

Run the existing test suite.

Do not introduce regressions in configuration loading, configuration generation, mount management, agent execution, provisioning, or background services.

Use mocks and temporary files for editor tests. Actual VM creation must not be required.

## 24. Documentation

Update relevant documentation, including English and Russian versions.

At minimum:

- README files;
- configuration documentation;
- CLI command reference;
- getting-started documentation;
- architecture documentation where relevant;
- `SPEC.md`;
- `changelog.md`.

Document:

- how to launch the TUI;
- supported operations;
- keyboard shortcuts;
- configuration creation and editing;
- defaults and inheritance;
- validation;
- diff preview;
- safe saving and configuration backups;
- handling concurrent modifications;
- the distinction between editing configuration and applying infrastructure changes.

Add appropriate documentation links from the main documentation index.

Do not change the release version unless required by the project's existing development workflow.

## 25. Out of scope

Do not implement the following features as part of this task:

- general infrastructure management dashboard;
- live VM status monitoring;
- agent process monitoring;
- tmux session management;
- browser-based terminal access;
- WebUI;
- automatic infrastructure reconciliation;
- automatic installation or removal of agents;
- automatic provisioning;
- graphical entity relationship visualization;
- secret storage or encryption;
- automatic three-way configuration merging;
- advanced undo/redo history.

The architecture should allow these features to be implemented later without rewriting the configuration editing layer.

## 26. Acceptance criteria

The implementation is complete when:

1. `agsekit config tui` launches a functional full-screen configuration editor.
2. A complete working agsekit configuration can be created from scratch without manually editing YAML.
3. Existing configurations can be edited without losing unrelated fields or comments.
4. All currently supported configuration sections and fields are editable.
5. VM and agent references remain consistent after supported rename and delete operations.
6. Default, inherited, and explicitly configured values retain their existing semantics.
7. Validation errors are visible and prevent invalid configurations from being saved.
8. Changes can be reviewed, saved, or discarded.
9. Saving is atomic, backed up, and protected against concurrent modification.
10. Sensitive configuration values are masked appropriately.
11. The editor works independently of Multipass and network availability.
12. Existing CLI functionality remains backward compatible.
13. Automated tests cover the new functionality and relevant regression scenarios.
14. English and Russian documentation and localization are updated.
15. The configuration editing layer can be reused independently of Textual.

## 27. Implementation workflow

Perform the work in the following order:

1. Inspect the current codebase and configuration semantics.
2. Identify reusable configuration validation, persistence, and registry functionality.
3. Implement and test the independent configuration editing layer.
4. Implement the Textual application and navigation.
5. Implement entity forms and reusable widgets.
6. Implement validation feedback, dependency handling, and effective value display.
7. Implement diff preview, safe persistence, and conflict handling.
8. Integrate the command with the existing CLI.
9. Complete localization and documentation.
10. Run automated tests and resolve discovered regressions.

Do not stop after producing a plan, skeleton, interface mockup, or partially functional prototype. Implement the complete feature.

At completion, provide a report containing:

- implemented functionality;
- architectural decisions;
- major files added or modified;
- dependency changes;
- tests executed and their results;
- known limitations;
- platform-specific issues;
- deviations from these requirements and their rationale.


