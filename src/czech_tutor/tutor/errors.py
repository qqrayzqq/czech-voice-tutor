class LLMError(RuntimeError):
    """A tutor reply could not be generated or validated."""


class TTSError(RuntimeError):
    """Speech is unavailable; the saved text may still be delivered."""


class ASRError(RuntimeError):
    """Voice transcription could not be completed."""


class ActiveVoiceJobError(RuntimeError):
    """Learner already has an active voice message awaiting processing or confirmation."""


class StorageError(RuntimeError):
    """Conversation data could not be stored."""


class MiniAppAuthError(ValueError):
    """Mini App identity, access or authentication time is invalid."""


class InputTooLongError(RuntimeError):
    """Learner input exceeds the character limit before any paid processing."""

    def __init__(self, max_chars: int) -> None:
        self.max_chars = max_chars
        super().__init__(f"Input text exceeds the limit of {max_chars} characters.")


class StalePracticeError(RuntimeError):
    """The prepared practice belongs to a conversation that was reset."""
