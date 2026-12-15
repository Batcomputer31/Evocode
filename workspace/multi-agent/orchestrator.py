"""Orchestrator — manages agent lifecycle, spawns children, routes messages."""

from agent import Agent, Message


class Orchestrator:
    """Manages a root agent and its children."""

    def __init__(self, root: Agent):
        self.root = root
        self.agents: dict[str, Agent] = {root.name: root}
        self._next_id = 0

    def spawn(self, name: str, role: str, instructions: str) -> Agent:
        """Spawn a peer agent managed by the orchestrator."""
        agent = Agent(name=name, role=role, instructions=instructions)
        self.agents[name] = agent
        return agent

    def spawn_from_task(self, task: str, role: str = "Worker Agent",
                        instructions: str = "") -> Agent:
        """Auto-name a peer agent from the task description."""
        # Generate a short name from the task (first 2-3 words, lowercase)
        words = task.strip().lower().split()
        name = "_".join(words[:3]).replace(".", "").replace(",", "")
        if not name:
            name = f"agent_{self._next_id}"
            self._next_id += 1
        agent = Agent(name=name, role=role, instructions=instructions or task)
        self.agents[name] = agent
        return agent

    def send(self, from_name: str, to_name: str, content: str, msg_type: str = "text"):
        """Send a message from one agent to another."""
        if from_name not in self.agents:
            raise ValueError(f"Agent '{from_name}' not found")
        if to_name not in self.agents:
            raise ValueError(f"Agent '{to_name}' not found")

        msg = Message(
            from_agent=from_name,
            to_agent=to_name,
            content=content,
            msg_type=msg_type,
        )
        self.agents[to_name].enqueue(msg)

    def run_agent(self, name: str, system_prompt: str = "", max_turns: int = 10) -> list[str]:
        """Run an agent until its queue is empty."""
        if name not in self.agents:
            raise ValueError(f"Agent '{name}' not found")
        return self.agents[name].run_loop(system_prompt, max_turns)

    def run_all(self, system_prompt: str = "", max_turns: int = 10) -> dict[str, list[str]]:
        """Run all agents in sequence until all are idle."""
        results = {}
        for name, agent in self.agents.items():
            if agent.has_pending():
                results[name] = agent.run_loop(system_prompt, max_turns)
        return results

    def get_status(self) -> dict:
        """Return status of all agents."""
        return {
            name: {
                "pending": len(agent.queue),
                "children": len(agent.children),
                "history_len": len(agent.history),
            }
            for name, agent in self.agents.items()
        }

    def close(self):
        for agent in self.agents.values():
            agent.close()
