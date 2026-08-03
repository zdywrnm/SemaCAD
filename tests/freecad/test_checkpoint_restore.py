from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import tempfile
import traceback
from pathlib import Path

import FreeCAD as App
import Part


def main() -> None:
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        original_path = root / "user-model.FCStd"
        checkpoint_path = root / "checkpoint.FCStd"

        doc = App.newDocument("CheckpointRestore")
        doc.Label = "User document"
        body = doc.addObject("PartDesign::Body", "Body")
        feature = body.newObject("PartDesign::Feature", "Feature")
        feature.Label = "Original feature"
        feature.Shape = Part.makeBox(10, 20, 30)
        body.Tip = feature
        doc.recompute()
        doc.saveAs(str(original_path))
        doc.saveCopy(str(checkpoint_path))
        assert doc.FileName == str(original_path)

        feature.Shape = Part.makeBox(1, 2, 3)
        extra = body.newObject("PartDesign::Feature", "Extra")
        extra.Shape = Part.makeBox(2, 2, 2)
        body.Tip = extra
        doc.recompute()
        assert abs(feature.Shape.Volume - 6.0) < 1e-9

        name_before = doc.Name
        label_before = doc.Label
        filename_before = doc.FileName
        doc.clearDocument()
        doc.mergeProject(str(checkpoint_path))
        doc.recompute()

        restored_body = doc.getObject("Body")
        restored_feature = doc.getObject("Feature")
        assert doc.Name == name_before
        assert doc.Label == label_before
        assert doc.FileName == filename_before
        assert restored_body is not None
        assert restored_feature is not None
        assert restored_body.Tip == restored_feature
        assert abs(restored_feature.Shape.Volume - 6000.0) < 1e-6
        assert doc.getObject("Extra") is None
        print("SEMACAD_CHECKPOINT_RESTORE_OK")


try:
    main()
except Exception:
    traceback.print_exc()
    print("SEMACAD_CHECKPOINT_RESTORE_FAILED")
