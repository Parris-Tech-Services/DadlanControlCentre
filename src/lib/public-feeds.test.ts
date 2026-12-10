import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

type Rewrite = { source: string; destination: string };
const config = JSON.parse(
  readFileSync(new URL("../../live/inkbird/vercel.json", import.meta.url), "utf8")
) as { rewrites: Rewrite[] };
const rewrite = (source: string) => config.rewrites.find((r) => r.source === source);

describe("public feed rewrites", () => {
  it("serves /fitbit.json from the publisher's live gist, not the scheduled mirror", () => {
    const destination = rewrite("/fitbit.json")?.destination ?? "";
    // The mirror used to be hourly, but GitHub throttles schedules on this repo by
    // many hours, so serving the data branch made the dashboard look stale.
    expect(destination).toMatch(/^https:\/\/gist\.githubusercontent\.com\//);
    expect(destination).not.toContain("raw.githubusercontent.com");
  });

  it("keeps the bedroom, office and history feeds on their live proxy or gist sources", () => {
    expect(rewrite("/bedroom.json")?.destination).toBe("/api/sensor?feed=bedroom");
    expect(rewrite("/feed.json")?.destination).toBe("/api/sensor?feed=office");
    expect(rewrite("/history.json")?.destination).toBe("/api/sensor?feed=history");
  });

  it("leaves the outdoor feed on the public forecast API", () => {
    expect(rewrite("/outdoor.json")?.destination).toContain("api.open-meteo.com");
  });
});
