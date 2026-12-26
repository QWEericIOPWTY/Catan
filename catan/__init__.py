"""Pure-Python Catan (Base Game) rules engine, projection, and room manager."""

from .board import Board, Edge, Port, Tile, Vertex, RESOURCES, TERRAINS
from .longest_road import compute_longest_road_length, update_longest_road_holder
from .projection import project_game_state
from .room import Room, RoomError, RoomManager, RoomSeat
from .rules import (
    CatanGame,
    GameConfig,
    GameError,
    Phase,
    DEV_CARD_TYPES,
    BUILD_COSTS,
)

__all__ = [
    "Board",
    "Edge",
    "Port",
    "Tile",
    "Vertex",
    "RESOURCES",
    "TERRAINS",
    "compute_longest_road_length",
    "update_longest_road_holder",
    "project_game_state",
    "Room",
    "RoomError",
    "RoomManager",
    "RoomSeat",
    "CatanGame",
    "GameConfig",
    "GameError",
    "Phase",
    "DEV_CARD_TYPES",
    "BUILD_COSTS",
]
