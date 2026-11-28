function basePath() {
  return document.querySelector("base")?.getAttribute("href") || "/";
}

export function storageKey(...parts) {
  return ["flatnotes", basePath(), ...parts].map(encodeURIComponent).join(":");
}

const tokenKey = storageKey("token");
const generationKey = storageKey("session");
let generation = sessionStorage.getItem(generationKey) || "";
let invalidated = false;

function cookie(value, remove = false) {
  document.cookie = `token=${value || ""}; Path=${basePath()}; SameSite=Strict` +
    (location.protocol === "https:" ? "; Secure" : "") +
    (remove ? "; Max-Age=0" : "");
}

function announce(external = false) {
  window.dispatchEvent(new CustomEvent("flatnotes-session-changed", {
    detail: { external, generation },
  }));
}

function invalidateTab() {
  invalidated = true;
  sessionStorage.removeItem(tokenKey);
  sessionStorage.removeItem(generationKey);
  generation = "";
  announce(true);
}

export function storeToken(token, persist = false) {
  invalidated = false;
  generation = crypto.randomUUID();
  sessionStorage.setItem(tokenKey, token);
  sessionStorage.setItem(generationKey, generation);
  if (persist) localStorage.setItem(tokenKey, token);
  else localStorage.removeItem(tokenKey);
  localStorage.setItem(generationKey, generation);
  cookie(token);
  announce();
}

export function getSessionGeneration() {
  return generation;
}

export function isCurrentSession(expected = generation) {
  return !invalidated && expected === generation &&
    (!generation || localStorage.getItem(generationKey) === generation);
}

export function getStoredToken() {
  if (generation && !isCurrentSession()) invalidateTab();
  return sessionStorage.getItem(tokenKey);
}

export function loadStoredToken() {
  // Legacy tokens have no reliable account association and must not be restored.
  localStorage.removeItem("token");
  sessionStorage.removeItem("token");
  const active = localStorage.getItem(generationKey);
  const persistent = localStorage.getItem(tokenKey);
  if (generation === active && sessionStorage.getItem(tokenKey)) {
    cookie(sessionStorage.getItem(tokenKey));
  } else if (persistent && active) {
    generation = active;
    sessionStorage.setItem(tokenKey, persistent);
    sessionStorage.setItem(generationKey, generation);
    cookie(persistent);
  } else {
    sessionStorage.removeItem(tokenKey);
    generation = active || "";
    if (generation) sessionStorage.setItem(generationKey, generation);
    else sessionStorage.removeItem(generationKey);
  }
}

export function clearStoredToken() {
  // An old tab must not clear the newer account's shared cookie or login.
  if (isCurrentSession() && generation) {
    localStorage.removeItem(tokenKey);
    localStorage.setItem(generationKey, crypto.randomUUID());
    cookie("", true);
  }
  sessionStorage.removeItem(tokenKey);
  sessionStorage.removeItem(generationKey);
  generation = "";
  invalidated = true;
  announce();
}

export function clearAccountDrafts(userId) {
  const prefix = storageKey("draft", userId || "anonymous") + ":";
  for (const storage of [localStorage, sessionStorage]) {
    for (const key of Object.keys(storage)) {
      if (key.startsWith(prefix)) storage.removeItem(key);
    }
  }
}

export function isCurrentTokenStored() {
  const token = getStoredToken();
  return Boolean(token && localStorage.getItem(tokenKey) === token);
}

window.addEventListener("storage", (event) => {
  if (event.key === generationKey && event.newValue !== generation) invalidateTab();
});
