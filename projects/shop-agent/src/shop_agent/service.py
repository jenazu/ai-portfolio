"""Running chats: one `Chat` per visitor, kept in memory until it goes quiet."""

from __future__ import annotations

import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from llm_core import LLMClient
from shop_core import OrderReader, ShopClient

from .agent import CHAT_FULL, Chat, Limits, Turn
from .store import ChatStore, QueuedHandoff
from .trace import Trace

IDLE_S = 30 * 60
MAX_CHATS = 500


class UnknownChatError(Exception):
    """The chat ended, was never started, or was lost in a restart."""


class ChatBusyError(Exception):
    """The previous message of this chat is still being answered."""


class TooManyChatsError(Exception):
    """This address, or the server, has started too many chats."""


@dataclass
class _Session:
    chat: Chat
    used_at: float
    queued: list[QueuedHandoff] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass
class Outcome:
    session: str
    turn: Turn
    handoffs: list[QueuedHandoff]

    @property
    def ended(self) -> bool:
        return self.turn.reply == CHAT_FULL


class ChatService:
    def __init__(
        self,
        llm: LLMClient,
        shop: ShopClient,
        orders: OrderReader,
        store: ChatStore,
        *,
        now: Callable[[], datetime],
        limits: Limits | None = None,
        chats_per_hour: int = 20,
        trace: Trace | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.llm, self.shop, self.store = llm, shop, store
        self._orders = orders
        self._now = now
        self._limits = limits or Limits()
        self._chats_per_hour = chats_per_hour
        self._trace = trace
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions: dict[str, _Session] = {}
        self._starts: dict[str, deque[float]] = {}

    def send(self, session_id: str | None, text: str, *, address: str) -> Outcome:
        """Answer one message, in a new chat when there is no session id.

        Raises BudgetExceededError when the server's budget is spent.
        """
        if self.llm.tracker:
            self.llm.tracker.check_budget()
        if session_id is None:
            session_id = self._start(address)
        with self._lock:
            self._drop_idle()
            session = self._sessions.get(session_id)
            if session is None:
                raise UnknownChatError("This chat has ended. Please start a new one.")
            if not session.lock.acquire(blocking=False):
                raise ChatBusyError("Your last message is still being answered.")
        try:
            session.queued.clear()
            turn = session.chat.send(text)
            self.store.add_turn(session.chat.id, text, turn)
            return Outcome(session_id, turn, list(session.queued))
        finally:
            session.used_at = self._clock()
            session.lock.release()

    def _start(self, address: str) -> str:
        queued: list[QueuedHandoff] = []
        chat = Chat(
            self.llm,
            self.shop,
            self._orders,
            now=self._now,
            limits=self._limits,
            trace=self._trace,
            # Saved at once, inside the tool call: the model may only say that a request was
            # passed on when it is really in the queue.
            on_handoff=lambda handoff: queued.append(self.store.add_handoff(chat.id, handoff)),
        )
        # The chat id is in the logs; whoever holds the session id can read order details.
        session_id = secrets.token_urlsafe(24)
        now = self._clock()
        with self._lock:
            self._drop_idle()
            starts = self._starts.setdefault(address, deque())
            if len(starts) >= self._chats_per_hour or len(self._sessions) >= MAX_CHATS:
                raise TooManyChatsError("Too many new chats. Please try again later.")
            starts.append(now)
            self._sessions[session_id] = _Session(chat, now, queued)
        return session_id

    def _drop_idle(self) -> None:
        """Call with the lock held."""
        now = self._clock()
        for session_id, session in list(self._sessions.items()):
            if now - session.used_at > IDLE_S and not session.lock.locked():
                del self._sessions[session_id]
        for address, starts in list(self._starts.items()):
            while starts and now - starts[0] > 3600:
                starts.popleft()
            if not starts:
                del self._starts[address]
