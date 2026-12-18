---
name: docker-containers
description: >
  Create, run, exec, copy files, compose, build, and query containers with the Docker
  CLI and Docker Compose v2 (docker compose plugin), plus the Docker Engine HTTP API
  (v1.57 on Engine 29.10.x). Covers persistent agent sandboxes, named volumes, localhost
  port publish, BuildKit builds, Hub/GHCR push, and socket-based API calls. Use when the
  host runs Docker Engine (Linux daemon, Docker Desktop on macOS/Windows). Prefer podman
  on rootless Linux when the user or host policy favors Podman over dockerd. Prefer
  wsl-containers when on Windows without Docker Desktop and the workload is wslc-only.
version: 1.0.0
author: Tim Sonner
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Docker, containers, compose, BuildKit, devops, OCI, Engine-API]
    related_skills: [podman, wsl-containers, agent-workstation-drive, proxmox-system-administration]
prerequisites:
  commands: [docker]
---

# Docker containers

Manage OCI workloads with **Docker Engine** via the **`docker` CLI**, **`docker compose`**
(Compose v2 plugin), and optionally the **Engine HTTP API** on the daemon socket.

Docker Engine is a **separate runtime** from Podman and from Microsoft **`wslc`**. Commands
you run against `docker` talk to **dockerd** (or Docker Desktop's embedded engine). They do
not list or control Podman containers or WSL session UVM containers unless those stacks also
use the same dockerd (unusual).

## When to use

- Spin up a **persistent sandbox** (`sleep infinity` / long-lived service) for an agent
- `docker exec`, `docker cp`, logs, inspect, stop/rm lifecycle
- **Compose stacks** with `docker compose up -d`
- **Build and push** images (BuildKit, `.dockerignore`, Docker Hub, GHCR)
- Script against **`/var/run/docker.sock`** (or `npipe://` on Windows) with API **v1.57**
- User says Docker, docker compose, dockerd, or Docker Desktop

**Don't use for:**

- Windows **without** Docker Desktop when the user wants **`wslc` only** -> **`wsl-containers`**
- Host policy or user preference for **rootless Podman** on Linux -> **`podman`**
- Full **VMs** (other kernel, GPU passthrough) -> hypervisor skills (e.g. **`proxmox-system-administration`**)

## Preconditions and version check

```bash
docker version
docker info
docker compose version
```

Confirm **client and server** both report a sensible Engine release. On a typical **29.10.x**
daemon, negotiated API is **1.57** (minimum supported API on modern engines is **1.40**).

```bash
# Client/daemon API lines (negotiated unless overridden)
docker version --format 'Client API: {{.Client.APIVersion}}  Server API: {{.Server.APIVersion}}'
docker version --format 'Server: {{.Server.Version}}'
```

**Docker Compose v2** is the **`docker compose`** subcommand (CLI plugin). The standalone
**`docker-compose` v1** binary is deprecated; do not document v1 as the default path.

Override **`DOCKER_API_VERSION`** only when debugging version mismatch; normal workflows rely
on negotiation.

**Linux socket:** `/var/run/docker.sock` (group `docker` or root). **macOS/Windows:**
Docker Desktop exposes the socket inside the Linux VM or via named pipe; CLI handles transport.

**Rootless Docker** (Linux): daemon runs in user namespace; bind mounts and low ports behave
like rootless Podman (prefer high host ports, watch UID/GID on volumes).

Done when `docker info` succeeds, `docker compose version` prints a v2 plugin version, and
you know whether the daemon is rootful or rootless.

## Operating rules

1. **Least privilege** -- run as non-root user inside the image when possible (`--user`,
   or image `USER`). Avoid **`--privileged`** unless the user explicitly requests it and the
   reason is stated.
2. **Name every container** -- `docker run --name ...`. Avoid anonymous long-lived containers.
3. **Publish to localhost by default** -- `127.0.0.1:HOST:CONTAINER` (not `0.0.0.0`) unless
   the user needs LAN exposure; say so before wide bind.
4. **Persist data** in **named volumes** or explicit **bind mounts**, not the container
   writable layer, for anything that must survive recreate.
5. **Never confuse engines** -- `docker ps` vs `podman ps` vs `wslc list`; use the CLI that
   matches how the workload was created.
6. **No global prune without approval** -- do not run `docker system prune -a --volumes`
   unless the user explicitly wants that scope of deletion.
7. **Secrets** -- env files with restricted permissions; do not bake long-lived tokens into
   image layers.

## Core workflow

### 0) Discover

```bash
docker ps -a --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}\t{{.Ports}}'
docker images
docker volume ls
docker network ls
docker info
```

Done when names, ports, and volumes won't collide with new work.

### 1) Persistent agent sandbox

Pattern: detached container, data volume, idle keep-alive.

```bash
docker volume create agent-debian-data

docker run -d \
  --name agent-debian \
  --restart unless-stopped \
  -v agent-debian-data:/data \
  debian:bookworm-slim \
  sleep infinity
```

Other distros: `ubuntu:24.04`, `alpine:3.21`, etc. Add `-p 127.0.0.1:8080:80` when a
service port is needed.

Bind mount instead of named volume:

```bash
docker run -d --name agent-lab \
  -v "$PWD/workspace:/data" \
  ubuntu:24.04 sleep infinity
```

Watch **UID/GID** on bind mounts: files created in the container may be owned by root or
mapped user.

Done when `docker ps` shows `Up` and `docker exec agent-debian test -d /data` succeeds.

### 2) Exec (non-interactive and shells)

```bash
docker exec agent-debian apt-get update
docker exec agent-debian bash -lc 'cd /data && tar tf archive.tar.gz | head'
docker exec -it agent-debian bash
docker logs -f --tail 200 agent-debian
```

**Quoting:** complex shell belongs **inside** the container. Prefer writing a script:

```bash
docker exec agent-debian bash -lc 'cat > /tmp/job.sh' <<'EOF'
set -euo pipefail
cd /data
./run.sh
EOF
docker exec agent-debian bash /tmp/job.sh
```

Or `docker cp` a script then execute. Avoid nested host/container quote bugs.

Done when exit code and output are captured.

### 3) Copy files (`docker cp` and tar)

```bash
docker cp ./local-file.txt agent-debian:/data/
docker cp agent-debian:/data/result.json ./result.json
```

Tar stream (API `/archive` is the same class of operation):

```bash
docker exec agent-debian tar -C /data -cf - . | tar -xf - -C ./out
tar -cf - ./in | docker exec -i agent-debian tar -C /data -xf -
```

### 4) Lifecycle

```bash
docker stop agent-debian
docker start agent-debian
docker restart agent-debian
docker rm agent-debian              # stopped first unless -f
docker rm -f agent-debian
docker rmi IMAGE:TAG
```

Tear down one named service (containers only):

```bash
docker stop SERVICE 2>/dev/null; docker rm -f SERVICE
```

Remove a named volume only when data may be discarded:

```bash
docker volume rm agent-debian-data
```

### 5) Inspect and debug

```bash
docker inspect agent-debian --format '{{.State.Status}} {{.RestartCount}}'
docker inspect agent-debian --format '{{json .NetworkSettings.Ports}}'
docker events --filter container=agent-debian --since 10m
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/ || true
```

## Docker Compose v2

From a directory with `compose.yaml` or `docker-compose.yml`:

```bash
docker compose up -d
docker compose ps
docker compose logs -f
docker compose exec SERVICE CMD
docker compose down
docker compose down -v   # removes volumes -- only if user wants data gone
```

Use **`docker compose`**, not legacy **`docker-compose`** v1, unless the environment truly
has only v1 (then say so and prefer upgrading the plugin).

Done when `docker compose ps` matches the requested up or down state.

## Build and BuildKit

BuildKit is on by default on current Docker (`DOCKER_BUILDKIT=1` rarely needed).

```bash
docker build -t myapp:local .
docker build -t myapp:local -f Dockerfile.multi --target runtime .
```

Maintain a **`.dockerignore`** to shrink context and avoid leaking secrets.

**Tag and push:**

```bash
docker tag myapp:local docker.io/USER/myapp:tag
docker login
docker push docker.io/USER/myapp:tag

docker tag myapp:local ghcr.io/USER/myrepo:tag
echo "$CR_PAT" | docker login ghcr.io -u USER --password-stdin
docker push ghcr.io/USER/myrepo:tag
```

GHCR often requires **lowercase** repository paths. Use a classic or fine-grained PAT with
package write scope as appropriate for the registry.

Multi-stage: final stage should contain only runtime artifacts; build cache lives in
BuildKit layer cache (not a substitute for volume persistence).

## Docker Engine HTTP API (v1.57)

Direct HTTP against the daemon is useful when the CLI is awkward or for tight automation.
Base URL over Unix socket:

```bash
export DOCKER_SOCK=/var/run/docker.sock

curl -sS --unix-socket "$DOCKER_SOCK" http://localhost/v1.57/version | head -c 2000
curl -sS --unix-socket "$DOCKER_SOCK" http://localhost/v1.57/containers/json
curl -sS --unix-socket "$DOCKER_SOCK" \
  'http://localhost/v1.57/containers/json?filters={"label":["com.example.role=agent"]}'
```

**v1.56+ filters:** container list accepts **`annotation`** filter keys in addition to
**`label`**.

**Create and start:**

```bash
# Minimal create body is image-specific; always set Image, HostConfig, ExposedPorts as needed.
curl -sS --unix-socket "$DOCKER_SOCK" \
  -H 'Content-Type: application/json' \
  -X POST http://localhost/v1.57/containers/create?name=demo \
  -d '{"Image":"alpine:3.21","Cmd":["sleep","infinity"],"HostConfig":{"Binds":["demo-vol:/data"]}}'

curl -sS --unix-socket "$DOCKER_SOCK" -X POST http://localhost/v1.57/containers/demo/start
```

**v1.56 `HostConfig.Umask`:** optional on create to set default umask for processes in the
container (when supported by daemon version).

**Exec:**

```bash
# POST /containers/{id}/exec with AttachStdin/out/err, then POST /exec/{id}/start
```

**Stop and archive:**

```bash
curl -sS --unix-socket "$DOCKER_SOCK" -X POST \
  "http://localhost/v1.57/containers/demo/stop?t=10"
curl -sS --unix-socket "$DOCKER_SOCK" \
  "http://localhost/v1.57/containers/demo/archive?path=/etc/hostname" -o hostname.tar
```

**Events (v1.57):** stream `GET /v1.57/events`. On container **die**, check attributes for
**`restarting="true"`** when restart policy is active.

**Attestations (v1.55+):**

```bash
curl -sS --unix-socket "$DOCKER_SOCK" \
  "http://localhost/v1.57/images/myapp:local/attestations"
```

**API documentation:** OpenAPI **3.2** spec at **`api/openapi.yaml`** in the Engine source
tree replaces per-version Swagger 2.0 files for versions after **v1.57**. Negotiate version
via client; pinning `v1.57` in the path matches a current 29.10.x daemon.

**Windows:** use the documented named pipe or Docker Desktop's socket forwarding; same path
prefix style with `curl --unix-socket` only where the socket is available.

## Networking and volumes (cheat sheet)

| Goal | Flag / action |
|------|----------------|
| Localhost publish | `-p 127.0.0.1:8080:80` |
| All interfaces | `-p 0.0.0.0:8080:80` (confirm with user) |
| User-defined network | `docker network create net` then `--network net` |
| DNS between services | same network; use **service/container names** |
| Named volume | `docker volume create APP-data` then `-v APP-data:/var/lib/app` |

## Decision: Docker vs Podman vs wslc vs VM

| Need | Choose |
|------|--------|
| Linux host, user wants **dockerd** / Compose / Desktop | **`docker-containers`** (this skill) |
| Linux host, **Podman** policy or rootless default | **`podman`** |
| Windows, **no** Docker Desktop, **wslc** session | **`wsl-containers`** |
| Full OS VM, hypervisor, GPU | **`proxmox-system-administration`** or host docs |
| Drive Windows UI / RDP loop | **`agent-workstation-drive`**, desktop RDP skills |

Containers share the **host kernel** (or Desktop VM kernel). They are not VMs.

## Common pitfalls

1. **Permission denied on socket** -- user not in `docker` group (Linux) or Desktop not running.
2. **Port already allocated** -- another container or host process owns the host port; `docker ps -a` and `ss -lntp`.
3. **Data lost on recreate** -- no volume/bind for `/data` or app state.
4. **`docker compose` not found** -- install Compose v2 plugin; do not assume `docker-compose` v1.
5. **Wrong engine** -- removed Podman container with `docker rm` or vice versa.
6. **Bind mount permissions** -- root in container writes root-owned files on the host path.
7. **Stale apt locks** -- interrupted `apt` inside container; clear locks and `dpkg --configure -a`.
8. **Assuming container OS version equals host kernel** -- always host (or Desktop VM) kernel.
9. **Publishing DB/RDP/SSH on 0.0.0.0** -- accidental exposure; prefer `127.0.0.1`.
10. **Shell escaping** -- long `docker exec ... sh -c '...'` from automation; use script files.

## Verification checklist

After create or change:

- [ ] `docker ps -a` shows expected **name** and **status**
- [ ] Ports: `docker port NAME` and/or curl to `127.0.0.1`
- [ ] Logs: `docker logs --tail 100 NAME` explain failures if unhealthy
- [ ] Persistent paths use **volumes** or **binds** when durability matters
- [ ] Teardown (if requested): container removed; volumes removed only as agreed
- [ ] Did not run global **`docker system prune -a --volumes`** without explicit approval
- [ ] Did not touch Podman / wslc resources unless asked

## One-shot recipes

### Smoke test

```bash
docker run --rm hello-world
docker run --rm -d --name nginx-smoke -p 127.0.0.1:8080:80 nginx:alpine
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
docker rm -f nginx-smoke
```

### Ephemeral shell

```bash
docker run --rm -it alpine:3.21 /bin/sh
```

## Cross-skill map

| Need | Skill |
|------|--------|
| Podman on Linux, Cockpit Podman | **`podman`** |
| Windows **wslc**, no Docker Desktop | **`wsl-containers`** |
| Proxmox VE host and VMs | **`proxmox-system-administration`** |
| Workstation drive / mstsc loop | **`agent-workstation-drive`** |
| Docker CLI, Compose v2, Engine API | **`docker-containers`** (this skill) |

## Agent completion style

Run real `docker` / `docker compose` commands, report container **names**, **ports**, and
**status** from command output, and leave the system in the state the user asked for (up or
fully down). Prefer exact command echoes in summaries when brief, command-oriented replies
are expected.