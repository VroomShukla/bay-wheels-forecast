# Phase 2C-1B: Real Linux Container Validation

**Date:** 2026-12-29

**Status:** BLOCKED — no working Linux container runtime is available on this computer.

**Result:** No Docker image was built. No Linux container was started. Tasks 2–6 were not executed. This report records the runtime inspection, the exact unblock steps, and the tests that remain unverified. It does not claim container validation passed.

## 1. Scope and preserved files

Checkpoint 2C-1B requires real Linux container tests. It does not accept a
Python-only simulation as a substitute.

In this checkpoint:

- I inspected Docker, Docker Desktop, WSL2, Podman, and related tools.
- I stopped container execution because no working container runtime exists.
- I did not install software or change Windows features.
- I did not edit `Dockerfile`, `.dockerignore`, the collector, or the audit
  script.
- I did not open the production database for writing or change any raw JSON
  file.
- I did not overwrite any earlier report. This is a new report.

## 2. Container runtime and version inspection (Task 1)

### Computer and operating system

| Item | Value |
|---|---|
| Operating system | Microsoft Windows 11 Home |
| Windows version | 10.0.26300 |
| Windows build | 26300.10253 |
| Architecture | 64-bit |
| CPU | 11th Gen Intel(R) Core(TM) i5-11320H @ 3.20GHz |
| Memory | 15.7 GB |

### Runtime availability

| Runtime or tool | Available? | Version or evidence |
|---|---|---|
| Docker CLI | No | `docker --version` returned `command not found` (exit 127). `where.exe docker` exited 1. `docker-compose` and `dockerd` were also not found. |
| Docker Engine | No | No Docker service or process was found. Docker CLI is absent, so `docker info` could not run. |
| Docker Desktop | No | Not installed. The standard install paths are missing. The Windows uninstall registry contains no Docker entry. No Docker process is running. |
| WSL2 with a Linux distribution | No | WSL package 2.7.3.0 is installed, with kernel 6.6.114.1-1. No Linux distribution is installed. WSL reports that WSL2 cannot start because virtualization is not enabled. |
| Podman | No | `podman --version` returned `command not found` (exit 127). `podman` and `podman-machine` were not found. Standard install paths are missing. No Podman uninstall entry exists. |
| Other container tools | No | `nerdctl`, `ctr`, `containerd`, `buildah`, and `skopeo` were not found. Rancher Desktop is not installed. |

Docker Desktop path checks:

- `C:\Program Files\Docker\Docker\Docker Desktop.exe`: missing.
- `C:\Program Files\Docker\Docker\resources\bin\docker.exe`: missing.
- `C:\ProgramData\DockerDesktop`: missing.
- `<user-profile>\AppData\Local\Docker`: missing.
- `<user-profile>\.docker`: missing.

PowerShell reported no Docker services and no Docker processes.

### Selected command output

```text
$ docker --version
/usr/bin/bash: line 3: docker: command not found
exit code: 127

$ docker info
/usr/bin/bash: line 4: docker: command not found
exit code: 127

$ podman --version
/usr/bin/bash: line 5: podman: command not found
exit code: 127
```

```text
$ cmd.exe /c ver
Microsoft Windows [Version 10.0.26300.10253]

Caption: Microsoft Windows 11 Home
Version: 10.0.26300
BuildNumber: 26300
OSArchitecture: 64-bit
```

```text
$ wsl.exe --version
WSL version: 2.7.3.0
Kernel version: 6.6.114.1-1
WSLg version: 1.0.73
...
Windows version: 10.0.26300.10253

$ wsl.exe --status
Default Version: 2
WSL1 is not supported with your current machine configuration.
Please enable the "Windows Subsystem for Linux" optional component to use WSL1.
WSL2 is unable to start since virtualization is not enabled on this machine.
Please ensure the "Virtual Machine Platform" optional component is enabled and virtualization is turned on in your computer's firmware settings.

Enable "Virtual Machine Platform" by running: wsl.exe --install --no-distribution

For information please visit https://aka.ms/enablevirtualization

$ wsl.exe --list --verbose
Windows Subsystem for Linux has no installed distributions.
...
exit code: 127
```

### Virtualization and Windows feature check

PowerShell reported:

```text
CPU: 11th Gen Intel(R) Core(TM) i5-11320H @ 3.20GHz
VirtualizationFirmwareEnabled: True
VMMonitorModeExtensions: True
SecondLevelAddressTranslationExtensions: True
HypervisorPresent: False
```

