<template>
  <div class="flex h-full flex-col items-center justify-center">
    <Logo class="mb-5" />
    <form @submit.prevent="logIn" class="flex max-w-80 flex-col items-center">
      <TextInput
        v-model="username"
        id="username"
        placeholder="Username"
        class="mb-1"
        autocomplete="username"
        required
      />
      <TextInput
        v-model="password"
        id="password"
        placeholder="Password"
        type="password"
        class="mb-1"
        autocomplete="current-password"
        required
      />
      <TextInput
        v-if="![authTypes.none, authTypes.readOnly].includes(globalStore.config.authType)"
        v-model="totp"
        id="one-time-code"
        placeholder="2FA code (if enabled)"
        class="mb-1"
        autocomplete="one-time-code"
      />
      <div class="mb-4 flex">
        <input
          type="checkbox"
          id="remember-me"
          v-model="rememberMe"
          class="mr-1"
        />
        <label for="remember-me">Remember Me</label>
      </div>
      <CustomButton :iconPath="mdilLogin" label="Log In" :disabled="busy" />
    </form>
    <template v-if="globalStore.config.passkeyEnabled && browserSupportsWebAuthn()">
      <div class="my-3 text-theme-text-muted">or</div>
      <CustomButton
        type="button"
        style="cta"
        label="Sign in with a passkey"
        :disabled="busy"
        @click="logInWithPasskey"
      />
    </template>
  </div>
</template>

<script setup>
import { mdilLogin } from "@mdi/light-js";
import { browserSupportsWebAuthn, startAuthentication } from "@simplewebauthn/browser";
import { useToast } from "primevue/usetoast";
import { onUnmounted, ref } from "vue";
import { useRouter } from "vue-router";

import { apiErrorHandler, getCurrentUser, getToken, getPasskeyAuthenticationOptions, verifyPasskeyAuthentication } from "../api.js";
import CustomButton from "../components/CustomButton.vue";
import Logo from "../components/Logo.vue";
import TextInput from "../components/TextInput.vue";
import { authTypes } from "../constants.js";
import { useGlobalStore } from "../globalStore.js";
import { getToastOptions } from "../helpers.js";
import { storeToken } from "../tokenStorage.js";

const props = defineProps({ redirect: String });

const globalStore = useGlobalStore();
const router = useRouter();
const toast = useToast();

const username = ref("");
const password = ref("");
const totp = ref("");
const rememberMe = ref(false);

const busy = ref(false);

let active = true;
onUnmounted(() => { active = false; });

async function completeLogin(token) {
  if (!active) return;
  storeToken(token, rememberMe.value);
  globalStore.currentUser = await getCurrentUser();
  const redirect = props.redirect?.startsWith("/") && !props.redirect.startsWith("//")
    ? props.redirect : { name: "home" };
  await router.push(globalStore.currentUser.setupRequired ? { name: "account" } : redirect);
}

async function logIn() {
  if (busy.value) return;
  busy.value = true;
  try {
    await completeLogin(await getToken(username.value, password.value, totp.value));
  } catch (error) {
    username.value = "";
    password.value = "";
    totp.value = "";
    if (error.response?.status === 401) {
      toast.add(getToastOptions(
        "Please check your credentials and try again.", "Login Failed", "error",
      ));
    } else {
      apiErrorHandler(error, toast);
    }
  } finally {
    busy.value = false;
  }
}

async function logInWithPasskey() {
  if (busy.value) return;
  busy.value = true;
  try {
    const { challengeId, options } = await getPasskeyAuthenticationOptions();
    const credential = await startAuthentication({ optionsJSON: options });
    await completeLogin(await verifyPasskeyAuthentication(challengeId, credential));
  } catch (error) {
    if (error.name !== "NotAllowedError" && error.name !== "AbortError" &&
        error.code !== "ERROR_CEREMONY_ABORTED") {
      toast.add(getToastOptions(
        "Passkey sign-in failed. Try again or use your account password.",
        "Login Failed", "error",
      ));
    }
  } finally {
    busy.value = false;
  }
}

// Redirect to home if authentication is disabled.
if (globalStore.config.authType === authTypes.none) {
  router.push({ name: "home" });
}
</script>
