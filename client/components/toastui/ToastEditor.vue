<template>
  <div ref="editorElement"></div>
</template>

<script setup>
import Editor from "@toast-ui/editor";
import { onMounted, onUnmounted, ref } from "vue";

import baseOptions from "./baseOptions.js";
import { attachmentRenderer, attachmentUrl, scopeAttachmentLinks, unScopeAttachmentLinks } from "../../attachmentLinks.js";

const props = defineProps({
  initialValue: String,
  noteId: String,
  viewerId: String,
  initialEditType: {
    type: String,
    default: "markdown",
  },
  addImageBlobHook: Function,
});

const emit = defineEmits(["change", "keydown"]);

const editorElement = ref();
let toastEditor;

onMounted(() => {
  toastEditor = new Editor({
    ...baseOptions,
    el: editorElement.value,
    initialValue: scopeAttachmentLinks(props.initialValue, props.noteId, props.viewerId),
    customHTMLRenderer: attachmentRenderer(baseOptions.customHTMLRenderer, props.noteId, props.viewerId),
    initialEditType: props.initialEditType,
    events: {
      change: () => {
        emit("change");
      },
      keydown: (_, event) => {
        emit("keydown", event);
      },
    },
    hooks: props.addImageBlobHook
      ? { addImageBlobHook: (file, callback) => props.addImageBlobHook(file, (url, alt) =>
          callback(attachmentUrl(url, props.noteId, props.viewerId), alt)) }
      : {},
  });
});

function getMarkdown() {
  return unScopeAttachmentLinks(toastEditor?.getMarkdown() || "", props.noteId, props.viewerId);
}

function isWysiwygMode() {
  return toastEditor.isWysiwygMode();
}

onUnmounted(() => { toastEditor?.destroy(); toastEditor = null; });

defineExpose({ getMarkdown, isWysiwygMode });
</script>

<style>
@import "@toast-ui/editor/dist/toastui-editor.css";
@import "prismjs/themes/prism.css";
@import "@toast-ui/editor-plugin-code-syntax-highlight/dist/toastui-editor-plugin-code-syntax-highlight.css";
@import "./toastui-editor-overrides.scss";
</style>
