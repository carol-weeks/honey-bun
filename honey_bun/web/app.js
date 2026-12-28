// Honey Bun in a phone's browser, and inside the Android app.
// Copyright (C) 2026 Carol and Josh (jhdrummer3). AGPL-3.0-or-later.
// Every screen is a heading and ordinary links, buttons and boxes, for VoiceOver
// and TalkBack. Words from other people only ever go in as text, never as HTML.
"use strict";
const main = document.getElementById("main"), nav = document.getElementById("nav");
const MAY = { owner: "you own it", edit: "you can look and change", view: "you can only look" };
const ROLE = { owner: "the owner", edit: "can look and change", view: "can only look" };
let token = localStorage.getItem("honey-bun-token") || "", me = null, overview = null;
let screen = 0;                     // goes up with every screen, so late answers are dropped
let heard = null;                   // sign ups and invitations that were announced

class Problem extends Error {
  constructor(message, code = "") { super(message); this.code = code; }
}

// ---------- the server ----------
async function api(method, path, body) {
  let r, data;
  const mine = token;
  try {
    r = await fetch("../api/" + path, { method, cache: "no-store", credentials: "omit",
      headers: { ...(token && { Authorization: "Bearer " + token }), ...(body && { "Content-Type": "application/json" }) },
      body: body && JSON.stringify(body) });
    data = await r.json();
  } catch (e) { throw new Problem("Honey Bun did not get an answer. Check your internet connection.", "offline"); }
  if (!r.ok) {
    if (r.status === 401 && mine && mine === token) { forget(); go("#/sign-in"); say("Please sign in again."); }
    throw new Problem(data.error || "That did not work.", data.code);
  }
  return data;
}
const get = path => api("GET", path), post = (path, body = {}) => api("POST", path, body);
function remember(t) { token = t; localStorage.setItem("honey-bun-token", t); }
function forget() { token = ""; me = overview = heard = null; localStorage.removeItem("honey-bun-token"); }

// ---------- small helpers ----------
function h(tag, props = {}, ...inside) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "on") e.addEventListener(tag === "form" ? "submit" : "click", v);
    else if (v === true) e.setAttribute(k, "");
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  e.append(...inside.flat(Infinity).filter(x => x != null && x !== false));
  return e;
}
let quiet = 0;
function say(words) {
  const box = document.getElementById("say");
  clearTimeout(quiet);
  box.textContent = "";
  setTimeout(() => { box.textContent = words; }, 60);       // the same words are said again too
  quiet = setTimeout(() => { box.textContent = ""; }, 12000);
}
const go = hash => { if (location.hash === hash) show(); else location.hash = hash; };
const link = (...parts) => "#/" + parts.map(encodeURIComponent).join("/");
const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const last = path => path.split("/").pop();
const above = path => path.split("/").slice(0, -1).join("/");
function size(n) {
  if (n < 1000) return count(n, "byte");
  for (const unit of ["KB", "MB", "GB", "TB"]) { n /= 1000; if (n < 1000 || unit === "TB") return `${+n.toFixed(1)} ${unit}`; }
}
function when(t) {
  const d = new Date(t * 1000), clock = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const day = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((day(new Date()) - day(d)) / 86400000);
  return (days === 0 ? "today" : days === 1 ? "yesterday" : d.toLocaleDateString([], { month: "long", day: "numeric", year: "numeric" })) + " at " + clock;
}
const andList = a => a.length < 2 ? a.join("") : a.slice(0, -1).join(", ") + " and " + a[a.length - 1];

/** A new screen: its heading gets the focus, so a screen reader starts there. */
function put(title, ...parts) {
  document.title = title + ", Honey Bun";
  const head = h("h1", { tabindex: "-1" }, title);
  main.replaceChildren(head, ...parts.flat(Infinity).filter(Boolean));
  nav.hidden = !token;
  scrollTo(0, 0);
  head.focus({ preventScroll: true });
}
const button = (words, on, look = "") => h("button", { type: "button", class: look, on }, words);
const a = (words, href, look = "button") => h("a", { href, class: look }, words);
const items = (list, empty) => list.length ? h("ul", {}, list.map(x => h("li", {}, x))) : h("p", {}, empty);

