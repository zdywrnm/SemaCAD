from __future__ import annotations

import unittest

from semacad_freecad.snapshot import _diagnostic_states, _shape_summary


class _Box:
    def __init__(self, x: float, y: float, z: float) -> None:
        self.XLength = x
        self.YLength = y
        self.ZLength = z


class _Shape:
    def __init__(self) -> None:
        self.BoundBox = _Box(86.591376023, 86.591376023, 10.0)
        self.Area = 6_000.0
        self.Volume = 46_000.0
        self.Edges = tuple(range(12))
        self.Faces = tuple(range(8))
        self.Solids = (object(),)
        self.optimal_calls: list[bool] = []

    def isNull(self) -> bool:
        return False

    def isValid(self) -> bool:
        return True

    def optimalBoundingBox(self, use_triangulation: bool):
        self.optimal_calls.append(use_triangulation)
        return _Box(80.0, 80.0000002, 10.0)


class _Object:
    TypeId = "PartDesign::Fillet"

    def __init__(self) -> None:
        self.Shape = _Shape()


class SnapshotShapeSummaryTests(unittest.TestCase):
    def test_uses_exact_bounding_box_instead_of_cached_display_box(self) -> None:
        obj = _Object()

        summary = _shape_summary(obj)

        self.assertIsNotNone(summary)
        assert summary is not None
        self.assertEqual(summary["bbox"]["xLength"]["siValue"], "0.08")
        self.assertEqual(summary["bbox"]["yLength"]["siValue"], "0.0800000002")
        self.assertEqual(obj.Shape.optimal_calls, [False])

    def test_gui_expansion_state_is_not_a_model_diagnostic(self) -> None:
        class StatefulObject:
            State = ("Up-to-date", "Expanded", "Invalid")

        self.assertEqual(_diagnostic_states(StatefulObject()), ("Invalid",))


if __name__ == "__main__":
    unittest.main()
