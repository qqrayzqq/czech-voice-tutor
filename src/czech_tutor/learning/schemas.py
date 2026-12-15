from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

Language = Literal["ru", "uk", "en"]
Grade = Literal["again", "hard", "good", "easy"]
Id = Annotated[str, Field(pattern=r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")]
Entry = Annotated[str, Field(pattern=r"^[A-C][12]\.\d{2}\.[1-4wpe]$")]
Revision = Annotated[int, Field(ge=0, le=2**31)]
FolderIds = Annotated[list[Id], Field(max_length=50)]


def plain(value: str) -> str:
    if not value.isprintable():
        raise ValueError("Invalid text")
    return value


Target = Annotated[str, Field(min_length=1, max_length=160), AfterValidator(plain)]
Meaning = Annotated[str, Field(min_length=1, max_length=300), AfterValidator(plain)]
Cue = Annotated[str, Field(max_length=300), AfterValidator(plain)]
Example = Annotated[str, Field(max_length=500), AfterValidator(plain)]
Name = Annotated[str, Field(min_length=1, max_length=60), AfterValidator(plain)]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    request_id: Id


class Change(Command):
    expected_revision: Revision


class Permission(Change):
    granted: bool


class NewFolder(Command):
    name: Name
    parent_id: Id | None = None


class Rename(Change):
    name: Name


class Source(Command):
    reply_id: int = Field(gt=0, le=2**63 - 1)
    source: str = Field(
        default="reply", pattern=r"^(reply|correction\.\d{1,3}\.(?:original|corrected))$"
    )
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class Fields(BaseModel):
    target_cs: Target
    translation: Meaning
    language: Language | None = None
    example_cs: Example = ""
    prompt: Cue = ""
    folder_ids: FolderIds = []


class Manual(Fields, Command):
    origin: Literal["manual"]


class FromReply(Fields, Source):
    origin: Literal["reply"]
    fragment: Target
    edited: bool = False


class FromCatalog(Command):
    origin: Literal["catalog"]
    entry_id: Entry
    folder_ids: FolderIds = []


NewCard = Annotated[Manual | FromReply | FromCatalog, Field(discriminator="origin")]


LocalEntry = Annotated[
    str, Field(pattern=r"^(?:(?:starter|extra|focus)\.\d{1,2}|topic\.[a-z0-9-]{1,48})\.\d{1,2}$")
]


class Import(Command):
    language: Language | None = None
    entry_ids: list[Entry | LocalEntry] = Field(min_length=1, max_length=20)
    folder_ids: FolderIds = []


class Patch(Change):
    target_cs: Target | None = None
    translation: Meaning | None = None
    language: Language | None = None
    example_cs: Example | None = None
    prompt: Cue | None = None
    folder_ids: FolderIds | None = None
    known: bool | None = None
    status: Literal["active", "archived"] | None = None


class Filter(Command):
    folder_id: Id | None = None
    card_id: Id | None = None


class Review(Filter):
    mode: Literal["scheduled", "free"] = "scheduled"


class Rating(Command):
    grade: Grade


class Quiz(Filter):
    errors_only: bool = False
    retry_quiz_id: Id | None = None


class Answer(Command):
    answer: Example


class QuizAnswer(Answer):
    item_id: Id


class Scene(Command):
    card_id: Id


class Audio(Command):
    card_id: Id | None = None
    entry_id: Entry | None = None


class Pronunciation(Command):
    card_id: Id


class TranslateCard(Command):
    language: Language
    direction: Literal["to_cs", "from_cs"]
    text: Meaning


class ExampleRequest(Command):
    target_cs: Target
    translation: Meaning
    language: Language
    variant: int = Field(default=0, ge=0, le=2**31 - 1)
    exclude_example: Example = ""
