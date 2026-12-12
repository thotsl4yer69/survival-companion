"""First aid cards: emergency questions are answered from fixed Australian steps, and foreign or folk advice
from the library or the model never sits beside them.

These regressions come from real answers BLACKBOX gave on 29 Nov 2026: a US Army manual's "determine whether
the snake was poisonous" quoted for a snake bite, and a model answer, passed as fully cited, telling the reader
to press Cardon cactus juice into a bleeding wound.
"""
import json
import re
import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import library
import protocols


def dead_url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


FM_SNAKE = ("Before you start treating a snakebite, determine whether the snake was poisonous or nonpoisonous. "
            "Bites from a poisonous snake may have rows of teeth showing, but will have one or more distinctive "
            "puncture marks caused by fang penetration. Keep the victim still and calm.")
WTND_BLEED = ("Cardon cactus also helps stop a wound from bleeding, because the juice makes the cut blood vessels "
              "squeeze shut. Press a clean cloth firmly on the wound to stop the bleeding.")
FEVER_F = "A body temperature of 104°F or more is a medical emergency; normal is about 98.6°F."


class CardContent(unittest.TestCase):
    def test_every_card_is_complete(self):
        ids = set()
        for c in protocols.CARDS:
            with self.subTest(card=c["id"]):
                self.assertNotIn(c["id"], ids)
                ids.add(c["id"])
                for key in ("title", "triggers", "steps", "dont", "basis", "contradicts"):
                    self.assertTrue(c[key], key)
                self.assertGreaterEqual(len(c["steps"]), 3)
                for rx in c["triggers"] + c.get("exclude", []) + c["contradicts"]:
                    re.compile(rx)

    def test_urgent_cards_say_call_000(self):
        for c in protocols.CARDS:
            if c["urgent"]:
                with self.subTest(card=c["id"]):
                    self.assertIn("000", " ".join(c["steps"]))

    def test_cards_never_contradict_themselves(self):
        for c in protocols.CARDS:
            for line in c["recognise"] + c["steps"] + c["dont"]:
                with self.subTest(card=c["id"], line=line[:60]):
                    self.assertIsNone(protocols.contradiction(line, [c]))

    def test_metric_and_australian(self):
        text = " ".join(protocols.card_text(c) for c in protocols.CARDS)
        self.assertNotRegex(text, r"\d\s*°\s*F\b")
        self.assertNotRegex(text, r"\b911\b")
        for us in ("color", "center", "hemorrhage", "anemia", "diarrhea"):
            self.assertNotRegex(text.lower(), rf"\b{us}\b")

    def test_snake_card_is_pressure_immobilisation(self):
        c = protocols.by_id("snake-bite")
        steps = " ".join(c["steps"]).lower()
        self.assertIn("pressure immobilisation bandage", steps)
        self.assertIn("splint", steps)
        dont = " ".join(c["dont"]).lower()
        for word in ("wash", "cut", "suck", "tourniquet", "catch"):
            self.assertIn(word, dont)

    def test_steps_read_as_sentences(self):
        # a step must not continue in lower case after a full stop ("...relay). if the seizure...")
        for c in protocols.CARDS:
            for line in c["recognise"] + c["steps"] + c["dont"]:
                with self.subTest(card=c["id"], line=line[:60]):
                    self.assertNotRegex(line, r"\.\s+[a-z]")

    def test_112_is_not_described_as_a_no_coverage_fallback(self):
        self.assertNotIn("outside your own network", protocols.CALL)
        self.assertIn("000", protocols.CALL)

    def test_choking_follows_anzcor_not_heimlich(self):
        c = protocols.by_id("choking")
        self.assertIn("chest thrusts", " ".join(c["steps"]).lower())
        us = "Stand behind the person and give quick upward abdominal thrusts (the Heimlich maneuver)."
        self.assertEqual(protocols.contradiction(us, [c])["id"], "choking")
        self.assertIsNone(protocols.contradiction("Do not use abdominal thrusts.", [c]))

    def test_shock_lies_flat_without_leg_raise(self):
        c = protocols.by_id("shock")
        steps = " ".join(c["steps"]).lower()
        self.assertIn("do not raise the legs", steps)
        self.assertNotIn("[verify]", steps)

    def test_tick_follows_2025_national_factsheet(self):
        c = protocols.by_id("tick")
        text = protocols.card_text(c).lower()
        self.assertIn("ether-containing", text)
        self.assertIn("leave it in place", text)
        self.assertIn("wart-off freeze", " ".join(c["dont"]).lower())
        self.assertNotIn("remove it after it is dead", text)

    def test_catalogue_has_numbers(self):
        cat = protocols.catalogue()
        self.assertEqual(cat["emergency"]["call"], "000")
        self.assertEqual(cat["emergency"]["poisons"], "13 11 26")
        self.assertEqual(len(cat["cards"]), len(protocols.CARDS))
        json.dumps(cat)


