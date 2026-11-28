<template>
  <section class="mb-5 space-y-3 rounded border border-theme-border p-3">
    <h3 class="font-semibold">People</h3>
    <p class="text-sm text-theme-text-muted">Selected users will find this note in Shared with me. They must sign in to open it.</p>
    <p v-if="encrypted" class="text-sm text-theme-text-muted">Share the note password separately. Recipients can read the protected note.</p>
    <TextInput v-model="query" placeholder="Find a user" aria-label="Find a recipient" />
    <p v-if="loading">Loading recipients...</p>
    <p v-else-if="!filtered.length" class="text-sm text-theme-text-muted">No matching accounts.</p>
    <div class="max-h-60 space-y-2 overflow-y-auto">
      <div v-for="person in filtered" :key="person.id" class="flex items-center justify-between gap-2">
        <label class="flex min-w-0 items-center gap-2">
          <input type="checkbox" :checked="Boolean(selected[person.id])" :disabled="busy || (!person.enabled && !selected[person.id])" @change="selectPerson(person.id, $event.target.checked)" />
          <span class="truncate">{{ person.username }}{{ person.enabled === false ? ' (disabled)' : '' }}</span>
        </label>
        <select v-if="selected[person.id] && !encrypted" v-model="selected[person.id]" :aria-label="'Permission for ' + person.username" :disabled="busy" class="rounded border border-theme-border bg-theme-background px-2 py-1">
          <option value="read">Read</option><option value="edit">Edit</option>
        </select>
      </div>
    </div>
    <p v-if="error" role="alert" class="text-sm text-theme-danger">{{ error }}</p>
    <p v-if="saved" role="status" class="text-sm text-theme-success">Recipients updated.</p>
    <CustomButton type="button" style="cta" label="Save recipients" :disabled="busy || loading" @click="save" />
  </section>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { getNoteShares, getShareRecipients, saveNoteShares } from "../api.js";
import CustomButton from "./CustomButton.vue";
import TextInput from "./TextInput.vue";
import { useGlobalStore } from "../globalStore.js";

const props = defineProps({ noteId: { type: String, required: true }, encrypted: Boolean });
const emit = defineEmits(["updated"]);
const store = useGlobalStore();
const people = ref([]);
const selected = ref({});
const query = ref("");
const loading = ref(true);
const busy = ref(false);
const error = ref("");
const saved = ref(false);
const filtered = computed(() => people.value.filter((person) =>
  person.username.toLowerCase().includes(query.value.trim().toLowerCase()),
));

function selectPerson(id, checked) {
  if (checked) selected.value[id] = "read";
  else delete selected.value[id];
  saved.value = false;
}

async function save() {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  saved.value = false;
  try {
    const grants = await saveNoteShares(props.noteId, Object.entries(selected.value).map(([userId, permission]) => ({
      userId, permission: props.encrypted ? "read" : permission,
    })));
    emit("updated", grants);
    saved.value = true;
  } catch (failure) {
    if (failure.code !== "ERR_CANCELED") error.value = typeof failure.response?.data?.detail === "string"
      ? failure.response.data.detail : "Could not update recipients.";
  } finally { busy.value = false; }
}

onMounted(async () => {
  try {
    const [directory, grants] = await Promise.all([getShareRecipients(), getNoteShares(props.noteId)]);
    const byId = new Map(directory.filter((person) => person.id !== store.currentUser?.id)
      .map((person) => [person.id, { ...person, enabled: true }]));
    for (const grant of grants) {
      selected.value[grant.userId] = grant.permission;
      if (!byId.has(grant.userId)) byId.set(grant.userId, {
        id: grant.userId, username: grant.username, enabled: grant.enabled,
      });
    }
    people.value = [...byId.values()].sort((a, b) => a.username.localeCompare(b.username));
  } catch (failure) {
    if (failure.code !== "ERR_CANCELED") error.value = "Could not load recipients.";
  } finally { loading.value = false; }
});
</script>
