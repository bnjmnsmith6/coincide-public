"""Request bodies."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


def _clean(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("This field is required")
    return value


class TripCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    destination: str = Field(min_length=1, max_length=80)
    start_date: date
    end_date: date
    display_name: str = Field(min_length=1, max_length=40)

    @field_validator("name", "destination", "display_name")
    @classmethod
    def strip_required(cls, value: str) -> str:
        return _clean(value)

    @model_validator(mode="after")
    def check_dates(self) -> "TripCreate":
        if self.end_date < self.start_date:
            raise ValueError("End date is before the start date")
        if (self.end_date - self.start_date).days > 30:
            raise ValueError("Trips can run up to 30 days")
        return self


class JoinIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=40)

    @field_validator("display_name")
    @classmethod
    def strip_required(cls, value: str) -> str:
        return _clean(value)


class SettingsIn(BaseModel):
    adult_mode: bool
    confirm_18: bool = False


class SwipeIn(BaseModel):
    card_id: int
    vote: Literal["no", "yes", "love"]


class ItineraryIn(BaseModel):
    card_id: int
    day: date | None = None
