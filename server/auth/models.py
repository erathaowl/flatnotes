from pydantic import BaseModel, Field

from flatnotes.helpers import CustomBaseModel


class Login(CustomBaseModel):
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(max_length=4096, repr=False)
    totp: str | None = Field(default=None, max_length=6, repr=False)


class Token(BaseModel):
    # Note: OAuth requires keys to be snake_case so we use the standard
    # BaseModel here
    access_token: str
    token_type: str = Field("bearer")
