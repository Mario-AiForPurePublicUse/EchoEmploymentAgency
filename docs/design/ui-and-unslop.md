# UI guidelines and the Unslop design review

Version 4.0.0.

## What the interface keeps

The Teams-like shell is unchanged: the left menu, the Board Room and Chat Rooms, Tasks, Support, Organization, Usage, Settings, Help and the Update Log, the pine accent, the status colours, light and dark, the dialogs and the side drawer. No glass styling, no new palette, no new framework, no build step. New screens use the existing parts: `.th` page headers, `.seg` tab buttons, `.ucard` sections, `.htable` tables, `.pill` status chips, `.facts` definition lists, `.note`, `.stages`, `.acts`, `.field`, `.rel` collapsible entries, the existing `openDialog` and `openDrawer`. The one new shared piece is `frontend/js/forms.js` (`ask`: a small form in a dialog), so every "enter a few facts" step looks and behaves the same.

## What changed on screen

| Screen | Before | After |
| --- | --- | --- |
| Menu | Ten fixed items | The same, plus one tab per product after Support (AiNanBan first), Administration for accounts that may use it, a notification bell by the account |
| Organization | "Add Agent" opened a one-step dialog | "New Employee" opens a seven-page wizard that saves a Draft; each employee shows a lifecycle chip unless Active |
| Support | Four queue views, five-stage feature bar | Adds Unplaced; product, owner and priority on a ticket; the longer lifecycle with Blocked, Duplicate, Deferred and Cancelled; Released asks which distributed release |
| Settings | Account, sessions, permissions, intelligence, preferences, logs | Adds Notifications |
| Update Log | Versions, newest open | Same, with the build, database and API compatibility, and a line saying this is Echo's own history |
| New: product workspace | | Overview, Development, Support, Releases, Settings for each product |
| New: Administration | | Overview and health, Employees, Computing, Models, Work, Products, Knowledge, Security |
| New: installable app | | Manifest, icons, offline notice, service worker for static files |

Screens were checked with synthetic data on a scratch server in light and dark and at a 375 px phone width. No screenshots are committed: the checks were made live and nothing was saved as an image.

## Accessibility and efficiency

Keyboard: every control is a real button, link or form field; dialogs take focus when they open and give it back when they close; Escape closes dialogs and the drawer; Alt+1 to Alt+9 open the first nine menu items (not while typing); a skip link jumps to the content. Reduced motion is honoured by the existing styles and the entrance animation. Contrast follows the existing tokens, which were checked at 4.5:1. Layouts wrap at narrow widths (tabs, headers, tables scroll inside their card). The offline banner says that what is shown may be out of date. Fast paths: the project manager is first in Organization and the Board Room; the bell and Home list what needs a decision; Administration, Work shows blocked work; Knowledge has search.

Not done: a command palette and further shortcuts (added only if the Alt+number keys prove too little), a keyboard-only walkthrough with a screen reader, and automated visual regression.

## Installable app

`manifest.webmanifest`, icons drawn from the favicon mark (192, 512, maskable 512, 180 touch icon), and `sw.js`. The worker caches only the page's own static files, fetches network first so a new version is used at once, never touches `/api/` or anything that is not a same-site GET, and keeps only good responses. The cache is named after the build, so a new build replaces the old one, and the page tells the user to reload when an update is ready. Browsers only run a service worker over HTTPS or on localhost, so over the plain-http Tailscale address Echo is an ordinary page; install needs `tailscale serve` (HTTPS on the tailnet name), which was not set up and is not verified here. Echo is not exposed publicly and no store distribution was begun.

## Unslop

**Status: reviewed, not installed, not run.** Installing a third-party plugin and a browser automation toolchain needs the owner's approval, so only the source was read.

