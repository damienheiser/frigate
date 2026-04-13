"""Camera discovery and configuration tools for Frigate.

Submodules are imported lazily to avoid pulling in the full frigate.config
package (and its transitive ffmpeg/version dependencies) just to access
the network scanner in isolation (e.g. for unit tests).
"""

__all__ = [
    "BrandDetector",
    "DiscoveredCameraCandidate",
    "DiscoveryConfig",
    "EnhancedOnvifProbe",
    "NetworkCameraScanner",
    "StreamTester",
]


def __getattr__(name):
    if name == "NetworkCameraScanner":
        from .network_scanner import NetworkCameraScanner

        return NetworkCameraScanner
    if name == "EnhancedOnvifProbe":
        from .onvif_probe import EnhancedOnvifProbe

        return EnhancedOnvifProbe
    if name == "StreamTester":
        from .stream_tester import StreamTester

        return StreamTester
    if name == "BrandDetector":
        from .brand_detector import BrandDetector

        return BrandDetector
    if name in ("DiscoveryConfig", "DiscoveredCameraCandidate"):
        from .config import DiscoveredCameraCandidate, DiscoveryConfig

        return {
            "DiscoveryConfig": DiscoveryConfig,
            "DiscoveredCameraCandidate": DiscoveredCameraCandidate,
        }[name]
    raise AttributeError(f"module 'frigate.discovery' has no attribute {name!r}")
