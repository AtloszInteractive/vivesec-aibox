"""task_context: the conversation a follow-up task reads (R-M7, R-M9)."""
import unittest

import task_context


def job(job_id, query, finished, rows=(("X", 15), ("Y", 7)), status="done", **request):
    report = {"title": "Koltseg csoportonkent", "summary": "X 15, Y 7.",
              "sections": [{"heading": "Csoportok", "text": "Ket csoport.", "tables": ["t1"]}],
              "tables": [{"id": "t1", "name": "Csoportok", "columns": ["Csoport", "Osszeg"],
                          "rows": [list(row) for row in rows]}]}
    return {"job_id": job_id, "status": "done", "finished": finished,
            "request": dict(request, query=query),
            "result": {"ok": True, "task_status": status, "report": report}}


class ResultTextTest(unittest.TestCase):
    def test_the_draft_with_its_tables(self):
        text = task_context.result_text(job("a", "q", 1)["result"])
        self.assertIn("Title: Koltseg csoportonkent", text)
        self.assertIn("## Csoportok\nKet csoport.", text)
        self.assertIn("Csoport | Osszeg\nX | 15\nY | 7", text)
        self.assertNotIn("Outcome", text)

    def test_long_tables_are_cut_and_an_empty_run_says_so(self):
        rows = [("r%d" % i, i + 0.5) for i in range(task_context.MAX_TABLE_ROWS + 3)]
        text = task_context.result_text(job("a", "q", 1, rows=rows)["result"])
        self.assertIn("r0 | 0.5", text)
        self.assertIn("(3 more rows)", text)
        self.assertNotIn("r%d |" % (task_context.MAX_TABLE_ROWS + 1), text)
        empty = {"task_status": "empty", "text": "Nothing was computed."}
        self.assertEqual(task_context.result_text(empty),
                         "Outcome: no result\nNothing was computed.")
        self.assertEqual(task_context.result_text(None), "")


class TurnsTest(unittest.TestCase):
    def test_finished_tasks_go_into_the_history_by_time(self):
        history = [{"role": "user", "content": "first", "ts": 10},
                   {"role": "assistant", "content": "a1", "ts": 10},
                   {"role": "user", "content": "third", "ts": 30},
                   {"role": "assistant", "content": "a3", "ts": 30}]
        turns = task_context.task_turns([job("t", "second", 20),
                                         {"job_id": "running", "request": {"query": "x"}}])
        merged = task_context.merge(history, turns)
        self.assertEqual([turn["content"].split("\n")[0] for turn in merged],
                         ["first", "a1", "second", "[Task result]", "third", "a3"])
        self.assertEqual([turn.get("task") for turn in merged[2:4]], ["t", "t"])
        self.assertEqual(len(history), 4)

    def test_only_the_newest_tasks(self):
        jobs = [job(str(i), "q%d" % i, i) for i in range(task_context.MAX_TASKS + 2)]
        turns = task_context.task_turns(jobs)
        self.assertEqual(len(turns), 2 * task_context.MAX_TASKS)
        self.assertEqual(turns[0]["content"], "q2")


class BuildTest(unittest.TestCase):
    def test_nothing_to_follow(self):
        self.assertEqual(task_context.build([], None, None), "")

    def test_the_original_request_the_previous_result_and_the_messages(self):
        previous = job("t", "Add ossze csoportonkent", 20)
        history = task_context.merge(
            [{"role": "user", "content": "Mennyi a koltseg?", "ts": 10},
             {"role": "assistant", "content": "22 Ft.", "ts": 10}],
            task_context.task_turns([previous]))
        text = task_context.build(history, "Mennyi a koltseg?",
                                  {"query": "Add ossze csoportonkent",
                                   "text": task_context.job_text(previous), "job_id": "t"})
        self.assertIn("ORIGINAL REQUEST: Mennyi a koltseg?", text)
        self.assertIn("PREVIOUS REQUEST: Add ossze csoportonkent\nPREVIOUS RESULT:", text)
        self.assertIn("X | 15", text)
        self.assertIn("User: Mennyi a koltseg?\nAssistant: 22 Ft.", text)
        # The previous task is shown once, as the previous result.
        self.assertNotIn("[Task result]", text)
        self.assertEqual(text.count("X | 15"), 1)

    def test_a_long_conversation_loses_its_oldest_messages_first(self):
        history = [{"role": "user" if i % 2 == 0 else "assistant",
                    "content": ("m%d " % i) * 400} for i in range(task_context.MAX_MESSAGES)]
        text = task_context.build(history, None, {"query": "q", "text": "RESULT", "job_id": "x"})
        self.assertLessEqual(len(text), task_context.MAX_CONTEXT_CHARS)
        self.assertIn("RESULT", text)
        self.assertIn("m%d" % (task_context.MAX_MESSAGES - 1), text)
        self.assertNotIn("m0 ", text)

    def test_the_root_of_a_chain(self):
        history = [{"role": "user", "content": "first"}, {"role": "assistant", "content": "a"}]
        self.assertEqual(task_context.origin_of(history, {"root_query": "root", "query": "q"}),
                         "root")
        self.assertEqual(task_context.origin_of(history, {"query": "q"}), "first")
        self.assertEqual(task_context.origin_of([], {"query": "q"}), "q")
        self.assertIsNone(task_context.origin_of([], None))

    def test_a_refinement_reads_the_whole_result_and_keeps_it(self):
        """W5: a refinement came back with the correction alone; it gets every table of
        the result it refines (a follow-up only the first ones) and the rule to keep it."""
        previous = job("t", "Foglald ossze a szerzodest", 20)
        tables = [{"id": "t%d" % i, "name": "Tabla %d" % i, "columns": ["A"],
                   "rows": [["v%d" % i]]} for i in range(1, 8)]
        previous["result"]["report"]["tables"] = tables
        previous["result"]["report"]["sections"] = []
        shown = {"query": "q", "job_id": "t"}
        follow = task_context.build([], None, dict(shown, text=task_context.job_text(previous)))
        self.assertNotIn("Table: Tabla 7", follow)
        self.assertNotIn("REFINES", follow)
        text = task_context.build([], None, dict(shown, text=task_context.job_text(
            previous, refine=True)), refine=True)
        self.assertIn("Table: Tabla 7\nA\nv7", text)
        self.assertIn(task_context.REFINE_RULE, text)


if __name__ == "__main__":
    unittest.main()
