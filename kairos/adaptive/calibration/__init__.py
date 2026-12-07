"""校准环：Calibrator（有界在线更新）＋ FeedbackSignal（可插拔接缝）。"""

from .core import Calibrator
from .feedback import FeedbackSignal, SyntheticFeedbackSource