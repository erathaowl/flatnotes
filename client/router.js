import * as constants from "./constants.js";

import { createRouter, createWebHistory } from "vue-router";

import { getConfig, getCurrentUser } from "./api.js";
import { useGlobalStore } from "./globalStore.js";

const router = createRouter({
  history: createWebHistory(new URL(document.baseURI).pathname),
  routes: [
    {
      path: "/",
      name: "home",
      component: () => import("./views/Home.vue"),
    },
    {
      path: "/login",
      name: "login",
      component: () => import("./views/LogIn.vue"),
      props: (route) => ({ redirect: route.query[constants.params.redirect] }),
    },
    {
      path: "/account",
      name: "account",
      component: () => import("./views/Account.vue"),
    },
    {
      path: "/admin/users",
      name: "users",
      component: () => import("./views/Users.vue"),
      meta: { admin: true },
    },
    {
      path: "/shared",
      name: "sharedNotes",
      component: () => import("./views/SharedNotes.vue"),
    },
    {
      path: "/shared/:id",
      name: "sharedNote",
      component: () => import("./views/SharedNote.vue"),
      props: true,
    },
    {
      path: "/passkeys",
      name: "passkeys",
      component: () => import("./views/Passkeys.vue"),
    },
    {
      path: "/n/:title",
      name: "note",
      component: () => import("./views/Note.vue"),
      props: true,
    },
    {
      path: "/note/:title",
      redirect: (to) => ({ name: "note", params: { title: to.params.title } }),
    },
    {
      path: "/e/:id",
      name: "encryptedNote",
      component: () => import("./views/EncryptedNote.vue"),
      props: true,
    },
    {
      path: "/encrypted",
      name: "encryptedNotes",
      component: () => import("./views/EncryptedNotes.vue"),
    },
    {
      path: "/p/:slug",
      name: "publicNote",
      component: () => import("./views/PublicNote.vue"),
      props: true,
      meta: { public: true },
    },
    {
      path: "/new",
      name: "new",
      component: () => import("./views/Note.vue"),
    },
    {
      path: "/search",
      name: "search",
      component: () => import("./views/SearchResults.vue"),
      props: (route) => ({
        searchTerm: route.query[constants.params.searchTerm],
        sortBy: Number(route.query[constants.params.sortBy]) || undefined,
      }),
    },
  ],
});

router.beforeEach(async (to) => {
  if (to.name === "login" || to.meta.public) return;
  const store = useGlobalStore();
  try {
    if (!store.config.authType) store.config = await getConfig();
    if (["none", "read_only"].includes(store.config.authType)) {
      if (["users", "account", "sharedNotes", "sharedNote", "passkeys"].includes(to.name)) {
        return { name: "home" };
      }
      return;
    }
    store.currentUser = await getCurrentUser();
    if (store.currentUser.setupRequired && to.name !== "account") {
      return { name: "account" };
    }
    if (to.meta.admin && store.currentUser.role !== "admin") return { name: "home" };
  } catch (error) {
    if (error.code === "ERR_CANCELED") return false;
    store.currentUser = null;
    return { name: "login", query: { [constants.params.redirect]: to.fullPath } };
  }
});

export function updatePageTitle(to) {
  let title = useGlobalStore().config.siteTitle || "flatnotes";
  if (to.name === "publicNote" || to.name === "sharedNote") {
    title = "Shared Note - " + title;
  }
  if (to.name === "encryptedNote") {
    title = "Protected Note - " + title;
  }
  if (to.name === "note") {
    if (to.params.title) {
      title = `${to.params.title} - ${title}`;
    } else {
      title = "New Note - " + title;
    }
  }
  document.title = title;
}

router.afterEach(updatePageTitle);

export default router;