class Matching(unittest.TestCase):
    CASES = {
        "How do I treat a snake bite?": "snake-bite",
        "my mate got bitten by a brown snake on the leg": "snake-bite",
        "How do I stop heavy bleeding?": "bleeding",
        "How do I treat a deep cut that won't stop bleeding?": "bleeding",
        "How do I treat a burn?": "burns",
        "I burnt my hand on the stove": "burns",
        "someone collapsed and is not breathing": "drsabcd",
        "How do I do CPR on a baby?": "cpr",
        "box jellyfish sting": "jellyfish",
        "bluebottle sting what do I do": "jellyfish",
        "funnel web spider bite": "funnel-web",
        "redback spider bite": "spider-other",
        "tick on my kid's head": "tick",
        "signs of heat stroke": "heat",
        "how do I warm someone with hypothermia": "hypothermia",
        "person is choking": "choking",
        "she is having a seizure": "seizure",
        "allergic reaction to a bee sting, throat swelling": "anaphylaxis",
        "asthma attack and no puffer": "asthma",
        "chest pain spreading to his arm": "heart-attack",
        "face drooping and slurred speech, is it a stroke": "stroke",
        "toddler swallowed a button battery": "poisoning",
        "how do I make oral rehydration solution": "dehydration",
        "I think my wrist is broken": "fracture",
        "kid pulled out of the pool not breathing": "drowning",
    }
    NOT_FIRST_AID = [
        "How do I bleed the brakes on my ute?", "how to burn an iso to usb", "my engine is overheating",
        "the choke on the chainsaw is stuck", "how to dehydrate jerky", "two stroke oil mix ratio",
        "How long should I boil water to make it safe?", "how do I tick the box on the form",
        "what shock absorbers fit a hilux", "How do I start a fire with wet wood?",
        "How do I run a burn-in test on this new graphics card?", "The burn-in test failed after ten minutes.",
    ]

    def test_emergencies_find_their_card(self):
        for q, want in self.CASES.items():
            with self.subTest(q=q):
                got = [c["id"] for c in protocols.match(q)]
                self.assertIn(want, got)

    def test_other_questions_get_no_card(self):
        for q in self.NOT_FIRST_AID:
            with self.subTest(q=q):
                self.assertEqual(protocols.match(q), [])

    def test_match_is_deterministic_and_bounded(self):
        q = "bitten by a snake and bleeding"
        self.assertEqual(protocols.match(q), protocols.match(q))
        self.assertLessEqual(len(protocols.match(q)), 2)


