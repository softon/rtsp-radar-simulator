from simulator.protocols.base import BaseRadarProtocol
from simulator.protocols.tcm863_binary import TCM863BinaryProtocol
from simulator.protocols.tcm863_json import TCM863JsonProtocol
from simulator.protocols.tcm873 import TCM873Protocol


def get_protocol(name: str = "tcm873", **kwargs) -> BaseRadarProtocol:
    name_clean = name.lower().strip()
    if name_clean in ("tcm873", "tcm873_tcp", "tcm873_binary"):
        return TCM873Protocol(**kwargs)
    elif name_clean in ("tcm863_binary", "binary", "bin"):
        return TCM863BinaryProtocol()
    elif name_clean in ("tcm863_json", "json"):
        return TCM863JsonProtocol()
    else:
        raise ValueError(
            f"Unknown protocol: {name}. Supported: 'tcm873', 'tcm863_binary', 'tcm863_json'"
        )
