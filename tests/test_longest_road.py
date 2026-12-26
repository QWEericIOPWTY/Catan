"""Unit tests for Longest Road (Longest Trail) and tie-retention ownership rules."""

import unittest

from catan.board import Board
from catan.longest_road import compute_longest_road_length, update_longest_road_holder


class TestLongestRoad(unittest.TestCase):
    def setUp(self):
        self.board = Board.generate_beginner()

    def test_hex_loop_plus_tail_equals_seven(self):
        """A 6-edge hex loop plus 1 tail edge must score 7 (Longest Trail, not Simple Path=6)."""
        center_tile = self.board.tiles[self.board.desert_tile_id]
        loop_edges = list(center_tile.edge_ids)
        self.assertEqual(len(loop_edges), 6)

        # Find an external edge attached to one of the loop vertices
        tail_edge = None
        for vid in center_tile.vertex_ids:
            for eid in self.board.vertices[vid].edge_ids:
                if eid not in loop_edges:
                    tail_edge = eid
                    break
            if tail_edge is not None:
                break
        self.assertIsNotNone(tail_edge)

        roads = {eid: "p1" for eid in loop_edges}
        roads[tail_edge] = "p1"

        length = compute_longest_road_length(self.board, roads, {}, "p1")
        self.assertEqual(length, 7)

    def test_enemy_settlement_splits_road_but_own_does_not(self):
        """Opponent settlement blocks passing through; own settlement does not."""
        center_tile = self.board.tiles[self.board.desert_tile_id]
        # Take 6 consecutive vertices around the center hex -> 6 edges in a ring
        vids = center_tile.vertex_ids
        # Build a 5-edge open chain: v0-v1-v2-v3-v4-v5
        chain_edges = [self.board.get_edge_between(vids[i], vids[i + 1]) for i in range(5)]
        roads = {eid: "p1" for eid in chain_edges}

        # Own settlement at v2 does not split
        own_buildings = {vids[2]: ("p1", "settlement")}
        self.assertEqual(compute_longest_road_length(self.board, roads, own_buildings, "p1"), 5)

        # Enemy settlement at v2 splits chain into (v0-v1-v2) len 2 and (v2-v3-v4-v5) len 3
        enemy_buildings = {vids[2]: ("p2", "settlement")}
        self.assertEqual(compute_longest_road_length(self.board, roads, enemy_buildings, "p1"), 3)

    def test_tie_retention_and_return_to_supply_after_split(self):
        """Verify official tie-retention rule when holder's road is split."""
        # Construct 3 disjoint chains for p1, p2, p3 using edges from distinct tiles
        t0 = self.board.tiles[0]   # top-left
        t9 = self.board.tiles[9]   # center
        t18 = self.board.tiles[18] # bottom-right

        # p1 gets a 6-edge loop on center tile + 1 tail = 7
        p1_vids = t9.vertex_ids
        p1_edges = list(t9.edge_ids)
        p1_tail = next(
            eid for eid in self.board.vertices[p1_vids[0]].edge_ids if eid not in p1_edges
        )
        # p2 gets a 5-edge chain on t0 (avoiding p1 edges)
        p2_edges = [eid for eid in t0.edge_ids if eid not in p1_edges and eid != p1_tail][:5]
        # p3 gets a 5-edge chain on t18 (avoiding p1 edges)
        p3_edges = [eid for eid in t18.edge_ids if eid not in p1_edges and eid != p1_tail][:5]

        roads = {}
        for eid in p1_edges + [p1_tail]:
            roads[eid] = "p1"
        for eid in p2_edges:
            roads[eid] = "p2"
        for eid in p3_edges:
            roads[eid] = "p3"

        # Initially p1 has 7, p2 has 5, p3 has 5 -> p1 holds Longest Road
        holder, length, lengths = update_longest_road_holder(
            self.board, roads, {}, ["p1", "p2", "p3"], None
        )
        self.assertEqual(holder, "p1")
        self.assertEqual(length, 7)
        self.assertEqual(lengths["p2"], 5)
        self.assertEqual(lengths["p3"], 5)

        # Case A: Enemy builds on p1_vids[0] (the junction between tail and loop)
        # Loop without passing through p1_vids[0] has length 6 -> p1 still leads (6 > 5)
        # Now enemy ALSO builds on p1_vids[1] -> p1's remaining path from v1..v5..v0 has length 5!
        # p1 is now tied at 5 with p2 and p3 -> official rule: original holder p1 RETAINS!
        buildings_tie = {
            p1_vids[0]: ("p2", "settlement"),
            p1_vids[1]: ("p3", "settlement"),
        }
        holder, length, lengths = update_longest_road_holder(
            self.board, roads, buildings_tie, ["p1", "p2", "p3"], "p1"
        )
        self.assertEqual(lengths["p1"], 5)
        self.assertEqual(holder, "p1")
        self.assertEqual(length, 5)

        # Case B: Enemy splits p1 down to 4 (vids[0] and vids[2]) while p2=5 and p3=5 tie
        # Original holder p1 is no longer tied for longest -> card returns to public supply (None)!
        buildings_drop = {
            p1_vids[0]: ("p2", "settlement"),
            p1_vids[2]: ("p3", "settlement"),
        }
        holder, length, lengths = update_longest_road_holder(
            self.board, roads, buildings_drop, ["p1", "p2", "p3"], "p1"
        )
        self.assertEqual(lengths["p1"], 4)
        self.assertIsNone(holder)
        self.assertEqual(length, 0)

        # Case C: If only p2 had 5 (remove 1 edge from p3 so p3=4), p2 cleanly takes the card
        del roads[p3_edges[-1]]
        holder, length, lengths = update_longest_road_holder(
            self.board, roads, buildings_drop, ["p1", "p2", "p3"], "p1"
        )
        self.assertEqual(holder, "p2")
        self.assertEqual(length, 5)


if __name__ == "__main__":
    unittest.main()