class Contradictions(unittest.TestCase):
    def check(self, card, sentence, bad):
        got = protocols.contradiction(sentence, [protocols.by_id(card)])
        (self.assertIsNotNone if bad else self.assertIsNone)(got, sentence)

    def test_foreign_and_folk_advice_is_caught(self):
        self.check("snake-bite", "Before you start treating a snakebite, determine whether the snake was poisonous "
                                 "or nonpoisonous.", True)
        self.check("snake-bite", "Wash the bite with soap and water.", True)
        self.check("snake-bite", "Apply a tourniquet above the bite.", True)
        self.check("snake-bite", "Cut an X over the fang marks and suck out the venom.", True)
        self.check("bleeding", "Cardon cactus also helps stop a wound from bleeding, because the juice makes the cut "
                               "blood vessels squeeze shut.", True)
        self.check("bleeding", "Pack the wound with cobwebs.", True)
        self.check("burns", "Put butter on the burn.", True)
        self.check("burns", "Apply ice to the burn to cool it.", True)
        self.check("jellyfish", "Urinate on the sting to relieve pain.", True)
        self.check("tick", "Pull the tick out with tweezers.", True)
        self.check("poisoning", "Induce vomiting with syrup of ipecac.", True)

    def test_warnings_and_good_advice_pass(self):
        self.check("snake-bite", "Do not wash the bite or use a tourniquet.", False)
        self.check("snake-bite", "Apply a broad pressure bandage over the bite and splint the limb.", False)
        self.check("bleeding", "Press firmly on the wound with a clean cloth.", False)
        self.check("bleeding", "Never put ash in a wound.", False)
        self.check("burns", "Do not use ice on a burn.", False)
        self.check("burns", "Cool the burn under running water for 20 minutes.", False)

    def test_unrelated_negation_does_not_mask_later_unsafe_advice(self):
        self.check("snake-bite", "Do not delay help, wash the snake bite with soap and water.", True)
        self.check("snake-bite", "Do not panic, apply a tourniquet above the bite.", True)
        self.check("burns", "Do not delay care, apply ice to the burn.", True)

    def test_negated_coordinated_warnings_remain_safe(self):
        self.check("snake-bite", "Do not cut, suck or squeeze the bite.", False)
        self.check("snake-bite", "Do not wash the bite or use a tourniquet.", False)
        self.check("tick", "Do not pull, squeeze or twist a live adult tick off.", False)


class Metric(unittest.TestCase):
    def test_fahrenheit_gets_celsius(self):
        out = protocols.metric(FEVER_F)
        self.assertIn("104°F (40 °C)", out)
        self.assertIn("98.6°F (37 °C)", out)
        self.assertEqual(protocols.metric(out), out)       # never converted twice
        self.assertIn("(35 to 37 °C)", protocols.metric("95 to 98.6 °F"))
        self.assertEqual(protocols.metric("Boil for 1 minute at 100 °C"), "Boil for 1 minute at 100 °C")
        already = "greater than 40 °C (104 °F) in combination with disorientation"
        self.assertEqual(protocols.metric(already), already)

    def test_foreign_doctrine_names(self):
        self.assertTrue(protocols.foreign_doctrine("ENEWER US ARMY FM-21-76-Survival-2002"))
        self.assertTrue(protocols.foreign_doctrine("Where there is no Doctor"))
        self.assertTrue(protocols.foreign_doctrine("Wilderness-Survival-FM-2176"))
        self.assertFalse(protocols.foreign_doctrine("Snake Bite", "WikiMed Medical Encyclopedia"))


class FakeOllama:
    """Answers with a fixed text and passes every entailment check, like a model that cites honestly but whose
    source is wrong for Australia."""

    def __init__(self, answer):
        self.answer = answer
        self.prompts = []

    def models(self):
        return [{"name": "fake:latest", "capabilities": ["completion"], "size": 1, "details": {}}]

    def chat(self, model, messages, **kw):
        self.prompts.append(messages[-1]["content"])
        return self.answer, {"done_reason": "stop", "eval_count": 20}

    def _chat_stream(self, body, timeout, progress, cancel):
        n = len(json.loads(body["messages"][-1]["content"]))
        return 200, {"message": {"content": json.dumps(
            {"results": [{"id": i, "label": "entailed"} for i in range(n)]})}}


class CardLibrary(library.Library):
    def __init__(self, passages, answer=""):
        super().__init__(vault="", kiwix_url=dead_url(), ollama_url=dead_url())
        self._fixed = passages
        self.ollama = FakeOllama(answer)

    def retrieve_cached(self, question, k=6):
        return list(self._fixed), {"errors": [], "ms": 1}


def doc(title, text, source="Post Disaster Resource Library"):
    p = library.Passage("document", title, source, text, {"kind": "file", "path": "docs/x.pdf"})
    p.score = 0.9
    return p


