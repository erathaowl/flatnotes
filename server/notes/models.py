from typing import List, Optional

from pydantic import Field
from pydantic.functional_validators import AfterValidator
from typing_extensions import Annotated

from flatnotes.helpers import CustomBaseModel, is_valid_filename, strip_whitespace


class NoteBase(CustomBaseModel):
    title: str


class NoteCreate(CustomBaseModel):
    title: Annotated[
        str,
        AfterValidator(strip_whitespace),
        AfterValidator(is_valid_filename),
    ]
    content: Optional[str] = Field(None)


class Note(CustomBaseModel):
    title: str
    content: Optional[str] = Field(None)
    last_modified: float
    id: Optional[str] = None
    revision: Optional[str] = None
    owner_id: Optional[str] = None
    owner_username: Optional[str] = None
    permission: Optional[str] = None
    kind: str = "plain"


class NoteUpdate(CustomBaseModel):
    new_title: Optional[Annotated[
        str,
        AfterValidator(strip_whitespace),
        AfterValidator(is_valid_filename),
    ]] = Field(None)
    new_content: Optional[str] = Field(None)
    revision: Optional[str] = None


class SearchResult(CustomBaseModel):
    title: str
    last_modified: float
    id: Optional[str] = None

    score: Optional[float] = Field(None)
    title_highlights: Optional[str] = Field(None)
    content_highlights: Optional[str] = Field(None)
    tag_matches: Optional[List[str]] = Field(None)
