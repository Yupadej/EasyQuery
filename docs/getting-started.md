# Getting started

This gets the API and the demo clothing-store database running on your machine. The
steps are the same on Windows, macOS and Linux; only the install commands differ.

## 1. Install the prerequisites

You need four things: Git, Docker, Task and Ollama.

=== "Windows"

    ```powershell
    winget install Git.Git
    winget install Docker.DockerDesktop
    winget install Task.Task
    winget install Ollama.Ollama
    ```

    Start Docker Desktop once after installing it and wait until it says it is running.

=== "macOS"

    ```bash
    brew install git go-task ollama
    brew install --cask docker
    ```

    Start Docker Desktop once after installing it.

=== "Linux"

    Install [Docker Engine with the Compose plugin](https://docs.docker.com/engine/install/),
    [Task](https://taskfile.dev/installation/) and
    [Ollama](https://ollama.com/download/linux) for your distribution.

Then download the default model (about 2 GB):

```bash
ollama pull qwen2.5-coder:3b
```

!!! tip "Bigger model, better SQL"
    With 16 GB of RAM or a GPU, `qwen2.5-coder:7b` writes noticeably better joins. Pull
    it and set `OLLAMA_MODEL=qwen2.5-coder:7b` in `.env`.

## 2. Get the code

```bash
git clone <your-repo-url> EasyQuery
cd EasyQuery
```

## 3. Configure (optional)

Every setting has a default, so this step is optional. To change passwords or ports,
copy the example file and edit it:

=== "Windows (PowerShell)"

    ```powershell
    Copy-Item .env.example .env
    ```

=== "macOS / Linux"

    ```bash
    cp .env.example .env
    ```

See [Configuration](configuration.md) for every setting.

## 4. Start the stack

```bash
task dev
```

The first run builds the backend image, which takes a few minutes. Leave this terminal
open; it shows the API logs. Stop everything with ++ctrl+c++.

## 5. Load the demo data

In a second terminal, in the same folder:

```bash
task seed
```

This creates the clothing-store tables, fills them with about 20,000 orders, sets up the
read-only account Easy Query uses, and prints a few questions with their correct answers.

## 6. Check that everything is connected

Open <http://localhost:8000/api/health/ready>. You should see:

```json
{
  "status": "ready",
  "components": [
    {"name": "database:demo", "status": "ok", "...": "..."},
    {"name": "llm", "status": "ok", "detail": "ollama / qwen2.5-coder:3b", "...": "..."}
  ]
}
```

The interactive API docs are at <http://localhost:8000/docs>.

## 7. Ask your first question

```bash
task ask -- "How many Calvin Klein t-shirts were sold on November 28, 2025?"
```

You get the SQL the model wrote and the result. The correct answer is 12; small local
models sometimes get it wrong, and the SQL shows you why. The first question takes longer
because it downloads the embedding model (about 70 MB) once. See
[Asking questions](asking-questions.md) for the API, the response format and tips for
better answers.

## 8. Use your own data

Add your own database or upload a CSV or Excel file, then ask about it the same way. See
[Connecting your data](connecting-data.md).

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `database:demo` is `error` | Run `task seed`. If it still fails, check `docker compose ps` shows `db` as healthy. |
| `llm` says Ollama is not reachable | Make sure the Ollama app is running (`ollama list` should work). |
| `llm` says the model was not found | Run the `ollama pull` command shown in the message. |
| Port 5433 or 8000 already in use | Set `DEMO_DB_PORT` or `API_PORT` in `.env`, then `task down` and `task dev`. |
| Linux: `llm` unreachable from Docker | Ollama listens on 127.0.0.1 by default. Run it with `OLLAMA_HOST=0.0.0.0` so containers can reach it. |
| PowerShell shows `>>` after a command | A quote was not closed. Press ++ctrl+c++ and retype the quotes as plain `"` characters. |
| `task ask` says the service is not running | `task ask` uses the running stack; start `task dev` first. |
| Answers are slow | Local models on CPU take seconds per question. A GPU, or a hosted model, is much faster. |
| Wrong answers | See [Getting better answers](asking-questions.md#getting-better-answers). |
| Can't connect to a database on your computer | Inside Docker use `host.docker.internal` as the host, not `localhost`. |
| "Could not decrypt a saved connection" | `SECRET_KEY` changed since the connection was saved. Remove it and add it again. |

## Without Task

Task only wraps Docker Compose. These are the equivalents:

| Task | Docker Compose |
| --- | --- |
| `task dev` | `docker compose up --build` |
| `task seed` | `docker compose run --rm backend python -m seed` |
| `task test` | `docker compose run --rm backend pytest` |
| `task ask -- "..."` | `docker compose exec backend python -m app.cli ask "..."` |
| `task down` | `docker compose down` |
| `task docs` | `docker compose --profile docs up docs` |
