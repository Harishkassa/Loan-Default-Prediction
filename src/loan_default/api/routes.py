"""GET /health for everyone; POST /predict and POST /predict_batch for the team only.

The two predict routes only calculate: nothing is saved, and the loan limit is not applied.
"""
from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from loan_default.api.deps import DatabaseEngine, LoadedPredictor, Team
from loan_default.schemas import (
    Applicant,
    BatchRequest,
    BatchResponse,
    HealthResponse,
    PredictResponse,
)

router = APIRouter()


@router.get("/health", tags=["health"])
def health(engine: DatabaseEngine, predictor: LoadedPredictor) -> HealthResponse:
    """The model is always loaded here: without it the server does not start."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(503, "The database does not answer") from None
    return HealthResponse(status="ok", model_version=predictor.bundle.version)


@router.post("/predict", tags=["team"])
def predict(applicant: Applicant, user: Team, predictor: LoadedPredictor) -> PredictResponse:
    return PredictResponse(**asdict(predictor.predict([applicant.model_dump()])[0]))


@router.post("/predict_batch", tags=["team"])
def predict_batch(batch: BatchRequest, user: Team, predictor: LoadedPredictor) -> BatchResponse:
    """Up to 1,000 applicants, answered in the same order. One wrong row refuses all of them."""
    predictions = predictor.predict([applicant.model_dump() for applicant in batch.applicants])
    return BatchResponse(results=[PredictResponse(**asdict(p)) for p in predictions])
