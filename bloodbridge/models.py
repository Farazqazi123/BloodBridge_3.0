"""API input contracts and defensive validation."""
from datetime import date
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator, ConfigDict

BloodGroup = Literal['A+','A-','B+','B-','AB+','AB-','O+','O-']

class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

class Login(Input):
    email: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=1, max_length=128)

class Register(Login):
    name: str = Field(min_length=2,max_length=60)
    role: Literal['donor','requester']
    city: str = Field(min_length=2,max_length=60)
    blood_group: BloodGroup | None = None
    password: str = Field(min_length=10,max_length=128)

    @field_validator('email')
    @classmethod
    def validate_email(cls, value):
        import re
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',value):
            raise ValueError('Enter a valid email address.')
        return value.lower()

    @model_validator(mode='after')
    def validate_role(self):
        if self.role == 'donor' and not self.blood_group:
            raise ValueError('Donors must select their blood group.')
        return self

class Coordinates(Input):
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)

    @model_validator(mode='after')
    def paired_coordinates(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError('Both coordinates are required, or leave both empty.')
        return self

class Profile(Coordinates):
    city: str = Field(min_length=2,max_length=60)
    blood_group: BloodGroup
    available: bool
    last_donation: date | None = None

    @field_validator('last_donation')
    @classmethod
    def not_future(cls, value):
        if value and value > date.today():
            raise ValueError('Last donation cannot be in the future.')
        return value

class RequestCreate(Input):
    hospital_reference: str = Field(min_length=3,max_length=100)
    hospital_id: int = Field(gt=0)
    blood_group: BloodGroup
    units: int = Field(ge=1,le=10,strict=True)
    urgency: Literal['routine','urgent','critical']

class Verification(Input):
    decision: Literal['approve','reject']
    note: str = Field(min_length=3,max_length=300)
    urgency: Literal['routine','urgent','critical']

class DonorResponse(Input):
    decision: Literal['pledged','withdrawn']

class Receipt(Input):
    units: int = Field(ge=1,le=10,strict=True)

class Active(Input):
    active: bool


class HospitalCreate(Input):
    name: str = Field(min_length=3, max_length=120)
    city: str = Field(min_length=2, max_length=60)
    contact: str = Field(min_length=5, max_length=160)
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    staff_name: str = Field(min_length=2, max_length=60)
    email: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=12, max_length=128)
    confirmed: Literal[True]
    authorization_reference: str = Field(min_length=3, max_length=160)

    @field_validator('email')
    @classmethod
    def check_email(cls, value):
        return Register.validate_email(value)

class EmailInput(Input):
    email: str = Field(min_length=3, max_length=100)

class TokenInput(Input):
    token: str = Field(min_length=20, max_length=128)

class ResetInput(TokenInput):
    password: str = Field(min_length=10, max_length=128)

from datetime import datetime

class StockCreate(Input):
    blood_group: BloodGroup
    batch_ref: str = Field(min_length=2,max_length=60)
    units: int = Field(ge=0,le=500,strict=True)
    expires_on: date

    @field_validator('expires_on')
    @classmethod
    def future_expiry(cls,value):
        if value<=date.today(): raise ValueError('Use a future hospital-supplied expiry date.')
        return value

class StockUpdate(Input):
    units: int = Field(ge=0,le=500,strict=True)

class AppointmentCreate(Input):
    request_id: int = Field(gt=0)
    scheduled_at: datetime

    @field_validator('scheduled_at')
    @classmethod
    def require_timezone(cls,value):
        if value.tzinfo is None: raise ValueError('Time zone is required.')
        return value

class AppointmentReview(Input):
    decision: Literal['approve','reject','cancel']

class ConfirmDonation(Receipt):
    screened_and_collected: Literal[True]

class MessageCreate(Input):
    body: str = Field(min_length=1,max_length=700)

class RouteInput(Input):
    hospital_id: int = Field(gt=0)
    latitude: float = Field(ge=-90,le=90,allow_inf_nan=False)
    longitude: float = Field(ge=-180,le=180,allow_inf_nan=False)

class ReportCreate(Input):
    request_id: int = Field(gt=0)
    reason: str = Field(min_length=5,max_length=300)

class PasswordChange(Input):
    current_password: str = Field(min_length=1,max_length=128)
    new_password: str = Field(min_length=12,max_length=128)

class DeactivateAccount(Input):
    password: str = Field(min_length=1,max_length=128)
    confirmed: Literal[True]
