class PortionStream:
    """Receives text in numbered portions with content verification.

    P03.3: Verify the number and content of the portion before reading.
    Wait for the missing portion, skip the matching one.
    A change to the accepted text requires a new revision.
    """

    def __init__(self, driver, turn):
        self.driver, self.turn = driver, turn
        self.pending = {}  # ordinal -> content (received but not yet in order)
        self.received = {}  # ordinal -> content (all received, in order)
        self.expected = 0  # next expected ordinal
        self.revision = 1  # current revision
        self.accepted_text = None  # accepted text (for revision check)

    def feed(self, ordinal, content, revision=None):
        # Verify the revision.
        if revision is not None and revision != self.revision:
            raise ValueError("Revision mismatch")
        # Verify the ordinal and content.
        if ordinal in self.received:
            # Matching portion - skip.
            if self.received[ordinal] != content:
                raise ValueError("Portion content mismatch")
            return
        # Store the portion.
        self.received[ordinal] = content
        self.pending[ordinal] = content
        # Process consecutive portions.
        while self.expected in self.pending:
            del self.pending[self.expected]
            self.expected += 1

    def finish(self):
        # Check for missing portions.
        if self.pending:
            raise ValueError("Missing portions")
        # Build the text.
        text = "".join(self.received[i] for i in range(self.expected))
        # Check revision.
        if self.accepted_text is not None and self.accepted_text != text:
            raise ValueError("Revision required")
        self.accepted_text = text
        return self.driver.process(text, self.turn)