/** Lines that can change while somebody reads them: the ones that stay keep
    their place, so VoiceOver and TalkBack do not lose theirs. */
function refill(ul, rows) {                 // rows: [key, words, href]
  const old = new Map([...ul.children].map(li => [li.dataset.key, li]));
  let at = ul.firstElementChild;
  for (const [key, words, href] of rows) {
    let li = old.get(key);
    if (li) old.delete(key);
    else { li = h("li", { "data-key": key }, a("", href)); }
    const x = li.firstElementChild;
    if (x.textContent !== words) x.textContent = words;
    if (x.getAttribute("href") !== href) x.setAttribute("href", href);
    if (li === at) at = at.nextElementSibling; else ul.insertBefore(li, at);
  }
  for (const li of old.values()) li.remove();
}

/** Does something, says how it went, and never does it twice at once. */
let busy = false;
async function act(work, words, next) {
  if (busy) return;
  busy = true;
  try {
    const result = await work();
    const said = typeof words === "function" ? words(result) : words;
    if (next) go(next); else await show();
    if (said) say(said);
  } catch (e) { trouble(e); } finally { busy = false; }
}
function trouble(e) {
  if (!(e instanceof Problem)) { console.error(e); e = new Problem("Something went wrong in Honey Bun."); }
  if (e.code === "sign-in") return;
  const old = main.querySelector(".problem");
  if (old) old.remove();
  const box = h("p", { class: "problem", role: "alert", tabindex: "-1" }, e.message);
  main.firstElementChild ? main.firstElementChild.after(box) : main.append(box);
  box.focus();
}

/** fields: [name, label, { type, value, hint, options, auto }] */
let fieldNumber = 0;
function form(fields, ok, work) {
  const boxes = {};
  const parts = fields.map(([name, label, o = {}]) => {
    const id = "box" + ++fieldNumber;
    if (o.type === "checkbox") {
      boxes[name] = h("input", { type: "checkbox", id, checked: !!o.value });
      return h("label", { for: id }, boxes[name], label);
    }
    boxes[name] = o.options ? h("select", { id }, o.options.map(([v, w]) => h("option", { value: v, selected: v === o.value }, w)))
      : h("input", { id, type: o.type || "text", autocomplete: o.auto || "off", "aria-describedby": o.hint && id + "h",
        autocapitalize: ["username", "email", "address"].includes(name) ? "none" : null, autocorrect: name === "username" ? "off" : null });
    if (!o.options) boxes[name].value = o.value || "";
    return [h("label", { for: id }, label), o.hint && h("span", { class: "hint", id: id + "h" }, o.hint), boxes[name]];
  });
  return h("form", { novalidate: true, on: async e => {
    e.preventDefault();
    if (busy) return;
    busy = true;
    try {
      const v = {};
      for (const k in boxes) v[k] = boxes[k].type === "checkbox" ? boxes[k].checked : boxes[k].type === "password" ? boxes[k].value : boxes[k].value.trim();
      await work(v);
    } catch (err) { trouble(err); } finally { busy = false; }
  } }, parts, h("button", { type: "submit", class: "main" }, ok));
}
const samePassword = v => { if (v.password !== v.again) throw new Problem("The two passwords are not the same."); };

// ---------- without an account ----------
const views = {};
views["sign-in"] = () => put("Sign in to Honey Bun",
  form([["username", "User name", { auto: "username" }], ["password", "Password", { type: "password", auto: "current-password" }]], "Sign in", async v => {
    remember((await post("sign-in", v)).token);
    go("#/");
  }),
  h("h2", {}, "No account yet?"), a("Sign up", "#/sign-up"),
  h("p", {}, "If you got an invitation by email, open the link in that email. You can make your account there."),
  /iPhone|iPad|iPod/.test(navigator.userAgent) && !navigator.standalone && h("p", {},
    "To keep Honey Bun on your iPhone like an app: in Safari, choose Share, then Add to Home Screen."));

