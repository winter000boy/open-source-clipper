"""Self-check for the pure logic in clipper.py. Run: python3 test_clipper.py (stdlib only)."""
import clipper as c

W = [{"w": t, "s": i * 0.5, "e": i * 0.5 + 0.4} for i, t in enumerate("So this is the craziest thing. I ever saw, honestly!".split())]

# snapping: rough times land on word boundaries, words become clip-relative
cs, ce, rel = c.snap(W, 0.7, 2.2)
assert [w["w"] for w in rel] == ["this", "is", "the", "craziest"], rel
assert abs(cs - 0.4) < 1e-9 and abs(ce - 2.65) < 1e-9 and abs(rel[0]["s"] - 0.1) < 1e-9
assert c.snap(W, 100, 120) is None

# caption chunks: <=3 words / 14 chars, break after punctuation
ch = [[w["w"] for w in x] for x in c.chunks(W)]
assert ch == [["So", "this", "is"], ["the", "craziest"], ["thing."], ["I", "ever", "saw,"], ["honestly!"]], ch  # 14-char cap

# hyphenated words Whisper split ("fight" "-or" "-flight") are glued back; a spoken dash after a pause is not
split = [{"w": "fight", "s": 0, "e": 0.3}, {"w": "-or", "s": 0.3, "e": 0.4}, {"w": "-flight", "s": 0.4, "e": 0.8},
         {"w": "wait", "s": 1.0, "e": 1.2}, {"w": "-really", "s": 1.6, "e": 1.9}]
assert [(w["w"], w["e"]) for w in c.join_hyphens(split)] == [("fight-or-flight", 0.8), ("wait", 1.2), ("-really", 1.9)]
# a long single word is shrunk to fit the frame (19 chars -> 79%); short chunks stay at 100%
long_ass = c.build_ass([{"w": "non-procrastinators", "s": 0, "e": 1}], "", 1)
assert "\\fscx79\\fscy79" in long_ass and "\\fscx100" not in long_ass and "NON-PROCRASTINATORS" in long_ass
assert "\\fscx100\\fscy100" in c.build_ass([{"w": "short", "s": 0, "e": 1}], "", 1)

# ASS helpers
assert c.ass_time(3725.456) == "1:02:05.46"
assert c.clean("wow{\\b1}.") == "WOW(B1)"
ass = c.build_ass(W, "Hook title", 5.0)
assert ass.count("Dialogue: 0,") == len(W) and "Title,,0,0,0," in ass and c.HIGHLIGHT in ass
# rule: all text is bottom-anchored (alignment 2) and sits in the lower part of the frame, title under the captions
styles = {l.split(",")[0][7:]: l.split(",") for l in ass.splitlines() if l.startswith("Style: ")}
assert all(s[18] == "2" for s in styles.values()), styles
assert c.OUT_H - int(styles["Sub"][21]) == c.SUB_Y > c.OUT_H * 0.6 and c.OUT_H - int(styles["Title"][21]) == c.TITLE_Y > c.SUB_Y

# virtual camera (1920px source, 606px crop, a sample every 0.25 s)
def at(expr, t):  # evaluate an ffmpeg crop expression the way ffmpeg would
    return eval(expr.replace("if(", "IF("), {"IF": lambda q, a, b: a if q else b, "lt": lambda x, y: x < y, "t": t})

T = [i * 0.25 for i in range(16)]
# head sways a little + one hard cut at 2.0 s: exactly two still framings, switching on the cut
sway = c.camera_path([(t, [] if x is None else [x]) for t, x in zip(T, [0.30, 0.32, None, 0.29, 0.31, 0.30, 0.32, 0.31,
                                                                         0.70, 0.71, 0.69, None, 0.70, 0.72, 0.70, 0.71])],
                     [1.98], 1920, 606)
assert [(p[0], p[2] == p[3]) for p in sway] == [(0.0, True), (1.98, True)], sway
e = c.path_expr(sway)
assert all(abs(at(e, t) - at(e, 0)) == 0 for t in (0, 1, 1.9)) and at(e, 2.5) - at(e, 0) > 700, e
# speaker walks across the stage, no cut: smooth pan, never jumps more than a little per frame
walk = c.camera_path([(t, [0.2 + 0.04 * i]) for i, t in enumerate(T)], [], 1920, 606)
e = c.path_expr(walk)
xs = [at(e, f / 24) for f in range(0, 4 * 24)]
assert len(walk) > 2 and xs[-1] > xs[0] + 600 and all(0 <= b - a < 15 for a, b in zip(xs, xs[1:])), xs
assert all(0 <= x <= 1920 - 606 for x in xs)  # crop stays inside the frame
# mostly faceless -> None (blur-fit layout)
assert c.camera_path([(0, []), (0.25, []), (0.5, [0.5]), (0.75, [])], [], 1920, 606) is None
# two people, detector keeps flipping which face is "biggest": camera stays on the first one, holding still
two = c.camera_path([(t, [0.3, 0.8] if i % 2 else [0.8, 0.31]) for i, t in enumerate(T)], [], 1920, 606)
assert len(two) == 1 and two[0][2] == two[0][3] == round(0.8 * 1920 - 303), two

# ranking weights sum to 1 so scores stay 0-100
assert abs(sum(c.WEIGHTS.values()) - 1) < 1e-9
assert c.score({"hook": 100, "retention": 100, "payoff": 100, "shareability": 100, "standalone": 100}) == 100

# post kit: hashtags cleaned to one-word tags (unicode kept), max 5; ready-to-paste text has all four parts
assert c.clean_tags(["procrastination", "#Self Improvement", "##", "#प्रेरणा", "a", "b", "c"]) == \
    ["#procrastination", "#SelfImprovement", "#प्रेरणा", "#a", "#b"]
kit = c.post_text({"post_title": "T", "caption": "Cap?", "hashtags": ["#a", "#b"], "keywords": ["k1", "k2"]})
assert kit == "TITLE\nT\n\nCAPTION\nCap?\n\n#a #b\n\nKEYWORDS\nk1, k2\n", kit
assert "{today}" not in c.PROMPT.format(n=1, min_s=15, max_s=60, today="2026-12-12")

assert c.transcript_lines(W).splitlines()[0] == "[0.0-2.9] So this is the craziest thing."
print("all checks passed")
