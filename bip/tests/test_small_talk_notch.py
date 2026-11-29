"""29.11: Bip is the eyes in the notch now; 'How are you?' and 'Who are you?' get short, funny, in-character answers."""
from core.conversation import SmallTalk


def test_how_and_who_with_punctuation_get_in_character_answers():
    st = SmallTalk(seed=1)
    how = st.reply("How are you?")
    who = st.reply("Who are you, Bip?")
    assert how and "notch" in how.lower()
    assert who and who.startswith("I'm Bip")
    for line in (how, who):
        assert len(line.split()) <= 15
        assert "fluff" not in line.lower() and "blue" not in line.lower()


def test_commands_are_not_small_talk():
    assert SmallTalk(seed=1).reply("open slack") is None
