"""GET /health and GET /rules for everyone; POST /predict and POST /predict_batch for the team only.

The two predict routes only calculate: nothing is saved, and the loan limit is not applied.
"""
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException

from loan_default.api.deps import DatabaseEngine, LoadedPredictor, Team
from loan_default.api.rate_limit import PREDICT, PREDICT_BATCH, per_team_member
from loan_default.api.responses import (
    BatchResponse,
    HealthResponse,
    PredictResponse,
    RulesResponse,
)
from loan_default.database.connection import database_answers
from loan_default.schemas import Applicant, BatchRequest

router = APIRouter()


@router.get("/health", tags=["health"])
def health(engine: DatabaseEngine, predictor: LoadedPredictor) -> HealthResponse:
    """The model is always loaded here: without it the server does not start."""
    if not database_answers(engine):
        raise HTTPException(503, "The database does not answer")
    return HealthResponse(status="ok", model_version=predictor.bundle.version)


@router.get("/rules", tags=["rules"])
def rules() -> RulesResponse:
    """The numbers of the loan rules, for the web page."""
    return RulesResponse()


@router.post("/predict", tags=["team"], dependencies=[Depends(per_team_member(PREDICT))])
def predict(applicant: Applicant, user: Team, predictor: LoadedPredictor) -> PredictResponse:
    return PredictResponse(**asdict(predictor.predict([applicant.model_dump()])[0]))


@router.post(
    "/predict_batch", tags=["team"], dependencies=[Depends(per_team_member(PREDICT_BATCH))]
)
def predict_batch(batch: BatchRequest, user: Team, predictor: LoadedPredictor) -> BatchResponse:
    """Up to 1,000 applicants, answered in the same order. One wrong row refuses all of them."""
    predictions = predictor.predict([applicant.model_dump() for applicant in batch.applicants])
    return BatchResponse(results=[PredictResponse(**asdict(p)) for p in predictions])
