# Practical How-To

This page collects short practical recipes that are useful in the early stage of use.

## Contents

- [Mounting Folders](#mounting-folders)
- [Self-Hosted OpenAI-Compatible API](#self-hosted-openai-compatible-api)
  - [LLM API over VPN on macOS](#llm-api-over-vpn-on-macos)
- [Running codex and claude-code with Access Restrictions](#running-codex-and-claude-code-with-access-restrictions)

## Mounting Folders

* Do not use folders whose names contain non-ASCII characters; this is a Multipass limitation.

## Self-Hosted OpenAI-Compatible API

If you have your own self-hosted LLM with an OpenAI API, configuring it in different agents is sometimes not very trivial.

Here are instructions for some of the supported agents (the list is updated).

Assume you have the following data (for example):

```
OPENAI_BASE_URL=http://127.0.0.1:8080/v1 - address of your vLLM inference server
OPENAI_API_KEY="my-very-secure-key"
OPENAI_MODEL="Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8"
```

### LLM API over VPN on macOS

macOS may leave traffic from a Multipass VM outside the VPN. If your Mac can reach the LLM server but the VM cannot, use a reverse SSH tunnel. The agent connects to a loopback port inside the VM and the Mac connects to the server through the VPN.

Connect the Mac to the VPN. In `config.yaml`, add this rule to the agent's VM under `port-forwarding`. Replace `agents-ubuntu` with your VM name and `10.42.0.15:8000` with the server address and port reachable from your Mac.

```yaml
vms:
  agents-ubuntu:
    port-forwarding:
      - type: remote
        host-addr: 10.42.0.15:8000
        vm-addr: 127.0.0.1:8080
```

With the VM running, run `agsekit daemon install` on the Mac if you haven't installed the daemon yet. The daemon maintains the tunnel and reloads the rules when the configuration changes. Check its status with `agsekit daemon status`.

For an HTTP API, set the agent's base URL to `http://127.0.0.1:8080/v1` as in the examples below. To test the tunnel, run `curl -i http://127.0.0.1:8080/v1/models` inside the VM. An HTTP 401 response means the server is reachable and requires authentication.

### Qwen

Parameters can be passed through env variables.

1. Change the agsekit configuration by setting env variables:

```yaml
...
agents:
...
  qwen:
    type: qwen
    env:
      OPENAI_API_KEY: "my-very-secure-key"
      OPENAI_BASE_URL: "http://127.0.0.1:8080/v1"
      OPENAI_MODEL: "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8"
...
```

2. After that, run qwen, and it will ask which API to use: cloud or local. Select local, and the connection data will be filled in from env.

```shell
agsekit run qwen
```

### Cline

Parameters can be passed with a special command.

1. Suppose you have an agsekit configuration with a cline agent:

```yaml
...
agents:
...
  cline:
    type: cline
```

2. Run the command:

```shell
agsekit run cline auth -p openai -k "my-very-secure-key" -m "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8" -b "http://127.0.0.1:8080/v1"
```

After that, run:

```shell
agsekit run cline
```

and the setup will already be done.

### ForgeCode

1. Set env variables in the agsekit config:

```yaml
...
agents:
...
  forgecode:
    type: forgecode
    env:
      OPENAI_API_KEY: "my-very-secure-key"
      OPENAI_URL: "http://127.0.0.1:8080/v1"
```

2. Run the agent:

```shell
agsekit run forgecode
```

3. On first launch, the provider selection window will open.

Select OpenAI Compatible.

All other data will be pulled from env variables, and the model variant (if you have several of them) can be selected with a separate command.

### Aider

1. Configure env variables and arguments in the agsekit config:

```yaml
...
agents:
...
  aider:
    type: aider
    proxychains: ""
    env:
      OPENAI_API_KEY: "my-very-secure-key"
      OPENAI_API_BASE: "http://127.0.0.1:8080/v1"
    default-args:
      - "--model"
      - "openai/Qwen/Qwen3-Coder-30B-A3B-Instruct"
      - "--no-gitignore"

```

Note that before the name of your model in `--model`, you need to add the "openai/" prefix. It is responsible for determining the "provider type".

2. Run the agent:

```shell
agsekit run aider
```

### Other Agents

... In development ...

- [Supported agents](agents.md)
- [run](commands/run.md)

## Running codex and claude-code with Access Restrictions

Suppose you do not have access to the OpenAI and Anthropic APIs, which prevents you from using codex/claude-code.

At the same time, suppose you have SSH access to some server on the internet/at home, from which access to those APIs is not restricted.

What can you do?

**1. Configure a permanent socks-proxy**

If you use Linux/macOS, you can use autossh to configure permanent forwarding of a socks5-proxy port.

Write a script like this:

```shell
#!/bin/bash

# your host for ssh connection
SSH_USER_HOST="user@remove-vps-host.com"
# Path to private key for ssh
PRIV_KEY="/home/user/.ssh/id_rsa"
# Port on which the socks-proxy will listen
LISTEN="127.0.01:8087"

killall autossh

nohup autossh -M 10984 -N -o "PubkeyAuthentication=yes" -o "PasswordAuthentication=no" -i /"$PRIV_KEY" -o "BatchMode=yes" -o "ConnectTimeout=10" \
    $SSH_USER_HOST -D $LISTEN &
```

Put it in `~/autossh.sh`, make it executable, and add it to system autostart in any convenient way.

**2. Configure port forwarding and the proxy bridge**

In the agsekit configuration:

```shell
vms:
  agents-ubuntu:
    ...
    port-forwarding:
      - type: remote
        # The connection will be forwarded to this host port
        host-addr: 127.0.0.1:8087
        # when connecting to this VM port
        vm-addr: 127.0.0.1:8087

agents:
  codex:
    type: codex
    # Convert the forwarded host SOCKS5 proxy to the HTTP proxy used by official Codex
    http_proxy: socks5://127.0.0.1:8087

  claude:
    type: claude
    # Start a temporary Privoxy on a free port and forward traffic to the host SOCKS5 proxy
    http_proxy: socks5://127.0.0.1:8087
```

On Linux and macOS you can install the background daemon with `agsekit daemon install`; it manages background services, including port forwarding. On Linux this uses `systemd`; on macOS it uses `launchd`.

On Windows you can run `agsekit portforward` in a separate terminal, and port forwarding will be maintained while that terminal is alive.

**3. Run the agent**

After port forwarding is active, run the agent as usual from the mounted project folder:

```shell
agsekit run codex
```

or:

```shell
agsekit run claude
```

## See Also

- [Networking and proxies](networking.md)
- [Networking commands](commands/networking.md)
- [daemon](commands/daemon.md)
- [systemd](commands/systemd.md)
