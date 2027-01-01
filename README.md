# kumamoto-bus-ontime

熊本の路線バス4社（九州産交バス、熊本都市バス、熊本電鉄バス、熊本バス）が公開しているリアルタイム情報を毎分保存し、
「このバスはふだん何分遅れるか」「乗り換え時間がN分のとき、次のバスにどのくらいの割合で乗り遅れるか」を
路線・停留所・時間帯ごとに調べられるようにするプログラムです。数字はすべて、このプログラムが集めたデータから計算し、
件数と集計期間を添えて表示します。公開データには早発が出てこないため、バスの位置情報から別に確かめています。

---

Kumamoto's four bus operators publish where their buses are. Nobody keeps an open history of
it, so there is no way to check how late a line usually is. This project stores the feeds all
day and answers two questions for every line, stop and hour:

- How late is this bus usually?
- If I change here with N minutes, how often do I miss the next bus?

Every number comes from data this code has collected. The number of observations and the
period are shown next to it. Where there are too few, the page says so and gives no figure.

<img src="docs/line-ja.png" width="290" alt="Timetable of a stop with an hour column. Next to the departure times stand the usual lateness and the number of observations."> <img src="docs/grid-ja.png" width="440" alt="Table of stops and hours with the median lateness in minutes.">

The site is in Japanese, English and Chinese.

## First results

Collected on 1 January 2027 from 13:32 to 15:05. This is one afternoon with holiday and New
Year timetables, snow, and detours. It shows that the method works. It says nothing yet about
an ordinary weekday.

| | stop passings | trips | median | 9 in 10 within | 5+ min late | 1+ min early | not seen in the feed |
|---|---|---|---|---|---|---|---|
| 九州産交バス | 7,356 | 257 | +1.6 min | +4.3 min | 7.2% | 0.1% | 9 of 80 |
| 熊本都市バス | 1,346 | 62 | +0.8 min | +2.4 min | 0.7% | 1.3% | 0 of 29 |
| 熊本電鉄バス | 1,489 | 43 | +2.1 min | +5.0 min | 9.7% | 0% | 0 of 11 |
| 熊本バス | 695 | 27 | +1.4 min | +3.0 min | 2.9% | 0% | 0 of 13 |
| All four | 10,886 | 389 | +1.5 min | +4.2 min | 6.4% | 0.2% | 9 of 133 |

"Early" counts only departures that the positions prove, so it is a lower bound. "Not seen" is
out of the trips whose whole run was watched. Six of the nine belong to the route between Aso
station and the crater. Times before 13:32 are included for buses that were still on the road then,
because each message lists all stops passed so far.

