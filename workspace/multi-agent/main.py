"""Demo: Agent 0 spawns agents named from their tasks."""

from orchestrator import Orchestrator
from agent import Agent

# Root agent — the shell
root = Agent(
    name="shell",
    role="Shell Agent",
    instructions=(
        "You are the main shell agent. You coordinate tasks by spawning child agents. "
        "When you receive a task, break it into subtasks and send them to child agents. "
        "Collect their results and synthesize a final answer."
    ),
)

orch = Orchestrator(root)

# Demo: spawn agents named from their tasks
print("=== Multi-Agent Demo (Task-Named Agents) ===\n")

# Spawn agents from tasks — names come from the task text
agent1 = orch.spawn_from_task(
    "Research the history of artificial intelligence",
    role="Research Agent",
)
print(f"Spawned: '{agent1.name}' from task")

agent2 = orch.spawn_from_task(
    "Write a blog post summarizing the research",
    role="Writer Agent",
)
print(f"Spawned: '{agent2.name}' from task")

print(f"\nAll agents: {list(orch.agents.keys())}")
print(f"Status: {orch.get_status()}\n")

# Send task to first agent
orch.send("shell", agent1.name, "Research the history of artificial intelligence")
print(f"Shell → {agent1.name}: 'Research the history of AI'")

# Run first agent
result1 = orch.run_agent(agent1.name)
print(f"\n{agent1.name} output:\n{result1[0] if result1 else '(empty)'}\n")

# First agent sends result to second
if result1:
    orch.send(agent1.name, agent2.name, f"Summarize this for a blog post: {result1[0]}")
    print(f"{agent1.name} → {agent2.name}: 'Summarize for blog post'")

    # Run second agent
    result2 = orch.run_agent(agent2.name)
    print(f"\n{agent2.name} output:\n{result2[0] if result2 else '(empty)'}\n")

    # Second agent sends final to shell
    if result2:
        orch.send(agent2.name, "shell", f"Final blog post: {result2[0]}")
        print(f"{agent2.name} → Shell: 'Final blog post'")

        # Shell reviews
        result3 = orch.run_agent("shell")
        print(f"\nShell review:\n{result3[0] if result3 else '(empty)'}\n")

print("=== Demo Complete ===")
print(f"Final status: {orch.get_status()}")

orch.close()
