"""
backend/app/models/schemas.py — Pydantic request models.

  - PersonaQuestion       : a question for the Hyundai/Kia forecast persona agent
  - ReportResearchRequest : run the analyst-report evidence subagents
"""

from pydantic import BaseModel
from typing import Optional


class PersonaQuestion(BaseModel):
    question: str


class ReportResearchRequest(BaseModel):
    """Run the local Hyundai/Kia analyst-report evidence subagents."""
    companies: list[str] = ["Hyundai", "Kia"]
    lookback_months: int = 12
    as_of: Optional[str] = None  # YYYY-MM-DD; defaults to the current date
