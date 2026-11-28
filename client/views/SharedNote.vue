<template>
  <section class="mx-auto flex w-full max-w-4xl flex-1 flex-col px-2 pb-6">
    <p v-if="loading" class="py-12 text-center">Loading shared note...</p>
    <p v-else-if="error" role="alert" class="py-8 text-theme-danger">{{ error }}</p>
    <template v-else-if="note">
      <p class="mb-3 text-sm text-theme-text-muted">Shared by {{ note.ownerUsername }} · {{ note.permission === 'edit' ? 'Can edit' : 'Read only' }}</p>
      <EncryptedNote v-if="note.kind === 'encrypted'" :sharedId="id" />
      <template v-else>
        <NoteHeader :displayTitle="note.title">
          <NoteToolbar :editing="editing" :canModify="note.permission === 'edit'" :showDelete="false" :busy="busy"
            @toggle-edit="editing ? cancelEdit() : startEdit()" @cancel="cancelEdit" @save="save" @export="exportMarkdown" />
        </NoteHeader>
        <div v-if="saveError" role="alert" class="mb-3 rounded border border-theme-danger p-3">
          <p class="mb-2">{{ saveError }}</p>
          <CustomButton label="Download my edits" @click="exportMarkdown" />
          <CustomButton label="Discard edits and reload" @click="discardAndReload" />
        </div>
        <hr class="mb-4 border-theme-border" />
        <ToastEditor v-if="editing" ref="editor" :initialValue="editContent" :noteId="note.id" :viewerId="store.currentUser?.id"
          :addImageBlobHook="uploadImage" @change="scheduleDraft" @keydown="keydown" />
        <ToastViewer v-else :key="note.revision" :initialValue="note.content" :noteId="note.id" :viewerId="store.currentUser?.id" class="toast-viewer" />
      </template>
    </template>
  </section>
</template>

<script setup>
import { onMounted, onUnmounted, ref, watch } from "vue";
import { createSharedAttachment, getSharedNote, updateSharedNote } from "../api.js";
import CustomButton from "../components/CustomButton.vue";
import NoteHeader from "../components/NoteHeader.vue";
import NoteToolbar from "../components/NoteToolbar.vue";
import ToastEditor from "../components/toastui/ToastEditor.vue";
import ToastViewer from "../components/toastui/ToastViewer.vue";
import { useGlobalStore } from "../globalStore.js";
import { isCurrentTokenStored, storageKey } from "../tokenStorage.js";
import EncryptedNote from "./EncryptedNote.vue";

const props = defineProps({ id: { type: String, required: true } });
const store = useGlobalStore();
const note = ref(null);
const editor = ref(null);
const loading = ref(true);
const editing = ref(false);
const busy = ref(false);
const error = ref("");
const saveError = ref("");
const editContent = ref("");
const editRevision = ref("");
let draftTimer;
let loadNumber = 0;

function draftKey() {
  return storageKey("draft", store.currentUser?.id || "anonymous", props.id);
}

function clearDraft() {
  for (const storage of [localStorage, sessionStorage]) storage.removeItem(draftKey());
}

async function load() {
  const attempt = ++loadNumber;
  loading.value = true;
  editing.value = false;
  note.value = null;
  error.value = "";
  try {
    const result = await getSharedNote(props.id);
    if (attempt === loadNumber) note.value = result;
  } catch (failure) {
    if (failure.code !== "ERR_CANCELED" && attempt === loadNumber) {
      error.value = [403, 404].includes(failure.response?.status)
        ? "This note is not available to your account." : "Could not load the shared note.";
    }
  } finally { if (attempt === loadNumber) loading.value = false; }
}

function startEdit() {
  if (note.value?.permission !== "edit") return;
  let draft;
  try { draft = JSON.parse(sessionStorage.getItem(draftKey()) || localStorage.getItem(draftKey()) || "null"); }
  catch { draft = null; }
  const resume = draft && window.confirm("Resume your unsaved edits to this shared note?");
  editContent.value = resume ? draft.content : note.value.content;
  editRevision.value = resume ? draft.revision : note.value.revision;
  if (!resume) clearDraft();
  saveError.value = "";
  editing.value = true;
}

function saveDraft() {
  if (!editing.value || !editor.value) return;
  const storage = isCurrentTokenStored() ? localStorage : sessionStorage;
  storage.setItem(draftKey(), JSON.stringify({ content: editor.value.getMarkdown(), revision: editRevision.value }));
}

function scheduleDraft() {
  clearTimeout(draftTimer);
  draftTimer = setTimeout(saveDraft, 600);
}

function cancelEdit() {
  if (editor.value?.getMarkdown() !== note.value.content && !window.confirm("Discard your unsaved edits?")) return;
  clearTimeout(draftTimer);
  clearDraft();
  editing.value = false;
  saveError.value = "";
}

async function save() {
  if (busy.value || !editing.value || note.value?.permission !== "edit") return;
  busy.value = true;
  saveError.value = "";
  try {
    note.value = await updateSharedNote(props.id, editor.value.getMarkdown(), editRevision.value);
    clearTimeout(draftTimer);
    clearDraft();
    editing.value = false;
  } catch (failure) {
    if (failure.response?.status === 409) {
      saveDraft();
      saveError.value = "The saved note changed. Your edits are retained. Download them before reloading and merging with the current version.";
    } else if ([403, 404].includes(failure.response?.status)) {
      clearDraft();
      editing.value = false;
      note.value = null;
      error.value = "Your editing access has changed. Open the note again to check your current access.";
    } else if (failure.code !== "ERR_CANCELED") {
      saveDraft();
      saveError.value = "Could not save this note. Your edits are retained.";
    }
  } finally { busy.value = false; }
}

async function uploadImage(file, callback) {
  try {
    const result = await createSharedAttachment(props.id, file);
    callback(result.url, result.filename);
  } catch (failure) {
    if (failure.code !== "ERR_CANCELED") saveError.value = "Could not attach this file. Check your access and the file size.";
  }
}

async function discardAndReload() {
  if (!window.confirm("Discard your local edits and load the saved note?")) return;
  clearTimeout(draftTimer);
  clearDraft();
  saveError.value = "";
  await load();
}

function exportMarkdown() {
  const content = editing.value ? editor.value?.getMarkdown() || "" : note.value.content;
  const href = URL.createObjectURL(new Blob([content], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = href;
  link.download = (note.value.title || "note") + ".md";
  link.click();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
}

function keydown(event) {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") save();
}

watch(() => props.id, load);
onMounted(load);
onUnmounted(() => { clearTimeout(draftTimer); loadNumber += 1; });
</script>
