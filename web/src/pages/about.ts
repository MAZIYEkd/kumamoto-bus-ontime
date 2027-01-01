import { getDays, type DaysFile } from "../data.ts";
import { h } from "../dom.ts";
import { clock, MIN_N, percent, signed } from "../format.ts";
import { lang, OPERATORS, operatorName, t, type Lang } from "../i18n.ts";

const SOURCE = "https://km.bus-vision.jp/kumamoto/view/opendataKuma.html";
const LICENCE = "https://creativecommons.org/licenses/by/4.0/deed.";
const REPO = "https://github.com/MAZIYEkd/kumamoto-bus-ontime";

type Check = DaysFile["checks"][string] | undefined;
type Text = {
  how: string[];
  earlyTitle: string;
  early: (c: Check, zero: number, vehicle: number) => string[];
  limitsTitle: string;
  limits: (c: Check) => string[];
  displayTitle: string;
  displayLead: string;
  displayCols: [string, string, string, string];
  ahead: (m: number) => string;
  daysTitle: string;
  daysCols: string[];
  polled: string;
  creditsTitle: string;
  credits: string;
  independent: string;
  licence: string;
  code: string;
};

const TEXT: Record<Lang, Text> = {
  ja: {
    how: [
      "熊本の路線バス4社は、走っている便ごとに、各停留所を通過した時刻と、この先の予測時刻を公開しています（GTFSリアルタイム）。このサイトはそれを毎分保存し、1日分をまとめて時刻表と突き合わせています。",
      "「遅れ」は、停留所を通過した時刻と時刻表の差です。「ふだんの遅れ」はその中央値で、遅い便と早い便のちょうど真ん中にあたります。",
      `記録が${MIN_N}回に満たない欄には、回数だけを出し、色を付けていません。`,
    ],
    earlyTitle: "早発は、公開データには出てこない",
    early: (c, zero, vehicle) => [
      "通過時刻のデータには、マイナスの遅れが一度も出てきません。時刻表より早く通過したバスも「遅れ0秒」と記録されています。このままでは、早発に乗り遅れた人の経験が数字に残りません。",
      `そこで、バスの位置情報を使います。発車予定の時刻より前に、もう先の道を走っていたなら、早く出たことになります。位置までの距離を時速80kmで走ったとして、遅くともいつ停留所を出たかを計算します。遅れて通過した停留所では本当の時刻がわかるので、この方法を検算できます。${c ? `${c.n.toLocaleString()}回を調べ、${percent(c.n_equal, c.n)}で実際の記録と矛盾しませんでした。` : ""}`,
      `「遅れ0秒」のうち${vehicle.toLocaleString()}回は、この方法で早発とわかりました。残る${zero.toLocaleString()}回は「定刻か早発」としかわからず、遅れ0として数えています。早発の回数も分数も、少なめに出た下限です。停留所に早く着いただけでは早発としません。発車時刻まで待つバスがあるからです。始発の停留所は判定していません。`,
    ],
    limitsTitle: "わからないこと",
    limits: (c) => [
      "終点に着いた時刻は配信されません。最後の停留所の前で、便がデータから消えます。",
      c
        ? `終点での乗り換えには、一つ前の記録の遅れを使います。終点の手前の停留所で同じことを試すと、${c.n.toLocaleString()}便のうち${percent(c.n_within_60s, c.n)}が1分以内の差でした。`
        : "終点での乗り換えには、一つ前の記録の遅れを使います。",
      "時刻表にあるのに配信に一度も現れなかった便は「配信に現れなかった便」と書きます。運休とは限りません。車載器の故障かもしれません。",
      "いくつかの停留所が続けて同じ時刻になっている記録は、通過を後からまとめて記録したものとみて、除いています。",
      "記録されるのは停留所の近くに来た時刻です。ドアの開閉や発車の時刻ではありません。",
    ],
    displayTitle: "バス接近表示はどのくらい当たるか",
    displayLead: "「あと◯分」と表示された時点から見て、実際の通過が表示より何分あとだったか。マイナスは、表示より早く来たという意味です。",
    displayCols: ["表示", "中央値", "8割の便の範囲", "回数"],
    ahead: (m) => `あと${m}分`,
    daysTitle: "日ごとの記録の状態",
    daysCols: ["日付", "事業者", "時刻表", "収集した時間", "収集が途切れた時間", "見ていた便のうち、現れなかった便", "通過時刻が取れた停留所"],
    polled: "分",
    creditsTitle: "データの出典",
    credits: "このサイトは、次の4社が公開しているオープンデータを利用しています。",
    independent: "集計は独自に行ったもので、4社およびデータの提供元とは関係ありません。",
    licence: "オープンデータ化について（CC BY 4.0）",
    code: "プログラム（GitHub）",
  },
  en: {
    how: [
      "Kumamoto's four bus operators publish, for every trip on the road, when it passed each stop and when it is expected at the next ones (GTFS-Realtime). This site stores that every minute and compares each finished day with the timetable.",
      "Lateness is the time a bus passed a stop minus the time in the timetable. Usual lateness is the median: half of the buses were later, half were less late.",
      `A cell with fewer than ${MIN_N} records shows only how many there are, without a figure or a colour.`,
    ],
    earlyTitle: "Early buses are invisible in the published data",
    early: (c, zero, vehicle) => [
      "The passing times never contain a negative delay. A bus that leaves ahead of the timetable is recorded as exactly on time. Someone who misses it would leave no trace in the figures.",
      `The buses also send their position. A bus that is already further down the road before it was due to leave a stop must have left it early. Assuming 80 km/h on the way there gives the latest time at which it can have left. At stops passed late the real time is known, so the method can be checked there. ${c ? `In ${percent(c.n_equal, c.n)} of ${c.n.toLocaleString()} cases it did not contradict the record.` : ""}`,
      `For ${vehicle.toLocaleString()} of the passings marked "0 seconds late" this proves an early departure. The other ${zero.toLocaleString()} are on time or early, nobody can tell which, and count as 0. Both the number of early departures and the minutes are therefore lower bounds. Reaching a stop early is not enough, because some buses wait there until their time. A trip's first stop is not judged.`,
    ],
    limitsTitle: "What is not known",
    limits: (c) => [
      "The feed never gives the arrival at a trip's last stop. The trip disappears shortly before.",
      c
        ? `For a change of bus at a last stop, the lateness one record earlier is used. Trying the same one stop earlier, where the answer is known, was within a minute for ${percent(c.n_within_60s, c.n)} of ${c.n.toLocaleString()} trips.`
        : "For a change of bus at a last stop, the lateness one record earlier is used.",
      "A trip that is in the timetable but never appeared in the feed is called \"not seen in the feed\". It may have been cancelled. The equipment on the bus may also have failed.",
      "Where several stops in a row have the same time, the bus was noticed late and they were filled in together. Those are left out.",
      "The recorded time is when the bus came close to the stop, not when its doors opened or when it left.",
    ],
    displayTitle: "How good is the arrival display?",
    displayLead: "Seen from the moment the display said \"N minutes\": how much later than that did the bus come? Minus means it came sooner.",
    displayCols: ["Display", "Median", "8 in 10 buses", "Records"],
    ahead: (m) => `in ${m} min`,
    daysTitle: "How complete each day is",
    daysCols: ["Date", "Operator", "Timetable", "Collected", "Time without data", "Trips watched and not seen", "Stops with a recorded time"],
    polled: "min",
    creditsTitle: "Data credits",
    credits: "This site uses open data published by these four operators.",
    independent: "The analysis is independent and not affiliated with the operators or the data platform.",
    licence: "Open data page (CC BY 4.0, in Japanese)",
    code: "Source code (GitHub)",
  },
  zh: {
    how: [
      "熊本的四家公交公司会公开每个运行班次经过各站的时间，以及后续各站的预测时间（GTFS实时数据）。本站每分钟保存一次，并把每天的记录与时刻表对照。",
      "“晚点”是经过车站的时间与时刻表之差。“通常晚点”取中位数：一半的班次更晚，一半没有这么晚。",
      `记录少于${MIN_N}次的格子只显示次数，不显示数值，也不着色。`,
    ],
    earlyTitle: "公开数据里看不到提前发车",
    early: (c, zero, vehicle) => [
      "经过时间的数据中从不出现负的晚点。比时刻表提前经过的车，也被记为“晚点0秒”。因提前发车而没赶上的乘客，在数据里不留痕迹。",
      `车辆还会发送自己的位置。如果在应发车的时刻之前，车已经开到前面的路上，就说明它提前发车了。假设途中时速为80公里，可以算出它最晚在什么时候离开车站。在晚点经过的车站，真实时间是已知的，所以可以检验这个方法。${c ? `检验了${c.n.toLocaleString()}次，其中${percent(c.n_equal, c.n)}与记录不矛盾。` : ""}`,
      `在“晚点0秒”的记录中，有${vehicle.toLocaleString()}次用这种方法证实为提前发车。其余${zero.toLocaleString()}次只知道是“准点或提前”，按0计算。因此提前的次数和分钟数都是下限。仅仅提前到站不算提前发车，因为有的车会在站等到发车时间。始发站不作判断。`,
    ],
    limitsTitle: "无法得知的事",
    limits: (c) => [
      "数据中没有到达终点站的时间。班次在到达终点前就从数据中消失。",
      c
        ? `在终点站换乘时，使用前一条记录的晚点。在终点前一站做同样的检验，${c.n.toLocaleString()}个班次中有${percent(c.n_within_60s, c.n)}相差不到1分钟。`
        : "在终点站换乘时，使用前一条记录的晚点。",
      "时刻表中有、但数据中从未出现的班次，写作“数据中未出现的班次”。不一定是停运，也可能是车载设备故障。",
      "连续几站时间完全相同的记录，是事后一并补记的，已经排除。",
      "记录的是车辆接近车站的时间，不是开关门或发车的时间。",
    ],
    displayTitle: "到站显示有多准",
    displayLead: "从显示“还有N分钟”的时刻算起，实际经过比显示晚了多少。负数表示比显示来得早。",
    displayCols: ["显示", "中位数", "八成班次的范围", "次数"],
    ahead: (m) => `还有${m}分钟`,
    daysTitle: "每天记录的完整程度",
    daysCols: ["日期", "公司", "时刻表", "采集时间", "采集中断", "观察的班次中未出现的", "有时间记录的车站"],
    polled: "分钟",
    creditsTitle: "数据来源",
    credits: "本站使用以下四家公司公开的开放数据。",
    independent: "统计为独立进行，与四家公司及数据平台无关。",
    licence: "开放数据说明页（CC BY 4.0，日文）",
    code: "源代码（GitHub）",
  },
};

