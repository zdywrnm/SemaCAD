import sys

sys.dont_write_bytecode = True

import FreeCAD as App

document = App.newDocument("SemaProbe")
for name in (
    "saveCopy",
    "restore",
    "clearDocument",
    "openTransaction",
    "abortTransaction",
    "commitTransaction",
    "isModified",
    "setModified",
    "recompute",
):
    print(f"{name}={hasattr(document, name)}")
