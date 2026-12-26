"""Unit tests for Catan hex board topology and fair map generation."""

import random
import unittest

from catan.board import Board, RESOURCES, STANDARD_TERRAIN_COUNTS, STANDARD_NUMBER_TOKENS


class TestBoardTopology(unittest.TestCase):
    def test_exact_graph_counts(self):
        board = Board.generate_beginner()
        self.assertEqual(len(board.tiles), 19)
        self.assertEqual(len(board.vertices), 54)
        self.assertEqual(len(board.edges), 72)
        self.assertEqual(len(board.ports), 9)

        coastal_edges = [e for e in board.edges if e.is_coastal]
        self.assertEqual(len(coastal_edges), 30)

        # Every tile has 6 vertices and 6 edges
        for tile in board.tiles:
            self.assertEqual(len(tile.vertex_ids), 6)
            self.assertEqual(len(tile.edge_ids), 6)

        # Every port binds 2 distinct coastal vertices and no two ports share a vertex
        port_vertices = []
        for port in board.ports:
            self.assertEqual(len(port.vertex_ids), 2)
            self.assertTrue(board.edges[port.edge_id].is_coastal)
            port_vertices.extend(port.vertex_ids)
        self.assertEqual(len(port_vertices), 18)
        self.assertEqual(len(set(port_vertices)), 18)

        # Port type counts: 4 generic 3:1 + 5 specific 2:1
        port_types = [p.port_type for p in board.ports]
        self.assertEqual(port_types.count("3:1"), 4)
        for res in RESOURCES:
            self.assertEqual(port_types.count(res), 1)

    def test_beginner_board_fairness(self):
        board = Board.generate_beginner()
        self.assertFalse(board.has_adjacent_red_numbers())
        self.assertEqual(board.tiles[board.desert_tile_id].number, None)

    def test_random_boards_never_have_adjacent_red_numbers(self):
        for seed in range(100):
            board = Board.generate_random(random.Random(seed))
            self.assertEqual(len(board.tiles), 19)
            self.assertEqual(len(board.vertices), 54)
            self.assertEqual(len(board.edges), 72)
            self.assertFalse(board.has_adjacent_red_numbers(), f"Failed on seed {seed}")

            # Verify terrain and number distributions match official counts
            terrain_counts = {}
            numbers = []
            for t in board.tiles:
                terrain_counts[t.terrain] = terrain_counts.get(t.terrain, 0) + 1
                if t.terrain == "desert":
                    self.assertIsNone(t.number)
                else:
                    self.assertIsNotNone(t.number)
                    numbers.append(t.number)
            self.assertEqual(terrain_counts, STANDARD_TERRAIN_COUNTS)
            self.assertEqual(sorted(numbers), sorted(STANDARD_NUMBER_TOKENS))

    def test_adjacency_symmetry(self):
        board = Board.generate_beginner()
        for v in board.vertices:
            for nv in v.neighbor_vertex_ids:
                self.assertIn(v.id, board.vertices[nv].neighbor_vertex_ids)
                self.assertIsNotNone(board.get_edge_between(v.id, nv))
        for t in board.tiles:
            for nt in t.neighbor_tile_ids:
                self.assertIn(t.id, board.tiles[nt].neighbor_tile_ids)


if __name__ == "__main__":
    unittest.main()
