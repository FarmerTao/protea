"""Reuse the frozen schemas/catalog and the H16 feedback controller."""
from benchmarks.positive_combo.core import *
from benchmarks.multimodal_replay.dream import FeedbackScreenController

class Controller(FeedbackScreenController):
    def __init__(self, seed, context_key='PDL1:H4-fixed-query-v1'):
        super().__init__(seed, context_key)
