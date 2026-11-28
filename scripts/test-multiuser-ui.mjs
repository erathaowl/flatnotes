import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { randomUUID } from "node:crypto";
import { attachmentUrl, attachmentRenderer, scopeAttachmentLinks, unScopeAttachmentLinks } from "../client/attachmentLinks.js";

const source = readFileSync(new URL("../client/tokenStorage.js", import.meta.url), "utf8");
class Storage {
  getItem(key) { return Object.hasOwn(this, key) ? this[key] : null; }
  setItem(key, value) { this[key] = String(value); }
  removeItem(key) { delete this[key]; }
}
const localStorage = new Storage();
const cookies = [];
function tab(path = "/") {
  const listeners = new Map();
  const events = [];
  const document = {
    querySelector: () => ({ getAttribute: () => path }),
    set cookie(value) { cookies.push(value); },
  };
  const context = vm.createContext({
    document, localStorage, sessionStorage: new Storage(), location: { protocol: "https:" },
    crypto: { randomUUID }, encodeURIComponent,
    CustomEvent: class { constructor(type, data) { this.type = type; this.detail = data.detail; } },
    window: {
      addEventListener: (type, callback) => listeners.set(type, callback),
      dispatchEvent: (event) => events.push(event),
    },
  });
  vm.runInContext(source.replace(/export /g, "") +
    "\nthis.api = { storageKey, storeToken, getStoredToken, loadStoredToken, clearStoredToken, clearAccountDrafts, isCurrentTokenStored, getSessionGeneration, isCurrentSession };", context);
  return { ...context, listeners, events };
}

const first = tab();
first.api.storeToken("account-a", true);
assert.equal(first.api.getStoredToken(), "account-a");
assert.equal(first.api.isCurrentTokenStored(), true);
const second = tab();
second.api.loadStoredToken();
assert.equal(second.api.getStoredToken(), "account-a");
const oldGeneration = second.api.getSessionGeneration();
first.api.storeToken("account-b", false);
assert.equal(localStorage.getItem(first.api.storageKey("token")), null, "Nonpersistent login removes the previous persistent account");
assert.equal(first.api.getStoredToken(), "account-b");
assert.equal(second.api.isCurrentSession(oldGeneration), false, "Old responses are invalid before storage events arrive");
second.listeners.get("storage")({ key: first.api.storageKey("session"), newValue: first.api.getSessionGeneration() });
assert.equal(second.api.getStoredToken(), null);
assert.equal(second.api.isCurrentSession(), false, "An invalidated tab cannot issue cookie-authenticated writes");
const cookieCount = cookies.length;
second.api.clearStoredToken();
assert.equal(cookies.length, cookieCount, "An old tab cannot erase the newer cookie");
assert.ok(second.events.some((event) => event.detail.external));
const cookieTab = tab();
cookieTab.api.loadStoredToken();
assert.equal(cookieTab.api.getSessionGeneration(), first.api.getSessionGeneration(), "New tabs bind cookie-only access to the active session");
assert.equal(cookieTab.api.isCurrentSession(), true);

const aDraft = first.api.storageKey("draft", "a", "same-note");
const bDraft = first.api.storageKey("draft", "b", "same-note");
localStorage.setItem(aDraft, "A private draft");
localStorage.setItem(bDraft, "B private draft");
localStorage.setItem("unrelated", "keep");
first.api.clearAccountDrafts("a");
assert.equal(localStorage.getItem(aDraft), null);
assert.equal(localStorage.getItem(bDraft), "B private draft");
assert.equal(localStorage.getItem("unrelated"), "keep");
const otherApp = tab("/other/");
assert.notEqual(otherApp.api.storageKey("token"), first.api.storageKey("token"));

const markdown = '![Image](attachments/photo%20one.png)\n<a href="attachments/manual.pdf">Download</a>';
const scoped = scopeAttachmentLinks(markdown, "owner-note", "recipient-b");
assert.ok(scoped.includes("api/note-files/owner-note/photo%20one.png?viewer=recipient-b"));
assert.equal(unScopeAttachmentLinks(scoped, "owner-note", "recipient-b"), markdown, "Saved Markdown retains portable relative references");
assert.equal(attachmentUrl("attachments/x.png", null, "viewer"), "api/attachments/x.png?viewer=viewer");
assert.equal(attachmentUrl("https://example.com/x.png", "note", "viewer"), "https://example.com/x.png");
assert.notEqual(attachmentUrl("attachments/x.png", "note", "a"), attachmentUrl("attachments/x.png", "note", "b"));
const renderer = attachmentRenderer({}, "note", "viewer");
assert.equal(renderer.image({}, { origin: () => ({ attributes: { src: "attachments/x.png" } }) }).attributes.src,
  "api/note-files/note/x.png?viewer=viewer");
assert.equal(renderer.link({}, { origin: () => ({ attributes: { href: "attachments/manual.pdf" } }) }).attributes.href,
  "api/note-files/note/manual.pdf?viewer=viewer");
console.log("Account storage isolation, session races and attachment rendering checks passed.");
