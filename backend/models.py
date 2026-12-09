from pydantic import BaseModel
from typing import Optional

class ChatRequest(BaseModel):
    userID: str
    name: str
    sessionID: str
    message: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    accuracy: Optional[float] = None