The CPU firmware virtualization flags are true. The Windows hypervisor is not
present. WSL also reports that the Virtual Machine Platform must be enabled
and that virtualization is not enabled.

A direct PowerShell query for the optional feature states returned:

```text
Microsoft-Windows-Subsystem-Linux: ERROR=The requested operation requires elevation.
VirtualMachinePlatform: ERROR=The requested operation requires elevation.
Microsoft-Hyper-V-All: ERROR=The requested operation requires elevation.
```

I could not read the exact Windows optional feature states without elevation.
The WSL diagnostic itself states that the Virtual Machine Platform must be
enabled. This points to a Windows feature or hypervisor setting, not missing
CPU virtualization support. A reboot and administrator access are required to
change these settings.

### Diagnosis

The computer has no Docker CLI, no Docker Engine, no Docker Desktop, and no
Podman. The WSL package is present, but WSL2 cannot start and no Linux
distribution is installed. Therefore no real Linux container execution is
possible in this checkpoint.

## 3. What must be installed or enabled to unblock validation

I did not run these steps. They require an Administrator PowerShell window,
and enabling Windows features may require a restart. No account or billing
information is needed for local Docker use.

### Step 1: Enable WSL2

In an Administrator PowerShell window, run the command that the WSL diagnostic
recommends:

```powershell
wsl --install --no-distribution
```

Restart Windows when prompted. If `wsl --status` still reports that
virtualization is not enabled after the restart, enable the Windows features
from "Turn Windows features on or off" (enable "Windows Subsystem for Linux"
and "Virtual Machine Platform"), or run these commands in an Administrator
PowerShell window:

```powershell
dism.exe /online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart
dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart
```

Restart Windows after the features are enabled. If the WSL message continues
after a restart, verify that Intel VT-x / virtualization is enabled in the
computer's firmware (BIOS/UEFI) settings.

### Step 2: Install a Linux distribution

In a normal PowerShell window:

```powershell
wsl --list --online
wsl --install -d Ubuntu
```

Open Ubuntu once to complete the first-run user setup. Then verify:

```powershell
wsl --status
wsl --list --verbose
wsl -e uname -sr
```

`wsl --status` must no longer report the virtualization error.
`wsl --list --verbose` must show Ubuntu with WSL version 2.

### Step 3: Install a Docker runtime

Choose one option.

**Option A: Docker Desktop for Windows with the WSL 2 backend**

Install Docker Desktop from Docker's Windows installer, or with:

```powershell
winget install -e --id Docker.DockerDesktop
```

Start Docker Desktop from the Start menu. Wait until the engine is running.
Local image builds do not need a Docker account. Skip sign-in if prompted.
Verify in a terminal:

```powershell
docker --version
docker info
```

**Option B: Docker Engine inside Ubuntu (no Docker Desktop)**

Inside the Ubuntu WSL shell:

```bash
sudo apt-get update
sudo apt-get install -y docker.io
sudo usermod -aG docker "$USER"
```

Close and reopen Ubuntu. Start Docker before each test session:

```bash
sudo service docker start
```

Verify:

```bash
docker --version
docker info
```

If `docker info` reports permission denied, close and reopen the WSL shell so
the new group membership applies.

### Step 4: Rerun checkpoint 2C-1B

After `docker info` works, rerun Tasks 2–6 with a real container runtime. Use an
empty temporary host directory mounted at `/app/data` and mocked feeds. Do not
use, mount, or copy `data/processed/station_inventory.sqlite` or the existing
raw JSON files for the tests.

## 4. Docker build output (Task 2)

**Not run.** Docker CLI is not installed, so `docker build` could not be run.
No image was built and no build log exists.

```text
$ docker --version
docker: command not found
exit code: 127
```

This is not a Docker build failure. The build did not start because the
runtime is absent.

`Dockerfile` and `.dockerignore` were not changed in this checkpoint. Their
real build behavior remains unverified.

## 5. Actual container execution results (Tasks 2–6)

**No actual container execution occurred.** No container was created, started,
stopped, killed, or restarted. No Python-only simulation was run for this
checkpoint and none is counted as container validation.

