import os
from typing import Any, Optional

import streamlit.components.v1 as components

_FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "frontend")

# A tiny, static custom component (no build step).
_component = components.declare_component("dnd_bridge", path=_FRONTEND_DIR)


def dnd_bridge(*, key: str = "dnd_bridge") -> Optional[dict[str, Any]]:
    """
    Bridge for drag & drop events:
    - Frontend attaches listeners to the parent Streamlit DOM.
    - On drop it sends a JSON payload via Streamlit's component protocol.
    """
    # Keep it layout-neutral (it's a hidden bridge, not a visible widget).
    return _component(key=key, default=None, height=0)
