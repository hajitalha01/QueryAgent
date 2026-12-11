
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator


def _clean_company_name(value: str) -> str:
    # Trim first, so a name made only of spaces is rejected instead of saved empty
    value = value.strip()

    if len(value) < 2:
        raise ValueError("Company name must contain at least 2 characters")

    return value


class CompanyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _clean_company_name(value)


class CompanyUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=150)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return _clean_company_name(value)


class CompanyResponse(BaseModel):
    id: str
    owner_user_id: str
    name: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
