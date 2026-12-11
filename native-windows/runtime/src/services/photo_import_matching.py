"""Conservative identity resolution against the school's own records."""
import re
import unicodedata
import uuid
from difflib import SequenceMatcher

from src.domain.entities import Section, Subject, Teacher


class NeedsReview(ValueError):
    def __init__(self, message: str, teacher_name=None):
        super().__init__(message)
        self.teacher_name = teacher_name


def normalized(value: str) -> str:
    text = unicodedata.normalize("NFD", value.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+", " ", text).split()).replace("ς", "σ")


def identity(value: str, collection: str) -> str:
    text = normalized(value)
    if collection == "teachers":
        return " ".join(sorted(text.split()))
    if collection == "sections":
        return text.replace(" ", "").translate(str.maketrans({"a": "α", "b": "β", "g": "γ"}))
    aliases = {"γλωσσα": "νεοελληνικη γλωσσα", "νεοελ γλωσσα": "νεοελληνικη γλωσσα",
               "νεοελλ γλωσσα": "νεοελληνικη γλωσσα", "λογοτεχνια": "νεοελληνικη λογοτεχνια",
               "κειμενα": "νεοελληνικη λογοτεχνια", "γυμναστικη": "φυσικη αγωγη",
               "δεξιοτητεσ": "εργαστηρια δεξιοτητων", "οικ οικον": "οικιακη οικονομια",
               "αρχαια": "αρχαια ελληνικη γλωσσα", "αρχαια ελληνικα": "αρχαια ελληνικη γλωσσα"}
    return aliases.get(text, text)


def new_id(prefix: str) -> str:
    return prefix + "_" + uuid.uuid4().hex[:12].upper()


def resolve(candidate: dict, collection: str, name: str, created: list[str], existing_ids=None) -> dict:
    key = identity(name, collection)
    items = candidate.setdefault(collection, [])
    exact = [item for item in items if identity(item["name"], collection) == key]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise NeedsReview(f"Υπάρχουν πολλαπλές εγγραφές με όνομα «{name}».")
    if collection == "teachers" and normalized(name) in {
        "φιλολογοσ", "γυμναστησ", "οικιακησ οικονομιασ", "μαθηματικοσ", "θεολογοσ", "κενη θεση", "κενο"
    }:
        raise NeedsReview("Η πηγή αναφέρει ειδικότητα ή κενή θέση. Ποιο είναι το ονοματεπώνυμο;", teacher_name=name)
    if collection == "teachers" and len(key.split()) < 2:
        matches = [item for item in items if key in identity(item["name"], collection).split()]
        if len(matches) == 1:
            return matches[0]
        raise NeedsReview(f"Ποιο είναι το πλήρες ονοματεπώνυμο για το «{name}»;", teacher_name=name)
    if collection == "teachers" and normalized(name).startswith("αγνωστοσ καθηγητησ"):
        raise NeedsReview("Ποιος καθηγητής διδάσκει το συγκεκριμένο μάθημα και τμήμα;", teacher_name=name)
    if collection != "sections":
        # Distinct standard subjects such as Φυσική/Μουσική are not spelling variants.
        distinct_subjects = {"φυσικη", "μουσικη", "χημεια", "βιολογια", "γεωγραφια", "ιστορια",
                             "μαθηματικα", "θρησκευτικα", "πληροφορικη", "τεχνολογια", "καλλιτεχνικα",
                             "αγγλικα", "γαλλικα", "γερμανικα", "οικονομια", "οικιακη οικονομια"}
        similar = [item["name"] for item in items
                   if (existing_ids is None or item["id"] in existing_ids)
                   and not (collection == "subjects" and key in distinct_subjects and
                            identity(item["name"], collection) in distinct_subjects)
                   and SequenceMatcher(None, identity(item["name"], collection), key).ratio() >= .72]
        if similar:
            raise NeedsReview(f"Το «{name}» μοιάζει με: {', '.join(similar)}. "
                              "Διευκρίνισε το ακριβές όνομα ή πρόσθεσε πρώτα τον νέο καθηγητή/μάθημα.",
                              teacher_name=name if collection == "teachers" else None)
    if collection == "teachers":
        item = Teacher(id=new_id("T"), name=name).model_dump(mode="json")
        detail = f"Νέος καθηγητής: {name} (όριο 23 ώρες/εβδομάδα, ειδικότητα κενή)"
    elif collection == "subjects":
        item = Subject(id=new_id("S"), name=name).model_dump(mode="json")
        detail = f"Νέο μάθημα: {name} (χωρίς απαίτηση εργαστηρίου)"
    else:
        if not re.fullmatch(r"[αβγδεστζ][1-9][0-9]?", key):
            raise NeedsReview(f"Το τμήμα «{name}» χρειάζεται καθορισμό τάξης στο app.")
        item = Section(id=new_id("SEC"), name=key.upper(), grade=key[0].upper()).model_dump(mode="json")
        detail = f"Νέο τμήμα: {item['name']} (μαθητές: 0, συμπληρώστε αργότερα)"
    items.append(item)
    created.append(detail)
    return item
