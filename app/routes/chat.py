"""The AI assistant's address."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import agent
from ..agent_tools import agent_tools, page_context
from ..config import DISCLAIMER
from ..db import get_session
from ..schemas import ChatRequest

router = APIRouter(prefix="/api")


@router.post("/chat")
def chat(body: ChatRequest, session: Session = Depends(get_session)):
    if body.messages[-1].role != "user":
        raise HTTPException(status_code=422, detail="The last message must be from the person.")
    try:
        answer = agent.run([t.model_dump() for t in body.messages], agent_tools(session),
                           page=page_context(body.page, session) if body.page else None)
    except agent.AgentOff:
        raise HTTPException(status_code=503, detail="The assistant is switched off. Add GROQ_API_KEY to the .env file and restart.")
    except agent.AgentError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {**answer, "disclaimer": DISCLAIMER}
