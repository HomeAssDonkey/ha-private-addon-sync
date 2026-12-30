"use strict";

// All URLs are relative so the page works under the Home Assistant ingress path.
const $ = (id) => document.getElementById(id);
const selected = new Set();
let state = null;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value === true) node.setAttribute(key, "");
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

async function api(path, body) {
  const opts = body === undefined
    ? {}
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const resp = await fetch(path, opts);
  let data = null;
  try { data = await resp.json(); } catch { /* empty or non-JSON body */ }
  if (!resp.ok) throw new Error((data && data.error) || `Request failed (${resp.status})`);
  return data;
}

let toastTimer;
function toast(message, isError = false) {
  const t = $("toast");
  t.textContent = message;
  t.classList.toggle("error", isError);
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, isError ? 8000 : 4000);
}

const short = (sha) => (sha ? sha.slice(0, 7) : "");

function ago(seconds) {
  if (!seconds) return "never";
  const diff = Math.max(0, Date.now() / 1000 - seconds);
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return `${Math.floor(diff / 86400)} d ago`;
}

// Two-step confirm without a dialog: first click arms the button, second click runs.
function confirmButton(button, armedLabel, run) {
  const label = button.textContent;
  let timer = null;
  button.addEventListener("click", async () => {
    if (!button.classList.contains("confirming")) {
      button.classList.add("confirming");
      button.textContent = armedLabel;
      timer = setTimeout(() => { button.classList.remove("confirming"); button.textContent = label; }, 4000);
      return;
    }
    clearTimeout(timer);
    button.classList.remove("confirming");
    button.textContent = label;
    await run();
  });
}

async function withBusy(buttons, work) {
  buttons.forEach((b) => { b.disabled = true; });
  try { await work(); } finally { buttons.forEach((b) => { b.disabled = false; }); }
}

/* ---------- Repository list ---------- */

function repoStatus(r) {
  if (r.blocked) return el("span", { class: "chip" }, "Not synced");
  if (r.sync_error) return el("span", { class: "chip err" }, "Sync failed");
  if (!r.installed_sha) return el("span", { class: "chip warn" }, "Not pulled yet");
  if (r.remote_sha && r.remote_sha !== r.installed_sha) return el("span", { class: "chip warn" }, "Update available");
  if (r.remote_sha) return el("span", { class: "chip ok" }, "Up to date");
  return el("span", { class: "chip" }, "Unknown");
}

function updatePullButton() {
  const button = $("pull-selected");
  button.disabled = selected.size === 0;
  button.textContent = selected.size ? `Pull selected (${selected.size})` : "Pull selected";
}

function renderRepos() {
  const box = $("repos");
  box.replaceChildren();
  $("loading").hidden = true;

  const banner = $("banner");
  const problems = [state.login_error, ...(state.discovery_errors || [])].filter(Boolean);
  banner.hidden = !problems.length;
  banner.textContent = problems.length ? `GitHub: ${problems.join(" · ")}` : "";
  $("login").textContent = state.login ? `Signed in as ${state.login}` : "";

  if (!state.repos.length) {
    box.append(el("p", { class: "muted center" }, "No repositories with apps found. Set them under the add-on's Configuration tab."));
  }

  for (const r of state.repos) {
    const checkbox = el("input", {
      type: "checkbox",
      "aria-label": `Select ${r.repo}`,
      disabled: Boolean(r.blocked),
      onchange: (e) => { e.target.checked ? selected.add(r.repo) : selected.delete(r.repo); updatePullButton(); },
    });
    if (r.blocked) selected.delete(r.repo);
    checkbox.checked = selected.has(r.repo);

    const installed = r.addons.length ? r.addons.join(", ") : "no add-ons yet";
    const meta = r.blocked ? [`Skipped: ${r.blocked}`] : [`Installed: ${installed}`];
    if (r.installed_sha) meta.push(`at ${short(r.installed_sha)}`);
    if (!r.blocked) meta.push(`pulled ${ago(r.synced_at)}`);
    if (!r.blocked && r.remote_sha && r.remote_sha !== r.installed_sha) meta.push(`GitHub has ${short(r.remote_sha)}`);

    const card = el("section", { class: "card" },
      el("div", { class: "repo-head" },
        checkbox,
        el("div", { class: "repo-main" },
          el("div", { class: "repo-name" },
            el("a", { href: r.html_url, target: "_blank", rel: "noopener" }, r.repo),
            r.branch ? el("span", { class: "chip mono" }, r.branch) : null,
            repoStatus(r),
          ),
          el("div", { class: "meta" }, meta.join(" · ")),
          r.skipped.map((s) => el("div", { class: "warn-text" }, `Skipped ${s}`)),
          r.sync_error ? el("div", { class: "err-text" }, r.sync_error) : null,
          r.github_error ? el("div", { class: "err-text" }, `GitHub: ${r.github_error}`) : null,
        ),
      ),
    );

    if (r.pulls.length) {
      card.append(el("div", { class: "pulls" }, r.pulls.map((p) =>
        el("button", { class: "pull-row", onclick: () => { location.hash = `#pr/${r.repo}/${p.number}`; } },
          el("span", { class: "pull-num" }, `#${p.number}`),
          el("span", { class: "pull-title" },
            p.title, " ",
            p.draft ? el("span", { class: "chip" }, "Draft") : null,
            p.base !== r.branch ? el("span", { class: "chip" }, `into ${p.base}`) : null,
          ),
          el("span", { class: "pull-meta" }, `${p.author} · ${ago(Date.parse(p.updated_at) / 1000)}`),
        ),
      )));
    } else if (!r.github_error) {
      card.append(el("div", { class: "no-pulls" }, "No open pull requests."));
    }
    box.append(card);
  }

  // Drop selections for repos that are no longer configured.
  for (const name of [...selected]) if (!state.repos.some((r) => r.repo === name)) selected.delete(name);
  updatePullButton();
}

