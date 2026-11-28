import assert from "node:assert/strict";
import { chromium } from "playwright";

const baseURL = process.env.FLATNOTES_TEST_URL || "http://localhost:18080";
const browser = await chromium.launch({ headless: true });
const contexts = [];
const stamp = Date.now().toString(36);
const readerName = "reader-" + stamp;
const editorName = "editor-" + stamp;
const readerPassword = "Reader-password-" + stamp;
const editorPassword = "Editor-password-" + stamp;
const title = "Shared fixture " + stamp;
const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg==", "base64");

async function context() {
  const value = await browser.newContext({ baseURL });
  contexts.push(value);
  return value;
}
async function status(response, expected) {
  assert.equal(response.status(), expected, await response.text());
  return response;
}
async function token(page) {
  return page.evaluate(() => {
    const key = Object.keys(sessionStorage).find((key) => key.startsWith("flatnotes:") && key.endsWith(":token"));
    return key ? sessionStorage.getItem(key) : null;
  });
}
async function login(page, username, password, persist = false) {
  await page.goto("/login");
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(password);
  await page.locator("#remember-me").setChecked(persist);
  await page.getByRole("button", { name: "Log In", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/" || url.pathname === "/account");
}
async function finishSetup(page, temporary, password) {
  await page.getByLabel("Current password", { exact: true }).fill(temporary);
  await page.getByLabel("New password", { exact: true }).fill(password);
  await page.getByLabel("Confirm new password", { exact: true }).fill(password);
  const response = page.waitForResponse((response) => response.url().endsWith("/api/me/password"));
  await page.getByRole("button", { name: "Save password", exact: true }).click();
  await status(await response, 200);
  await page.getByRole("link", { name: "Open notes" }).click();
  await page.waitForURL((url) => url.pathname === "/");
}
const markdownEditor = (page) => page.locator(".toastui-editor-md-container .ProseMirror");

try {
  const admin = await context();
  const ownerPage = await admin.newPage();
  await login(ownerPage, "smoke-user", "smoke-password");
  const headers = { Authorization: "Bearer " + await token(ownerPage) };

  // Provision through the actual administrator screen.
  await ownerPage.goto("/admin/users");
  await ownerPage.getByLabel("Username", { exact: true }).fill(readerName);
  const createResponse = ownerPage.waitForResponse((response) => response.request().method() === "POST" && response.url().endsWith("/api/admin/users"));
  await ownerPage.getByRole("button", { name: "Create account", exact: true }).click();
  const readerResult = await (await status(await createResponse, 201)).json();
  await ownerPage.getByText("Temporary password for " + readerName, { exact: true }).waitFor();
  const editorResult = await (await status(await admin.request.post("/api/admin/users", {
    headers, data: { username: editorName, role: "user" },
  }), 201)).json();

  const reader = await context();
  const readerPage = await reader.newPage();
  await login(readerPage, readerName, readerResult.temporaryPassword);
  assert.equal(new URL(readerPage.url()).pathname, "/account");
  const restrictedHeaders = { Authorization: "Bearer " + await token(readerPage) };
  await status(await reader.request.get("/api/search?term=*", { headers: restrictedHeaders }), 403);
  await finishSetup(readerPage, readerResult.temporaryPassword, readerPassword);
  const readerHeaders = { Authorization: "Bearer " + await token(readerPage) };
  await status(await reader.request.get("/api/admin/users", { headers: readerHeaders }), 403);

  const editor = await context();
  const editorPage = await editor.newPage();
  await login(editorPage, editorName, editorResult.temporaryPassword);
  await finishSetup(editorPage, editorResult.temporaryPassword, editorPassword);
  const editorHeaders = { Authorization: "Bearer " + await token(editorPage) };

  const attachment = await (await status(await admin.request.post("/api/attachments", {
    headers, multipart: { file: { name: "allowed-" + stamp + ".png", mimeType: "image/png", buffer: png } },
  }), 200)).json();
  const privateAttachment = await (await status(await admin.request.post("/api/attachments", {
    headers, multipart: { file: { name: "private-" + stamp + ".png", mimeType: "image/png", buffer: png } },
  }), 200)).json();
  const created = await (await status(await admin.request.post("/api/notes", {
    headers, data: { title, content: "Original shared text\n\n![Allowed](" + attachment.url + ")" },
  }), 200)).json();
  assert.ok(created.id && created.revision);

  // Select several internal recipients without enabling a public link.
  await ownerPage.goto("/n/" + encodeURIComponent(title));
  await ownerPage.getByRole("button", { name: "Share", exact: true }).click();
  const dialog = ownerPage.getByRole("dialog");
  await dialog.getByLabel(readerName, { exact: true }).check();
  await dialog.getByLabel(editorName, { exact: true }).check();
  await dialog.getByLabel("Permission for " + editorName).selectOption("edit");
  const grantResponse = ownerPage.waitForResponse((response) => response.request().method() === "PUT" && response.url().includes("/api/note-shares/"));
  await dialog.getByRole("button", { name: "Save recipients", exact: true }).click();
  await status(await grantResponse, 200);
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  assert.equal(await (await admin.request.get("/api/notes/" + encodeURIComponent(title) + "/publication", { headers })).json(), null);

  await readerPage.goto("/shared");
  await readerPage.getByRole("link").filter({ hasText: title }).click();
  await readerPage.getByText("Original shared text", { exact: true }).waitFor();
  assert.equal(await readerPage.getByRole("button", { name: "Edit", exact: true }).count(), 0);
  const image = readerPage.getByRole("img", { name: "Allowed" });
  await image.waitFor();
  assert.ok((await image.getAttribute("src")).includes("viewer=" + readerResult.user.id));
  await readerPage.waitForFunction(() => [...document.images].some((image) => image.alt === "Allowed" && image.complete && image.naturalWidth > 0));
  await status(await reader.request.patch("/api/shared-notes/" + created.id, {
    headers: readerHeaders, data: { newContent: "Forbidden", revision: created.revision },
  }), 403);
  await status(await reader.request.get(`/api/note-files/${created.id}/${privateAttachment.filename}?viewer=${readerResult.user.id}`, { headers: readerHeaders }), 404);

  // Recipient edits use the current revision and preserve portable attachments.
  await editorPage.goto("/shared/" + created.id);
  await editorPage.getByRole("button", { name: "Edit", exact: true }).click();
  await markdownEditor(editorPage).fill("Updated by recipient\n\n![Allowed](" + attachment.url + ")");
  const editResponse = editorPage.waitForResponse((response) => response.request().method() === "PATCH" && response.url().endsWith("/api/shared-notes/" + created.id));
  await editorPage.getByRole("button", { name: "Save", exact: true }).click();
  const updated = await (await status(await editResponse, 200)).json();
  assert.ok(updated.content.includes(attachment.url));
  assert.ok(!updated.content.includes("viewer="), "Saved Markdown must not retain session URLs");
  await readerPage.reload();
  await readerPage.getByText("Updated by recipient", { exact: true }).waitFor();

  // Conflicting owner changes preserve the recipient's draft.
  await editorPage.getByRole("button", { name: "Edit", exact: true }).click();
  await markdownEditor(editorPage).fill("Recipient unsaved conflict");
  const current = await (await admin.request.get("/api/notes/" + encodeURIComponent(title), { headers })).json();
  await status(await admin.request.patch("/api/notes/" + encodeURIComponent(title), {
    headers, data: { newContent: "Owner concurrent edit", revision: current.revision },
  }), 200);
  await editorPage.getByRole("button", { name: "Save", exact: true }).click();
  await editorPage.getByText("The saved note changed.", { exact: false }).waitFor();
  assert.ok((await markdownEditor(editorPage).innerText()).includes("Recipient unsaved conflict"));
  editorPage.once("dialog", (dialog) => dialog.accept());
  await editorPage.getByRole("button", { name: "Discard edits and reload", exact: true }).click();
  await editorPage.getByText("Owner concurrent edit", { exact: true }).waitFor();

  // A guessed owner attachment never becomes readable through an editor's Markdown.
  const fresh = await (await editor.request.get("/api/shared-notes/" + created.id, { headers: editorHeaders })).json();
  await status(await editor.request.patch("/api/shared-notes/" + created.id, {
    headers: editorHeaders, data: { newContent: "![Guessed](" + privateAttachment.url + ")", revision: fresh.revision },
  }), 200);
  await status(await editor.request.get(`/api/note-files/${created.id}/${privateAttachment.filename}?viewer=${editorResult.user.id}`, { headers: editorHeaders }), 404);

  // Switching the active account invalidates another tab and its old viewer URLs.
  const switching = await context();
  const oldTab = await switching.newPage();
  const newTab = await switching.newPage();
  await login(oldTab, readerName, readerPassword, true);
  await oldTab.goto("/shared/" + created.id);
  let releaseResponse;
  let reportRequest;
  const responseGate = new Promise((resolve) => { releaseResponse = resolve; });
  const requestStarted = new Promise((resolve) => { reportRequest = resolve; });
  await oldTab.route("**/api/shared-notes/" + created.id, async (route) => {
    const response = await route.fetch();
    reportRequest();
    await responseGate;
    await route.fulfill({ response });
  });
  await oldTab.reload({ waitUntil: "domcontentloaded" });
  await requestStarted;
  await login(newTab, editorName, editorPassword, false);
  releaseResponse();
  await oldTab.waitForURL((url) => url.pathname === "/login");
  assert.equal(await oldTab.getByText("Shared by smoke-user", { exact: false }).count(), 0);
  assert.equal(await newTab.evaluate(() => Object.keys(localStorage).filter((key) => key.startsWith("flatnotes:") && key.endsWith(":token")).length), 0);
  await status(await switching.request.get(`/api/note-files/${created.id}/${attachment.filename}?viewer=${readerResult.user.id}`), 403);
  await newTab.reload();
  await newTab.waitForURL((url) => url.pathname === "/");
  assert.ok(await token(newTab), "Reload keeps the current tab's nonpersistent session");

  // Revoke one recipient without disrupting the other.
  await status(await admin.request.put("/api/note-shares/" + created.id, {
    headers, data: { recipients: [{ userId: editorResult.user.id, permission: "edit" }] },
  }), 200);
  await readerPage.reload();
  await readerPage.getByText("This note is not available to your account.").waitFor();
  await status(await editor.request.get("/api/shared-notes/" + created.id, { headers: editorHeaders }), 200);

  // Owner rename preserves the existing shared resource ID.
  await ownerPage.goto("/n/" + encodeURIComponent(title));
  await ownerPage.getByRole("button", { name: "Edit", exact: true }).click();
  await ownerPage.getByLabel("Note title", { exact: true }).fill(title + " renamed");
  const renameResponse = ownerPage.waitForResponse((response) => response.request().method() === "PATCH" && response.url().includes("/api/notes/"));
  await ownerPage.getByRole("button", { name: "Save", exact: true }).click();
  const renamed = await (await status(await renameResponse, 200)).json();
  assert.equal(renamed.id, created.id);
  await editorPage.goto("/shared/" + created.id);
  await editorPage.getByRole("heading", { name: title + " renamed", exact: true }).waitFor();

  await status(await editor.request.get(`/api/note-files/${created.id}/${privateAttachment.filename}?viewer=${editorResult.user.id}`, { headers: editorHeaders }), 404);

  // Share a real encrypted envelope and unlock it through the recipient interface.
  const protectedTitle = "Protected shared " + stamp;
  const protectionPassword = "Note-password-" + stamp;
  await ownerPage.goto("/e/new");
  await ownerPage.locator("#encrypted-password").fill(protectionPassword);
  await ownerPage.locator("#encrypted-confirm").fill(protectionPassword);
  await ownerPage.getByRole("button", { name: "Continue", exact: true }).click();
  await ownerPage.getByLabel("Note title", { exact: true }).fill(protectedTitle);
  await markdownEditor(ownerPage).fill("Private encrypted shared content");
  const protectedResponse = ownerPage.waitForResponse((response) => response.request().method() === "PUT" && response.url().includes("/api/encrypted-notes/"));
  await ownerPage.getByRole("button", { name: "Save", exact: true }).click();
  const protectedNote = await (await status(await protectedResponse, 200)).json();
  assert.ok(protectedNote.catalogId);
  await ownerPage.getByRole("button", { name: "Share", exact: true }).click();
  const protectedDialog = ownerPage.getByRole("dialog");
  await protectedDialog.getByLabel(readerName, { exact: true }).check();
  assert.equal(await protectedDialog.getByLabel("Permission for " + readerName).count(), 0);
  const encryptedGrant = ownerPage.waitForResponse((response) => response.request().method() === "PUT" && response.url().includes("/api/note-shares/"));
  await protectedDialog.getByRole("button", { name: "Save recipients", exact: true }).click();
  await status(await encryptedGrant, 200);
  await protectedDialog.getByRole("button", { name: "Close", exact: true }).click();
  const metadata = await (await reader.request.get("/api/shared-notes/" + protectedNote.catalogId, { headers: readerHeaders })).json();
  assert.ok(!JSON.stringify(metadata).includes(protectedTitle), "Encrypted titles remain absent from server metadata");
  await readerPage.goto("/shared/" + protectedNote.catalogId);
  await readerPage.getByText("Unlock protected note", { exact: true }).waitFor();
  assert.equal(await readerPage.getByText("Private encrypted shared content", { exact: true }).count(), 0);
  await readerPage.locator("#encrypted-password").fill(protectionPassword);
  await readerPage.getByRole("button", { name: "Unlock", exact: true }).click();
  await readerPage.getByText("Private encrypted shared content", { exact: true }).waitFor();
  assert.equal(await readerPage.getByRole("button", { name: "Edit", exact: true }).count(), 0);
  assert.equal(await readerPage.getByRole("button", { name: "Share", exact: true }).count(), 0);
  const accountSwitch = await reader.newPage();
  await login(accountSwitch, editorName, editorPassword);
  await readerPage.waitForURL((url) => url.pathname === "/login");
  assert.equal(await readerPage.getByText("Private encrypted shared content", { exact: true }).count(), 0);

  console.log("Admin setup, internal read/edit and encrypted sharing, attachments, conflicts, revocation, delayed responses and account switching passed.");
} finally {
  for (const value of contexts) await value.close();
  await browser.close();
}
