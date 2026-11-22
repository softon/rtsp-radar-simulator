from abc import ABC, abstractmethod
from typing import Dict, Any, List
from simulator.models import RadarFrame, RadarTarget

class BaseRadarProtocol(ABC):
    """Abstract base class for Radar packet encoders/decoders."""

    @abstractmethod
    def encode(self, frame: RadarFrame) -> bytes:
        """Serializes a RadarFrame into byte payload ready for UDP/TCP transmission."""
        pass

    @abstractmethod
    def decode(self, payload: bytes) -> Dict[str, Any]:
        """Parses raw received byte payload back into structured python dictionary."""
        pass
