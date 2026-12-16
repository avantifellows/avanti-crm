"""The assistant must see the whole help page, not its first 2,500 characters. It told a user that
a warning on the Bank Recon page wasn't there (Dec 2026): the section started 5,900 characters in."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import help_passages as HP  # noqa: E402
import server  # noqa: E402

FILLER = "\n\n".join(f"Paragraph {i} about ordinary screens, filters and columns in the list." for i in range(120))


def _page(slug, title, body):
    return {"slug": slug, "title": title, "body": f"# {title}\n\n{body}"}


PAGES = {
    "bank": _page("bank", "Bank page", "How credits work.\n\n" + FILLER
                  + "\n\n## Widgets\n\n**Widget credits are tagged by hand.** Steps:\n\n1. Tag the donor.\n"
                    "2. Leave the alias box unticked.\n\n" + FILLER),
    "lists": _page("lists", "List page", "Lists of records.\n\n" + FILLER),
}


def test_an_answer_deep_in_a_page_reaches_the_assistant():
    assert PAGES["bank"]["body"].index("alias box") > 2500
    for slugs in (["bank", "lists"], [], ["lists"]):      # right page found / search off / wrong page
        ctx, used = HP.context(PAGES, slugs, "what about the alias box on a widget credit?")
        assert "Leave the alias box unticked." in ctx
        assert "bank" in [p["slug"] for p in used]
        assert len(ctx) < HP.MAX_CONTEXT + 1500


def test_the_pages_the_search_chose_still_open_the_context():
    ctx, used = HP.context(PAGES, ["lists"], "zzz nothing matches this")
    assert [p["slug"] for p in used] == ["lists"]
    assert ctx.startswith("## List page (page:lists)\nLists of records.")


def test_no_match_and_no_search_gives_nothing_rather_than_a_random_page():
    assert HP.context(PAGES, [], "zzz") == ("", [])


def test_split_keeps_a_list_with_its_lead_in_and_loses_no_text():
    parts = HP.split(PAGES["bank"]["body"])
    hit = [t for h, t in parts if h == "Widgets"][0]
    assert hit.startswith("**Widget credits") and "2. Leave the alias box" in hit
    for _h, t in HP.split("word " * 2000):
        assert len(t) <= HP.MAX_PASSAGE
    assert sum(len(t.split()) for _h, t in HP.split("word " * 2000)) == 2000


def test_real_help_sections_can_be_found_by_their_own_headings():
    pages = server.getHelp("x")["pages"]
    missed, asked = [], 0
    for slug, p in pages.items():
        if slug == "whats-new":          # a history, ranked down on purpose
            continue
        for heading, text in HP.split(p["body"]):
            if text.startswith("**") and len(HP.words(text.split("**")[1])) >= 3:
                asked += 1
                q = f"{p['title']}: {text.split('**')[1]}"
                if text not in HP.context(pages, [], q)[0]:
                    missed.append((slug, q))
    # All of them when written (the old 2,500-character cut held about half); 5% slack so that an
    # edit to a help page doesn't fail the build.
    assert asked > 20 and len(missed) <= asked * 0.05, missed


def test_help_chat_sends_the_passage_and_the_slug_to_the_model(monkeypatch):
    import llm_utils
    seen = {}
    monkeypatch.setattr(server, "_HELP_CACHE", {"sections": [], "pages": PAGES})
    monkeypatch.setattr(server, "searchHelp", lambda u, q: {"fallback": True})
    monkeypatch.setattr(llm_utils, "llm_complete",
                        lambda system, user, **kw: seen.update(user=user) or "answer")
    out = server.helpChat("x", "widget alias box?")
    assert "Leave the alias box unticked." in seen["user"] and "(page:bank)" in seen["user"]
    assert out == {"reply": "answer", "pages": [{"slug": "bank", "title": "Bank page"}]}
