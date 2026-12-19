"""Bounded, single-process rate limits; production needs shared limits."""
from collections import OrderedDict, deque
from threading import Lock
from time import monotonic

class RateLimiter:
    def __init__(self, capacity=5000):
        self.entries=OrderedDict()
        self.capacity=capacity
        self.lock=Lock()

    def allow(self,key,maximum,window):
        now=monotonic()
        with self.lock:
            if key not in self.entries and len(self.entries)>=self.capacity:
                self.entries.popitem(last=False)
            events=self.entries.setdefault(key,deque())
            self.entries.move_to_end(key)
            while events and events[0]<=now-window: events.popleft()
            if len(events)>=maximum: return False
            events.append(now)
            return True

limiter=RateLimiter()
