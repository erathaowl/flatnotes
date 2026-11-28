class Note {
  constructor(note) {
    this.id = note?.id;
    this.revision = note?.revision;
    this.title = note?.title;
    this.lastModified = note?.lastModified;
    this.content = note?.content;
  }

  get lastModifiedAsDate() {
    return new Date(this.lastModified * 1000);
  }

  get lastModifiedAsString() {
    return this.lastModifiedAsDate.toLocaleString();
  }
}

class SearchResult extends Note {
  constructor(searchResult) {
    super(searchResult);
    this.score = searchResult.score;
    this.titleHighlights = searchResult.titleHighlights;
    this.contentHighlights = searchResult.contentHighlights;
    this.tagMatches = searchResult.tagMatches;
  }

  get titleHighlightsOrTitle() {
    return this.titleHighlights ? this.titleHighlights : this.title;
  }

  get includesHighlights() {
    return Boolean(this.titleHighlights || this.contentHighlights || this.tagMatches?.length);
  }
}

export { Note, SearchResult };
