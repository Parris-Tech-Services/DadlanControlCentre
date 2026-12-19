(() => {
  "use strict";
  const H = 3600000,
    finite = Number.isFinite,
    avg = (a) => (a.length ? a.reduce((s, x) => s + x, 0) / a.length : NaN);
  const text = (id, s) => ($(id).textContent = s);
  function read(key) {
    try {
      return JSON.parse(localStorage.getItem("climate." + key));
    } catch {
      return null;
    }
  }
  function save(k, v) {
    try {
      if (v === null) localStorage.removeItem("climate." + k);
      else localStorage.setItem("climate." + k, JSON.stringify(v));
      return true;
    } catch {
      return false;
    }
  }
  const media = matchMedia("(prefers-color-scheme:light)");
  function theme() {
    const v = $("labTheme").value;
    document.documentElement.classList.toggle(
      "light",
      v === "light" || (v === "system" && media.matches),
    );
  }
  $("settings").onclick = () => $("prefs").showModal();
  function connectivity() {
    $("offlineNotice").hidden = navigator.onLine && !window.officeUnavailable;
    if (!navigator.onLine) draw();
  }
  addEventListener("offline", connectivity);
  function reconnect() {
    connectivity();
    if (!localMode) {
      refresh();
      loadBedroom();
      loadArchive();
      update();
    }
  }
  addEventListener("online", reconnect);
  $("retryFeeds").onclick = reconnect;
  addEventListener("office-loaded", connectivity);
  if ("serviceWorker" in navigator)
    navigator.serviceWorker.register("/climate-sw.js").catch(() => {});
  media.onchange = theme;
  for (const id of [
    "labDays",
    "labPair",
    "labTheme",
    "labDirect",
    "labExclude",
    "labStore",
  ]) {
    const el = $(id),
      key = el.type === "checkbox" ? "checked" : "value",
      stored = read(id);
    if (
      typeof stored === typeof el[key] &&
      (key === "checked" || [...el.options].some((o) => o.value === stored))
    )
      el[key] = stored;
    el.onchange = () => {
      save(id, el[key]);
      theme();
      if (!$("labStore").checked) save("cache", null);
      draw();
    };
  }
  theme();
  const amber = "var(--temp)",
    blue = "var(--rh)",
    purple = "var(--violet)";
  function plot(id, series, xlabel, scatter = false, zero = false) {
    const box = $(id);
    box.replaceChildren();
    const pts = series.flatMap((s) => s[0]).filter((p) => finite(p[1]));
    if (!pts.length) {
      box.textContent = "Waiting for matched measurements.";
      return;
    }
    const xs = series.flatMap((s) => s[0].map((p) => p[0])),
      ys = pts.map((p) => p[1]);
    if (zero) ys.push(0);
    const lo = Math.min(...xs),
      hi = Math.max(...xs),
      low = Math.min(...ys),
      high = Math.max(...ys),
      pad = Math.max(0.12, (high - low) * 0.09);
    const x = (t) => 48 + (340 * (t - lo)) / (hi - lo || 1),
      y = (v) => 181 - (164 * (v - low + pad)) / (high - low + 2 * pad);
    const svg = node("svg", {
      viewBox: "0 0 422 217",
      role: "img",
      "aria-label":
        box.closest("article").querySelector("h3").textContent +
        " · " +
        pts.length +
        " points, range " +
        fmt(low) +
        " to " +
        fmt(high),
    });
    box.append(svg);
    for (let i = 0; i < 4; i++) {
      const v = low + ((high - low) * i) / 3,
        t = lo + ((hi - lo) * i) / 3;
      if (i === 0 || high > low)
        svg.append(
          node("line", {
            x1: 48,
            x2: 388,
            y1: y(v),
            y2: y(v),
            stroke: "var(--border)",
          }),
          node("text", { x: 41, y: y(v) + 4, "text-anchor": "end" }, fmt(v)),
        );
      if (!i || hi > lo)
        svg.append(
          node("text", { x: x(t), y: 207, "text-anchor": "middle" }, xlabel(t)),
        );
    }
    if (zero)
      svg.append(
        node("line", {
          x1: 48,
          x2: 388,
          y1: y(0),
          y2: y(0),
          stroke: "var(--muted)",
          "stroke-dasharray": "4 4",
        }),
      );
    for (const [points, color] of series) {
      let path = "",
        move = true;
      for (const [t, v, tip] of points) {
        if (!finite(v)) {
          move = true;
          continue;
        }
        path += (move ? "M" : "L") + x(t) + " " + y(v) + " ";
        move = false;
        const circle = node("circle", {
          cx: x(t),
          cy: y(v),
          r: scatter ? 3.5 : points.length > 70 ? 1.6 : 3.2,
          fill: color,
          opacity: scatter ? 0.48 : 0.92,
        });
        circle.append(
          node("title", {}, (tip || xlabel(t)) + " · " + fmt(v, 2)),
        );
        svg.append(circle);
      }
      if (!scatter)
        svg.append(
          node("path", {
            d: path,
            fill: "none",
            stroke: color,
            "stroke-width": 2,
            "pointer-events": "none",
          }),
        );
    }
  }
  function correlation(a) {
    if (a.length < 24) return NaN;
    const mx = avg(a.map((p) => p[0])),
      my = avg(a.map((p) => p[1]));
    let xx = 0,
      yy = 0,
      xy = 0;
    for (const [x, y] of a) {
      xx += (x - mx) ** 2;
      yy += (y - my) ** 2;
      xy += (x - mx) * (y - my);
    }
    return xx < 1e-10 || yy < 1e-10 ? NaN : xy / Math.sqrt(xx * yy);
  }
  const weather = new Map();
  let csv = "";
  function hoursMap(rows, end, n) {
    const m = new Map();
    for (const r of Array.isArray(rows) ? rows : []) {
      const t = Date.parse(r?.hour_utc) / H;
      if (
        Number.isInteger(t) &&
        t < end &&
        t >= end - n &&
        Number.isInteger(r.samples) &&
        r.samples > 0 &&
        validGroup(r.temp_c) &&
        validGroup(r.humidity_pct) &&
        r.temp_c.min >= -50 &&
        r.temp_c.max <= 100 &&
        r.humidity_pct.min >= 0 &&
        r.humidity_pct.max <= 100
      )
        m.set(t, r);
    }
    return m;
  }
  function draw() {
    $("offlineNotice").hidden =
      localMode || (navigator.onLine && !window.officeUnavailable);
    const end = Math.floor(Date.now() / H),
      n = 24 * Number($("labDays").value),
      range = Array.from({ length: n }, (_, i) => end - n + i);
    const cached = $("labStore").checked ? read("cache") : null;
    const live = hoursMap(localMode || !data ? [] : data.hours, end, 720),
      archive = hoursMap(archiveRows, end, 720),
      bed = hoursMap(bedroom?.hours, end, 720);
    let office = hoursMap(cached?.office, end, 720),
      room = hoursMap(cached?.bed, end, 720);
    let saved = 0;
    for (const src of [archive, live])
      for (const [t, r] of src) {
        const old = office.get(t);
        if (!old || old.samples <= r.samples || src === archive)
          office.set(
            t,
            old?.recovered_samples &&
              !r.recovered_samples &&
              old.samples === r.samples &&
              old.temp_c.mean === r.temp_c.mean
              ? { ...r, recovered_samples: old.recovered_samples }
              : r,
          );
      }
    for (const [t, r] of bed) room.set(t, r);
    for (const t of range)
      if (office.has(t) && !live.has(t) && !archive.has(t)) saved++;
    const compact = (m) =>
      Array.from(
        m.values(),
        ({ hour_utc, samples, temp_c, humidity_pct, recovered_samples }) => ({
          hour_utc,
          samples,
          temp_c,
          humidity_pct,
          recovered_samples,
        }),
      );
    const ok =
      !$("labStore").checked ||
      localMode ||
      save("cache", { office: compact(office), bed: compact(room) });
    text(
      "labCache",
      localMode
        ? "Private preview · analysis paused."
        : !ok
          ? "Browser storage unavailable."
          : !$("labStore").checked
            ? "Browser history disabled."
            : saved +
              " office hours and " +
              range.filter((t) => room.has(t) && !bed.has(t)).length +
              " bedroom hours supplied only by browser history. Latest office hour in lab: " +
              (office.size
                ? date(Math.max(...office.keys()) * H)
                : "unavailable"),
    );
    $("labExport").disabled = localMode || !office.size;
    for (const el of document.querySelectorAll("#lab~section"))
      el.hidden = localMode && !el.contains($("labCache"));
    if (localMode) {
      text("labAudit", "Return to live mode for public data.");
      $("labBands").replaceChildren();
      return;
    }
    const direct = hoursMap(window.directOffice?.hours, end, 720);
    const onlyDirect = $("labDirect").checked;
    $("labExclude").disabled = onlyDirect;
    if (onlyDirect) {
      office = direct;
      saved = 0;
    }
    $("labExport").disabled = !office.size;
    text(
      "labMode",
      onlyDirect
        ? "Direct-only analysis · Cloudflare observations without Bluetooth recovery. No fallback if this source is down."
        : "Combined analysis · " +
            ($("labExclude").checked
              ? "flagged hours excluded from statistics."
              : "includes recovered hours. Compare direct readings in Settings."),
    );
    if (onlyDirect)
      text(
        "labCache",
        "Browser office history bypassed in direct-only mode. Bedroom hours from browser history: " +
          range.filter((t) => room.has(t) && !bed.has(t)).length,
      );
    const count = (m) => range.filter((t) => m.has(t)).length;
    const rec = (t) =>
      !onlyDirect &&
      !!(office.get(t)?.recovered_samples || archive.get(t)?.recovered_samples);
    text(
      "labAudit",
      count(office) +
        " / " +
        n +
        " office hours · " +
        range.filter(rec).length +
        " flagged for recovery · " +
        count(room) +
        " bedroom hours. Window begins " +
        date(range[0] * H) +
        ".",
    );
    const bands = $("labBands");
    bands.replaceChildren();
    for (const [name, m, color] of [
      ["Office", office, blue],
      ["Direct", direct, blue],
      ["Archive", archive, purple],
      ["Bedroom", room, blue],
      ["Outdoor", weather, purple],
    ]) {
      const line = document.createElement("div"),
        strip = document.createElement("span");
      line.append(name + " " + count(m), strip);
      bands.append(line);
      for (const t of range) {
        const b = document.createElement("i"),
          flag = m === office && rec(t);
        b.style.background = !m.has(t) ? "var(--border)" : flag ? amber : color;
        b.title =
          date(t * H) +
          " · " +
          (!m.has(t) ? "Unavailable" : flag ? "Recovered" : "Present");
        strip.append(b);
      }
    }
    text(
      "labPaths",
      (window.officePaths || ["Checking paths"]).join(" · ") +
        (archiveOK ? " · Archive loaded" : " · Archive unavailable"),
    );
    const pair = $("labPair").value,
      label = $("labPair").selectedOptions[0].textContent,
      exclude = $("labExclude").checked;
    const allowed = (t) => !(exclude && rec(t));
    const a = (t) => (allowed(t) ? office.get(t)?.temp_c.mean : undefined);
    const b = (t) =>
      pair === "bed"
        ? room.get(t)?.temp_c.mean
        : pair === "out"
          ? weather.get(t)
          : allowed(t)
            ? office.get(t)?.humidity_pct.mean
            : undefined;
    const matched = range.filter((t) => finite(a(t)) && finite(b(t))),
      pairs = matched.map((t) => [a(t), b(t)]);
    const lag = Array.from({ length: 7 }, (_, l) => {
      const p = range
        .filter((t) => t - l > range[0])
        .map((t) => [a(t) - a(t - 1), b(t - l) - b(t - l - 1)])
        .filter((r) => r.every(finite));
      return [l, correlation(p), l + " h lead · n=" + p.length, p.length];
    });
    function statsLine(id, values) {
      const box = $(id);
      box.replaceChildren();
      for (const [k, v] of values) {
        const d = document.createElement("div"),
          s = document.createElement("small"),
          num = document.createElement("strong");
        s.textContent = k;
        num.textContent = v;
        d.append(s, num);
        box.append(d);
      }
    }
    statsLine("labStats", [
      ["Matched hours", pairs.length],
      ["Pearson r · levels", fmt(correlation(pairs), 2)],
      ["r · changes (n=" + lag[0][3] + ")", fmt(lag[0][1], 2)],
    ]);
    text("labOther", label);
    const groups = Array.from({ length: 24 }, () => []);
    for (const t of matched) groups[Number(localParts(t * H).hour)].push(t);
    const cycle = (f) =>
      groups.map((g, h) => [h, avg(g.map(f)), h + ":00 · n=" + g.length]);
    plot(
      "labCycle",
      [
        [cycle(a), amber],
        [cycle(b), blue],
      ],
      (x) => Math.round(x) + "h",
    );
    plot(
      "labScatter",
      [
        [
          matched.map((t) => [b(t), a(t), date(t * H) + " · " + fmt(b(t))]),
          purple,
        ],
      ],
      (x) => fmt(x),
      true,
    );
    const hum = pair === "rh",
      delta = (t) => (hum ? a(t) - a(t - 1) : a(t) - b(t));
    text("labDeltaTitle", hum ? "Office change" : "Temperature difference");
    text(
      "labDeltaNote",
      hum
        ? "Consecutive hours · °C"
        : "Office minus " +
            label +
            " · above zero means warmer inside the office",
    );
    const day = (t) =>
      new Intl.DateTimeFormat("en-AU", {
        month: "short",
        day: "numeric",
        timeZone: "Australia/Sydney",
      }).format(t * H);
    plot(
      "labDelta",
      [
        [
          range.map((t) => [
            t,
            hum && t === range[0] ? NaN : delta(t),
            date(t * H),
          ]),
          amber,
        ],
      ],
      day,
      false,
      true,
    );
    plot("labLag", [[lag, purple]], (x) => Math.round(x) + "h", false, true);
    text(
      "labFind",
      !matched.length
        ? "No coincident hours."
        : hum
          ? "Mean office humidity across paired hours was " +
            fmt(avg(matched.map(b))) +
            "%. Relative humidity varies with temperature."
          : "The office averaged " +
            fmt(avg(matched.map(delta))) +
            " °C relative to " +
            (pair === "bed" ? "the bedroom" : "the outdoor model") +
            " and was warmer in " +
            matched.filter((t) => delta(t) > 0).length +
            " of " +
            matched.length +
            " matched hours.",
    );
    text(
      "labWeather",
      count(weather) +
        " outdoor hours in this window. " +
        (weather.size ? "" : "Weather history unavailable."),
    );
    csv =
      "hour_utc,office_source,office_c,office_samples,office_rh_pct,bedroom_c,bedroom_samples,dubbo_model_c,recovery_flag,excluded_from_office_analysis\n" +
      range
        .map((t) =>
          [
            new Date(t * H).toISOString(),
            onlyDirect ? "direct" : "combined",
            office.get(t)?.temp_c.mean,
            office.get(t)?.samples,
            office.get(t)?.humidity_pct.mean,
            room.get(t)?.temp_c.mean,
            room.get(t)?.samples,
            weather.get(t),
            +rec(t),
            +!allowed(t),
          ].join(","),
        )
        .join("\n");
    const pred = (t) => a(t - 1),
      blend = (t) => (a(t - 1) + a(t - 24)) / 2,
      tests = range.slice(24).filter((t) => finite(blend(t)) && finite(a(t)));
    const errors = tests.map((t) => a(t) - pred(t)).sort((x, y) => x - y);
    const mae = (f) => avg(tests.map((t) => Math.abs(a(t) - f(t))));
    const forecast = $("labForecast");
    forecast.replaceChildren();
    const message = document.createElement("p");
    const ready =
      navigator.onLine &&
      !window.officeUnavailable &&
      tests.length >= 48 &&
      finite(pred(end)) &&
      window.officePaths?.some((x) => x.includes("min old")) &&
      (onlyDirect
        ? Date.now() -
            Date.parse(window.directOffice?.latest?.observed_at_utc) <
          900000
        : live.has(end - 1)) &&
      !saved &&
      !busy &&
      Date.now() - Date.parse(data?.latest?.observed_at_utc) < 900000 &&
      continuityPrimaryFetched;
    const q = (p) => errors[Math.floor((errors.length - 1) * p)];
    message.textContent = ready
      ? "Last-hour model · hour starting " +
        date(end * H) +
        " · " +
        fmt(pred(end)) +
        " °C · historical error range " +
        fmt(pred(end) + q(0.1)) +
        " to " +
        fmt(pred(end) + q(0.9)) +
        " °C."
      : "Estimate withheld. Requires fresh data, the previous hour, no cache-only office hours and 48 test cases.";
    forecast.append(message);
    if (ready) {
      const second = document.createElement("p");
      const e2 = range
        .slice(2)
        .map((t) => a(t) - a(t - 2))
        .filter(finite)
        .sort((x, y) => x - y);
      if (e2.length >= 48) {
        second.textContent =
          "Next full hour · " +
          date((end + 1) * H) +
          " · " +
          fmt(pred(end)) +
          " °C · two-step historical range " +
          fmt(pred(end) + e2[Math.floor(e2.length * 0.1)]) +
          " to " +
          fmt(pred(end) + e2[Math.floor(e2.length * 0.9)]) +
          " °C · MAE " +
          fmt(avg(e2.map(Math.abs)), 2) +
          " °C over " +
          e2.length +
          " pairs.";
        forecast.append(second);
      }
    }
    const benchmark = document.createElement("p");
    benchmark.textContent =
      "Mean absolute error · " +
      tests.length +
      " common test hours · lower is better";
    forecast.append(benchmark);
    const metrics = document.createElement("div");
    metrics.className = "stats";
    metrics.id = "labMAE";
    forecast.append(metrics);
    statsLine(
      "labMAE",
      [
        ["Last hour", (t) => a(t - 1)],
        ["Yesterday", (t) => a(t - 24)],
        ["Blend", blend],
      ].map(([k, f]) => [k, fmt(mae(f), 2) + " °C"]),
    );
    const note = document.createElement("p");
    note.textContent = tests.length
      ? "The blend " +
        (mae(blend) < mae(pred) ? "improved on" : "did not beat") +
        " simply carrying forward the last hour in this window."
      : "No comparable cases yet.";
    forecast.append(note);
    const recent = range.slice(-48),
      timeline = (f) => recent.map((t) => [t, f(t), date(t * H)]),
      clock = (t) => localParts(Math.round(t) * H).hour + "h";
    plot(
      "labBack",
      [
        [timeline(a), amber],
        [timeline(pred), blue],
      ],
      clock,
    );
    plot(
      "labErr",
      [[timeline((t) => a(t) - pred(t)), purple]],
      clock,
      false,
      true,
    );
  }
  $("labExport").onclick = () => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    link.download = "parris-climate.csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1500);
  };
  const original = render;
  render = function () {
    original();
    queueMicrotask(draw);
  };
  addEventListener("office-loaded", draw);
  addEventListener("bed-loaded", draw);
  async function update() {
    try {
      const r = await fetch("/weather-hours.json", {
        signal: AbortSignal.timeout(10000),
      });
      const h = (await r.json()).hourly;
      if (h?.time?.length) {
        weather.clear();
        h.time.forEach((s, i) => {
          const v = h.temperature_2m[i];
          if (Number.isInteger(s / 3600) && finite(v) && v >= -70 && v <= 65)
            weather.set(s / 3600, v);
        });
      }
    } catch {}
    draw();
  }
  draw();
  update();
  connectivity();
  setInterval(update, 1800000);
  setInterval(draw, 60000);
})();
