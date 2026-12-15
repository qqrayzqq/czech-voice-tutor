"""Owned content. Each instance lives inside a single database transaction."""

import json
import sqlite3
from datetime import datetime
from uuid import uuid4

from czech_tutor.learning import schemas as s
from czech_tutor.learning.content import (
    ALIASES,
    ENTRIES,
    LANGS,
    PRAGUE,
    Problem,
    draft,
    entry,
    key,
    normalized,
    require,
)
from czech_tutor.learning.supplementary import LEGACY_TRANSLATIONS, vocabulary
from czech_tutor.tutor.feedback_service import translation_texts
from czech_tutor.tutor.schemas import ReplyFeedback
from czech_tutor.tutor.translation import TranslationSelection, resolve_selection

# Earlier .w and .p cards inherited the example of their topic's .e card.
# Recognize only the exact old default on untouched cards, never a learner edit.
LEGACY_EXAMPLES = {
    key_id: ENTRIES[key_id[:-1] + "e"]["example_cs"]
    for key_id, item in ENTRIES.items()
    if key_id.endswith((".w", ".p"))
    and key_id not in ALIASES
    and key_id[:-1] + "e" in ENTRIES
    and item["example_cs"] != ENTRIES[key_id[:-1] + "e"]["example_cs"]
}
LEGACY_EXAMPLES["B2.01.4"] = "Rozumím tomu správně, že se ptáte na přílohu?"


def sense(target, translation):
    return json.dumps([key(target), normalized(translation)], ensure_ascii=False)


def meanings(entry_id, fallback):
    if not entry_id:
        return {fallback}
    canonical = ALIASES.get(entry_id, entry_id)
    ids = [canonical] + [k for k, v in ALIASES.items() if v == canonical]
    return {
        sense(ENTRIES[i]["target_cs"], text)
        for i in ids
        for text in ENTRIES[i]["translation"].values()
    } | {fallback}