async function loadState() {
  try {
    state = await api("api/state");
    renderRepos();
  } catch (err) {
    $("loading").hidden = true;
    toast(err.message, true);
  }
}

async function pullRepos(repos) {
  const { results } = await api("api/sync", { repos });
  const failed = Object.entries(results).filter(([, r]) => !r.ok);
  const changed = Object.values(results).filter((r) => r.ok && r.changed).length;
  if (failed.length) toast(`Pull failed for ${failed.map(([n]) => n).join(", ")}: ${failed[0][1].error}`, true);
  else if (changed) toast("Pulled. Updates will show in the add-on store shortly.");
  else toast("Pulled. Everything was already up to date.");
}

$("pull-selected").addEventListener("click", (e) =>
  withBusy([e.target, $("refresh")], async () => {
    e.target.textContent = "Pulling…";
    try {
      await pullRepos([...selected]);
      selected.clear();
    } catch (err) {
      toast(err.message, true);
    }
    await loadState();
  }).then(updatePullButton),
);

$("refresh").addEventListener("click", (e) => withBusy([e.target], loadState));

/* ---------- Pull request view ---------- */

function diffTable(patch) {
  const rows = [];
  let oldLine = 0;
  let newLine = 0;
  for (const line of patch.replace(/\n$/, "").split("\n")) {
    const hunk = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(line);
    if (hunk) {
      oldLine = Number(hunk[1]);
      newLine = Number(hunk[2]);
      rows.push(el("tr", { class: "hunk" }, el("td", { class: "num" }), el("td", { class: "num" }), el("td", { class: "code" }, line)));
    } else if (line.startsWith("+")) {
      rows.push(el("tr", { class: "add" }, el("td", { class: "num" }), el("td", { class: "num" }, newLine++), el("td", { class: "code" }, line)));
    } else if (line.startsWith("-")) {
      rows.push(el("tr", { class: "del" }, el("td", { class: "num" }, oldLine++), el("td", { class: "num" }), el("td", { class: "code" }, line)));
    } else if (line.startsWith("\\")) {
      rows.push(el("tr", {}, el("td", { class: "num" }), el("td", { class: "num" }), el("td", { class: "code muted" }, line)));
    } else {
      rows.push(el("tr", {}, el("td", { class: "num" }, oldLine++), el("td", { class: "num" }, newLine++), el("td", { class: "code" }, line)));
    }
  }
  return el("div", { class: "diff-wrap" }, el("table", { class: "diff" }, el("tbody", {}, rows)));
}

function fileBlock(f) {
  const name = f.previous_filename && f.previous_filename !== f.filename
    ? `${f.previous_filename} → ${f.filename}` : f.filename;
  return el("details", { class: "file", open: true },
    el("summary", {},
      el("span", { class: "file-name mono" }, name),
      el("span", { class: "chip" }, f.status),
      el("span", { class: "adds" }, `+${f.additions}`),
      el("span", { class: "dels" }, `−${f.deletions}`),
    ),
    f.patch
      ? diffTable(f.patch)
      : el("div", { class: "no-diff" }, "No text diff (binary or too large). ",
          f.blob_url ? el("a", { href: f.blob_url, target: "_blank", rel: "noopener" }, "View on GitHub") : null),
  );
}

