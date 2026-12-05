"""Tests hors ligne du controle de style humain : aucun reseau, aucun appel d'API."""

import json

import pytest

import humanize_check as hc

PARAS = [
    "Paper plate crafts are cheap, fast and surprisingly forgiving. You need three things: a stack of plain plates, "
    "washable paint and a free half hour. Kids aged 4 to 6 usually finish a simple animal in about 15 minutes. "
    "That is short. It fits between snack time and bath time without a fuss. For example, a lion needs only a paper "
    "plate, some orange yarn and two googly eyes. Parents who try it once usually keep a box of plain plates in the "
    "cupboard for weeks, because the craft costs almost nothing and the results turn the fridge door into a small gallery that "
    "the whole family enjoys looking at every single morning.",
    "Start with the mess, because the mess decides whether the afternoon goes well. Put an old tablecloth under the "
    "table and give each child one brush and one small cup of paint, not five colors at once. When there are fewer choices, "
    "children focus on the shape of the animal instead of fighting over the red. You will notice the difference after "
    "the first two minutes, and cleaning up takes 5 minutes instead of 25.",
    "Next, talk about the animal before anyone touches the glue. Ask your child what sound it makes and where it sleeps. "
    "Such questions turn a craft into a story. A 5 year old who has just decided that the lion is hungry will happily "
    "spend ten minutes gluing a mane. Short attention spans love a goal.",
    "Now the cutting. Scissors are hard at age 4, so cut the yarn into 12 pieces of about 8 centimeters yourself. "
    "Let the children do the sticking. Fine motor skills grow through repetition, and gluing one strand after another "
    "is a repetition that feels like play. If a strand lands crooked, leave it. Crooked manes look wilder, and wild is the point of a lion.",
    "Drying takes about 20 minutes with school glue, so plan something else in the meantime. A quick tidy-up works, such as "
    "sorting the leftover yarn by color. Another option is a snack at the table while the plates dry on a tray. "
    "Do not carry wet plates around the house. You will regret it by the second doorway.",
    "Finally, use the finished animals. Tape a craft stick to the back and you have a puppet. Your child can then act out "
    "a three line story for grandparents on a video call. Keep the plates in a box afterwards, because by next week a "
    "dozen of them will make a whole zoo for a rainy Saturday. Children love the idea that their art stays useful.",
    "A few small rules save a lot of trouble. Use plates without a plastic coating, since paint slides off those. "
    "Pick glue that washes out of clothes. Keep the craft table next to a sink. Set a timer for 30 minutes so you both "
    "know when it ends. Praise the effort, not the result. And take a photo of every plate, because they get thrown away at some point.",
]
GOOD = "".join(f"<p>{p}</p>" for p in PARAS)


def article(*extra_paragraphs):
    return GOOD + "".join(f"<p>{p}</p>" for p in extra_paragraphs)


def test_a_good_article_passes_all_criteria():
    rep = hc.check_article(GOOD)
    assert rep.ok, rep.line()
    assert rep.line() == "OK"
    assert rep.metrics["words"] >= 400


def test_too_short_is_refused_as_c0():
    rep = hc.check_article("<p>Short text. Only a few words here.</p>")
    assert "C0" in rep.failures and not rep.ok


@pytest.mark.parametrize(
    "bad, code",
    [
        ("It's important to note that crafts matter. In today's fast-paced world you should delve into them.", "C4"),
        ("In my classroom I tested this with my students for years and it always worked well.", "C6"),
        ("As a teacher with 27 years of experience I can promise this works for every child.", "C6"),
        ("Our guide was reviewed by Dr. Smith and every tip is Fact-Checked by experts agree panels.", "C6"),
        ("Fact-checked tips: research proves that this is scientifically proven and guaranteed.", "C7"),
        ("A full 85% of children love this craft and 40% finish it in one sitting.", "C7"),
        ("Plates made of paper � are cheap and easy to find in every store near you today.", "C8"),
    ],
)
def test_each_bad_sentence_trips_its_criterion(bad, code):
    rep = hc.check_article(article(bad))
    assert code in rep.failures, rep.line()


def test_a_percentage_with_a_source_is_allowed():
    rep = hc.check_article(article("According to a 2024 parent survey, 85% of families keep craft supplies at home."))
    assert "C7" not in rep.failures, rep.line()


def test_word_salad_is_refused_as_c9():
    salad = " ".join("decide collect open share explore level product start try box first active walk super journey map".split() * 8)
    rep = hc.check_article(article(salad + "."))
    assert "C9" in rep.failures and rep.metrics["salad_segments"] == 1


def test_monotone_sentences_trip_c2():
    mono = "".join(f"<p>{' '.join(['The craft is simple to make with plates and you can do it']) } at home today with number {i}.</p>" for i in range(60))
    rep = hc.check_article(mono)
    assert "C2" in rep.failures, rep.line()


def test_no_reader_address_trips_c1():
    plain = GOOD.replace("You ", "One ").replace("you ", "one ").replace("your ", "the ").replace("Your ", "The ")
    rep = hc.check_article(plain)
    assert "C1" in rep.failures, rep.line()


def test_corpus_flags_repeated_openings_plans_and_paragraphs():
    base = "<h2>Start here</h2><h2>Pick supplies</h2><h2>Make it</h2><h2>Dry and use</h2>"
    arts = {
        f"a{i}": f"<p>Every parent knows the feeling number {i}. More text follows with extra words for length.</p>{base}" for i in range(5)
    }
    out = hc.check_corpus(arts)
    assert any("ouverture" in m for m in out["a0"])
    assert any("plan H2" in m for m in out["a4"])

    shared = "This shared paragraph has more than twelve words so that it counts as a duplicated block."
    arts2 = {"x": f"<p>Alpha opening words here.</p><p>{shared}</p>", "y": f"<p>Beta different words here.</p><p>{shared}</p>"}
    out2 = hc.check_corpus(arts2)
    assert any("paragraphe" in m for m in out2["y"])
    assert hc.check_corpus({"only": GOOD}) == {}


def test_cli_exit_code_and_summary(tmp_path, capsys):
    good = tmp_path / "good.json"
    bad = tmp_path / "bad.json"
    good.write_text(json.dumps({"content": GOOD}), encoding="utf-8")
    bad.write_text(json.dumps({"content": article("In my classroom I tested this.")}), encoding="utf-8")
    assert hc.main([str(good)]) == 0
    assert hc.main([str(good), str(bad)]) == 1
    out = capsys.readouterr().out
    assert "CONFORMES 1/2" in out and "C6" in out
