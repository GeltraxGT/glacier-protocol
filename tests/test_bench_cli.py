"""Tests for slice B: SPEC-adjacent benchmark and CLI behaviour.

Core-dependent tests skip cleanly when the Glacier core (slice A) is
absent; in that case the refusal behaviour is tested instead -- the
benchmark and CLI must never fabricate results without the core.
"""

import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BENCH_PATH = REPO_ROOT / "bench" / "benchmark.py"
CLI_PATH = REPO_ROOT / "bin" / "glacier"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    import glacier.core  # noqa: F401
    HAS_CORE = True
except ImportError:
    HAS_CORE = False


def load_benchmark():
    spec = importlib.util.spec_from_file_location("glacier_benchmark",
                                                  BENCH_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cli(*args):
    return subprocess.run(
        [sys.executable, str(CLI_PATH), *args],
        capture_output=True, text=True, timeout=120,
    )


class TestFilesExist(unittest.TestCase):
    def test_slice_b_files_exist(self):
        self.assertTrue((REPO_ROOT / "SPEC.md").is_file())
        self.assertTrue(BENCH_PATH.is_file())
        self.assertTrue(CLI_PATH.is_file())

    def test_spec_is_honest_about_being_a_simulation(self):
        spec = (REPO_ROOT / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("NOT an IETF", spec)
        self.assertIn("illustrative", spec.lower())
        self.assertIn("moraine", spec.lower())


class TestCliUsage(unittest.TestCase):
    """Usage exit codes hold with or without the core."""

    def test_no_args_is_usage_error(self):
        result = run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("usage", result.stderr.lower())

    def test_unknown_command_is_usage_error(self):
        result = run_cli("melt")
        self.assertEqual(result.returncode, 2)

    def test_extra_args_is_usage_error(self):
        result = run_cli("demo", "extra")
        self.assertEqual(result.returncode, 2)

    def test_help_succeeds(self):
        result = run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("usage", result.stdout.lower())


@unittest.skipIf(HAS_CORE, "core present: refusal path not applicable")
class TestRefusalWithoutCore(unittest.TestCase):
    def test_benchmark_refuses_without_core(self):
        benchmark = load_benchmark()
        with self.assertRaises(SystemExit) as ctx:
            benchmark.run_benchmark()
        self.assertIn("core", str(ctx.exception).lower())

    def test_benchmark_main_refuses_without_core(self):
        benchmark = load_benchmark()
        with self.assertRaises(SystemExit):
            benchmark.main()

    def test_cli_demo_refuses_without_core(self):
        result = run_cli("demo")
        self.assertEqual(result.returncode, 1)
        self.assertIn("core", result.stderr.lower())

    def test_cli_bench_refuses_without_core(self):
        result = run_cli("bench")
        self.assertEqual(result.returncode, 1)
        self.assertIn("core", result.stderr.lower())


@unittest.skipUnless(HAS_CORE, "glacier core (slice A) not present yet")
class TestBenchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.benchmark = load_benchmark()
        cls.results = cls.benchmark.run_benchmark(seed=42)

    def test_shape(self):
        results = self.results
        self.assertEqual(results["seed"], 42)
        self.assertEqual(results["months"], 36)
        self.assertEqual(results["objects"], 600)
        self.assertGreater(results["total_gb"], 0)
        self.assertEqual(
            set(results["patterns"]),
            {"never", "cold", "warm", "hot", "disaster"},
        )
        for pattern, policies in results["patterns"].items():
            self.assertEqual(set(policies), {"hot", "tiered", "glacier"},
                             pattern)
            for policy, metrics in policies.items():
                for key in ("total_cost_usd", "mean_latency_hours",
                            "p95_latency_hours", "retrievals"):
                    self.assertIn(key, metrics, f"{pattern}/{policy}")
                self.assertGreater(metrics["total_cost_usd"], 0)
                self.assertIsInstance(metrics["retrievals"], int)
                self.assertGreaterEqual(metrics["retrievals"], 0)
                self.assertGreaterEqual(metrics["mean_latency_hours"], 0)
                self.assertGreaterEqual(metrics["p95_latency_hours"], 0)
                if metrics["retrievals"]:
                    self.assertGreater(metrics["p95_latency_hours"], 0)

    def test_same_workload_replayed_for_every_policy(self):
        # Access events are generated once per pattern, so retrieval
        # counts must match across policies.
        for pattern, policies in self.results["patterns"].items():
            counts = {m["retrievals"] for m in policies.values()}
            self.assertEqual(len(counts), 1, pattern)

    def test_never_pattern_has_no_retrievals(self):
        for policy, metrics in self.results["patterns"]["never"].items():
            self.assertEqual(metrics["retrievals"], 0, policy)
            self.assertEqual(metrics["mean_latency_hours"], 0.0, policy)

    def test_glacier_beats_hot_on_never_cost(self):
        never = self.results["patterns"]["never"]
        self.assertLess(never["glacier"]["total_cost_usd"],
                        never["hot"]["total_cost_usd"])

    def test_glacier_loses_to_hot_on_hot_latency(self):
        hot = self.results["patterns"]["hot"]
        self.assertGreater(hot["glacier"]["mean_latency_hours"],
                           hot["hot"]["mean_latency_hours"])
        self.assertGreater(hot["glacier"]["p95_latency_hours"],
                           hot["hot"]["p95_latency_hours"])

    def test_disaster_spike_is_visible(self):
        patterns = self.results["patterns"]
        disaster = patterns["disaster"]["glacier"]
        # ~80% of 600 objects retrieved in month 30.
        self.assertGreater(disaster["retrievals"], 300)
        self.assertLessEqual(disaster["retrievals"], 600)
        self.assertGreater(disaster["retrievals"],
                           patterns["cold"]["glacier"]["retrievals"])
        # The spike costs real money over never touching the data.
        self.assertGreater(disaster["total_cost_usd"],
                           patterns["never"]["glacier"]["total_cost_usd"])
        self.assertGreater(disaster["mean_latency_hours"], 0)

    def test_deterministic_for_a_seed(self):
        again = self.benchmark.run_benchmark(seed=42)
        self.assertEqual(again, self.results)

    def test_main_writes_results_and_prints_table(self):
        benchmark = load_benchmark()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "results.json"
            benchmark.RESULTS_PATH = target
            out = io.StringIO()
            with redirect_stdout(out):
                exit_code = benchmark.main()
            self.assertEqual(exit_code, 0)
            written = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(set(written["patterns"]),
                             set(self.results["patterns"]))
            table = out.getvalue()
            for word in ("never", "disaster", "glacier", "tiered", "hot"):
                self.assertIn(word, table)


@unittest.skipUnless(HAS_CORE, "glacier core (slice A) not present yet")
class TestCliWithCore(unittest.TestCase):
    def test_demo_walkthrough(self):
        result = run_cli("demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = result.stdout.lower()
        for word in ("deposit", "firn", "ice", "calv", "drill", "moraine"):
            self.assertIn(word, out)

    def test_bench_command(self):
        # Writes bench/results.json in the checkout; integration owns
        # committing it. Here we only assert success and a printed table.
        result = run_cli("bench")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("disaster", result.stdout)
        self.assertIn("glacier", result.stdout)


if __name__ == "__main__":
    unittest.main()
