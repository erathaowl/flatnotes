"""Private Markdown note endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Response

from flatnotes import api_messages
from flatnotes.global_config import AuthType
from flatnotes.notes.models import Note, NoteCreate, NoteUpdate
from flatnotes.context import (
    global_config, get_current_user, get_workspace, get_publication_store, workspaces,
)
from flatnotes.workspaces import RevisionConflict

router = APIRouter()

# region Notes
# Get Note
@router.get(
    "/api/notes/{title}",
    response_model=Note,
)
def get_note(title: str, response: Response, workspace=Depends(get_workspace), user=Depends(get_current_user)):
    """Return a private note; public-link expiration never affects owner access."""
    try:
        response.headers["Cache-Control"] = "private, no-store"
        note = workspace.notes.get(title)
        if workspaces:
            item = workspaces.register(user["id"], "plain", title)
            return workspaces.describe(item["id"], user)
        return note
    except ValueError:
        raise HTTPException(400, api_messages.invalid_note_title)
    except FileNotFoundError:
        raise HTTPException(404, api_messages.note_not_found)


if global_config.auth_type != AuthType.READ_ONLY:

    # Create Note
    @router.post(
        "/api/notes",
        response_model=Note,
    )
    def post_note(note: NoteCreate, workspace=Depends(get_workspace), user=Depends(get_current_user)):
        """Create an ordinary Markdown note without an expiration policy."""
        try:
            return workspaces.create_note(user, note) if workspaces else workspace.notes.create(note)
        except ValueError:
            raise HTTPException(400, api_messages.invalid_note_title)
        except FileExistsError:
            raise HTTPException(409, api_messages.note_exists)

    # Update Note
    @router.patch(
        "/api/notes/{title}",
        response_model=Note,
    )
    def patch_note(title: str, data: NoteUpdate, workspace=Depends(get_workspace),
                   user=Depends(get_current_user), publications=Depends(get_publication_store)):
        try:
            with publications.connection(write=True) as db:
                current_publication = publications.get_by_title(title, db)
                if workspaces:
                    item = workspaces.register(user["id"], "plain", title)
                    updated = Note.model_validate(workspaces.update_note(
                        item["id"], data.new_content, data.revision, data.new_title, actor=user,
                    ))
                else:
                    updated = workspace.notes.update(title, data)
                if current_publication:
                    if updated.title != title:
                        publications.rename(title, updated.title, db)
                    if data.new_content is not None:
                        publications.sync_attachments(
                            current_publication["id"], updated.content or "", db
                        )
                return updated
        except RevisionConflict as error:
            raise HTTPException(409, str(error))
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=api_messages.invalid_note_title,
            )
        except FileExistsError:
            raise HTTPException(
                status_code=409, detail=api_messages.note_exists
            )
        except FileNotFoundError:
            raise HTTPException(404, api_messages.note_not_found)

    # Delete Note
    @router.delete(
        "/api/notes/{title}",
        response_model=None,
    )
    def delete_note(title: str, workspace=Depends(get_workspace), user=Depends(get_current_user),
                    publications=Depends(get_publication_store)):
        try:
            with publications.connection(write=True) as db:
                if workspaces:
                    item = workspaces.register(user["id"], "plain", title)
                    workspaces.remove(item["id"], delete_file=True)
                else:
                    workspace.notes.delete(title)
                publications.remove(title, db)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=api_messages.invalid_note_title,
            )
        except FileNotFoundError:
            raise HTTPException(404, api_messages.note_not_found)



