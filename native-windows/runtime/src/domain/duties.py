"""Μοντέλα εφημεριών καθηγητών.

Ο χρήστης ορίζει «πόστα» (σημεία εφημερίας) με όνομα, πόσοι καθηγητές
χρειάζονται και προαιρετικό «σπάσιμο» της μέρας στη μέση (δύο καθηγητές στο
ίδιο πόστο: ένας τις πρώτες ώρες, ένας τις υπόλοιπες). Ο solver αναθέτει
καθηγητές ανά μέρα, διαλέγοντας μόνο από όσους είναι στο σχολείο εκείνη τη μέρα.
"""
from __future__ import annotations

import uuid

from pydantic import BaseModel, Field

from src.domain.enums import Day


class DutyPost(BaseModel):
    """Ένα σημείο εφημερίας (π.χ. «Αυλή», «Είσοδος», «Κυλικείο»)."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str = ""
    # Πόσοι καθηγητές χρειάζονται ταυτόχρονα στο πόστο (ανά μέρα).
    required_teachers: int = Field(1, ge=1, le=20)
    # Αν ενεργό, η μέρα σπάει σε δύο βάρδιες στο `split_after_period`.
    split_enabled: bool = False
    # Σημείο τομής: η 1η βάρδια καλύπτει ώρες 1..split, η 2η τις υπόλοιπες.
    split_after_period: int = Field(3, ge=1, le=11)


class DutyAssignment(BaseModel):
    """Μία συμπληρωμένη θέση εφημερίας για συγκεκριμένη μέρα/πόστο/βάρδια."""

    post_id: str
    day: Day
    slot_index: int = Field(0, ge=0)
    # full = όλη η μέρα, first = πρώτη βάρδια, second = δεύτερη βάρδια.
    segment: str = "full"
    teacher_id: str = ""
