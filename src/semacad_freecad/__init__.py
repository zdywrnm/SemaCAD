"""FreeCAD 1.1.3 integration modules for semaCAD.

Native adapter modules import FreeCAD only when explicitly requested. Keeping
the package initializer side-effect free lets packaging and worker supervision
code run under ordinary CPython without loading the CAD runtime.
"""
