"""First aid cards: fixed, reviewed Australian first aid steps that answer emergency questions before any search
or model text.

Why this exists. The library holds US military field manuals, developing-world village medicine and
encyclopedias. Ranked by keyword and meaning, "snake bite" brought up a US Army manual telling the reader to
"determine whether the snake was poisonous", and a model answer told the reader to press cactus juice into a
bleeding wound and passed the citation check, because the cactus advice really is in the cited book. A citation
check cannot tell good advice from bad: it only says the words came from somewhere. So for the emergencies where a
wrong first step can kill, BLACKBOX answers from these cards, word for word, every time:

* `match(question)` picks the cards for a question by fixed patterns (no model, no ranking), so the same question
  always gets the same card in a few microseconds, even with Ollama and kiwix-serve down.
* Each card lists the advice that contradicts it (`contradicts`). Library quotes and model sentences that match are
  removed from the answer and their source is marked, so a US or village remedy can never sit beside the card as
  if it were an equal option.
* `FOREIGN_DOCTRINE` names the sources whose first aid is written for another country or another century; they are
  ranked down for medical questions.

The steps follow the Australian and New Zealand Committee on Resuscitation (ANZCOR) guidelines as taught by
Australian Red Cross and St John Ambulance Australia, plus the National Asthma Council, ASCIA (allergy and
tick advice) and the Australian Government tick-bite guidance. Anything not checked against the current guideline
text is tagged [VERIFY] and listed in the card's `verify` field. These cards are a memory aid for people who have
done a first aid course; they are not training and not a substitute for 000.

Cards are data, kept in this file so they are versioned, tested and checksummed with the code.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

# 000 reaches any carrier's network from a mobile; 112 is not a no-coverage fallback, it does the same job.
CALL = "Call 000 (112 also works from any mobile; 106 for TTY text relay)."
CALL_IF = "Call 000 (112 also works from any mobile; 106 for TTY text relay)"
POISONS = "Poisons Information Centre: 13 11 26 (24 hours, Australia-wide)."

# Books and collections whose first aid is foreign or outdated doctrine for an Australian reader: US Army survival
# and war surgery manuals, developing-world village medicine, and old austere-medicine texts. They stay searchable
# but rank below encyclopedias and Australian notes on medical questions.
FOREIGN_DOCTRINE = re.compile(
    r"\bFM[- ]?\d|\bU\.?S\.? ?Army\b|\bArmy\b|War Surgery|Ranger|Special Forces|Where There Is No Doctor|"
    r"Where Women Have No Doctor|\bCD3WD\b|cd3wd|Austere|Wilderness[- ]Survival|SAS Survival|Boy Scouts?|"
    r"\bready\.gov\b|\bFEMA\b|\bRed Cross\b(?!.*Australia)", re.I)

# One card. Fields:
#   id, title          stable identifier and heading
#   triggers           regexes; any match on the lower-cased question selects the card
#   exclude            regexes; any match rejects the card (brake bleeding, a "burn" of a CD, "shock absorber")
#   urgent             True when the first line is "call 000 now"
#   recognise          signs, so the reader can check this is the right card
#   steps              numbered actions, in order
#   dont               what not to do (each one is a mistake seen in the library or common folk practice)
#   contradicts        regexes over a single sentence: library or model text that contradicts the card
#   basis              where the steps come from
#   verify             points not yet checked against the current guideline text
CARDS: List[dict] = [
    {
        "id": "drsabcd",
        "title": "Unresponsive or collapsed person (DRSABCD)",
        "triggers": [r"\bdrsabcd\b", r"\bunconscious\b", r"\bunresponsive\b", r"\bcollaps(e|ed|es|ing)\b",
                     r"\bnot breathing\b", r"\bstopped breathing\b", r"\bpassed out\b", r"\bfainted\b",
                     r"\bprimary survey\b", r"\bwon'?t wake\b", r"\bnot waking\b"],
        "exclude": [r"\b(tent|shelter|roof|building|tunnel|bridge|market|economy|lung)s? collaps"],
        "urgent": True,
        "recognise": ["No response when you speak loudly and squeeze their shoulders.",
                      "Not breathing, or breathing that is not normal (gasping, irregular)."],
        "steps": [
            "D, Danger: check for danger to you, bystanders and the casualty (traffic, fire, power lines, water). "
            "Do not become a second casualty.",
            "R, Response: talk and touch (COWS: Can you hear me? Open your eyes. What's your name? Squeeze my hand).",
            "S, Send for help: " + CALL + " Put the phone on speaker. Send someone for the nearest AED "
            "(defibrillator).",
            "A, Airway: open the mouth and look. If there is fluid or an object, roll them onto their side and clear it. "
            "Then tilt the head back gently and lift the chin.",
            "B, Breathing: look, listen and feel for up to 10 seconds. If breathing normally, place them in the "
            "recovery position and keep checking.",
            "C, CPR: if not breathing normally, start CPR at once: 30 compressions then 2 breaths (see the CPR card). "
            "If you cannot or will not give breaths, do compressions only, without stopping.",
            "D, Defibrillation: attach an AED as soon as it arrives, turn it on and follow its voice prompts.",
        ],
        "dont": ["Do not wait to check for a pulse before starting CPR.",
                 "Do not give an unconscious person anything to eat or drink.",
                 "Do not leave them on their back if they are breathing but unconscious: use the recovery position."],
        "contradicts": [r"\bcheck (for )?(a |the )?(carotid )?pulse\b.*\bbefore\b.*\bcpr\b",
                        r"\b(15|five|5)\s*(compressions|chest compressions)\b.*\b(2|two) (breaths|ventilations)\b",
                        r"\bsmelling salts?\b", r"\bslap\b.*\bface\b", r"\bpour (cold )?water\b.*\bface\b"],
        "basis": "ANZCOR Guideline 8 (Cardiopulmonary resuscitation) and the ANZCOR Basic Life Support flowchart.",
        "verify": [],
    },
    {
        "id": "cpr",
        "title": "CPR (adult, child and baby)",
        "triggers": [r"\bcpr\b", r"\bresuscitat", r"\bchest compressions?\b", r"\bcardiac arrest\b",
                     r"\brescue breath", r"\bmouth[- ]to[- ]mouth\b", r"\bheart (has )?stopped\b", r"\bno pulse\b",
                     r"\bdefib", r"\b(an )?aed\b"],
        "exclude": [],
        "urgent": True,
        "recognise": ["Unresponsive and not breathing normally. Occasional gasps are not normal breathing."],
        "steps": [
            CALL + " Send someone for an AED.",
            "Lay them on their back on a firm surface. Kneel beside the chest.",
            "Adult and child: heel of one hand on the lower half of the breastbone, centre of the chest, other hand on "
            "top. Baby under 1 year: two fingers on the lower half of the breastbone.",
            "Push down one third of the depth of the chest (about 5 cm in an adult), then let it come fully back up. "
            "Rate 100 to 120 a minute (about two a second).",
            "After 30 compressions give 2 breaths: tilt the head back, lift the chin, pinch the nose and breathe in "
            "until the chest rises. Baby: keep the head neutral and cover mouth and nose with your mouth.",
            "Keep going at 30:2. Swap with another rescuer every 2 minutes if you can, with minimal pause.",
            "Attach an AED as soon as it arrives and follow its prompts. Keep going until the person starts breathing "
            "normally, a paramedic takes over, or you physically cannot continue.",
        ],
        "dont": ["Do not stop compressions to check for a pulse.",
                 "Do not worry about broken ribs: CPR that is too gentle does not circulate blood.",
                 "Do not delay CPR to find the right card or source: start now."],
        "contradicts": [r"\b(15|five|5)\s*(compressions|chest compressions)\b.*\b(2|two) (breaths|ventilations)\b",
                        r"\b(60|80)\s*(compressions )?(a|per) minute\b", r"\bprecordial thump\b",
                        r"\bcough cpr\b"],
        "basis": "ANZCOR Guideline 8 (Cardiopulmonary resuscitation) and Guideline 7 (Automated external "
                 "defibrillation).",
        "verify": [],
    },
    {
        "id": "bleeding",
        "title": "Severe bleeding",
        "triggers": [r"\bbleed(ing|s)?\b", r"\bblood (is )?(spurting|pouring|pumping|everywhere)\b", r"\bhaemorrhag",
                     r"\bhemorrhag", r"\bdeep (cut|wound|gash|laceration)\b", r"\bgash\b", r"\blaceration\b",
                     r"\btourniquet\b", r"\bstab(bed|bing)? (wound)?\b", r"\bamputat", r"\bsevered\b",
                     r"\bcut (off|open)\b", r"\bwound\b.*\b(won'?t|not) stop\b", r"\bimpaled\b",
                     r"\bembedded object\b"],
        "exclude": [r"\bbleed(ing)? (the )?(brake|brakes|radiator|lines?|valve|air|system|injector|fuel)\b",
                    r"\b(brake|radiator|hydraulic|fuel) .*\bbleed", r"\bcolou?rs? bleed", r"\bink\b",
                    r"\bsevered (rope|line|cable|power)\b"],
        "urgent": True,
        "recognise": ["Blood spurting or flowing steadily, soaking through dressings, or pooling.",
                      "Pale, cold, sweaty skin, fast breathing or confusion mean serious blood loss (shock)."],
        "steps": [
            "Protect yourself if you can (gloves or a plastic bag over your hand), but do not delay.",
            CALL,
            "Press hard directly on the wound with a pad or cloth, or your hand. Keep steady, firm pressure on it. "
            "Have the casualty lie down.",
            "If blood soaks through, do not lift the pad off: put another pad on top and press harder.",
            "Bandage the pad firmly in place. Check fingers or toes below it stay warm and pink.",
            "Life-threatening bleeding from an arm or leg that direct pressure does not control: apply a tourniquet "
            "(a commercial one, or a broad band at least 5 cm wide) high on the limb above the wound, tighten until "
            "the bleeding stops, and write the time it went on. Do not loosen it; only a doctor or paramedic removes it.",
            "Object stuck in the wound: leave it in. Press around it, pad on both sides to hold it still, and bandage "
            "over the pads.",
            "Amputated part: wrap it in clean damp gauze, seal in a plastic bag, and put that bag in cold water with "
            "ice. Do not put the part directly on ice. Send it with the casualty.",
            "Keep them warm and still, and treat for shock until help arrives. Nothing to eat or drink.",
        ],
        "dont": ["Do not put plant juice, sap, ash, dirt, cobwebs, flour, sugar, tobacco or any other home remedy "
                 "in a wound.",
                 "Do not remove an embedded object.",
                 "Do not use a thin cord, wire or rope as a tourniquet, and do not loosen a tourniquet to 'let blood "
                 "through'.",
                 "Do not try to stitch or close a deep wound yourself in an emergency."],
        "contradicts": [r"\bcact(us|i)\b", r"\b(juice|sap|latex)\b.*\b(wound|cut|bleed)", r"\b(wound|cut|bleed).*\b(juice|sap)\b",
                        r"\b(ash|ashes|soot|dung|manure|cobwebs?|spider ?webs?|tobacco|coffee grounds?|flour|"
                        r"sugar|pepper|mud|clay|leaves|moss)\b.*\b(wound|cut|bleed)",
                        r"\b(wound|cut|bleed)\w*\b.*\b(ash|ashes|soot|dung|manure|cobwebs?|spider ?webs?|tobacco|"
                        r"coffee grounds?|flour|pepper|mud|clay|moss)\b",
                        r"\bloosen\b.*\btourniquet\b", r"\btourniquet\b.*\bloosen", r"\bremove\b.*\b(impaled|"
                        r"embedded|stuck) object", r"\b(pull|take) (the )?(knife|object|stick|glass) out\b",
                        r"\bcircumcis", r"\bcauteri[sz]", r"\bsew\b|\bstitch the\b|\bsuture the\b",
                        r"\bhot (iron|knife|metal)\b"],
        "basis": "ANZCOR Guideline 9.1.1 (Principles for the control of bleeding for first aiders).",
        "verify": ["Tourniquet band width of at least 5 cm is the commonly taught minimum [VERIFY against the current "
                   "ANZCOR 9.1.1 text]."],
    },
    {
        "id": "snake-bite",
        "title": "Snake bite",
        "triggers": [r"\bsnake ?bite", r"\bbitten by (a |an )?(\w+ )?snake\b", r"\bsnake\b.*\bbit(e|ten)?\b",
                     r"\bbit(e|ten)?\b.*\bsnake\b", r"\b(brown|tiger|black|copperhead|death adder|taipan|red[- ]bellied)"
                     r" snake\b", r"\bpressure immobili[sz]ation\b", r"\bvenom(ous)? (bite)?\b.*\bsnake\b",
                     r"\bsnake\b.*\bvenom", r"\bantivenom\b", r"\badder\b.*\bbit"],
        "exclude": [r"\bsnake (plant|oil|game|eyes?|wire|cam|camera|drain)\b"],
        "urgent": True,
        "recognise": ["Any suspected snake bite in Australia is treated as venomous. Bites are often painless and "
                      "may leave only scratches or no visible mark.",
                      "Later signs: headache, nausea or vomiting, abdominal pain, drooping eyelids, double vision, "
                      "slurred speech, weakness, bleeding from the bite or gums, collapse."],
        "steps": [
            CALL,
            "Keep the person still and calm, lying down. Do not let them walk. Bring transport to them.",
            "Apply a pressure immobilisation bandage straight away: a broad elastic roller bandage (10 to 15 cm wide) "
            "firmly over the bite site first.",
            "Then with a second bandage, start at the fingers or toes of the bitten limb and bandage up the whole "
            "limb, over clothing if needed, as firmly as for a sprained ankle. You should not easily slide a finger "
            "under it, but fingers or toes must stay pink.",
            "Mark the bite site on the bandage with a pen if you can.",
            "Splint the limb (a rigid stick, rolled newspaper or a sling for an arm) so it cannot bend, and keep it "
            "still.",
            "Write down the time of the bite and the time the bandage went on. Leave the bandage on until hospital.",
            "If they become unresponsive and stop breathing normally, start DRSABCD and CPR.",
            "Bite on the head, neck or body: apply firm direct pressure over the bite if you can, without restricting "
            "breathing, and keep the person completely still.",
        ],
        "dont": ["Do not wash the bite: venom on the skin can be swabbed at hospital to choose the antivenom.",
                 "Do not cut, suck or squeeze the bite.",
                 "Do not use a tourniquet (an arterial band) for snake bite.",
                 "Do not try to catch, kill or identify the snake: treatment does not depend on it and people are "
                 "bitten doing it.",
                 "Do not remove the bandage and splint once on.",
                 "Do not apply ice or heat, and give no alcohol."],
        "contradicts": [r"\b(suck|suction|cut|incis|slash|lance)\w*\b.*\b(bite|venom|wound|fang)",
                        r"\b(bite|fang|wound)\w*\b.*\b(suck|suction|incis)\w*", r"\btourniquet\b",
                        r"\bconstricting band\b", r"\b(wash|clean|scrub|rinse)\w*\b.*\bbite\b",
                        r"\bbite\b.*\b(wash|clean|scrub|rinse)\w*\b", r"\b(ice|cold pack|cold compress)\b",
                        r"\b(catch|kill|capture)\w*\b.*\bsnake\b", r"\bdetermine whether\b.*\bpoisonous\b",
                        r"\bpoisonous or (non|not)", r"\bnonpoisonous\b", r"\bpoisonous snakes?\b", r"\bnon-?venomous\b.*\bbite\b",
                        r"\bpotassium permanganate\b", r"\belectric shock\b", r"\bsnakebite kit\b",
                        r"\bsnake ?stone\b", r"\bblack stone\b", r"\bbelow the level of the heart\b",
                        r"\bwalk\b.*\b(hospital|help|out)\b"],
        "basis": "ANZCOR Guideline 9.4.1 (Envenomation: pressure immobilisation technique); Australian Venom "
                 "Research Unit (University of Melbourne) first aid advice; healthdirect.",
        "verify": ["A 2023 case report raised harm from prolonged pressure bandaging; ANZCOR still recommends it "
                   "[VERIFY the current ANZCOR 9.4.1 text before each release]."],
    },
    {
        "id": "funnel-web",
        "title": "Funnel-web spider, blue-ringed octopus or cone shell",
        "triggers": [r"\bfunnel[- ]?web\b", r"\bmouse spider\b", r"\bblue[- ]ring(ed)? octopus\b",
                     r"\bcone (shell|snail)\b", r"\bspider ?bite\b.*\b(sydney|big black|aggressive|large black)\b",
                     r"\b(big|large) black spider\b"],
        "exclude": [],
        "urgent": True,
        "recognise": ["Funnel-web: large black spider, severe pain at the bite, then tingling around the mouth, "
                      "sweating, drooling, muscle twitching, vomiting, breathing difficulty. Symptoms can start "
                      "within 10 to 20 minutes.",
                      "Blue-ringed octopus and cone shell: often a painless bite or sting, then numbness of the lips "
                      "and tongue, weakness and paralysis; breathing can stop while the person is still awake."],
        "steps": [
            CALL,
            "Apply a pressure immobilisation bandage exactly as for a snake bite: a broad elastic bandage firmly over "
            "the bite, then bandage the whole limb from fingers or toes upward, and splint it.",
            "Keep the person lying still. Note the time of the bite and the time the bandage went on.",
            "Blue-ringed octopus or cone shell: be ready to give rescue breaths for a long time. A paralysed person "
            "may be conscious and able to hear you even though they cannot breathe or move. Keep talking to them.",
            "If they stop breathing normally, start DRSABCD and CPR.",
        ],
        "dont": ["Do not wash, cut or suck the bite.", "Do not use a tourniquet.",
                 "Do not remove the bandage once on."],
        "contradicts": [r"\b(suck|cut|incis)\w*\b.*\b(bite|venom|wound)", r"\btourniquet\b",
                        r"\b(ice|cold pack)\b", r"\b(wash|clean)\w*\b.*\bbite\b"],
        "basis": "ANZCOR Guideline 9.4.1 (pressure immobilisation technique, which ANZCOR applies to funnel-web "
                 "spider, blue-ringed octopus and cone shell envenomation).",
        "verify": [],
    },
    {
        "id": "spider-other",
        "title": "Redback and other spider bites",
        "triggers": [r"\bredback\b", r"\bred[- ]back\b", r"\bwhite[- ]tail(ed)?\b", r"\bhuntsman\b",
                     r"\bspider ?bite\b", r"\bbitten by (a )?spider\b", r"\bspider\b.*\bbit(e|ten)?\b",
                     r"\bblack widow\b"],
        "exclude": [r"\bfunnel", r"\bmouse spider\b"],
        "urgent": False,
        "recognise": ["Redback: increasing local pain over an hour or more, then sweating at the bite, and pain that "
                      "can spread to the limb, chest or abdomen.",
                      "If you do not know the spider and it was large and black, treat it as a funnel-web "
                      "(pressure immobilisation bandage, call 000)."],
        "steps": [
            "Redback: apply a cold pack or ice wrapped in a cloth to the bite for pain. Do not bandage.",
            "Seek medical care if pain is severe or spreading, or there is sweating, vomiting or weakness. "
            "Call 000 for a child, or if the person is very unwell.",
            "Other spiders (huntsman, white-tail, wolf spider and the like): wash the bite with soap and water, "
            "apply a cold pack, and watch for infection.",
            "Watch any bite victim for an allergic reaction (see the Anaphylaxis card).",
        ],
        "dont": ["Do not apply a pressure bandage for a redback bite: it can make the pain worse.",
                 "Do not cut or suck the bite."],
        "contradicts": [r"\b(suck|cut|incis)\w*\b.*\b(bite|venom)", r"\btourniquet\b",
                        r"\bblack widow\b.*\b(scorpion|tarantula)", r"\btarantula\b"],
        "basis": "ANZCOR Guideline 9.4.1 (envenomation; redback is managed without pressure immobilisation); "
                 "Australian Venom Research Unit.",
        "verify": [],
    },
    {
        "id": "jellyfish",
        "title": "Jellyfish and marine stings",
        "triggers": [r"\bjelly ?fish\b", r"\bbox jelly", r"\birukandji\b", r"\bbluebottle\b", r"\bblue bottle\b",
                     r"\bportuguese man[- ]o[f'-]? ?war\b", r"\bstinger\b", r"\bmarine sting", r"\bstonefish\b",
                     r"\bstingray\b", r"\bsea urchin\b", r"\bcatfish\b.*\bsting", r"\bstung\b.*\b(sea|ocean|beach|"
                     r"water|swimming)\b", r"\b(sea|ocean|beach|swimming)\b.*\bstung\b"],
        "exclude": [],
        "urgent": True,
        "recognise": ["Tropical waters (north of about Bundaberg on the east coast, to Exmouth in the west) "
                      "[VERIFY the boundary]: box jellyfish cause immediate severe pain and whip-like marks; Irukandji "
                      "cause a mild sting then, 5 to 40 minutes later, severe back pain, cramps, sweating, vomiting.",
                      "Bluebottle (blue tentacles, blue float): stinging pain and a red line, rarely dangerous."],
        "steps": [
            "Get the person out of the water. Restrain them gently if they are thrashing.",
            "Tropical waters, or any sting where the jellyfish is unknown and the person is very unwell: call 000 "
            "and start DRSABCD if needed.",
            "Tropical waters: pour vinegar over the stung area for at least 30 seconds to stop undischarged "
            "stinging cells firing, then pick off any remaining tentacles. If there is no vinegar, rinse with "
            "seawater and pick off tentacles.",
            "Bluebottle (non-tropical): pick off tentacles (fingers are fine, the skin there is thick), rinse with "
            "seawater, then put the area in hot water as hot as the rescuer can comfortably tolerate for 20 minutes, "
            "or under a hot shower. If no hot water, use a cold pack.",
            "Stonefish, stingray, catfish or sea urchin spine: hot water immersion (comfortably hot, not "
            "scalding) for pain; do not remove a spine stuck in the chest or abdomen; seek medical care. Call 000 "
            "for a stingray wound to the chest or abdomen.",
        ],
        "dont": ["Do not use vinegar on bluebottle stings: it can make them worse.",
                 "Do not rub the area or rinse with fresh water.", "Do not urinate on a sting.",
                 "Do not apply a pressure immobilisation bandage to a jellyfish sting."],
        "contradicts": [r"\burin(e|ate)\b", r"\b(meat tenderi[sz]er|baking soda|methylated spirits?|alcohol)\b",
                        r"\bfresh ?water\b.*\b(sting|rinse)", r"\brub\b.*\b(sand|sting)",
                        r"\bpressure (immobili[sz]ation )?bandage\b"],
        "basis": "ANZCOR Guideline 9.4.5 (Envenomation: jellyfish stings in tropical Australia) and 9.4.6 "
                 "(non-tropical), Surf Life Saving Australia.",
        "verify": ["ANZCOR guideline numbers 9.4.5 and 9.4.6 for the jellyfish guidelines [VERIFY].",
                   "Tropical boundary used by ANZCOR [VERIFY]."],
    },
    {
        "id": "anaphylaxis",
        "title": "Anaphylaxis (severe allergic reaction)",
        "triggers": [r"\banaphyla", r"\bepi ?pen\b", r"\banapen\b", r"\badrenaline (auto)?[- ]?injector\b",
                     r"\ballergic reaction\b", r"\bsevere allerg", r"\bthroat (is )?(swelling|closing|tight)\b",
                     r"\btongue (is )?swell", r"\bswollen (tongue|throat|lips?|face)\b", r"\bbee sting\b",
                     r"\bwasp sting\b", r"\bant sting\b", r"\bnut allerg", r"\bpeanut\b.*\b(reaction|allerg)",
                     r"\bstung by (a )?(bee|wasp|hornet|jack jumper|bull ant)\b", r"\bjack jumper\b"],
        "exclude": [r"\bhay ?fever\b", r"\bpollen count\b"],
        "urgent": True,
        "recognise": ["Any one of: difficult or noisy breathing; swelling of the tongue; swelling or tightness in the "
                      "throat; wheeze or persistent cough; difficulty talking or a hoarse voice; persistent dizziness "
                      "or collapse; a young child pale and floppy.",
                      "Often after a sting, food or medicine, with hives or swelling of the face, lips or eyes. "
                      "Abdominal pain and vomiting are signs of anaphylaxis after an insect bite or sting."],
        "steps": [
            "Lay the person flat. Do not let them stand or walk. If breathing is hard, let them sit with legs out "
            "straight.",
            "Give an adrenaline autoinjector (EpiPen or Anapen) into the outer middle of the thigh, through "
            "clothing if needed. Use their own, or a general-use one from a first aid kit.",
            CALL + " Say 'anaphylaxis'.",
            "Phone their family or emergency contact.",
            "If there is no response after 5 minutes, give a further adrenaline dose if another autoinjector is "
            "available.",
            "Bee sting: flick or scrape the sting out quickly. Tick: see the Tick card (kill it in place, do not "
            "pull it out).",
            "If unsure whether it is asthma or anaphylaxis, give the adrenaline autoinjector first, then the asthma "
            "reliever.",
            "If they stop breathing normally, start CPR.",
        ],
        "dont": ["Do not let them stand up or walk, even if they seem to recover.",
                 "Do not wait to see whether antihistamine tablets work: they do not treat anaphylaxis.",
                 "Do not hold back adrenaline because you are unsure: when in doubt, give it."],
        "contradicts": [r"\bantihistamine\b.*\b(first|instead|enough)\b", r"\bwalk\b.*\b(around|it off)\b",
                        r"\bsqueez\w*\b.*\bsting\b", r"\b(induce|make) (them )?vomit"],
        "basis": "ANZCOR Guideline 9.2.7 (First aid management of anaphylaxis); ASCIA Action Plan for Anaphylaxis.",
        "verify": [],
    },
    {
        "id": "asthma",
        "title": "Asthma attack",
        "triggers": [r"\basthma\b", r"\binhaler\b", r"\bpuffer\b", r"\bventolin\b", r"\bsalbutamol\b",
                     r"\bwheez", r"\bcan'?t (catch (my|their|his|her) )?breath\b", r"\bshort(ness)? of breath\b",
                     r"\bbreathless\b"],
        "exclude": [],
        "urgent": False,
        "recognise": ["Wheeze, cough, tight chest, short of breath, difficulty speaking in full sentences.",
                      "Severe: cannot speak, blue lips, sucking in of the throat or ribs, drowsy or confused, or "
                      "the reliever is not helping. Call 000 at once."],
        "steps": [
            "Sit the person upright and stay with them. Be calm and reassuring.",
            "Give 4 separate puffs of blue or grey reliever (salbutamol), through a spacer if there is one: shake, "
            "1 puff into the spacer, 4 breaths from the spacer; repeat until 4 puffs are taken. (Bricanyl: 2 "
            "inhalations instead.)",
            "Wait 4 minutes.",
            "If there is no improvement, give 4 more separate puffs as above.",
            "If there is still no improvement, " + CALL + " Keep giving 4 separate puffs every 4 minutes until "
            "the ambulance arrives.",
            "If they have a known severe allergy and suddenly have breathing difficulty, give an adrenaline "
            "autoinjector first (see Anaphylaxis), then the reliever.",
        ],
        "dont": ["Do not lie them down.", "Do not leave them alone.",
                 "Do not wait for symptoms to become severe before calling 000 if the reliever is not working."],
        "contradicts": [r"\bpaper bag\b", r"\bcoffee\b.*\basthma\b", r"\bcaffeine\b.*\basthma\b"],
        "basis": "ANZCOR Guideline 9.2.5 (First aid for asthma); National Asthma Council Australia asthma first "
                 "aid (4 x 4 x 4).",
        "verify": [],
    },
    {
        "id": "choking",
        "title": "Choking",
        "triggers": [r"\bchok(e|es|ed|ing)\b", r"\bsomething stuck in (my|his|her|their) throat\b",
                     r"\bairway (is )?(blocked|obstruct)", r"\bheimlich\b", r"\bback blows?\b",
                     r"\bswallowed\b.*\b(can'?t breathe|stuck)\b"],
        "exclude": [r"\bchoke (valve|cable|lever|plate|tube)\b", r"\bchoke on (the )?(carb|engine|chainsaw|mower)",
                    r"\b(carb|carburettor|carburetor|engine|chainsaw|mower|motor)\b"],
        "urgent": True,
        "recognise": ["Effective cough: they can cough, speak or breathe. Ineffective: cannot cough, speak or "
                      "breathe, silent, clutching the throat, going blue."],
        "steps": [
            "If they can cough effectively, encourage them to keep coughing and stay with them. Call 000 if it does "
            "not clear.",
            "If the cough is not effective: " + CALL,
            "Give up to 5 back blows: lean them forward, strike firmly between the shoulder blades with the heel of "
            "your hand. Check after each blow whether it has cleared.",
            "If not cleared, give up to 5 chest thrusts: stand behind, one hand flat on the lower half of the "
            "breastbone with the other on top, and give sharp inward and upward thrusts. Check after each one.",
            "Keep alternating 5 back blows and 5 chest thrusts until it clears or help arrives.",
            "Baby under 1: lay the baby head-down along your forearm or thigh, supporting the head, for back blows; "
            "then turn them face-up, head lower, and give chest thrusts with two fingers on the breastbone.",
            "If they become unresponsive: start CPR. Look in the mouth before breaths and remove any object you can "
            "see.",
        ],
        "dont": ["Do not do blind finger sweeps of the mouth.",
                 "Do not hold a child upside down by the ankles and shake them.",
                 "Do not give water or food to wash it down.",
                 "Do not use abdominal thrusts (the Heimlich manoeuvre): ANZCOR advises against them because of "
                 "the risk of internal injury, and teaches chest thrusts instead."],
        "contradicts": [r"\bblind finger sweep", r"\bupside down\b.*\bshak", r"\bdrink (some )?water\b",
                        r"\babdominal thrusts?\b(?!.*\b(not|never|against|instead)\b)", r"\bheimlich\b(?!.*\b(not|"
                        r"never|against|instead)\b)"],
        "basis": "ANZCOR Guideline 4 (Airway, including foreign body airway obstruction); St John Ambulance "
                 "Australia choking fact sheet.",
        "verify": [],
    },
    {
        "id": "burns",
        "title": "Burns and scalds",
        "triggers": [r"\bburn(s|ed|t)?\b", r"\bscald", r"\bblister(s|ed)?\b.*\b(fire|hot|stove|kettle|sun)\b",
                     r"\bchemical burn\b", r"\belectrical burn\b", r"\bset (himself|herself|themselves) on fire\b",
                     r"\bclothes (are )?on fire\b"],
        "exclude": [r"\bburn(ing|ed|t)? (a |an |the |my )?(cd|dvd|iso|disc|disk|image|usb|rom|firmware|bootloader|"
                    r"\w+\.(iso|img))\b", r"\b(iso|img|usb stick|flash drive|sd card)\b",
                    r"\bburn[- ]?in\b",
                    r"\bburn(ing)? (calories|fat|wood|fuel|rubbish|time|money|bridges)\b",
                    r"\bburn ban\b", r"\bburn[- ]?off\b", r"\bcontrolled burn\b", r"\bfuel burn\b",
                    r"\bbushfire\b(?!.*\b(skin|hand|arm|leg|face|injur))", r"\bburn rate\b",
                    r"\b(wood|fire|candle|stove|gas)\b.*\bburn(s|ing)? (longer|well|hot|clean)"],
        "urgent": False,
        "recognise": ["Call 000 for burns to the face, hands, feet, genitals or airway; burns larger than the "
                      "casualty's palm; deep burns (white, charred or painless); electrical and chemical burns; any "
                      "burn to a child or older person that blisters [VERIFY size threshold]; any breathing "
                      "difficulty after smoke or heat."],
        "steps": [
            "Stop the burning: Stop, Drop, Cover face, Roll if clothes are alight. Remove the person from the "
            "heat source. Electrical: turn off the power first and do not touch them until it is off.",
            "Cool the burn under cool running water for 20 minutes. This helps up to 3 hours after the burn.",
            "Remove rings, watches and clothing from the area unless stuck to the skin.",
            "Chemical burn: brush off dry powder, then flush with running water for at least 20 minutes, "
            "removing contaminated clothing. Eyes: flush with water for at least 20 minutes from the inside corner "
            "outwards. " + POISONS,
            "Cover with a loose, non-stick dressing or clean cling wrap laid lengthways (not wrapped around a limb).",
            "Keep the rest of the person warm: cooling large burns can cause hypothermia, especially in children.",
            "Call 000 or seek medical care as above. Give paracetamol for pain if they can swallow and are not "
            "allergic.",
        ],
        "dont": ["Do not use ice, iced water, butter, oil, toothpaste, egg white, flour, honey or creams on a fresh "
                 "burn.",
                 "Do not burst blisters.", "Do not pull off clothing stuck to the burn.",
                 "Do not use fluffy cotton wool or adhesive dressings on the burn."],
        "contradicts": [r"\b(ice|iced water|butter|grease|lard|oil|toothpaste|egg|honey|flour|mustard|vinegar|"
                        r"soy sauce|potato)\b.*\bburn", r"\bburn\w*\b.*\b(ice|butter|grease|lard|toothpaste|egg|"
                        r"honey|flour|mustard)\b", r"\b(burst|pop|break|drain)\w*\b.*\bblisters?\b",
                        r"\b(cool|run|rinse)\w*\b.*\b(2|3|5|10)\s*min(ute)?s?\b"],
        "basis": "ANZCOR Guideline 9.1.3 (Burns); Australian and New Zealand Burn Association first aid "
                 "(20 minutes of cool running water, up to 3 hours after injury).",
        "verify": ["Exact size and age thresholds for calling 000 [VERIFY against ANZCOR 9.1.3]."],
    },
    {
        "id": "heat",
        "title": "Heat stroke and heat exhaustion",
        "triggers": [r"\bheat ?stroke\b", r"\bheat exhaustion\b", r"\bsun ?stroke\b", r"\boverheat(ed|ing)\b.*"
                     r"\b(person|child|he|she|they|i|body)\b", r"\bheat (illness|cramps?)\b", r"\bhyperthermi",
                     r"\btoo hot\b.*\b(confused|collapsed|vomit|dizzy)", r"\bheat ?wave\b.*\b(sick|unwell|elderly)"],
        "exclude": [r"\b(engine|car|motor|laptop|computer|phone|battery|cpu|gpu|inverter|charger)\b"],
        "urgent": True,
        "recognise": ["Heat exhaustion: heavy sweating, pale, dizzy, headache, nausea, cramps, weak, still alert.",
                      "Heat stroke (life-threatening): confused, slurred speech, strange behaviour, collapse or "
                      "seizure; hot skin which may be dry or still sweating; body temperature over 40 °C."],
        "steps": [
            "Heat stroke: " + CALL,
            "Move the person to a cool, shaded place. Remove excess clothing.",
            "Heat stroke: cool them as fast as possible. Best: immerse the body up to the neck in cold or iced "
            "water. Otherwise wet them all over with cool water and fan them continuously, and put cold packs or "
            "ice wrapped in cloth in the armpits, groin and neck.",
            "If fully conscious and able to swallow, give cool water to sip. Not if confused or vomiting.",
            "If unresponsive, place in the recovery position; if not breathing normally, start CPR.",
            "Heat exhaustion: rest lying down in the cool with legs raised, sip cool water or an electrolyte "
            "drink, sponge with cool water. Seek medical care if not better within 30 minutes [VERIFY time], or "
            "at once if they become confused.",
        ],
        "dont": ["Do not give fluids to someone who is confused, drowsy or vomiting.",
                 "Do not give paracetamol or aspirin to lower the temperature in heat stroke: they do not work for "
                 "it.",
                 "Do not delay cooling to wait for an ambulance."],
        "contradicts": [r"\b(salt tablets?)\b", r"\b(paracetamol|aspirin|acetaminophen|ibuprofen)\b.*\b(heat ?stroke|"
                        r"temperature)\b", r"\balcohol\b.*\b(rub|sponge)"],
        "basis": "ANZCOR Guideline 9.3.4 (Heat-induced illness: hyperthermia).",
        "verify": ["Time after which heat exhaustion that has not improved needs medical care [VERIFY]."],
    },
    {
        "id": "hypothermia",
        "title": "Hypothermia (too cold)",
        "triggers": [r"\bhypotherm", r"\bexposure\b.*\bcold\b", r"\b(freezing|very) cold\b.*\b(shiver|confused|"
                     r"drowsy|stopped shivering)", r"\bshivering\b", r"\bstopped shivering\b",
                     r"\bcold water immersion\b", r"\bfell (in|into) (cold|icy) water\b", r"\bfrostbite\b",
                     r"\bfrost ?nip\b", r"\bwarm (someone|a person|him|her|them) up\b"],
        "exclude": [r"\bcold (brew|frame|storage|chisel|room|snap forecast)\b"],
        "urgent": True,
        "recognise": ["Shivering, pale cold skin, clumsiness, slurred speech, confusion or apathy. Stopping "
                      "shivering while still cold, drowsiness or a slow pulse mean it is getting worse.",
                      "Body temperature below 35 °C."],
        "steps": [
            "Severe signs (confused, drowsy, stopped shivering, unresponsive): " + CALL,
            "Handle them gently and keep them lying flat if they are drowsy. Rough handling can trigger a cardiac "
            "arrest in severe hypothermia.",
            "Get them out of the wind, rain and cold, and off the cold ground (insulate underneath).",
            "Replace wet clothing with dry, or cover over the top if you cannot change it without exposure. "
            "Wrap in blankets, a sleeping bag or a space blanket, covering the head and neck.",
            "Warm them gradually: warm room, body-to-body contact, warm (not hot) packs wrapped in cloth to the "
            "neck, armpits and groin.",
            "If fully alert and able to swallow, give warm sweet drinks. No alcohol, no caffeine.",
            "If unresponsive and not breathing normally, start CPR. Keep going: hypothermic people have recovered "
            "after long resuscitation.",
            "Frostbite: warm the part only if it will not refreeze, in warm (not hot) water about 40 °C for 20 to "
            "30 minutes [VERIFY temperature]. Do not rub it. Protect blisters.",
        ],
        "dont": ["Do not rub or massage the limbs.", "Do not give alcohol.",
                 "Do not put them in a hot bath or shower or apply direct heat (hot water bottles on bare skin, "
                 "heaters, fire).",
                 "Do not let a moderately or severely hypothermic person walk or exercise to warm up."],
        "contradicts": [r"\b(rub|massage)\w*\b.*\b(limb|arm|leg|skin|snow|frostbit)", r"\brub\w*\b.*\bsnow\b",
                        r"\balcohol\b|\bwhisk(e)?y\b|\bbrandy\b|\brum\b", r"\bhot (bath|shower)\b",
                        r"\bexercise\b.*\bwarm\b"],
        "basis": "ANZCOR Guideline 9.3.3 (Hypothermia) and 9.3.2 (Cold injuries) [VERIFY numbering].",
        "verify": ["Frostbite rewarming water temperature (37 to 40 °C) [VERIFY].",
                   "Guideline numbering for cold injury [VERIFY]."],
    },
    {
        "id": "fracture",
        "title": "Broken bones, sprains and dislocations",
        "triggers": [r"\bbroken (arm|leg|bone|wrist|ankle|collarbone|rib|hip|finger|toe|neck|back)\b", r"\bfractur",
                     r"\b(arm|leg|bone|wrist|ankle|collarbone|rib|hip|finger|toe)s? (is |are |might be |may be )?"
                     r"(broken|busted|snapped)\b",
                     r"\bsplint\b", r"\bdislocat", r"\bsprain(ed)?\b", r"\bstrain(ed)? (ankle|wrist|knee|muscle)\b",
                     r"\bsling\b.*\barm\b", r"\bbone (is )?(sticking|poking) out\b", r"\bbroke (my|his|her|their) "],
        "exclude": [r"\bsplint(ed)? (wood|timber|board)\b"],
        "urgent": False,
        "recognise": ["Pain, swelling, deformity, not able to use or bear weight on the part, grating, bone "
                      "through the skin (open fracture)."],
        "steps": [
            "DRSABCD first. Control any bleeding. Call 000 for a suspected broken thigh, pelvis, neck or back, an "
            "open fracture, or a limb that is cold, white or numb below the injury.",
            "Keep the injured part still in the position found, supported with padding.",
            "Open fracture: cover the wound with a clean dressing, pad around any bone, and press gently around it, "
            "not on it.",
            "Immobilise: splint to the joints above and below the break with padding (a board, rolled newspaper, "
            "or the other leg), or put an arm in a sling. Tie firmly but not tightly.",
            "Check circulation below the injury every 15 minutes: colour, warmth, feeling. Loosen bandages if the "
            "part becomes pale, blue, cold or numb.",
            "Sprain or strain: Rest, Ice (a cold pack wrapped in cloth, 20 minutes every 2 hours for the first "
            "day), Compression bandage, Elevation. Seek medical care if it does not improve.",
            "Suspected neck or back injury: keep the head and neck still in line with the body; only move them to "
            "clear the airway or escape danger.",
        ],
        "dont": ["Do not try to straighten a broken bone or push a bone back in, or put back a dislocated joint.",
                 "Do not let them eat or drink (they may need surgery).",
                 "Do not move someone with a suspected neck or back injury unless there is immediate danger."],
        "contradicts": [r"\b(set|reduce|straighten|pull)\w*\b.*\b(bone|fracture|limb)\b",
                        r"\b(pop|put|push)\w*\b.*\b(back in|into place|joint)\b", r"\btraction\b"],
        "basis": "ANZCOR Guideline 9.1.2 (Principles for the management of fractures/dislocations) and 9.1.4 "
                 "(soft tissue injuries) [VERIFY numbering]; Guideline 9.1.6 (spinal injury).",
        "verify": ["Guideline numbering for fractures and soft tissue injury [VERIFY]."],
    },
    {
        "id": "shock",
        "title": "Shock (circulatory)",
        "triggers": [r"\b(in|into|going into) shock\b", r"\bsigns of shock\b", r"\btreat(ing)? (for )?shock\b",
                     r"\bcirculatory shock\b", r"\bhypovolaemi", r"\bhypovolemi"],
        "exclude": [r"\belectric(al)? shock\b", r"\bshock (absorber|cord|wave|collar)\b"],
        "urgent": True,
        "recognise": ["After injury, bleeding, burns or illness: pale, cold, clammy skin; fast weak pulse; fast "
                      "shallow breathing; thirst; anxiety, confusion, then drowsiness."],
        "steps": [
            CALL,
            "Treat the cause: stop bleeding, cool burns, give adrenaline for anaphylaxis.",
            "Lay them down flat on their back. Do not raise the legs: ANZCOR recommends lying flat without leg "
            "raising, as any benefit is brief.",
            "Keep them warm with a blanket over and under them, but do not overheat.",
            "Reassure them, loosen tight clothing, and keep checking breathing and response.",
            "If unresponsive and breathing, recovery position; if not breathing normally, CPR.",
        ],
        "dont": ["Do not give food or drink, even if thirsty; wet the lips if needed.",
                 "Do not leave them alone."],
        "contradicts": [r"\b(give|offer)\b.*\b(alcohol|brandy|whisk(e)?y)\b", r"\bhot (drink|tea|coffee)\b"],
        "basis": "ANZCOR Guideline 9.2.3 (Shock): supine position without leg raising (CoSTR 2015).",
        "verify": [],
    },
    {
        "id": "heart-attack",
        "title": "Chest pain or heart attack",
        "triggers": [r"\bheart attack\b", r"\bchest pain\b", r"\bpain in (my|his|her|their|the) chest\b",
                     r"\bangina\b", r"\bcardiac\b(?!.*arrest)", r"\bmyocardial\b", r"\bcrushing (pain|feeling)\b",
                     r"\bchest (is )?tight"],
        "exclude": [],
        "urgent": True,
        "recognise": ["Pain, pressure, heaviness or tightness in the chest, which may spread to the arm, neck, "
                      "jaw or back, lasting more than 10 minutes, or getting worse. May be with breathlessness, "
                      "nausea, sweating or dizziness. Women, older people and diabetics may have no chest pain."],
        "steps": [
            "Stop and rest: sit or lie them in the most comfortable position.",
            "If they have angina medicine (glyceryl trinitrate spray or tablet), they take one dose under the "
            "tongue. If pain is not easing within 5 minutes, or it is severe or getting worse: " + CALL,
            "If no known heart condition, and symptoms last more than 10 minutes or are severe: " + CALL,
            "Give 300 mg aspirin (one standard tablet), chewed, unless they are allergic to it, their doctor has "
            "told them not to, or they are already bleeding.",
            "Stay with them. If they become unresponsive and stop breathing normally, start CPR and send for an "
            "AED.",
        ],
        "dont": ["Do not let them walk around or drive themselves to hospital.",
                 "Do not wait to see if it goes away beyond 10 minutes."],
        "contradicts": [r"\bcough(ing)?\b.*\b(hard|cpr)\b", r"\bdrive (them|him|her|yourself)\b.*\bhospital\b"],
        "basis": "ANZCOR Guideline 9.2.1 (Recognition and first aid management of heart attack); Heart Foundation "
                 "warning signs action plan.",
        "verify": ["Aspirin 300 mg chewed is the ANZCOR first aid dose [VERIFY]."],
    },
    {
        "id": "stroke",
        "title": "Stroke (FAST)",
        "triggers": [r"\bstroke\b(?!.*\b(heat|sun|paddle|piston|engine|swim|brush|pen)\b)", r"\bface (is )?droop",
                     r"\bslurred speech\b", r"\bone side (of (the|his|her|their) body )?(is )?(weak|numb)",
                     r"\b\bmini[- ]stroke\b", r"\btia\b"],
        "exclude": [r"\bheat ?stroke\b", r"\bsun ?stroke\b", r"\b(two|four|2|4)[- ]stroke\b",
                    r"\bstroke (length|of the piston|engine|rate)\b", r"\b(paddle|swim(ming)?|brush|oar) stroke"],
        "urgent": True,
        "recognise": ["FAST: Face (has their mouth drooped?), Arms (can they lift both?), Speech (slurred, or "
                      "can't understand you?), Time (call 000 at once).",
                      "Also: sudden weakness or numbness on one side, sudden loss of vision, dizziness, severe "
                      "headache, confusion."],
        "steps": [
            CALL + " Say 'stroke'. Note the time the symptoms started, or when they were last seen well.",
            "Keep them comfortable and lying with the head and shoulders slightly raised; recovery position if "
            "drowsy.",
            "Reassure them. Stay with them and keep checking breathing.",
            "If not breathing normally, start CPR.",
        ],
        "dont": ["Do not give food, drink or medicines, including aspirin: swallowing may be affected, and some "
                 "strokes are bleeds.",
                 "Do not wait to see if symptoms go away: they can be a warning of a bigger stroke."],
        "contradicts": [r"\baspirin\b", r"\b(prick|bleed|needle)\w*\b.*\b(finger|ear)", r"\bsleep it off\b"],
        "basis": "ANZCOR Guideline 9.2.2 (Stroke); Stroke Foundation F.A.S.T.",
        "verify": [],
    },
    {
        "id": "seizure",
        "title": "Seizure (fit)",
        "triggers": [r"\bseizure", r"\bfitting\b", r"\b(having|had) a fit\b", r"\bconvuls", r"\bepilep",
                     r"\bfebrile (fit|convulsion|seizure)\b"],
        "exclude": [],
        "urgent": False,
        "recognise": ["Sudden stiffening, jerking of the limbs, loss of awareness, sometimes blue lips, "
                      "drooling or incontinence; confusion and sleepiness afterwards."],
        "steps": [
            "Note the time the seizure starts.",
            "Protect them from injury: move hard or sharp objects away, put something soft under the head.",
            "Do not restrain them. Stay with them.",
            "When the jerking stops, roll them into the recovery position and check breathing.",
            CALL_IF + " if the seizure lasts more than 5 minutes, another starts, it is their first seizure, they "
            "are injured, in water, pregnant or diabetic, or they do not wake up properly.",
            "Child with fever: remove excess clothing, do not cool in a bath; call 000 for the first febrile "
            "convulsion.",
        ],
        "dont": ["Do not put anything in their mouth, including your fingers. They will not swallow their tongue.",
                 "Do not hold them down.", "Do not give food or drink until fully awake."],
        "contradicts": [r"\b(put|place|insert|force)\w*\b.*\b(in|into|between)\b.*\b(mouth|teeth)\b",
                        r"\bswallow(ing)? (their|his|her) tongue\b", r"\b(hold|pin)\w*\b.*\bdown\b"],
        "basis": "ANZCOR Guideline 9.2.4 (Seizures) [VERIFY numbering]; Epilepsy Foundation Australia first aid.",
        "verify": ["Guideline numbering [VERIFY]."],
    },
    {
        "id": "low-sugar",
        "title": "Diabetes: low blood sugar (hypo)",
        "triggers": [r"\bhypo(glycaemi|glycemi)?\b", r"\blow blood sugar\b", r"\bdiabet\w*\b.*\b(confus|shak|faint|"
                     r"unwell|collapse|sweat|drowsy|emergency)", r"\binsulin\b.*\b(too much|overdose|reaction)\b"],
        "exclude": [r"\bhypothermi", r"\bhypotension\b"],
        "urgent": False,
        "recognise": ["A person with diabetes who is sweaty, shaky, pale, hungry, irritable, confused or "
                      "behaving oddly, or drowsy."],
        "steps": [
            "If conscious and able to swallow: give fast-acting sugar, about 15 g: half a can (about 150 to 200 mL) "
            "of regular (not diet) soft drink or juice, 6 or 7 jellybeans, or 3 teaspoons of sugar or honey.",
            "Wait 15 minutes. If they are not better, give the same again.",
            "When better, give a longer-acting carbohydrate (a sandwich, fruit, milk, or their next meal).",
            "If they are drowsy, cannot swallow safely, or are unresponsive: give nothing by mouth, place in the "
            "recovery position, and " + CALL,
            "If not breathing normally, start CPR.",
        ],
        "dont": ["Do not give anything by mouth to a drowsy or unresponsive person.",
                 "Do not give insulin."],
        "contradicts": [r"\b(give|inject)\w*\b.*\binsulin\b", r"\bdiet (soft drink|cola|coke)\b"],
        "basis": "ANZCOR Guideline 9.2.9 (First aid management of a diabetic emergency) [VERIFY numbering]; "
                 "Diabetes Australia.",
        "verify": ["Guideline numbering [VERIFY]."],
    },
    {
        "id": "poisoning",
        "title": "Poisoning and overdose",
        "triggers": [r"\bpoison(ed|ing)?\b", r"\boverdose\b", r"\bswallowed\b.*\b(bleach|chemical|tablets?|pills?|"
                     r"battery|batteries|kerosene|petrol|cleaner|mushroom|medicine|button battery)\b",
                     r"\bate\b.*\b(mushroom|berries|toadstool|tablets|pills)\b", r"\bdrank\b.*\b(bleach|petrol|"
                     r"kerosene|chemical|cleaner)\b", r"\bcarbon monoxide\b", r"\bbutton batter", r"\bpoisons "
                     r"information\b"],
        "exclude": [r"\bfood poisoning\b(?!.*\b(collapse|unconscious|blood))", r"\bpoison ivy\b",
                    r"\b(battery|batteries) (bank|backup|capacity|charger)\b"],
        "urgent": True,
        "recognise": ["Swallowed, inhaled, injected or skin contact with a medicine, chemical, plant, mushroom or "
                      "gas. Signs may be delayed, so act on the exposure, not on symptoms."],
        "steps": [
            "If unresponsive, having a seizure, having trouble breathing, or a button battery was swallowed: " + CALL,
            "Otherwise: " + POISONS + " Have the container or plant with you when you call.",
            "Gas or fumes (including carbon monoxide from a generator or heater indoors): get them into fresh air "
            "without putting yourself at risk.",
            "On the skin: remove contaminated clothing and wash the skin with lots of running water. In the eye: "
            "flush with running water for 20 minutes.",
            "Swallowed: wipe out or rinse the mouth with water. Small sips of water only if the Poisons Centre "
            "advises.",
            "Unresponsive and breathing: recovery position. Not breathing normally: CPR (use a face shield if the "
            "poison is on their mouth).",
        ],
        "dont": ["Do not make them vomit.", "Do not give milk, salt water, oil or anything else unless the Poisons "
                 "Information Centre or a doctor tells you to.",
                 "Do not wait for symptoms after a button battery is swallowed: it can burn through the oesophagus "
                 "in 2 hours."],
        "contradicts": [r"\b(induce|make\w*|cause)\b.*\bvomit", r"\bsyrup of ipecac\b|\bipecac\b",
                        r"\bsalt water\b.*\b(drink|vomit)", r"\b(drink|give)\b.*\bmilk\b",
                        r"\bactivated charcoal\b", r"\bfinger down\b.*\bthroat\b"],
        "basis": "ANZCOR Guideline 9.5.1 (Poisoning) [VERIFY numbering]; Poisons Information Centre (13 11 26); "
                 "Australian button battery safety standard information.",
        "verify": ["Guideline numbering [VERIFY]."],
    },
    {
        "id": "drowning",
        "title": "Drowning",
        "triggers": [r"\bdrown", r"\bpulled (out of|from) the (water|pool|river|dam|surf|sea|creek|lake)\b", r"\bnear[- ]drowning\b",
                     r"\b(found|was) (face down )?in the (pool|water|river|dam)\b"],
        "exclude": [],
        "urgent": True,
        "recognise": ["Pulled from the water unresponsive, or coughing, breathless, confused or vomiting."],
        "steps": [
            "Do not get into the water unless you are trained and it is safe. Reach with a pole or rope, or throw "
            "something that floats.",
            CALL,
            "Once out, DRSABCD. If unresponsive, roll them onto their side to drain the airway, then onto their back.",
            "If not breathing normally, start CPR. Rescue breaths are especially important after drowning.",
            "Expect vomiting: roll them onto their side to clear it, then continue.",
            "Anyone pulled from the water who coughed, was breathless or was unresponsive needs hospital checks, "
            "even if they seem fine.",
            "Keep them warm.",
        ],
        "dont": ["Do not try to drain water from the lungs by pressing on the abdomen or holding them upside down.",
                 "Do not delay CPR to remove water."],
        "contradicts": [r"\b(press|push|squeez)\w*\b.*\b(abdomen|stomach|belly)\b.*\bwater\b",
                        r"\bupside down\b", r"\bdrain\w*\b.*\blungs\b"],
        "basis": "ANZCOR Guideline 9.3.2 (Resuscitation of the drowning victim) [VERIFY numbering]; Royal Life "
                 "Saving Australia.",
        "verify": ["Guideline numbering [VERIFY]."],
    },
    {
        "id": "head-injury",
        "title": "Head injury and concussion",
        "triggers": [r"\bhead (injury|wound|knock|knocked)\b", r"\bhit (my|his|her|their) head\b", r"\bconcuss",
                     r"\bknocked out\b", r"\bblow to the head\b", r"\bfell\b.*\bhead\b"],
        "exclude": [],
        "urgent": False,
        "recognise": ["Call 000 if they were knocked out (even briefly), have a seizure, vomit more than once, "
                      "have a severe or worsening headache, confusion, unequal pupils, weakness, clear fluid from the "
                      "nose or ears, or are on blood thinners or over 65 [VERIFY age]."],
        "steps": [
            "DRSABCD. If unresponsive, assume a neck injury too: keep the head and neck in line when you move them.",
            "Control scalp bleeding with firm pressure around (not on) any depressed or soft area of the skull.",
            "Conscious: rest, cold pack on the bump, and have someone stay with them for the next 24 hours and wake "
            "them if their condition worsens.",
            "Watch for the warning signs above for 48 hours; call 000 if any appear.",
            "No driving, alcohol, sport or sleeping tablets until checked by a doctor.",
        ],
        "dont": ["Do not let a concussed person return to sport the same day.",
                 "Do not give aspirin or anti-inflammatories (use paracetamol)."],
        "contradicts": [r"\bkeep (them|him|her) awake\b.*\b(all night|24 hours)\b", r"\baspirin\b"],
        "basis": "ANZCOR Guideline 9.1.5 (Head injury) [VERIFY numbering].",
        "verify": ["Age and blood thinner thresholds for calling 000 [VERIFY].", "Guideline numbering [VERIFY]."],
    },
    {
        "id": "tick",
        "title": "Tick bite (paralysis tick)",
        "triggers": [r"\bticks?\b.*\b(bite|bitten|on (my|his|her|their|the)|remove|embedded|attached|stuck|"
                     r"head|skin)\b", r"\b(remove|get rid of|kill)\b.*\bticks?\b", r"\bparalysis tick\b",
                     r"\btick bite\b"],
        "exclude": [r"\btick (box|mark|the box)\b", r"\bclock\b", r"\btick(ing)? over\b"],
        "urgent": False,
        "recognise": ["Small grey or brown tick attached to the skin, often on the head, behind the ears, or in "
                      "skin folds. Paralysis tick toxicity: rash, unsteady walk, weakness, drooping face, double "
                      "vision; children are most at risk."],
        "steps": [
            "Known tick allergy, or signs of anaphylaxis: follow the ASCIA Action Plan (adrenaline autoinjector), "
            "call 000, and do not touch the tick; have it removed by a doctor.",
            "Freeze it, don't squeeze it: kill an adult tick where it is with an ether-containing tick spray from a "
            "pharmacy (such as Tick Off). Most die within about 5 minutes and drop off later.",
            "If it does not drop off, or you have no ether spray: leave it in place, do not disturb it, and seek "
            "medical help to have it removed.",
            "Tiny ticks you can hardly see (larvae or nymphs): dab a generous amount of permethrin cream (such as "
            "Lyclear) on them, twice, a minute apart. After 60 to 90 minutes scrape them off gently with a "
            "sharp-edged scraper without breaking the skin. Pregnant or breastfeeding: ask a pharmacist first.",
            "Watch the person for 24 to 48 hours for weakness, unsteadiness, rash or allergy; seek medical care "
            "if any appear.",
        ],
        "dont": ["Do not pull, squeeze or twist a live adult tick off, and do not disturb it with tweezers, "
                 "methylated spirits, kerosene or a lit match: it injects more allergen and toxin.",
                 "Do not use household tweezers, fingernails or tick-removal gadgets: household tweezers are tick "
                 "squeezers.",
                 "Do not use Wart-Off Freeze: the 2025 national factsheet advises against it because it may disturb "
                 "the tick (an older National Allergy Council infographic lists it; the newer factsheet governs)."],
        "contradicts": [r"\b(tweezers?|pull|twist|squeez)\w*\b.*\btick\b", r"\btick\b.*\b(tweezers?|twist)\w*\b",
                        r"\b(match|lighter|vaseline|petroleum jelly|kerosene|methylated|nail polish)\b.*\btick\b",
                        r"\btick\b.*\b(match|vaseline|petroleum jelly|kerosene|methylated|nail polish)\b"],
        "basis": "ASCIA tick allergy information; Australian Government / Australian Centre for Disease Control, "
                 "'Management of tick bites in Australia' (2025).",
        "verify": [],
    },
    {
        "id": "dehydration",
        "title": "Dehydration and diarrhoea (oral rehydration)",
        "triggers": [r"\bdehydrat", r"\boral rehydration\b", r"\b(ors|electrolyte) (solution|drink|recipe)\b",
                     r"\bdiarrh(o)?ea\b", r"\bgastro\b", r"\brehydration (salts|solution)\b"],
        "exclude": [r"\bdehydrat\w* (food|fruit|meat|vegetables?|jerky)\b", r"\bfood dehydrator\b"],
        "urgent": False,
        "recognise": ["Thirst, dark urine, dry mouth, dizziness on standing, tiredness. Danger signs: very little "
                      "or no urine, drowsiness or confusion, cold hands and feet, a baby with a sunken soft spot or "
                      "no wet nappy for 6 hours, blood in the stool, or vomiting everything."],
        "steps": [
            "Danger signs above, or a baby under 6 months with diarrhoea or vomiting: seek medical care urgently; "
            + CALL_IF.replace("Call", "call", 1) + " if they are drowsy or collapsing.",
            "Give small, frequent sips of oral rehydration solution: a pharmacy sachet (such as Hydralyte or "
            "Gastrolyte) mixed exactly as the packet says, with safe (boiled and cooled) water.",
            "If no sachets: 1 litre of safe water, 6 level teaspoons of sugar and half a level teaspoon of salt, "
            "stirred until dissolved (the WHO home recipe). Measure carefully: too much salt is dangerous, "
            "especially for children.",
            "Adults and children: keep sipping, aiming to replace each loose stool; if vomiting, wait 10 minutes "
            "and start again with a teaspoon every minute or two.",
            "Breastfed babies: keep breastfeeding, and give oral rehydration solution between feeds.",
            "Resume normal food as soon as they want it.",
            "Wash hands with soap after the toilet and before handling food; treat or boil drinking water.",
        ],
        "dont": ["Do not give undiluted soft drink, sports drink or juice as a rehydration fluid for children.",
                 "Do not give anti-diarrhoea medicines to children.",
                 "Do not guess the salt: use measured level teaspoons."],
        "contradicts": [r"\b(tablespoons?|cups?) of salt\b", r"\bsea ?water\b", r"\bsalt tablets?\b"],
        "basis": "World Health Organization oral rehydration guidance; healthdirect (gastroenteritis); Royal "
                 "Children's Hospital Melbourne fact sheets.",
        "verify": ["WHO home ORS recipe quantities (6 level tsp sugar, 1/2 level tsp salt per litre) [VERIFY]."],
    },
    {
        "id": "eye",
        "title": "Eye injury",
        "triggers": [r"\beye\b.*\b(injur|chemical|splash|burn|stuck|something in|object|scratch|cut|poke)",
                     r"\b(chemical|bleach|lime|cement|acid)\b.*\beye", r"\bsomething in (my|his|her|their) eye\b",
                     r"\bflash burn\b", r"\bwelder'?s flash\b"],
        "exclude": [],
        "urgent": False,
        "recognise": ["Pain, watering, redness, blurred vision after a chemical splash, a blow, or something "
                      "entering the eye."],
        "steps": [
            "Chemical: flush the eye at once with gently running water for at least 20 minutes, holding the eyelids "
            "open, flowing from the inner corner outwards (away from the other eye). Then seek urgent medical care. "
            + POISONS,
            "Loose speck: blink, or wash with water or saline. Do not rub.",
            "Object stuck in the eye, or the eye is cut or penetrated: do not remove it. Cover both eyes lightly "
            "(movement of one moves the other), protect the injured eye with a cup or ring pad, and " + CALL,
            "Blow to the eye: cold pack gently for 15 minutes; seek medical care for vision change or pain.",
        ],
        "dont": ["Do not rub the eye.", "Do not remove an embedded object.",
                 "Do not use milk or any liquid other than water or saline to flush."],
        "contradicts": [r"\bmilk\b.*\beye", r"\b(neutrali[sz])\w*\b", r"\bremove\b.*\b(embedded|stuck)\b"],
        "basis": "ANZCOR Guideline 9.1.6 (Eye injuries) [VERIFY numbering]; Poisons Information Centre.",
        "verify": ["Guideline numbering [VERIFY]."],
    },
]

_COMPILED: Dict[str, dict] = {}


def _compile() -> None:
    if _COMPILED:
        return
    for card in CARDS:
        _COMPILED[card["id"]] = {
            "triggers": [re.compile(p, re.I) for p in card["triggers"]],
            "exclude": [re.compile(p, re.I) for p in card.get("exclude", [])],
            "contradicts": [re.compile(p, re.I) for p in card.get("contradicts", [])],
        }


def by_id(card_id: str) -> Optional[dict]:
    for card in CARDS:
        if card["id"] == card_id:
            return card
    return None


def _norm(text: str) -> str:
    return " ".join(str(text or "").lower().replace("’", "'").split())


def match(question: str, limit: int = 2) -> List[dict]:
    """The cards for a question, best first. A card is chosen when any trigger matches and no exclude matches;
    cards with more trigger matches come first, and urgent cards break ties."""
    _compile()
    q = _norm(question)
    if not q:
        return []
    scored = []
    for order, card in enumerate(CARDS):
        c = _COMPILED[card["id"]]
        if any(rx.search(q) for rx in c["exclude"]):
            continue
        hits = sum(1 for rx in c["triggers"] if rx.search(q))
        if hits:
            scored.append((-hits, 0 if card["urgent"] else 1, order, card))
    scored.sort(key=lambda t: t[:3])
    return [t[3] for t in scored[:limit]]


_NEGATION = re.compile(r"\b(do not|don't|dont|never|avoid|not|no|nor|without|stop|instead of|rather than|"
                       r"must not|should not|shouldn't|refrain from|myth|outdated|no longer|is not|are not|isn't|"
                       r"aren't|unnecessary|dangerous to|harmful)\b")
# Split an independent action after a comma/conjunction so a negation on the first action cannot mask a later,
# affirmative instruction ("do not delay care, wash the bite"). Preserve coordinated warnings such as "do not
# cut, suck or squeeze" and "do not wash the bite or use a tourniquet".
_CLAUSE = re.compile(r"[;!?]|\.(?=\s)|\s(?:but|however|although|whereas|then|instead)\s|\s[-–—]\s")
_ACTION_START = re.compile(
    r"^\s*(?:(?:do not|don't|dont|never)\s+)?(?:apply|use|wash|clean|scrub|rinse|suck|cut|incise|slash|"
    r"lance|loosen|remove|pull|take|catch|kill|rub|neutralise|neutralize|induce|make|cause|give|drink|put|pour|"
    r"burst|pop|break|drain|press|squeeze|touch|check|wait|delay|panic|worry|walk|eat|call|seek|move|wipe|"
    r"flush|cool|bandage|treat|hold|force|feed|identify|disturb)\b", re.I)
_NEGATED_LIST_TAIL = re.compile(
    r"\b(?:do not|don't|dont|never|avoid)\s+(?:(?:try to\s+)?(?:catch|kill|identify|cut|suck|squeeze|wash|clean|scrub|rinse|"
    r"use|apply|remove|pull|take|loosen|put|pour|rub|drink|give)(?:\s+food)?\s*"
    r"(?:,\s*|\s+(?:and|or|nor)\s+)*)+\s*$", re.I)
_LIST_FOLLOWED_BY_COORDINATOR = re.compile(
    r"^\s*(?:(?:do not|don't|dont|never)\s+)?(?:catch|kill|identify|cut|suck|squeeze|wash|clean|scrub|rinse|use|apply|"
    r"remove|pull|take|loosen|put|pour|rub|drink|give)\b.*\b(?:and|or|nor)\s+"
    r"(?:(?:do not|don't|dont|never)\s+)?(?:catch|kill|identify|cut|suck|squeeze|wash|clean|scrub|rinse|use|apply|"
    r"remove|pull|take|loosen|put|pour|rub|drink|give|twist|food|water|medicines?|aspirin)\b", re.I)


def _safety_clauses(text: str, patterns: List[re.Pattern]) -> List[str]:
    """Split independent instructions without breaking a negated list of prohibited actions."""
    out: List[str] = []
    for clause in _CLAUSE.split(text):
        if not clause.strip():
            continue
        start = 0
        for boundary in re.finditer(r",\s*|\s+(and|or|nor)\s+", clause, re.I):
            rest = clause[boundary.end():]
            if not _ACTION_START.match(rest):
                continue
            left = clause[start:boundary.start()].strip()
            separator = boundary.group(1).lower() if boundary.group(1) else "comma"
            # A bare coordinated list item inherits the preceding "do not"; unrelated complete instructions do not.
            full_matches = [rx.search(clause) for rx in patterns]
            starts_before_boundary = any(m and m.start() < boundary.start() for m in full_matches)
            if (separator == "comma" and _NEGATED_LIST_TAIL.search(left)
                    and _LIST_FOLLOWED_BY_COORDINATOR.search(rest)):
                continue
            if (separator in ("or", "nor") and _NEGATION.search(left)
                    and (_NEGATED_LIST_TAIL.search(left)
                         or any(m and m.start() < boundary.start() for m in full_matches))):
                continue
            if left:
                out.append(left)
            start = boundary.end()
        tail = clause[start:].strip()
        if tail:
            out.append(tail)
    return out


def contradiction(sentence: str, cards: List[dict]) -> Optional[dict]:
    """The first card a sentence contradicts, or None. Used to keep foreign or folk advice out of answers.

    Advice is checked clause by clause, and a clause that warns against the thing ("do not wash the bite",
    "never use a tourniquet", "no alcohol") agrees with the card rather than contradicting it."""
    _compile()
    for card in cards:
        patterns = _COMPILED[card["id"]]["contradicts"]
        for clause in _safety_clauses(_norm(sentence), patterns):
            for rx in patterns:
                m = rx.search(clause)
                # A negative after the dangerous phrase (e.g. "tourniquet; do not loosen") does not negate it.
                if m and not _NEGATION.search(clause[:m.start()]):
                    return card
    return None


def foreign_doctrine(*labels: str) -> bool:
    return any(FOREIGN_DOCTRINE.search(str(x or "")) for x in labels)


def card_text(card: dict) -> str:
    """The whole card as plain text: what the model reads as a source, and what search indexes."""
    lines = [card["title"]]
    if card["recognise"]:
        lines.append("Recognise: " + " ".join(card["recognise"]))
    lines += [f"{i}. {s}" for i, s in enumerate(card["steps"], 1)]
    if card["dont"]:
        lines.append("Do not: " + " ".join(card["dont"]))
    lines.append("Basis: " + card["basis"])
    return "\n".join(lines)


def public(card: dict) -> dict:
    """A card as the API returns it (no regexes)."""
    return {k: card[k] for k in ("id", "title", "urgent", "recognise", "steps", "dont", "basis", "verify")}


def catalogue() -> dict:
    return {"cards": [public(c) for c in CARDS], "emergency": {"call": "000", "mobile": "112", "text": "106",
                                                               "poisons": "13 11 26",
                                                               "healthdirect": "1800 022 222"},
            "notice": "Australian first aid steps for use while help is on the way. They follow the ANZCOR "
                      "guidelines but are not training: do a first aid course, and call 000."}


# ---- metric: the library is full of US sources; a temperature in °F is shown with its °C beside it
_FAHRENHEIT = re.compile(r"(?<![\w.])(-?\d{1,3}(?:\.\d+)?)\s*(?:°|º|degrees?\s*)\s*F(?:ahrenheit)?\b(?!\s*\()", re.I)
_FAHRENHEIT_RANGE = re.compile(
    r"(?<![\w.])(-?\d{1,3}(?:\.\d+)?)\s*(?:to|-|–)\s*(-?\d{1,3}(?:\.\d+)?)\s*(?:°|º|degrees?\s*)\s*F(?:ahrenheit)?\b"
    r"(?!\s*\()", re.I)


def _c(f: str) -> str:
    c = (float(f) - 32) * 5 / 9
    return f"{c:.0f}" if abs(c - round(c)) < 0.05 or abs(c) >= 50 else f"{c:.1f}"


_HAS_CELSIUS_BEFORE = re.compile(r"(?:°\s*C|degrees? C(?:elsius)?)\s*[(\[/=,]?\s*$", re.I)


def _beside_celsius(m: "re.Match") -> bool:
    """A Fahrenheit value that is already the conversion of a Celsius one: '40 °C (104 °F)'."""
    return bool(_HAS_CELSIUS_BEFORE.search(m.string[max(0, m.start() - 12):m.start()]))


def metric(text: str) -> str:
    """Add the Celsius value after every Fahrenheit temperature: '104°F' -> '104°F (40 °C)'. A Fahrenheit
    value that already follows its Celsius one is left alone."""
    if not text or "f" not in text.lower():
        return text
    text = _FAHRENHEIT_RANGE.sub(lambda m: m.group(0) if _beside_celsius(m) else
                                 f"{m.group(0)} ({_c(m.group(1))} to {_c(m.group(2))} °C)", text)
    return _FAHRENHEIT.sub(lambda m: m.group(0) if _beside_celsius(m) else f"{m.group(0)} ({_c(m.group(1))} °C)",
                           text)
