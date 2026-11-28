<template>
  <section class="mx-auto w-full max-w-2xl space-y-6 overflow-y-auto px-2 pb-6">
    <h1 class="text-2xl">Account security</h1>
    <p class="text-theme-text-muted">Signed in as {{ user?.username }}</p>
    <p v-if="user?.setupRequired" class="rounded border border-theme-border p-3">
      Complete the required account setup before opening your notes.
    </p>
    <p v-if="message" role="status" class="text-theme-success">{{ message }}</p>
    <p v-if="error" role="alert" class="text-theme-danger">{{ error }}</p>

    <form class="space-y-3 rounded border border-theme-border p-4" @submit.prevent="savePassword">
      <h2 class="text-lg font-semibold">{{ user?.mustChangePassword ? 'Set your password' : 'Change password' }}</h2>
      <label class="block">Current password
        <TextInput v-model="currentPassword" type="password" autocomplete="current-password" required :disabled="busy" />
      </label>
      <label class="block">New password
        <TextInput v-model="newPassword" type="password" autocomplete="new-password" minlength="12" maxlength="4096" required :disabled="busy" />
      </label>
      <label class="block">Confirm new password
        <TextInput v-model="confirmation" type="password" autocomplete="new-password" required :disabled="busy" />
      </label>
      <label v-if="user?.totpEnabled" class="block">Fresh 2FA code
        <TextInput v-model="passwordCode" autocomplete="one-time-code" inputmode="numeric" maxlength="6" required :disabled="busy" />
      </label>
      <CustomButton type="submit" style="cta" label="Save password" :disabled="busy" />
    </form>

    <section v-if="!user?.mustChangePassword" class="space-y-3 rounded border border-theme-border p-4">
      <h2 class="text-lg font-semibold">Authenticator app</h2>
      <p>{{ user?.totpEnabled ? 'Two-factor authentication is enabled.' : 'Two-factor authentication is not enrolled.' }}</p>
      <p v-if="user?.totpRequired" class="text-sm text-theme-text-muted">An authenticator app is required for password sign-in.</p>
      <form v-if="!enrollment" class="space-y-3" @submit.prevent="beginEnrollment">
        <label class="block">Account password
          <TextInput v-model="factorPassword" type="password" autocomplete="current-password" required :disabled="busy" />
        </label>
        <label v-if="user?.totpEnabled" class="block">Fresh 2FA code
          <TextInput v-model="factorCode" autocomplete="one-time-code" inputmode="numeric" maxlength="6" required :disabled="busy" />
        </label>
        <div class="flex flex-wrap gap-2">
          <CustomButton type="submit" style="cta" :label="user?.totpEnabled ? 'Replace authenticator' : 'Set up authenticator'" :disabled="busy" />
          <CustomButton v-if="user?.totpEnabled && !user?.totpRequired" type="button" style="danger" label="Disable 2FA" :disabled="busy" @click="disableTotp" />
        </div>
      </form>
      <form v-else class="space-y-3" @submit.prevent="finishEnrollment">
        <p>Add this account in your authenticator app using the secret below, then enter a generated code.</p>
        <code class="block break-all rounded bg-theme-background-elevated p-3">{{ enrollment.secret }}</code>
        <a :href="enrollment.uri" class="inline-block underline">Open authenticator app</a>
        <label class="block">Confirmation code
          <TextInput v-model="enrollmentCode" autocomplete="one-time-code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" required :disabled="busy" />
        </label>
        <div class="flex gap-2">
          <CustomButton type="submit" style="cta" label="Confirm authenticator" :disabled="busy" />
          <CustomButton type="button" label="Cancel" :disabled="busy" @click="enrollment = null" />
        </div>
      </form>
    </section>
    <div v-if="!user?.setupRequired" class="flex flex-wrap gap-2">
      <RouterLink v-if="store.config.passkeyEnabled" :to="{ name: 'passkeys' }"><CustomButton label="Manage passkeys" /></RouterLink>
      <RouterLink :to="{ name: 'home' }"><CustomButton label="Open notes" /></RouterLink>
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from "vue";
import { RouterLink } from "vue-router";
import { changePassword, confirmTotp, removeTotp, setupTotp } from "../api.js";
import CustomButton from "../components/CustomButton.vue";
import TextInput from "../components/TextInput.vue";
import { useGlobalStore } from "../globalStore.js";
import { isCurrentTokenStored, storeToken } from "../tokenStorage.js";

const store = useGlobalStore();
const user = computed(() => store.currentUser);
const currentPassword = ref("");
const newPassword = ref("");
const confirmation = ref("");
const passwordCode = ref("");
const factorPassword = ref("");
const factorCode = ref("");
const enrollmentCode = ref("");
const enrollment = ref(null);
const busy = ref(false);
const error = ref("");
const message = ref("");

function acceptSession(result) {
  const persist = isCurrentTokenStored();
  storeToken(result.access_token, persist);
  store.currentUser = result.user;
}

async function run(action) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  message.value = "";
  try { await action(); }
  catch (failure) {
    if (failure.code !== "ERR_CANCELED") {
      error.value = typeof failure.response?.data?.detail === "string"
        ? failure.response.data.detail : "The account operation failed. Please try again.";
    }
  } finally { busy.value = false; }
}

function savePassword() {
  if (newPassword.value !== confirmation.value) {
    error.value = "The new passwords do not match.";
    return;
  }
  run(async () => {
    const result = await changePassword(currentPassword.value, newPassword.value, passwordCode.value);
    currentPassword.value = newPassword.value = confirmation.value = passwordCode.value = "";
    acceptSession(result);
    message.value = "Password changed. Other sessions have been signed out.";
  });
}

function beginEnrollment() {
  run(async () => {
    enrollment.value = await setupTotp(factorPassword.value, factorCode.value);
    factorPassword.value = factorCode.value = "";
    enrollmentCode.value = "";
  });
}

function finishEnrollment() {
  run(async () => {
    const result = await confirmTotp(enrollmentCode.value);
    enrollment.value = null;
    enrollmentCode.value = "";
    acceptSession(result);
  });
}

function disableTotp() {
  if (!window.confirm("Disable authenticator codes for this account?")) return;
  run(async () => {
    const result = await removeTotp(factorPassword.value, factorCode.value);
    factorPassword.value = factorCode.value = "";
    acceptSession(result);
  });
}
</script>
