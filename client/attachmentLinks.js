export function attachmentUrl(value, noteId, viewerId) {
  if (!viewerId || typeof value !== "string") return value;
  const match = value.match(/^(?:\.\/|\/)?(?:api\/)?attachments\/([^?#]+)(?:[?#].*)?$/);
  if (!match) return value;
  return (noteId ? "api/note-files/" + encodeURIComponent(noteId) + "/" : "api/attachments/") +
    match[1] + "?viewer=" + encodeURIComponent(viewerId);
}

export function scopeAttachmentLinks(content, noteId, viewerId) {
  if (!viewerId) return content || "";
  return (content || "").replace(
    /(^|[\s("'=])(?:\.\/|\/)?(?:api\/)?attachments\/([^\s\)"'<>\]?#]+)/g,
    (_, prefix, filename) => prefix + attachmentUrl("attachments/" + filename, noteId, viewerId),
  );
}

export function unScopeAttachmentLinks(content, noteId, viewerId) {
  if (!viewerId) return content;
  const path = noteId ? "api/note-files/" + encodeURIComponent(noteId) + "/" : "api/attachments/";
  const escaped = path.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const viewer = encodeURIComponent(viewerId).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return content.replace(new RegExp(escaped + "([^\\s\\)\\\"'<>\\]?#]+)\\?viewer=" + viewer, "g"), "attachments/$1");
}

export function attachmentRenderer(renderers, noteId, viewerId) {
  if (!viewerId) return renderers;
  const result = { ...renderers };
  for (const kind of ["image", "link"]) {
    result[kind] = (node, context) => {
      const original = renderers[kind] ? renderers[kind](node, context) : context.origin();
      for (const token of Array.isArray(original) ? original : [original]) {
        if (token?.attributes) {
          const attribute = kind === "image" ? "src" : "href";
          token.attributes[attribute] = attachmentUrl(token.attributes[attribute], noteId, viewerId);
        }
      }
      return original;
    };
  }
  return result;
}
