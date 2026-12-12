import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from task_planner import MAX_STEPS, OpenAIPlanner, WorkshopRuns, parse_goal
from workshop_tools import TOOLS, ToolError, dispatch


class PlannerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.runs = WorkshopRuns(self.root)
        self.addCleanup(self.runs.db.close)

    def test_catalog_workshop_and_artifact(self):
        run = self.runs.create("Plan a 90-minute Python workshop for beginners")
        result = self.runs.advance(run)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["state"]["topic"], "Python")
        self.assertEqual(result["state"]["outline_source"], "catalog")
        agenda = result["state"]["agenda"]
        self.assertEqual(sum(x["minutes"] for x in agenda), 90)
        self.assertEqual(agenda[-1]["start"] + agenda[-1]["minutes"], 90)
        self.assertIn("Write and test a small function", (self.root / run / "agenda.md").read_text())
        self.assertEqual(self.runs.advance(run), result)

    def test_records_failure_and_replans_unknown_topic(self):
        run = self.runs.create("Design a workshop on pottery", minutes=45)
        result = self.runs.advance(run)
        self.assertEqual([(e["tool"], e["status"]) for e in result["events"][:2]],
                         [("from_catalog", "error"), ("general_outline", "ok")])
        self.assertEqual(result["state"]["outline_source"], "general")
        self.assertEqual(result["status"], "completed")

    def test_resume_after_reopen_preserves_history(self):
        run = self.runs.create("Plan a 1-hour SQL workshop")
        self.assertEqual(self.runs.advance(run, steps=1)["status"], "pending")
        other = WorkshopRuns(self.root)
        try:
            result = other.advance(run)
        finally:
            other.db.close()
        self.assertEqual([e["tool"] for e in result["events"]].count("from_catalog"), 1)
        self.assertEqual(result["state"]["minutes"], 60)

    def test_disabled_online_lookup_never_calls_network(self):
        run = self.runs.create("Plan a Python workshop")
        self.runs.advance(run, lookup=lambda _: self.fail("Unexpected network call"))

    def test_online_failure_falls_back(self):
        def unavailable(topic):
            raise ToolError("Book service timed out.")
        run = self.runs.create("Plan a SQL workshop", online_books=True)
        result = self.runs.advance(run, lookup=unavailable)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["state"]["reading"]["source"], "workshop notes")
        self.assertEqual([e["tool"] for e in result["events"] if e["status"] == "error"], ["find_reading"])

    def test_opt_in_book_result_is_saved(self):
        run = self.runs.create("Plan a Git workshop", online_books=True)
        book = {"title":"Version History", "authors":["Example"], "source":"Open Library"}
        result = self.runs.advance(run, lookup=lambda topic: book)
        self.assertEqual(result["state"]["reading"], book)

    def test_step_limit_bounds_a_repeating_planner(self):
        planner = Mock()
        planner.choose.return_value = ("unknown_tool", {})
        run = self.runs.create("Plan a Python workshop")
        result = self.runs.advance(run, planner=planner)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(planner.choose.call_count, MAX_STEPS)
        self.assertFalse((self.root / run / "agenda.md").exists())

    def test_no_arbitrary_tool_paths_or_out_of_order_save(self):
        for name, args in [("save_agenda", {"path": "../outside"}), ("save_agenda", {}), ("shell", {})]:
            with self.assertRaises(ToolError):
                dispatch(name, args, {}, self.root)

    def test_practice_format_and_duration_bounds(self):
        run = self.runs.create("Plan a hands-on workshop on Git", minutes=17)
        agenda = self.runs.advance(run)["state"]["agenda"]
        self.assertGreater(agenda[2]["minutes"], agenda[0]["minutes"])
        self.assertEqual(sum(a["minutes"] for a in agenda), 17)
        with self.assertRaises(ValueError):
            parse_goal("Plan a 3-minute SQL workshop")
        with self.assertRaises(ValueError):
            parse_goal("Open a random file")

    def test_function_call_adapter_supplies_schemas_and_uses_model_decision(self):
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(output=[
            SimpleNamespace(type="function_call", name="build_agenda", arguments='{"format":"balanced"}')])
        planner = OpenAIPlanner("scripted", client)
        self.assertEqual(planner.choose({"goal":"a workshop"}, []), ("build_agenda", {"format":"balanced"}))
        request = client.responses.create.call_args.kwargs
        self.assertEqual({t["name"] for t in request["tools"]}, set(TOOLS))
        self.assertFalse(request["store"])
        self.assertEqual(json.loads(request["input"])["events"], [])
        client.responses.create.return_value = SimpleNamespace(output=[])
        with self.assertRaises(ToolError):
            planner.choose({}, [])


if __name__ == "__main__":
    unittest.main()
