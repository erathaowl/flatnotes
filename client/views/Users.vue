<template>
  <section class="mx-auto w-full max-w-4xl space-y-5 overflow-y-auto px-2 pb-6">
    <h1 class="text-2xl">Manage users</h1>
    <p class="text-sm text-theme-text-muted">Accounts are created by administrators. Disabling an account suspends its sessions and shared notes while retaining its data.</p>
    <p v-if="error" role="alert" class="text-theme-danger">{{ error }}</p>
    <div v-if="temporary" role="status" class="space-y-2 rounded border border-theme-border p-4">
      <h2 class="font-semibold">Temporary password for {{ temporary.user.username }}</h2>
      <p class="text-sm">Copy this password now and deliver it to the user privately. It expires after 24 hours and must be changed at first sign-in.</p>
      <code class="block break-all rounded bg-theme-background-elevated p-3">{{ temporary.temporaryPassword }}</code>
      <CustomButton label="Copy password" @click="copyPassword" />
      <CustomButton label="Dismiss" @click="temporary = null" />
      <template v-if="temporary.user.id === store.currentUser?.id">
        <p class="text-sm">Your previous session has expired. Keep the temporary password before signing in again.</p>
        <CustomButton label="Sign in again" style="cta" @click="signOut" />
      </template>
    </div>
    <form class="flex flex-col items-stretch gap-3 rounded border border-theme-border p-4 sm:flex-row sm:flex-wrap sm:items-end" @submit.prevent="addUser">
      <label class="min-w-0 flex-1">Username
        <TextInput v-model="username" autocomplete="off" required maxlength="100" :disabled="busy" />
      </label>
      <label>Role
        <select v-model="role" class="block w-full rounded border border-theme-border bg-theme-background p-2" :disabled="busy">
          <option value="user">User</option><option value="admin">Administrator</option>
        </select>
      </label>
      <CustomButton type="submit" style="cta" label="Create account" :disabled="busy" />
    </form>
    <p v-if="loading">Loading accounts...</p>
    <div v-for="user in users" :key="user.id" class="flex flex-wrap items-center justify-between gap-3 rounded border border-theme-border p-4">
      <div class="min-w-0">
        <h2 class="break-words font-semibold">{{ user.username }} <span v-if="user.id === store.currentUser?.id" class="font-normal text-theme-text-muted">(you)</span></h2>
        <p class="text-sm text-theme-text-muted">{{ user.enabled ? 'Enabled' : 'Disabled' }} · {{ user.role === 'admin' ? 'Administrator' : 'User' }}{{ user.mustChangePassword ? ' · Password setup required' : '' }}</p>
      </div>
      <div class="flex flex-wrap gap-2">
        <CustomButton :label="user.enabled ? 'Disable' : 'Enable'" :disabled="busy" @click="toggleEnabled(user)" />
        <CustomButton :label="user.role === 'admin' ? 'Make user' : 'Make admin'" :disabled="busy" @click="toggleRole(user)" />
        <CustomButton label="Reset password" :disabled="busy" @click="resetPassword(user, false)" />
        <CustomButton label="Recover account" style="danger" :disabled="busy" @click="resetPassword(user, true)" />
      </div>
    </div>
  </section>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { createUser, getUsers, resetUserPassword, updateUser } from "../api.js";
import CustomButton from "../components/CustomButton.vue";
import TextInput from "../components/TextInput.vue";
import { useGlobalStore } from "../globalStore.js";
import { clearStoredToken } from "../tokenStorage.js";
import router from "../router.js";

const store = useGlobalStore();
const users = ref([]);
const username = ref("");
const role = ref("user");
const temporary = ref(null);
const error = ref("");
const busy = ref(false);
const loading = ref(true);

async function run(action) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try { await action(); }
  catch (failure) {
    if (failure.code !== "ERR_CANCELED") {
      error.value = typeof failure.response?.data?.detail === "string"
        ? failure.response.data.detail : "Unable to update accounts.";
    }
  } finally { busy.value = false; loading.value = false; }
}

function replaceUser(user) {
  users.value = users.value.map((item) => item.id === user.id ? user : item);
}

function addUser() {
  run(async () => {
    temporary.value = await createUser(username.value.trim(), role.value);
    users.value.push(temporary.value.user);
    username.value = "";
    role.value = "user";
  });
}

function toggleEnabled(user) {
  if (!window.confirm(`${user.enabled ? 'Disable' : 'Enable'} ${user.username}?`)) return;
  run(async () => {
    replaceUser(await updateUser(user.id, { enabled: !user.enabled }));
    if (user.id === store.currentUser?.id) signOut();
  });
}

function toggleRole(user) {
  const nextRole = user.role === "admin" ? "user" : "admin";
  if (!window.confirm(`Change ${user.username} to ${nextRole}?`)) return;
  run(async () => {
    replaceUser(await updateUser(user.id, { role: nextRole }));
    if (user.id === store.currentUser?.id) signOut();
  });
}

function resetPassword(user, recover) {
  const action = recover ? "Reset the password and revoke all passkeys and authenticator enrollment" : "Reset the password and sign out existing sessions";
  if (!window.confirm(`${action} for ${user.username}?`)) return;
  run(async () => {
    temporary.value = await resetUserPassword(user.id, recover);
    replaceUser(temporary.value.user);
  });
}

function signOut() {
  clearStoredToken();
  router.replace({ name: "login" });
}

async function copyPassword() {
  try { await navigator.clipboard.writeText(temporary.value.temporaryPassword); }
  catch { error.value = "Copy failed. Select and copy the temporary password manually."; }
}

onMounted(() => run(async () => { users.value = await getUsers(); }));
</script>
