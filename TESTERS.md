# First test: about one hour

Thank you for trying this. The goal is to learn where it is confusing, so please write down every point where you
did not know what to do. That list is worth more than the score.

1. Install Python, Blender and Claude Code if you do not have them (links in `README.md`). Sign in to Claude Code
   with your Claude subscription.
2. In a terminal, run the two install commands from `README.md`.
3. Close Claude Code if it is open, so the next step starts a new session.
4. Start Claude Code, type `/clayboard:doctor`, and follow what it says until every line is fine. This includes a
   one-time check of the judges (a few minutes). If Codex is signed in on this PC, it asks whether Codex should
   judge too: for this test answer "Claude alone".
5. Type `/clayboard:run`. It tells you what the run uses and asks before it starts. The build runs in the
   background for up to 45 minutes. You can close the window.
6. Later, type `/clayboard:grade` and pick the run. A few minutes.
7. Type `/clayboard:board` and look at the page.
8. Ask Claude: "export my run". Send back the zip it names, together with your list of confusing points.

If a step stops because your subscription's usage limit was reached, nothing is lost and it is not a failure. Later,
type `/clayboard:doctor` (for the judges' check) or ask Claude to "continue the bench run": it picks up where it stopped.
The same holds when it says a judge "could not sign in or connect": check that Claude Code still answers you in an
ordinary chat, then do the same.

If a step fails and Claude offers to change the bench's own files to get past it, say no and write down what failed
instead. A fix made only on your PC helps nobody else, and scores from a changed bench do not count.

It worked if: `doctor` ended with everything fine, the judges gave the plain box a much lower score than the real
model, one part was built and graded, and the scoreboard page opened.
