from pydantic import BaseModel, Field, field_validator


class ReportIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    source: str = Field(min_length=1, max_length=120)

    @field_validator("text", "source")
    @classmethod
    def not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v
