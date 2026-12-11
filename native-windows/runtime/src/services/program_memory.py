"""Persistent memory of natural-language optimisation directives.

Ο χρήστης γράφει σε φυσική γλώσσα τι βελτιώσεις/περιορισμούς θέλει για το
πρόγραμμα. Κάθε τέτοια οδηγία αποθηκεύεται εδώ (program_memory.json) μαζί με την
παραγόμενη δομημένη μορφή της, ώστε ο solver να τις λαμβάνει υπόψη όταν φτιάχνει
νέο βελτιωμένο πρόγραμμα και ο χρήστης να έχει ιστορικό των αιτημάτων του.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProgramDirective(BaseModel):
    """Μία οδηγία βελτιστοποίησης σε φυσική γλώσσα + το αποτέλεσμα ανάλυσής της."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    created_at: str = Field(default_factory=_now_iso)
    text: str = ""
    engine: str = ""  # codex | deterministic
    # Σύντομες περιγραφές των δομημένων αλλαγών που προέκυψαν (applied actions).
    parsed_actions: list[str] = Field(default_factory=list)
    # pending → previewed → applied (accepted) | dismissed
    status: str = "pending"
    # active=True σημαίνει ότι η οδηγία λαμβάνεται υπόψη στις μελλοντικές βελτιστοποιήσεις.
    active: bool = True


class ProgramMemory(BaseModel):
    school_name: str = ""
    directives: list[ProgramDirective] = Field(default_factory=list)

    def active_directives(self) -> list[ProgramDirective]:
        return [directive for directive in self.directives if directive.active]

    def add(self, directive: ProgramDirective) -> ProgramDirective:
        self.directives.append(directive)
        return directive

    def mark_status(self, directive_id: str, status: str) -> None:
        for directive in self.directives:
            if directive.id == directive_id:
                directive.status = status
                if status == "dismissed":
                    directive.active = False
                break


def load_program_memory(path: str, school_name: str = "") -> ProgramMemory:
    if not os.path.exists(path):
        return ProgramMemory(school_name=school_name)
    try:
        with open(path, "r", encoding="utf-8") as file_obj:
            payload = json.load(file_obj)
        memory = ProgramMemory.model_validate(payload)
        if school_name and not memory.school_name:
            memory.school_name = school_name
        return memory
    except Exception:
        return ProgramMemory(school_name=school_name)


def save_program_memory(path: str, memory: ProgramMemory) -> None:
    with open(path, "w", encoding="utf-8") as file_obj:
        json.dump(memory.model_dump(mode="json"), file_obj, ensure_ascii=False, indent=2)


def active_directives_context(memory: ProgramMemory, *, limit: int = 20) -> str:
    """Σύντομη σύνοψη των ενεργών οδηγιών για injection ως context στο LLM/Codex."""
    directives = memory.active_directives()[-limit:]
    if not directives:
        return ""
    lines = ["Προηγούμενες ενεργές οδηγίες βελτιστοποίησης (λάβε τις υπόψη):"]
    for index, directive in enumerate(directives, start=1):
        text = directive.text.strip().replace("\n", " ")
        if text:
            lines.append(f"{index}. {text}")
    return "\n".join(lines) if len(lines) > 1 else ""
