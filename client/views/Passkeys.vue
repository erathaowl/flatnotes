<template>
  <section class="mx-auto w-full max-w-2xl overflow-y-auto px-2 pb-4">
    <div class="mb-4 flex flex-wrap items-center justify-between gap-2">
      <h1 class="text-xl font-semibold">Passkeys</h1>
      <CustomButton
        v-if="supported && enabled"
        type="button"
        style="cta"
        label="Add passkey"
        :disabled="busy || action !== null"
        @click="beginAdd"
      />
    </div>

    <p v-if="!enabled" class="mb-4">Passkey authentication is disabled.</p>
    <p v-else-if="!supported" class="mb-4">
      This browser cannot register passkeys. Existing passkeys can still be removed.
    </p>
    <template v-if="enabled">
      <p class="mb-4 text-sm text-theme-text-muted">
        Passkeys sign you in to flatnotes. Your protected notes still require their own passwords.
      </p>
      <p v-if="loaded && !passkeys.length" class="mb-4">No passkeys registered.</p>
      <div
        v-for="passkey in passkeys"
        :key="passkey.id"
        class="mb-2 flex flex-wrap items-center justify-between gap-2 rounded border border-theme-border p-3"
      >
        <div class="min-w-0 break-words">
          <div class="font-semibold">{{ passkey.name }}</div>
          <div class="text-sm text-theme-text-muted">
            {{ passkey.deviceType === "multi_device" ? "Sync-capable" : "Device-bound" }}
            · {{ passkey.backedUp ? "Backed up" : "Not backed up" }}
          </div>
          <div class="text-xs text-theme-text-muted">Created: {{ formatDate(passkey.createdAt) }}</div>
          <div class="text-xs text-theme-text-muted">Last used: {{ formatDate(passkey.lastUsedAt) }}</div>
        </div>
        <CustomButton
          type="button"
          style="danger"
          label="Remove"
          :aria-label="'Remove ' + passkey.name"
          :disabled="busy || action !== null"
          @click="beginDelete(passkey)"
        />
      </div>

      <form
        v-if="action"
        class="mt-4 flex flex-col gap-3 rounded border border-theme-border p-3"
        @submit.prevent="submit"
      >
        <h2 class="font-semibold">
          {{ action === "add" ? "Register a passkey" : "Remove " + selected.name + "?" }}
        </h2>
        <p class="text-sm text-theme-text-muted">
          Confirm your account credentials. {{ totpEnabled ? "Use a fresh one-time code." : "" }}
        </p>
        <label v-if="action === 'add'">
          Passkey name
          <TextInput id="passkey-name" v-model="name" maxlength="100" required :disabled="busy" />
        </label>
        <label>
          Account password
          <TextInput id="passkey-password" v-model="password" type="password"
            autocomplete="current-password" maxlength="4096" required :disabled="busy" />
        </label>
        <label v-if="totpEnabled">
          2FA code
          <TextInput id="passkey-totp" v-model="totp" inputmode="numeric"
            autocomplete="one-time-code" maxlength="6" required :disabled="busy" />
        </label>
        <div class="flex flex-wrap justify-end gap-2">
          <CustomButton type="button" label="Cancel" :disabled="busy" @click="reset" />
          <CustomButton
            type="submit"
            :label="action === 'add' ? 'Register' : 'Confirm removal'"
            :style="action === 'add' ? 'cta' : 'danger'"
            :disabled="busy"
          />
        </div>
      </form>
    </template>
  </section>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { useToast } from "primevue/usetoast";
import { browserSupportsWebAuthn, startRegistration } from "@simplewebauthn/browser";
import {
  apiErrorHandler, deletePasskey, getPasskeys, getPasskeyRegistrationOptions,
  verifyPasskeyRegistration,
} from "../api.js";
import CustomButton from "../components/CustomButton.vue";
import TextInput from "../components/TextInput.vue";
import { authTypes } from "../constants.js";
import { useGlobalStore } from "../globalStore.js";
import { getToastOptions } from "../helpers.js";

const globalStore = useGlobalStore();
const toast = useToast();
const enabled = computed(() => globalStore.config.passkeyEnabled === true);
const totpEnabled = computed(() => globalStore.config.authType === authTypes.totp);
const supported = browserSupportsWebAuthn();
const passkeys = ref([]);
const loaded = ref(false);
const busy = ref(false);
const action = ref(null);
const selected = ref(null);
const name = ref("");
const password = ref("");
const totp = ref("");

async function refresh() {
  try {
    passkeys.value = await getPasskeys();
    loaded.value = true;
  } catch (error) {
    apiErrorHandler(error, toast);
  }
}

watch(enabled, (value) => {
  if (value) refresh();
}, { immediate: true });

function formatDate(value) {
  return value ? new Date(value).toLocaleString() : "Never";
}

function reset() {
  action.value = null;
  selected.value = null;
  name.value = "";
  password.value = "";
  totp.value = "";
}

function beginAdd() {
  reset();
  action.value = "add";
}

function beginDelete(passkey) {
  reset();
  selected.value = passkey;
  action.value = "delete";
}

async function submit() {
  if (busy.value || !action.value) return;
  busy.value = true;
  try {
    if (action.value === "add") {
      const { challengeId, options } = await getPasskeyRegistrationOptions(password.value, totp.value);
      password.value = "";
      totp.value = "";
      const credential = await startRegistration({ optionsJSON: options });
      await verifyPasskeyRegistration(challengeId, name.value.trim(), credential);
    } else {
      await deletePasskey(selected.value.id, password.value, totp.value);
    }
    reset();
    await refresh();
  } catch (error) {
    if (error.name !== "NotAllowedError" && error.name !== "AbortError" &&
        error.code !== "ERROR_CEREMONY_ABORTED") {
      const message = error.response?.status === 401
        ? "Invalid account credentials or expired session. Use a fresh code if required."
        : "The passkey operation failed. Please try again.";
      toast.add(getToastOptions(message, "Passkey error", "error"));
    }
  } finally {
    password.value = "";
    totp.value = "";
    busy.value = false;
  }
}
</script>
