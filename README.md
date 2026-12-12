# Autonomous Task-Planning Agent

Turn a study-session goal into a timed Markdown agenda. The agent selects tools, records the results, and changes its plan when a lookup fails. This workshop-planning application is a new implementation of the project described in Om Chaubey’s résumé.

## Run a workshop

From the repository root, use Python 3.12. The default planner runs offline with the standard library.

```sh
python task_planner.py plan "Plan a 90-minute Python workshop for beginners"
```

The command prints a run ID, a trace, and the path to `.workshop/<run-id>/agenda.md`. For this example it looks up the Python modules, chooses the local reading, allocates exactly 90 minutes, and saves the agenda. Use `--topic` or `--minutes` to override the values inferred from the goal.

## See it recover

```sh
python task_planner.py plan "Design a 45-minute workshop on pottery" --steps 2
python task_planner.py status RUN_ID
python task_planner.py resume RUN_ID
```

The local catalog covers Python, SQL, and Git. With pottery, the first lookup reports a miss. The next decision builds a general outline for pottery. Resuming the run finishes the agenda using the saved state. Replace `RUN_ID` with the printed ID. Use `--workspace PATH` **before** the subcommand to choose another storage directory.

## Tool loop

| Tool | Result |
| --- | --- |
| `from_catalog` / `general_outline` | Look up a workshop outline or construct a fallback. |
| `find_reading` / `catalog_reading` | Search the Open Library REST API when enabled, or select the local reading. |
| `build_agenda` | Allocate the exact duration across four modules using balanced or practice-heavy timing. |
| `save_agenda` | Write the finished Markdown file into the run’s own directory. |

SQLite stores the goal, tool decisions, results, and errors. Each completed step is checkpointed in a transaction. Saving the agenda uses atomic replacement, so a retry can safely finish an interrupted save. Runs stop after 12 decisions. Tool schemas, prerequisites, and argument checks are in [the registry](workshop_tools.py).

## Optional online tools

- Add `--online-books` to permit a read-only Open Library search. Only the workshop topic is sent. The planner can use the local reading if the service has no result or is unavailable.
- Install `python -m pip install -r requirements.txt`, set `OPENAI_API_KEY` in your environment, and add `--model MODEL_ID` to use OpenAI Responses function calling. The model receives the goal, run state, prior tool results, and available schemas. Python validates and runs the selected tool. Choose a model available to your account.

## Tests

```sh
python -m unittest discover -v
```

The suite exercises actual agenda creation, time allocation, failure recovery, durable resume, and bounded execution. Provider and book-service tests use simulated responses. [Read the tests](test_planner.py).
