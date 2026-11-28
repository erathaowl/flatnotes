<template>
  <section class="mx-auto w-full max-w-3xl space-y-4 overflow-y-auto px-2 pb-6">
    <h1 class="text-2xl">Shared with me</h1>
    <p class="text-sm text-theme-text-muted">Notes shared directly with your account.</p>
    <TextInput v-model="query" placeholder="Filter by title or owner" aria-label="Filter shared notes" />
    <p v-if="loading">Loading shared notes...</p>
    <p v-else-if="error" role="alert" class="text-theme-danger">{{ error }}</p>
    <p v-else-if="!filtered.length" class="text-theme-text-muted">No matching shared notes.</p>
    <ul v-else class="space-y-2">
      <li v-for="note in filtered" :key="note.id">
        <RouterLink :to="{ name: 'sharedNote', params: { id: note.id } }" class="block rounded border border-theme-border p-4 hover:bg-theme-background-elevated">
          <h2 class="break-words font-semibold">{{ note.kind === 'encrypted' ? 'Protected note' : note.title }}</h2>
          <p class="text-sm text-theme-text-muted">{{ note.ownerUsername }} · {{ note.permission === 'edit' ? 'Can edit' : 'Read only' }} · {{ formatDate(note.lastModified) }}</p>
          <p v-if="note.kind === 'encrypted'" class="truncate text-xs text-theme-text-muted">{{ note.id }}</p>
        </RouterLink>
      </li>
    </ul>
  </section>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { getSharedNotes } from "../api.js";
import TextInput from "../components/TextInput.vue";

const notes = ref([]);
const query = ref("");
const loading = ref(true);
const error = ref("");
const filtered = computed(() => notes.value.filter((note) =>
  `${note.title || "Protected note"} ${note.ownerUsername}`.toLowerCase().includes(query.value.trim().toLowerCase()),
));
const formatDate = (value) => value ? new Date(value * 1000).toLocaleString() : "";

onMounted(async () => {
  try { notes.value = await getSharedNotes(); }
  catch (failure) { if (failure.code !== "ERR_CANCELED") error.value = "Could not load shared notes."; }
  finally { loading.value = false; }
});
</script>
