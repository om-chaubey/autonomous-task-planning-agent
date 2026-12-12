"""Tools available to the workshop planner. No shell or arbitrary network tool."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CATALOG = Path(__file__).with_name("catalog.json")


class ToolError(ValueError):
    pass


def reading_search(topic):
    params = urlencode({"q": topic, "limit": 1, "fields": "title,author_name,key"})
    request = Request("https://openlibrary.org/search.json?" + params,
                      headers={"User-Agent": "StudyWorkshopPlanner/1.0 (public educational demo)"})
    try:
        with urlopen(request, timeout=6) as response:
            data = json.loads(response.read(100_000))
        first = data["docs"][0]
        title = first["title"]
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Missing title")
        return {"title": title[:200], "authors": [str(s)[:100] for s in first.get("author_name", [])[:3]],
                "source": "Open Library"}
    except (URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as error:
        raise ToolError("No usable Open Library result. Use the catalog reading.") from error


def from_catalog(state, args, run_dir, lookup):
    rows = json.loads(CATALOG.read_text(encoding="utf-8"))
    target = state["topic"].casefold()
    for record in rows:
        if any(alias in target.split() or alias == target for alias in record["aliases"]):
            return {"outline": {k: record[k] for k in ("modules", "reading")}, "outline_source": "catalog"}
    raise ToolError("Topic missing from catalog. Use a general outline for this topic.")


def general_outline(state, args, run_dir, lookup):
    topic = state["topic"]
    return {"outline": {"modules": ["Map the basics of " + topic, "Work through a guided example",
                                    "Try an independent exercise", "Compare approaches and reflect"],
                        "reading": "Facilitator's introductory notes on " + topic},
            "outline_source": "general"}


def find_reading(state, args, run_dir, lookup):
    if not state["online_books"]:
        raise ToolError("Online book lookup is disabled for this run.")
    return {"reading": lookup(state["topic"])}


def catalog_reading(state, args, run_dir, lookup):
    return {"reading": {"title": state["outline"]["reading"], "source": "workshop notes", "authors": []}}


def build_agenda(state, args, run_dir, lookup):
    modules = state["outline"]["modules"]
    if args["format"] not in ("balanced", "practice-heavy"):
        raise ToolError("Choose balanced or practice-heavy.")
    weights = [2, 3, 4, 1] if args["format"] == "practice-heavy" else [1, 1, 1, 1]
    total = state["minutes"]
    durations = [total * w // sum(weights) for w in weights]
    # Award leftover minutes by largest remainder so the running clock ends on time.
    order = sorted(range(len(weights)), key=lambda i: -(total * weights[i] % sum(weights)))
    for i in order[:total-sum(durations)]:
        durations[i] += 1
    agenda = []
    elapsed = 0
    for module, duration in zip(modules, durations):
        agenda.append({"start": elapsed, "minutes": duration, "activity": module})
        elapsed += duration
    return {"agenda": agenda}


def save_agenda(state, args, run_dir, lookup):
    lines = ["# " + state["topic"] + " workshop", "", f'Duration: {state["minutes"]} minutes', "",
             "| Start (min) | Duration (min) | Activity |", "| ---: | ---: | --- |"]
    for step in state["agenda"]:
        activity = step["activity"].replace("|", r"\|")
        lines.append(f'| {step["start"]} | {step["minutes"]} | {activity} |')
    reading = state["reading"]
    lines.extend(["", "## Suggested reading", "", reading["title"] + " (" + reading["source"] + ")", ""])
    run_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=run_dir, encoding="utf-8", newline="\n", delete=False) as fp:
        temp = Path(fp.name)
        try:
            fp.write("\n".join(lines))
        except BaseException:
            fp.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, run_dir / "agenda.md")
    finally:
        temp.unlink(missing_ok=True)
    return {"artifact": "agenda.md"}


def spec(description, handler, needs=(), properties=None):
    properties = properties or {}
    return {"handler": handler, "needs": needs, "schema": {"type": "function", "name": handler.__name__,
            "description": description, "strict": True, "parameters": {"type": "object",
            "properties": properties, "required": list(properties), "additionalProperties": False}}}


TOOLS = {s["schema"]["name"]: s for s in (
    spec("Find the topic's teaching modules in the local catalog.", from_catalog),
    spec("Make a general outline when the catalog has no matching topic.", general_outline),
    spec("Look for a reading on Open Library, only when enabled.", find_reading, ("outline",)),
    spec("Use the local reading from the selected outline.", catalog_reading, ("outline",)),
    spec("Allocate the exact session duration across four modules.", build_agenda, ("outline", "reading"),
         {"format": {"type": "string", "enum": ["balanced", "practice-heavy"]}}),
    spec("Save the finished Markdown agenda in this run's folder.", save_agenda, ("agenda", "reading")),
)}


def dispatch(name, args, state, run_dir, lookup=reading_search):
    if name not in TOOLS or not isinstance(args, dict):
        raise ToolError("Unknown tool or invalid arguments.")
    tool = TOOLS[name]
    schema = tool["schema"]["parameters"]
    if set(args) != set(schema["required"]):
        raise ToolError("Unexpected or missing tool arguments.")
    for key, field in schema["properties"].items():
        if not isinstance(args[key], str) or args[key] not in field["enum"]:
            raise ToolError("Invalid value for " + key)
    if any(key not in state for key in tool["needs"]):
        raise ToolError("Required earlier step is missing.")
    output_key = {"from_catalog": "outline", "general_outline": "outline", "find_reading": "reading",
                  "catalog_reading": "reading", "build_agenda": "agenda", "save_agenda": "artifact"}.get(name)
    if output_key and output_key in state:
        raise ToolError("Step already completed.")
    return tool["handler"](state, args, run_dir, lookup)
