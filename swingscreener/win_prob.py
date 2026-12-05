"""Compatibility fields for win probability and Kelly sizing.

The scanner has no independently validated, out-of-sample probability model.
"""
MODEL_NAME = "UNAVAILABLE_NOT_OOS_CALIBRATED"


def compute_calibrated_win_probability(row_or_dict):
    """Return the unavailable probability, allocation and model status."""
    return None, None, MODEL_NAME


def calibrate_dataframe(df):
    """Preserve the scanner schema with missing probability and allocation."""
    if df.empty:
        return df
    return df.assign(est_win_prob=float("nan"), kelly_half_pct=float("nan"), win_prob_model=MODEL_NAME)
