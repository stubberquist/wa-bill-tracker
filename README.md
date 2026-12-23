# Washington prefiled bills

A static site listing bills filed for Washington State's 2027-28 Legislature. There is no server: a GitHub Actions job refreshes the data every three hours and publishes `site/` to GitHub Pages.

- `site/index.html`: the page
- `site/bills.js`: the data, rewritten by the job
- `scripts/update.py`: reads the Legislature's public web services (https://wslwebservices.leg.wa.gov)
- `scripts/topics.json`: hand-set topics; edit it to correct one. Other bills get a topic from keyword rules in `update.py`

## Set up

In **Settings > Pages**, set **Source** to **GitHub Actions**, then run the workflow from the **Actions** tab. On GitHub Free, Pages needs a public repository.

Preview locally by opening `site/index.html`.
