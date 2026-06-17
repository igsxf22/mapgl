from pydantic import BaseModel


class BrowserPublishOffer(BaseModel):
    sdp: str


class BrowserPublishAnswer(BaseModel):
    session_id: str
    sdp: str
    type: str
