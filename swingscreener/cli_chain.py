from .data import Chain, YahooProvider, AngelOneProvider, UpstoxProvider, resolve_provider_names

PROV = {"yahoo": YahooProvider, "angelone": AngelOneProvider, "upstox": UpstoxProvider}


def build_chain(cfg, synthetic: bool = False):
    """Build real-only provider chain. Synthetic data is strictly forbidden."""
    if synthetic:
        raise ValueError("Synthetic data is strictly forbidden in AlphaPulse Quant v6.0. Use real Broker API or Yahoo Finance API.")
    names = resolve_provider_names(cfg)
    ps = [PROV[p](cfg) for p in names]
    return Chain(ps, cfg.max_stale_days)
