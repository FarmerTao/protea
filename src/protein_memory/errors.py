"""Domain errors preserved across the local RPC boundary."""


class StaleObservations(ValueError):
    code = "STALE_OBSERVATIONS"
