"""The provider adapter contract. Any adapter that claims to work must pass ProviderContract; the declared ones must refuse honestly and claim nothing verified."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from app.core import policy   # noqa: E402
from app.core.errors import Failure   # noqa: E402
from app.intelligence import providers   # noqa: E402


class ProviderContract:
    """Mixed into a TestCase. `make()` returns a fresh adapter."""

    def test_it_declares_capabilities_and_only_verified_ones_are_trusted(self):
        c = self.make().capabilities()
        self.assertTrue(c.text)
        for name in c.verified:
            self.assertTrue(getattr(c, name, False), f"{name} is marked verified but not declared")
        for name in c.emulated:
            self.assertTrue(getattr(c, name, False), f"{name} is marked emulated but not declared")
        self.assertEqual(c.trusted("tool_calling"), "tool_calling" in c.verified)

    def test_each_employee_has_a_session_of_its_own_and_contexts_never_mix(self):
        a = self.make()
        s1, s2 = a.open_session("ana"), a.open_session("bo")
        a.generate(s1, "the secret code is 4417")
        reply = a.generate(s2, "what is the code?")
        self.assertNotIn("4417", reply.text)
        self.assertIn("bo", reply.text)
        self.assertIn("1 earlier turns", a.generate(s1, "again").text)
        self.assertIn("0 earlier turns", a.generate(a.open_session("cy"), "hello").text)

    def test_it_is_deterministic(self):
        one, two = self.make(), self.make()
        self.assertEqual(one.generate(one.open_session("ana"), "same question").text, two.generate(two.open_session("ana"), "same question").text)

    def test_it_reports_usage(self):
        a = self.make()
        r = a.generate(a.open_session("ana"), "one two three")
        self.assertEqual((r.input_tokens, r.output_tokens > 0), (3, True))

    def test_streaming_assembles_to_the_whole_answer_in_order(self):
        a = self.make()
        s1, s2 = a.open_session("ana"), a.open_session("ana")
        whole = a.generate(s1, "hello there").text
        self.assertEqual("".join(a.stream(s2, "hello there")).strip(), whole)

    def test_a_cancelled_stream_stops(self):
        a = self.make()
        got = []
        for piece in a.stream(a.open_session("ana"), "a long enough question to stream", request_id="r1"):
            got.append(piece)
            if len(got) == 2:
                a.cancel("r1")
        self.assertEqual(len(got), 2)

    def test_a_closed_session_is_gone(self):
        a = self.make()
        s = a.open_session("ana")
        a.close_session(s)
        with self.assertRaises(Failure) as err:
            a.generate(s, "hello")
        self.assertEqual((err.exception.stage, err.exception.code), ("provider", "unknown_session"))

    def test_health_is_reported(self):
        h = self.make().health()
        self.assertIn("ok", h)
        self.assertIn("detail", h)


class MockAdapterPassesTheContract(ProviderContract, unittest.TestCase):
    def make(self):
        return providers.MockAdapter()

    def test_the_mock_does_not_claim_tool_calling(self):
        c = self.make().capabilities()
        self.assertFalse(c.tool_calling)
        self.assertIn("structured_output", c.emulated)                      # supplied by Echo, not by a runtime


class DeclaredProvidersRefuseHonestly(unittest.TestCase):
    def test_every_declared_kind_claims_nothing_verified_and_refuses_every_call_with_its_stage_and_code(self):
        for kind in policy.PROVIDER_KINDS:
            if kind == "mock":
                continue
            a = providers.get_adapter(kind)
            self.assertEqual(a.capabilities().verified, frozenset(), kind)
            self.assertFalse(a.health()["ok"], kind)
            for call in (lambda: a.open_session("ana"), lambda: a.generate("x", "hi"), lambda: list(a.stream("x", "hi"))):
                with self.assertRaises(Failure) as err:
                    call()
                self.assertEqual((err.exception.stage, err.exception.code, err.exception.status), ("provider", "not_connected", 503), kind)
                self.assertIn(policy.PROVIDER_KINDS[kind], err.exception.detail)

    def test_tool_calling_is_never_assumed_for_local_runtimes(self):
        for kind in ("openai-compatible", "llama.cpp", "ollama", "mobile-bridge"):
            self.assertFalse(providers.get_adapter(kind).capabilities().tool_calling, kind)

    def test_the_description_separates_declared_verified_and_emulated(self):
        by = {p["kind"]: p for p in providers.describe()}
        self.assertTrue(by["mock"]["connected"])
        self.assertEqual([k for k, p in by.items() if p["connected"]], ["mock"])
        self.assertEqual(by["anthropic"]["verified"], [])
        self.assertIn("tool_calling", by["anthropic"]["declared"])


if __name__ == "__main__":
    unittest.main()
