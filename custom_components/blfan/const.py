"""BLfanHA constants."""

DOMAIN = "blfan"
PROFILES = ["firmware", "schedule", "day", "night"]


def pwm_to_percent(value: int) -> float:
    """Present raw 8-bit PWM in percent without losing the raw step."""
    return round(value * 100 / 255, 1)


def percent_to_pwm(value: float) -> int:
    """Convert the displayed starting PWM back to the controller's scale."""
    return round(value * 255 / 100)
