"""Initialize native solver libraries before optional dataframe backends.

On macOS, PyArrow24 and OR-Tools9.15 export matching Abseil symbol names
with incompatible synchronization implementations. Loading Arrow first can
bind OR-Tools waits to Arrow and deadlock its thread pool. Load the solver
extension before pandas (which imports Arrow); do not change dependencies.
"""
import sys

if sys.platform == 'darwin':
    try:
        from ortools.sat.python import cp_model_helper as _solver_native
    except ImportError:
        # OR-Tools remains optional, as in solvers.base.HAS_ORTOOLS.
        pass
