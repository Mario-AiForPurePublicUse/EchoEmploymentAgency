# Running commands for employees: the sandbox

Version 4.1.0. Code: `backend/app/sandbox/__init__.py` (the boundary, limits, cleanup), `sandbox/seatbelt.py` (macOS), `services/sandbox_service.py` (authorization and audit), table `sandbox_runs`. Tests: `tests/integration/test_sandbox.py`.

## What it is and is not

A command run with its working directory set to a folder, or checked against a list of words, is not a sandbox: it can still read the owner's SSH keys by their full path, the browser's cookies, the NAS and other repositories, and open any connection. This module runs a command only inside an operating-system boundary, and only claims one after proving it on the computer: `status()` runs a probe (an approved program must read its own workspace, and must fail to read a file outside it). If the probe fails, or no provider exists for the platform, `status()["available"]` is false, nothing runs, and the `run_commands` tool is refused with the reason.

| Platform | Provider | State |
| --- | --- | --- |
| macOS | Seatbelt through `/usr/bin/sandbox-exec` (default-deny profile written per run) | Implemented and tested on this Mac |
| Linux, Windows | none | **Off.** A Docker, bubblewrap or Windows AppContainer provider would be accepted only by passing the same containment tests |

Apple marks `sandbox-exec` deprecated in its documentation while the mechanism remains in system use. That is why the boundary is proved by the probe and not assumed from the tool being present.

## What a run is allowed (and nothing else)

- Only programs the owner approved (`ECHO_SANDBOX_EXECUTABLES`, empty by default, so nothing runs until a person decides), by full path, resolved through links. A program cannot start one that is not approved.
- Read and write inside its own task workspace (`data/workspaces/<employee>-<job>-<random>`, mode 0700, outside every folder the web server serves). Read, never write, the reference folders it is given. Read the system libraries.
- No network: not the Internet, not this computer, not a Unix socket (so not a container socket either).
- An environment built from nothing: Echo's own variables, tokens and keys are not passed on. A secret reaches a command only if handed to that run.
- Limits: wall-clock time, CPU time, total output, size of any file written, memory. The process tree is killed when the run ends, however it ended.

## How a run is authorized and recorded

`sandbox_service.run` requires: the employee is Active and activation is on; `run_commands` is on its own tool list (and on the list handed down with a delegated piece of work); a verified boundary exists; the program is approved. Every run is written to `sandbox_runs` before it starts (a crash leaves a trace) with the command, the limits, the outcome and which limit stopped it, and never the output or a secret. A refusal is recorded with its reason.

## Harmless containment tests

The tests build a fake home folder with files named like an SSH key, Git credentials, browser cookies and a GitHub token (each containing the word CANARY), another repository, a stand-in NAS, another employee's workspace, a listening TCP port and a Unix socket where a container socket would be. A control test proves the same probe, without the boundary, does read every canary. Nothing real is touched; nothing needs the network.

## Limits that remain (stated so nobody relies on more)

- Memory is watched by polling, so a very fast allocation can exceed the limit briefly before it is killed.
- A process that detaches itself (setsid) and leaves within one polling interval can outlive the run; it keeps the CPU and file limits.
- The boundary is the operating system's. A flaw in it is out of scope.
- A command can still use CPU and disk inside the limits and can see the metadata of the folders on the path to its workspace.
- Nothing here lets an employee commit, push, deploy, purchase or change infrastructure: the tools that would are never grantable (`policy.NEVER_GRANTED`) and no approved program does them.