/** Table rows that share one heading at their left. */
function grouped(heading: string, rows: HTMLElement[][]): HTMLElement {
  return h("tbody", {}, ...rows.map((cells, i) =>
    h("tr", {},
      i === 0 ? h("th", { scope: "rowgroup", rowspan: rows.length, class: /^\d/.test(heading) ? "date" : null }, heading) : null,
      ...cells)));
}

export async function aboutPage(): Promise<Node[]> {
  const days = await getDays();
  const x = TEXT[lang];
  const all = days.totals["all"];
  const carried = days.checks["carried"];
  const p = (s: string) => h("p", {}, s);
  const head = (cols: string[]) =>
    h("thead", {}, h("tr", {}, ...cols.map((c) => h("th", { scope: "col" }, c))));
  const link = (url: string, text: string) => h("a", { href: url, rel: "noopener" }, text);
  const scroll = (label: string, table: HTMLElement) =>
    h("div", { class: "scroll", tabindex: 0, role: "region", "aria-label": label }, table);
  return [
    h("h1", {}, t.aboutTitle),
    h("section", { class: "board text" }, ...x.how.map(p),
      h("h2", {}, x.earlyTitle),
      ...x.early(days.checks["left_by"], all?.n_zero ?? 0, all?.n_vehicle ?? 0).map(p),
      h("h2", {}, x.limitsTitle),
      h("ul", {}, ...x.limits(carried && carried.n >= 20 ? carried : undefined).map((s) => h("li", {}, s))),
      p(t.specialNote)),
    h("section", { class: "board" },
      h("h2", {}, x.displayTitle), p(x.displayLead),
      scroll(x.displayTitle, h("table", { class: "plain" },
        head([t.operator, ...x.displayCols]),
        ...Object.keys(OPERATORS).map((op) => grouped(operatorName(op),
          days.display.filter((d) => d.op === op).map((d) => [
            h("td", {}, x.ahead(d.minutes_ahead)),
            ...(d.n < 20
              ? [h("td", { class: "muted" }, t.few(d.n)), h("td", {}, "–")]
              : [h("td", {}, t.min(signed(d.median_s))),
                 h("td", {}, t.range(signed(d.p10_s), signed(d.p90_s)))]),
            h("td", {}, d.n.toLocaleString(lang)),
          ])))))),
    h("section", { class: "board" },
      h("h2", {}, x.daysTitle),
      ...days.days.filter((d) => d.note).map((d) =>
        h("p", { class: "note" }, `${d.date}  ${d.note![lang] ?? d.note!["ja"]}`)),
      scroll(x.daysTitle, h("table", { class: "plain" },
        head(x.daysCols),
        ...[...days.days].reverse().map((d) => grouped(d.date,
          Object.keys(OPERATORS).filter((op) => d.operators[op]).map((op) => {
            const o = d.operators[op]!;
            return [
              h("td", {}, operatorName(op)),
              h("td", {}, t.dayTypes[o.day_type]),
              h("td", {}, `${clock(o.first_poll_at)}–${clock(o.last_poll_at)}`),
              h("td", {}, `${o.minutes_without_poll} ${x.polled}`),
              h("td", {}, t.ofTrips(o.trips_not_seen, o.trips_watched)),
              h("td", {}, percent(o.stops_recorded, o.stops_expected)),
            ];
          })))))),
    h("section", { class: "board text" },
      h("h2", {}, x.creditsTitle), p(x.credits),
      h("ul", {}, ...Object.values(OPERATORS).map((o) =>
        h("li", {}, link(o.url, lang === "en" ? `${o.en} (${o.ja})` : o.ja)))),
      h("p", {}, link(SOURCE, x.licence), " / ", link(`${LICENCE}${lang}`, "CC BY 4.0")),
      p(x.independent),
      h("p", {}, link(REPO, x.code))),
  ];
}
