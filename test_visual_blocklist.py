"""Guards the visual rules: no monuments/antiquities/tourists in stock footage,
and card lines keep the narration wording."""
import ast
import sys
from pathlib import Path

for _cand in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    sys.path.insert(0, str(_cand))

from story_cards import card_texts_from_script, is_blocked_visual, is_safe_visual


def _uploader_path():
    """The story_youtube_uploader.py that ships next to this test.

    Prefer the sibling copy first: a same-named file elsewhere (for example a
    scratch copy in /tmp) must never be what the check reads.
    """
    here = Path(__file__).resolve()
    for cand in (here.parent / "story_youtube_uploader.py", Path("story_youtube_uploader.py")):
        if cand.is_file():
            return cand
    raise AssertionError(f"story_youtube_uploader.py not found next to {here}")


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
    """fetch_pexels_clips must be able to reach is_safe_visual when it runs.

    Regression: the name was imported only further down the file, so every
    Pexels candidate raised NameError, every clip was skipped and the render
    fell back to cards only (log line: "المقاطع المحمّلة: 0").
    """
    src = _uploader_path()
    tree = ast.parse(src.read_text(encoding="utf-8"))
    fn = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "fetch_pexels_clips"),
        None,
    )
    assert fn is not None, f"fetch_pexels_clips is not a top-level function in {src}"

    used = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == "is_safe_visual"}
    assert "is_safe_visual" in used, "fetch_pexels_clips no longer calls the visual filter"

    def story_cards_names(body):
        return {
            alias.name
            for node in body
            if isinstance(node, ast.ImportFrom) and node.module == "story_cards"
            for alias in node.names
        }

    if "is_safe_visual" in story_cards_names(fn.body):
        return  # imported inside the function: always resolvable at call time

    assert "is_safe_visual" in story_cards_names(tree.body), (
        "is_safe_visual is neither imported inside fetch_pexels_clips nor at module "
        "level, so the call raises NameError and every Pexels clip is skipped"
    )
