<template>
  <div ref="viewerElement"></div>
</template>

<script setup>
import Viewer from "@toast-ui/editor/dist/toastui-editor-viewer";
import { onMounted, onUnmounted, ref } from "vue";

import baseOptions from "./baseOptions.js";
import extendedAutolinks from "./extendedAutolinks.js";
import { attachmentRenderer, scopeAttachmentLinks } from "../../attachmentLinks.js";

const props = defineProps({
  initialValue: String,
  noteId: String,
  viewerId: String,
});

const viewerElement = ref();
let viewer;

onMounted(() => {
  viewer = new Viewer({
    ...baseOptions,
    extendedAutolinks,
    el: viewerElement.value,
    initialValue: scopeAttachmentLinks(props.initialValue, props.noteId, props.viewerId),
    customHTMLRenderer: attachmentRenderer(baseOptions.customHTMLRenderer, props.noteId, props.viewerId),
  });
});
onUnmounted(() => { viewer?.destroy(); viewer = null; });
</script>

<style>
@import "@toast-ui/editor/dist/toastui-editor-viewer.css";
@import "prismjs/themes/prism.css";
@import "@toast-ui/editor-plugin-code-syntax-highlight/dist/toastui-editor-plugin-code-syntax-highlight.css";
@import "./toastui-editor-overrides.scss";
</style>
