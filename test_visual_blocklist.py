"""Guards the visual rules: no monuments/antiquities/tourists in stock footage,
and card lines keep the narration wording."""
import sys
from pathlib import Path

for _cand in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    sys.path.insert(0, str(_cand))

from story_cards import card_texts_from_script, is_blocked_visual, is_safe_visual


def test_blocks_egyptian_monuments():
    assert is_blocked_visual("temple of karnak")
    assert is_blocked_visual("ancient egyptian pyramid")
    assert is_blocked_visual("tourists walking")
    assert is_blocked_visual("معبد الكرنك")
    assert is_blocked_visual("تمثال فرعوني")
    assert is_blocked_visual("سائحين في الأقصر")
    assert is_blocked_visual("https://www.pexels.com/video/abu-simbel-temple-123/")


def test_allows_general_egyptian_street_scenes():
    assert not is_blocked_visual("busy street at night")
    assert not is_blocked_visual("old apartment balcony")
    assert not is_blocked_visual("شارع مزدحم ليلًا")
    assert not is_blocked_visual("شباك قديم")


def test_card_texts_keep_wording_and_drop_directions():
    story = "# عنوان\n(موسيقى)\nجملة أولى قصيرة. جملة ثانية أطول قليلًا!\n---\nجملة ثالثة؟"
    cards = card_texts_from_script(story, max_chars=40)
    assert "موسيقى" not in " ".join(cards)
    assert all("#" not in c and "---" not in c for c in cards)
    joined = " ".join(cards)
    for sentence in ("جملة أولى قصيرة", "جملة ثانية أطول قليلًا", "جملة ثالثة"):
        assert sentence in joined


def test_allowlist_drops_unrecognised_and_unknown_clips():
    assert is_safe_visual("night", "https://www.pexels.com/video/rain-on-window-at-night-12/")
    assert not is_safe_visual("family", "https://www.pexels.com/video/happy-family-9/")
    assert not is_safe_visual("rain", "https://www.pexels.com/video/rain-on-window-with-pyramid-view-9/")
    assert not is_safe_visual("street", "https://www.pexels.com/video/tourists-on-street-4/")

def test_pexels_fetch_can_resolve_is_safe_visual():
    """fetch_pexels_clips must see is_safe_visual at call time.

    Regression: the name used to be imported far below the function, so every
    Pexels candidate raised NameError and the render fell back to cards only
    (log: "المقاطع المحمّلة: 0").
    """
    import re
    from pathlib import Path

    here = Path(__file__).resolve()
    src = None
    for cand in (here.parents[1] / "story_youtube_uploader.py", here.parent / "story_youtube_uploader.py", Path("story_youtube_uploader.py")):
        if cand.is_file():
            src = cand
            break
    assert src is not None, "story_youtube_uploader.py not found"
    text = src.read_text(encoding="utf-8")
    m = re.search(r"def fetch_pexels_clips\(.*?(?=\ndef |\Z)", text, re.S)
    assert m, "fetch_pexels_clips not found"
    body = m.group(0)
    assert "is_safe_visual(" in body, "the visual filter call was removed"
    local = re.search(r"^\s+from story_cards import[^\n]*is_safe_visual", body, re.M)
    top = re.search(r"^from story_cards import[^\n]*is_safe_visual", text, re.M)
    assert local or top, "is_safe_visual is not importable where fetch_pexels_clips runs"