views["sign-up"] = () => put("Sign up for Honey Bun",
  h("p", {}, "The person who runs Honey Bun is asked to let you in. After that you can sign in."),
  form([["name", "Your name, as others see it", { auto: "name" }], ["email", "Your email address", { type: "email", auto: "email" }],
    ["username", "Choose a user name", { auto: "username", hint: "3 to 30 letters or numbers, with no spaces." }],
    ["password", "Choose a password", { type: "password", auto: "new-password", hint: "At least 10 letters. Three or four words together work well." }],
    ["again", "The password again", { type: "password", auto: "new-password" }]], "Sign up", async v => {
    samePassword(v);
    await post("sign-up", v);
    put("You signed up", h("p", {}, "The person who runs Honey Bun is asked to let you in. After that you can sign in here."), a("Sign in", "#/sign-in"));
  }),
  a("I have an account", "#/sign-in"));

// ---------- the shared folders ----------
function folderRows() {
  return [
    ...(overview.signups || []).map(s => ["s" + s.id, `Sign up: ${s.name} wants an account`, link("person", s.id)]),
    ...overview.invitations.map(i => ["i" + i.id, `Invitation: ${i.from.name} wants to share ${i.name} with you`, link("invitation", i.id)]),
    ...overview.folders.map(f => {
      const others = f.people.filter(p => p.username !== me.username).map(p => p.name + (p.joined ? "" : ", who has not answered yet"));
      if (!others.length) others.push(...f.emails.filter(e => e.email).map(e => e.email + ", who has not answered yet"));
      const who = f.yours ? (others.length ? "shared with " + andList(others) : "only you can see it") : `from ${f.owner.name}, ${MAY[f.role]}`;
      return ["f" + f.id, `${f.name}, ${who}, ${count(f.files, "file")}, ${size(f.size)}`, link("f", f.id)];
    })];
}
views[""] = async () => {
  await load();
  const ul = h("ul", { id: "folders" });
  refill(ul, folderRows());
  put("Shared folders", ul, h("h2", {}, "More"), a("New shared folder", "#/new"));
};
async function load() {
  if (!me) me = await get("me");
  overview = await get("folders");
  news();
}
function news() {
  const all = [...(overview.signups || []).map(s => ["s" + s.id, `${s.name} wants an account.`]),
    ...overview.invitations.map(i => ["i" + i.id, `${i.from.name} wants to share ${i.name} with you.`])];
  const fresh = heard ? all.filter(([k]) => !heard.has(k)) : [];
  heard = new Set(all.map(([k]) => k));
  if (fresh.length) say(fresh.map(([, w]) => w).join(" ") + " It is in Shared folders.");
}
async function folder(id) {
  if (!overview) await load();
  let f = overview.folders.find(x => x.id === +id);
  if (!f) { await load(); f = overview.folders.find(x => x.id === +id); }
  if (!f) throw new Problem("That folder is not shared with you any more.");
  return f;
}
views.new = () => put("New shared folder", h("p", {}, "Only you can see the folder until you share it with somebody."),
  form([["name", "Name"]], "Make it", async v => {
    const { id } = await post("folders", v);
    overview = null;
    go(link("f", id)); say(`Made the folder ${v.name}.`);
  }));
views.invitation = async id => {
  await load();
  const i = overview.invitations.find(x => x.id === +id);
  if (!i) throw new Problem("That invitation is not there any more.");
  const answer = (yes, words) => act(() => post(`folders/${i.id}/answer`, { yes }), words, "#/");
  put("Invitation", h("p", {}, `${i.from.name} wants to share the folder ${i.name} with you. If you say yes, ${MAY[i.role]}.`),
    items([button("Yes, join", () => answer(true, `You joined ${i.name}.`), "main"), button("No, thanks", () => answer(false, "You said no to the invitation."))]));
};
views.person = async id => {
  await load();
  const s = (overview.signups || []).find(x => x.id === +id);
  if (!s) throw new Problem("Somebody answered that already.");
  const answer = (yes, words) => act(() => post("admin/sign-up", { id: s.id, yes }), words, "#/");
  put("Sign up", h("p", {}, `${s.name} wants an account. User name ${s.username}, email address ${s.email}. The email address was not checked. Only say yes if you know this person.`),
    items([button("Yes, let them in", () => answer(true, r => `${s.name} has an account now. ` + (r.sent ? "They got an email about it." : "Please tell them that they can sign in.")), "main"),
      button("No", () => answer(false, `You said no to ${s.name}.`))]));
};