**The published data hides early buses.** In 187 polls there was not one negative delay. A bus
that leaves early is written down as exactly on time, and a rider who missed it leaves no
trace. Of 10,886 passings, 359 are at exactly 0 seconds. For 70 of these the bus was seen
further down the road before it was due to leave, 26 of them by at least a minute. The method
was checked at 7,967 stops passed late, where the real time is known, and contradicted it
in 8 cases. [docs/design.md](docs/design.md#early-buses) has the details, and the first
version of the method, which was wrong.

## How it works

```
EventBridge ─ every minute ─> collector ─> S3: raw bytes of 8 feeds
EventBridge ─ every hour ───> rollup ────> S3: Parquet, one row per trip and stop
                                     └───> S3: JSON for the site
browser ──> CloudFront ─┬─> S3 (site and JSON)
                        └─> api (changes of bus)
```

- `collector` asks all feeds at once and writes one object a minute. If an operator does not
  answer, the other three are still stored, and the failure is stored too.
- `rollup` reads what is new, compares it with the timetable that was valid that day, and
  writes the day's tables with DuckDB. At 03:10 it finishes the day before.
- `api` pairs the real runs of two lines at one stop. Everything else is a static file.

The three run as Lambda functions and nothing runs in between. They only see a small storage
interface, so the same code works on a local folder. That is also how the tests run.

| | |
|---|---|
| `busontime/` | Python: collector, rollup (`sql/`), API, command line |
| `web/` | the site, TypeScript without a framework |
| `infra/` | Terraform, and `bootstrap/` for the first step in a new account |
| `tests/` | tests on a small cut of real data |

## Run it locally

Needs [uv](https://docs.astral.sh/uv/), Node 22.18 or newer, and make. No AWS account.

With a folder of collected snapshots (`{operator}_{kind}_{UTC time}.bin.gz` and `polls.csv`):

```
make local SNAPSHOTS=/path/to/snapshots
```

This imports the snapshots, downloads the timetables, computes every day and serves the site
on http://127.0.0.1:8000. With `TIMETABLES=folder` it takes `{operator}.zip` from there.

Without snapshots, collect some first. The operators ask not to poll too often, so this polls
once a minute. Don't run it twice at the same time.

```
make web .venv
.venv/bin/busontime collect --minutes 60
.venv/bin/busontime rollup
.venv/bin/busontime serve
```

Tests and checks: `make check`. The S3 path is tested with [moto](https://github.com/getmoto/moto).

## Deploy to AWS

Once, by the owner of the account:

1. Open CloudShell and run

   ```
   git clone https://github.com/MAZIYEkd/kumamoto-bus-ontime
   bash kumamoto-bus-ontime/infra/bootstrap/bootstrap.sh
   ```

   It creates a bucket for the Terraform state and a role that only GitHub Actions on this
   repository's main branch can take. The role can manage things named `kuma-bus-*`, and
   CloudFront. Every role it makes is capped by a permissions boundary.
2. In the GitHub repository, under Settings, Secrets and variables, Actions, add the variable
   `AWS_ACCOUNT_ID` that the script prints, and the secret `ALERT_EMAIL`. Without the secret it
   deploys too, but nobody gets a mail and there is no budget.
3. Stop any other collector of these feeds. All of them together may ask at most once in 30
   seconds.
4. Run the `deploy` workflow. It prints the address of the site. From then on, every push to
   main deploys.
5. Open the link in the mail from AWS Notifications. Alarms are not delivered before that.

The site has its first figures after the first hourly rollup, at five past the hour.

To remove everything: empty the data bucket, run `terraform destroy` in `infra/` with your own
credentials, then delete the CloudFormation stack `kuma-bus-bootstrap` and the state bucket.

Mail comes when a feed has been stale for 15 minutes, when `rollup` or `api` fail, and when
the month's cost passes 80% of 5 USD.

### Cost

For a month in Tokyo, prices of January 2027 from the AWS price list:

| | | USD |
|---|---|---|
| S3 writes and lists | 43,200 minute files, 75,000 site files, 15,000 others, at 0.0047 per 1,000 | 0.63 |
| S3 reads | about 210,000 at 0.00037 per 1,000 | 0.08 |
| S3 storage | 1.6 GB of raw files at 0.025, archive growing by 0.35 GB a month at 0.0138 | 0.05 |
| Lambda | about 80,000 GB-seconds of 400,000 free | 0 |
| CloudWatch | 5 of 10 free metrics, 6 of 10 free alarms, 0.1 GB of logs | 0 |
| CloudFront, Scheduler, SNS, Budgets | below their free allowances | 0 |
| **Total** | | **about 0.8** |

The archive adds about 7 cents a month after a year. If other things in the account already
use up the free allowances, Lambda adds 1.10 and CloudWatch 2.10.

Not included: unusual traffic. CloudFront answers most requests from its cache. Nothing limits
the `api` function by default, because new accounts have 10 parallel runs in total and can't
reserve any. `reserved_concurrency` turns a limit on.

## Limits

- The feed gives the time when a bus came near a stop, not when its doors opened.
- Early departures are a lower bound, in number and in minutes.
- The arrival at a trip's last stop is never published.
- A trip that is "not seen in the feed" may have run with a broken transmitter.
- Lines are told apart by the number in front of the name, such as `B1-1`. Lines without one
  are told apart by their name.
- It has not run on AWS yet. The Terraform was validated and applied against an emulator.

## What comes from elsewhere

The idea of how to read such feeds, and part of the code, come from
[Eugene Bus Watch](https://github.com/blemberger/eugene-bus-reliability) by Ben Lemberger (MIT,
see [NOTICE](NOTICE)). Taken from there and adapted:

- storing only changes, archiving the raw bytes, and trusting the feed's own timestamp
- `parse.py`, and the SQL for the services of a day, scheduled stops, recorded times, stop
  events, lateness, prediction errors and coverage. Each file names its source in line 1.

New here: the serverless collector and storage instead of Postgres, dbt and Docker; what
Kumamoto's feed does differently (early buses, last stops, shared times); day types for
Japanese timetables; the transfer question; the site; the AWS side.

## Data

バスデータ：[九州産交バス](https://www.kyusanko.co.jp/sankobus)、[熊本都市バス](https://www.kumamoto-toshibus.co.jp)、[熊本電鉄バス](https://www.kumamotodentetsu.co.jp/bus)、[熊本バス](https://www.kuma-bus.co.jp)
の[オープンデータ](https://km.bus-vision.jp/kumamoto/view/opendataKuma.html)（[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.ja)）を加工して作成。

The timetables and real-time data are open data of these four operators under CC BY 4.0. This
project is independent and not affiliated with them.

Code: [MIT](LICENSE).
