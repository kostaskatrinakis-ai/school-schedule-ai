"""One scoped clarification at a time, with shared teacher ambiguities grouped."""
from copy import deepcopy
from hashlib import sha256

from src.services.photo_import_extractor import extract_photo
from src.services.photo_import_matching import identity, normalized
from src.services.photo_import_models import PhotoExtraction


def teacher_refs(extraction: dict, name: str) -> list[str]:
    key = identity(name, "teachers")
    refs = []
    for collection in ("teachers", "assignments", "rules"):
        for index, record in enumerate(extraction.get(collection, [])):
            if identity(record.get("teacher", record.get("name", "")), "teachers") == key:
                refs.append(f"{collection}:{index}")
    return refs


def clarifications(extraction: dict, rows: list[dict]) -> list[dict]:
    groups = {}
    for row in rows:
        if row["status"] != "review":
            continue
        name = row.get("teacher_name")
        key = ("teacher:" + identity(name, "teachers") if name else
               row["record_ref"].split(":")[0] + ":" + row["title"] + ":" + row["evidence"] + ":" + row["detail"])
        group = groups.setdefault(key, {
            "id": sha256(key.encode()).hexdigest()[:24],
            "kind": "teacher_name" if name else "record",
            "teacher_name": name,
            "title": f"Όνομα καθηγητή · {name}" if name else row["title"],
            "prompt": "Ποιο είναι το σωστό ονοματεπώνυμο αυτού του καθηγητή;" if name else
                      (row["detail"] if "?" in row["detail"] or ";" in row["detail"] else "Ποια είναι τα σωστά στοιχεία για αυτή τη γραμμή;"),
            "detail": row["detail"],
            "record_refs": teacher_refs(extraction, name) if name else [],
        })
        if row["record_ref"] not in group["record_refs"]:
            group["record_refs"].append(row["record_ref"])

    # A model may also list the same name ambiguity as a free-text question.
    # Fold it into the teacher question so the user answers that name once.
    for key, group in list(groups.items()):
        if not key.startswith("questions:"):
            continue
        text = normalized(group["detail"])
        if not any(word in text for word in ("ονομα", "γραφη", "επωνυμ")):
            continue
        matches = [other for other in groups.values() if other["kind"] == "teacher_name"
                   and set(identity(other["teacher_name"], "teachers").split()).issubset(set(text.split()))]
        if matches:
            # A bundled question about several already-tracked names is redundant.
            # Resolve it with the first name; each other name keeps its own question.
            matches[0]["record_refs"].extend(group["record_refs"])
            del groups[key]
    result = list(groups.values())
    for group in result:
        group["rows"] = [row for row in rows if row["record_ref"] in group["record_refs"]
                         and not row["record_ref"].startswith("questions:")]
    return result


def current_clarification(draft: dict):
    deferred = set(draft.get("deferred_ids", []))
    return next((item for item in draft.get("clarifications", []) if item["id"] not in deferred), None)


def validate_current(draft: dict, requested_id):
    current = current_clarification(draft)
    if current is None:
        raise ValueError("Δεν υπάρχει ενεργή ερώτηση. Πάτησε «Επανεξέταση εκκρεμών» για όσα άφησες για αργότερα.")
    if requested_id and requested_id != current["id"]:
        raise ValueError("Η ερώτηση άλλαξε. Έλεγξε την τρέχουσα διευκρίνιση πριν απαντήσεις.")
    return current


def refine_current(engine, payload: dict, school: dict, draft: dict) -> PhotoExtraction:
    current = validate_current(draft, payload.get("clarification_id"))
    original = draft["extraction"]
    refs = set(current["record_refs"])
    scope = {key: [deepcopy(record) for index, record in enumerate(original.get(key, []))
                   if f"{key}:{index}" in refs] for key in ("teachers", "assignments", "rules", "questions", "sections", "subjects")}
    request = dict(payload)
    answer = str(payload.get("prompt") or "").strip()
    if not answer:
        raise ValueError("Γράψε την απάντηση στη συγκεκριμένη διευκρίνιση.")
    request["prompt"] = ("Απάντηση σε ΜΙΑ συγκεκριμένη διευκρίνιση.\nΕρώτηση: " + current["prompt"] +
                         "\nΣτοιχείο: " + current["title"] + "\nΛεπτομέρεια: " + current["detail"] +
                         "\nΑπάντηση χρήστη: " + answer +
                         "\nΕπέστρεψε μόνο τα σχετικά στοιχεία της προηγούμενης εξαγωγής. "
                         "Μην προσθέτεις άσχετες εγγραφές. Αφαίρεσε την ερώτηση που απαντήθηκε. "
                         "Αν η απάντηση δεν επαρκεί, κράτησε την αβεβαιότητα.")
    if current["kind"] == "teacher_name":
        request["prompt"] += ("\nΔιόρθωσε μόνο το όνομα και τη βεβαιότητα σε ΟΛΕΣ τις σχετικές εγγραφές, "
                               "στην ίδια σειρά. Μην αλλάξεις μαθήματα, τμήματα, ώρες, περιορισμούς ή evidence. "
                               "Μην προσθέσεις ή αφαιρέσεις εγγραφές καθηγητών, αναθέσεων ή περιορισμών.")
    revised = extract_photo(engine, request, school, scope).model_dump(mode="json")
    if current["kind"] == "teacher_name":
        names = set()
        for collection in ("teachers", "assignments", "rules"):
            if len(revised[collection]) != len(scope[collection]):
                raise ValueError("Η διόρθωση ονόματος άλλαξε και άλλες εγγραφές. Δώσε μόνο το σωστό ονοματεπώνυμο.")
            for old, new in zip(scope[collection], revised[collection]):
                field = "name" if collection == "teachers" else "teacher"
                names.add(identity(new[field], "teachers"))
                # An answer about a name cannot alter hours, subjects or constraints,
                # even if the model unexpectedly returns such edits.
                for key, value in old.items():
                    if key not in {field, "certain"}:
                        new[key] = value
        if len(names) > 1:
            raise ValueError("Το ίδιο όνομα διορθώθηκε με διαφορετικούς τρόπους. Γράψε ένα ονοματεπώνυμο.")
    merged = deepcopy(original)
    for key in scope:
        selected = [index for index in range(len(original.get(key, []))) if f"{key}:{index}" in refs]
        if not selected:
            # Questions may be raised for this one answer; other new collections are disallowed.
            if key == "questions":
                merged[key].extend(revised[key])
            elif revised[key]:
                raise ValueError("Η διευκρίνιση περιείχε άσχετες νέες εγγραφές. Απάντησε μόνο στην τρέχουσα ερώτηση.")
            continue
        output = []
        for index, record in enumerate(original[key]):
            if index == selected[0]:
                output.extend(revised[key])
            if index not in selected:
                output.append(record)
        merged[key] = output
    return PhotoExtraction.model_validate(merged)
