# Infrastructure and Connectivity

> **Status:** Preliminary / under design  |  **As of:** November 20, 2026  |  **Document type:** Living document — this file will change as we learn, test, and design the project.

The goal is to inventory and safely operate the existing PCs, NAS, tailnet, model services and development environments before scaling the agent workforce.

## Observed baseline (to verify)

- A business Tailscale tailnet has multiple Windows systems, a MacBook, a Linux ZimaCube and mobile devices registered.
- ZimaCube shares are available from Finder under working areas named `/agents`, `/models`, `/ops`, `/shared`.
- The initial tailnet policy includes broad connectivity and should be reviewed before giving agents more privileged tools.

## Proposed documentation

- `compute/HARDWARE.md` — verified CPU, RAM, GPU, VRAM, OS, owner and purpose by asset.
- `tailscale/NETWORK.md` — current topology and services; distinguish access paths from app logins.
- `tailscale/ACCESS_MATRIX.md` — approved access by source/destination/port.
- `zima/STORAGE.md` and `zima/BACKUP.md` — shares, permissions, snapshots, recovery tests.
- `docker/` and `deployment/` — **candidate** packaging and rollout plans, not live deployment.

Do not paste Tailscale auth keys, SSH private keys, tokens or internal credentials into Git. Apply narrow permissions and verify that any workstation used for privileged administration is a trusted, legitimately managed device.
