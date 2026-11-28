import { defineStore } from "pinia";
import { ref } from "vue";

export const useGlobalStore = defineStore("global", () => {
  const config = ref({});
  const currentUser = ref(null);
  const sessionEpoch = ref(0);

  function resetAccount() {
    currentUser.value = null;
    sessionEpoch.value += 1;
  }

  return { config, currentUser, sessionEpoch, resetAccount };
});
