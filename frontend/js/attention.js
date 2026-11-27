import { api } from "./api.js";
import { S, avatar, can, fullName } from "./state.js";
import { $, $$, ago, esc, newKey, notifyChange, toast } from "./util.js";
import { openTask } from "./tasks.js";

/* What needs Krish: requests waiting for approval, blocked work, and finished work waiting for review. Used on Home and beside the Board Room. */

const allClear = text => `<div class="allclear"><i aria-hidden="true">✓</i><span>${esc(text)}</span></div>`;

const approvalCard = a => `<div class="need" data-approval="${a.id}" data-key="${newKey()}">
  <div class="small muted">${esc(a.key)} · ${esc(a.action_label)} · asked by ${esc(fullName(a.requested_by))} ${esc(ago(a.requested_at))}</div>
  <div class="t">${esc(a.summary)}</div>
  ${a.details ? `<div class="small muted">${esc(a.details)}</div>` : ""}
  ${can("approvals")
    ? `<textarea rows="2" maxlength="500" data-note aria-label="A note (optional)" placeholder="A note (optional)"></textarea>
       <div class="acts"><button class="btn" type="button" data-decide="approve">Approve</button><button class="btn quiet" type="button" data-decide="decline">Decline</button></div>`
    : `<p class="small muted lock">Only the administrator can decide this.</p>`}</div>`;

const taskRow = (t, why) => `<button type="button" class="trow s-${t.status}" data-task="${t.id}">
  <span class="key">${esc(t.key)}</span><span class="tt">${esc(t.title)}</span>
  ${why ? `<span class="why">${esc(why)}</span>` : ""}
  <span class="who">${t.owner_id ? avatar(t.owner_id, "sm", false) + esc(fullName(t.owner_id)) : "Nobody yet"}</span></button>`;

const reviewCard = t => `<div class="need review" data-review="${t.id}">
  <div class="t"><a href="#" data-task="${t.id}">${esc(t.key)} · ${esc(t.title)}</a></div>
  <div class="small muted">Finished by ${esc(fullName(t.owner_id))} and waiting for ${esc(fullName(t.reviewer_id))}'s review.</div>
  ${t.reviewer_id === S.me ? `<div class="acts"><button class="btn" type="button" data-review-to="completed">Complete</button><button class="btn quiet" type="button" data-review-to="active">Send Back</button></div>` : ""}</div>`;

export const attentionCount = a => a.approvals.length + a.blocked.length + a.in_review.length;

export function attentionHtml(a) {
  return `<div class="tsec" style="--c:var(--waiting)"><h3><span class="dot"></span>Waiting for Approval${a.approvals.length ? `<span class="n">${a.approvals.length}</span>` : ""}</h3>
      ${a.approvals.length ? a.approvals.map(approvalCard).join("") : allClear("No requests are waiting for approval.")}</div>
    <div class="tsec" style="--c:var(--review)"><h3><span class="dot"></span>Ready for Review${a.in_review.length ? `<span class="n">${a.in_review.length}</span>` : ""}</h3>
      ${a.in_review.length ? a.in_review.map(reviewCard).join("") : allClear("Nothing is waiting for review.")}</div>
    <div class="tsec" style="--c:var(--blocked)"><h3><span class="dot"></span>Blocked Work${a.blocked.length ? `<span class="n">${a.blocked.length}</span>` : ""}</h3>
      ${a.blocked.length ? a.blocked.map(t => taskRow(t, t.blocker)).join("") : allClear("Nothing is blocked.")}</div>`;
}

/* Wire the buttons inside root. `refresh` runs after Krish has decided something. */
export function bindAttention(root, refresh) {
  $$("[data-task]", root).forEach(el => el.onclick = e => { e.preventDefault(); openTask(Number(el.dataset.task), refresh); });
  $$("[data-decide]", root).forEach(b => b.onclick = async () => {
    const card = b.closest("[data-approval]");
    $$("button", card).forEach(x => x.disabled = true);
    try {
      await api(`/approvals/${card.dataset.approval}/decision`, { method: "POST", body: { decision: b.dataset.decide, note: $("[data-note]", card).value.trim() }, key: card.dataset.key });
      toast(b.dataset.decide === "approve" ? "Approved." : "Declined.");
      notifyChange();
      refresh();
    } catch (err) { toast(err.message); $$("button", card).forEach(x => x.disabled = false); }
  });
  $$("[data-review-to]", root).forEach(b => b.onclick = async () => {
    const card = b.closest("[data-review]");
    $$("button", card).forEach(x => x.disabled = true);
    try { await api(`/tasks/${card.dataset.review}`, { method: "PATCH", body: { status: b.dataset.reviewTo } }); toast(b.dataset.reviewTo === "completed" ? "Completed." : "Sent back."); notifyChange(); refresh(); }
    catch (err) { toast(err.message); $$("button", card).forEach(x => x.disabled = false); }
  });
}
