import logging
import threading

log = logging.getLogger("sentiview")


class UsageTracker:
    """Collects input/output token counts for one analysis run."""

    def __init__(self):
        self._lock = threading.Lock()
        self.stages = {}   # stage -> {"calls", "input", "output"}

    def record(self, stage, usage, n_comments):
        if usage is None:
            return
        i, o = usage.prompt_tokens, usage.completion_tokens
        details = getattr(usage, "prompt_tokens_details", None)
        c = getattr(details, "cached_tokens", 0) or 0   # served from Azure prompt cache
        with self._lock:
            s = self.stages.setdefault(stage, {"calls": 0, "input": 0, "output": 0, "cached": 0})
            s["calls"] += 1
            s["input"] += i
            s["output"] += o
            s["cached"] += c
        log.info("[tokens] %-11s %2d comments | input=%-5d (cached=%-4d) output=%-5d total=%d",
                 stage, n_comments, i, c, o, i + o)

    def summary(self):
        total_in = sum(s["input"] for s in self.stages.values())
        total_out = sum(s["output"] for s in self.stages.values())
        return {
            "input_tokens": total_in,
            "output_tokens": total_out,
            "cached_input_tokens": sum(s["cached"] for s in self.stages.values()),
            "total_tokens": total_in + total_out,
            "api_calls": sum(s["calls"] for s in self.stages.values()),
            "by_stage": self.stages,
        }

    def log_summary(self, label=""):
        sm = self.summary()
        for name, s in self.stages.items():
            log.info("[tokens]   %-11s %3d calls | input=%d (cached=%d) output=%d",
                     name, s["calls"], s["input"], s["cached"], s["output"])
        log.info("[tokens] TOTAL%s | %d API calls | input=%d (cached=%d) output=%d total=%d",
                 f" ({label})" if label else "", sm["api_calls"],
                 sm["input_tokens"], sm["cached_input_tokens"],
                 sm["output_tokens"], sm["total_tokens"])
        return sm
