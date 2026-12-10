const repository = "Parris-Tech-Services/DadlanControlCentre";
const workflow = "/actions/workflows/inkbird-bedroom.yml";
const recoveryAgeMs = 40 * 60 * 1000;
const recentRunMs = 10 * 60 * 1000;
const activeStates = new Set(["queued", "requested", "waiting", "pending", "in_progress"]);

async function github(token, path, options = {}) {
  const response = await fetch("https://api.github.com/repos/" + repository + path, {
    ...options,
    redirect: "manual",
    signal: AbortSignal.timeout(10000),
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
      "User-Agent": "dadlan-bedroom-watchdog",
      "X-GitHub-Api-Version": "2022-11-28",
      ...options.headers,
    },
  });
  if (!response.ok) {
    throw new Error("GitHub request failed: " + response.status + " " + path.split("?")[0]);
  }
  return response;
}

async function latestObservation(now) {
  const feeds = [
    ["dashboard", "https://dadlan-inkbird.vercel.app/bedroom.json"],
    ["archive", "https://raw.githubusercontent.com/" + repository + "/data/inkbird-bedroom/feed.json"],
  ];
  let newest = null;
  for (const [source, url] of feeds) {
    try {
      const response = await fetch(url, {
        redirect: "manual",
        signal: AbortSignal.timeout(10000),
        headers: { "Cache-Control": "no-cache" },
      });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const feed = await response.json();
      if (feed.room !== "Kids' bedroom") throw new Error("unexpected room");
      const observed = feed.latest === null ? -Infinity : Date.parse(feed.latest?.observed_at_utc);
      if (Number.isNaN(observed) || observed > now) throw new Error("invalid observation time");
      newest = newest === null ? observed : Math.max(newest, observed);
      if (now - newest < recoveryAgeMs) break;
    } catch (error) {
      console.warn({ outcome: "feed_unavailable", source, reason: error.message });
    }
  }
  if (newest === null) throw new Error("Both bedroom freshness sources are unavailable");
  return newest;
}

export default {
  async scheduled(_event, env) {
    const token = env.GITHUB_ACTIONS_TOKEN;
    if (!token) throw new Error("GITHUB_ACTIONS_TOKEN is missing");

    const now = Date.now();
    const observed = await latestObservation(now);
    if (now - observed < recoveryAgeMs) {
      console.log({ outcome: "fresh", observedAt: new Date(observed).toISOString() });
      return;
    }

    const runs = await github(token, workflow + "/runs?branch=main&per_page=10");
    const { workflow_runs: recentRuns } = await runs.json();
    const activeOrRecent = recentRuns.some((run) =>
      activeStates.has(run.status) || now - Date.parse(run.created_at) < recentRunMs
    );
    if (activeOrRecent) {
      console.log({ outcome: "collector_already_running_or_recent" });
      return;
    }

    await github(token, workflow + "/dispatches", {
      method: "POST",
      body: JSON.stringify({ ref: "main" }),
    });
    console.log({ outcome: "recovery_dispatched" });
  },
};