| | |
| --- | --- |
| What it is | A skill for Claude Code, Codex and Antigravity that audits a screen for AI-looking design and edits it pass by pass |
| Source | https://github.com/heydamir/unslop, by Damir Sokolovsky |
| Reviewed revision (pin this) | `620163eedb3529d9cd23a3994ed8d287d06f760d` (2026-11-15) |
| Licence | CC BY 4.0. Attribution is required, and the skill itself says to keep its credit in any copy or adaptation |
| Contents | `skills/unslop/SKILL.md` and references (text), `scripts/snapshot.mjs` (saves a live page to a file using Playwright and Chrome), `scripts/story.mjs` (renders a video: a local server, Playwright, ffmpeg, deletes its own frames folder), `scripts/story-path.mjs`, tests, a plugin manifest |
| Network and processes | The skill's instructions may call an image-generation tool for hero visuals and may run the scripts, which need `npm install playwright`, a downloaded Chromium and ffmpeg. The plugin install command fetches the latest revision, not a pinned one |

Risks for Echo and how they are handled:
- By default it sets a new "direction" and redesigns a screen. Echo's identity is fixed, so the brief below must be given first and the run kept to an audit.
- It can generate images with a paid tool. Not allowed here: say so in the brief.
- It can run Node scripts and download Chromium. Do not run them. The Echo screens can be reviewed from the source files and from synthetic screenshots taken in the owner's own browser.
- It must never receive company screenshots, source code or private information outside the machine. Use only the synthetic data screens, and only on the owner's computer.

### Instructions for the owner (nothing here was run)

Pin and install for this project only, copying the skill and leaving its scripts out:

```bash
git clone https://github.com/heydamir/unslop.git /tmp/unslop-review
git -C /tmp/unslop-review checkout 620163eedb3529d9cd23a3994ed8d287d06f760d
mkdir -p .claude/skills/unslop
cp -r /tmp/unslop-review/skills/unslop/SKILL.md /tmp/unslop-review/skills/unslop/references .claude/skills/unslop/
cp /tmp/unslop-review/LICENSE .claude/skills/unslop/LICENSE
```

That keeps it project-scoped and pinned, and without `scripts/` nothing can run a browser or ffmpeg. Add the credit "unslop by Damir Sokolovsky, CC BY 4.0, https://github.com/heydamir/unslop" to this file (done below). Then start Claude Code in the project and give it this brief with each use:

> Use /unslop in audit-only mode on the files I name. Echo's visual identity is fixed: keep the pine accent and status colours, the Teams-like shell, the existing navigation and workflows, light and dark. Do not set a new direction, change the palette, rename anything, add glass, gradients, glows or new decoration, or redesign a screen. Do not generate images or call any image tool. Do not run any script, install anything or open a browser. Use only files in this repository. Report findings as a list with file, line and a one-line fix for: spacing, hierarchy, icon consistency, accessibility, clutter, inefficient layout, responsive problems. Change nothing until I approve each item.

Apply it to the new screens first (`product.js`, `admin.js`, `onboard.js`, `notifications.js`, `forms.js` and the rules in `screens.css` after the "version 4" comment).

### What was done instead

A manual review of the new screens against the same categories found and fixed: a block element inside a paragraph that left a loading bar on screen (Administration), a header chip clipped on a phone, label and value columns too narrow on a phone, and a crowded account row now holding the bell. Remaining: the account row at the foot of the menu is tight at the default menu width, and the tables on Administration, Computing and Models are wide and scroll sideways inside their card on a phone.

Attribution: the Unslop skill is by Damir Sokolovsky (@heydamir), licensed CC BY 4.0, https://github.com/heydamir/unslop. Nothing from it is copied into this repository yet.

## 4.1.0: the screens were kept, and Unslop was used by hand

No screen was redesigned and no glass or new visual style was introduced. The two new Administration tabs (Costs, Access) and the repository and support panels reuse the existing components (`ucard`, tables, pills, the shared form dialog) and were looked at in the dark theme with no console errors. Light and dark are both first-class and unchanged. The call screen gained nothing visible except a line about call audio and speaking indicators on the existing tiles.

Unslop is still not installed and none of its scripts were run. Its principles were applied by hand while reviewing the new screens: say what is true in plain words (every state names its real cause; "Switched off" is shown as a state, not hidden), do not decorate empty states, keep one voice, and never show a number nobody recorded. Provenance is unchanged: https://github.com/heydamir/unslop, revision `620163eedb3529d9cd23a3994ed8d287d06f760d` (2026-11-15), CC BY 4.0, credit kept. Installing it for this project only (the steps above) still needs the owner's approval.