| Task | Required test | Status | Reason |
|---|---|---|---|
| 2 | Build the existing Docker image; check Python 3.11; check required files; check that no local database or raw JSON was copied; run collector `--help` | NOT RUN | Docker CLI and Engine are not installed. |
| 3 | Mount a temporary host directory at `/app/data`; run the collector with mocked feeds; check database initialization, schema version, raw JSON files, snapshot 1, and database integrity | NOT RUN | No container runtime is available. |
| 4 | Stop the first container; start a second container with the same host directory at `/app/data`; run another collection; check snapshot 1 and 2, observations, raw files, and integrity | NOT RUN | No container runtime is available. |
| 5 | Use two separate Linux processes in containers with the same data directory; test lock acquisition, contention error, release on exit, and release after killing the holder | NOT RUN | No Linux container or WSL distribution is available. |
| 6 | Use a controlled failing feed inside the container; check for partial snapshots, unchanged earlier data, orphan rows, and misleading output | NOT RUN | No container runtime is available. |

### 5.1 Persistent volume results

**Not tested.** No host directory was mounted at `/app/data`. No container
database was created. Snapshot 1, snapshot 2, persistence after container
replacement, and both raw snapshot sets were not tested in containers.

### 5.2 Linux lock test results

**Not tested.** The Linux `fcntl.flock` branch was not executed on a Linux
kernel. No lock was acquired or contended by container processes. No holder
was killed inside a container. No lock error message, release result, or
overlap check exists for this checkpoint.

The earlier Python-level simulation in `reports/phase2_deployment_readiness.md`
ran on Windows and used the Windows `msvcrt` lock path. It is not evidence for
the Linux lock path.

### 5.3 Failure test results

**Not tested.** No controlled failing feed was sent inside a container. The
checkpoint produced no evidence about partial snapshots, earlier observation
integrity, orphan rows, or misleading current-data output inside the container.

## 6. Database integrity results

### Container database

**Not tested.** No container database exists from this checkpoint.

### Existing production database (preserved, outside the container)

I checked the existing production database with read-only access. It was not
used for testing or changed.

| Check | Result |
|---|---|
| Path | `data/processed/station_inventory.sqlite` |
| Size | 806,912 bytes |
| SHA-256 | `a5df1ce08331a62a65f581badfd26be283980384f40c942be3a0d15465e397d0` |
| SQLite schema version | 1 |
| Snapshots | 5 |
| Station observations | 3,305 |
| `PRAGMA integrity_check` | `ok` |
| `PRAGMA foreign_key_check` violations | 0 |
| Duplicate station IDs | 0 |
| Orphaned observations | 0 |
| Read-only audit result | PASS |
| Raw JSON files | 15 |
| Raw JSON total size | 2,513,916 bytes |

These results show that the existing production data is intact before
deployment preparation continues. They do not show that container
initialization, persistence, locking, or failure handling preserves integrity.

## 7. Screenshots and command outputs

No screenshots were captured. Only terminal checks were possible, and no
container runtime or container test output exists. Exact command outputs from
the runtime inspection are included in Section 2.

## 8. Remaining limitations

1. The Docker image has not been built in this checkpoint.
2. Python 3.11 inside the image, the required application files, the absence
   of copied database/raw files, and collector `--help` inside the image are
   unverified in a real build.
3. Empty persistent storage initialization, schema version, raw JSON output,
   snapshot 1 creation, and integrity checks inside Linux are unverified.
4. Persistence across container replacement is unverified.
5. Linux cross-process locking with `fcntl.flock`, including lock contention
   and release after killing the holder, is unverified.
6. Failure handling and rollback behavior inside the container are unverified.
7. This report does not satisfy the acceptance criteria for Checkpoint 2C-1B.
   Container validation remains blocked until WSL2 and a Docker runtime are
   working.
8. Enabling WSL2 and installing Docker require Administrator access and a
   possible Windows restart. These changes were not made in this checkpoint.

## 9. Final decision (Task 8)

| # | Question | Decision | Detail |
|---|---|---|---|
| 1 | Does Docker build successfully? | **Not validated — blocked** | Docker CLI and Engine are absent, so the image build did not run. |
| 2 | Does the collector work inside Linux? | **Not validated — blocked** | No Linux container ran. WSL2 cannot start and has no distribution. |
| 3 | Does persistent storage survive container replacement? | **Not validated — blocked** | No containers or `/app/data` mounts were tested. |
| 4 | Does Linux cross-process locking work? | **Not validated — blocked** | The Linux `fcntl.flock` path was not executed in a real Linux process. |
| 5 | Is database integrity preserved? | **Not validated in a container** | The existing production database is unchanged and `integrity_check` is `ok`. Container integrity was not tested because no container ran. |

**Overall:** Checkpoint 2C-1B is **blocked and incomplete**. The real Linux
container validation has not passed. No cloud resources were provisioned, no
accounts or billing were created, no schedule was enabled, no Railway
deployment was made, and no model training was started. Work stops here.