function renderPull(pr) {
  const view = $("pull-view");
  $("title").textContent = `${pr.title} #${pr.number}`;

  const approve = el("button", { class: "btn ok" }, "Approve");
  const method = el("select", { "aria-label": "Merge method" },
    el("option", { value: "merge" }, "Merge commit"),
    el("option", { value: "squash" }, "Squash and merge"),
    el("option", { value: "rebase" }, "Rebase and merge"),
  );
  const tracked = state && state.repos.find((r) => r.repo.toLowerCase() === pr.repo.toLowerCase());
  const pullsTracked = tracked && !tracked.blocked && tracked.branch === pr.base;
  const pullAfter = el("input", { type: "checkbox" });
  pullAfter.checked = Boolean(pullsTracked);
  const merge = el("button", { class: "btn primary" }, "Merge");
  const close = el("button", { class: "btn danger" }, "Close");
  const buttons = [approve, merge, close];

  const open = pr.state === "open";
  if (!open) buttons.forEach((b) => { b.disabled = true; });
  if (pr.is_own) {
    approve.disabled = true;
    approve.title = "GitHub doesn't let you approve your own pull request.";
  }
  if (pr.draft) {
    merge.disabled = true;
    merge.title = "Draft pull requests can't be merged. Mark it ready on GitHub first.";
  }

  approve.addEventListener("click", () => withBusy(buttons, async () => {
    try {
      await api(`api/repos/${pr.repo}/pulls/${pr.number}/approve`, {});
      toast(`Approved #${pr.number}.`);
    } catch (err) { toast(err.message, true); }
  }));

  confirmButton(merge, "Confirm merge", () => withBusy(buttons, async () => {
    try {
      await api(`api/repos/${pr.repo}/pulls/${pr.number}/merge`, { method: method.value });
      if (pullAfter.checked) {
        toast(`Merged #${pr.number}. Pulling ${pr.repo}…`);
        await pullRepos([tracked.repo]);
      } else {
        toast(`Merged #${pr.number}.`);
      }
      location.hash = "";
    } catch (err) { toast(err.message, true); }
  }));

  confirmButton(close, "Confirm close", () => withBusy(buttons, async () => {
    try {
      await api(`api/repos/${pr.repo}/pulls/${pr.number}/close`, {});
      toast(`Closed #${pr.number}.`);
      location.hash = "";
    } catch (err) { toast(err.message, true); }
  }));

  const hints = [];
  if (pr.is_own) hints.push("You opened this pull request, so GitHub won't let you approve it; you can still merge it.");
  if (pr.draft) hints.push("This is a draft. Mark it ready for review on GitHub before merging.");
  if (pr.mergeable === false) hints.push("GitHub reports merge conflicts. Resolve them on GitHub before merging.");
  if (!pullsTracked && tracked && !tracked.blocked) hints.push(`This merges into ${pr.base}, but the add-on pulls ${tracked.branch}.`);

  view.replaceChildren(
    el("section", { class: "card" },
      el("div", { class: "pr-head" },
        el("div", { class: "pr-meta" },
          el("span", {}, pr.repo),
          el("span", {}, `${pr.author} wants to merge `, el("code", {}, pr.head), " into ", el("code", {}, pr.base)),
          el("span", {}, `${pr.changed_files} files `, el("span", { class: "adds" }, `+${pr.additions}`), " ", el("span", { class: "dels" }, `−${pr.deletions}`)),
          pr.draft ? el("span", { class: "chip" }, "Draft") : null,
          !open ? el("span", { class: "chip" }, pr.merged ? "Merged" : "Closed") : null,
          el("a", { href: pr.html_url, target: "_blank", rel: "noopener" }, "Open on GitHub"),
        ),
        pr.body ? el("div", { class: "pr-body" }, pr.body) : null,
      ),
      open ? el("div", { class: "pr-actions" },
        approve,
        el("span", { class: "spacer" }),
        method,
        tracked && !tracked.blocked ? el("label", {}, pullAfter, "Pull after merge") : null,
        merge,
        close,
        hints.length ? el("div", { class: "hint" }, hints.join(" ")) : null,
      ) : null,
    ),
    ...pr.files.map(fileBlock),
  );
}

async function showPull(repo, number) {
  const view = $("pull-view");
  view.replaceChildren(el("p", { class: "muted center" }, "Loading pull request…"));
  try {
    if (!state) state = await api("api/state").catch(() => null);
    renderPull(await api(`api/repos/${repo}/pulls/${number}`));
  } catch (err) {
    view.replaceChildren(el("p", { class: "err-text center" }, err.message));
  }
}

/* ---------- Routing ---------- */

function route() {
  const match = /^#pr\/([^/]+\/[^/]+)\/(\d+)$/.exec(location.hash);
  $("list-view").hidden = Boolean(match);
  $("pull-view").hidden = !match;
  $("list-actions").hidden = Boolean(match);
  $("back").hidden = !match;
  window.scrollTo(0, 0);
  if (match) {
    showPull(match[1], match[2]);
  } else {
    $("title").textContent = "Add-on Sync";
    loadState();
  }
}

$("back").addEventListener("click", () => { location.hash = ""; });
window.addEventListener("hashchange", route);
route();