// ---------- files ----------
let files = [], filesOf = null;
async function loadFiles(id) { const d = await get(`folders/${id}/files`); files = d.files; filesOf = +id; return d; }
function fileRows(id, here) {
  const start = here ? here + "/" : "";
  return files.filter(r => r.path.startsWith(start) && r.path.length > start.length && !r.path.slice(start.length).includes("/"))
    .sort((x, y) => (x.kind !== "dir") - (y.kind !== "dir") || x.path.localeCompare(y.path))
    .map(r => {
      if (r.kind === "dir") {
        const n = files.filter(x => x.kind === "file" && x.path.startsWith(r.path + "/")).length;
        return ["d" + r.path, `${last(r.path)}, folder, ${count(n, "file")}`, link("f", id, r.path)];
      }
      return ["f" + r.path, `${last(r.path)}, ${size(r.size)}, from ${r.by}, ${when(r.at)}`, link("file", id, r.path)];
    });
}
views.f = async (id, here = "") => {
  const f = await folder(id);
  await loadFiles(id);
  if (here && !files.some(r => r.path === here && r.kind === "dir")) throw new Problem("That folder is not there any more.");
  const ul = h("ul", { id: "files" });
  refill(ul, fileRows(id, here));
  const change = f.role !== "view", picker = h("input", { type: "file", multiple: true, id: "picker" });
  picker.addEventListener("change", () => { const got = [...picker.files]; picker.value = ""; addFiles(f, here, got); });
  put(here ? last(here) : f.name,
    here ? a(`Back to ${above(here) ? last(above(here)) : f.name}`, above(here) ? link("f", id, above(here)) : link("f", id)) : a("Back to shared folders", "#/"),
    h("h2", {}, "Files"), ul, h("p", { id: "none", hidden: ul.children.length > 0 }, "This folder is empty."),
    change && [h("h2", {}, "Add"), h("label", { for: "picker" }, "Add files from this phone"), picker, h("p", {}, a("Make a folder here", link("make", id, here)))],
    h("h2", {}, "This shared folder"),
    items([f.yours && a("Share with somebody", link("share", id)), a("People in this folder", link("people", id)),
      a("Recent activity", link("activity", id)), a("Deleted files", link("deleted", id)),
      here && change && a("Rename this folder", link("rename", id, here)), here && change && button("Delete this folder and everything in it", () => remove(f, files.find(r => r.path === here))),
      !here && f.yours && a("Rename the shared folder", link("name", id)),
      !here && button(f.yours ? "Delete the shared folder" : "Leave the shared folder", () => leave(f))].filter(Boolean)));
};
async function addFiles(f, here, got) {
  if (!got.length || busy) return;
  const start = here ? here + "/" : "", there = p => files.find(r => r.path.normalize().toLowerCase() === p.normalize().toLowerCase());
  const taken = got.filter(x => there(start + x.name));
  if (taken.length && !confirm(`${andList(taken.map(x => x.name))}: there is a file with that name already. Replace? The earlier version is kept for 30 days.`)) return;
  await act(async () => {
    for (const [n, x] of got.entries()) {
      say(`Sending ${x.name}, ${n + 1} of ${got.length}.`);
      const path = start + x.name, q = `path=${encodeURIComponent(path)}&base=${(there(path) || { rev: 0 }).rev}`;
      await get(`folders/${f.id}/room?${q}&size=${x.size}`);
      await send(`../api/folders/${f.id}/file?${q}&mtime=${x.lastModified / 1000}`, x);
    }
    overview = null;
  }, `Added ${count(got.length, "file")}.`);
}
function send(url, file) {
  return new Promise((done, fail) => {
    const x = new XMLHttpRequest();
    let told = 0;
    x.open("PUT", url);
    x.setRequestHeader("Authorization", "Bearer " + token);
    x.setRequestHeader("X-Sha256", "none");
    x.upload.onprogress = e => {
      const part = Math.floor(e.loaded / e.total * 4) * 25;
      if (e.total > 5e6 && part > told && part < 100) { told = part; say(`${file.name}: ${part} percent sent.`); }
    };
    x.onerror = () => fail(new Problem(`The connection was cut while sending ${file.name}.`));
    x.onload = () => {
      let d = {};
      try { d = JSON.parse(x.responseText); } catch (e) { /* told below */ }
      x.status === 200 ? done(d) : fail(new Problem(d.error || `${file.name} was not sent.`, d.code));
    };
    x.send(file);
  });
}
async function entry(id, path) {
  await loadFiles(id);
  const r = files.find(x => x.path === path);
  if (!r) throw new Problem("That file is not there any more.");
  return r;
}
views.file = async (id, path) => {
  const f = await folder(id), r = await entry(id, path);
  const { ticket } = await post(`folders/${id}/ticket`, { path });
  const change = f.role !== "view", up = above(path);
  put(last(path), a(`Back to ${up ? last(up) : f.name}`, up ? link("f", id, up) : link("f", id)),
    h("p", {}, `${size(r.size)}, from ${r.by}, ${when(r.at)}`),
    items([h("a", { class: "button main", href: "../d/" + ticket, target: "_blank", rel: "noopener" }, "Open or save this file"),
      change && a("Rename", link("rename", id, path)), change && a("Move", link("move", id, path)),
      a("Earlier versions", link("versions", id, path)), change && button("Delete", () => remove(f, r))].filter(Boolean)));
};
function remove(f, r) {
  const all = f.people.length > 1 ? " for everybody in the folder" : "", inside = r.kind === "dir" ? " and everything in it" : "", up = above(r.path);
  if (confirm(`Delete ${last(r.path)}${inside}${all}? You can bring it back for ${me.keep_days} days.`))
    act(async () => { await post(`folders/${f.id}/delete`, { path: r.path, base: r.rev }); overview = null; }, `Deleted ${last(r.path)}.`, up ? link("f", f.id, up) : link("f", f.id));
}
views.make = async (id, here = "") => {
  const f = await folder(id), back = here ? link("f", id, here) : link("f", id);
  put("Make a folder", a(`Back to ${here ? last(here) : f.name}`, back), form([["name", "Name"]], "Make it", async v => {
    await post(`folders/${id}/make-dir`, { path: (here ? here + "/" : "") + v.name });
    go(back); say(`Made the folder ${v.name}.`);
  }));
};
views.rename = async (id, path) => {
  const r = await entry(id, path), up = above(path);
  put("Rename " + last(path), form([["name", "New name", { value: last(path) }]], "Rename", async v => {
    const to = (up ? up + "/" : "") + v.name;
    await post(`folders/${id}/move`, { path, to });
    go(link(r.kind === "dir" ? "f" : "file", id, to)); say(`Renamed to ${v.name}.`);
  }));
};
views.move = async (id, path) => {
  const f = await folder(id), r = await entry(id, path), up = above(path);
  const places = [["", `The top of ${f.name}`], ...files.filter(x => x.kind === "dir" && x.path !== r.path && !x.path.startsWith(r.path + "/")).map(x => [x.path, x.path.replaceAll("/", ", then ")])].filter(([p]) => p !== up);
  put("Move " + last(path), places.length ? form([["to", "Move it to", { options: places }]], "Move", async v => {
    await post(`folders/${id}/move`, { path, to: (v.to ? v.to + "/" : "") + last(path) });
    go(v.to ? link("f", id, v.to) : link("f", id)); say(`Moved ${last(path)}.`);
  }) : h("p", {}, "There is no other folder in this shared folder."), a("Back to the file", link("file", id, path)));
};
const restore = (id, v, words, next) => act(async () => { await post(`folders/${id}/restore`, { id: v.id }); overview = null; }, words, next);
views.versions = async (id, path) => {
  const f = await folder(id), { files: old } = await get(`folders/${id}/versions?path=${encodeURIComponent(path)}`);
  put("Earlier versions of " + last(path), a("Back to the file", link("file", id, path)),
    items(old.map(v => { const w = `From ${v.by}, ${when(v.at)}, ${size(v.size)}`; return f.role === "view" ? w : button("Bring back: " + w, () => restore(id, v, "The earlier version is back.", link("file", id, path))); }), "There are no earlier versions."));
};
views.deleted = async id => {
  const f = await folder(id), { files: old } = await get(`folders/${id}/deleted`);
  put("Deleted files in " + f.name, a("Back to " + f.name, link("f", id)),
    items(old.map(v => { const w = `${v.path}, deleted by ${v.gone_by}, ${when(v.gone_at)}`; return f.role === "view" ? w : button("Bring back: " + w, () => restore(id, v, `${last(v.path)} is back.`)); }), "No files were deleted in the last 30 days."));
};
views.activity = async id => {
  const f = await folder(id), { activity } = await get(`folders/${id}/activity`);
  put("Recent activity in " + f.name, a("Back to " + f.name, link("f", id)), items(activity.map(x => `${x.who} ${x.action} ${x.item}, ${when(x.at)}`), "Nothing yet."));
};

