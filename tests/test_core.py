"""Tests for the Glacier Protocol core simulation (slice A).

Stdlib unittest only.  Every expected number below is derived by hand from
the contract constants, not copied from the implementation's output.
"""

import unittest

from glacier import Chunk, Glacier, MoraineEntry, checksum_for
from glacier.core import MAX_DEPTH_M


class TestDepositValidation(unittest.TestCase):
    def test_deposit_returns_firn_chunk_at_surface(self):
        glacier = Glacier()
        chunk = glacier.deposit("alpha", 10.0, tick=0)
        self.assertIsInstance(chunk, Chunk)
        self.assertEqual(chunk.chunk_id, "alpha")
        self.assertEqual(chunk.size_gb, 10.0)
        self.assertEqual(chunk.deposited_tick, 0)
        self.assertEqual(chunk.state, "firn")
        self.assertEqual(chunk.depth_m, 0.0)
        self.assertEqual(chunk.position_m, 0.0)
        self.assertEqual(chunk.access_count, 0)
        self.assertIsNone(chunk.last_access_tick)

    def test_duplicate_id_rejected(self):
        glacier = Glacier()
        glacier.deposit("alpha", 10.0, tick=0)
        with self.assertRaises(ValueError):
            glacier.deposit("alpha", 5.0, tick=1)

    def test_duplicate_id_rejected_even_after_calving(self):
        # The moraine remembers calved chunks; their ids stay taken.
        glacier = Glacier(firn_ticks=1, front_m=40.0, flow_m_per_tick=40.0)
        glacier.deposit("alpha", 10.0, tick=0)
        glacier.advance(1)
        self.assertEqual(glacier.stats()["calved"], 1)
        with self.assertRaises(ValueError):
            glacier.deposit("alpha", 5.0, tick=2)

    def test_non_positive_size_rejected(self):
        glacier = Glacier()
        for bad_size in (0, 0.0, -1.0):
            with self.assertRaises(ValueError):
                glacier.deposit(f"chunk-{bad_size}", bad_size, tick=0)

    def test_non_finite_size_rejected(self):
        glacier = Glacier()
        for bad_size in (float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                glacier.deposit("alpha", bad_size, tick=0)

    def test_empty_id_rejected(self):
        glacier = Glacier()
        with self.assertRaises(ValueError):
            glacier.deposit("", 10.0, tick=0)


class TestCompaction(unittest.TestCase):
    def test_firn_becomes_ice_after_firn_ticks(self):
        glacier = Glacier(firn_ticks=3)
        chunk = glacier.deposit("alpha", 10.0, tick=0)
        glacier.advance(2)
        self.assertEqual(chunk.state, "firn")
        glacier.advance(1)
        self.assertEqual(chunk.state, "ice")

    def test_ageing_counts_from_each_deposit(self):
        glacier = Glacier(firn_ticks=2)
        early = glacier.deposit("early", 10.0, tick=0)
        glacier.advance(2)
        late = glacier.deposit("late", 10.0, tick=2)
        glacier.advance(1)
        self.assertEqual(early.state, "ice")
        self.assertEqual(late.state, "firn")
        glacier.advance(1)
        self.assertEqual(late.state, "ice")

    def test_depth_grows_by_compaction_rate(self):
        glacier = Glacier(compaction_m_per_tick=8.0)
        chunk = glacier.deposit("alpha", 10.0, tick=0)
        glacier.advance(5)
        self.assertEqual(chunk.depth_m, 40.0)

    def test_depth_capped_at_max(self):
        glacier = Glacier(front_m=1_000_000.0, compaction_m_per_tick=8.0)
        chunk = glacier.deposit("alpha", 10.0, tick=0)
        glacier.advance(100)  # 100 * 8m would be 800m uncapped
        self.assertEqual(chunk.depth_m, MAX_DEPTH_M)
        self.assertEqual(chunk.depth_m, 400.0)

    def test_advance_zero_is_noop_and_negative_rejected(self):
        glacier = Glacier()
        chunk = glacier.deposit("alpha", 10.0, tick=0)
        glacier.advance(0)
        self.assertEqual(chunk.depth_m, 0.0)
        self.assertEqual(chunk.position_m, 0.0)
        with self.assertRaises(ValueError):
            glacier.advance(-1)


class TestFlowAndCalving(unittest.TestCase):
    def test_ice_flows_faster_than_firn(self):
        glacier = Glacier(firn_ticks=3, flow_m_per_tick=40.0)
        chunk = glacier.deposit("alpha", 10.0, tick=0)
        glacier.advance(1)  # still firn: creeps at a quarter rate
        firn_step = chunk.position_m
        self.assertEqual(firn_step, 10.0)
        glacier.advance(2)  # third tick compacts to ice, then flows at 40
        self.assertEqual(chunk.state, "ice")
        before = chunk.position_m
        glacier.advance(1)
        ice_step = chunk.position_m - before
        self.assertEqual(ice_step, 40.0)
        self.assertGreater(ice_step, firn_step)

    def test_chunk_calves_at_front(self):
        glacier = Glacier(firn_ticks=1, front_m=100.0, flow_m_per_tick=40.0)
        chunk = glacier.deposit("alpha", 10.0, tick=0)
        glacier.advance(2)  # ice from tick 1: 40 + 40 = 80m, not yet calved
        self.assertEqual(chunk.state, "ice")
        self.assertEqual(chunk.position_m, 80.0)
        glacier.advance(1)  # 120m would overshoot; calves pinned at front
        self.assertEqual(chunk.state, "calved")
        self.assertEqual(chunk.position_m, 100.0)

    def test_calved_chunk_stops_moving_and_deepening(self):
        glacier = Glacier(firn_ticks=1, front_m=40.0, flow_m_per_tick=40.0)
        chunk = glacier.deposit("alpha", 10.0, tick=0)
        glacier.advance(1)
        self.assertEqual(chunk.state, "calved")
        depth_at_calving = chunk.depth_m
        glacier.advance(10)
        self.assertEqual(chunk.state, "calved")
        self.assertEqual(chunk.position_m, 40.0)
        self.assertEqual(chunk.depth_m, depth_at_calving)


class TestMoraine(unittest.TestCase):
    def test_entry_created_on_deposit(self):
        glacier = Glacier()
        glacier.deposit("alpha", 10.0, tick=7)
        entry = glacier.moraine()["alpha"]
        self.assertIsInstance(entry, MoraineEntry)
        self.assertEqual(entry.chunk_id, "alpha")
        self.assertEqual(entry.size_gb, 10.0)
        self.assertEqual(entry.deposited_tick, 7)
        self.assertEqual(entry.state, "firn")
        self.assertEqual(entry.position_m, 0.0)
        self.assertEqual(entry.depth_m, 0.0)
        self.assertEqual(entry.checksum, checksum_for("alpha", 10.0))

    def test_entry_updated_every_tick(self):
        glacier = Glacier(firn_ticks=1, flow_m_per_tick=40.0)
        glacier.deposit("alpha", 10.0, tick=0)
        glacier.advance(1)
        entry = glacier.moraine()["alpha"]
        self.assertEqual(entry.state, "ice")
        self.assertEqual(entry.position_m, 40.0)
        self.assertEqual(entry.depth_m, 8.0)

    def test_entry_persists_after_calving(self):
        glacier = Glacier(firn_ticks=1, front_m=40.0, flow_m_per_tick=40.0)
        glacier.deposit("alpha", 10.0, tick=0)
        glacier.advance(5)
        moraine = glacier.moraine()
        self.assertIn("alpha", moraine)
        self.assertEqual(moraine["alpha"].state, "calved")
        self.assertEqual(moraine["alpha"].position_m, 40.0)
        self.assertEqual(moraine["alpha"].checksum, checksum_for("alpha", 10.0))
        self.assertEqual(glacier.stats()["moraine_entries"], 1)

    def test_moraine_is_a_copy(self):
        glacier = Glacier()
        glacier.deposit("alpha", 10.0, tick=0)
        snapshot = glacier.moraine()
        snapshot["alpha"].state = "tampered"
        snapshot["ghost"] = snapshot["alpha"]
        fresh = glacier.moraine()
        self.assertEqual(fresh["alpha"].state, "firn")
        self.assertNotIn("ghost", fresh)


class TestDrillCore(unittest.TestCase):
    def test_firn_drill_is_fast_and_cheap(self):
        glacier = Glacier()
        glacier.deposit("alpha", 10.0, tick=0)
        result = glacier.drill_core("alpha", tick=0)
        self.assertTrue(result["found"])
        self.assertEqual(result["chunk_id"], "alpha")
        self.assertEqual(result["state"], "firn")
        self.assertEqual(result["latency_hours"], 0.25)  # 0.25 + 0/100
        self.assertAlmostEqual(result["retrieval_cost_usd"], 0.02 + 10 * 0.01)
        self.assertEqual(result["depth_m"], 0.0)
        self.assertEqual(result["position_m"], 0.0)

    def test_latency_ordering_firn_calved_deep_ice(self):
        # Shallow firn.
        firn_glacier = Glacier()
        firn_glacier.deposit("alpha", 10.0, tick=0)
        firn_latency = firn_glacier.drill_core("alpha", tick=0)["latency_hours"]

        # Calved into the iceberg pool.
        calved_glacier = Glacier(
            firn_ticks=1, front_m=40.0, flow_m_per_tick=40.0
        )
        calved_glacier.deposit("alpha", 10.0, tick=0)
        calved_glacier.advance(1)
        calved_result = calved_glacier.drill_core("alpha", tick=1)
        self.assertEqual(calved_result["state"], "calved")
        self.assertEqual(calved_result["latency_hours"], 3.0)
        self.assertAlmostEqual(
            calved_result["retrieval_cost_usd"], 0.05 + 10 * 0.02
        )

        # Deep ice: 50 ticks * 8m = 400m (the cap), front far away.
        ice_glacier = Glacier(front_m=1_000_000.0)
        ice_glacier.deposit("alpha", 10.0, tick=0)
        ice_glacier.advance(50)
        ice_result = ice_glacier.drill_core("alpha", tick=50)
        self.assertEqual(ice_result["state"], "ice")
        self.assertEqual(ice_result["depth_m"], 400.0)
        self.assertEqual(ice_result["latency_hours"], 6.0 + 400.0 / 20.0)
        self.assertAlmostEqual(
            ice_result["retrieval_cost_usd"], 0.10 + 10 * 0.05
        )

        self.assertLess(firn_latency, calved_result["latency_hours"])
        self.assertLess(
            calved_result["latency_hours"], ice_result["latency_hours"]
        )

    def test_unknown_id(self):
        glacier = Glacier()
        glacier.deposit("alpha", 10.0, tick=0)
        result = glacier.drill_core("nope", tick=3)
        self.assertFalse(result["found"])
        self.assertEqual(result["chunk_id"], "nope")
        self.assertIsNone(result["state"])
        self.assertEqual(result["latency_hours"], 0.0)
        self.assertEqual(result["retrieval_cost_usd"], 0.0)
        self.assertEqual(result["depth_m"], 0.0)
        self.assertEqual(result["position_m"], 0.0)

    def test_drill_records_access(self):
        glacier = Glacier()
        chunk = glacier.deposit("alpha", 10.0, tick=0)
        glacier.drill_core("alpha", tick=4)
        glacier.drill_core("alpha", tick=9)
        glacier.drill_core("unknown", tick=10)  # records nothing
        self.assertEqual(chunk.access_count, 2)
        self.assertEqual(chunk.last_access_tick, 9)


class TestCostAccounting(unittest.TestCase):
    def test_storage_cost_by_state(self):
        glacier = Glacier(firn_ticks=1, front_m=40.0, flow_m_per_tick=40.0)
        glacier.deposit("alpha", 100.0, tick=0)
        # Firn: 100 GB * 0.010 USD/GB-month.
        self.assertAlmostEqual(glacier.storage_cost_usd(), 1.0)
        glacier.advance(1)  # calves at the 40m front in one ice tick
        self.assertEqual(glacier.stats()["calved"], 1)
        # Calved: 100 GB * 0.0020 USD/GB-month.
        self.assertAlmostEqual(glacier.storage_cost_usd(), 0.20)

    def test_ice_is_cheapest_to_store(self):
        glacier = Glacier(firn_ticks=1, front_m=1_000_000.0)
        glacier.deposit("alpha", 100.0, tick=0)
        glacier.advance(1)
        self.assertEqual(glacier.stats()["ice"], 1)
        # Ice: 100 GB * 0.0012 USD/GB-month.
        self.assertAlmostEqual(glacier.storage_cost_usd(), 0.12)

    def test_storage_cost_scales_with_months_and_chunks(self):
        glacier = Glacier()
        glacier.deposit("alpha", 100.0, tick=0)
        glacier.deposit("beta", 50.0, tick=0)
        # Both firn: (100 + 50) * 0.010 per month, 12 months.
        self.assertAlmostEqual(glacier.storage_cost_usd(months=12), 18.0)
        self.assertAlmostEqual(glacier.storage_cost_usd(months=0), 0.0)
        with self.assertRaises(ValueError):
            glacier.storage_cost_usd(months=-1)

    def test_empty_glacier_costs_nothing(self):
        self.assertEqual(Glacier().storage_cost_usd(), 0.0)


class TestStats(unittest.TestCase):
    def test_stats_counts_total_and_moraine(self):
        glacier = Glacier(firn_ticks=1, front_m=80.0, flow_m_per_tick=40.0)
        glacier.deposit("old", 10.0, tick=0)
        glacier.advance(2)  # old: ice, 80m -> calved
        glacier.deposit("new", 5.0, tick=2)
        stats = glacier.stats()
        self.assertEqual(stats["counts"], {"firn": 1, "ice": 0, "calved": 1})
        self.assertEqual(stats["firn"], 1)
        self.assertEqual(stats["ice"], 0)
        self.assertEqual(stats["calved"], 1)
        self.assertEqual(stats["total_gb"], 15.0)
        self.assertEqual(stats["moraine_entries"], 2)


class TestChecksumAndDeterminism(unittest.TestCase):
    def test_checksum_is_16_hex_chars_and_stable(self):
        checksum = checksum_for("alpha", 10.0)
        self.assertEqual(len(checksum), 16)
        int(checksum, 16)  # raises unless hex
        self.assertEqual(checksum, checksum_for("alpha", 10.0))
        self.assertEqual(checksum, checksum_for("alpha", 10))  # int == float
        self.assertNotEqual(checksum, checksum_for("beta", 10.0))
        self.assertNotEqual(checksum, checksum_for("alpha", 11.0))

    def test_same_operations_same_outcome(self):
        def run():
            glacier = Glacier()
            glacier.deposit("alpha", 10.0, tick=0)
            glacier.deposit("beta", 25.5, tick=0)
            glacier.advance(7)
            glacier.deposit("gamma", 3.0, tick=7)
            glacier.advance(20)
            drill = glacier.drill_core("alpha", tick=27)
            return glacier.stats(), glacier.moraine(), drill

        stats_a, moraine_a, drill_a = run()
        stats_b, moraine_b, drill_b = run()
        self.assertEqual(stats_a, stats_b)
        self.assertEqual(moraine_a, moraine_b)
        self.assertEqual(drill_a, drill_b)


if __name__ == "__main__":
    unittest.main()
