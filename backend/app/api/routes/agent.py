from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth.permissions import ROLE_PERMISSIONS
from app.database.session import get_db
from app.models.procurement_document import AgentRun
from app.schemas.platform import AgentRunRequest, AgentRunResponse
from app.services.agent.agent import ProcurementAgent, default_llm

router = APIRouter(prefix="/agent", tags=["AI Agent"])


def get_agent_llm():
    """Dependency so tests (and future per-tenant config) can swap the model."""
    return default_llm()


@router.post("/runs", response_model=AgentRunResponse, status_code=status.HTTP_201_CREATED)
def run_agent(body: AgentRunRequest, request: Request, db: Session = Depends(get_db),
              llm=Depends(get_agent_llm)):
    """
    Give the procurement agent a goal, e.g. "Find suppliers and send RFQs" or
    "Prepare the NDA and supply agreement" or "This order looks late, what should we do?".
    Everything it produces is a draft awaiting approval.
    """
    permissions = ROLE_PERMISSIONS.get(request.state.org.role, frozenset())
    return ProcurementAgent(db, llm=llm, permissions=permissions).run(
        body.goal, body.context.model_dump(exclude_none=True))


@router.get("/runs", response_model=List[AgentRunResponse])
def list_runs(limit: int = 20, db: Session = Depends(get_db)):
    return db.query(AgentRun).order_by(AgentRun.id.desc()).limit(min(limit, 100)).all()


@router.get("/runs/{run_id}", response_model=AgentRunResponse)
def get_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(AgentRun, run_id)
    if not run:
        raise HTTPException(404, f"Agent run {run_id} not found.")
    return run
