"""Core agent — can chat, spawn children, and handle tasks."""

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional

import httpx

from config import BASE_URL, MODEL, API_KEY


@dataclass
class Message:
    """A message between agents."""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    from_agent: str = ""
    to_agent: str = ""
    content: str = ""
    msg_type: str = "text"  # text, task, result, spawn
    timestamp: float = field(default_factory=time.time)


class Agent:
    """An AI agent that can call the LLM, hold a queue, and spawn children."""

    def __init__(self, name: str, role: str, instructions: str,
                 parent: Optional["Agent"] = None):
        self.name = name
        self.role = role
        self.instructions = instructions
        self.parent = parent
        self.children: dict[str, "Agent"] = {}  # id -> Agent
        self.queue: list[Message] = []
        self.history: list[dict] = []
        self._client = httpx.Client(timeout=120)

    # ---- LLM ----

    def _call_llm(self, messages: list[dict], max_tokens: int = 2048) -> str:
        """Send a chat completion request to the local model."""
        payload = {
            "model": MODEL,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.3,
        }
        headers = {}
        if API_KEY:
            headers["Authorization"] = f"Bearer {API_KEY}"
        resp = self._client.post(f"{BASE_URL}/chat/completions", json=payload, headers=headers)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]

    # ---- queue ----

    def enqueue(self, msg: Message):
        self.queue.append(msg)

    def dequeue(self) -> Optional[Message]:
        if self.queue:
            return self.queue.pop(0)
        return None

    def has_pending(self) -> bool:
        return bool(self.queue)

    # ---- spawn ----

    def spawn(self, name: str, role: str, instructions: str) -> "Agent":
        """Create a child agent and return it."""
        child = Agent(name, role, instructions, parent=self)
        self.children[child.name] = child
        return child

    # ---- run a turn ----

    def run_turn(self, system_prompt: str = "") -> str:
        """Process one pending message (or the last history entry) via LLM."""
        # Build conversation history
        msgs = []
        if system_prompt:
            msgs.append({"role": "system", "content": system_prompt})
        elif self.instructions:
            msgs.append({"role": "system", "content": self.instructions})

        for h in self.history:
            msgs.append(h)

        # If there's a pending message, add it as user input
        msg = self.dequeue()
        if msg:
            msgs.append({"role": "user", "content": msg.content})
            self.history.append({"role": "user", "content": msg.content})
        elif not msgs:
            return "(no input)"

        reply = self._call_llm(msgs)
        self.history.append({"role": "assistant", "content": reply})
        return reply

    # ---- run until idle ----

    def run_loop(self, system_prompt: str = "", max_turns: int = 10) -> list[str]:
        """Keep processing until queue is empty or max_turns reached."""
        outputs = []
        for _ in range(max_turns):
            if not self.has_pending():
                break
            out = self.run_turn(system_prompt)
            outputs.append(out)
        return outputs

    # ---- close ----

    def close(self):
        self._client.close()
