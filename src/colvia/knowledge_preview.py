"""Short-lived local preview capabilities. Callers synchronize access."""
from secrets import token_urlsafe

from .codec import require


class PreviewTickets:
    """Store independent, one-use previews within a listener's memory budget."""
    def __init__(self, budget):
        self.budget = budget
        self.used = 0
        self.entries = {}

    @staticmethod
    def valid(ticket):
        return isinstance(ticket,str) and len(ticket)==32 and ticket.isascii()

    def get(self, ticket):
        entry = self.entries.get(ticket) if self.valid(ticket) else None
        return entry[0] if entry is not None else None

    def take(self, ticket):
        entry = self.entries.pop(ticket,None) if self.valid(ticket) else None
        if entry is not None:
            value,size = entry
            self.used -= size
            return value
        return None

    def put(self, value, size, *, replaces=None):
        previous = self.entries.get(replaces) if self.valid(replaces) else None
        size += 256  # Include the receipt and container bookkeeping.
        reused = previous[1] if previous is not None else 0
        require(self.used-reused+size <= self.budget,"knowledge-preview-capacity")
        self.take(replaces)
        ticket = token_urlsafe(24)
        self.entries[ticket] = value,size
        self.used += size
        return ticket
