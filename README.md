# Washington bill tracker

**Open the site:** https://stubberquist.github.io/wa-bill-tracker/

A static site tracking bills in Washington State's 2027-28 Legislature. There is no server: a GitHub Actions job refreshes the data every three hours and publishes `site/` to GitHub Pages.

- `site/index.html`: the page
- `site/bills.js`: the data, rewritten by the job
- `scripts/update.py`: works out each bill's stage and history from the Legislature's public web services (https://wslwebservices.leg.wa.gov)
- `scripts/topics.json`: hand-set topics; edit it to correct one. Other bills get a topic from keyword rules in `update.py`
- `scripts/score.py`: the score from 0 to 100 on each bill, with every rule and its points in tables at the top. Reach, up to 50; news, up to 20; support, up to 10; progress, up to 20
- `site/rules.js`: the formula shown on the page, written by the job from the tables in `score.py` so the two always match
- `history/`: a record of every change to a bill's score, its parts, the facts behind them and the bill's progress, saved by `scripts/record.py` at each update. One file per day, only added to
- `site/review.html` and `site/review.csv`: early scores compared with what happened to the bills afterward, rebuilt once a day by `scripts/review.py`
- `scripts/facts.json`: what the job has learned about each bill (words changed, sponsors, votes, hearings), so it looks up only new or changed bills. Rewritten by the job
- `scripts/notes.json`: optional one-line plain descriptions of some bills. They add no points and disappear once a bill is rewritten

The news part reads seven public feeds, listed at the top of `update.py`, and needs no key. If a feed or a lookup fails, the job skips it, keeps what it knew and tries again next time.

## Review a session and tune the next one

Open [the review](https://stubberquist.github.io/wa-bill-tracker/review.html). It compares each bill's score a week into the session, or a week after filing, with its hearings, votes and later news, and shows which parts and rules of the score helped.

To try other point values on the same session, edit the tables in `scripts/score.py` on a branch and run `python3 scripts/review.py`. The review then shows the edited scoring beside the published one, worked out from the facts saved at the time. New title keywords can be tried the same way. New patterns for a bill's text can't, because the texts aren't saved.

Each scoring version is saved with its id, and `git show <id>` prints that exact `score.py`.

Bills that don't pass in 2027 keep their numbers and can come back in the 2028 session, so recording simply carries on in the same folder. The 2027 review stops counting on December 1, 2027. For 2028, add its dates to `SESSIONS` in `review.py`. That review covers bills filed for 2028, not the ones carried over, and a carried-over bill also keeps the Progress points it earned in 2027 unless the scoring is changed.

## Set up

In **Settings > Pages**, set **Source** to **GitHub Actions**, then run the workflow from the **Actions** tab. On GitHub Free, Pages needs a public repository.

Preview locally by opening `site/index.html`.
