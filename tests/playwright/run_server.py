import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import main
import uvicorn


def fixed_route_estimate(*_coordinates: float) -> tuple[float, float]:
    return 2.0, 10.0


main.route_estimate = fixed_route_estimate

uvicorn.run(main.app, host="127.0.0.1", port=8765, log_level="warning")
