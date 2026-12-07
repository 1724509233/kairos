"""遥测层：JSONL 记录所有候选时刻 ＋ 反事实代理。"""

from .recorder import JsonlTelemetry
from .counterfactual import counterfactual_proxy