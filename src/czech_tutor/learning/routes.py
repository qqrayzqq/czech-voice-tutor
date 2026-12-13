"""Learning endpoints. The offline pilot uses the existing signed identity dependency."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from starlette.concurrency import run_in_threadpool

from czech_tutor.api.dependencies import get_current_user_id
from czech_tutor.learning import schemas as s
from czech_tutor.learning.content import catalog, entry, require
from czech_tutor.learning.practice import Practice
from czech_tutor.learning.production import prepare, sync_profile
from czech_tutor.learning.reservations import example_blocked_until
from czech_tutor.learning.storage import transaction

router = APIRouter(prefix="/api/learning")
Owner = Annotated[int, Depends(get_current_user_id)]


async def learning_owner(request: Request, uid: Owner):
    if getattr(request.app.state, "learning_store", None) is not None:
        await prepare(request, uid)
    return uid


class Endpoint:
    def __init__(
        self,
        request: Request,
        owner: Annotated[int, Depends(learning_owner)],
        lang: s.Language | None = None,
    ):
        self.app = getattr(request.state, "learning", request.app.state)
        self.hosted = self.app is not request.app.state
        self.uid = owner
        self.feedback = getattr(request.state, "owned_feedback", None)
        self.lang = lang
        self.path = f"{request.method} {request.url.path}"

    async def arun(self, *args, **kwargs):
        return await run_in_threadpool(self.run, *args, **kwargs)

    def run(self, fn, cmd=None, *params, control=False, remember=True):
        with transaction(self.app.database, write=cmd is not None) as db:
            if self.hosted:
                sync_profile(db, self.uid, self.app.enforced)
            profile = db.execute("SELECT * FROM profile WHERE user_id=?", (self.uid,)).fetchone()
            require(profile, 403, "forbidden")
            now = datetime.now(UTC)
            service = Practice(db, self.uid, self.lang or profile["language"], now, self.app.audio)
            service.owned_feedback = self.feedback
            if not control:
                for purpose in ("text_practice", "vocabulary_practice"):
                    permission = service.permission(purpose)
                    require(
                        permission
                        and permission["granted"]
                        and permission["version"] == self.app.notice_version,
                        403,
                        "privacy_permission_required",
                    )
            if cmd is None:
                return fn(service, *params)
            if not remember:
                return fn(service, cmd, *params)
            digest = hashlib.sha256(
                json.dumps([self.path, service.lang, cmd.model_dump()], sort_keys=True).encode()
            ).hexdigest()
            previous = service.execute(
                "SELECT * FROM receipt WHERE user_id=? AND request_id=?", cmd.request_id
            ).fetchone()
            cutoff = (now - timedelta(hours=24)).isoformat()
            if previous:
                require(previous["digest"] == digest, 409, "conflict")
                require(previous["response"] and previous["at"] >= cutoff, 409, "stale")
                return json.loads(previous["response"])
            service.execute(
                "UPDATE receipt SET response=NULL WHERE user_id=? "
                "AND at<? AND response IS NOT NULL",
                cutoff,
            )
            service.execute(
                "DELETE FROM attempt WHERE user_id=? AND finished IS NULL AND started<=?",
                service.cutoff,
            )
            recent = service.execute(
                "SELECT count(*) FROM receipt WHERE user_id=? AND at>? "
                "AND digest NOT LIKE 'reuse:%' AND digest NOT LIKE 'translate:%' "
                "AND digest NOT LIKE 'speech:%' AND digest NOT LIKE 'example:%'",
                (now - timedelta(minutes=1)).isoformat(),
            ).fetchone()[0]
            require(control or recent < 120, 429, "limit")
            result = fn(service, cmd, *params)
            service.execute(
                "INSERT INTO receipt VALUES(?,?,?,?,?)",
                cmd.request_id,
                digest,
                json.dumps(result, ensure_ascii=False),
                service.at,
            )
            return result


Api = Annotated[Endpoint, Depends()]


@router.get("/state")
def state(api: Api):
    return {
        **api.run(
            lambda lib: lib.state() | {"example_blocked_until": example_blocked_until(lib)},
            control=True,
        ),
        "local": not api.hosted,
        "card_examples": api.app.card_tools.examples is not None,
        "card_speech": api.app.card_tools.speech_enabled,
        "card_translation": api.app.card_tools.translation_enabled,
    }


@router.post("/permission")
def permission(cmd: s.Permission, api: Api):
    def change(service, cmd):
        require(
            not cmd.granted or service.permission("text_practice")["granted"],
            403,
            "privacy_permission_required",
        )
        return service.change_permission(
            "vocabulary_practice", cmd.expected_revision, "grant" if cmd.granted else "withdraw"
        )

    result = api.run(change, cmd, control=True)
    if not cmd.granted:
        api.app.card_tools.discard(api.uid)
    return result


@router.get("/catalog")
def topics(api: Api):
    return api.run(lambda lib: catalog(lib.lang, lib.audio))


@router.post("/drafts/resolve")
async def resolve(cmd: s.Source, api: Api):
    draft = await api.arun(Practice.resolve, cmd, remember=False)
    translate = getattr(api.app.card_tools, "selected_translation", None)
    if translate and not draft["translation"] and len(draft["target_cs"]) <= 160:
        return await translate(api, cmd, draft)
    return draft


@router.post("/folders")
def folder(cmd: s.NewFolder, api: Api):
    return api.run(Practice.folder, cmd)


@router.patch("/folders/{id}")
def rename(id: s.Id, cmd: s.Rename, api: Api):
    return api.run(Practice.folder, cmd, id)


@router.delete("/folders/{id}")
def delete_folder(id: s.Id, cmd: s.Change, api: Api):
    return api.run(Practice.folder, cmd, id, control=True)


@router.get("/cards/{id}")
def card(id: s.Id, api: Api):
    return api.run(Practice.card, None, id)


@router.post("/cards")
def add(cmd: s.NewCard, api: Api):
    return api.run(Practice.create, cmd)


@router.post("/imports")
def bulk(cmd: s.Import, api: Api):
    return api.run(Practice.bulk, cmd)


@router.patch("/cards/{id}")
def edit(id: s.Id, cmd: s.Patch, api: Api):
    return api.run(Practice.edit, cmd, id)


@router.delete("/cards/{id}")
def delete_card(id: s.Id, cmd: s.Change, api: Api):
    result = api.run(Practice.edit, cmd, id, control=True)
    api.app.card_tools.discard(api.uid, id)
    return result


@router.post("/reviews/next")
def next_card(cmd: s.Review, api: Api):
    return api.run(Practice.review, cmd)


@router.post("/reviews/{id}/reveal")
def reveal(id: s.Id, cmd: s.Command, api: Api):
    return api.run(Practice.reveal, cmd, id)


@router.post("/reviews/{id}/grade")
def grade(id: s.Id, cmd: s.Rating, api: Api):
    return api.run(Practice.grade, cmd, id)


@router.post("/reviews/{id}/skip")
def skip(id: s.Id, cmd: s.Command, api: Api):
    return api.run(Practice.skip, cmd, id)


@router.post("/quizzes")
def quiz(cmd: s.Quiz, api: Api):
    return api.run(Practice.quiz, cmd)


@router.post("/quizzes/{id}/answers")
def answer(id: s.Id, cmd: s.QuizAnswer, api: Api):
    return api.run(Practice.answer, cmd, id)


@router.post("/scenes")
def scene(cmd: s.Scene, api: Api):
    return api.run(Practice.scene, cmd)


@router.post("/scenes/{id}/attempts")
def apply_scene(id: s.Id, cmd: s.Answer, api: Api):
    return api.run(Practice.apply_scene, cmd, id)


@router.post("/audio")
def audio(cmd: s.Audio, api: Api):
    def lookup(service, cmd):
        require(bool(cmd.card_id) != bool(cmd.entry_id))
        item = (
            service.card(cmd.card_id)
            if cmd.card_id
            else entry(cmd.entry_id, service.lang, service.audio)
        )
        require(item["audio_available"], 503, "audio_unavailable")
        return Response(api.app.audio[item["target_cs"]], media_type="audio/wav")

    return api.run(lookup, cmd, remember=False)


@router.post("/pronunciation")
async def pronunciation(cmd: s.Pronunciation, api: Api):
    data = await api.app.card_tools.lookup(api, cmd, audio=True)
    return Response(data, media_type="audio/mpeg")


@router.post("/translate")
async def translate_card(cmd: s.TranslateCard, api: Api):
    require(cmd.direction == "to_cs" or len(cmd.text) <= 160)
    require(any(c.isalpha() for c in cmd.text))
    return {"translation": await api.app.card_tools.lookup(api, cmd)}


@router.post("/examples")
async def generate_example(cmd: s.ExampleRequest, api: Api):
    value = await api.app.card_tools.example(api, cmd)
    return {"example_cs": value, "example_blocked_until": await api.arun(example_blocked_until)}