class Library:
    owned_feedback: ReplyFeedback | None = None

    def __init__(
        self,
        db: sqlite3.Connection,
        owner: int,
        language: str,
        now: datetime,
        audio: dict[str, bytes],
    ):
        self.db = db
        self.uid = owner
        self.lang = language
        self.now = now
        self.at = now.isoformat()
        self.today = str(now.astimezone(PRAGUE).date())
        self.audio = audio

    def execute(self, sql, *params):
        return self.db.execute(sql, (self.uid, *params))

    def owned(self, table, id, revision=None):
        row = self.execute(f"SELECT * FROM {table} WHERE user_id=? AND id=?", id).fetchone()
        require(row, 404, "not_found")
        require(revision is None or row["revision"] == revision, 409, "stale")
        return row

    def update(self, table, id, **changes):
        assignments = ", ".join(f"{field}=?" for field in changes)
        self.db.execute(
            f"UPDATE {table} SET {assignments} WHERE user_id=? AND id=?",
            (*changes.values(), self.uid, id),
        )

    def feedback(self, id):
        if self.owned_feedback is not None:
            require(self.owned_feedback.reply_id == id, 404, "not_found")
            return self.owned_feedback.model_copy(update={"interface_language": self.lang})
        row = self.owned("reply", id)
        return ReplyFeedback.model_validate_json(row["payload"]).model_copy(
            update={"interface_language": self.lang}
        )

    def resolve(self, cmd: s.Source):
        selection = TranslationSelection(start=cmd.start, end=cmd.end, source=cmd.source)
        return draft(self.feedback(cmd.reply_id), selection, self.lang, self.audio)

    def source_context(self, cmd: s.Source) -> str:
        text = translation_texts(self.feedback(cmd.reply_id))[cmd.source]
        selection = TranslationSelection(start=cmd.start, end=cmd.end, source=cmd.source)
        return resolve_selection(text, selection)[2] or text

    def permission(self, purpose):
        return self.execute(
            "SELECT * FROM permission WHERE user_id=? AND purpose=?", purpose
        ).fetchone()

    def change_permission(self, purpose, revision, action):
        row = self.permission(purpose)
        require(revision == row["revision"], 409, "stale")
        granted = action == "grant"
        self.execute(
            "INSERT INTO permission_log(user_id,purpose,revision,action,version) VALUES(?,?,?,?,?)",
            purpose,
            revision + 1,
            action,
            row["version"],
        )
        self.db.execute(
            "UPDATE permission SET granted=?,revision=revision+1 WHERE user_id=? AND purpose=?",
            (granted, self.uid, purpose),
        )
        if not granted and purpose != "voice_processing":
            self.execute("DELETE FROM personal_audio WHERE user_id=?")
            self.execute("DELETE FROM attempt WHERE user_id=? AND finished IS NULL")
            self.invalidate_receipts()
            self.clear_dialogue()
        return dict(permission=granted, permission_revision=revision + 1)

    def clear_dialogue(self):
        # Keep the revision monotonic even across revocation or a deleted card.
        self.execute("UPDATE conversation SET payload='{}', revision=revision+1 WHERE user_id=?")

    def invalidate_receipts(self):
        # Keep replay protection but discard snapshots of removed/changed content.
        self.execute("UPDATE receipt SET response=NULL WHERE user_id=? AND response IS NOT NULL")

    def folders(self):
        return [
            dict(row)
            for row in self.execute(
                "SELECT id,name,parent_id,revision FROM folder WHERE user_id=? ORDER BY rowid"
            )
        ]

    def folder(self, cmd, id=None):
        if id:
            self.owned("folder", id, cmd.expected_revision)
        if type(cmd) is s.Change:
            self._advance_cards(
                "id IN ("
                "SELECT card_id FROM membership WHERE user_id=? AND folder_id IN ("
                "SELECT id FROM folder WHERE user_id=? AND (id=? OR parent_id=?)))",
                self.uid,
                self.uid,
                id,
                id,
            )
            self.execute("DELETE FROM folder WHERE user_id=? AND id=?", id)
            self.invalidate_receipts()
            return {"ok": True}
        try:
            if id:
                self.update(
                    "folder",
                    id,
                    name=cmd.name,
                    name_key=normalized(cmd.name),
                    revision=cmd.expected_revision + 1,
                )
                self.invalidate_receipts()
            else:
                if cmd.parent_id:
                    require(self.owned("folder", cmd.parent_id)["parent_id"] is None)
                require(len(self.folders()) < 200, 429, "limit")
                id = str(uuid4())
                self.execute(
                    "INSERT INTO folder(user_id,id,parent_id,name,name_key) VALUES(?,?,?,?,?)",
                    id,
                    cmd.parent_id,
                    cmd.name,
                    normalized(cmd.name),
                )
        except sqlite3.IntegrityError:
            raise Problem(409, "duplicate_folder") from None
        return next(f for f in self.folders() if f["id"] == id)

    def membership(self, id, folders, replace=False):
        before = {
            r[0]
            for r in self.execute(
                "SELECT folder_id FROM membership WHERE user_id=? AND card_id=?", id
            )
        }
        after = set(folders) if replace else before.union(folders)
        require(len(after) <= 50, 429, "limit")
        for folder in after - before:
            self.owned("folder", folder)
            self.execute("INSERT INTO membership VALUES(?,?,?)", id, folder)
        for folder in before - after:
            self.execute(
                "DELETE FROM membership WHERE user_id=? AND card_id=? AND folder_id=?", id, folder
            )
        return before != after

    def cards(self, only=None):
        membership = {}
        for link in self.execute("SELECT * FROM membership WHERE user_id=? ORDER BY rowid"):
            membership.setdefault(link["card_id"], []).append(link["folder_id"])
        rows = self.execute(
            "SELECT c.*, (SELECT count(*) FROM attempt a WHERE a.user_id=c.user_id "
            "AND a.card_id=c.id AND a.kind IN ('scheduled','free') "
            "AND a.finished IS NOT NULL AND COALESCE(a.result,'') <> 'exposure') AS reviews "
            "FROM card c WHERE c.user_id=? "
            "AND (? IS NULL OR c.id=?) ORDER BY c.rowid DESC",
            only,
            only,
        )
        result = []
        for row in rows:
            card = {
                k: row[k]
                for k in (
                    "id",
                    "target_cs",
                    "translation",
                    "example_cs",
                    "language",
                    "prompt",
                    "entry_id",
                    "origin",
                    "revision",
                    "status",
                    "phase",
                    "due_at",
                    "last_grade",
                    "reviews",
                )
            }
            original = row["entry_id"]
            card.update(
                grammar="",
                example_translation="",
                draft=False,
                audio_available=row["target_cs"] in self.audio,
            )
            if original:
                item = entry(original, self.lang, self.audio)
                for k in (
                    "language",
                    "translation",
                    "prompt",
                    "example_translation",
                    "grammar",
                    "draft",
                ):
                    card[k] = item[k]
                if row["revision"] == 1 and row["example_cs"] == LEGACY_EXAMPLES.get(original):
                    card["example_cs"] = item["example_cs"]
                elif row["example_cs"] != item["example_cs"]:
                    card["custom_example"] = True
                    card["example_translation"] = ""
            card.update(
                folder_ids=membership.get(row["id"], []),
                known=bool(row["known"]),
                due=bool(
                    not row["known"] and row["status"] == "active" and row["due_at"] <= self.at
                ),
                error=bool(row["review_error"] or row["quiz_error"]),
            )
            result.append(card)
        return result

    def card(self, id):
        rows = self.cards(id)
        require(rows, 404, "not_found")
        return rows[0]

    def state(self):
        cards = self.cards()
        counts = self.execute(
            "SELECT count(DISTINCT CASE WHEN kind='quiz' THEN session_id END),"
            "count(*) FILTER(WHERE kind='quiz' AND result='correct'),"
            "count(*) FILTER(WHERE kind='scene') FROM attempt "
            "WHERE user_id=? AND finished IS NOT NULL"
        ).fetchone()
        progress = dict(
            total=len(cards),
            due=sum(c["due"] for c in cards),
            known=sum(c["known"] for c in cards),
            errors=sum(c["error"] and c["status"] == "active" for c in cards),
            reviews=sum(c["reviews"] for c in cards),
            quizzes=counts[0],
            correct=counts[1],
            scenes=counts[2],
        )
        perm = self.permission("vocabulary_practice")
        return dict(
            cards=cards,
            level=self.execute("SELECT level FROM profile WHERE user_id=?").fetchone()[0],
            folders=self.folders(),
            progress=progress,
            next_due_at=min(
                (c["due_at"] for c in cards if c["status"] == "active" and not c["known"]),
                default=None,
            ),
            permission=bool(perm["granted"]),
            permission_revision=perm["revision"],
            text_permission=bool(self.permission("text_practice")["granted"]),
            local=True,
        )

    def create(self, cmd: s.NewCard):
        return self._import_card(cmd)

    def _import_card(self, cmd: s.NewCard):
        entry_id = None
        if isinstance(cmd, s.FromCatalog):
            entry_id = ALIASES.get(cmd.entry_id, cmd.entry_id)
        else:
            require(key(cmd.target_cs) and any(c.isalpha() for c in cmd.target_cs))
            if isinstance(cmd, s.FromReply):
                data = self.resolve(cmd)
                require(cmd.fragment == data["fragment"], 409, "stale")
                same = (
                    cmd.target_cs == data["target_cs"]
                    and cmd.translation == data["translation"]
                    and (not cmd.example_cs or cmd.example_cs == data["example_cs"])
                    and (cmd.language or self.lang) == self.lang
                )
                require(same or cmd.edited, 409, "conflict")
                if same and not cmd.edited:
                    entry_id = data["entry_id"]
        if entry_id:
            data = entry(entry_id, self.lang, self.audio)
        else:
            data = cmd.model_dump()
        target, meaning = data["target_cs"], data["translation"]
        candidates = meanings(entry_id, sense(target, meaning))
        for row in self.execute(
            "SELECT id,entry_id,sense FROM card WHERE user_id=?",
        ):
            existing = row["entry_id"]
            aliases = meanings(existing, row["sense"])
            if (entry_id and entry_id == existing) or aliases.intersection(candidates):
                id = row["id"]
                if self.membership(id, cmd.folder_ids):
                    self.bump(id)
                return self.card(id) | {"duplicate": True}
        require(
            self.execute("SELECT count(*) FROM card WHERE user_id=?").fetchone()[0] < 1000,
            429,
            "limit",
        )
        id = str(uuid4())
        self.execute(
            "INSERT INTO card(user_id,id,origin,entry_id,target_cs,translation,language,"
            "example_cs,prompt,sense,due_at,introduced) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            id,
            cmd.origin,
            entry_id,
            target,
            meaning,
            data["language"] or self.lang,
            data["example_cs"],
            data["prompt"],
            sense(target, meaning),
            self.at,
            self.at,
        )
        self.membership(id, cmd.folder_ids)
        return self.card(id)

    def bulk(self, cmd: s.Import):
        cards = []
        for id in dict.fromkeys(cmd.entry_ids):
            if id.startswith(("starter.", "extra.", "focus.", "topic.")):
                row = vocabulary().get(id)
                require(row, 404, "not_found")
                term, translations, example = row
                # Supplementary imports historically have no persisted entry ID.
                # Match only current/explicitly published senses, not a homograph.
                imported_senses = {
                    sense(term, text)
                    for text in (*translations, *LEGACY_TRANSLATIONS.get(id, ()))
                }
                existing = next(
                    (
                        old["id"]
                        for old in self.execute(
                            "SELECT id,sense FROM card WHERE user_id=? AND entry_id IS NULL"
                        )
                        if old["sense"] in imported_senses
                    ),
                    None,
                )
                if existing:
                    if self.membership(existing, cmd.folder_ids):
                        self.bump(existing)
                    cards.append(self.card(existing) | {"duplicate": True})
                    continue
                language = cmd.language or self.lang
                item = s.Manual(
                    request_id=cmd.request_id,
                    origin="manual",
                    target_cs=term,
                    translation=translations[LANGS.index(language)],
                    example_cs=example,
                    language=language,
                    folder_ids=cmd.folder_ids,
                )
            else:
                item = s.FromCatalog(
                    request_id=cmd.request_id,
                    origin="catalog",
                    entry_id=id,
                    folder_ids=cmd.folder_ids,
                )
            cards.append(self._import_card(item))
        existing = sum(bool(c.get("duplicate")) for c in cards)
        return dict(added=len(cards) - existing, existing=existing, cards=cards)

    def _advance_cards(self, where, *args, edited_example=False):
        # Only revision 1 is known to be untouched. Carry the updated stock
        # example forward atomically on the first revision, including folder
        # removal, unless the learner explicitly chose the previous example.
        rows = self.execute(
            "UPDATE card SET revision=revision+1 WHERE user_id=? AND "
            + where + " RETURNING id,entry_id,revision,example_cs",
            *args,
        ).fetchall()
        if edited_example:
            return
        defaults = {
            r["id"]: ENTRIES[r["entry_id"]]["example_cs"]
            for r in rows
            if r["revision"] == 2 and r["example_cs"] == LEGACY_EXAMPLES.get(r["entry_id"])
        }
        if defaults:
            # One additional statement even when deleting a folder of legacy
            # cards. Only placeholders are generated, never learner content.
            cases = " WHEN ? THEN ?" * len(defaults)
            ids = ",".join("?" for _ in defaults)
            values = [value for pair in defaults.items() for value in pair]
            self.db.execute(
                f"UPDATE card SET example_cs=CASE id{cases} ELSE example_cs END "
                f"WHERE user_id=? AND id IN ({ids})",
                (*values, self.uid, *defaults),
            )

    def bump(self, id, *, edited_example=False):
        self._advance_cards("id=?", id, edited_example=edited_example)
        self.execute("DELETE FROM attempt WHERE user_id=? AND card_id=? AND finished IS NULL", id)

    def edit(self, cmd, id):
        row = self.owned("card", id, cmd.expected_revision)
        self.invalidate_receipts()
        if type(cmd) is s.Change:
            self.clear_dialogue()
            self.execute("DELETE FROM card WHERE user_id=? AND id=?", id)
            return {"ok": True}
        changes = cmd.model_dump(exclude={"request_id", "expected_revision"}, exclude_none=True)
        require(changes)
        folders = changes.pop("folder_ids", None)
        if folders is not None:
            self.membership(id, folders, replace=True)
        current = self.card(id)
        changed = {k: v for k, v in changes.items() if v != current[k]}
        if changed.keys() & {"status", "known", "target_cs", "translation", "prompt", "language"}:
            self.clear_dialogue()
        if "target_cs" in changed:
            self.execute("DELETE FROM personal_audio WHERE user_id=? AND card_id=?", id)
        if changed.keys() & {"target_cs", "translation"}:
            self.execute("DELETE FROM recall WHERE user_id=? AND card_id=?", id)
            changed["introduced"] = self.at
        if changed.keys() & {"target_cs", "translation", "prompt", "language"}:
            values = current | changed
            if changed.keys() & {"target_cs", "translation"} and "prompt" not in changes:
                values["prompt"] = ""
            require(key(values["target_cs"]) and any(c.isalpha() for c in values["target_cs"]))
            changed.update(
                {
                    k: values[k]
                    for k in ("target_cs", "translation", "language", "example_cs", "prompt")
                }
            )
            changed.update(entry_id=None, sense=sense(values["target_cs"], values["translation"]))
            for other in self.cards():
                if other["id"] != row["id"]:
                    require(
                        changed["sense"]
                        not in meanings(
                            other["entry_id"], sense(other["target_cs"], other["translation"])
                        ),
                        409,
                        "conflict",
                    )
        if changed:
            try:
                self.update("card", id, **changed)
            except sqlite3.IntegrityError:
                raise Problem(409, "conflict") from None
        self.bump(id, edited_example="example_cs" in changed)
        return self.card(id)
