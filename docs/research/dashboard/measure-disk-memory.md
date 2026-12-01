# Task 1.5 — the disk-and-memory fact, measured on `home.example`

**Question.** Can the panel read disk and memory per stack live, or does it need a new
observation in `observe.py`?

**State.** Measured 2026-11-23 on `home.example` (Debian 13, x86_64, Docker 29.10.0). The
commands are in the Sources. Nothing was changed on the box.

## The cost

| Command | Needs | Took | Gives |
|---|---|---|---|
| `docker stats --no-stream --format '{{.Name}}|{{.MemUsage}}|{{.MemPerc}}|{{.CPUPerc}}'` | **root** | **~2.0 s** | per-container memory, a point sample |
| `du -sh /srv/tools/<slug>/` | **root** | **~0.01 s** (warm) | one stack's bind-dir size |
| `docker system df -v` / `docker images` | **root** | < 0.1 s | per-image and per-container size |
| `du -shx /srv/data/docker` | **root** | ~0.65 s cold | docker's own state, 484 K |

Root is required because `operator` is not in the `docker` group and `/var/run/docker.sock` is
`0660 root:docker` — the same reason `observe.py` already tries `sudo -n` first
(`privileged_then_plain`). `sudo -n` works on this box.

Two traps in the timings above: `docker stats --no-stream` samples for about two seconds and
its `CPUPerc` reads `0.00` in a single shot, so **CPU is not usable from it**; and the du
figures are warm-cache, so treat them as a floor.

## What the numbers are, today

- **Bind dirs** (`/srv/tools/<slug>/`): `anythingllm` 41 M, `books-rag` 681 M, `oldzen` 5.6 M.
- **Images** (`docker system df -v`): `anythingllm` 5.15 GB, `lightrag` (books-rag) 4.92 GB,
  `zen` (oldzen) 140 MB.
- **Writable layers**: 66 MB total, 47.8 MB of it reclaimable.
- **Named volumes**: none (`Local Volumes 0`) — a stack's state is in its bind dir.
- **Running now**: `anythingllm` (healthy, 251.5 MiB), `oldzen` (9.6 MiB). `books-rag` is
  `Exited (0)` — the dormant tool — so `docker stats` cannot report memory for it at all.

## The trap: `du` on the data root is not the disk a stack uses

- `docker info` → `root=/srv/data/docker`, **`Driver: overlayfs`** (Docker 29's containerd
  image store).
- The image layers are in **`/var/lib/containerd`** — 9.7 G — on the **root filesystem**
  (`/dev/sdb2`, 221 G, 13 G used).
- `/srv/data` (`/dev/sda1`, label `fleetdata`, 916 G) holds **1.2 G**: `/srv/data/docker` with
  ~500 K of docker metadata, and `/srv/data/books` 1.2 G.
- So `du -sh /srv/data/docker` (**3.8 G**) counts nested `overlayfs` mounts and is wrong;
  `du -shx` (**484 K**) stays on one filesystem and is right — but understates where the
  images actually live.

Per-stack disk therefore has to be assembled: the bind dir **plus** the stack's image **plus**
its writable layer — from `docker system df -v` and the bind dirs, never a raw `du` of the
data root. A stack that is not running still holds its image and its bind dir, which is
exactly the dormant case the panel cares about.

## A finding outside this change: the data disk does not hold the images

`deploy/tools_host.py` sets `data-root: /srv/data/docker` so that "images, containers and
named volumes" land on the 916 G disk rather than the 225 G root, with a preflight that
refuses a data root that is not on a mount (`findmnt --target`). Under Docker 29's containerd
image store, `data-root` no longer holds image layers — containerd's `/var/lib/containerd`
does, on the root filesystem, ~9.7 G today. The daemon body carries no `features` block, and
this Docker reports `Driver: overlayfs`, which is the containerd store.
`[verified: docker info, docker system df -v, du /var/lib/containerd on home.example,
2026-11-23]` Whether Docker 29 enables it by default is **not verified here**. The root is 6 %
used, so this is not urgent; it is a separate question, not part of the tools dashboard.

## Verdict for the panel

- Both facts are **cheap** (< ~2.5 s combined) but need **root**.
- A panel that reads the committed snapshot **cannot** show them unless `observe.py` collects
  them: today `docker_summary` reads `Names|Ports` only, so even "image tag declared vs
  running" has no source. The honest answer is **a new observation** — extend the `docker`
  fact with per-container memory and per-stack disk — not a live read.
- A **live** read is possible only if the panel runs on the box (the route C container, or a
  route B app hosted on `home`), which gives up the "read the committed snapshot" model
  and its cadence; and the memory figure is a point sample either way. For a stopped container
  (`books-rag`) neither source reports memory — the panel must say "not running", not "0".

## Sources

- Measured in this session on `home.example`, 2026-11-23: `docker stats --no-stream`, `docker
  system df -v`, `docker images`, `du -sh{,x}`, `findmnt --target`, `df -h`, `/proc/mounts`.
- `deploy/tools_host.py` — `DATA_ROOT`, the daemon body, the mountpoint preflight.
- `observe.py` — `docker_summary` (the existing `docker` fact).
