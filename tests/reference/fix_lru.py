import time
from collections import OrderedDict
class TTLCache:
    def __init__(self, capacity, ttl, clock=time.monotonic):
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self.data = OrderedDict()
    def _purge(self):
        now = self.clock()
        for k in [k for k, (_, e) in self.data.items() if now >= e]: del self.data[k]
    def get(self, key, default=None):
        self._purge()
        if key not in self.data: return default
        self.data.move_to_end(key); return self.data[key][0]
    def put(self, key, value):
        self._purge()
        self.data[key] = (value, self.clock() + self.ttl); self.data.move_to_end(key)
        while len(self.data) > self.capacity: self.data.popitem(last=False)
    def __len__(self):
        self._purge(); return len(self.data)
