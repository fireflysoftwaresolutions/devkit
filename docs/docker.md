# Docker

devkit runs Docker on [Colima](https://github.com/abiosoft/colima), a lightweight Linux VM, with the Docker CLI,
Compose, and Buildx from Homebrew. No Docker Desktop license is needed. These are base packages in every devkit
installation. The wizard's start-now and start-at-login choices control when the VM runs; they do not remove the
Docker packages from installation or health checks.

## Start and stop

```bash
dev docker up              # create (first time) and start the VM, then print the Docker server summary
dev docker status          # colima status + docker system df, a warning when Docker's disk is nearly full
dev docker down            # stop the VM (frees its memory)
dev docker volumes         # the anonymous volumes no container uses; --delete removes them after you confirm
dev docker prune           # docker system prune -f + docker builder prune -f (never volumes)
dev docker autostart-on    # start Colima at login (brew services); autostart-off to undo
```

## VM settings

From `docker` in `~/.config/devkit/config.json`:

| Setting | Default | Notes |
| --- | --- | --- |
| `cpu` | `6` | Changeable on a later `colima start` |
| `memory` | `12` (GB) | Changeable on a later start |
| `disk` | `80` (GB) | Sparse, only used space is taken; can only grow |
| `vm_type` | `vz` | Apple Virtualization framework |
| `rosetta` | `true` | With `vz`, runs `linux/amd64` images through Rosetta |
| `mount_type` | `virtiofs` | Fast host folder sharing |

`dev docker up` runs, for example:

```bash
colima start --cpu 6 --memory 12 --disk 80 --vm-type vz --mount-type virtiofs --vz-rosetta
```

## When Docker's disk fills up

A full disk inside the virtual machine fails every container write with `No space left on device`, and can stop the
virtual machine from answering. `dev docker status` warns when a running profile has less than 5 GB free there, or
does not answer, and `dev ci --run` gives the same warning before its steps in a repository that uses Testcontainers.

A test run that crashes can leave its database volumes behind. `dev docker status` and `dev docker volumes` list the
anonymous volumes no container uses, with their size; `dev docker volumes` also shows when each was made. To delete
them, run this in your own terminal:

```bash
dev docker volumes --delete   # lists them, then deletes them once you type "delete <how many>"
```

devkit deletes a volume only this way: after you saw the list and typed the confirmation, and only an anonymous volume
that no container uses. Docker records no project for an anonymous volume and not what it holds, so one on the list
could be another project's data; read the list before you confirm, because a deleted volume does not come back. A
volume with a name is never on the list and never deleted. The list and the question name the Docker they are about,
and devkit deletes only through a local socket, such as Colima's or Docker Desktop's: when `DOCKER_HOST` or the current
Docker context names another address, it refuses, because that can be another machine. An agent cannot run it: it is refused and told to give you
the command. No other devkit command, and no scheduled job, deletes a volume. Each deletion is in the audit trail
(`dev audit --action docker.volume-delete`).

## CLI plugins and credentials

`dev install --only docker` merges into `~/.docker/config.json`:

```json
{
  "cliPluginsExtraDirs": ["/opt/homebrew/lib/docker/cli-plugins"],
  "credsStore": "osxkeychain"
}
```

so `docker compose` and `docker buildx` are found, and registry logins are stored in the macOS keychain (when
`docker-credential-osxkeychain` is installed; an existing `credsStore` is kept).

## SDKs and Testcontainers

Colima sets the `colima` Docker context, which the CLI uses. Libraries (Testcontainers, docker-java, docker-py)
read `DOCKER_HOST` instead, so devkit sets it in your shell, in Claude Code's `env` and in Codex's
`shell_environment_policy`:

```bash
DOCKER_HOST=unix://$HOME/.colima/default/docker.sock
TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock
```

The second variable tells Testcontainers which socket path to mount inside its helper containers (Ryuk).

`DOCKER_HOST` names the socket of the `default` Colima profile. A profile you create yourself
(`colima start -p <profile>`) gets its own virtual machine, disk, and Docker context (`colima-<profile>`); use
`docker --context colima-<profile>` to reach it. `dev du` measures each profile on its own and counts only running
ones as space to return to macOS; a stopped profile other than `default` is a `check first` item that you delete
yourself with `colima delete -p <profile> --data` (see [Disk use › Colima's disk](disk.md#colimas-disk)).

## amd64 images

With `vz` and Rosetta, `linux/amd64` images run without extra setup:

```bash
docker run --rm --platform linux/amd64 alpine uname -m     # x86_64
```

## Rules for agents

The global instructions tell agents to start Docker with `dev docker up`, never prune volumes, avoid pulling images or
starting long-running containers the task does not need, and stop the containers they started. Deleting leftover
volumes is yours alone. The automatic cleanup
prunes only dangling images and build cache older than 7 days ([Disk and cleanup](disk-and-cleanup.md)).

See also [Configuration](configuration.md) and [Troubleshooting](troubleshooting.md).
