import json
from typing import Any, Dict, Optional, Tuple 
import numpy as np
import pandas as pd
from datetime import datetime
from enum import Enum


def safe_json_dumps(data: Any, **kwargs) -> str:
    """Safe JSON serialization with numpy/pandas support"""
    def _default(o):
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return float(o)
        if isinstance(o, (np.bool_,)):
            return bool(o)
        if isinstance(o, (np.ndarray,)):
            return o.tolist()
        if isinstance(o, (pd.Timestamp, datetime, np.datetime64)):
            try:
                return o.isoformat()
            except Exception:
                return str(o)
        if isinstance(o, Enum):
            return o.value
        return str(o)
    
    return json.dumps(data, default=_default, **kwargs)

def validate_json_string(json_str: str) -> Tuple[bool, Optional[Dict], str]:
    """Validate and parse JSON string"""
    try:
        data = json.loads(json_str)
        return True, data, "Valid JSON"
    except json.JSONDecodeError as e:
        return False, None, f"JSON parsing error: {str(e)}"
