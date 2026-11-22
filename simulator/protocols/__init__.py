from simulator.protocols.base import BaseRadarProtocol
from simulator.protocols.tcm863_binary import TCM863BinaryProtocol
from simulator.protocols.tcm863_json import TCM863JsonProtocol

def get_protocol(name: str = "tcm863_binary") -> BaseRadarProtocol:
    name_clean = name.lower().strip()
    if name_clean in ("tcm863_binary", "binary", "bin"):
        return TCM863BinaryProtocol()
    elif name_clean in ("tcm863_json", "json"):
        return TCM863JsonProtocol()
    else:
        raise ValueError(f"Unknown protocol: {name}. Supported: 'tcm863_binary', 'tcm863_json'")
