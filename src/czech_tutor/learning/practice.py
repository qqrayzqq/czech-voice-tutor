"""One durable attempt per question. Content changes invalidate pending answers."""

import json
from datetime import timedelta
from uuid import uuid4

from czech_tutor.learning import schemas as s
from czech_tutor.learning.content import (
    ENTRIES,
    check_word,
    quiz_prompt,
    require,
    scene_result,
    schedule,
)
from czech_tutor.learning.library import Library


class Practice(Library):
    def create(self, cmd: s.NewCard):
        card = super().create(cmd)
        if card.get("duplicate"):
            # A single explicit re-add shows this term. Bulk imports do not
            # establish which of the existing cards the learner actually saw.
            self.mark_exposure(card)
        return card

    def edit(self, cmd, id):
        result = super().edit(cmd, id)
        # Editing the text or explicitly returning a learned word happens
        # on a card showing the answer. A folder-only change need not do so.
        if isinstance(cmd, s.Patch) and (
            cmd.known is False
            or any(value is not None for value in (cmd.target_cs, cmd.translation, cmd.example_cs))
        ):
            self.mark_exposure(result)
        return result

    def mark_exposure(self, card):
        # The review face already shows Czech. Keep one ungraded exposure per
        # card, even when a pending review or a hint is abandoned. It never
        # increments reviews, advances the schedule or occupies an open slot.
        self.execute(
            "INSERT INTO attempt(user_id,id,card_id,revision,kind,language,started,"
            "revealed,finished,result) VALUES(?,?,?,?,'free',?,?,1,?,'exposure') "
            "ON CONFLICT(user_id,id) DO UPDATE SET revision=excluded.revision,"
            "language=excluded.language,started=excluded.started,finished=excluded.finished",
            "shown:" + card["id"],
            card["id"],
            card["revision"],
            self.lang,
            self.at,
            self.at,
        )

    def recent_exposures(self):
        cutoff = (self.now - timedelta(hours=24)).isoformat()
        return {
            row[0]
            for row in self.execute(
                "SELECT id FROM card WHERE user_id=? AND introduced>? "
                "UNION SELECT card_id FROM attempt WHERE user_id=? "
                "AND (revealed<>0 OR (kind IN ('quiz','scene') AND finished IS NOT NULL)) "
                "AND coalesce(finished,started)>? "
                "UNION SELECT card_id FROM recall WHERE user_id=? AND at>?",
                cutoff,
                self.uid,
                cutoff,
                self.uid,
                cutoff,
            )
        }

    def eligible(self, cmd):
        folders = None
        if cmd.folder_id:
            self.owned("folder", cmd.folder_id)
            folders = {cmd.folder_id} | {
                f["id"] for f in self.folders() if f["parent_id"] == cmd.folder_id
            }
        if cmd.card_id:
            self.owned("card", cmd.card_id)
        return [
            c
            for c in self.cards(cmd.card_id)
            if c["status"] == "active"
            and (folders is None or folders.intersection(c["folder_ids"]))
        ]

    def start(self, card, kind, session=None, position=1):
        id = str(uuid4())
        self.execute(
            "INSERT INTO attempt(user_id,id,card_id,revision,kind,session_id,position,"
            "language,started,before_due) VALUES(?,?,?,?,?,?,?,?,?,?)",
            id,
            card["id"],
            card["revision"],
            kind,
            session,
            position,
            self.lang,
            self.at,
            card["due_at"],
        )
        return self.owned("attempt", id)

    def pending(self, id, kinds):
        row = self.owned("attempt", id)
        require(row["kind"] in kinds, 404, "not_found")
        require(not row["finished"], 409, "already_graded")
        require(row["started"] > self.cutoff and row["language"] == self.lang, 409, "stale")
        card = self.owned("card", row["card_id"], row["revision"])
        require(card["status"] == "active", 409, "stale")
        return row, card

    @property
    def cutoff(self):
        return (self.now - timedelta(minutes=30)).isoformat()

    def review(self, cmd: s.Review):
        self.execute(
            "DELETE FROM attempt WHERE user_id=? AND finished IS NULL "
            "AND (started<=? OR language<>? OR NOT EXISTS (SELECT 1 FROM card "
            "WHERE card.user_id=attempt.user_id AND card.id=attempt.card_id "
            "AND card.revision=attempt.revision))",
            self.cutoff,
            self.lang,
        )
        cards = self.eligible(cmd)
        if cmd.mode == "scheduled":
            upcoming = [c["due_at"] for c in cards if not c["known"] and not c["due"]]
            cards = [c for c in cards if c["due"]]
            if not cards:
                return dict(attempt_id=None, next_due_at=min(upcoming, default=None))
            cards.sort(key=lambda c: (c["phase"] == "new", c["due_at"], c["id"]))
        elif not cards:
            return dict(attempt_id=None, next_due_at=None)
        else:
            cards.sort(key=lambda c: (c["reviews"], c["due_at"], c["id"]))
        card = cards[0]
        attempt = self.execute(
            "SELECT * FROM attempt WHERE user_id=? AND card_id=? "
            "AND finished IS NULL AND kind=?",
            card["id"],
            cmd.mode,
        ).fetchone()
        if not attempt:
            attempt = self.start(card, cmd.mode)
        self.mark_exposure(card)
        result = dict(
            attempt_id=attempt["id"],
            card_id=card["id"],
            language=card["language"],
            prompt=card["prompt"] or card["translation"],
            revealed=bool(attempt["revealed"]),
        )
        if attempt["revealed"]:
            result.update(self.reveal(None, attempt["id"]))
        return result

    def reveal(self, cmd, id):
        row, card = self.pending(id, ("scheduled", "free"))
        self.update("attempt", id, revealed=1)
        self.mark_exposure(card)
        intervals = {
            grade: schedule(card, grade, self.now)["due_at"]
            if row["kind"] == "scheduled"
            else card["due_at"]
            for grade in ("again", "hard", "good", "easy")
        }
        return dict(card=self.card(card["id"]), revealed=True, intervals=intervals)

    def skip(self, cmd, id):
        self.pending(id, ("scheduled", "free"))
        self.execute("DELETE FROM attempt WHERE user_id=? AND id=?", id)
        return {"ok": True}

    def grade(self, cmd: s.Rating, id):
        row, card = self.pending(id, ("scheduled", "free"))
        require(row["revealed"], 409, "conflict")
        changes = {}
        if row["kind"] == "scheduled":
            changes = schedule(card, cmd.grade, self.now)
            if cmd.grade == "again":
                changes["review_error"] = self.today
            elif card["review_error"] and card["review_error"] < self.today:
                changes["review_error"] = None
        self.update(
            "attempt",
            id,
            finished=self.at,
            result=cmd.grade,
            after_due=changes.get("due_at", card["due_at"]),
        )
        if changes:
            self.update("card", card["id"], **changes)
            # Keep the effective displayed example when advancing revision 1:
            # persist its existing legacy substitution, without marking it custom.
            self._advance_cards("id=?", card["id"])
            self.execute(
                "UPDATE attempt SET revision=revision+1 WHERE user_id=? AND card_id=? "
                "AND finished IS NULL AND revision=?",
                card["id"],
                card["revision"],
            )
            conversation = self.execute(
                "SELECT payload FROM conversation WHERE user_id=?"
            ).fetchone()
            if conversation:
                data = json.loads(conversation["payload"])
                if data.get("id") == card["id"] and data.get("card_revision") == card["revision"]:
                    data["card_revision"] += 1
                    # Preserve its public revision, expiry and any pending reply.
                    self.db.execute("UPDATE conversation SET payload=? WHERE user_id=?",
                                    (json.dumps(data, ensure_ascii=False), self.uid))
        return dict(card=self.card(card["id"]), grade=cmd.grade)

    def question(self, row, total):
        card = self.card(row["card_id"])
        return dict(
            id=row["session_id"],
            item_id=row["id"],
            prompt=quiz_prompt(card),
            language=card["language"],
            kind="write",
            index=row["position"],
            total=total,
        )

    def quiz(self, cmd: s.Quiz):
        cards = self.eligible(cmd)
        if cmd.retry_quiz_id:
            previous = list(
                self.execute(
                    "SELECT card_id,result,finished FROM attempt WHERE user_id=? "
                    "AND kind='quiz' AND session_id=?",
                    cmd.retry_quiz_id,
                )
            )
            require(previous, 404, "not_found")
            require(all(row["finished"] for row in previous), 409, "conflict")
            failed = {row["card_id"] for row in previous if row["result"] != "correct"}
            cards = [c for c in cards if c["id"] in failed]
        elif cmd.errors_only:
            cards = [c for c in cards if c["error"]]
        require(cards, 404, "no_cards")
        last_asked = dict(
            self.execute(
                "SELECT card_id,max(started) FROM attempt WHERE user_id=? "
                "AND kind='quiz' GROUP BY card_id"
            )
        )
        # Rotate within each priority, so unseen personal words and older attempts get a turn.
        cards.sort(
            key=lambda c: (
                not c["error"],
                last_asked.get(c["id"], ""),
                c["origin"] == "catalog",
                not c["due"],
                c["due_at"],
                c["id"],
            )
        )
        if not cmd.errors_only and not cmd.retry_quiz_id:
            # Leave room for other words even after an entirely missed quiz.
            mistakes = [c for c in cards if c["error"]]
            others = [c for c in cards if not c["error"]]
            cards = mistakes[:3] + others[:2] + mistakes[3:] + others[2:]
        session = str(uuid4())
        items = [self.start(c, "quiz", session, i) for i, c in enumerate(cards[:5], 1)]
        return self.question(items[0], len(items))

    def answer(self, cmd: s.QuizAnswer, id):
        row, card = self.pending(cmd.item_id, ("quiz",))
        require(row["session_id"] == id, 404, "not_found")
        items = list(
            self.execute(
                "SELECT * FROM attempt WHERE user_id=? AND session_id=? ORDER BY position", id
            )
        )
        pending = [v for v in items if not v["finished"]]
        require(pending and pending[0]["id"] == cmd.item_id, 409, "conflict")
        outcome = check_word(cmd.answer, card["target_cs"])
        correct = outcome == "correct"
        self.update("attempt", cmd.item_id, finished=self.at, result=outcome)
        self.update("card", card["id"], quiz_error=None if correct else self.today)
        score = sum(q["result"] == "correct" for q in items) + int(correct)
        return dict(
            correct=correct,
            item=dict(
                card_id=card["id"],
                prompt=quiz_prompt(card),
                answer=cmd.answer,
                expected=card["target_cs"],
                outcome=outcome,
            ),
            expected=card["target_cs"],
            outcome=outcome,
            score=score,
            next=self.question(pending[1], len(items)) if len(pending) > 1 else None,
            total=len(items),
        )

    def scene(self, cmd: s.Scene):
        card = self.card(cmd.card_id)
        require(card["status"] == "active", 409, "stale")
        attempt = self.start(card, "scene")
        scene = ENTRIES.get(card["entry_id"], {}).get("scene")
        if not scene and card["target_cs"] == "objednat se":
            scene = "Dobrý den, tady zubní ordinace. Jak vám můžu pomoct?"
        if not scene:
            prefix = {
                "ru": "Скажите это по-чешски в новой ситуации",
                "uk": "Скажіть це чеською в новій ситуації",
                "en": "Say this in Czech in a new situation",
            }[card["language"]]
            scene = f"{prefix} — {card['prompt'] or card['translation']}"
            return dict(id=attempt["id"], prompt=scene, language=card["language"])
        return dict(id=attempt["id"], prompt=scene, language="cs")

    def apply_scene(self, cmd: s.Answer, id):
        _, card = self.pending(id, ("scene",))
        outcome = scene_result(cmd.answer, card)
        if outcome == "target_unassisted" and card["id"] in self.recent_exposures():
            outcome = "assisted"
        self.update("attempt", id, finished=self.at, result=outcome)
        return dict(outcome=outcome, target_cs=card["target_cs"], example_cs=card["example_cs"])
