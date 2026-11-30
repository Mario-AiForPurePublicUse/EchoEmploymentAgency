# When something goes wrong

Version 4.1.0. Short procedures for the things that can go wrong, in the order to try them. Nothing here needs the Internet.

## Something an employee is doing must stop now

Administration, **Emergency Stop**. Running work is cancelled (work that may already have changed something outside Echo is marked Uncertain and listed, because Echo cannot honestly call it stopped), speech is cut off, no model is reached, devices stop taking work, queued work is **held**, and sign-in and Administration keep working. It stays on after a restart. When you are ready, **Resume After Emergency Stop** and say whether the held work is released or cancelled. Check each Uncertain job by hand and reconcile it (it happened, or it did not). The stop does not undo anything that already happened.

For one employee only: Administration, Employees, that person, **Stop This Employee**.

## An account or a device must be cut off

An account: Administration, Access, **Suspend**. Every session ends, its call sockets close within a second, its media credentials and push registrations are revoked. A device: Administration, Computing, **Revoke** (its credential stops working at once and its work is released by the lease rules).

## Echo will not start

Read the message; it says why. `could not make its safety copy first`: free disk space. `is not a readable Echo database`: the file was left as it was; restore a backup ([backup-recovery.md](backup-recovery.md)). `made by a newer version`: run the newer Echo. `Port 8770 ... is used by another program`: the message gives the command to find it. `Echo stopped itself after repeated crashes`: read the log, then `start --reset-crash-loop`.

## A customer message looks like a trick

It is kept apart in the review queue with the reason, and nothing is said to the sender. Decide: keep it as its own ticket, or add it to the one it claimed. Do not reply from a held ticket until you have checked who it is from.

## A credential may have leaked

Rotate it at its source (mailbox, GitHub token, LiveKit, TURN secret, provider key) and change it in `.env`. Echo never writes a secret to its database, a log, an audit line or an error message; check `.env` and the shell history instead. Suspend any account that may be exposed.

## The database may be damaged

Stop Echo. Do not delete anything. `./Echo.command check-backup` on the newest backup, then restore it to a new file and move the damaged one aside ([backup-recovery.md](backup-recovery.md)). Rolling back discards work done since the backup.
