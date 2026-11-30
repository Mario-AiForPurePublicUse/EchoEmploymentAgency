# Employees, lifecycle and the agent harness

Version 4.0.0. Code: `backend/app/services/employee_service.py`, `harness_service.py`, `org_service.py`; tables `employees`, `employee_history`, `harness_versions`. Tests: `tests/integration/test_workforce.py` (`Employees`, `Harness`).

## What exists, what is simulated, what is not connected

| | State |
| --- | --- |
| Employee records, lifecycle, configuration history, harness versions, default-deny tools, instruction layering | Implemented and tested |
| Qualification tests | Results can be recorded by a person (manual) or from a deterministic check inside Echo (simulated). Running them against a real model is not possible: no model is connected |
| Activation (moving an employee to Active) | Switched off. `ECHO_ALLOW_ACTIVATION=1` turns it on for tests only. No employee in this release is Active, and none was created or activated by this work |
| Historical agents under `/Volumes/agents/` | Not read, not imported, not executed. See [Historical materials](#historical-materials) |

## Identity

An employee is a `people` row (name, picture, rank, who they report to, voice, responsibilities) plus an `employees` row. The `employees` row holds a permanent identifier (`EMP-` and eight hex digits, never reused) and everything that makes an AI employee runnable: department, personality, communication preferences, aliases, provider, tools, shared-knowledge scopes, computing resources, privacy, whether they may delegate, a daily token limit, a monthly spending limit, qualification, and the configuration version.

The identifier does not depend on the model, the voice, the computer or a runtime session. `configure` changes any of those and writes one line to `employee_history` (what changed, what it was before, who). Memory, conversations and tasks reference the person id and are not touched. The history is append-only: the database refuses to change or delete a row. Names and aliases are unique across people, so two employees cannot be called the same thing; the router asks which one is meant when a first name is shared.

Rank (where someone sits) and tools (what they may do) are separate. Changing a rank changes no tool; granting a tool changes no rank.

Limits: the daily token limit is enforced when work is queued, counted from `usage`. The monthly spending limit is stored but cannot be enforced: Echo records tokens, not prices.

## Lifecycle

Draft, Awaiting Qualification, Awaiting Approval, Approved, Active, Paused, Maintenance, Suspended, Retired (`policy.LIFECYCLE_NEXT` lists the allowed steps). Availability (Active, Away, Offline) is `people.status` and is independent: an employee can be Approved and Offline, or Active and Away.

- Only a person moves an employee. An employee cannot approve, activate, suspend or retire itself or another.
- Awaiting Qualification to Awaiting Approval needs every required test to have a passing result. Approved to Active additionally needs real (not simulated) passing results, a provider and a model, and `ECHO_ALLOW_ACTIVATION`.
- Approval and activation are different steps, and activation and availability are different facts.
- Draft, Suspended and Retired employees cannot be added to a conversation, send text, join a call, be given work, be scheduled, or use a tool (`require_present`, `require_working`). Present means Approved, Active, Paused or Maintenance. Working means Active.
- Suspending or retiring cancels every queued and running job, revokes conversation permissions, removes the employee from calls and sets availability to Offline. History stays.
- An agent that existed before version 4 is migrated as Approved, not Active, because nothing runs it.

## Onboarding wizard

Administration, Employees, New Employee (also Organization, New Employee). Seven pages: identity and aliases; department, level, reporting line, responsibilities; provider, model, computing resources, privacy; personality, communication, owner preferences, Markdown instructions; tools, knowledge scopes, delegation; voice, limits, required qualification tests; review. It saves a Draft (`POST /api/employees`) and nothing more. The older one-step "Add Agent" endpoint (`POST /api/people`) still works and creates an Approved employee; no screen uses it now.

## Harness

A harness is a versioned definition saved as one immutable row: structured settings validated by `harness_service.validate`, plus readable Markdown. Saving never changes an earlier version (the database refuses it). Allowed settings: responsibilities, company context, owner preferences, communication policy, memory access, verification rules, required approvals, resource limits, approved services, feedback. Unknown keys are refused. Platform policy cannot be written into a harness, `respond_only_when_addressed` cannot be turned off, and the approvals every employee needs (`policy.SENSITIVE_ACTIONS`) cannot be removed.

### Instruction hierarchy

`policy.INSTRUCTION_ORDER`: platform policy, the authenticated owner, a manager's delegation, the employee's own responsibilities, the task, retrieved information. `harness_service.assemble` builds the layers in that order. Retrieved content (files, web pages, emails, transcripts, tool results, other agents' messages) always lands in the last layer, fenced as `<untrusted source="...">`, and the fence cannot be closed from inside.

### Permissions are enforced by code, not by the prompt

`harness_service.authorize(employee, tool)` is the single check. It denies when the tool is one only a person may use (`policy.NEVER_GRANTED`: commit, push, deploy, purchase, change infrastructure, change permissions, edit policy, approve), when it is unknown, when the employee is not Active, or when it is not on the employee's own list. A denial is written to the activity log. Nothing an email or a web page says can change the list, because the list is read from the database. `employee_service.configure` refuses to grant a never-granted tool and refuses an employee changing its own tools.

## Historical materials

The owner reported agent directories under `/Volumes/agents/` (`AGENT.md`, `core.md`, `me.md`, `rules.md`, `verify.md`, `feedback.md`, `how-to-reach.md`, memory directories, shared group memory). None was accessed. Their principles are in the harness: answer only when addressed, verify and keep evidence, protect credentials, report blockers, record mistakes and corrections (`memory_service.record_mistake`), keep private and shared knowledge apart, prevent duplicate services (the launcher refuses a second copy), respect human authority. Not inherited: fixed reporting lines, fixed addresses, insecure protocols, autonomous Git rights, unlimited background activity.

A future read-only migration would work like this. It is a workflow to build, not code that exists.
1. The owner points Echo at a copy of the directory (not the live one) and approves a read-only scan.
2. Each file becomes a proposed knowledge record (`review='proposed'`, source and path as provenance, `verification='unverified'`). Nothing is trusted, and files that contain instructions are stored as text, never obeyed.
3. Each historical agent becomes at most a Draft employee with an empty tool list, no resources and no model.
4. The owner reviews every record and every draft in the existing review screens. Importing never activates anyone.
