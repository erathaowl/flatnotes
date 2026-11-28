import * as constants from "./constants.js";

import { Note, SearchResult } from "./classes.js";

import axios from "axios";
import { getStoredToken } from "./tokenStorage.js";
import { getToastOptions } from "./helpers.js";
import router from "./router.js";

const api = axios.create();

api.interceptors.request.use(
  // If the request is not for the token endpoint, add the token to the headers.
  function (config) {
    if (config.url !== "api/token" && !config.url?.startsWith("api/passkeys/login/")) {
      const token = getStoredToken();
      if (token) {
        config.headers.Authorization = `Bearer ${token}`;
      }
    }
    return config;
  },
  function (error) {
    return Promise.reject(error);
  },
);

export function apiErrorHandler(error, toast) {
  if (error.response?.status === 401) {
    const redirectPath = router.currentRoute.value.fullPath;
    router.push({
      name: "login",
      query: { [constants.params.redirect]: redirectPath },
    });
  } else {
    console.error(error);
    toast.add(
      getToastOptions(
        "Unknown error communicating with the server. Please try again.",
        "Unknown Error",
        "error",
      ),
    );
  }
}

export async function getConfig() {
  const response = await api.get("api/config");
  return response.data;
}

export async function getToken(username, password, totp) {
  const response = await api.post("api/token", {
    username: username,
    password: totp ? password + totp : password,
  });
  return response.data.access_token;
}

export async function authCheck() {
  const response = await api.get("api/auth-check");
  return response.data;
}

export async function getNotes(term, sort, order, limit) {
  const response = await api.get("api/search", {
    params: {
      term: term,
      sort: sort,
      order: order,
      limit: limit,
    },
  });
  return response.data.map((note) => new SearchResult(note));
}

export async function createNote(title, content) {
  const response = await api.post("api/notes", {
    title: title,
    content: content,
  });
  return new Note(response.data);
}

export async function getNote(title) {
  const response = await api.get(`api/notes/${encodeURIComponent(title)}`);
  return new Note(response.data);
}

export async function updateNote(title, newTitle, newContent) {
  const response = await api.patch(`api/notes/${encodeURIComponent(title)}`, {
    newTitle: newTitle,
    newContent: newContent,
  });
  return new Note(response.data);
}

export async function deleteNote(title) {
  await api.delete(`api/notes/${encodeURIComponent(title)}`);
}

export async function getTags() {
  const response = await api.get("api/tags");
  return response.data;
}

export async function createAttachment(file) {
  const formData = new FormData();
  formData.append("file", file);
  const response = await api.post("api/attachments", formData, {
    headers: {
      "Content-Type": "multipart/form-data",
    },
  });
  return response.data;
}


// Publication management requires the existing owner authentication.
export async function getPublication(title) {
  const response = await api.get("api/notes/" + encodeURIComponent(title) + "/publication");
  return response.data;
}

export async function savePublication(title, settings) {
  const response = await api.put("api/notes/" + encodeURIComponent(title) + "/publication", settings);
  return response.data;
}

export async function removePublication(title) {
  await api.delete("api/notes/" + encodeURIComponent(title) + "/publication");
}

// Anonymous endpoints use the same API host but require no credentials.
export async function getPublicNote(slug) {
  const response = await api.get("api/public/notes/" + encodeURIComponent(slug));
  return response.data;
}

export async function updatePublicNote(slug, content, revision) {
  const response = await api.patch("api/public/notes/" + encodeURIComponent(slug), {
    newContent: content,
    revision: revision,
  });
  return response.data;
}


// Protected note transport carries opaque ciphertext. No password is sent.
export async function listEncryptedNotes() {
  const response = await api.get("api/encrypted-notes");
  return response.data;
}

export async function fetchEncryptedNote(noteId, slug = null) {
  const path = slug
    ? "api/public/encrypted-notes/" + encodeURIComponent(slug)
    : "api/encrypted-notes/" + encodeURIComponent(noteId);
  const response = await api.get(path, { responseType: "text" });
  return {
    ciphertext: response.data,
    noteId: response.headers["x-note-id"] || noteId,
    revision: response.headers["x-revision"],
    permission: response.headers["x-edit-permission"] || "edit",
    expiration: {
      mode: response.headers["x-expiration-mode"] || "none",
      policy: response.headers["x-expiration-policy"] || "none",
      expiresAt: Number(response.headers["x-expires-at"]) || null,
    },
  };
}

export async function saveEncryptedNote(noteId, ciphertext, revision) {
  const response = await api.put("api/encrypted-notes/" + encodeURIComponent(noteId), ciphertext, {
    headers: {
      "Content-Type": "application/octet-stream",
      "X-Revision": revision,
    },
  });
  return response.data;
}

export async function protectPlainNote(title, noteId, ciphertext, lastModified) {
  const response = await api.post(
    "api/encrypted-notes/protect/" + encodeURIComponent(title) + "/" + noteId,
    ciphertext,
    {
      headers: {
        "Content-Type": "application/octet-stream",
        "X-Source-Modified": String(lastModified),
      },
    },
  );
  return response.data;
}

export async function deleteEncryptedNote(noteId) {
  await api.delete("api/encrypted-notes/" + encodeURIComponent(noteId));
}

export async function getEncryptedPublication(noteId) {
  const response = await api.get("api/encrypted-notes/" + noteId + "/publication");
  return response.data;
}

export async function saveEncryptedPublication(noteId, settings) {
  const response = await api.put("api/encrypted-notes/" + noteId + "/publication", settings);
  return response.data;
}

export async function removeEncryptedPublication(noteId) {
  await api.delete("api/encrypted-notes/" + noteId + "/publication");
}


// Only public encrypted links use a single-view claim.
export async function consumeEncryptedView(slug, proof) {
  const response = await api.post(
    "api/public/encrypted-notes/" + encodeURIComponent(slug) + "/view",
    { proof },
  );
  return response.data;
}

export async function getPasskeys() {
  return (await api.get("api/passkeys")).data;
}

export async function getPasskeyRegistrationOptions(password, totp) {
  return (await api.post("api/passkeys/register/options", { password, totp })).data;
}

export async function verifyPasskeyRegistration(challengeId, name, credential) {
  return (await api.post("api/passkeys/register/verify", { challengeId, name, credential })).data;
}

export async function getPasskeyAuthenticationOptions() {
  return (await api.post("api/passkeys/login/options")).data;
}

export async function verifyPasskeyAuthentication(challengeId, credential) {
  return (await api.post("api/passkeys/login/verify", { challengeId, credential })).data.access_token;
}

export async function deletePasskey(id, password, totp) {
  await api.delete("api/passkeys/" + encodeURIComponent(id), {
    data: { password, totp },
  });
}
