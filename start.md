# Implementation status

The project is implemented sequentially according to the phases requested by the
product owner. Phase 17 is complete: Claude records meals, training and steps
through the MCP connector at `PUBLIC_URL/mcp`. Running the food estimator against OpenAI requires a key in `.env`.

Run the development application with:

```bash
docker compose up --build
```

See [`README.md`](./README.md) for the complete setup and verification guide.
