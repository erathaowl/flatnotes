"""Private attachment endpoints."""

from fastapi import APIRouter, Depends, HTTPException, UploadFile

from flatnotes import api_messages
from flatnotes.attachments.models import AttachmentCreateResponse
from flatnotes.global_config import AuthType
from flatnotes.context import global_config, get_workspace, get_current_user

router = APIRouter()

# region Attachments
# Get Attachment
@router.get(
    "/api/attachments/{filename}",
)
# Include a secondary route used to create relative URLs that can be used
# outside the context of flatnotes (e.g. "/attachments/image.jpg").
@router.get(
    "/attachments/{filename}",
    include_in_schema=False,
)
def get_attachment(filename: str, viewer: str | None = None, workspace=Depends(get_workspace),
                   user=Depends(get_current_user)):
    """Download an attachment."""
    try:
        if user and viewer != user["id"]:
            raise HTTPException(403, "Attachment viewer does not match the current account")
        result = workspace.attachments.get(filename)
        result.headers["Cache-Control"] = "private, no-store"
        return result
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=api_messages.invalid_attachment_filename,
        )
    except FileNotFoundError:
        raise HTTPException(
            status_code=404, detail=api_messages.attachment_not_found
        )


if global_config.auth_type != AuthType.READ_ONLY:

    # Create Attachment
    @router.post(
        "/api/attachments",
        response_model=AttachmentCreateResponse,
    )
    def post_attachment(file: UploadFile, workspace=Depends(get_workspace)):
        """Upload an attachment."""
        try:
            return workspace.attachments.create(file)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=api_messages.invalid_attachment_filename,
            )
        except FileExistsError:
            raise HTTPException(409, api_messages.attachment_exists)


# endregion


