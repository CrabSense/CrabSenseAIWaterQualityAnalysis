"""Low-cardinality in-process service metrics. No images, tokens or IDs logged."""
from collections import Counter
from threading import Lock
from time import monotonic

class Metrics:
    def __init__(self):
        self.lock=Lock();self.counts=Counter();self.seconds=Counter()
    def record(self,operation,outcome,elapsed):
        with self.lock:
            self.counts[(operation,outcome)]+=1
            self.seconds[operation]+=elapsed
    def snapshot(self):
        with self.lock:
            return {"requests":[{"operation":k[0],"outcome":k[1],"count":v} for k,v in sorted(self.counts.items())],
                    "duration_seconds_sum":dict(self.seconds),"scope":"process_since_start"}
metrics=Metrics()
