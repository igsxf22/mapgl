import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from aiortc import RTCPeerConnection, RTCSessionDescription


LOGGER = logging.getLogger("mapgl.streaming")


async def wait_for_ice_complete(
    peer_connection: RTCPeerConnection,
    timeout: float = 5.0,
) -> None:
    if peer_connection.iceGatheringState == "complete":
        return

    complete = asyncio.Event()

    @peer_connection.on("icegatheringstatechange")
    def _on_ice_gathering_state_change() -> None:
        if peer_connection.iceGatheringState == "complete":
            complete.set()

    await asyncio.wait_for(complete.wait(), timeout=timeout)


class FramePublisher:
    async def publish_frame(self, frame: Any) -> None:
        raise NotImplementedError


class NullFramePublisher(FramePublisher):
    def __init__(self) -> None:
        self.frame_count = 0
        self.last_frame_size: tuple[int, int] | None = None

    async def publish_frame(self, frame: Any) -> None:
        self.frame_count += 1
        self.last_frame_size = (frame.width, frame.height)

        if self.frame_count == 1 or self.frame_count % 120 == 0:
            LOGGER.info(
                "received video frame %s (%sx%s)",
                self.frame_count,
                frame.width,
                frame.height,
            )


@dataclass
class BrowserStreamSession:
    session_id: str
    peer_connection: RTCPeerConnection
    publisher: FramePublisher
    created_at: float = field(default_factory=time.time)
    frame_count: int = 0
    last_frame_at: float | None = None
    video_task: asyncio.Task[None] | None = None

    async def attach_video_track(self, track: Any) -> None:
        if self.video_task and not self.video_task.done():
            self.video_task.cancel()

        self.video_task = asyncio.create_task(self._consume_video(track))

    async def _consume_video(self, track: Any) -> None:
        try:
            while True:
                frame = await track.recv()
                self.frame_count += 1
                self.last_frame_at = time.time()
                await self.publisher.publish_frame(frame)
        except asyncio.CancelledError:
            raise
        except Exception:
            LOGGER.exception("video consumption stopped for %s", self.session_id)

    async def close(self) -> None:
        if self.video_task and not self.video_task.done():
            self.video_task.cancel()
            try:
                await self.video_task
            except asyncio.CancelledError:
                pass

        await self.peer_connection.close()


class BrowserStreamService:
    def __init__(self, publisher: FramePublisher | None = None) -> None:
        self._publisher = publisher or NullFramePublisher()
        self._sessions: dict[str, BrowserStreamSession] = {}

    async def accept_browser_offer(self, offer_sdp: str) -> dict[str, str]:
        peer_connection = RTCPeerConnection()
        session_id = uuid.uuid4().hex[:12]
        session = BrowserStreamSession(
            session_id=session_id,
            peer_connection=peer_connection,
            publisher=self._publisher,
        )
        self._sessions[session_id] = session

        @peer_connection.on("track")
        def _on_track(track: Any) -> None:
            if track.kind != "video":
                return

            asyncio.create_task(session.attach_video_track(track))

        @peer_connection.on("connectionstatechange")
        async def _on_connectionstatechange() -> None:
            if peer_connection.connectionState in {"failed", "closed"}:
                await self.close_session(session_id)

        await peer_connection.setRemoteDescription(
            RTCSessionDescription(sdp=offer_sdp, type="offer")
        )
        answer = await peer_connection.createAnswer()
        await peer_connection.setLocalDescription(answer)
        await wait_for_ice_complete(peer_connection)

        return {
            "session_id": session_id,
            "sdp": peer_connection.localDescription.sdp,
            "type": peer_connection.localDescription.type,
        }

    def get_session_snapshot(self, session_id: str) -> dict[str, Any] | None:
        session = self._sessions.get(session_id)
        if session is None:
            return None

        return {
            "session_id": session.session_id,
            "created_at": session.created_at,
            "connection_state": session.peer_connection.connectionState,
            "ice_gathering_state": session.peer_connection.iceGatheringState,
            "frame_count": session.frame_count,
            "last_frame_at": session.last_frame_at,
        }

    async def close_session(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        if session is None:
            return

        await session.close()