// ---------- people ----------
const ROLES = [["edit", "Look and change: add, change and delete files"], ["view", "Only look"]];
/** Invites by email. Without an email account on the server, the phone's own mail opens. */
async function invite(v, words) {
  const server = new URL("..", location.href).href;
  const r = await post("email-invites", { ...v, server });
  overview = null;
  if (r.sent) return put("Invited", h("p", {}, `The invitation is sent to ${v.email}.`), a("Shared folders", "#/"));
  const letter = `mailto:${encodeURIComponent(v.email)}?subject=${encodeURIComponent(r.subject)}&body=${encodeURIComponent(r.words.replaceAll("\n", "\r\n"))}`;
  put("Almost done", h("p", {}, `The invitation to ${v.email} is ready. Open it in your mail app, and press Send there.`),
    h("p", {}, h("a", { class: "button main", href: letter }, "Open the email")), a("Shared folders", "#/"));
}
views.share = async id => {
  const f = await folder(id), { people } = await get("people");
  const others = people.filter(p => !f.people.some(x => x.username === p.username));
  put("Share " + f.name, a("Back to " + f.name, link("f", id)), h("h2", {}, "By email"),
    form([["email", "Email address", { type: "email", auto: "email" }], ["role", "What they may do", { options: ROLES }]], "Invite by email", v => invite({ ...v, folder: f.id })),
    others.length > 0 && [h("h2", {}, "Somebody on Honey Bun"), form([["username", "Person", { options: others.map(p => [p.username, `${p.name}, user name ${p.username}`]) }], ["role", "What they may do", { options: ROLES }]], "Invite", async v => {
      await post(`folders/${id}/share`, v);
      overview = null;
      go(link("people", id)); say(`${others.find(p => p.username === v.username).name} is invited.`);
    })]);
};
views.people = async id => {
  await load();
  const f = await folder(id), back = () => { overview = null; };
  const one = p => {
    const words = `${p.name}, ${ROLE[p.role]}${p.joined ? "" : ", has not answered yet"}`;
    if (!f.yours || p.role === "owner") return h("li", {}, words);
    const other = p.role === "edit" ? "view" : "edit";
    return h("li", {}, words, button(`Let ${p.name} ${other === "edit" ? "change files too" : "only look"}`, () => act(async () => { await post(`folders/${id}/share`, { username: p.username, role: other }); back(); }, `${p.name} ${ROLE[other]}.`)),
      button(`Take ${p.name} out`, () => confirm(`Take ${p.name} out of ${f.name}?`) && act(async () => { await post(`folders/${id}/remove-person`, { username: p.username }); back(); }, `${p.name} is not in the folder any more.`)));
  };
  put("People in " + f.name, a("Back to " + f.name, link("f", id)), h("ul", {}, f.people.map(one),
    f.emails.filter(e => e.email).map(e => h("li", {}, `${e.email}, invited by email, has not answered yet`,
      button(`Take back the invitation to ${e.email}`, () => act(async () => { await post(`folders/${id}/cancel-email`, { email: e.email }); back(); }, "The invitation is taken back."))))),
  f.yours && a("Share with somebody", link("share", id)));
};
views.name = async id => {
  const f = await folder(id);
  put("Rename " + f.name, form([["name", "New name", { value: f.name }]], "Rename", async v => {
    await post(`folders/${id}/rename`, v);
    overview = null;
    go(link("f", id)); say(`The folder is now called ${v.name}.`);
  }));
};
function leave(f) {
  if (f.yours ? confirm(`Delete the shared folder ${f.name} with its ${count(f.files, "file")}, for everybody? The server does not keep a copy.`)
    : confirm(`Leave ${f.name}? To come back, ${f.owner.name} has to invite you again.`))
    act(() => f.yours ? api("DELETE", "folders/" + f.id) : post(`folders/${f.id}/remove-person`, { username: me.username }), f.yours ? `Deleted ${f.name}.` : `You left ${f.name}.`, "#/");
}

