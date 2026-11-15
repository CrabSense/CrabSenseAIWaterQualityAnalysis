"""Low-cardinality in-process service metrics. No images, tokens or IDs logged."""
from collections import Counter
from threading import Lock
from time import monotonic,process_time
import os

class Metrics:
    def __init__(self):
        self.lock=Lock();self.counts=Counter();self.seconds=Counter()
    def record(self,operation,outcome,elapsed):
        with self.lock:
            self.counts[(operation,outcome)]+=1
            self.seconds[operation]+=elapsed
    def snapshot(self):
        with self.lock:
            try:
                import resource
                peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                # Linux reports KiB; macOS reports bytes.
                import sys
                peak_rss_bytes=int(peak_rss if sys.platform=="darwin" else peak_rss*1024)
            except ImportError:peak_rss_bytes=None
            return {"process_cpu_seconds":process_time(),"peak_rss_bytes":peak_rss_bytes,"pid":os.getpid(),"requests":[{"operation":k[0],"outcome":k[1],"count":v} for k,v in sorted(self.counts.items())],
                    "duration_seconds_sum":dict(self.seconds),"scope":"process_since_start"}
metrics=Metrics()
