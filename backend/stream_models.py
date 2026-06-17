from pydantic import BaseModel


class BrowserPublishOffer(BaseModel):
    sdp: str


class BrowserPublishAnswer(BaseModel):
    session_id: str
    sdp: str
    type: str


class BrowserIceCandidate(BaseModel):
    candidate: str
    sdpMid: str | None = None
    sdpMLineIndex: int | None = None
    usernameFragment: str | None = None


class BrowserIceCandidates(BaseModel):
    candidates: list[BrowserIceCandidate]