// ---------- account ----------
views.account = async () => {
  me = await get("me");
  put("Account", h("p", {}, `${me.name}, user name ${me.username}. You use ${size(me.used)} of your ${size(me.space)}.`),
    items([me.admin && a("Invite somebody to Honey Bun by email", "#/invite"), a("Change my password", "#/password"),
      button("Sign out", () => act(async () => { try { await post("sign-out"); } finally { forget(); } }, "You are signed out.", "#/sign-in"))].filter(Boolean)));
};
views.invite = () => put("Invite somebody", h("p", {}, "They get an email with a link to accept."),
  form([["email", "Email address", { type: "email", auto: "email" }]], "Invite", v => invite(v)));
views.password = () => put("Change my password", h("p", {}, "Your other phones and computers are signed out."),
  form([["old", "Your password now", { type: "password", auto: "current-password" }], ["password", "A new password", { type: "password", auto: "new-password", hint: "At least 10 letters." }],
    ["again", "The new password again", { type: "password", auto: "new-password" }]], "Change it", async v => {
    samePassword(v);
    remember((await post("me/password", { old: v.old, password: v.password })).token);
    go("#/account"); say("Your password is changed.");
  }));

// ---------- which screen ----------
function where() {
  try { return location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent); } catch (e) { return [""]; }
}
async function show() {
  const mine = ++screen;
  let [name, ...rest] = where();
  if (!token && !["sign-in", "sign-up"].includes(name)) return location.replace("#/sign-in");
  if (token && ["sign-in", "sign-up"].includes(name)) return location.replace("#/");
  const slow = setTimeout(() => say("Loading."), 1200);
  try {
    await (Object.hasOwn(views, name) ? views[name] : views[""])(...rest);
  } catch (e) {
    if (mine !== screen || !token && name !== "sign-in" && name !== "sign-up") return;
    put("Honey Bun", a("Back to shared folders", "#/"), button("Try again", () => show()));
    trouble(e);
  } finally { clearTimeout(slow); }
}
addEventListener("hashchange", show);

/** Waits for the server to say that something changed, while the screen is on. */
async function listen() {
  let mark = "", pause = 0;
  for (;;) {
    if (pause) await new Promise(r => setTimeout(r, pause));
    pause = 0;
    if (!token || document.hidden) { mark = ""; pause = 1500; continue; }
    try {
      const got = (await get("wait?mark=" + encodeURIComponent(mark))).mark;
      if (got !== mark && mark && !busy) await update();
      mark = got;
    } catch (e) { pause = 8000; }
  }
}
async function update() {
  const mine = screen, [name, id, here = ""] = where();
  await load();
  if (name === "f" && filesOf === +id && overview.folders.some(f => f.id === +id)) await loadFiles(id);
  if (mine !== screen) return;
  const folders = document.getElementById("folders"), list = document.getElementById("files");
  if (folders) refill(folders, folderRows());
  if (list && name === "f") { refill(list, fileRows(id, here)); document.getElementById("none").hidden = list.children.length > 0; }
}
show();
listen();
