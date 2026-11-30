from pydantic import BaseModel, field_validator


def _user_id_as_text(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError("user_id must be an integer or a username")
    text = str(value).strip()
    if not text:
        raise ValueError("user_id must be an integer or a username")
    return text


class StartReportingRequest(BaseModel):
    date: str
    user_id: str

    @field_validator("user_id", mode="before")
    @classmethod
    def normalize_user_id(cls, value: object) -> str:
        return _user_id_as_text(value)


class EndReportingRequest(BaseModel):
    date: str
    user_id: str

    @field_validator("user_id", mode="before")
    @classmethod
    def normalize_user_id(cls, value: object) -> str:
        return _user_id_as_text(value)

