"""Hidden Service Miner MVP package."""

def build_artifacts(*args, **kwargs):
    from .pipeline import build_artifacts as _build_artifacts

    return _build_artifacts(*args, **kwargs)


def run_pipeline(*args, **kwargs):
    from .pipeline import run_pipeline as _run_pipeline

    return _run_pipeline(*args, **kwargs)


def run_monitoring_cycle(*args, **kwargs):
    from .monitoring import run_monitoring_cycle as _run_monitoring_cycle

    return _run_monitoring_cycle(*args, **kwargs)


__all__ = ["build_artifacts", "run_pipeline", "run_monitoring_cycle"]
