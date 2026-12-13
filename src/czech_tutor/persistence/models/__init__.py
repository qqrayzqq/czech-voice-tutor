"""Import all models here so Alembic can discover the complete schema."""

from czech_tutor.persistence.models.access import (
    AccessMutex,
    AccessRequest,
    DeleteConfirmation,
    DeletedInput,
)
from czech_tutor.persistence.models.base import Base
from czech_tutor.persistence.models.beta import (
    BetaAdminAction,
    BetaIncident,
    BetaParticipantNote,
    BetaReportReview,
    BetaTrackingState,
)
from czech_tutor.persistence.models.compaction_job import CompactionJob
from czech_tutor.persistence.models.conversation import Conversation
from czech_tutor.persistence.models.correction import MessageCorrection
from czech_tutor.persistence.models.engagement import LearnerReport, ProductEvent
from czech_tutor.persistence.models.general_feedback import GeneralFeedback, GeneralFeedbackPrompt
from czech_tutor.persistence.models.message import Message
from czech_tutor.persistence.models.permission import PermissionEvent, PermissionState
from czech_tutor.persistence.models.practice import (
    PracticeFinishRequest,
    PracticePreference,
    PracticeSession,
)
from czech_tutor.persistence.models.practice_recap import PracticeRecap
from czech_tutor.persistence.models.reminder import ReminderDelivery, ReminderPreference
from czech_tutor.persistence.models.reply_audio import ReplyAudio
from czech_tutor.persistence.models.translation import (
    FeedbackTranslation,
    ReplyTranslation,
    TranslationBudget,
)
from czech_tutor.persistence.models.usage import (
    UsageAccount,
    UsageMutex,
    UsageOperation,
    UsageSlot,
    UsageWarning,
)
from czech_tutor.persistence.models.user import User
from czech_tutor.persistence.models.voice_job import VoiceEditInput, VoiceJob

__all__ = [
    "PermissionEvent",
    "PermissionState",
    "BetaAdminAction",
    "BetaIncident",
    "BetaParticipantNote",
    "BetaReportReview",
    "BetaTrackingState",
    "GeneralFeedback",
    "GeneralFeedbackPrompt",
    "LearnerReport",
    "ProductEvent",
    "PracticeFinishRequest",
    "PracticePreference",
    "PracticeSession",
    "PracticeRecap",
    "ReminderDelivery",
    "ReminderPreference",
    "AccessMutex",
    "AccessRequest",
    "DeleteConfirmation",
    "DeletedInput",
    "UsageAccount",
    "UsageMutex",
    "UsageOperation",
    "UsageSlot",
    "UsageWarning",
    "ReplyAudio",
    "ReplyTranslation",
    "FeedbackTranslation",
    "TranslationBudget",
    "Base",
    "Conversation",
    "CompactionJob",
    "Message",
    "MessageCorrection",
    "User",
    "VoiceJob",
    "VoiceEditInput",
]
