"""Build the versioned evaluation dataset.

The builder is intentionally separate from the runner. It downloads public
domain books once, extracts clean paragraphs, and combines them with the
repo's existing human and AI fixtures. The resulting JSONL is the versioned
artifact; the runner never downloads anything.

Usage:
    python -m eval.build_dataset
    python -m eval.build_dataset --no-network   # use eval/data/cache only
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).resolve().parent / "data"
CACHE = DATA / "cache"
FIXTURES = ROOT / "tests" / "fixtures"
OUT = DATA / "prompts.v1.jsonl"
MANIFEST = DATA / "prompts.v1.manifest.json"
VERSION = "1.0.0"
SPLIT_SALT = "phrasia-eval-v1"
_USER_AGENT = "PhrasiaEval/0.1 (+https://github.com/muk-shovon/Phrasia)"

# Public domain in the United States. The manifest records the exact URLs.
BOOKS: list[dict[str, Any]] = [
    {
        "key": "sherlock",
        "gutenberg": 1661,
        "url": "https://www.gutenberg.org/files/1661/1661-0.txt",
        "title": "The Adventures of Sherlock Holmes",
        "author": "Arthur Conan Doyle",
        "domain": "literature",
    },
    {
        "key": "pride",
        "gutenberg": 1342,
        "url": "https://www.gutenberg.org/files/1342/1342-0.txt",
        "title": "Pride and Prejudice",
        "author": "Jane Austen",
        "domain": "literature",
    },
    {
        "key": "origin",
        "gutenberg": 2009,
        "url": "https://www.gutenberg.org/files/2009/2009-0.txt",
        "title": "On the Origin of Species",
        "author": "Charles Darwin",
        "domain": "science",
    },
    {
        "key": "wealth",
        "gutenberg": 3300,
        "url": "https://www.gutenberg.org/files/3300/3300-0.txt",
        "title": "The Wealth of Nations",
        "author": "Adam Smith",
        "domain": "economics",
    },
    {
        "key": "federalist",
        "gutenberg": 1404,
        "url": "https://www.gutenberg.org/files/1404/1404-0.txt",
        "title": "The Federalist Papers",
        "author": "Hamilton, Jay and Madison",
        "domain": "politics",
    },
    {
        "key": "souls",
        "gutenberg": 408,
        "url": "https://www.gutenberg.org/files/408/408-0.txt",
        "title": "The Souls of Black Folk",
        "author": "W. E. B. Du Bois",
        "domain": "essays",
    },
]

# Additional US public-domain books used only to build the local offline
# training corpus (see scripts/fetch_training_corpus.py and
# backend/engine/train.py). Kept separate from BOOKS so rebuilding the frozen
# v1 eval dataset stays reproducible; public-domain v2 eval material would be
# a separate, explicitly approved dataset version.
TRAINING_BOOKS: list[dict[str, Any]] = BOOKS + [
    {
        "key": "huckfinn",
        "gutenberg": 76,
        "url": "https://www.gutenberg.org/files/76/76-0.txt",
        "title": "Adventures of Huckleberry Finn",
        "author": "Mark Twain",
        "domain": "fiction",
    },
    {
        "key": "callwild",
        "gutenberg": 215,
        "url": "https://www.gutenberg.org/files/215/215-0.txt",
        "title": "The Call of the Wild",
        "author": "Jack London",
        "domain": "fiction",
    },
    {
        "key": "greengables",
        "gutenberg": 45,
        "url": "https://www.gutenberg.org/files/45/45-0.txt",
        "title": "Anne of Green Gables",
        "author": "L. M. Montgomery",
        "domain": "fiction",
    },
    {
        "key": "douglass",
        "gutenberg": 23,
        "url": "https://www.gutenberg.org/files/23/23-0.txt",
        "title": "Narrative of the Life of Frederick Douglass",
        "author": "Frederick Douglass",
        "domain": "memoir",
    },
    {
        "key": "walden",
        "gutenberg": 205,
        "url": "https://www.gutenberg.org/files/205/205-0.txt",
        "title": "Walden",
        "author": "Henry David Thoreau",
        "domain": "essays",
    },
    {
        "key": "jungle",
        "gutenberg": 140,
        "url": "https://www.gutenberg.org/files/140/140-0.txt",
        "title": "The Jungle",
        "author": "Upton Sinclair",
        "domain": "fiction",
    },
    {
        "key": "tom_sawyer",
        "gutenberg": 74,
        "url": "https://www.gutenberg.org/files/74/74-0.txt",
        "title": "The Adventures of Tom Sawyer",
        "author": "Mark Twain",
        "domain": "fiction",
    },
    {
        "key": "emma",
        "gutenberg": 158,
        "url": "https://www.gutenberg.org/files/158/158-0.txt",
        "title": "Emma",
        "author": "Jane Austen",
        "domain": "fiction",
    },
    {
        "key": "frankenstein",
        "gutenberg": 84,
        "url": "https://www.gutenberg.org/files/84/84-0.txt",
        "title": "Frankenstein",
        "author": "Mary Shelley",
        "domain": "fiction",
    },
]

_HUMAN_FIXTURES = {
    "academic.txt": ("academic", "academic"),
    "bullets.txt": ("technical", "dev"),
    "business.txt": ("business", "dev"),
    "casual.txt": ("casual", "dev"),
    "lists.txt": ("technical", "dev"),
    "marketing.txt": ("marketing", "dev"),
    "professional.txt": ("business", "dev"),
    "protected.txt": ("technical", "dev"),
    "punctuation.txt": ("general", "dev"),
    "remote_work.txt": ("business", "dev"),
    "storytelling.txt": ("storytelling", "dev"),
    "unicode.txt": ("general", "dev"),
}

_AI_SAMPLE_DOMAINS = {
    "01": "business",
    "02": "academic",
    "03": "travel",
    "04": "food",
    "05": "health",
    "06": "technology",
    "07": "environment",
    "08": "education",
    "09": "business",
    "10": "storytelling",
}

_AI_FIXTURE_DOMAINS = {
    "nature": "environment",
    "history": "history",
    "science": "science",
    "technology": "technology",
    "business": "business",
    "product_copy": "marketing",
    "academic_abstract": "academic",
    "opinion_essay": "opinion",
    "health": "health",
    "travel": "travel",
    "heldout_1": "general",
    "heldout_2": "general",
    "heldout_3": "history",
}

# Authored for this dataset to cover domains that public-domain books cannot
# supply (email, blog, L2 English). They are human-written but were written to
# the eval spec, not collected from real inboxes or learners. That is a weaker
# control than a natural corpus, and the notes say so. They are not AI output
# and are not labelled as human controls from the wild.
_CURATED: list[dict[str, str]] = [
    {
        "id": "hum-curated-email-01",
        "domain": "email",
        "notes": (
            "Authored for the eval set: short vendor email. Human-written to "
            "spec, not scraped; not a natural inbox sample."
        ),
        "text": (
            "Subject: Quote for the March print run\n\n"
            "Hi Dana,\n\n"
            "Could you send a quote for 400 brochures on 120 gsm paper by "
            "Friday? We need them delivered to the Leeds office on 18 March. "
            "The artwork is final, and the trim size is A5. If the price holds "
            "under 600 pounds, we can confirm the same day.\n\n"
            "Thanks,\nSam"
        ),
    },
    {
        "id": "hum-curated-email-02",
        "domain": "email",
        "notes": (
            "Authored for the eval set: project status email with dates, "
            "numbers and names. Human-written to spec; not a natural inbox "
            "sample."
        ),
        "text": (
            "Subject: Atlas migration - week 6 status\n\n"
            "Hi team,\n\n"
            "We finished the first migration batch on Tuesday. Of the 84 "
            "tables, 79 moved without errors. The five remaining tables hold "
            "legacy invoice data, and Priya is checking them with the finance "
            "team this week. Two tables use a text column where the new schema "
            "expects a date, so we will need a small conversion script.\n\n"
            "The read-only test environment is live. Anya ran the reporting "
            "queries against it for two days and found one slow join; the "
            "query took 14 seconds instead of the target 3 seconds. Ravi is "
            "adding an index on the customer reference column.\n\n"
            "Next steps: finish the invoice tables by 21 March, freeze schema "
            "changes on 24 March, and run the dress rehearsal on 27 March. If "
            "the rehearsal passes, we switch over on 31 March at 22:00.\n\n"
            "Please flag any blocking issue before Thursday's review.\n\n"
            "Best,\nMarta"
        ),
    },
    {
        "id": "hum-curated-blog-01",
        "domain": "blog",
        "notes": (
            "Authored for the eval set: short personal blog post. "
            "Human-written to spec; not a scraped post."
        ),
        "text": (
            "I started running again in January, mostly because the bus was "
            "unreliable and the walk to the station took twenty minutes. The "
            "first week was miserable. My calves hurt, I was slow, and I kept "
            "checking my watch. By the third week I stopped checking. The "
            "route was the same, but I noticed the bakery opening and the man "
            "who feeds the pigeons outside the library. Nothing about the run "
            "had changed. I had just stopped treating it as a test."
        ),
    },
    {
        "id": "hum-curated-blog-02",
        "domain": "blog",
        "notes": (
            "Authored for the eval set: medium how-to blog post. "
            "Human-written to spec; not a scraped post."
        ),
        "text": (
            "A notebook system only works if you can find things later. I keep "
            "one paper notebook per quarter and a single index page at the "
            "front. Every entry gets a date, a short title, and a page number "
            "in the index. When I fill a page, I add the title to the index "
            "before I turn it. That one habit takes ten seconds and saves "
            "hours.\n\n"
            "The second rule is to write the next action, not the whole plan. "
            "A note like 'sort out the invoice problem' is useless two weeks "
            "later. 'Email Priya for the invoice number, then call the bank' "
            "tells future me exactly where to start. If I cannot name the "
            "next action, the note is probably a worry, not a task, and it "
            "belongs in a different list.\n\n"
            "The third rule is to review the index every Friday. I read it "
            "for five minutes and mark anything that is done, dead, or still "
            "open. Most weeks I close two or three items that no longer "
            "matter. The review is boring, which is why it works: nothing "
            "important stays hidden for long."
        ),
    },
    {
        "id": "hum-curated-blog-03",
        "domain": "blog",
        "notes": (
            "Authored for the eval set: long opinion blog post. "
            "Human-written to spec; not a scraped post."
        ),
        "text": (
            "Remote work did not fail because people stopped caring. It failed "
            "in many teams because the office had been doing quiet work that "
            "nobody wrote down. A new colleague used to learn the unwritten "
            "rules by sitting near someone: which requests are urgent, who "
            "answers questions about the billing system, and when a short "
            "message is better than a meeting. When everyone went home, those "
            "rules stayed in the building.\n\n"
            "The usual response is to add more meetings. That helps for a "
            "week and then becomes the problem. A team with eleven recurring "
            "calls has no shared memory; it has a calendar. The better fix is "
            "duller and harder: write the rules down, keep them short, and "
            "review them when they stop being true.\n\n"
            "Start with the questions new people actually ask. Where do "
            "requests go? Who can approve a refund? What counts as done? A "
            "page of answers is worth more than another all-hands. It also "
            "changes the power balance. In an office, the person who knows "
            "the system can become a gatekeeper by accident. A written page "
            "lets everyone see the same rule.\n\n"
            "The second change is to make work visible without surveillance. "
            "Daily updates that list completed work and current blockers are "
            "useful. Status tools that count keystrokes are not. The first "
            "helps a team coordinate; the second punishes people for thinking "
            "or for taking a sick day. If a manager cannot tell whether work "
            "is moving without monitoring software, the team has a planning "
            "problem, not a trust problem.\n\n"
            "The third change is to protect blocks of quiet time. Remote work "
            "can turn every hour into a meeting because the calendar is the "
            "only shared signal left. A team that reserves two mornings a "
            "week for focused work will get more done than a team that adds "
            "another check-in. The rule only works if managers follow it too. "
            "Nothing kills a quiet morning faster than a manager who books "
            "over it.\n\n"
            "None of this requires a new tool. It requires accepting that the "
            "office was never only a place. It was a memory, a set of habits "
            "and a way of noticing when something was wrong. Remote teams "
            "still need those things. They just have to write them down."
        ),
    },
    {
        "id": "hum-curated-nonnative-01",
        "domain": "non_native",
        "notes": (
            "Authored L2 English sample for the eval set: short student "
            "email with article and tense errors. Written to spec, not "
            "collected from a real learner."
        ),
        "text": (
            "Subject: Question about assignment\n\n"
            "Dear Professor Lee,\n\n"
            "I am write to you because I have a question about the assignment "
            "for next week. In the instruction it say we must use three "
            "source, but I am not sure if the course book is count as one. "
            "Also, I did not understand the part about the presentation. Is "
            "it individual or in group? Sorry for my English and thank you "
            "for your help.\n\n"
            "Best regards,\nYuki"
        ),
    },
    {
        "id": "hum-curated-nonnative-02",
        "domain": "non_native",
        "notes": (
            "Authored L2 English sample for the eval set: medium workplace "
            "update with article, preposition and tense errors. Written to "
            "spec, not collected from a real learner."
        ),
        "text": (
            "Subject: Update about the customer visit\n\n"
            "Hi Anna,\n\n"
            "I want to give you a update about the visit from the customer "
            "last Tuesday. They arrived at 9:30 and we show them the new "
            "production line. The visit take two hours because they ask many "
            "question about the quality check. Mr. Tanaka was very interest "
            "in the packing process, and he ask if we can send the video "
            "after the meeting.\n\n"
            "After the lunch, we discuss the price for the next order. They "
            "want a discount of 4 percent if they buy 500 unit. I told them "
            "we need to check with the finance team first, and they agree to "
            "wait until Friday. I think we can offer 2 percent, but we should "
            "prepare the cost calculation before.\n\n"
            "Please tell me if I forget something or if my note is not clear.\n\n"
            "Thank you,\nKenji"
        ),
    },
    {
        "id": "hum-curated-nonnative-03",
        "domain": "non_native",
        "notes": (
            "Authored L2 English sample for the eval set: long essay with "
            "article, agreement and tense errors. Written to spec, not "
            "collected from a real learner."
        ),
        "text": (
            "Nowadays, many people in my country want to study in another "
            "country, but the decision is not easy. The student must think "
            "about the money, the language and the family. In this essay I "
            "will explain why I think the language is the most important "
            "problem.\n\n"
            "First, the language affect the daily life, not only the study. A "
            "student who can speak well can go to the bank, the doctor and "
            "the supermarket without help. If the language is weak, every "
            "small task take a long time and the student feel tired. In my "
            "experience, the first month was very hard because I was afraid "
            "to speak. I did not ask a question in the class, and I did not "
            "make friend. When I start to speak more, the life become easier.\n\n"
            "Second, the language change the quality of the study. In the "
            "university, the teacher speak fast and the reading is long. A "
            "student who understand the language can follow the argument and "
            "can write a good answer. A student who do not understand must "
            "translate everything, and this take too much time. Some student "
            "copy the sentence from the internet because they cannot write "
            "in their own word. This is not because they are lazy. It is "
            "because the language is a barrier.\n\n"
            "Some people say the money is more important. It is true that the "
            "fees and the rent are very high, and a student who have no money "
            "cannot stay. But I think the money is a practical problem, and "
            "the family can sometimes help. The language is a personal "
            "problem, and the student must solve it alone. The money can "
            "change the plan, but the language change the confidence.\n\n"
            "In conclusion, I believe the language is the biggest challenge "
            "for a student who study abroad. The university should give more "
            "support in the first year, and the student should practice "
            "speaking before they go. If the language is better, the money "
            "and the other problems are easier to manage."
        ),
    },
]


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9']+", text or "")


def _length_bucket(text: str) -> str:
    count = len(_words(text))
    if count < 150:
        return "short"
    if count < 600:
        return "medium"
    return "long"


def _split(entry_id: str) -> str:
    digest = hashlib.sha256(f"{entry_id}|{SPLIT_SALT}".encode("utf-8")).digest()
    return "heldout" if digest[0] % 5 == 0 else "dev"


def _decode(raw_bytes: bytes) -> str:
    """Decode Gutenberg text without corrupting curly quotes or names.

    Older files are Windows-1252, newer ones UTF-8. A replacement character
    from the first attempt is the signal to retry as cp1252; silently keeping
    U+FFFD would corrupt quotes and proper names in the dataset.
    """
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("cp1252", errors="replace")
    if "\ufffd" in text:
        text = raw_bytes.decode("cp1252", errors="replace")
    return text


def _fetch(book: dict[str, Any], *, no_network: bool) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    cached = CACHE / f"{book['key']}.bin"
    if cached.is_file():
        return _decode(cached.read_bytes())
    if no_network:
        raise SystemExit(
            f"Missing cache for {book['key']} and --no-network was passed. "
            "Run once with network access to populate eval/data/cache/."
        )
    request = urllib.request.Request(book["url"], headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        raw = response.read()
    cached.write_bytes(raw)
    return _decode(raw)


def _body(raw: str) -> str:
    upper = raw.upper()
    start = upper.find("*** START OF THE PROJECT GUTENBERG EBOOK")
    end = upper.find("*** END OF THE PROJECT GUTENBERG EBOOK")
    if start != -1:
        newline = raw.find("\n", start)
        raw = raw[newline + 1:] if newline != -1 else raw[start:]
    if end != -1:
        upper = raw.upper()
        stop = upper.find("*** END OF THE PROJECT GUTENBERG EBOOK")
        if stop != -1:
            raw = raw[:stop]
    return raw.replace("\r\n", "\n").replace("\r", "\n")


def _clean_paragraphs(raw: str) -> list[str]:
    paragraphs: list[str] = []
    for block in re.split(r"\n\s*\n", _body(raw)):
        text = " ".join(block.split())
        count = len(_words(text))
        if count < 40 or count > 360:
            continue
        if text.startswith(("[Illustration", "Illustration", "CHAPTER", "Chapter", "BOOK", "Book", "PART", "Part")):
            continue
        if text.isupper():
            continue
        letters = sum(1 for ch in text if ch.isalpha() or ch.isspace())
        if letters / max(len(text), 1) < 0.72:
            continue
        if text.count("_") > 2 or "http://" in text or "https://" in text:
            continue
        if not re.search(r"[.!?][\"'”’]?$", text):
            continue
        paragraphs.append(text)
    return paragraphs


def _windows(paragraphs: list[str], used: set[int], low: int, high: int, count: int) -> list[str]:
    """Find disjoint consecutive paragraph windows inside a word range."""
    out: list[str] = []
    index = 0
    while index < len(paragraphs) and len(out) < count:
        total = 0
        end = index
        while end < len(paragraphs) and total < low:
            total += len(_words(paragraphs[end]))
            end += 1
        if total > high or end == index or any(position in used for position in range(index, end)):
            index += 1
            continue
        if total < low:
            break
        used.update(range(index, end))
        out.append(" ".join(paragraphs[index:end]))
        index = end
    return out


def _book_entries(book: dict[str, Any], *, no_network: bool) -> list[dict[str, Any]]:
    paragraphs = _clean_paragraphs(_fetch(book, no_network=no_network))
    rng = random.Random(f"{SPLIT_SALT}:{book['key']}")
    rng.shuffle(paragraphs)
    used: set[int] = set()
    entries: list[dict[str, Any]] = []
    for bucket, low, high, count in (
        ("long", 850, 1250, 6),
        ("medium", 220, 420, 14),
        ("short", 45, 110, 10),
    ):
        windows = _windows(paragraphs, used, low, high, count)
        for number, text in enumerate(windows, start=1):
            entry_id = f"hum-gut-{book['key']}-{bucket}-{number:02d}"
            entries.append({
                "id": entry_id,
                "text": text,
                "source_type": "human",
                "source_model": None,
                "domain": book["domain"],
                "length_bucket": bucket,
                "split": _split(entry_id),
                "notes": (
                    f"Project Gutenberg #{book['gutenberg']}, {book['title']} by "
                    f"{book['author']}; public domain in the US; deterministic "
                    "paragraph extract, whitespace normalized."
                ),
                "provenance": "public_domain",
                "version": VERSION,
            })
    return entries


def _fixture_entries() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for name, (domain, _kind) in _HUMAN_FIXTURES.items():
        path = FIXTURES / name
        if not path.is_file():
            continue
        text = " ".join(path.read_text(encoding="utf-8").split())
        entry_id = f"hum-fixture-{path.stem}"
        entries.append({
            "id": entry_id,
            "text": text,
            "source_type": "human",
            "source_model": None,
            "domain": domain,
            "length_bucket": _length_bucket(text),
            "split": _split(entry_id),
            "notes": f"Project fixture tests/fixtures/{name}; human-authored control.",
            "provenance": "repository_fixture",
            "version": VERSION,
        })
    return entries


def _ai_entries() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for path in sorted(FIXTURES.glob("ai_sample_*.txt")):
        number = path.stem.split("_")[2]
        text = " ".join(path.read_text(encoding="utf-8").split())
        entry_id = f"ai-sample-{number}"
        entries.append({
            "id": entry_id,
            "text": text,
            "source_type": "ai",
            "source_model": "unknown",
            "domain": _AI_SAMPLE_DOMAINS.get(number, "general"),
            "length_bucket": _length_bucket(text),
            "split": _split(entry_id),
            "notes": (
                "Repo AI sample tests/fixtures/"
                f"{path.name}; original source model not recorded in the repository."
            ),
            "provenance": "repository_fixture",
            "version": VERSION,
        })
    fixture_path = FIXTURES / "ai_fixtures.json"
    if fixture_path.is_file():
        data = json.loads(fixture_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for key, text in data.items():
                if key == "casual_human_note" or not isinstance(text, str):
                    continue
                cleaned = " ".join(text.split())
                if len(_words(cleaned)) < 20:
                    continue
                entry_id = f"ai-fixture-{key}"
                entries.append({
                    "id": entry_id,
                    "text": cleaned,
                    "source_type": "ai",
                    "source_model": "unknown",
                    "domain": _AI_FIXTURE_DOMAINS.get(key, "general"),
                    "length_bucket": _length_bucket(cleaned),
                    "split": _split(entry_id),
                    "notes": (
                        f"Repo AI fixture tests/fixtures/ai_fixtures.json[{key!r}]; "
                        "original source model not recorded."
                    ),
                    "provenance": "repository_fixture",
                    "version": VERSION,
                })
    return entries


def _curated_entries() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for item in _CURATED:
        text = " ".join(item["text"].split())
        entry_id = item["id"]
        entries.append({
            "id": entry_id,
            "text": text,
            "source_type": "human",
            "source_model": None,
            "domain": item["domain"],
            "length_bucket": _length_bucket(text),
            "split": _split(entry_id),
            "notes": item["notes"],
            "provenance": "authored_to_spec",
            "version": VERSION,
        })
    return entries


def _dedupe(entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for entry in entries:
        key = hashlib.sha256(entry["text"].encode("utf-8")).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        out.append(entry)
    return out


def build(*, no_network: bool = False) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for book in BOOKS:
        entries.extend(_book_entries(book, no_network=no_network))
    entries.extend(_fixture_entries())
    entries.extend(_curated_entries())
    entries.extend(_ai_entries())
    entries = _dedupe(entries)
    entries.sort(key=lambda item: item["id"])
    return entries


def _summary(entries: list[dict[str, Any]]) -> dict[str, Any]:
    def count(key: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for entry in entries:
            value = str(entry.get(key) or "none")
            out[value] = out.get(value, 0) + 1
        return dict(sorted(out.items()))
    return {
        "version": VERSION,
        "generated": date.today().isoformat(),
        "total": len(entries),
        "by_source_type": count("source_type"),
        "by_domain": count("domain"),
        "by_length_bucket": count("length_bucket"),
        "by_split": count("split"),
        "by_source_model": count("source_model"),
        "by_provenance": count("provenance"),
        "sources": BOOKS,
        "human_fixtures": sorted(_HUMAN_FIXTURES),
        "curated": sorted(item["id"] for item in _CURATED),
        "ai_fixtures": {
            "sample_files": len(list(FIXTURES.glob("ai_sample_*.txt"))),
            "ai_fixtures_json": True,
        },
        "known_coverage_gaps": [
            "AI inputs come from the repository fixtures, whose original "
            "source models are not recorded; no multi-LLM corpus was "
            "available when this version was built.",
            "Email, blog and non-native rows are authored to spec, not "
            "collected from real inboxes, published posts or learners.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Phrasia eval dataset.")
    parser.add_argument("--no-network", action="store_true", help="Use only the local cache.")
    parser.add_argument("--out", default=str(OUT), help="Output JSONL path.")
    args = parser.parse_args(argv)
    entries = build(no_network=args.no_network)
    if len(entries) < 200:
        raise SystemExit(f"Only {len(entries)} entries were built; the dataset needs 200+.")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as handle:
        for entry in entries:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    manifest = _summary(entries)
    manifest["dataset_sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
