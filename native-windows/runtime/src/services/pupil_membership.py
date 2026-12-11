"""Explicit anonymous pupil membership; unknown intersections are never inferred."""
from collections import defaultdict
import re


def number_label(numbers):
    runs = []
    for number in sorted(numbers):
        if runs and number == runs[-1][-1] + 1:
            runs[-1].append(number)
        else:
            runs.append([number])
    return ', '.join(str(r[0]) if len(r) == 1 else f'{r[0]}–{r[-1]}' for r in runs)


def parse_numbers(text, maximum):
    """Strict editor grammar: comma/space separated numbers and inclusive ranges."""
    result = []
    text = str(text).strip().replace('–', '-').replace('—', '-')
    text = re.sub(r'\s*-\s*', '-', text)
    for token in re.split(r'[,;\s]+', text) if text else []:
        if not re.fullmatch(r'[0-9]+(?:-[0-9]+)?', token):
            raise ValueError('Χρησιμοποίησε αριθμούς και διαστήματα, π.χ. 1-8, 12, 15.')
        bounds = list(map(int, token.split('-')))
        first, last = bounds[0], bounds[-1]
        if not 1 <= first <= last <= maximum:
            raise ValueError(f'Οι αριθμοί μαθητών πρέπει να είναι από 1 έως {maximum}.')
        result.extend(range(first, last + 1))
    if len(result) != len(set(result)):
        raise ValueError('Ο ίδιος αριθμός μαθητή δηλώθηκε περισσότερες από μία φορές.')
    return sorted(result)


def explicit_membership_errors(data):
    sections = {s.id: s for s in data.sections}
    errors, parallel = [], defaultdict(dict)
    for group in data.sections:
        declared = group.member_student_numbers
        if not declared:
            continue
        if not group.is_teaching_group or set(declared) - set(group.member_section_ids):
            errors.append(f'Η ομάδα {group.name} έχει σύνθεση για άγνωστο βασικό τμήμα.')
            continue
        for base_id, numbers in declared.items():
            base = sections.get(base_id)
            expected = group.member_student_counts.get(base_id,
                group.count if len(group.member_section_ids) == 1 else None)
            if base is None or base.is_teaching_group:
                errors.append(f'Η ομάδα {group.name} αναφέρεται σε άγνωστο βασικό τμήμα.')
                continue
            if len(numbers) != len(set(numbers)) or any(type(n) is not int or not 1 <= n <= base.count for n in numbers):
                errors.append(f'{group.name} / {base.name}: χρειάζονται μοναδικοί αριθμοί μαθητών από 1 έως {base.count}.')
                continue
            if expected is None or len(numbers) != expected:
                errors.append(f'{group.name} / {base.name}: δηλώθηκαν {len(numbers)} μαθητές αντί για {expected}.')
            if group.parallel_group_id:
                seen = parallel[group.parallel_group_id, base_id]
                overlap = set(numbers) & seen.keys()
                if overlap:
                    errors.append(f'{base.name}: οι μαθητές {number_label(overlap)} ανήκουν σε περισσότερες από μία παράλληλες ομάδες ({group.name}).')
                seen.update({n: group.id for n in numbers})
    return errors


def exact_cohorts(sections, families):
    """Compress pupils with identical memberships; each pupil appears exactly once."""
    result = {}
    for base, partitions in families.items():
        group_members = {}
        for groups in partitions.values():
            for gid, count in groups.items():
                group = sections[gid]
                if base in group.member_student_numbers:
                    group_members[gid] = set(group.member_student_numbers[base])
                elif count == sections[base].count:
                    group_members[gid] = set(range(1, count + 1))
                else:
                    break
            else:
                continue
            break
        else:
            # No groups need no migration and retain legacy base-class cohort IDs.
            if not group_members:
                continue
            signatures = defaultdict(list)
            for number in range(1, sections[base].count + 1):
                signatures[tuple(sorted(g for g, members in group_members.items() if number in members))].append(number)
            result[base] = [dict(cohort_id=f'{base}:pupils:' + ','.join(map(str, nums)),
                name=sections[base].name + ' · μαθητές ' + number_label(nums), count=len(nums),
                group_ids=list(signature), student_numbers=nums)
                for signature, nums in sorted(signatures.items())]
    return result
