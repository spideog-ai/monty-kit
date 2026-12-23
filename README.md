# monty-kit

monty-kit is an open-source kit for running an AI agent across several Raspberry Pis at home. The hub Pi runs the agent and talks to you on Telegram or Discord. Each worker Pi runs a small tool server that turns its hardware into tools: take a photo, read a sensor, switch a pin, report its health.

To try the fleet without a Pi, run the Docker [simulator](sim/README.md). Its hardware is fake, so it proves nothing about the real boards.
