from dataclasses import replace
import unittest
from unittest.mock import patch

from labs.adapters import encode, normalize, Usage
from labs.request_diff import compare, wire
from labs.loading import ACTOR, catalog, run
from examples.capabilities import Scope


class ModelProtocolTests(unittest.TestCase):
    def test_call_identity_in_each_dialect(self):
        turns = [("assistant", "read", "A"), ("tool", "done", "A")]
        for dialect, key, slot in [("chat", "messages", "call_id"), ("parts", "parts", "ref")]:
            messages = encode(dialect, [], turns)[key]
            self.assertEqual([item[slot] for item in messages], ["A", "A"])

    def test_unsupported_options_never_disappear(self):
        with self.assertRaises(ValueError):
            encode("parts", [], [], effort="high")
        self.assertEqual(encode("chat", [], [], effort="low")["effort"], "low")
        with self.assertRaises(ValueError):
            encode("chat", [], [("tool", "done", None)])

    def test_counters_and_missing_usage(self):
        self.assertEqual(normalize("chat", {"input": 10, "hit": 0}), Usage(10, 0))
        self.assertEqual(normalize("chat", {"input": 10}), Usage(10, None))
        self.assertEqual(normalize("parts", {"prompt": 10, "fresh": 3}), Usage(10, 7))
        for counters in [{"hit": True}, {"hit": 8, "miss": 3}, {"miss": -1}, {"hit": 11}]:
            with self.assertRaises(ValueError):
                normalize("chat", {"input": 10, **counters})

    def test_structural_vs_byte_prefix(self):
        a = {"messages": ["测试"]}
        b = {"messages": ["测试", "ok"]}
        diff = compare(a, b)
        self.assertEqual((diff.kind, diff.path), ("append only", "$.messages[1]"))
        self.assertEqual(diff.common_bytes, len(wire(a)) - 2)
        self.assertEqual(compare(a, a).kind, "unchanged")

    def test_order_and_type_changes(self):
        a = {"tools": ["read", "inspect"], "messages": [1]}
        self.assertEqual(compare(a, dict(reversed(list(a.items())))).common_bytes, 2)
        self.assertEqual(compare(a, {**a, "messages": [True, 2]}).kind, "changed")
        self.assertEqual(compare(a, {**a, "tools": ["inspect", "read"]}).path, "$.tools[0]")

    def test_history_rewrite_is_not_append(self):
        a = {"messages": [{"role": "user", "content": "x"}]}
        b = {"messages": [{"role": "user", "content": "y"}, {}]}
        self.assertEqual(compare(a, b).path, "$.messages[0].content")


class LoadingTests(unittest.TestCase):
    def test_dispatch_uses_the_version_seen_at_discovery(self):
        for lazy in (False, True):
            for change, reason in [("upgrade", "reload definition"), ("delete", "unavailable"),
                                   ("disable", "unavailable"), ("revoke", "unavailable")]:
                tools = catalog(0)

                def selections():
                    yield "search"
                    tool = tools["search"]
                    if change == "delete":
                        del tools["search"]
                    elif change == "upgrade":
                        tools["search"] = replace(tool, version=2)
                    elif change == "disable":
                        tools["search"] = replace(tool, enabled=False)
                    else:
                        tools["search"] = replace(tool, audience=frozenset())
                    yield "search"

                with self.subTest(lazy=lazy, change=change), self.assertRaisesRegex(PermissionError, reason):
                    run(tools, ACTOR, selections(), lazy=lazy)

    def test_new_definition_appends_and_revocation_removes_old_input(self):
        tools = catalog(0)

        def selections():
            yield "search"
            yield "report"
            tools["search"] = replace(tools["search"], enabled=False)
            yield "report"

        with patch("labs.loading.wire", wraps=wire) as sent:
            run(tools, ACTOR, selections(), lazy=True)
        requests = [c.args[0] for c in sent.call_args_list if "call" in c.args[0]]
        self.assertEqual([[t["name"] for t in r["tools"]] for r in requests],
                         [["search"], ["search", "report"], ["report"]])
        self.assertEqual(requests[-1]["directory"], [{"name": "report", "version": 1}])

    def test_workload_identical_including_reuse(self):
        workload = ["search", "report", "report"]
        for count in (0, 12):
            tools = catalog(count)
            lazy = run(tools, ACTOR, workload, lazy=True)
            full = run(tools, ACTOR, workload, lazy=False)
            self.assertEqual(lazy.calls, full.calls)
            self.assertEqual((lazy.loads, full.loads), (2, 0))
            self.assertEqual(lazy.request_bytes < full.request_bytes, count == 12)

    def test_permission_and_phase(self):
        tools = catalog()
        with self.assertRaises(PermissionError):
            run(tools, Scope("researcher", "other"), ["search"], lazy=True)
        tools["search"] = replace(tools["search"], phases=frozenset({"plan"}))
        with self.assertRaises(PermissionError):
            run(tools, ACTOR, ["search"], lazy=False)
