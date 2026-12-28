from datetime import datetime, timezone
from enum import Enum
from pydantic import BaseModel, Field


class ExpenseCategory(str, Enum):
    AWS = "aws"
    TWILIO = "twilio"
    HOSTINGER = "hostinger"
    GOOGLE_ADS = "google_ads"
    META_ADS = "meta_ads"
    OTHER = "other"


class BusinessExpense(BaseModel):
    category: ExpenseCategory
    amount: float
    action_by: str
    note: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dynamodb(self) -> dict:
        return {
            "category": self.category.value,
            "timestamp": self.timestamp.isoformat(),
            "amount": self.amount,
            "actionBy": self.action_by,
            "note": self.note,
        }