class AnswerPath(unittest.TestCase):
    def test_snake_bite_card_first_and_us_doctrine_removed(self):
        lib = CardLibrary([doc("ENEWER US ARMY FM-21-76-Survival-2002", FM_SNAKE)])
        r = lib.ask("How do I treat a snake bite?", use_model=False)
        self.assertEqual([c["id"] for c in r["protocols"]], ["snake-bite"])
        self.assertEqual(r["sources"][0]["kind"], "protocol")
        self.assertIn("pressure immobilisation", r["sources"][0]["text"])
        self.assertNotIn("poisonous or nonpoisonous", r["answer"])
        self.assertEqual(r["sources"][1]["contradicts"]["id"], "snake-bite")
        self.assertTrue(any("contradict" in n for n in r["notes"]) or
                        not any("poisonous" in s["text"] for s in r["sentences"]))

    def test_cactus_model_answer_is_withheld(self):
        answer = ("Press Cardon cactus juice firmly into the wound, because the juice makes the cut blood vessels "
                  "squeeze shut [2]. Press a clean cloth firmly on the wound [2].")
        lib = CardLibrary([doc("Where there is no Doctor", WTND_BLEED, "Medical Library; David Werner")], answer)
        r = lib.ask("How do I treat a deep cut that won't stop bleeding?")
        self.assertEqual(r["protocols"][0]["id"], "bleeding")
        self.assertNotEqual(r["mode"], "model")
        self.assertIn("safety_warning", r)
        self.assertNotRegex(r["answer"].lower(), r"cact")
        self.assertIn("Australian first aid cards", lib.ollama.prompts[0])

    def test_model_answer_that_follows_the_card_is_shown(self):
        answer = "Press hard directly on the wound with a pad or cloth [1]. Call 000 [1]."
        lib = CardLibrary([doc("Where there is no Doctor", WTND_BLEED, "Medical Library; David Werner")], answer)
        r = lib.ask("How do I stop heavy bleeding?")
        self.assertEqual(r["mode"], "model")
        self.assertNotIn("safety_warning", r)

    def test_temperatures_are_not_treated_as_contradictions(self):
        heat = [protocols.by_id("heat"), protocols.by_id("hypothermia")]
        self.assertIsNone(protocols.contradiction("Heat stroke presents with a temperature over 40 °C (104 °F).", heat))

    def test_card_is_never_quoted_as_a_single_line(self):
        lib = CardLibrary([doc("Snake Bite", "Keep the bitten person still and get them to hospital quickly.",
                               "WikiMed Medical Encyclopedia")])
        r = lib.ask("How do I treat a snake bite?", use_model=False)
        self.assertTrue(all(s["refs"] != [1] for s in r["sentences"]))

    def test_fahrenheit_in_answers_gets_celsius(self):
        lib = CardLibrary([doc("Wilderness-Survival-FM-2176", FEVER_F + " Cool the person in the shade.")])
        r = lib.ask("What are the signs of heat stroke?", use_model=False)
        self.assertNotRegex(" ".join(s["text"] for s in r["sources"]), r"104°F(?! \(40 °C\))")

    def test_non_first_aid_question_is_unchanged(self):
        lib = CardLibrary([doc("Water", "Boil water for one minute at a rolling boil to make it safe to drink.")])
        r = lib.ask("How long should I boil water?", use_model=False)
        self.assertEqual(r["protocols"], [])
        self.assertEqual(r["sources"][0]["kind"], "document")

    def test_cards_answer_with_nothing_else_running(self):
        lib = CardLibrary([])
        r = lib.ask("snake bite", use_model=False)
        self.assertEqual(r["protocols"][0]["id"], "snake-bite")
        self.assertNotEqual(r["mode"], "none")


class SourcePrior(unittest.TestCase):
    def test_foreign_manual_ranks_down_only_for_medical_questions(self):
        p = doc("ENEWER US ARMY FM-21-76-Survival-2002", FM_SNAKE)
        self.assertLess(library.source_prior(p, True), library.source_prior(p, False))


if __name__ == "__main__":
    unittest.main()
