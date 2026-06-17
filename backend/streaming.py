import asyncio
import io
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from aiortc import RTCIceCandidate, RTCPeerConnection, RTCSessionDescription
from aiortc.sdp import candidate_from_sdp


LOGGER = logging.getLogger("mapgl.streaming")


async def wait_for_ice_complete(
    peer_connection: RTCPeerConnection,
    timeout: float = 5.0,
) -> bool:
    if peer_connection.iceGatheringState == "complete":
        return True

    complete = asyncio.Event()

    @peer_connection.on("icegatheringstatechange")
    def _on_ice_gathering_state_change() -> None:
        if peer_connection.iceGatheringState == "complete":
            complete.set()

    try:
        await asyncio.wait_for(complete.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        return False

    return True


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


class MjpegFrameHub:
    def __init__(self, jpeg_quality: int = 80) -> None:
        self.jpeg_quality = max(1, min(95, jpeg_quality))
        self._condition = asyncio.Condition()
        self._frame_id = 0
        self._jpeg: bytes | None = None
        self._updated_at: float | None = None
        self._width: int | None = None
        self._height: int | None = None

    async def update(self, jpeg: bytes, width: int, height: int) -> None:
        async with self._condition:
            self._frame_id += 1
            self._jpeg = jpeg
            self._width = width
            self._height = height
            self._updated_at = time.time()
            self._condition.notify_all()

    async def wait_for_frame(
        self,
        last_frame_id: int,
        timeout: float = 15.0,
    ) -> tuple[int, bytes] | None:
        async with self._condition:
            if self._frame_id <= last_frame_id:
                try:
                    await asyncio.wait_for(self._condition.wait(), timeout=timeout)
                except asyncio.TimeoutError:
                    return None

            if self._jpeg is None:
                return None

            return self._frame_id, self._jpeg

    def snapshot(self) -> dict[str, Any]:
        return {
            "frame_id": self._frame_id,
            "has_frame": self._jpeg is not None,
            "updated_at": self._updated_at,
            "width": self._width,
            "height": self._height,
            "jpeg_quality": self.jpeg_quality,
        }


class MjpegFramePublisher(FramePublisher):
    def __init__(self, frame_hub: MjpegFrameHub) -> None:
        self.frame_hub = frame_hub
        self.frame_count = 0

    async def publish_frame(self, frame: Any) -> None:
        image = frame.to_image()
        width, height = image.size

        buffer = io.BytesIO()
        image.save(
            buffer,
            format="JPEG",
            quality=self.frame_hub.jpeg_quality,
            optimize=False,
        )

        self.frame_count += 1
        await self.frame_hub.update(buffer.getvalue(), width, height)

        if self.frame_count == 1 or self.frame_count % 120 == 0:
            LOGGER.info(
                "published mjpeg frame %s (%sx%s)",
                self.frame_count,
                width,
                height,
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
            if peer_connection.connectionState in {"failed", "closed", "disconnected"}:
                await self.close_session(session_id)

        await peer_connection.setRemoteDescription(
            RTCSessionDescription(sdp=offer_sdp, type="offer")
        )
        answer = await peer_connection.createAnswer()
        await peer_connection.setLocalDescription(answer)
        ice_complete = await wait_for_ice_complete(peer_connection, timeout=10.0)
        if not ice_complete:
            LOGGER.warning(
                "ICE gathering timed out for browser stream session %s; replying with partial candidates",
                session_id,
            )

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

    async def add_remote_ice_candidates(
        self,
        session_id: str,
        candidates: list[dict[str, Any]],
    ) -> int:
        session = self._sessions.get(session_id)
        if session is None:
            raise KeyError(session_id)

        added = 0
        for candidate_data in candidates:
            candidate_sdp = candidate_data.get("candidate")
            if not candidate_sdp:
                continue

            try:
                parsed = candidate_from_sdp(candidate_sdp.replace("candidate:", "", 1))
                ice_candidate = RTCIceCandidate(
                    component=parsed.component,
                    foundation=parsed.foundation,
                    ip=parsed.host,
                    port=parsed.port,
                    priority=parsed.priority,
                    protocol=parsed.transport,
                    type=parsed.type,
                    relatedAddress=parsed.related_address,
                    relatedPort=parsed.related_port,
                    sdpMid=candidate_data.get("sdpMid"),
                    sdpMLineIndex=candidate_data.get("sdpMLineIndex"),
                    tcpType=parsed.tcptype,
                )
                await session.peer_connection.addIceCandidate(ice_candidate)
                added += 1
            except Exception:
                LOGGER.warning(
                    "skipping malformed remote ICE candidate for stream session %s",
                    session_id,
                )

        return added

    async def close_all_sessions(self) -> None:
        session_ids = list(self._sessions.keys())
        for session_id in session_ids:
            await self.close_session(session_id)
